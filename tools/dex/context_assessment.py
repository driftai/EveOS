"""Replay exact graph evidence and produce a context view and bounded summary."""
import argparse
import hashlib
import json
from pathlib import Path
from interconnectivity import build,summarize,context_review
from invalidation import plan
from ledger_genesis import canonical


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--graph',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--previous',type=Path)
    a=p.parse_args()
    raw=a.graph.read_bytes();graph=json.loads(raw)
    view=build(graph);data=canonical(view)
    summary=summarize(view)
    summary.update(status='DEX03B_INTERCONNECTIVITY_PASS',commit=graph['commit'],tree=graph['tree'],
                   inventoryCount=len(graph['nodes']),graphSha256=hashlib.sha256(raw).hexdigest(),
                   contextSha256=hashlib.sha256(data).hexdigest())
    a.out.mkdir(parents=True,exist_ok=False)
    (a.out/'contexts.json').write_bytes(data)
    if a.previous:
        old=json.loads(a.previous.read_bytes());prior=build(old)
        impact=plan(old,graph)
        changed={x['id'] for x in impact['candidates']}
        (a.out/'context-review.json').write_bytes(canonical(context_review(prior,view,changed)))
    (a.out/'summary.json').write_bytes(canonical(summary))
    print(summary['status'],json.dumps(summary,sort_keys=True))




def registered_tool_context_review(earlier, current, changed_ids):
    """Compare exact command registrations and direct imports, as review hints only."""
    from role_obligations import command_roles, recorded_registration_roles
    from snapshot import snapshot

    def bindings(view):
        recorded = recorded_registration_roles(view)
        if recorded is None:
            return None
        commit,tree,entries = snapshot(view.repo,view.commit)
        if (commit,tree)!=(view.commit,view.tree):
            return None
        authored,_ = command_roles(view.repo,entries,view.graph)
        if recorded != authored:
            return None
        objects = {e.path:(e.mode,e.oid) for e in entries if e.kind=='blob'}
        def tool(cell):
            row = view.rows.get(cell)
            return bool(row and row['path'].startswith('tools/') and row.get('mode') in ('100644','100755')
                        and objects.get(row['path'])==(row['mode'],row['revision']))
        roots = {}
        for role in authored:
            if role['runtime']=='node' and tool(role['targetId']):
                roots.setdefault(role['targetId'],set()).add(role['script'])
        return {(script,e['source'],e['target']) for e in view.graph['edges']
                if e['kind']=='js-module-candidate' and e['source']!=e['target']
                and e['source'] in roots and tool(e['target'])
                for script in roots[e['source']]}

    result = dict(state='REGISTERED_TOOL_CONTEXT_UNAVAILABLE', reviewCount=0, reviewContexts=[],
                  reviewContextsTruncated=False, workspaceMembershipInferred=False,
                  executionInferred=False, wholeAssessmentCarried=False)
    analyzer = earlier.graph.get('analyzerIdentity')
    if not analyzer or current.graph.get('analyzerIdentity')!=analyzer:
        return result
    old,new = bindings(earlier),bindings(current)
    if old is None or new is None:
        return result
    changed=set(changed_ids)
    reviews=[dict(script=s,root=(current.rows.get(r) or earlier.rows[r])['path'],
                  dependency=(current.rows.get(d) or earlier.rows[d])['path'],
                  prior=(s,r,d) in old,current=(s,r,d) in new)
             for s,r,d in sorted(old|new) if r in changed or d in changed or ((s,r,d) in old)!=((s,r,d) in new)]
    return dict(result,state='REGISTERED_TOOL_REVIEW_REQUIRED' if reviews else 'NO_DETECTED_REGISTERED_TOOL_CHANGE',
                reviewCount=len(reviews),reviewContexts=reviews[:100],reviewContextsTruncated=len(reviews)>100)

if __name__=='__main__':main()
