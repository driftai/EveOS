"""Build revision-bound clone review packets; triage is not a health verdict."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

from clause_evidence import (canonical, sha, require, read_bundle, indexed,
                             group_reconstruction, exact_reconstruction, KEYS)

SCHEMA='eveos.dex.review-workbench.v1'
TRIAGE={'EXTRACTION_CANDIDATE','CONTEXT_SENSITIVE','NEEDS_CONSUMER_REVIEW'}


def build_packets(clause, py, js, groups):
    exact,_=exact_reconstruction(py)
    pg,_=group_reconstruction(py,'python-exact-ast','eligiblePythonDefinitions','matchedPythonDefinitions','structuralOverlapPercent','pythonState')
    jg,_=group_reconstruction(js,'javascript-exact-ast-candidate','eligibleJSDefinitions','matchedJSDefinitions','jsStructuralOverlapPercent','jsState')
    require(groups==exact+pg+jg,'Group reconstruction mismatch')
    require(clause.keys()==py.keys()==js.keys(),'Missing cell')
    for i,r in clause.items():
        require(all(tuple(r[k] for k in KEYS)==tuple(x[i][k] for k in KEYS) for x in (py,js)), 'Cell identity mismatch')
    packets=[]
    unit_maps={kind:{i:{u['ordinal']:u for u in r['units']} for i,r in rows.items()}
               for kind,rows in [('python-exact-ast',py),('javascript-exact-ast-candidate',js)]}
    for g in groups:
        gid=sha(canonical(g)); members=[]
        entries=[dict(id=i,ordinal=None) for i in g.get('ids',[])] or g['members']
        for m in entries:
            i=m['id']; r=clause[i]
            require(gid in r['evidence']['groups'] and r['partition']==g['partition'],'Group membership mismatch')
            u=unit_maps[g['kind']][i][m['ordinal']] if m['ordinal'] is not None else None
            members.append(dict(id=i,path=r['path'],revision=r['revision'],ordinal=m['ordinal'],
                                startLine=u['startLine'] if u else None,endLine=u['endLine'] if u else None,
                                cellEvidence=r['evidenceFingerprint']))
        packet=dict(groupId=gid,kind=g['kind'],partition=g['partition'],members=members,
                    priority=any(clause[m['id']]['duplicationObservation']['priority']=='PRIORITY_REVIEW' for m in members))
        packet['packetFingerprint']=sha(canonical(packet));packets.append(packet)
    return sorted(packets,key=lambda p:(not p['priority'],p['partition']!='source',p['groupId']))


def adjudicate(packets, claims):
    byid={p['groupId']:p for p in packets}; seen=set(); reviewed=[]
    for claim in claims:
        require(set(claim)=={'groupId','packetFingerprint','disposition','reviewer','rationale','sources'},'Invalid claim fields')
        gid=claim['groupId'];require(gid in byid and gid not in seen,'Unknown or repeated review group');seen.add(gid)
        p=byid[gid]
        require(claim['packetFingerprint']==p['packetFingerprint'],'Stale review packet')
        require(claim['disposition'] in TRIAGE,'Unsupported triage disposition')
        require(isinstance(claim['reviewer'],str) and claim['reviewer'].strip() and isinstance(claim['rationale'],str) and 20<=len(claim['rationale'])<=2000,'Missing rationale or reviewer')
        expected={(m['path'],m['revision']) for m in p['members']}
        require(isinstance(claim['sources'],list) and all(set(s)=={'path','revision'} for s in claim['sources']),'Invalid source references')
        supplied={(s['path'],s['revision']) for s in claim['sources']}
        require(supplied==expected and len(supplied)==len(claim['sources']),'Incomplete or mismatched source review')
        reviewed.append(dict(**claim,reviewState='TRIAGED_NOT_PROVEN',qualification='NOT_QUALIFIED',claimFingerprint=sha(canonical(claim))))
    return sorted(reviewed,key=lambda r:r['groupId'])


def summarize_cells(clause, packets, reviews):
    group_sets=defaultdict(set); done={r['groupId'] for r in reviews}
    for p in packets:
        for m in p['members']:group_sets[m['id']].add(p['groupId'])
    rows=[]
    for i,r in sorted(clause.items()):
        groups=group_sets[i]; reviewed=groups&done
        require(groups==set(r['evidence']['groups']),'Cell group set mismatch')
        rows.append(dict(**{k:r[k] for k in KEYS},cellEvidence=r['evidenceFingerprint'],
                         candidateGroups=len(groups),triagedGroups=len(reviewed),
                         reviewCoveragePercent=round(100*len(reviewed)/len(groups),4) if groups else None,
                         pendingGroups=sorted(groups-done),healthScore=None,redundancyScore=None,qualification='NOT_QUALIFIED'))
    return rows


def run(prior, python_receipt, js_receipt, reviews, out):
    inputs=[read_bundle(prior,'assessment/','clause-evidence.jsonl','eveos.dex.clause-evidence.v1'),
            read_bundle(python_receipt,'measurement/','measurements.jsonl','eveos.dex.structural-measurement.v1'),
            read_bundle(js_receipt,'measurement/','js-measurements.jsonl','eveos.dex.js-measurement.v1')]
    sums,artifacts,rows=zip(*inputs)
    require(len({(s['commit'],s['tree'],s['records']) for s in sums})==1,'Snapshot mismatch')
    require(sums[0]['priorEvidenceFingerprints'][1:]==[s['evidenceFingerprint'] for s in sums[1:]],'Measurement chain mismatch')
    clause={r['id']:r for r in rows[0]}
    require(len(clause)==len(rows[0])==sums[0]['records'] and len({r['path'] for r in rows[0]})==len(clause),'Duplicate cell')
    require(all(sha(canonical(r['evidence']))==r['evidenceFingerprint'] and r['evidence']['snapshot']==sums[0]['tree'] and r['evidence']['revision']==r['revision'] and r['qualification']=='NOT_QUALIFIED' and all(c['score'] is None for c in r['clauses'].values()) for r in clause.values()),'Invalid clause record')
    py,js=[indexed(r,s) for r,s in zip(rows[1:],sums[1:])]
    groups=json.loads(artifacts[0]['review-groups.json'])
    packets=build_packets(clause,py,js,groups)
    claims=json.loads(reviews.read_bytes()) if reviews else []
    adjudicated=adjudicate(packets,claims)
    cells=summarize_cells(clause,packets,adjudicated)
    done={r['groupId'] for r in adjudicated}
    queue=[p['groupId'] for p in packets if p['groupId'] not in done]
    files={'review-packets.json':canonical(packets),'review-claims.json':canonical(adjudicated),
           'cell-review-progress.jsonl':b''.join(canonical(r) for r in cells),'pending-groups.json':canonical(queue)}
    summary=dict(schema=SCHEMA,status='DEX04E_REVIEW_WORKBENCH_PASS',commit=sums[0]['commit'],tree=sums[0]['tree'],records=len(cells),
                 groups=len(packets),priorityGroups=sum(p['priority'] for p in packets),triagedGroups=len(adjudicated),pendingGroups=len(queue),
                 dispositions=dict(Counter(r['disposition'] for r in adjudicated)),cellsWithCandidates=sum(bool(r['candidateGroups']) for r in cells),
                 cellsWithTriage=sum(bool(r['triagedGroups']) for r in cells),healthScore=None,healthScoresIssued=0,qualification='NOT_QUALIFIED',
                 priorEvidenceFingerprint=sums[0]['evidenceFingerprint'],analyzerSha256=sha(Path(__file__).read_bytes()),artifactHashes={n:sha(v) for n,v in files.items()})
    summary['evidenceFingerprint']=sha(canonical(summary))
    out.mkdir(parents=True,exist_ok=False)
    for n,v in files.items():(out/n).write_bytes(v)
    (out/'summary.json').write_bytes(canonical(summary));print(summary['status'],json.dumps(summary,sort_keys=True));return summary


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('prior','python-receipt','js-receipt','out'):p.add_argument('--'+n,type=Path,required=True)
    p.add_argument('--reviews',type=Path);a=p.parse_args();run(a.prior,a.python_receipt,a.js_receipt,a.reviews,a.out)
