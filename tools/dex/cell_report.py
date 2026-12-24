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
import hashlib
import json
from pathlib import Path

OUT = Path('data/runtime/dex-cells')
PROBES = Path('data/runtime/dex-useful')
EVIDENCE = ('data/runtime/dex-observations/store.json', 'data/runtime/dex-observations/footprints.json')
COLUMNS = ('cell', 'state', 'fresh_pct', 'band', 'evidence', 'basis', 'sites', 'ran_pct', 'guarded_pct',
           'lines', 'dup_lines', 'unused_defs', 'outdated', 'spread', 'probabilistic_pct', 'dup_peers', 'doc_stale')
ASSETS = ('.css', '.json', '.html', '.bat', '.cmd', '.ps1', '.sh', '.vbs', '.txt', '.md')


def catch_rates(repo):
    """Per-area share of probed statements a check caught, shrunk toward the overall rate."""
    from usefulness import area, wilson
    seen, killed, total = set(), defaultdict(int), defaultdict(int)
    for path in sorted((repo / PROBES).glob('*.jsonl')):
        with path.open() as handle:
            for row in map(json.loads, handle):
                key = (row['path'], row['ordinal'])
                if row['verdict'] in ('KILLED', 'SURVIVED') and key not in seen:
                    seen.add(key)
                    killed[row['area']] += row['verdict'] == 'KILLED'
                    total[row['area']] += 1
    n, k = sum(total.values()), sum(killed.values())
    sample = dict(scope='LOCAL_HISTORICAL_PROBE_PRIOR', measured=n, killed=k, survived=n-k,
                  sampleInterval=wilson(k, n), independentCalibration=False)
    if not n:
        return None, sample
    overall = k / n
    return (lambda path: (killed[area(path)] + 5 * overall) / (total[area(path)] + 5)), sample


def fingerprint(repo, commit):
    digest = hashlib.sha256(commit.encode())
    for module in ('cell_report.py', 'doc_vitality.py'):  # A changed report rebuilds even on the same commit.
        digest.update((Path(__file__).parent / module).read_bytes())
    for name in EVIDENCE:
        path = repo / name
        digest.update(path.read_bytes() if path.exists() else b'-')
    for path in sorted((repo / PROBES).glob('*.jsonl')):
        digest.update(path.read_bytes())
    return digest.hexdigest()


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
    marked = 0 if '/vendor/' in r['path'] else sum(1 for line in text.split('\n') if DEPRECATION.match(line))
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

def build(repo, ref, parser_path):
    from analyzer_evidence import duplicates
    from freshness import Snapshot, report
    from freshness_estimate import band
    fresh = report(argparse.Namespace(repo=repo, ref=ref, path=None, file=None, folder=None, function=None,
                                      worst=None, lowest=None, observations=None, export_observations=None,
                                      flow_parser=parser_path, summary=False, json=True))
    from doc_vitality import measure_all
    snap = Snapshot(repo, ref)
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
        if not e and r['path'].endswith(ASSETS):
            e = r['estimate'] = asset_estimate(r)
        if not e and r['path'] in reads:  # Read by a passing check that is not a repository walk.
            e = r['estimate'] = observed_estimate()
        ran = r['observed'] / r['sites'] if r.get('sites') else None
        row = dict(cell=r['path'], state=r['state'], fresh_pct=e.get('percent', ''),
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
    prob = round(sum(r['probabilistic_pct'] * r['lines'] for r in scored) / lines, 1)
    guarded = by_sites('guarded_pct') if rate else None
    bands = defaultdict(int)
    for r in rows:
        bands[r['band']] += 1
    parts = dict(life=life, probabilistic=prob, testVitality=guarded)
    summary = dict(schema='eveos.dex.cells.v2', advisory='ADVISORY_ONLY', commit=fresh['commit'], cells=len(rows),
                   scored=len(scored), fresh=life, ran=by_sites('ran_pct'), guarded=guarded,
                   probes=probe_sample['measured'], probeEvidence=probe_sample, overlapEvidence=overlap,
                   bands=dict(sorted(bands.items())), dupCells=sum(1 for r in rows if r.get('dup_lines') not in ('', None)),
                   outdatedCells=sum(1 for r in rows if r.get('outdated')), spreadCells=sum(1 for r in rows if r.get('spread')),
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


COMMAND = 'cells'
