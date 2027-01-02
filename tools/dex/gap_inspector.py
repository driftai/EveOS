"""dex gaps: fast actionable unrun-gap ranker and exact function-level coverage drilldown.

Default mode (<0.15s) reads cached cells.csv, excludes test/smoke/fixture files, and ranks
actionable production cells by criticality-weighted unrun sites alongside top 0%-ran cells.
File mode (`dex gaps <path>` or `--file <path>`) loads store.json + exact statement sites
for only those files and prints the exact unrun functions/methods and line ranges.
"""
from __future__ import annotations

import argparse
import ast
from collections import defaultdict
import csv
import json
import os
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from usefulness import area as area_of, is_test

COMMAND = 'gaps'
CRITICALITY_WEIGHT = {'CRITICAL': 3, 'HIGH': 2, 'STANDARD': 1}
JS_FUNC_DEF_RE = re.compile(
    r'^\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\('
    r'|^\s*(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s+)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>'
    r'|^\s*(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s+)?function\b'
    r'|^\s*(?:async\s+)?([A-Za-z_$][\w$]*)\s*\([^;{}]*\)\s*\{'
)
JS_SKIP_NAMES = frozenset(('if', 'for', 'while', 'switch', 'catch', 'with', 'else', 'try', 'return', 'new'))
NON_PROD_PREFIXES = ('tests/', 'tools/fixtures/', 'tools/smoke/')
NON_PROD_SEGMENTS = ('/tests/', '/test/', '/fixtures/', '/smoke/')
NON_PROD_NAME_RE = re.compile(
    r'(?:^test_|_tests?\.(?:py|m?js|cjs)$|\.(?:test|spec)\.[cm]?[jt]s$'
    r'|^smoke[-_]|[-_]smoke\.[cm]?js$|^qualify[-_]|[-_]qualify\.[cm]?js$|[-_]acceptance\.[cm]?js$)',
    re.I,
)


def is_non_production(path):
    norm = path.replace('\\', '/').lstrip('./')
    if norm.startswith(NON_PROD_PREFIXES) or any(seg in norm for seg in NON_PROD_SEGMENTS):
        return True
    name = norm.rsplit('/', 1)[-1]
    if NON_PROD_NAME_RE.search(name):
        return True
    if norm.startswith('tools/qualification/'):
        return False
    return is_test(norm)


def load_cells_rows(repo, *, refresh=False):
    """Load cached cells.csv (or rebuild on demand when missing or --refresh is passed)."""
    base = Path(repo).resolve()
    csv_path = base / 'data/runtime/dex-cells/cells.csv'
    if refresh or not csv_path.is_file():
        import cell_report
        cell_report.cli(argparse.Namespace(
            repo=base, ref='HEAD', flow_parser=None, out=csv_path,
            cell=None, area=None, worst=None, history=False, json=True,
        ))
    with csv_path.open(encoding='utf-8', newline='') as fh:
        return list(csv.DictReader(fh))


def rank_gaps(rows, *, include_tests=False, criticality=None, areas=None, zero_only=False, min_unrun=1, limit=20):
    """Rank cells with unexecuted statement sites by criticality-weighted impact."""
    crit_filter = {c.upper() for c in criticality} if criticality else None
    area_filter = set(areas) if areas else None
    ranked, zeros = [], []
    by_area = defaultdict(lambda: [0, 0, 0])  # [files, total_unrun, weighted]
    for row in rows:
        cell = row.get('cell') or ''
        sites = int(row.get('sites') or 0)
        if not cell or sites <= 0:
            continue
        if not include_tests and is_non_production(cell):
            continue
        crit = (row.get('criticality') or 'STANDARD').upper()
        if crit_filter and crit not in crit_filter:
            continue
        area_name = area_of(cell)
        if area_filter and area_name not in area_filter:
            continue
        ran_pct = float(row['ran_pct']) if row.get('ran_pct') not in ('', None) else 0.0
        unrun = max(0, round(sites * (1.0 - ran_pct / 100.0)))
        if unrun < min_unrun:
            continue
        if zero_only and ran_pct > 0.0:
            continue
        weight = CRITICALITY_WEIGHT.get(crit, 1)
        impact = unrun * weight
        item = dict(
            cell=cell, area=area_name, criticality=crit, sites=sites,
            ranPct=round(ran_pct, 1), unrun=unrun, impact=impact,
            band=row.get('band') or '', freshPct=float(row['fresh_pct']) if row.get('fresh_pct') not in ('', None) else None,
        )
        ranked.append(item)
        if ran_pct == 0.0:
            zeros.append(item)
        by_area[area_name][0] += 1
        by_area[area_name][1] += unrun
        by_area[area_name][2] += impact
    ranked.sort(key=lambda r: (-r['impact'], -r['unrun'], r['ranPct'], r['cell']))
    zeros.sort(key=lambda r: (-r['impact'], -r['sites'], r['cell']))
    area_rows = [
        dict(area=a, files=v[0], unrun=v[1], impact=v[2])
        for a, v in sorted(by_area.items(), key=lambda kv: (-kv[1][2], -kv[1][1], kv[0]))
    ]
    return dict(
        totalMatched=len(ranked),
        totalUnrun=sum(r['unrun'] for r in ranked),
        zeroRanCount=len(zeros),
        top=ranked[:limit],
        zeroRan=zeros[:min(limit, 12)],
        byArea=area_rows[:10],
    )


def _compact_lines(lines):
    """Compress sorted line numbers into concise ranges like ['12-15', '21', '30-34']."""
    nums = sorted(set(int(n) for n in lines if n))
    if not nums:
        return []
    ranges = []
    start = prev = nums[0]
    for n in nums[1:]:
        if n == prev + 1:
            prev = n
        else:
            ranges.append(f'{start}-{prev}' if start != prev else str(start))
            start = prev = n
    ranges.append(f'{start}-{prev}' if start != prev else str(start))
    return ranges


def _python_scopes(source):
    """Return sorted list of (start_line, end_line, qualified_name) for Python defs and methods."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return []
    scopes = []

    def walk(body, prefix=''):
        for node in body:
            if isinstance(node, ast.ClassDef):
                cls_prefix = f'{prefix}{node.name}.'
                walk(node.body, cls_prefix)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                end = getattr(node, 'end_lineno', node.lineno) or node.lineno
                scopes.append((node.lineno, end, f'{prefix}{node.name}'))
                walk(node.body, f'{prefix}{node.name}.')

    walk(tree.body)
    return scopes


def _js_scopes(source):
    """Lightweight brace-balanced enclosing function/method span extractor for JS/CJS/MJS."""
    lines = source.splitlines()
    scopes = []
    for idx, line in enumerate(lines, 1):
        m = JS_FUNC_DEF_RE.match(line)
        if not m:
            continue
        name = next((g for g in m.groups() if g), None)
        if not name or name in JS_SKIP_NAMES:
            continue
        depth, started, end = 0, False, idx
        for j in range(idx - 1, len(lines)):
            for ch in lines[j]:
                if ch == '{':
                    depth += 1
                    started = True
                elif ch == '}':
                    depth -= 1
            if started and depth <= 0:
                end = j + 1
                break
        scopes.append((idx, max(idx, end), name))
    return scopes


def _enclosing_scope(line_no, scopes):
    best = None
    for start, end, name in scopes:
        if start <= line_no <= end:
            span = end - start
            if best is None or span < best[0]:
                best = (span, start, end, name)
    return (best[3], best[1], best[2]) if best else ('<module>', 1, 0)


def _resolve_flow_parser(root):
    configured = os.environ.get('DEX_TEST_PARSER') or subprocess.run(
        ['git', '-C', str(root), 'config', '--local', '--default', '', '--get', 'eveos.dexFlowParser'],
        capture_output=True, text=True).stdout.strip()
    if not configured:
        return None
    from js_measurement import verified_flow_parser
    p = Path(configured)
    if not p.is_absolute():
        p = (Path(root) / p).resolve()
    return verified_flow_parser(p) if p.is_file() else None


def inspect_file_gaps(repo, rel_paths, *, ref='HEAD', top_funcs=12):
    """Compute exact unrun functions/methods and line ranges for specific repo-relative files."""
    import execution_observations as obs
    from flow_evidence import python_sites
    from review_pack_measurement import StatementUnits
    from snapshot import batch_blobs, snapshot

    base = Path(repo).resolve()
    commit, _, entries = snapshot(base, ref)
    by_path = {e.path: e for e in entries}
    norm_paths = [p.replace('\\', '/').lstrip('./') for p in rel_paths]
    missing = [p for p in norm_paths if p not in by_path]
    if missing:
        raise FileNotFoundError(f'Not tracked at {ref}: {", ".join(missing)}')

    store = obs.load(base)
    blobs = store.get('blobs', {})
    selected_entries = [by_path[p] for p in norm_paths]
    raw_map = batch_blobs(base, selected_entries, 3_000_000, lambda _e, d: d)
    need_js = any(not p.endswith('.py') for p in norm_paths)
    parser = _resolve_flow_parser(base) if need_js else None
    sensor = StatementUnits(parser) if (need_js and parser) else None

    measured = {}
    for p in norm_paths:
        entry = by_path[p]
        raw = raw_map.get(entry.oid)
        if p.endswith('.py'):
            src = raw.decode('utf-8-sig', 'replace') if raw is not None else ''
            rep = StatementUnits._report('python', python_sites(src, include_units=True))
            measured[p] = (src, rep)
        elif sensor is not None:
            src = raw.decode('utf-8-sig', 'replace') if raw is not None else ''
            sensor.add(entry, raw)
            measured[p] = (src, None)
        else:
            src = raw.decode('utf-8-sig', 'replace') if raw is not None else ''
            measured[p] = (src, None)
    if sensor is not None:
        js_done = sensor.finish()
        for p in norm_paths:
            if not p.endswith('.py'):
                measured[p] = (measured[p][0], js_done.get(p))

    results = []
    for p in norm_paths:
        entry = by_path[p]
        src, rep = measured[p]
        if rep is None or not rep.get('units'):
            results.append(dict(path=p, commit=commit[:8], state='UNMEASURED', sites=0, ran=0, unrun=0, functions=[]))
            continue
        blob_row = blobs.get(entry.oid) or {}
        hit_set = set(blob_row.get('hits') or ()) if (not blob_row.get('ambiguous') and blob_row.get('path') == p) else set()
        units = rep['units']
        scopes = _python_scopes(src) if p.endswith('.py') else _js_scopes(src)
        grouped = defaultdict(lambda: dict(total=0, unrun=0, lines=[], start=0, end=0))
        for u in units:
            ln = int(u.get('line') or 0)
            name, s_lo, s_hi = _enclosing_scope(ln, scopes)
            slot = grouped[name]
            slot['total'] += 1
            if not slot['start'] and s_lo:
                slot['start'], slot['end'] = s_lo, s_hi
            if u['ordinal'] not in hit_set:
                slot['unrun'] += 1
                if ln:
                    slot['lines'].append(ln)
        funcs = []
        for name, slot in grouped.items():
            if slot['unrun'] <= 0:
                continue
            funcs.append(dict(
                name=name, start=slot['start'], end=slot['end'],
                unrun=slot['unrun'], total=slot['total'],
                lines=_compact_lines(slot['lines']),
            ))
        funcs.sort(key=lambda f: (-f['unrun'], f['start'], f['name']))
        total = len(units)
        ran = sum(1 for u in units if u['ordinal'] in hit_set)
        results.append(dict(
            path=p, area=area_of(p), commit=commit[:8], state='MEASURED',
            sites=total, ran=ran, unrun=total - ran,
            ranPct=round(100.0 * ran / total, 1) if total else 0.0,
            functions=funcs[:top_funcs],
            totalUnrunFunctions=len(funcs),
        ))
    return results


def arguments(sub):
    p = sub.add_parser(COMMAND, help='Rank actionable unrun production gaps and inspect exact unrun functions/lines')
    p.add_argument('paths', nargs='*', help='Optional repo-relative file path(s) for exact unrun function/line drilldown')
    p.add_argument('--file', dest='files', action='append', metavar='PATH', help='Repo-relative file path for function drilldown (repeatable)')
    p.add_argument('--repo', type=Path, default=Path.cwd())
    p.add_argument('--ref', default='HEAD')
    p.add_argument('--limit', type=int, default=20, help='Max ranked rows or functions per file (default %(default)s)')
    p.add_argument('--criticality', action='append', choices=['CRITICAL', 'HIGH', 'STANDARD', 'critical', 'high', 'standard'])
    p.add_argument('--area', action='append', help='Filter ranking to subsystem area(s)')
    p.add_argument('--zero-only', action='store_true', help='Only show 0%%-ran cells')
    p.add_argument('--min-unrun', type=int, default=1, help='Minimum unrun sites to include (default %(default)s)')
    p.add_argument('--include-tests', action='store_true', help='Include test/smoke/fixture files in ranking')
    p.add_argument('--refresh', action='store_true', help='Rebuild cells.csv before ranking')
    p.add_argument('--json', action='store_true', help='Emit machine-readable JSON')


def cli(args):
    targets = [*(getattr(args, 'paths', None) or ()), *(getattr(args, 'files', None) or ())]
    if targets:
        reports = inspect_file_gaps(args.repo, targets, ref=args.ref, top_funcs=args.limit)
        if args.json:
            print(json.dumps(reports, indent=2))
            return
        for rep in reports:
            if rep['state'] != 'MEASURED':
                print(f"DEX_GAPS_FILE {rep['path']} state={rep['state']}")
                continue
            print(f"DEX_GAPS_FILE {rep['path']} [{rep['area']}] ran={rep['ran']}/{rep['sites']} ({rep['ranPct']}%) "
                  f"unrun={rep['unrun']} unrunFuncs={rep['totalUnrunFunctions']}")
            for fn in rep['functions']:
                span = f"L{fn['start']}-{fn['end']}" if fn['end'] >= fn['start'] > 0 else 'L?'
                lns = ', '.join(fn['lines'][:8]) + (' ...' if len(fn['lines']) > 8 else '')
                print(f"  {fn['unrun']:3d}/{fn['total']:<3d} {fn['name']} ({span}) [{lns}]")
        return

    rows = load_cells_rows(args.repo, refresh=args.refresh)
    summary = rank_gaps(
        rows, include_tests=args.include_tests, criticality=args.criticality,
        areas=args.area, zero_only=args.zero_only, min_unrun=args.min_unrun, limit=args.limit,
    )
    if args.json:
        print(json.dumps(summary, indent=2))
        return
    print(f"DEX_GAPS matched={summary['totalMatched']} totalUnrun={summary['totalUnrun']} zeroRan={summary['zeroRanCount']}")
    for r in summary['top']:
        print(f"  {r['criticality']:<8} impact={r['impact']:4d} unrun={r['unrun']:3d}/{r['sites']:<4d} "
              f"ran={r['ranPct']:5.1f}% [{r['area']}] {r['cell']}")
    if not args.zero_only and summary['zeroRan']:
        print(f"DEX_GAPS_ZERO_RAN top={len(summary['zeroRan'])}/{summary['zeroRanCount']}")
        for r in summary['zeroRan'][:8]:
            print(f"  {r['criticality']:<8} sites={r['sites']:<4d} [{r['area']}] {r['cell']}")
