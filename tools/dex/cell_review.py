"""Assess exact reviewed units and preserve unknowns in DEX admission evidence."""
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re

from ledger import validate
from ledger_genesis import canonical
from snapshot import snapshot

SCHEMA = 'eveos.dex.independent-cell-review.v1'
CLAUSES = {
    'dead-file', 'dead-code', 'documentation-vitality', 'structural-hygiene',
    'test-vitality', 'dup-code', 'outdated-code', 'categorization',
    'fragmentation', 'contract-divergence',
}
CRITICALITY = {'critical', 'high', 'normal', 'low', 'unreviewed'}
MAX_REVIEW_BYTES = 20 * 1024 * 1024
ARTIFACT_NAME = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,159}')
HEX = re.compile(r'[0-9a-f]{64}')


def require(condition, error):
    if not condition:
        raise ValueError(error)


def sha(raw):
    return sha256(raw).hexdigest()


def read_bounded(path):
    require(path.is_file() and not path.is_symlink() and path.resolve() == path.absolute(),
            'Witness must be a regular file inside its evidence directory')
    with path.open('rb') as stream:
        raw = stream.read(MAX_REVIEW_BYTES + 1)
    require(len(raw) <= MAX_REVIEW_BYTES, 'Review artifact exceeds bounded size')
    return raw


def unique_fields(pairs):
    obj = {}
    for key, value in pairs:
        require(key not in obj, 'Duplicate review field')
        obj[key] = value
    return obj


def trusted_review(directory, expected_hash):
    """Read only explicitly pinned, independently supplied review and witnesses."""
    require(isinstance(expected_hash, str) and HEX.fullmatch(expected_hash), 'Exact review digest required')
    directory = directory.resolve()
    raw = read_bounded(directory/'review.json')
    require(sha(raw) == expected_hash, 'Independent review digest mismatch')
    review = json.loads(raw, object_pairs_hook=unique_fields)
    require(review.get('schema') == SCHEMA, 'Unsupported review schema')
    witnesses = review['witnesses']
    require(isinstance(witnesses, dict) and 0 < len(witnesses) <= 64, 'Invalid witness inventory')
    require(all(ARTIFACT_NAME.fullmatch(name) and name != 'review.json' for name in witnesses), 'Invalid witness path')
    for name, expected in witnesses.items():
        require(sha(read_bounded(directory/name)) == expected, 'Independent witness hash mismatch')
    return review


def percent(numerator, denominator):
    return round(100 * numerator / denominator, 4) if denominator else None


def measure(clause):
    require(set(clause) == {'kind', 'unit', 'pass', 'fail', 'unknown', 'witness'},
            'Unsupported clause evidence shape')
    require(clause['kind'] in CLAUSES and isinstance(clause['unit'], str)
            and ARTIFACT_NAME.fullmatch(clause['unit']), 'Unknown clause or unit')
    counts = [clause[name] for name in ('pass','fail','unknown')]
    require(all(type(n) is int and 0 <= n <= 100000000 for n in counts), 'Invalid unit count')
    passed, failed, unknown = counts
    eligible, observed = sum(counts), passed+failed
    require(eligible > 0, 'Empty scope cannot prove an assessment')
    return {
        **clause, 'eligible': eligible, 'observed': observed,
        'confidence': 'COMPLETE_REVIEWED_SCOPE' if unknown == 0 else 'PARTIAL_REVIEWED_SCOPE' if observed else 'UNKNOWN_SCOPE',
        'observedPercent': percent(passed, observed),
        'coveragePercent': percent(observed, eligible),
        'lowerPercent': percent(passed, eligible),
        'upperPercent': percent(passed+unknown, eligible),
    }


def summarize(groups):
    reports = []
    for (kind, unit), rows in sorted(groups.items()):
        passed = sum(row['pass'] for row in rows)
        eligible = sum(row['eligible'] for row in rows)
        observed = sum(row['observed'] for row in rows)
        lower = sum(row['lowerPercent'] for row in rows)
        upper = sum(row['upperPercent'] for row in rows)
        unknown = eligible-observed
        reports.append(dict(kind=kind, unit=unit, cells=len(rows), eligible=eligible, observed=observed,
                            unknown=unknown, failed=observed-passed,
                            denominatorWeightedRange=[percent(passed,eligible),percent(passed+unknown,eligible)],
                            equalCellWeightRange=[round(lower/len(rows),4),round(upper/len(rows),4)]))
    return reports


def assess(entries, ledger, review, review_hash):
    validate(ledger)
    require((review['commit'],review['tree']) == (ledger['commit'],ledger['tree']), 'Review snapshot mismatch')
    records = {item['id']:item for item in ledger['records'] if item['state']=='active'}
    exact = {e.path:(e.mode,e.oid) for e in entries}
    require({item['path']:(item['mode'],item['oid']) for item in records.values()} == exact,
            'Ledger does not cover the exact active tree')
    evidence = review['cells']
    supplied = {row['id']:row for row in evidence}
    require(len(supplied) == len(evidence) and supplied.keys() <= records.keys(), 'Duplicate or foreign review ID')
    rows, groups, hold_counts = [], defaultdict(list), Counter()
    for cell_id, record in sorted(records.items()):
        assessments, states = {}, {}
        row = supplied.get(cell_id)
        criticality = 'unreviewed'
        if row is not None:
            require((row['path'],row['mode'],row['revision']) == (record['path'],record['mode'],record['oid']),
                    'Stale cell review')
            criticality = row['criticality']
            require(criticality in CRITICALITY, 'Unsupported criticality')
            for clause in row['clauses']:
                kind = clause['kind']
                require(kind not in assessments and clause['witness'] in review['witnesses'],
                        'Duplicate clause or missing independent witness')
                observed = measure(clause)
                assessments[kind] = observed
                groups[kind, observed['unit']].append(observed)
        for kind in sorted(CLAUSES):
            result = assessments.get(kind)
            state = ('UNREVIEWED' if result is None else 'INCOMPLETE' if result['unknown'] else
                     'LEGACY_COUNTS_ONLY')
            states[kind] = state
            if state != 'PASS':
                hold_counts[kind,state] += 1
        rows.append(dict(id=cell_id,path=record['path'],mode=record['mode'],revision=record['oid'],
                         criticality=criticality,states=states,assessments=assessments,
                         admission='HELD'))
    report = dict(schema=SCHEMA,commit=ledger['commit'],tree=ledger['tree'],reviewSha256=review_hash,
                  activeCells=len(rows),heldCells=sum(r['admission']=='HELD' for r in rows),
                  criticality=dict(Counter(r['criticality'] for r in rows)),
                  unreviewedCriticalCells=sum(r['criticality']=='critical' and r['admission']=='HELD' for r in rows),
                  clauseHolds=[dict(kind=k,state=s,count=n) for (k,s),n in sorted(hold_counts.items())],
                  aggregates=summarize(groups),aggregateScope='LEGACY_REPORTED_UNITS_ONLY',
                  identityIssuance='DRAFT_NOT_ISSUED',
                  publicationQualification='HELD_FOR_INDEPENDENT_ADMISSION')
    return rows,report


def write_assessment_readback(out, rows, report, *, declared_ids=None):
    name = 'reviewed-cells.jsonl'
    if declared_ids is not None:
        chosen = [row for row in rows if row['id'] in declared_ids]
        require({row['id'] for row in chosen} == declared_ids, 'Compact readback omits a declared review cell')
        name = 'reviewed-scoped-cells.jsonl'
        report['artifactScope'] = dict(kind='DECLARED_REVIEW_CELLS_ONLY', rows=len(chosen),
                                       omittedUnclaimedRows=len(rows)-len(chosen))
    else:
        chosen = rows
    output = out/name
    with output.open('xb') as stream:
        for row in chosen:
            stream.write(canonical(row))
    report['artifactHashes'] = {name:sha(output.read_bytes())}
    (out/'summary.json').write_bytes(canonical(report))


def run(repo, ref, ledger_path, review_dir, expected_hash, out, authority_file=None, authority_digest=None, *, flow_parser=None, reviewed_only=False):
    commit,tree,entries = snapshot(repo, ref)
    ledger_raw = read_bounded(ledger_path)
    ledger = json.loads(ledger_raw, object_pairs_hook=unique_fields)
    require((ledger['commit'],ledger['tree']) == (commit,tree), 'Ledger references a different snapshot')
    require((authority_file is None) == (authority_digest is None), 'Authority file and exact digest are required together')
    if authority_file is None:
        require(not reviewed_only, 'Compact readback requires exact independent review authority')
        require(flow_parser is None, 'Source-derived scope requires independent review authority')
        review = trusted_review(review_dir, expected_hash)
        require(review['ledgerSha256'] == sha(ledger_raw), 'Review references a different draft ledger')
        rows,report = assess(entries,ledger,review,expected_hash)
    else:
        from cell_review_policy import assess as assess_pinned, load_review
        scope,review,witnesses = load_review(review_dir.resolve(),expected_hash,authority_file,authority_digest)
        require(review['ledgerSha256'] == sha(ledger_raw), 'Review references a different draft ledger')
        from review_pack_measurement import measure_review_scopes
        measured_scopes = measure_review_scopes(repo,entries,ledger,scope,flow_parser)
        rows,report = assess_pinned(entries,ledger,scope,review,witnesses,measured_scopes=measured_scopes)
        report.update(reviewSha256=expected_hash,scopeSha256=review['scopeSha256'],
                      authoritySha256=authority_digest,reviewer=review['reviewer'],producer=review['producer'])
    out = out.resolve()
    require(not out.is_relative_to(repo.resolve()), 'Assessment output must be outside the checkout')
    out.mkdir(parents=True,exist_ok=False)
    write_assessment_readback(out,rows,report,
                              declared_ids={cell['id'] for cell in review['cells']} if reviewed_only else None)
    print(f"DEX_CELL_REVIEW examined={len(rows)} held={report['heldCells']}")
    return report
