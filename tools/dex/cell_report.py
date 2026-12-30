"""dex cells: one advisory row per cell from evidence DEX already holds; nothing new is run.

Life Clause: freshness estimate and band (dex freshness); unparsed assets and scripts get the same
reference prior as code, and Markdown is read by Documentation Vitality (share of its checkable
references that still resolve). Test Vitality: how much recorded checks ran (observation store) and a
rough guarded share (ran x the area's catch rate from `dex useful` probe files). Probabilistic
Clause: duplicated lines (analyzer evidence), unused top-level definitions, compatibility or
legacy flags, and spread (one block copied into two or more peers). The Dexterity Score is the
plain mean of the three EveOS-level parts, always printed with them. Unknown is never dead.
The CSV is rebuilt only when the commit or the evidence changed, so asking again is free.
"""
from collections import defaultdict
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import io
import os
import json
from pathlib import Path

OUT = Path('data/runtime/dex-cells')
PROBES = Path('data/runtime/dex-useful')
EVIDENCE = ('data/runtime/dex-observations/store.json', 'data/runtime/dex-observations/footprints.json')
COLUMNS = ('cell', 'criticality', 'state', 'fresh_pct', 'band', 'evidence', 'basis', 'sites', 'ran_pct', 'guarded_pct',
           'lines', 'dup_lines', 'unused_defs', 'outdated', 'spread', 'probabilistic_pct', 'dup_peers', 'doc_stale')
ASSETS = ('.css', '.json', '.html', '.bat', '.cmd', '.ps1', '.sh', '.vbs', '.txt', '.md')
ATTENTION_BANDS = frozenset(('NEEDS_ACTION', 'RISK', 'PRACTICALLY_DEAD'))
LINE_CAP = 450


def catch_rates(repo):
    """Per-area share of probed statements a check caught, shrunk toward the overall rate."""
    from cell_clauses import calibration_readiness, latest_area_probes
    from usefulness import area, wilson
    latest, killed, total = latest_area_probes(repo / PROBES), defaultdict(int), defaultdict(int)
    for area_name, verdict in latest.values():
        killed[area_name] += verdict == 'KILLED'
        total[area_name] += 1
    n, k = sum(total.values()), sum(killed.values())
    sample = dict(scope='LOCAL_HISTORICAL_PROBE_PRIOR', measured=n, killed=k, survived=n-k,
                  sampleInterval=wilson(k, n), independentCalibration=False,
                  calibrationReadiness=calibration_readiness(killed, total))
    if not n:
        return None, sample
    overall = k / n
    return (lambda path: (killed[area(path)] + 5 * overall) / (total[area(path)] + 5)), sample


def fingerprint(repo, commit):
    digest = hashlib.sha256(commit.encode())
    for module in ('cell_report.py', 'doc_vitality.py', 'cell_clauses.py', 'capability_continuity.py'):  # Rebuild on clause edits.
        digest.update((Path(__file__).parent / module).read_bytes())
    for name in EVIDENCE:
        path = repo / name
        digest.update(path.read_bytes() if path.exists() else b'-')
    for path in sorted((repo / PROBES).glob('*.jsonl')):
        digest.update(path.read_bytes())
    return digest.hexdigest()


def cached_report(out, key):
    """Read one matching, byte-bound advisory artifact pair; old or broken caches rebuild."""
    try:
        meta = json.loads(out.with_suffix('.json').read_text(encoding='utf-8'))
        raw = out.read_bytes()
        return (meta, raw) if meta['fingerprint'] == key and isinstance(meta['summary'], dict) and meta['csvSha256'] == hashlib.sha256(raw).hexdigest() else (None, None)
    except (OSError, ValueError, KeyError, TypeError):
        return None, None


def asset_estimate(r):
    """Assets and scripts DEX cannot parse have no statement sites: a referenced one gets the referenced-code prior."""
    from freshness_estimate import band, prior
    base, basis = prior(r['evidence'].get('referenceContext'), {}, r['path'], r.get('category', ''))
    if basis != 'referenced':  # Data is often loaded by a built path (country-geography/${code}.json): unknown, not dead.
        return {}
    percent = round(100 * base, 2)
    return dict(percent=percent, band=band(percent), evidenceLevel='THIN', priorBasis=basis)


def observed_reads(repo, total):
    """Files a passing observed check read or executed. A check touching a quarter of the repository walks
    it (hygiene, asset graphs): that is a scan, not a consumer, so it supplies no evidence of life."""
    try:
        checks = json.loads((Path(repo) / EVIDENCE[1]).read_text()).get('checks', {})
    except (OSError, ValueError):
        return set()
    return {p for c in checks.values() if c.get('exit') == 0 and len(c.get('files', {})) <= total / 4
            for p in c.get('files', {})}


def observed_estimate():
    from freshness_estimate import PRIORS, band
    percent = round(100 * PRIORS['referenced'], 2)
    return dict(percent=percent, band=band(percent), evidenceLevel='THIN', priorBasis='observed-read')


def probabilistic(r, text, dup):
    lines = sum(1 for line in text.split('\n') if line.strip())
    evidence = r.get('evidence', {})
    defined, unused = evidence.get('topLevelDefinitions') or 0, evidence.get('unusedCandidateCount') or 0
    basis = (r.get('estimate') or {}).get('priorBasis', '')
    from advisory_source import DEPRECATION  # Outdated Code: the author marked it, read with DEX's existing pattern.
    is_test = r.get('category') == 'test-candidate'
    marked = 0 if (is_test or '/vendor/' in r['path']) else sum(1 for line in text.split('\n') if DEPRECATION.match(line))
    outdated = ('deprecated:%d' % marked if marked else
                'yes' if basis == 'compatibility-alias' or '/legacy/' in '/' + r['path'] else '')
    dup_share = min(dup.get('duplicatedLines', 0) / lines, 1) if lines else 0
    unused_share = min(unused, defined) / defined if defined else 0
    return dict(lines=lines, dup_lines=dup.get('duplicatedLines', ''), unused_defs=unused or '',
                outdated=outdated, spread='yes' if dup.get('peerCount', 0) >= 2 else '',
                probabilistic_pct=round(100 * (1 - dup_share) * (1 - unused_share), 1))


def overlap_reading(snap, dups):
    """Reuse the exact analyzer rows and the same review states as dex leads."""
    from leads import candidates, overlap_evidence, overlap_summary
    evidence = overlap_evidence(snap, dups)
    return overlap_summary(list(candidates(snap, evidence)), evidence, None, limit=3)

def documentation_reading(docs, markdown_files):
    return dict(scope='CHECKABLE_WRITTEN_REFERENCES_ONLY', markdownFiles=markdown_files,
                measuredDocuments=len(docs), checkableReferences=sum(d['refs'] for d in docs.values()),
                staleReferences=sum(len(d['stale']) for d in docs.values()))

def _num(value):
    return float(value) if value not in ('', None) else None


def area_rollup(rows):
    """Per-subsystem health summary reusing usefulness.area(path)."""
    from usefulness import area
    buckets = defaultdict(list)
    for r in rows:
        buckets[area(r['cell'])].append(r)
    rollup = {}
    for name, items in sorted(buckets.items()):
        scored = [r for r in items if _num(r.get('fresh_pct')) is not None]
        code = [r for r in scored if int(r.get('sites') or 0)]
        sites = sum(int(r['sites']) for r in code) or 1
        lines = sum(int(r.get('lines') or 0) for r in scored) or 1
        w = lambda r: int(r.get('sites') or 0) or int(r.get('lines') or 0) or 1
        g_rows = [r for r in code if _num(r.get('guarded_pct')) is not None]
        rollup[name] = dict(
            cells=len(items), scored=len(scored), unscored=len(items) - len(scored),
            fresh=round(sum(_num(r['fresh_pct']) * w(r) for r in scored) / (sum(w(r) for r in scored) or 1), 1) if scored else None,
            probabilistic=round(sum(_num(r['probabilistic_pct']) * (int(r.get('lines') or 0) or 1) for r in scored
                                    if _num(r.get('probabilistic_pct')) is not None) / lines, 1) if scored else None,
            ran=round(sum((_num(r.get('ran_pct')) or 0) * int(r['sites']) for r in code) / sites, 1) if code else None,
            guarded=round(sum(_num(r['guarded_pct']) * int(r['sites']) for r in g_rows) / sites, 1) if g_rows else None,
            dupCells=sum(1 for r in items if r.get('dup_lines') not in ('', None, 0, '0')),
            outdatedCells=sum(1 for r in items if r.get('outdated')),
            spreadCells=sum(1 for r in items if r.get('spread')),
            needsAttention=sum(1 for r in items if r.get('band') in ATTENTION_BANDS))
    return rollup


def worst_cells(rows, limit, area_name=None):
    """Lowest-health and investigation-needed cells, breaking ties by operational criticality."""
    from cell_clauses import CRITICALITY_ORDER, criticality
    from usefulness import area
    pool = [r for r in rows if (not area_name or area(r['cell']) == area_name) and _num(r.get('fresh_pct')) is not None]
    pool.sort(key=lambda r: (_num(r['fresh_pct']), CRITICALITY_ORDER.get(r.get('criticality') or criticality(r['cell']), 2),
                             _num(r.get('probabilistic_pct')) or 100.0, -(int(r.get('dup_lines') or 0)), r['cell']))
    return pool[:limit]


def history_path(out):
    return Path(out).with_name('history.jsonl')


def load_history(out):
    path = history_path(out)
    if not path.exists():
        return []
    entries = []
    for line in path.read_text(encoding='utf-8').splitlines():
        try:
            if line.strip():
                entries.append(json.loads(line))
        except ValueError:
            pass
    return entries


def record_history(out, key, summary):
    """Append one compact trend snapshot when the commit or evidence fingerprint changes."""
    entries = load_history(out)
    if entries and entries[-1].get('fingerprint') == key and entries[-1].get('commit') == summary['commit']:
        return entries
    parts = summary['parts']
    entry = dict(at=datetime.now(timezone.utc).isoformat(timespec='seconds'), commit=summary['commit'],
                 fingerprint=key, cells=summary['cells'], scored=summary['scored'],
                 unscored=summary['bands'].get('UNSCORED', 0), life=parts['life'], meanLife=parts.get('meanLife'),
                 probabilistic=parts['probabilistic'], meanProbabilistic=parts.get('meanProbabilistic'),
                 ran=summary['ran'], testVitality=parts['testVitality'], dexterity=summary['dexterity'],
                 docVitality=summary['docVitality'], dupCells=summary['dupCells'],
                 outdatedCells=summary['outdatedCells'], spreadCells=summary['spreadCells'], probes=summary['probes'])
    path = history_path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8') as fh:
        fh.write(json.dumps(entry, sort_keys=True) + '\n')
    entries.append(entry)
    return entries


def trend_delta(entries):
    if len(entries) < 2:
        return None
    prev, curr = entries[-2], entries[-1]
    diff = lambda k: (round(curr[k] - prev[k], 1)
                      if curr.get(k) is not None and prev.get(k) is not None else None)
    return dict(previousCommit=prev['commit'][:8], previousAt=prev.get('at'),
                life=diff('life'), probabilistic=diff('probabilistic'), ran=diff('ran'),
                testVitality=diff('testVitality'), dexterity=diff('dexterity'),
                unscored=diff('unscored'), dupCells=diff('dupCells'))


def cell_profile(repo, commit, rows, target):
    """Unified cellular profile: permanent identity, size, clauses, consumers and tests."""
    from checkout_discovery import CheckoutView
    from living_identity import derive
    from usefulness import area
    norm = target.replace('\\', '/').removeprefix('./')
    match = next((r for r in rows if r['cell'] == norm), None)
    if match is None:
        raise ValueError(f'Cell not found in snapshot: {norm}')
    ledger, _ = derive(repo, commit)
    ident = next((rec for rec in ledger['records'] if rec['path'] == norm and rec['state'] == 'active'), None)
    view = CheckoutView(repo, commit)
    desc = view.describe(view.paths[norm], 5) if norm in view.paths else {}
    counts = desc.get('counts', {})
    as_int = lambda k: int(match[k]) if match.get(k) not in ('', None) else 0
    from cell_clauses import criticality, functional_participation
    part = functional_participation(view, norm)
    return dict(
        cell=norm, dexId=ident['id'] if ident else None, born=ident['born'][:12] if ident else None,
        area=area(norm), participatesIn=part['participatesIn'], multiSystem=part['multiSystem'],
        crossSystemConsumers=part['crossSystemConsumers'], dependencyAreas=part['dependencyAreas'],
        entryContexts=part['entryContexts'], criticality=match.get('criticality') or criticality(norm),
        state=match['state'], band=match['band'],
        lines=as_int('lines') if match.get('lines') not in ('', None) else None, lineCap=LINE_CAP,
        freshPct=_num(match.get('fresh_pct')), evidence=match.get('evidence', ''), basis=match.get('basis', ''),
        sites=as_int('sites'), ranPct=_num(match.get('ran_pct')), guardedPct=_num(match.get('guarded_pct')),
        probabilisticPct=_num(match.get('probabilistic_pct')), dupLines=as_int('dup_lines'),
        dupPeers=match.get('dup_peers', '').split() if match.get('dup_peers') else [],
        unusedDefs=as_int('unused_defs'), outdated=match.get('outdated', ''), spread=bool(match.get('spread')),
        docStale=match.get('doc_stale', '').split() if match.get('doc_stale') else [],
        consumers=counts.get('consumers', 0), tests=counts.get('tests', 0),
        candidateTests=[t['path'] for t in desc.get('candidateTests', ())])


def build(repo, ref, parser_path):
    from analyzer_evidence import duplicates
    from freshness import Snapshot, report
    from freshness_estimate import band
    snap = Snapshot(repo, ref)
    fresh = report(argparse.Namespace(repo=repo, ref=ref, path=None, file=None, folder=None, function=None,
                                      worst=None, lowest=None, observations=None, export_observations=None,
                                      flow_parser=parser_path, summary=False, json=True), snap=snap)
    from doc_vitality import measure_all
    dups = duplicates(snap)
    retired = [r['path'] for r in json.loads(snap.text.get('tools/dex/retirements.json', '{}')).get('retired', [])]
    markdown = [p for p in snap.by_path if p.endswith('.md')]
    docs = measure_all(repo, markdown, snap.text, list(snap.by_path), retired)
    doc_evidence = documentation_reading(docs, len(markdown))
    rate, probe_sample = catch_rates(repo)
    overlap = overlap_reading(snap, dups)
    reads = observed_reads(repo, len(snap.by_path))
    rows = []
    for r in fresh['rows']:
        e, d = r.get('estimate') or {}, dups.get(r['path'], {})
        doc = docs.get(r['path'])
        if not e and doc:
            e = r['estimate'] = dict(percent=doc['percent'], band=band(doc['percent']), evidenceLevel='DOC_REFERENCES',
                                     priorBasis='documentation-references')
        if not e and (r['path'].endswith(ASSETS) or r['path'].startswith('tools/hooks/')):
            e = r['estimate'] = asset_estimate(r)
        if not e and r['path'] in reads:  # Read by a passing check that is not a repository walk.
            e = r['estimate'] = observed_estimate()
        ran = r['observed'] / r['sites'] if r.get('sites') else None
        from cell_clauses import criticality
        row = dict(cell=r['path'], criticality=criticality(r['path'], r.get('category', '')),
                   state=r['state'], fresh_pct=e.get('percent', ''),
                   band=e.get('band', 'UNSCORED'), evidence=e.get('evidenceLevel', ''),
                   basis=e.get('priorBasis', ''), sites=r.get('sites', 0),
                   ran_pct='' if ran is None else round(100 * ran, 1),
                   guarded_pct='' if ran is None or rate is None else round(100 * ran * rate(r['path']), 1),
                   dup_peers=' '.join(p['path'] for p in d.get('peers', [])),
                   doc_stale=' '.join(doc['stale']) if doc else '')
        if e:
            row.update(probabilistic(r, snap.text.get(r['path'], ''), d))
        rows.append(row)
    scored = [r for r in rows if r['fresh_pct'] != '']
    code = [r for r in scored if r['sites']]
    sites = sum(r['sites'] for r in code) or 1
    lines = sum(r['lines'] for r in scored) or 1
    by_sites = lambda key: round(sum((r[key] or 0) * r['sites'] for r in code if r[key] != '') / sites, 1)
    life = round(sum(r['fresh_pct'] * (r['sites'] or r['lines']) for r in scored) /
                 (sum(r['sites'] or r['lines'] for r in scored) or 1), 1)
    mean_life = round(sum(r['fresh_pct'] for r in scored) / len(scored), 1) if scored else None
    prob = round(sum(r['probabilistic_pct'] * r['lines'] for r in scored) / lines, 1)
    mean_prob = round(sum(r['probabilistic_pct'] for r in scored) / len(scored), 1) if scored else None
    guarded = by_sites('guarded_pct') if rate else None
    direct_cells = sum(1 for r in scored if (r.get('ran_pct') not in ('', None, 0, 0.0)
                                             or r.get('evidence') == 'DOC_REFERENCES'))
    evidence_cov = round(100 * direct_cells / len(scored), 1) if scored else 0.0
    bands = defaultdict(int)
    for r in rows:
        bands[r['band']] += 1
    dup_cells = sum(1 for r in rows if r.get('dup_lines') not in ('', None))
    outdated_cells = sum(1 for r in rows if r.get('outdated'))
    spread_cells = sum(1 for r in rows if r.get('spread'))
    attention = dict(nearDead=bands.get('PRACTICALLY_DEAD', 0), risk=bands.get('RISK', 0),
                     needsAction=bands.get('NEEDS_ACTION', 0), unscored=bands.get('UNSCORED', 0),
                     dupCells=dup_cells, outdatedCells=outdated_cells, spreadCells=spread_cells,
                     staleDocRefs=doc_evidence['staleReferences'])
    parts = dict(life=life, meanLife=mean_life, probabilistic=prob, meanProbabilistic=mean_prob,
                 testVitality=guarded)
    from cell_clauses import criticality_summary, interconnectivity_summary
    from capability_continuity import summarize as capability_summary
    areas = area_rollup(rows)
    cap, inter = capability_summary(repo, snap, areas), interconnectivity_summary(snap)
    summary = dict(schema='eveos.dex.cells.v2', advisory='ADVISORY_ONLY', commit=fresh['commit'], cells=len(rows),
                   scored=len(scored), fresh=life, meanFresh=mean_life, ran=by_sites('ran_pct'), guarded=guarded,
                   evidenceCoverage=evidence_cov, probes=probe_sample['measured'], probeEvidence=probe_sample,
                   overlapEvidence=overlap, bands=dict(sorted(bands.items())), needsAttention=attention,
                   byCriticality=criticality_summary(rows), areas=areas, interconnectivity=inter, capabilityContinuity=cap,
                   dupCells=dup_cells, outdatedCells=outdated_cells, spreadCells=spread_cells,
                   docVitality=round(sum(d['percent'] for d in docs.values()) / len(docs), 1) if docs else None,
                   staleDocRefs=doc_evidence['staleReferences'], docEvidence=doc_evidence,
                   parts=parts, dexterity=None if guarded is None else round((life + prob + guarded) / 3, 1),
                   calibration='band-level agreement with hand labels is recorded in CALIBRATION.md; estimates, not proofs')
    return rows, summary


def arguments(sub):
    p = sub.add_parser('cells', help='Advisory per-cell report: freshness, ran, guarded, duplication (CSV)')
    p.add_argument('--repo', type=Path, default=Path.cwd())
    p.add_argument('--ref', default='HEAD')
    p.add_argument('--flow-parser', type=Path)
    p.add_argument('--out', type=Path, help='CSV path (default data/runtime/dex-cells/cells.csv)')
    p.add_argument('--cell', help='Show full cellular profile (DEX ID, clauses, consumers, tests) for one path')
    p.add_argument('--area', help='Filter summary and worst list to one subsystem area (e.g. js/audioflix)')
    p.add_argument('--worst', type=int, metavar='N', help='Show N lowest-health cells needing attention')
    p.add_argument('--history', action='store_true', help='Show recent historical Dexterity score snapshots')
    p.add_argument('--json', action='store_true', help='Print the summary as JSON')


def cli(args):
    import subprocess
    repo = args.repo.resolve()
    commit = subprocess.run(['git', '-C', str(repo), 'rev-parse', args.ref], capture_output=True, text=True,
                            check=True).stdout.strip()
    out = args.out or repo / OUT / 'cells.csv'
    key = fingerprint(repo, commit)
    cached, raw = cached_report(out, key)
    if cached and cached['summary'].get('commit') == commit:
        summary = cached['summary']
        rows = list(csv.DictReader(io.StringIO(raw.decode('utf-8'), newline='')))
        from capability_continuity import refresh_live; refresh_live(repo, summary)
    else:
        rows, summary = build(repo, args.ref, args.flow_parser)
        out.parent.mkdir(parents=True, exist_ok=True)
        buffer = io.StringIO(newline='')
        writer = csv.DictWriter(buffer, fieldnames=COLUMNS)
        writer.writeheader(); writer.writerows(sorted(rows, key=lambda r: r['cell']))
        raw = buffer.getvalue().encode('utf-8')
        for target, data in ((out, raw), (out.with_suffix('.json'), json.dumps(dict(fingerprint=key, csvSha256=hashlib.sha256(raw).hexdigest(), summary=summary), indent=1).encode('utf-8'))):
            tmp = target.with_name(f'{target.name}.{os.getpid()}.tmp')
            try: tmp.write_bytes(data); os.replace(tmp, target)
            finally: tmp.unlink(missing_ok=True)
    history = record_history(out, key, summary)
    if getattr(args, 'cell', None):
        profile = cell_profile(repo, commit, rows, args.cell)
        if args.json:
            print(json.dumps(profile, sort_keys=True))
            return
        from cell_clauses import format_cell_profile
        print('\n'.join(format_cell_profile(profile, LINE_CAP)))
        return
    if getattr(args, 'history', False):
        recent = history[-10:]
        if args.json:
            print(json.dumps(recent, sort_keys=True)); return
        print(f"DEX_HISTORY {len(recent)} of {len(history)} snapshots:")
        for h in recent:
            print(f"  {h['at']} {h['commit'][:8]} dex={h['dexterity']} life={h['life']} prob={h['probabilistic']} "
                  f"ran={h['ran']}% tv={h['testVitality']} unscored={h['unscored']} probes={h['probes']}")
        return
    area_name, worst_n = getattr(args, 'area', None), getattr(args, 'worst', None)
    if area_name or worst_n:
        area_stats = summary.get('areas', {}).get(area_name) if area_name else None
        if area_name and area_stats is None:
            raise ValueError(f'Unknown area {area_name!r}; known: {", ".join(sorted(summary.get("areas", {}))[:10])}')
        picks = worst_cells(rows, worst_n or 10, area_name=area_name)
        if args.json:
            print(json.dumps(dict(commit=summary['commit'], area=area_name, areaSummary=area_stats, worst=picks), sort_keys=True))
            return
        if area_stats:
            print(f"DEX_AREA {area_name}: cells={area_stats['cells']} scored={area_stats['scored']} "
                  f"fresh={area_stats['fresh']}% prob={area_stats['probabilistic']}% ran={area_stats['ran']}% "
                  f"guarded={area_stats['guarded']}% attention={area_stats['needsAttention']}")
        for r in picks:
            print(f"  {r['band']:<16} fresh={r['fresh_pct']}% prob={r['probabilistic_pct']}% "
                  f"ran={r['ran_pct'] or '-'}% dup={r['dup_lines'] or 0} {r['cell']}")
        return
    delta = trend_delta(history)
    if args.json:
        print(json.dumps(dict(summary, trend=delta) if delta else summary, sort_keys=True)); return
    parts, score = summary['parts'], summary['dexterity']
    print(f"DEX_DEXTERITY {score if score is not None else 'UNMEASURED'} = mean(life {parts['life']} [mean {parts.get('meanLife')}], "
          f"probabilistic {parts['probabilistic']} [mean {parts.get('meanProbabilistic')}], testVitality {parts['testVitality']}) advisory, {summary['commit'][:8]}")
    print(f"DEX_CELLS cells={summary['cells']} scored={summary['scored']} ran={summary['ran']}% "
          f"evidenceCov={summary.get('evidenceCoverage')}% dupCells={summary['dupCells']} "
          f"spreadCells={summary['spreadCells']} outdatedCells={summary['outdatedCells']} bands={summary['bands']} csv={out}")
    if delta:
        print(f"DEX_TREND vs {delta['previousCommit']}: dex={delta['dexterity']} life={delta['life']} "
              f"ran={delta['ran']}% tv={delta['testVitality']} unscored={delta['unscored']}")
    docs = summary['docEvidence']
    print(f"DEX_DOCUMENTATION_VITALITY {summary['docVitality']} measuredDocs={docs['measuredDocuments']}/"
          f"{docs['markdownFiles']} references={docs['checkableReferences']} stale={docs['staleReferences']}")
    sample = summary['probeEvidence']
    if sample['measured']:
        print(f"DEX_PROBE_SAMPLE killed={sample['killed']}/{sample['measured']} "
              f"sampleInterval={sample['sampleInterval']} (local historical prior; not score confidence)")
    else:
        print('DEX_PROBE_SAMPLE UNMEASURED (no local behavioral probe sample)')
    overlap = summary['overlapEvidence']
    print(f"DEX_OVERLAP visiblePairs={overlap['currentVisiblePairs']} states={overlap['currentStates']} "
          f"historicalReviews={overlap['historicalConsolidationContexts']} semanticBurden=UNKNOWN")
    from cell_clauses import format_clauses
    for line in format_clauses(summary): print(line)
    if cap := summary.get('capabilityContinuity'):
        from capability_continuity import format_summary
        for line in format_summary(cap): print(line)


COMMAND = 'cells'
