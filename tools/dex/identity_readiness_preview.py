"""Read-only identity placement readiness. Never issues or embeds identities."""
import argparse
from collections import Counter
import json
from pathlib import Path

from cell_review import read_bounded, require, sha, unique_fields
from classification import classify
from scorecard import exact_ledger


def preview(repo, ref, ledger_path, ledger_pin, sidecar_path, sidecar_pin, paths, *, summary_only=False):
    ledger, entries, digest = exact_ledger(repo, ref, ledger_path.resolve())
    require(digest == ledger_pin, 'Draft ledger digest differs')
    raw = read_bounded(sidecar_path.resolve())
    require(sha(raw) == sidecar_pin, 'Draft continuity sidecar digest differs')
    proof = json.loads(raw, object_pairs_hook=unique_fields)
    require((proof['schema'], proof['authority'], proof['physicalPermanentIdsIssued']) ==
            ('machine-spaces-draft-lineage-readback-v1', 'DRAFT_NOT_ISSUED', 0),
            'Not a non-issued draft continuity sidecar')
    require((proof['commit'], proof['tree'], proof['currentLedgerSHA256']) ==
            (ledger['commit'], ledger['tree'], digest), 'Continuity sidecar snapshot differs')
    records = ledger['records']
    require(len({r['id'] for r in records}) == len(records), 'Duplicate draft identity')
    active = {r['path']: r for r in records if r['state'] == 'active'}
    unknown_rows = proof['unknown']
    unknown = {r['path']: r['id'] for r in unknown_rows}
    require(len(active) == len(entries) == proof['active'] and
            len(unknown) == len(unknown_rows) == proof['unknownAncestry'] and
            len(active)-len(unknown) == proof['preservedAuthenticatedDraftIds'] and
            len(records)-len(active) == proof['reservedAuthenticTombstones'] and
            all(p in active and active[p]['id'] == i for p, i in unknown.items()),
            'Continuity population differs from exact draft')
    if summary_only:
        require(not paths, 'Summary cannot select individual paths')
        placement = dict(Counter(classify(e)[2] for e in entries))
        require(placement == proof['placement'], 'Classification differs from pinned draft')
        return dict(schema='eveos.dex.identity-readiness-summary.v1', commit=ledger['commit'],
                    tree=ledger['tree'], ledgerSha256=digest, sidecarSha256=sidecar_pin,
                    activePaths=len(active), retainedDraftAncestry=len(active)-len(unknown),
                    unknownAncestry=len(unknown), historicalLineageReplayed=False,
                    heuristicPlacement=placement, externalReviewPaths=len(active),
                    inlineApprovedPaths=0, permanentIdsIssued=0,
                    approvalState='NOT_APPROVABLE_NO_POSTIMAGE')
    require(1 <= len(paths) <= 64 and len(set(paths)) == len(paths) and
            all(p in active for p in paths), 'Select 1..64 distinct exact tracked paths')
    classifications = {entry.path: classify(entry)[2:] for entry in entries if entry.path in paths}
    items = [dict(path=p, preimageGitBlob=active[p]['oid'], mode=active[p]['mode'],
                  ancestry='UNKNOWN' if p in unknown else 'RETAINED_DRAFT_SIDECAR',
                  disposition='EXTERNAL_REVIEW_ONLY',
                  classification=classifications[p][0], classificationBasis=classifications[p][1],
                  reason='No approved inline-placement safety class for this exact source',
                  postimageGitBlob=None) for p in paths]
    return dict(schema='eveos.dex.identity-readiness-preview.v1', commit=ledger['commit'],
                tree=ledger['tree'], ledgerSha256=digest, sidecarSha256=sidecar_pin,
                continuityBasis='PINNED_EXISTING_DRAFT_NOT_REPLAYED', permanentIdsIssued=0,
                approvalState='NOT_APPROVABLE_NO_POSTIMAGE', items=items)


def arguments(p):
    for name in ('repo', 'ledger', 'sidecar'):
        p.add_argument('--'+name, type=Path, required=True)
    for name in ('ref', 'ledger-sha256', 'sidecar-sha256'):
        p.add_argument('--'+name, required=True)
    shape = p.add_mutually_exclusive_group(required=True)
    shape.add_argument('--path', action='append')
    shape.add_argument('--summary', action='store_true')


def execute(a):
    return preview(a.repo, a.ref, a.ledger, a.ledger_sha256, a.sidecar,
                   a.sidecar_sha256, a.path or (), summary_only=a.summary)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    arguments(p)
    a = p.parse_args()
    try:
        result = execute(a)
    except (ValueError, OSError, KeyError, TypeError) as error:
        p.error(str(error))
    print(json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    main()

