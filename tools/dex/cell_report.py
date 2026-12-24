"""dex cells: one advisory row per cell from evidence DEX already holds; nothing new is run.

Life Clause: freshness estimate and band (dex freshness); CSS, JSON and HTML get the same
reference prior as code. Test Vitality: how much recorded checks ran (observation store) and a
rough guarded share (ran x the area's catch rate from `dex useful` probe files). Probabilistic
Clause: duplicated lines (analyzer evidence), unused top-level definitions, compatibility or
legacy flags, and spread (one block copied into two or more peers). The Dexterity Score is the
plain mean of the three EveOS-level parts, always printed with them. Unknown is never dead.
The CSV is rebuilt only when the commit or the evidence changed, so asking again is free.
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
           'lines', 'dup_lines', 'unused_defs', 'outdated', 'spread', 'probabilistic_pct', 'dup_peers')
ASSETS = ('.css', '.json', '.html')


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
    digest.update(Path(__file__).read_bytes())  # A changed report rebuilds even on the same commit.
    for name in EVIDENCE:
        path = repo / name
        digest.update(path.read_bytes() if path.exists() else b'-')
    for path in sorted((repo / PROBES).glob('*.jsonl')):
        digest.update(path.read_bytes())
    return digest.hexdigest()


def asset_estimate(r):
    """CSS, JSON and HTML have no statement sites: a referenced one gets the same prior as referenced code."""
    from freshness_estimate import band, prior
    base, basis = prior(r['evidence'].get('referenceContext'), {}, r['path'], r.get('category', ''))
    if basis != 'referenced':  # Data is often loaded by a built path (country-geography/${code}.json): unknown, not dead.
        return {}
    percent = round(100 * base, 2)
    return dict(percent=percent, band=band(percent), evidenceLevel='THIN', priorBasis=basis)


def probabilistic(r, text, dup):
    lines = sum(1 for line in text.split('\n') if line.strip())
    evidence = r.get('evidence', {})
    defined, unused = evidence.get('topLevelDefinitions') or 0, evidence.get('unusedCandidateCount') or 0
    basis = (r.get('estimate') or {}).get('priorBasis', '')
    outdated = basis == 'compatibility-alias' or '/legacy/' in '/' + r['path']
    dup_share = min(dup.get('duplicatedLines', 0) / lines, 1) if lines else 0
    unused_share = min(unused, defined) / defined if defined else 0
    return dict(lines=lines, dup_lines=dup.get('duplicatedLines', ''), unused_defs=unused or '',
                outdated='yes' if outdated else '', spread='yes' if dup.get('peerCount', 0) >= 2 else '',
                probabilistic_pct=round(100 * (1 - dup_share) * (1 - unused_share), 1))


def build(repo, ref, parser_path):
    from analyzer_evidence import duplicates
    from freshness import Snapshot, report
    fresh = report(argparse.Namespace(repo=repo, ref=ref, path=None, file=None, folder=None, function=None,
                                      worst=None, lowest=None, observations=None, export_observations=None,
                                      flow_parser=parser_path, summary=False, json=True))
    snap = Snapshot(repo, ref)
    dups = duplicates(snap)
    rate, probes = catch_rates(repo)
    rows = []
    for r in fresh['rows']:
        e, d = r.get('estimate') or {}, dups.get(r['path'], {})
        if not e and r['path'].endswith(ASSETS):
            e = r['estimate'] = asset_estimate(r)
        ran = r['observed'] / r['sites'] if r.get('sites') else None
        row = dict(cell=r['path'], state=r['state'], fresh_pct=e.get('percent', ''),
                   band=e.get('band', 'UNSCORED'), evidence=e.get('evidenceLevel', ''),
                   basis=e.get('priorBasis', ''), sites=r.get('sites', 0),
                   ran_pct='' if ran is None else round(100 * ran, 1),
                   guarded_pct='' if ran is None or rate is None else round(100 * ran * rate(r['path']), 1),
                   dup_peers=' '.join(p['path'] for p in d.get('peers', [])))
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
    prob = round(sum(r['probabilistic_pct'] * r['lines'] for r in scored) / lines, 1)
    guarded = by_sites('guarded_pct') if rate else None
    bands = defaultdict(int)
    for r in rows:
        bands[r['band']] += 1
    parts = dict(life=life, probabilistic=prob, testVitality=guarded)
    summary = dict(schema='eveos.dex.cells.v2', advisory='ADVISORY_ONLY', commit=fresh['commit'], cells=len(rows),
                   scored=len(scored), fresh=life, ran=by_sites('ran_pct'), guarded=guarded, probes=probes,
                   bands=dict(sorted(bands.items())), dupCells=sum(1 for r in rows if r.get('dup_lines') not in ('', None)),
                   outdatedCells=sum(1 for r in rows if r.get('outdated')), spreadCells=sum(1 for r in rows if r.get('spread')),
                   parts=parts, dexterity=None if guarded is None else round((life + prob + guarded) / 3, 1),
                   calibration='band-level agreement with hand labels is recorded in CALIBRATION.md; estimates, not proofs')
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
    parts, score = summary['parts'], summary['dexterity']
    print(f"DEX_DEXTERITY {score if score is not None else 'UNMEASURED'} = mean(life {parts['life']}, "
          f"probabilistic {parts['probabilistic']}, testVitality {parts['testVitality']}) advisory, {summary['commit'][:8]}")
    print(f"DEX_CELLS cells={summary['cells']} scored={summary['scored']} ran={summary['ran']}% "
          f"dupCells={summary['dupCells']} spreadCells={summary['spreadCells']} outdatedCells={summary['outdatedCells']} "
          f"bands={summary['bands']} csv={out}")


COMMAND = 'cells'
