"""Share runtime freshness observations across machines.

A bundle summarizes current local captures. Its statements are useful inspection
leads, but its ordinal lists do not establish execution, a reviewed contrast,
or continuity. Only the original receipt can add measured credit.
"""
import json
from pathlib import Path

from cell_review import sha, unique_fields

SCHEMA = 'eveos.dex.freshness-observations.v1'


def export(out, commit, runtime, revisions):
    cells = {}
    for path, row in sorted(runtime.items()):
        receipts = [r for r in row.get('receipts', []) if r.get('continuity') == 'CURRENT_CAPTURE'
                    and r.get('captureCommit') == commit]
        hits = {n for receipt in receipts for n in receipt['sites']}
        effects = {n for receipt in receipts for n in receipt.get('verifiedEffects', [])}
        if path in revisions and hits:
            cells[path] = dict(revision=revisions[path], hits=sorted(hits), effects=sorted(effects & hits),
                               fixtures=sorted({r['fixture'] for r in receipts}))
    data = dict(schema=SCHEMA, commit=commit, cells=cells)
    Path(out).write_text(json.dumps(data, sort_keys=True, indent=1) + '\n', encoding='utf-8')
    return dict(cells=len(cells))


def merge(runtime, snap, bundle):
    raw = Path(bundle).read_bytes()
    data = json.loads(raw, object_pairs_hook=unique_fields)
    if not isinstance(data, dict) or data.get('schema') != SCHEMA or not isinstance(data.get('cells'), dict):
        raise ValueError('Not a DEX freshness observations bundle')
    if not isinstance(data.get('commit'), str):
        raise ValueError('Shared observations require a commit')
    digest, accepted, stale = sha(raw), [], 0
    for path, cell in data['cells'].items():
        if not isinstance(cell, dict) or not isinstance(cell.get('revision'), str):
            raise ValueError('Invalid freshness cell')
        entry = snap.by_path.get(path)
        if data['commit'] != snap.commit or entry is None or entry.oid != cell['revision']:
            stale += 1
            continue
        for key in ('hits', 'effects'):
            values = cell.get(key)
            if (not isinstance(values, list) or any(type(n) is not int or n < 1 for n in values)
                    or len(set(values)) != len(values)):
                raise ValueError('Expected distinct positive statement ordinals')
        if not set(cell['effects']).issubset(cell['hits']):
            raise ValueError('A shared effect needs a matching hit in the same bundle')
        accepted.append((path, cell))
    # Validate the entire import before changing any in-memory evidence.
    for path, cell in accepted:
        row = runtime.setdefault(path, dict(hits=set(), receipts=[], effects={}, controls=[]))
        row['receipts'].append(dict(fixture='bundle', sha256=digest, captureCommit=data['commit'],
                                    continuity='REPORTED_ONLY', reportedSites=sorted(cell['hits']),
                                    reportedEffects=sorted(cell['effects'])))
    return dict(accepted=len(accepted), stale=stale)
