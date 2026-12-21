"""Share runtime freshness observations across machines.

Smoke receipts stay in each checkout's ignored data/runtime folder, so readings differ by
machine. export() writes the verified hits and proven effects per file, bound to each file's
blob revision. merge() adds a bundle's observations only for files whose revision still
matches; changed files fall back to UNKNOWN. A bundle is advisory evidence, never a pass.
"""
import json
from pathlib import Path

from cell_review import sha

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
    data = json.loads(raw)
    if data.get('schema') != SCHEMA:
        raise ValueError('Not a DEX freshness observations bundle')
    digest, accepted, stale = sha(raw), 0, 0
    for path, cell in data['cells'].items():
        entry = snap.by_path.get(path)
        if entry is None or entry.oid != cell['revision']:
            stale += 1
            continue
        row = runtime.setdefault(path, dict(hits=set(), receipts=[], effects={}, controls=[]))
        row['hits'].update(int(n) for n in cell['hits'])
        for n in cell['effects']:
            row['effects'].setdefault(int(n), dict(source='bundle', bundleSha256=digest))
        row.setdefault('receipts', []).append(dict(fixture='bundle', sha256=digest, sites=sorted(cell['hits'])))
        accepted += 1
    return dict(accepted=accepted, stale=stale)
