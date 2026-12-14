"""Enrich an exact DEX graph with static asset evidence, retaining all earlier edges."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
from awareness import read_reason, BUDGET, build_graph
from snapshot import batch_blobs, snapshot
from ledger_genesis import canonical
from asset_discovery import extract, TEXT_EXT
from interconnectivity import build, summarize


def digest(data):return hashlib.sha256(data).hexdigest()


def build_enriched(root, draft, *, observe=None):
    """Share extraction only while building this exact graph, never across snapshots."""
    paths={row['path'] for row in draft['records'] if row['state']=='active'}
    captured={}
    def collect(cid,entry,profile,text,roles):
        if Path(entry.path).suffix.lower() in TEXT_EXT:
            captured[entry]=extract(entry.path,text,paths)
        if observe is not None:
            observe(cid,entry,profile,text,roles)
    graph=build_graph(root,draft['commit'],draft,None,observe=collect)
    return _enrich(root,graph,captured)


def enrich(root, graph):
    return _enrich(root,graph,{})


def _enrich(root, graph, captured):
    commit,tree,entries=snapshot(root,graph['commit'])
    if (commit,tree)!=(graph['commit'],graph['tree']):raise ValueError('Snapshot mismatch')
    nodes={n['path']:n for n in graph['nodes']}
    if len(nodes)!=len(graph['nodes']) or set(nodes)!={e.path for e in entries} or len({n['id'] for n in nodes.values()})!=len(nodes):raise ValueError('Inventory mismatch')
    edges={(e['source'],e['target'],e['kind']) for e in graph['edges']}
    ids={n['id'] for n in nodes.values()}
    if any(a not in ids or b not in ids for a,b,_ in edges) or len(edges)!=len(graph['edges']):raise ValueError('Invalid old edges')
    evidence=set();coverage=Counter();flags=Counter();total=0
    pending={}
    def record(entry, result):
        links,notes=result
        for dest,kind in links:
            evidence.add((nodes[entry.path]['id'],nodes[dest]['id'],kind))
        flags.update(notes)
        coverage['asset-candidate-analysis']+=1

    for e in entries:
        node=nodes[e.path]
        if (node['oid'],node['mode'])!=(e.oid,e.mode):raise ValueError('Node revision mismatch')
        reason=read_reason(e,node)
        if reason:coverage[reason]+=1;continue
        if Path(e.path).suffix.lower() not in TEXT_EXT:coverage['not-asset-format']+=1;continue
        if total+e.size>BUDGET:coverage['aggregate-budget-metadata-only']+=1;continue
        total+=e.size
        if e in captured:
            record(e,captured[e])
        else:
            pending.setdefault(e.oid,[]).append(e)

    # Graph and assets have separate budgets. An asset can be eligible only in the latter.
    def inspect_blob(entry,raw):
        try:text=raw.decode('utf-8-sig') if b'\0' not in raw else None
        except UnicodeDecodeError:text=None
        for item in pending[entry.oid]:
            if text is None:
                coverage['nontext-metadata-only']+=1
            else:
                record(item,extract(item.path,text,nodes))
    if pending:
        batch_blobs(root,(items[0] for items in pending.values()),BUDGET,inspect_blob)
    # Use the existing graph contract; detailed sensor provenance stays separate.
    merged=edges|{(a,b,'literal-reference-candidate') for a,b,k in evidence}
    sensor=digest(b''.join(Path(__file__).with_name(n).read_bytes() for n in ('discovery.py','asset_discovery.py')))
    enriched=dict(graph,edges=[dict(source=a,target=b,kind=c) for a,b,c in sorted(merged)],
                  assetDiscoveryIdentity=sensor,analyzerIdentity=digest(canonical([graph.get('analyzerIdentity'),sensor])))
    return enriched,dict(schema='eveos.dex.asset-evidence.v1',commit=commit,tree=tree,
                         candidates=[dict(source=a,target=b,sensor=k) for a,b,k in sorted(evidence)],
                         coverage=dict(coverage),flags=dict(flags),bytesRead=total,
                         newEdges=len(merged-edges),qualification='NOT_QUALIFIED')


def run(root,raw,old_context,out):
    graph=json.loads(raw);old=build(graph)
    if canonical(old)!=old_context:raise ValueError('Prior context cannot be reproduced')
    enriched,evidence=enrich(root,graph)
    view=build(enriched);stats=summarize(view);prior=summarize(old)
    # A discovery-only pass must not erase existing relationships or memberships.
    key=lambda m:(m['context'],m['cell'],m['kind'])
    if not {key(m) for m in old['memberships']}<={key(m) for m in view['memberships']}:raise ValueError('Membership regression')
    out.mkdir(parents=True,exist_ok=False)
    files={'graph.json':canonical(enriched),'contexts.json':canonical(view),'asset-evidence.json':canonical(evidence)}
    summary=dict(status='DEX03C_DISCOVERY_PASS',commit=graph['commit'],tree=graph['tree'],inventoryCount=len(graph['nodes']),
                 oldEdges=len(graph['edges']),newEdges=evidence['newEdges'],relationshipCandidates=len(enriched['edges']),
                 assetCandidates=len(evidence['candidates']),sensorCounts=dict(Counter(x['sensor'] for x in evidence['candidates'])),
                 coverage=evidence['coverage'],flags=evidence['flags'],bytesRead=evidence['bytesRead'],
                 priorFunctionalMembershipCells=prior['functionalMembershipCells'],priorFunctionalMultiMembershipCells=prior['functionalMultiMembershipCells'],
                 priorGraphSha256=digest(raw),priorContextSha256=digest(old_context),artifactHashes={n:digest(v) for n,v in files.items()},**stats)
    for n,v in files.items():(out/n).write_bytes(v)
    (out/'summary.json').write_bytes(canonical(summary));print(summary['status'],json.dumps(summary,sort_keys=True));return summary


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for n in ('repo','graph','contexts','out'):parser.add_argument('--'+n,type=Path,required=True)
    a=parser.parse_args();run(a.repo,a.graph.read_bytes(),a.contexts.read_bytes(),a.out)
