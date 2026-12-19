"""DEX-2 draft identity ledger: explicit transitions, never automatic issuance."""
from collections import Counter
from graphlib import CycleError, TopologicalSorter
import uuid
from identity import NAMESPACE

SCHEMA = 'eveos.dex.lineage-draft.v1'


def valid_path(path):
    return (isinstance(path, str) and path and not path.startswith('/')
            and '\\' not in path and '\0' not in path and all(x not in ('', '.', '..') for x in path.split('/')))


def validate(ledger):
    if ledger.get('schema') != SCHEMA or ledger.get('status') != 'DRAFT_NOT_ISSUED':
        raise ValueError('Unsupported ledger or issuance state')
    ids, active, ancestry = set(), set(), {}
    for r in ledger['records']:
        uid = r['id']
        if str(uuid.UUID(uid)) != uid or uuid.UUID(uid).version not in (4, 5):
            raise ValueError('Noncanonical identity')
        if uid in ids:
            raise ValueError('Duplicate identity')
        ids.add(uid)
        if not valid_path(r['path']) or r['state'] not in ('active', 'retired'):
            raise ValueError('Invalid record')
        parents = r.get('parents', [])
        if not isinstance(parents, list) or any(not isinstance(parent, str) for parent in parents) or len(set(parents)) != len(parents):
            raise ValueError('Invalid parent identities')
        ancestry[uid] = parents
        if r['state'] == 'active':
            if r['path'] in active:
                raise ValueError('Duplicate active path')
            active.add(r['path'])
    if any(not set(parents) <= ids for parents in ancestry.values()):
        raise ValueError('Unknown parent identity')
    try:
        tuple(TopologicalSorter(ancestry).static_order())
    except CycleError as error:
        raise ValueError('Cyclic identity ancestry') from error
    return ledger


class SnapshotBindingError(ValueError):
    def __init__(self, kind, message):
        super().__init__(message)
        self.kind=kind


def bound_active_records(commit, tree, entries, draft):
    """Verify draft correspondence with one trusted Git snapshot."""
    validate(draft)
    if (draft['commit'],draft['tree'])!=(commit,tree):
        raise SnapshotBindingError('snapshot','Ledger snapshot mismatch')
    records={r['path']:r for r in draft['records'] if r['state']=='active'}
    if records.keys()!={entry.path for entry in entries}:
        raise SnapshotBindingError('paths','Ledger path coverage mismatch')
    for entry in entries:
        record=records[entry.path]
        if (record['oid'],record['mode'])!=(entry.oid,entry.mode):
            raise SnapshotBindingError('object','Ledger object mismatch: '+entry.path)
    return records


def seed(commit, tree, entries, ids):
    if set(ids) != {e.path for e in entries}:
        raise ValueError('Genesis IDs do not cover snapshot')
    records = [dict(id=ids[e.path], path=e.path, oid=e.oid, mode=e.mode,
                    state='active', born=commit) for e in entries]
    return validate(dict(schema=SCHEMA, status='DRAFT_NOT_ISSUED', commit=commit,
                         tree=tree, records=sorted(records, key=lambda r:r['id'])))


def transition(previous, commit, tree, entries, *, moves=None, restores=None, derived_from=None):
    """Plan from a validated prior ledger. Moves/restores require explicit mappings.

    A birth may explicitly derive from one or more active prior identities.
    Callers must independently prove commit ancestry and mapping authorization.
    This function does not publish, issue, or persist a transition.
    """
    validate(previous)
    if commit == previous['commit']:
        raise ValueError('Transition requires a different snapshot')
    moves, restores, derived_from = moves or {}, restores or {}, derived_from or {}
    current = {e.path:e for e in entries}
    if len(current) != len(entries): raise ValueError('Duplicate current path')
    old = {r['path']:r for r in previous['records'] if r['state']=='active'}
    retired = {r['id']:r for r in previous['records'] if r['state']=='retired'}
    targets = list(moves.values()) + list(restores.values())
    if len(set(targets)) != len(targets): raise ValueError('Duplicate transition target')
    for src,dst in moves.items():
        if src not in old or src in current or dst in old or dst not in current:
            raise ValueError('Move must connect removed and newly added paths')
        if old[src]['mode'] != current[dst].mode or old[src]['oid'] != current[dst].oid:
            raise ValueError('Modified move needs a later explicit lineage review')
    for uid,dst in restores.items():
        if uid not in retired or dst in old or dst not in current:
            raise ValueError('Invalid restoration')
        if retired[uid]['oid'] != current[dst].oid or retired[uid]['mode'] != current[dst].mode:
            raise ValueError('Restoration requires exact retired content and mode')
    prior_ids = {r['id'] for r in old.values()}
    for path, parents in derived_from.items():
        if path not in current or path in old or path in targets:
            raise ValueError('Derived ancestry requires a newly born path')
        if (not isinstance(parents, (list, tuple)) or not parents or any(not isinstance(parent, str) for parent in parents)
                or len(set(parents)) != len(parents) or not set(parents) <= prior_ids):
            raise ValueError('Derived ancestry requires distinct active prior identities')
    mapped = {dst:old[src] for src,dst in moves.items()}
    mapped.update({dst:retired[uid] for uid,dst in restores.items()})
    records, events = [], []
    for r in previous['records']:
        if r['state']=='retired':
            if r['id'] not in restores: records.append(dict(r))
        elif r['path'] not in current and r['path'] not in moves:
            records.append(dict(r,state='retired',retired=commit))
            events.append(dict(kind='retire',id=r['id'],path=r['path']))
    for path,e in sorted(current.items()):
        prior = old.get(path) or mapped.get(path)
        if prior:
            if prior['mode'] != e.mode:
                raise ValueError('Mode change requires explicit review: '+path)
            r = dict(prior,path=path,oid=e.oid,mode=e.mode,state='active')
            r.pop('retired',None)
            kind = ('restore' if prior['state']=='retired' else 'move' if prior['path']!=path
                    else 'revise' if prior['oid']!=e.oid else 'unchanged')
        else:
            r = dict(id=str(uuid.uuid5(NAMESPACE,commit+'\0'+path)),path=path,
                     oid=e.oid,mode=e.mode,state='active',born=commit)
            kind = 'birth'
            if path in derived_from:
                r['parents'] = sorted(derived_from[path])
        records.append(r)
        if kind != 'unchanged':
            event = dict(kind=kind,id=r['id'],path=path,priorPath=prior['path'] if prior else None)
            if kind == 'birth' and 'parents' in r:
                event['parents'] = r['parents']
            events.append(event)
    result = validate(dict(schema=SCHEMA,status='DRAFT_NOT_ISSUED',commit=commit,tree=tree,
                           records=sorted(records,key=lambda r:r['id'])))
    if {r['path'] for r in records if r['state']=='active'} != set(current):
        raise ValueError('Transition coverage mismatch')
    return result, events



def branch_rows(ancestor, left, right):
    """Validate reserved identities and enumerate the same endpoint choices for both paths."""
    common, first, second = ({r['id']:r for r in validate(ledger)['records']}
                             for ledger in (ancestor,left,right))
    if not common.keys() <= first.keys() or not common.keys() <= second.keys():
        raise ValueError('Branch ledger dropped a reserved identity')
    for uid in sorted(first.keys() | second.keys()):
        base, a, b = common.get(uid), first.get(uid), second.get(uid)
        if base and any((row.get('born'),row.get('parents', [])) != (base.get('born'),base.get('parents', []))
                        for row in (a,b)):
            raise ValueError('Branch changed established identity ancestry')
        chosen = a if a==b or b==base else b if a==base else None
        yield uid,base,a,b,chosen


def endpoint_conflicts(ancestor, left, right):
    """Inventory incompatible endpoints without selecting a resolution or verifying history."""
    conflicts,active = [],{}
    def binding(record):
        if record is None:
            return None
        return {key:record[key] for key in ('path','mode','oid','state','born','parents','retired') if key in record}
    for uid,base,a,b,chosen in branch_rows(ancestor,left,right):
        if chosen is None:
            conflicts.append(dict(kind='DIVERGENT_IDENTITY',id=uid,base=binding(base),left=binding(a),right=binding(b)))
        elif chosen['state']=='active':
            active.setdefault(chosen['path'],[]).append(uid)
    conflicts.extend(dict(kind='COMPETING_ACTIVE_PATH',path=path,ids=ids)
                     for path,ids in sorted(active.items()) if len(ids)>1)
    return dict(scope='DRAFT_ENDPOINTS_ONLY',conflictCount=len(conflicts),conflicts=conflicts,
                historyVerified=False,mergeAuthorized=False,identityIssuance='DRAFT_NOT_ISSUED')


def reconcile(ancestor, left, right, commit, tree, entries, *, verified_restorations=(), verified_retirements=()):
    """Structural three-way comparison only. Verify Git lineage in reconcile_branches before emitting a draft."""
    merged, events = [], []
    for uid,base,a,b,chosen in branch_rows(ancestor,left,right):
        if base and base['state']=='retired':
            # Old tombstones stay immutable unless a full branch replay shows
            # a verified restoration and a subsequent new retirement.
            for side, row in enumerate((a,b)):
                if (row['state']=='retired' and row!=base and (side,uid) not in verified_retirements) or (row['state']=='active' and (
                        row['mode']!=base['mode'] or 'retired' in row
                        or (row['oid']!=base['oid'] and (side,uid) not in verified_restorations))):
                    raise ValueError('Retired identity content or history changed: '+uid)
        if chosen is None:
            raise ValueError('Concurrent identity conflict: '+uid)
        merged.append(dict(chosen))
        if chosen != base:
            events.append(dict(id=uid,path=chosen['path'],state=chosen['state'],
                               fromBranch='both' if a==b else 'left' if chosen==a else 'right'))
    result = validate(dict(schema=SCHEMA,status='DRAFT_NOT_ISSUED',commit=commit,tree=tree,records=merged))
    active = {r['path']:(r['mode'],r['oid']) for r in merged if r['state']=='active'}
    if active != {e.path:(e.mode,e.oid) for e in entries}:
        raise ValueError('Merged tree requires an explicit identity or revision decision')
    return result, events
