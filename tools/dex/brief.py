"""dex brief: zero-script target intelligence for Test Vitality & survivor work.

Replaces manual JSONL/CSV exploration with one compact command that outputs:
  1. Unguarded site-weight ROI table by area,
  2. Active surviving/inconclusive probes with +-N context lines, covering checks,
     and auto-extracted module exports/classes/functions,
  3. (--unrun) Top low-ran% high-site product files with extracted exports.
"""
import ast
from collections import defaultdict
import csv
import json
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from usefulness import area as area_of, is_test

COMMAND = 'brief'
JS_GLOBAL_RE = re.compile(r'\b(?:window|globalThis)\.([A-Z][A-Za-z0-9_$]{2,})\s*=')
JS_EXPORTS_RE = re.compile(r'module\.exports\s*=\s*\{([^}]{1,400})\}', re.S)
JS_ASSIGN_NS_RE = re.compile(r'Object\.assign\s*\(\s*(?:ns|window\.[A-Za-z0-9_$]+)\s*,\s*\{([^}]{1,400})\}', re.S)
JS_FUNC_RE = re.compile(r'^\s*(?:async\s+)?function\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*\(([^)]{0,80})\)', re.M)
DOM_ID_RE = re.compile(r"""(?:getElementById|getElement)\s*\(\s*['"]([A-Za-z0-9_:-]{2,64})['"]""")
QUERY_SEL_RE = re.compile(r"""querySelector(?:All)?\s*\(\s*['"]([^'"]{2,80})['"]""")
EVENT_RE = re.compile(r"""(?:addEventListener|new\s+CustomEvent)\s*\(\s*['"]([A-Za-z0-9_.:-]{2,64})['"]""")
STORAGE_RE = re.compile(r"""localStorage\.(?:getItem|setItem|removeItem)\s*\(\s*['"]([A-Za-z0-9_.:-]{2,64})['"]""")
FETCH_RE = re.compile(r"""fetch\s*\(\s*['"`]([^'"`\n]{2,90})['"`]""")
WIN_READ_RE = re.compile(r'\b(?:window|globalThis)\.([A-Z][A-Za-z0-9_$]{2,40})\b')


def extract_exports(file_path, limit=12):
    """Extract concise public symbols (classes, defs, window globals, module.exports) from a source file."""
    path = Path(file_path)
    if not path.is_file():
        return []
    text = path.read_text(encoding='utf-8', errors='replace')
    found, seen = [], set()

    def push(item):
        item = item.strip()
        if item and item not in seen:
            seen.add(item)
            found.append(item)

    if path.suffix == '.py':
        try:
            tree = ast.parse(text)
            for node in tree.body:
                if isinstance(node, ast.ClassDef):
                    push(f'class {node.name}')
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith('__'):
                    args = [a.arg for a in node.args.args[:4]]
                    push(f"def {node.name}({', '.join(args)})")
                elif isinstance(node, ast.Assign):
                    for t in node.targets:
                        if isinstance(t, ast.Name) and t.id.isupper() and len(t.id) >= 3:
                            push(t.id)
        except SyntaxError:
            pass
        return found[:limit]

    for m in JS_GLOBAL_RE.finditer(text):
        push(f'window.{m.group(1)}')
    for rx in (JS_EXPORTS_RE, JS_ASSIGN_NS_RE):
        for m in rx.finditer(text):
            for tok in re.findall(r'\b([A-Za-z_$][A-Za-z0-9_$]*)\b(?=\s*(?:[,:]|\Z))', m.group(1)):
                if tok not in ('ready', 'true', 'false', 'null'):
                    push(tok)
    for m in JS_FUNC_RE.finditer(text):
        push(f"{m.group(1)}({m.group(2).strip()})")
    return found[:limit]


def load_roi(root, areas=None):
    """Rank areas by unguarded site-weight percentage using cells.csv + cells.json calibration."""
    base = Path(root).resolve()
    csv_path = base / 'data/runtime/dex-cells/cells.csv'
    meta_path = base / 'data/runtime/dex-cells/cells.json'
    if not csv_path.is_file():
        return [], {}, 0
    cal = {}
    if meta_path.is_file():
        meta = json.loads(meta_path.read_text(encoding='utf-8'))
        cal = (meta.get('summary') or {}).get('probeEvidence', {}).get('calibrationReadiness', {}).get('byArea', {})
    area_set = set(areas) if areas else None
    by_area = defaultdict(lambda: [0, 0.0, 0.0])
    total_sites = 0
    with csv_path.open(encoding='utf-8') as fh:
        for row in csv.DictReader(fh):
            sites = int(row.get('sites') or 0)
            if not sites:
                continue
            total_sites += sites
            a = area_of(row['cell'])
            ran = float(row.get('ran_pct') or 0) / 100.0
            guarded = float(row.get('guarded_pct') or 0) / 100.0
            by_area[a][0] += sites
            by_area[a][1] += sites * ran
            by_area[a][2] += sites * guarded
    rows = []
    for a, (sites, ran_s, g_s) in by_area.items():
        if area_set and a not in area_set:
            continue
        c = cal.get(a)
        rows.append(dict(
            area=a, sites=sites,
            ranPct=round(ran_s / sites * 100.0, 1) if sites else 0.0,
            catchKilled=c.get('killed') if c else None,
            catchMeasured=c.get('measured') if c else None,
            catchPct=round(c.get('rate', 0) * 100.0, 1) if c else None,
            unguardedPct=round((sites - g_s) / total_sites * 100.0, 2) if total_sites else 0.0,
        ))
    rows.sort(key=lambda r: (-r['unguardedPct'], r['area']))
    return rows, cal, total_sites


def active_survivors(root, areas=None, target_per_area=15):
    """Collect active SURVIVED/INCONCLUSIVE probes matching latest_area_probes selection per area."""
    folder = Path(root).resolve() / 'data/runtime/dex-useful'
    if not folder.is_dir():
        return [], {}
    files = sorted(folder.glob('*.jsonl'), key=lambda p: (p.stat().st_mtime_ns, p.name))
    area_set = set(areas) if areas else None
    per_file = []
    seen_areas = set()
    for path in files:
        by_area = defaultdict(dict)
        for line in path.read_text(encoding='utf-8').splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            a = row.get('area')
            if area_set and a not in area_set:
                continue
            if row.get('verdict') in ('KILLED', 'SURVIVED', 'INCONCLUSIVE'):
                by_area[a][(row['path'], int(row['ordinal']))] = (row, path.name)
        if by_area:
            per_file.append(by_area)
            seen_areas.update(by_area)
    survivors, source_files = [], defaultdict(list)
    for a in sorted(seen_areas):
        picked, resolved = {}, 0
        for by_area in reversed(per_file):
            rows = by_area.get(a)
            if not rows:
                continue
            for key, (row, fname) in rows.items():
                if key not in picked:
                    picked[key] = (row, fname)
                    if row.get('verdict') in ('KILLED', 'SURVIVED'):
                        resolved += 1
                    if fname not in source_files[a]:
                        source_files[a].append(fname)
            if resolved >= target_per_area:
                break
        for row, fname in picked.values():
            if row.get('verdict') in ('SURVIVED', 'INCONCLUSIVE'):
                survivors.append(dict(row, sourceFile=fname))
    survivors.sort(key=lambda r: (r['area'], r['path'], int(r.get('line') or 0)))
    return survivors, dict(source_files)


def unrun_targets(root, areas=None, max_ran_pct=25.0, min_sites=30, top=15):
    """Return highest-site low-ran% product files with auto-extracted exports."""
    base = Path(root).resolve()
    csv_path = base / 'data/runtime/dex-cells/cells.csv'
    if not csv_path.is_file():
        return []
    area_set = set(areas) if areas else None
    rows = []
    with csv_path.open(encoding='utf-8') as fh:
        for row in csv.DictReader(fh):
            path = row['cell']
            if is_test(path):
                continue
            sites = int(row.get('sites') or 0)
            ran = float(row.get('ran_pct') or 0)
            if sites < min_sites or ran > max_ran_pct:
                continue
            a = area_of(path)
            if area_set and a not in area_set:
                continue
            rows.append(dict(path=path, area=a, sites=sites, ranPct=ran,
                             unrunSites=round(sites * (1.0 - ran / 100.0))))
    rows.sort(key=lambda r: (-r['unrunSites'], r['path']))
    out = rows[:top]
    for item in out:
        item['exports'] = extract_exports(base / item['path'], limit=8)
    return out


def _snippet(file_path, line_no, radius=3):
    path = Path(file_path)
    if not path.is_file() or line_no <= 0:
        return []
    lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
    lo, hi = max(1, line_no - radius), min(len(lines), line_no + radius)
    return [f"{'>>' if i == line_no else '  '}{i:4d}: {lines[i - 1][:118]}" for i in range(lo, hi + 1)]


def _uniq(seq, limit=10):
    out, seen = [], set()
    for item in seq:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
            if len(out) >= limit:
                break
    return out


def inspect_file(root, rel_path):
    """Build a compact ~12-line deterministic test-authoring card (saves reading full 400-line files)."""
    base = Path(root).resolve()
    norm = rel_path.replace('\\', '/').lstrip('./')
    fp = base / norm
    if not fp.is_file():
        raise FileNotFoundError(f'File not found: {norm}')
    text = fp.read_text(encoding='utf-8', errors='replace')
    lines = text.splitlines()
    cell_row = None
    csv_path = base / 'data/runtime/dex-cells/cells.csv'
    if csv_path.is_file():
        with csv_path.open(encoding='utf-8') as fh:
            for row in csv.DictReader(fh):
                if row.get('cell') == norm:
                    cell_row = row
                    break
    checks = []
    fp_path = base / 'data/runtime/dex-observations/footprints.json'
    if fp_path.is_file():
        try:
            data = json.loads(fp_path.read_text(encoding='utf-8')).get('checks', {})
            hits = [(float(e.get('seconds') or 99), k) for k, e in data.items()
                    if ' :: ' not in k and e.get('exit') == 0 and norm in (e.get('files') or {})]
            hits.sort()
            checks = [k for _, k in hits[:3]]
        except (OSError, ValueError):
            pass
    return dict(
        path=norm, area=area_of(norm), lines=len(lines),
        sites=int(cell_row['sites']) if cell_row and cell_row.get('sites') else None,
        ranPct=float(cell_row['ran_pct']) if cell_row and cell_row.get('ran_pct') else None,
        guardedPct=float(cell_row['guarded_pct']) if cell_row and cell_row.get('guarded_pct') else None,
        band=cell_row.get('band') if cell_row else None,
        exports=extract_exports(fp, limit=14),
        domIds=_uniq((m.group(1) for m in DOM_ID_RE.finditer(text)), 12),
        selectors=_uniq((m.group(1) for m in QUERY_SEL_RE.finditer(text)), 10),
        events=_uniq((m.group(1) for m in EVENT_RE.finditer(text)), 10),
        storageKeys=_uniq((m.group(1) for m in STORAGE_RE.finditer(text)), 8),
        fetchPaths=_uniq((m.group(1) for m in FETCH_RE.finditer(text)), 8),
        globals=_uniq((m.group(1) for m in WIN_READ_RE.finditer(text)), 10),
        checks=checks,
    )


def health_alerts(root):
    """Return actionable self-catching alerts (overlap candidates, stale reviews/docs, orphan worktrees)."""
    base = Path(root).resolve()
    alerts = []
    meta_path = base / 'data/runtime/dex-cells/cells.json'
    if meta_path.is_file():
        try:
            summary = json.loads(meta_path.read_text(encoding='utf-8')).get('summary') or {}
            ov = summary.get('overlapEvidence') or {}
            states = ov.get('currentStates') or {}
            cand = int(states.get('CANDIDATE') or 0)
            unk = int(states.get('HISTORY_UNKNOWN') or 0) + int(states.get('REASSESS') or 0)
            pend = len(ov.get('pendingHistoricalReviews') or ())
            if cand: alerts.append(f'newDuplicateCandidates={cand}')
            if unk or pend: alerts.append(f'staleOverlapReviews={unk + pend}')
            stale_docs = int((summary.get('docEvidence') or {}).get('staleReferences') or 0)
            if stale_docs: alerts.append(f'staleDocRefs={stale_docs}')
        except (OSError, ValueError):
            pass
    try:
        proc = subprocess.run(['git', '-C', str(base), 'worktree', 'list', '--porcelain'],
                              capture_output=True, text=True, timeout=5)
        if proc.returncode == 0:
            orphans = sum(1 for ln in proc.stdout.splitlines()
                          if ln.startswith('worktree ') and 'dex-useful-wt-' in Path(ln[9:].strip()).name)
            if orphans: alerts.append(f'orphanWorktrees={orphans}')
    except (OSError, subprocess.SubprocessError):
        pass
    return alerts


def arguments(sub):
    p = sub.add_parser(COMMAND, help='Compact ROI, active survivor context + exports, unrun leads, and --inspect cards')
    p.add_argument('--repo', default='.')
    p.add_argument('--area', action='append', help='filter to one or more areas (repeatable)')
    p.add_argument('--top', type=int, default=None, help='max survivors or unrun files to display (default 8; 20 with --verbose)')
    p.add_argument('--context', type=int, default=None, help='source context lines around each survivor (default 2; 4 with --verbose)')
    p.add_argument('--unrun', action='store_true', help='rank product files by estimated number of unexecuted sites')
    p.add_argument('--inspect', action='append', metavar='PATH', help='emit compact test-authoring card(s) without reading full source')
    p.add_argument('--max-ran', type=float, default=25.0, help='maximum percentage of sites executed for --unrun (default %(default)g%%)')
    p.add_argument('--verbose', '-v', action='store_true', help='expand survivor count and source context lines')
    p.add_argument('--json', action='store_true', help='emit structured JSON')


def cli(args):
    root = Path(args.repo).resolve()
    if getattr(args, 'inspect', None):
        cards = [inspect_file(root, p) for p in args.inspect]
        if args.json:
            print(json.dumps(cards, indent=2))
            return
        for c in cards:
            stat = f"sites={c['sites']} ran={c['ranPct']}% guarded={c['guardedPct']}% band={c['band']}" if c['sites'] is not None else 'unindexed'
            print(f"DEX_INSPECT {c['path']} [{c['area']}] lines={c['lines']} {stat}")
            for label, key in (('exports', 'exports'), ('globals', 'globals'), ('domIds', 'domIds'),
                               ('selectors', 'selectors'), ('events', 'events'),
                               ('storage', 'storageKeys'), ('fetch', 'fetchPaths'), ('checks', 'checks')):
                if c[key]:
                    print(f"  {label}: {', '.join(c[key])}")
        return
    alerts = health_alerts(root)
    verbose = bool(getattr(args, 'verbose', False))
    top = args.top if args.top is not None else (20 if verbose else 8)
    context = args.context if args.context is not None else (4 if verbose else 2)
    roi, _, total_sites = load_roi(root, areas=args.area)
    if args.unrun:
        items = unrun_targets(root, areas=args.area, max_ran_pct=args.max_ran, top=top)
        if args.json:
            print(json.dumps(dict(alerts=alerts, totalSites=total_sites, roi=roi[:10], unrun=items), indent=2))
            return
        if alerts:
            print(f"DEX_BRIEF_HEALTH {' '.join(alerts)}")
        print(f"DEX_BRIEF_ROI totalSites={total_sites}")
        for r in roi[:8]:
            c = f"{r['catchKilled']}/{r['catchMeasured']} ({r['catchPct']}%)" if r['catchMeasured'] else 'unprobed'
            print(f"  {r['area']:24s} sites={r['sites']:6d} ran={r['ranPct']:5.1f}% catch={c:16s} unguarded={r['unguardedPct']:4.2f}%")
        print(f"DEX_BRIEF_UNRUN count={len(items)} (ran<={args.max_ran}%)")
        for it in items:
            exp = ', '.join(it['exports']) or '(none detected)'
            print(f"  {it['path']} [{it['area']}] sites={it['sites']} ran={it['ranPct']}% unrun~={it['unrunSites']} | exports: {exp}")
        return

    survivors, sources = active_survivors(root, areas=args.area)
    enriched = []
    for row in survivors[:top]:
        fp = root / row['path']
        enriched.append(dict(
            path=row['path'], area=row['area'], line=row.get('line'), ordinal=row.get('ordinal'),
            kind=row.get('kind'), verdict=row.get('verdict'), sourceFile=row.get('sourceFile'),
            checks=(row.get('ran') or [])[:2],
            exports=extract_exports(fp, limit=8),
            snippet=_snippet(fp, int(row.get('line') or 0), radius=context),
        ))
    if args.json:
        print(json.dumps(dict(alerts=alerts, totalSites=total_sites, roi=roi[:10], totalSurvivors=len(survivors),
                              sources=sources, survivors=enriched), indent=2))
        return
    if alerts:
        print(f"DEX_BRIEF_HEALTH {' '.join(alerts)}")
    print(f"DEX_BRIEF_ROI totalSites={total_sites}")
    for r in roi[:8]:
        c = f"{r['catchKilled']}/{r['catchMeasured']} ({r['catchPct']}%)" if r['catchMeasured'] else 'unprobed'
        print(f"  {r['area']:24s} sites={r['sites']:6d} ran={r['ranPct']:5.1f}% catch={c:16s} unguarded={r['unguardedPct']:4.2f}%")
    print(f"DEX_BRIEF_SURVIVORS shown={len(enriched)}/{len(survivors)}")
    for item in enriched:
        print(f"--- {item['path']}:{item['line']} (ord={item['ordinal']}, {item['kind']}, {item['verdict']}, {item['area']}, from={item['sourceFile']}) ---")
        if item['exports']:
            print(f"  exports: {', '.join(item['exports'])}")
        if item['checks']:
            print(f"  checks: {', '.join(item['checks'])}")
        for ln in item['snippet']:
            print(f"  {ln}")
