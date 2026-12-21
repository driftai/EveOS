"""Living cell identity, derived from Git history instead of stored.

A cell's ID is uuid5(NAMESPACE, birth commit + NUL + birth path): unrelated cells can never
share one, so nothing has to be reserved. Edits keep the ID. An exact rename (Git R100) keeps
it too. Git's own rename similarity below 100 is a suggestion: a person confirms it in
lineage_decisions.json, which holds only those decisions. A deleted cell leaves a tombstone for
TOMBSTONE_DAYS, then drops out; Git keeps the history. The result is a draft ledger
(DRAFT_NOT_ISSUED) that awareness, interconnectivity and the registry already read.
Nothing here issues identities.
"""
import argparse
import json
from pathlib import Path
import uuid

from identity import NAMESPACE
from ledger import SCHEMA, validate
from snapshot import git, snapshot

COMMAND = 'identity'
DECISIONS = 'tools/dex/lineage_decisions.json'
TOMBSTONE_DAYS = 90


def cell_id(commit, path):
    return str(uuid.uuid5(NAMESPACE, commit + '\0' + path))


def load_decisions(repo, commit):
    if not git(repo, 'ls-tree', commit, '--', DECISIONS).strip():
        return {}, {}
    raw = git(repo, 'show', f'{commit}:{DECISIONS}')
    data = json.loads(raw)
    if data.get('schema') != 'eveos.dex.lineage-decisions.v1':
        raise ValueError('Unsupported lineage decisions schema')
    continues = {(d['commit'], d['path']): d['from'] for d in data.get('continues', [])}
    derived = {(d['commit'], d['path']): list(d['parents']) for d in data.get('derivedFrom', [])}
    return continues, derived


def history(repo, commit):
    """First-parent change list, oldest first: [(commit, time, [(status, old, new)])]."""
    out = git(repo, '-c', 'core.quotepath=off', 'log', '--first-parent', '--diff-merges=first-parent',
              '--root', '-M', '--name-status', '--reverse', '--format=@%H %ct', commit).decode('utf-8')
    commits = []
    for line in out.splitlines():
        if line.startswith('@'):
            sha, stamp = line[1:].split()
            commits.append((sha, int(stamp), []))
        elif line.strip():
            parts = line.split('\t')
            if any(p.startswith('"') for p in parts[1:]):
                raise ValueError('Quoted path in history: ' + line)
            status = parts[0]
            old, new = (parts[1], parts[2]) if status[0] in 'RC' else (parts[1], parts[1])
            commits[-1][2].append((status, old, new))
    return commits


def derive(repo, ref='HEAD', *, now=None):
    head, tree, entries = snapshot(repo, ref)
    continues, derived = load_decisions(repo, head)
    live, retired, suggestions = {}, {}, []
    head_time = None
    for sha, stamp, changes in history(repo, head):
        head_time = stamp
        gone = {}
        for status, old, new in changes:
            if status[0] in 'DR' and old in live:
                gone[old] = live.pop(old)
        for status, old, new in changes:
            if status[0] == 'D':
                if old in gone:
                    retired[gone[old]['id']] = dict(gone[old], path=old, retiredIn=sha, retiredAt=stamp)
                continue
            if status[0] not in 'AR':
                continue
            source = continues.get((sha, new))
            if status[0] == 'R' and (status == 'R100' or source == old):
                live[new] = gone.pop(old)
                continue
            if source is not None:
                if source not in gone:
                    raise ValueError(f'Decision continues {new} from {source}, which {sha[:12]} did not remove')
                live[new] = gone.pop(source)
                continue
            record = dict(id=cell_id(sha, new), born=sha)
            parents = derived.get((sha, new))
            if parents:
                ids = [(live.get(p) or gone.get(p) or {}).get('id') for p in parents]
                if not all(ids):
                    raise ValueError(f'Derived parents of {new} are not cells at {sha[:12]}')
                record['parents'] = sorted(ids)
            live[new] = record
            if status[0] == 'R':
                suggestions.append(dict(commit=sha, path=new, priorPath=old, similarity=int(status[1:] or 0),
                                        priorId=gone[old]['id'], id=record['id']))
        for path, record in gone.items():
            retired[record['id']] = dict(record, path=path, retiredIn=sha, retiredAt=stamp)
    paths = {e.path for e in entries}
    if set(live) != paths:
        missing = sorted(paths ^ set(live))[:5]
        raise ValueError('History does not cover the snapshot (shallow clone?): ' + ', '.join(missing))
    horizon = (now if now is not None else head_time) - TOMBSTONE_DAYS * 86400
    records = [dict(live[e.path], path=e.path, oid=e.oid, mode=e.mode, state='active') for e in entries]
    tombstones = []
    for record in retired.values():
        if record['retiredAt'] < horizon:
            continue
        row = git(repo, 'ls-tree', record['retiredIn'] + '^', '--', record['path']).decode().split()
        mode, oid = (row[0], row[2]) if row else ('100644', '0' * 40)
        tombstones.append(dict(id=record['id'], path=record['path'], born=record['born'], oid=oid, mode=mode,
                               state='retired', retired=record['retiredIn'], retiredAt=record['retiredAt'],
                               **({'parents': record['parents']} if record.get('parents') else {})))
    live_ids = {r['id'] for r in records}
    open_suggestions = [s for s in suggestions if s['id'] in live_ids and s['path'] in paths]
    ledger = validate(dict(schema=SCHEMA, status='DRAFT_NOT_ISSUED', commit=head, tree=tree,
                           records=sorted(records + tombstones, key=lambda r: r['id'])))
    return ledger, open_suggestions


def arguments(sub):
    cmd = sub.add_parser('identity', help='Living cell identities derived from Git (draft, never issued)')
    cmd.add_argument('--repo', type=Path, default=Path.cwd())
    cmd.add_argument('--ref', default='HEAD')
    cmd.add_argument('--path', help='Show one cell')
    cmd.add_argument('--out', type=Path, help='Write the draft ledger for awareness/interconnectivity')
    cmd.add_argument('--json', action='store_true')


def cli(args):
    ledger, suggestions = derive(args.repo, args.ref)
    if args.out:
        args.out.write_text(json.dumps(ledger, sort_keys=True, separators=(',', ':')), encoding='utf-8')
    active = [r for r in ledger['records'] if r['state'] == 'active']
    tombstones = [r for r in ledger['records'] if r['state'] == 'retired']
    if args.path:
        rows = [r for r in ledger['records'] if r['path'] == args.path]
        print(json.dumps(rows, indent=1, sort_keys=True))
        return
    if args.json:
        print(json.dumps(dict(commit=ledger['commit'], cells=len(active), tombstones=len(tombstones),
                              suggestions=suggestions), sort_keys=True))
        return
    print('DEX identity', ledger['commit'][:12], 'cells', len(active), 'tombstones', len(tombstones),
          'rename suggestions', len(suggestions), '(draft, not issued)')
    for s in suggestions:
        print(f"  {s['similarity']}% {s['priorPath']} -> {s['path']} at {s['commit'][:12]}")
