"""Plan candidate evidence invalidation without modifying scores or source."""
from collections import defaultdict, deque
import argparse
import json
from pathlib import Path
from awareness import SCHEMA


def index(graph):
    if graph['schema'] != SCHEMA: raise ValueError('Unsupported graph schema')
    nodes={n['id']:n for n in graph['nodes']}
    if len(nodes)!=len(graph['nodes']) or len({n['path'] for n in nodes.values()})!=len(nodes):
        raise ValueError('Duplicate graph identity or path')
    for e in graph['edges']:
        if e['source'] not in nodes or e['target'] not in nodes: raise ValueError('Dangling relationship')
    for g in graph['groups']:
        if not set(g['ids'])<=nodes.keys() or len(set(g['ids']))!=len(g['ids']): raise ValueError('Invalid group members')
    return nodes


def plan(old,new):
    """Compare two independently built graphs; no claim of complete impact analysis."""
    a,b=index(old),index(new)
    changed={i for i in a.keys()|b.keys() if i not in a or i not in b or a[i]!=b[i]}
    edges=lambda g:{(e['source'],e['target'],e['kind']) for e in g['edges']}
    ea,eb=edges(old),edges(new)
    changed.update(i for e in ea^eb for i in e[:2])
    group_set=lambda g:{(x['kind'],x['key'],tuple(sorted(x['ids']))) for x in g['groups']}
    changed.update(i for _,_,members in group_set(old)^group_set(new) for i in members)
    if old.get('analyzerIdentity')!=new.get('analyzerIdentity'):
        changed.update(a.keys()|b.keys())
    reasons=defaultdict(set)
    reverse,forward=defaultdict(set),defaultdict(set)
    for src,dst,kind in ea|eb:
        reverse[dst].add((src,kind));forward[src].add((dst,kind))
    queue=deque(sorted(changed));visited=set(changed)
    for i in changed:
        reasons[i].add('birth' if i not in a else 'retirement' if i not in b else 'changed-source-or-relationship')
    while queue:
        i=queue.popleft()
        for consumer,kind in sorted(reverse[i]):
            reasons[consumer].add('dependent:'+kind)
            if consumer not in visited: visited.add(consumer);queue.append(consumer)
        # A changed test or doc invalidates its target's qualification/documentation evidence.
        for target,kind in sorted(forward[i]):
            if kind.startswith(('test-','documentation-')) or (a.get(i,b.get(i)) or {}).get('category')=='test-candidate':
                reasons[target].add('supporting-evidence-changed')
    # Candidate groups cover newly introduced overlap even without import edges.
    for g in old['groups']+new['groups']:
        ids=set(g['ids'])
        if ids&changed and len(ids)>1:
            for i in ids: reasons[i].add(g['kind'])
    # A coarse subsystem review is required for births, removals and revisions;
    # not a proof that all neighbors are affected. Cross-subsystem gaps remain explicit.
    affected_subsystems={n['subsystem'] for i in changed for n in (a.get(i),b.get(i)) if n}
    return dict(schema='eveos.dex.invalidation-plan.v1',oldTree=old['tree'],newTree=new['tree'],
                changedIds=sorted(changed),reviewSubsystems=sorted(affected_subsystems),
                candidates=[dict(id=i,path=(b.get(i) or a[i])['path'],state='reassessment-candidate' if i in b else 'retired',reasons=sorted(r)) for i,r in sorted(reasons.items())],
                completeness='UNPROVEN' if changed else 'NO_DETECTED_CHANGE',qualification='NOT_QUALIFIED')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--old',type=Path,required=True);p.add_argument('--new',type=Path,required=True);a=p.parse_args()
    print(json.dumps(plan(json.loads(a.old.read_bytes()),json.loads(a.new.read_bytes())),indent=2))
