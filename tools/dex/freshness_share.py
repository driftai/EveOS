"""Share runtime freshness observations across machines.

Smoke receipts stay in each checkout's ignored data/runtime folder, so readings differ by
machine. export() writes the verified hits and proven effects per file, bound to each file's
blob revision. merge() adds a bundle's observations only for files whose revision still
matches; changed files fall back to UNKNOWN. A bundle is advisory evidence, never a pass.
"""
import json
from pathlib import Path

from cell_review import sha, unique_fields

SCHEMA = 'eveos.dex.freshness-observations.v1'


def export(out, commit, runtime, revisions):
    cells = {}
    for path, row in sorted(runtime.items()):
        if path in revisions and (row.get('hits') or row.get('effects')):
            cells[path] = dict(revision=revisions[path], hits=sorted(row.get('hits', ())),
                               effects=sorted(int(n) for n in row.get('effects', {})),
                               fixtures=sorted({r['fixture'] for r in row.get('receipts', []) if 'fixture' in r}))
    data = dict(schema=SCHEMA, commit=commit, cells=cells)
    Path(out).write_text(json.dumps(data, sort_keys=True, indent=1) + '\n', encoding='utf-8')
    return dict(cells=len(cells))


def merge(runtime, snap, bundle):
    raw = Path(bundle).read_bytes()
    data = json.loads(raw, object_pairs_hook=unique_fields)
    if not isinstance(data, dict) or data.get('schema') != SCHEMA or not isinstance(data.get('cells'), dict):
        raise ValueError('Not a DEX freshness observations bundle')
    digest, accepted, stale = sha(raw), [], 0
    for path, cell in data['cells'].items():
        if not isinstance(cell, dict) or not isinstance(cell.get('revision'), str):
            raise ValueError('Invalid freshness cell')
        entry = snap.by_path.get(path)
        if entry is None or entry.oid != cell['revision']:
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
        row['hits'].update(cell['hits'])
        for n in cell['effects']:
            row['effects'].setdefault(n, dict(source='bundle', bundleSha256=digest))
        row.setdefault('receipts', []).append(dict(fixture='bundle', sha256=digest, sites=sorted(cell['hits'])))
    return dict(accepted=len(accepted), stale=stale)
