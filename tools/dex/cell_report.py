"""dex cells: one advisory row per cell from evidence DEX already holds; nothing new is run.

Columns: freshness estimate and band (dex freshness), how much of the cell recorded checks ran
(observation store), a rough share guarded by tests (ran x the area's catch rate from `dex useful`
probes, when probe files exist), and duplicated lines (analyzer evidence). Unscored file types
stay unscored. Unknown is never dead. The CSV is rebuilt only when the commit or the evidence
changed, so asking again is free.
"""
from collections import defaultdict
import argparse
import csv
import hashlib
import json
from pathlib import Path

OUT = Path('data/runtime/dex-cells')
PROBES = Path('data/runtime/dex-useful')
EVIDENCE = ('data/runtime/dex-observations/store.json', 'data/runtime/dex-observations/footprints.json')
COLUMNS = ('cell', 'state', 'fresh_pct', 'band', 'evidence', 'basis', 'sites', 'ran_pct', 'guarded_pct',
           'dup_lines', 'dup_peers')


def catch_rates(repo):
    """Per-area share of probed statements a check caught, shrunk toward the overall rate."""
    from usefulness import area
    seen, killed, total = set(), defaultdict(int), defaultdict(int)
    for path in sorted((repo / PROBES).glob('*.jsonl')):
        for row in map(json.loads, path.open()):
            key = (row['path'], row['ordinal'])
            if row['verdict'] in ('KILLED', 'SURVIVED') and key not in seen:
                seen.add(key)
                killed[row['area']] += row['verdict'] == 'KILLED'
                total[row['area']] += 1
    n = sum(total.values())
    if not n:
        return None, 0
    overall = sum(killed.values()) / n
    return (lambda path: (killed[area(path)] + 5 * overall) / (total[area(path)] + 5)), n


def fingerprint(repo, commit):
    digest = hashlib.sha256(commit.encode())
    for name in EVIDENCE:
        path = repo / name
        digest.update(path.read_bytes() if path.exists() else b'-')
    for path in sorted((repo / PROBES).glob('*.jsonl')):
        digest.update(path.read_bytes())
    return digest.hexdigest()


def build(repo, ref, parser_path):
    from analyzer_evidence import duplicates
    from freshness import Snapshot, report
    fresh = report(argparse.Namespace(repo=repo, ref=ref, path=None, file=None, folder=None, function=None,
                                      worst=None, lowest=None, observations=None, export_observations=None,
                                      flow_parser=parser_path, summary=False, json=True))
    dups = duplicates(Snapshot(repo, ref))
    rate, probes = catch_rates(repo)
    rows = []
    for r in fresh['rows']:
        e, d = r.get('estimate') or {}, dups.get(r['path'], {})
        ran = r['observed'] / r['sites'] if r.get('sites') else None
        rows.append(dict(cell=r['path'], state=r['state'], fresh_pct=e.get('percent', ''),
                         band=e.get('band', 'UNSCORED'), evidence=e.get('evidenceLevel', ''),
                         basis=e.get('priorBasis', ''), sites=r.get('sites', 0),
                         ran_pct='' if ran is None else round(100 * ran, 1),
                         guarded_pct='' if ran is None or rate is None else round(100 * ran * rate(r['path']), 1),
                         dup_lines=d.get('duplicatedLines', ''), dup_peers=' '.join(p['path'] for p in d.get('peers', []))))
    scored = [r for r in rows if r['fresh_pct'] != '']
    sites = sum(r['sites'] for r in scored) or 1
    weigh = lambda key: round(sum((r[key] or 0) * r['sites'] for r in scored if r[key] != '') / sites, 1)
    bands = defaultdict(int)
    for r in rows:
        bands[r['band']] += 1
    summary = dict(schema='eveos.dex.cells.v1', advisory='ADVISORY_ONLY', commit=fresh['commit'], cells=len(rows),
                   scored=len(scored), fresh=weigh('fresh_pct'), ran=weigh('ran_pct'),
                   guarded=weigh('guarded_pct') if rate else None, probes=probes, bands=dict(sorted(bands.items())),
                   dupCells=sum(1 for r in rows if r['dup_lines'] != ''),
                   calibration='uncalibrated: estimates, not proven readings')
    return rows, summary


def arguments(sub):
    p = sub.add_parser('cells', help='Advisory per-cell report: freshness, ran, guarded, duplication (CSV)')
    p.add_argument('--repo', type=Path, default=Path.cwd())
    p.add_argument('--ref', default='HEAD')
    p.add_argument('--flow-parser', type=Path)
    p.add_argument('--out', type=Path, help='CSV path (default data/runtime/dex-cells/cells.csv)')
    p.add_argument('--json', action='store_true', help='Print the summary as JSON')


def cli(args):
    import subprocess
    repo = args.repo.resolve()
    commit = subprocess.run(['git', '-C', str(repo), 'rev-parse', args.ref], capture_output=True, text=True,
                            check=True).stdout.strip()
    out = args.out or repo / OUT / 'cells.csv'
    meta = out.with_suffix('.json')
    key = fingerprint(repo, commit)
    cached = json.loads(meta.read_text()) if meta.exists() else {}
    if cached.get('fingerprint') == key and out.exists():
        summary = cached['summary']
    else:
        rows, summary = build(repo, args.ref, args.flow_parser)
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open('w', newline='') as fh:
            writer = csv.DictWriter(fh, fieldnames=COLUMNS)
            writer.writeheader()
            writer.writerows(sorted(rows, key=lambda r: r['cell']))
        meta.write_text(json.dumps(dict(fingerprint=key, summary=summary), indent=1))
    if args.json:
        print(json.dumps(summary, sort_keys=True))
        return
    guarded = f"guarded~{summary['guarded']}%" if summary['guarded'] is not None else 'guarded=unmeasured'
    print(f"DEX_CELLS {summary['commit'][:8]} cells={summary['cells']} scored={summary['scored']} "
          f"fresh~{summary['fresh']}% ran={summary['ran']}% {guarded} dupCells={summary['dupCells']} "
          f"bands={summary['bands']} csv={out}")


COMMAND = 'cells'
