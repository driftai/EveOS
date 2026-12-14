"""DEX-4A: snapshot-bound candidate observations, never inferred health scores."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
from invalidation import index
from interconnectivity import build, context_index
from ledger_genesis import canonical

POLICY = 'eveos.dex.assessment-observations.v1'
RELATION = {'js-module-candidate','python-import-candidate','literal-reference-candidate','global-function-call-candidate'}
CODE = {'source-candidate','source-fragment','script-candidate','git-hook'}


def statement_window_index(rows, source, *, limit=8):
    """Each matching window contributes once, even when it has many peers or overlaps."""
    from structural_measurement import partition
    by_shape = defaultdict(dict)
    indexed = {}
    for cid, facts in source.items():
        row = rows[cid]
        lane = partition(row)
        if not lane or 'pythonStatementWindows' not in facts:
            continue
        windows = facts['pythonStatementWindows']
        indexed[row['path'],row['revision']] = dict(
            scope='PYTHON_THREE_ADJACENT_SIMPLE_STATEMENTS', partition=lane, eligible=len(windows),
            withPeer=0, examples=[], examplesOmitted=0, semanticEquivalence='UNKNOWN')
        for site in windows:
            by_shape[lane,site['fingerprint']].setdefault(cid,[]).append(site)

    for (lane,fingerprint), members in sorted(by_shape.items()):
        if len(members)<2:
            continue
        first, second = sorted(members)[:2]
        for cid, sites in members.items():
            row = rows[cid]
            item = indexed[row['path'],row['revision']]
            item['withPeer'] += len(sites)
            peer = first if first!=cid else second
            other = rows[peer]
            if len(item['examples'])<limit:
                item['examples'].append(dict(site=sites[0],occurrences=len(sites),otherCells=len(members)-1,
                    peer=dict(id=peer,path=other['path'],revision=other['revision'],site=members[peer][0])))
            else:
                item['examplesOmitted'] += 1
    return indexed


def attach_definition_evidence(profile, facts, peers):
    if facts.get('definitionState'):
        profile['definitionState']=facts['definitionState']
        total=len(facts['definitions'])
        if total:
            profile['definitionOverlap']=dict(eligible=total,withExactPeer=peers,
                evidence='EXACT_PARSED_SHAPE',peerScope='same test/source partition; compared across cells')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def assess(graph, view, assets, *, analyzer):
    nodes = index(graph)
    if canonical(build(graph)) != canonical(view):
        raise ValueError('Context reconstruction mismatch')
    if assets['schema'] != 'eveos.dex.asset-evidence.v1' or any(assets[k] != graph[k] for k in ('commit','tree')):
        raise ValueError('Asset evidence snapshot mismatch')
    edge_keys = {(e['source'],e['target'],e['kind']) for e in graph['edges']}
    if len(edge_keys) != len(graph['edges']):
        raise ValueError('Duplicate edges')
    sensor_keys = {(e['source'],e['target'],e['sensor']) for e in assets['candidates']}
    if len(sensor_keys) != len(assets['candidates']) or any((a,b,'literal-reference-candidate') not in edge_keys for a,b,_ in sensor_keys):
        raise ValueError('Asset evidence mismatch')
    _, memberships, _, _ = context_index(view)
    inbound, outbound, exact, overlap, sensors = (defaultdict(set) for _ in range(5))
    for a,b,k in edge_keys:
        if a != b:
            inbound[b].add((a,k)); outbound[a].add((b,k))
    for a,b,k in sensor_keys:
        if a != b:sensors[b].add((a,k))
    groups = set()
    for group in graph['groups']:
        kind,key,ids = group['kind'],group['key'],group['ids']
        if (kind,key) in groups:raise ValueError('Duplicate group key')
        groups.add((kind,key))
        if kind == 'exact-blob-candidate' and any(nodes[i]['oid'] != key for i in ids):raise ValueError('Exact blob mismatch')
        if len(ids)>1:
            dest = exact if kind == 'exact-blob-candidate' else overlap
            for i in ids:dest[i].add(key)
    # A full input fingerprint is conservative until clause-specific invalidation is proven.
    fingerprint = sha(canonical(dict(policy=POLICY,analyzer=analyzer,graph=sha(canonical(graph)),contexts=sha(canonical(view)),assets=sha(canonical(assets)))))
    records=[];counts=Counter();categories=Counter();queues=defaultdict(list)
    for i,n in sorted(nodes.items()):
        refs = inbound[i]
        # Only source-side candidate edges count toward possible functional consumers.
        functional = {a for a,k in refs if k in RELATION and nodes[a]['category'] in CODE|{'configuration'}}
        tests = {a for a,k in refs if nodes[a]['category']=='test-candidate' or k=='test-reference-candidate'}
        docs = {a for a,k in refs if nodes[a]['category']=='documentation' or k=='documentation-reference-candidate'}
        flags=[]
        if n['coverage']!='candidate-analysis':flags.append('metadata-only-review')
        if n['category'] in CODE and not functional and not memberships[i]:flags.append('no-detected-functional-connection')
        if exact[i]:flags.append('exact-content-review')
        if overlap[i]:flags.append('name-overlap-review')
        if n['category'] in CODE and not tests:flags.append('no-detected-test-reference')
        for f in flags:queues[f].append(i)
        counts.update(flags);categories[n['category']]+=1
        records.append(dict(id=i,path=n['path'],revision=n['oid'],mode=n['mode'],category=n['category'],coverage=n['coverage'],
            evidenceFingerprint=fingerprint,observations=dict(incomingFunctionalCandidates=len(functional),incomingTestCandidates=len(tests),incomingDocumentationCandidates=len(docs),outgoingCandidates=len(outbound[i]),assetSensorCandidates=len(sensors[i]),functionalContexts=sorted(memberships[i]),exactBlobGroups=sorted(exact[i]),nameOverlapGroups=sorted(overlap[i])),
            reviewFlags=flags,clauses={k:dict(state='UNASSESSED',score=None) for k in ('dead-file','dead-code','dup-code','outdated-code')},qualification='NOT_QUALIFIED'))
    report=dict(schema=POLICY,commit=graph['commit'],tree=graph['tree'],evidenceFingerprint=fingerprint,records=len(records),categories=dict(categories),reviewCounts=dict(counts),healthScore=None,qualification='NOT_QUALIFIED',scoresIssued=0,status='DEX04A_OBSERVATIONS_PASS')
    return records,dict(sorted(queues.items())),report


# Independent source-derived subscopes. These observations cannot qualify a whole clause.
def scope_population(graph, census, reader, *, analyzer):
    from flow_evidence import python_sites, bounded
    from structural_measurement import definitions, partition
    from cell_review import CLAUSES
    from pathlib import PurePosixPath
    nodes = index(graph)
    byid = {r['id']:r for r in census}
    if len(byid)!=len(census) or set(byid)!=set(nodes):
        raise ValueError('Census identity mismatch')
    if len({r['path'] for r in census})!=len(census):
        raise ValueError('Census path collision')
    edge_keys = {(e['source'],e['target'],e['kind']) for e in graph['edges']}
    if len(edge_keys)!=len(graph['edges']): raise ValueError('Duplicate relationship evidence')
    inbound = defaultdict(set)
    for e in graph['edges']:
        if e['source']!=e['target']:
            inbound[e['target']].add((e['source'],e['kind']))
    rows=[]; groups=defaultdict(list); matched=defaultdict(set)
    for cid,n in sorted(nodes.items()):
        c=byid[cid]
        if (c['path'],c['mode'],c['revision'])!=(n['path'],n['mode'],n['oid']):
            raise ValueError('Census object mismatch')
        lane=partition(n); refs=inbound[cid]
        row=dict(id=cid,path=n['path'],revision=n['oid'],mode=n['mode'],category=n['category'],partition=lane,
            censusState=c['state'],physicalLines=c['physicalLines'],exactObjectPeers=c['exactObjectPeers'],
            incomingFunctionalCandidates=len({a for a,k in refs if k in RELATION and nodes[a]['category'] in CODE|{'configuration'}}),
            incomingTestCandidates=len({a for a,k in refs if k=='test-reference-candidate' or nodes[a]['category']=='test-candidate'}),
            incomingDocumentationCandidates=len({a for a,k in refs if k=='documentation-reference-candidate' or nodes[a]['category']=='documentation'}),
            pythonFlow=None,pythonDefinitions=None,scopeState='OUTSIDE_PYTHON_SENSOR',
            obligations={k:'INDEPENDENT_SEMANTIC_REVIEW_REQUIRED' for k in sorted(CLAUSES)},admission='HELD')
        if lane and PurePosixPath(n['path']).suffix.lower()=='.py':
            row['scopeState']='SOURCE_UNAVAILABLE_OR_EXCLUDED'
            if c['state']=='TEXT_MEASURED' and n['coverage']=='candidate-analysis':
                raw=reader(c)
                if raw is not None:
                    if len(raw)!=c['bytes'] or hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()!=n['oid']:
                        raise ValueError('Source object mismatch')
                    text=raw.decode('utf-8-sig')
                    if len(text.splitlines())!=c['physicalLines'] or '\0' in text:
                        raise ValueError('Census text mismatch')
                    flow=bounded(python_sites(text));row['pythonFlow']=flow
                    row['scopeState']=flow['state']
                    if flow['state'] in ('MEASURED','NO_ELIGIBLE_SITES'):
                        units=definitions(text);row['pythonDefinitions']=units
                        for u in units:groups[lane,u['fingerprint']].append((cid,u['ordinal']))
        rows.append(row)
    clones=[]
    for (lane,key),members in sorted(groups.items()):
        if len({cid for cid,_ in members})<2:continue
        clones.append(dict(partition=lane,fingerprint=key,members=[dict(id=cid,ordinal=o) for cid,o in sorted(members)]))
        for cid,o in members:matched[cid].add(o)
    totals=defaultdict(Counter)
    for r in rows:
        units=r['pythonDefinitions'];hits=len(matched[r['id']]);count=None if units is None else len(units)
        r['definitionOverlap']=dict(eligible=count,matching=hits if count is not None else None,
            percent=round(100*hits/count,4) if count else None,semanticRedundancyConfirmed=False)
        flow=r['pythonFlow']
        if r['partition'] and flow is not None:
            t=totals[r['partition']];t['cellsWithFlow']+=1;t['sites']+=flow['sites'];t['unreachableSites']+=flow['provenUnreachableSites']
            t['eligibleDefinitions']+=count or 0;t['matchingDefinitions']+=hits
            t['cellsWithUnreachableWitnesses']+=bool(flow['witnesses'])
            t['cellsWithStructuralPeers']+=bool(hits)
        r['scopeEvidenceFingerprint']=sha(canonical(dict(analyzer=analyzer,tree=graph['tree'],measurement=r)))
    summary=dict(schema='eveos.dex.source-scope-population.v1',commit=graph['commit'],tree=graph['tree'],activeCells=len(rows),
        analyzer=analyzer,scopeStates=dict(Counter(r['scopeState'] for r in rows)),partitions={k:dict(v) for k,v in sorted(totals.items())},
        structuralGroups=len(clones),clauseObligations=len(rows)*len(CLAUSES),wholeClauseScoresIssued=0,genesis='HELD',lifecycleAdmission='HELD')
    return rows,clones,summary


def run(graph_path,context_path,asset_path,out):
    raw=[p.read_bytes() for p in (graph_path,context_path,asset_path)]
    inputs=[json.loads(b) for b in raw]
    files=('assessment.py','invalidation.py','interconnectivity.py','awareness.py','ledger_genesis.py')
    analyzer=sha(canonical({n:sha(Path(__file__).with_name(n).read_bytes()) for n in files}))
    records,queues,report=assess(*inputs,analyzer=analyzer)
    payload={'observations.jsonl':b''.join(canonical(r) for r in records),'review-queues.json':canonical(queues)}
    report.update(inputHashes={p.name:sha(b) for p,b in zip((graph_path,context_path,asset_path),raw)},artifactHashes={n:sha(b) for n,b in payload.items()})
    out.mkdir(parents=True,exist_ok=False)
    for n,b in payload.items():(out/n).write_bytes(b)
    (out/'summary.json').write_bytes(canonical(report))
    print(report['status'],json.dumps(report,sort_keys=True));return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('graph','contexts','assets','out'):p.add_argument('--'+n,type=Path,required=True)
    a=p.parse_args();run(a.graph,a.contexts,a.assets,a.out)
