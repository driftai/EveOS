"""Combine independently validated clause evidence without inventing health scores."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
from clause_evidence import canonical, sha, require, read_bundle, KEYS
from flow_evidence import bounded
from snapshot import snapshot, git
from role_obligations import registrations

SCHEMA = 'eveos.dex.clause-bounds.v1'


def fingerprint(record, key='evidenceFingerprint'):
    return sha(canonical({k: v for k,v in record.items() if k != key}))


def index(rows, count):
    result = {r['id']: r for r in rows}
    require(len(result) == len(rows) == count and len({r['path'] for r in rows}) == count,
            'Inventory mismatch')
    return result


def reconcile(clause, review, flow):
    cs, ca, cr = clause; rs, ra, rr = review; fs, fa, fr = flow
    require(len({(s['commit'], s['tree'], s['records']) for s in (cs,rs,fs)}) == 1,
            'Snapshot mismatch')
    require(rs['priorEvidenceFingerprint'] == cs['evidenceFingerprint'] and
            fs['priorEvidenceFingerprint'] == rs['evidenceFingerprint'], 'Chain mismatch')
    for s in (cs,rs,fs):
        require(fingerprint(s) == s['evidenceFingerprint'] and s['healthScoresIssued'] == 0,
                'Summary fingerprint or score mismatch')
    a,b,c = [index(rows, cs['records']) for rows in (cr,rr,fr)]
    require(a.keys() == b.keys() == c.keys(), 'Identity mismatch')
    for i,r in a.items():
        p,f = b[i],c[i]
        require(all(r[k] == p[k] == f[k] for k in KEYS), 'Revision mismatch')
        require(sha(canonical(r['evidence'])) == r['evidenceFingerprint'] == p['cellEvidence'] == f['priorCellEvidence'], 'Cell evidence mismatch')
        require(fingerprint(f) == f['evidenceFingerprint'] and f['snapshot'] == cs['tree'] and
                f['analyzerFingerprint'] == fs['analyzerFingerprint'], 'Flow fingerprint mismatch')
        require(r['qualification'] == p['qualification'] == f['qualification'] == 'NOT_QUALIFIED' and
                p['healthScore'] is None and p['redundancyScore'] is None and f['healthScore'] is None and
                f['deadCodeScore'] is None and all(v['score'] is None for v in r['clauses'].values()), 'Injected score')
        x=f['flow']
        require(x == bounded(dict(state=x['state'], sites=x['sites'], witnesses=x['witnesses'])), 'Invalid flow bounds')
    expected = [dict(id=f['id'],path=f['path'],revision=f['revision'],language=f['language'],partition=f['partition'],
                evidenceFingerprint=f['evidenceFingerprint'],flow=f['flow']) for f in sorted(fr,key=lambda r:r['id']) if f['flow']['witnesses']]
    require(expected == json.loads(fa['unreachable-review.json']), 'Witness queue mismatch')
    return a,b,c


def build(clause, review, flow, raw_manifest=None):
    a,b,c = reconcile(clause,review,flow)
    cs,rs,fs = [bundle[0] for bundle in (clause,review,flow)]
    bypath = {r['path']:r for r in a.values()}
    roles, role_stats = [], None
    if raw_manifest is not None:
        manifest = bypath['package.json']
        require(manifest['mode'] in ('100644','100755'), 'Invalid manifest mode')
        roles, role_stats = registrations(raw_manifest, manifest, bypath)
    bytarget = defaultdict(list)
    for role in roles: bytarget[role['targetId']].append(role['fingerprint'])
    analyzer = sha(canonical({n:sha(Path(__file__).with_name(n).read_bytes()) for n in
                              ('clause_bounds.py','role_obligations.py','clause_evidence.py','flow_evidence.py')}))
    rows=[]; tasks=defaultdict(list); totals=Counter()
    for i,r in sorted(a.items()):
        p,f=b[i],c[i]; x=f['flow']; d=r['duplicationObservation']
        role_ids=sorted(bytarget.get(i, [])); lane=r['partition']
        # These are different metrics, not interchangeable numerators.
        state='DIRECT_UNREACHABLE_REVIEW' if x['provenUnreachableSites'] else 'NO_DIRECT_WITNESS' if x['state']=='MEASURED' else x['state']
        fields={
            'dead-file':dict(score=None,state='REGISTERED_ROLE_RETAIN_PENDING_REVIEW' if role_ids else 'UNASSESSED',
                             registeredRoles=role_ids,executionProven=False),
            'dead-code':dict(score=None,state=state,scope=x['scope'],sites=x['sites'],
                             unreachable=x['provenUnreachableSites'],unknown=x['unknownSites'],
                             minimumUnreachablePercent=x['minimumUnreachablePercent'],
                             possibleReachabilityPercent=x['possibleReachabilityPercent'],removableCodeConfirmed=False),
            'dup-code':dict(score=None,state=d['priority'],eligibleDefinitions=d['eligibleDefinitions'],
                            matchingDefinitions=d['matchingDefinitions'],structuralOverlapPercent=d['structuralOverlapPercent'],
                            exactObjectPeer=d['exactObjectPeer'],candidateGroups=p['candidateGroups'],
                            triagedGroups=p['triagedGroups'],redundancyConfirmed=False),
            'outdated-code':dict(score=None,state='UNASSESSED',supersessionConfirmed=False)}
        for k,v in fields.items():
            v['evidenceFingerprint']=sha(canonical(dict(clause=k,cell=i,revision=r['revision'],
                 analyzer=analyzer,snapshot=cs['tree'],input=r['evidenceFingerprint'],
                 review=sha(canonical(p)) if k=='dup-code' else None,
                 flow=f['evidenceFingerprint'] if k=='dead-code' else None,measurement=v)))
        row=dict(**{k:r[k] for k in KEYS},partition=lane,clauses=fields,healthScore=None,qualification='NOT_QUALIFIED')
        row['evidenceFingerprint']=fingerprint(row);rows.append(row)
        if x['provenUnreachableSites']:tasks['direct-unreachable-review'].append(i)
        if role_ids:tasks['registered-role-retain'].append(i)
        if d['priority']=='PRIORITY_REVIEW':tasks['structural-priority-review'].append(i)
        if 'no-detected-functional-connection' in r['reviewFlags']:
            tasks['missing-connection-with-registered-role' if role_ids else 'missing-connection-investigation'].append(i)
        if lane:
            totals[lane+'Sites']+=x['sites'];totals[lane+'Unreachable']+=x['provenUnreachableSites']
    summary=dict(schema=SCHEMA,status='DEX04G_CLAUSE_BOUNDS_PASS',commit=cs['commit'],tree=cs['tree'],records=len(rows),
        analyzerFingerprint=analyzer,priorEvidenceFingerprints=[s['evidenceFingerprint'] for s in (cs,rs,fs)],
        roleStats=role_stats,registeredRoleCells=len(bytarget),taskCounts={k:len(v) for k,v in sorted(tasks.items())},
        statementCounts=dict(totals),healthScoresIssued=0,healthScore=None,qualification='NOT_QUALIFIED')
    return rows,roles,dict(tasks),summary


def run(repo, clause_path, review_path, flow_path, out):
    bundles=[read_bundle(p,'assessment/',n,s) for p,n,s in (
        (clause_path,'clause-evidence.jsonl','eveos.dex.clause-evidence.v1'),
        (review_path,'cell-review-progress.jsonl','eveos.dex.review-workbench.v1'),
        (flow_path,'flow-evidence.jsonl','eveos.dex.direct-flow.v1'))]
    commit,tree,entries=snapshot(repo)
    a=bundles[0][2]; bypath={r['path']:r for r in a}
    require((commit,tree)==(bundles[0][0]['commit'],bundles[0][0]['tree']) and len(entries)==len(a)==len(bypath), 'Snapshot mismatch')
    require(all(e.path in bypath and (e.oid,e.mode)==(bypath[e.path]['revision'],bypath[e.path]['mode']) for e in entries), 'Git inventory mismatch')
    manifest=next(e for e in entries if e.path=='package.json')
    require(manifest.kind=='blob' and manifest.mode in ('100644','100755') and 0 < manifest.size <= 1024*1024,'Manifest unavailable')
    raw=git(repo,'cat-file','blob',manifest.oid)
    require(len(raw)==manifest.size,'Truncated manifest')
    rows,roles,tasks,summary=build(*bundles,raw_manifest=raw)
    files={'clause-bounds.jsonl':b''.join(canonical(r) for r in rows),'registered-roles.json':canonical(roles),'review-queues.json':canonical(tasks)}
    summary['artifactHashes']={n:sha(v) for n,v in files.items()};summary['evidenceFingerprint']=fingerprint(summary)
    out.mkdir(parents=True,exist_ok=False)
    for n,v in files.items():(out/n).write_bytes(v)
    (out/'summary.json').write_bytes(canonical(summary));print(summary['status'],json.dumps(summary,sort_keys=True))
    return summary


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('repo','clause','review','flow','out'):p.add_argument('--'+n,type=Path,required=True)
    a=p.parse_args();run(a.repo,a.clause,a.review,a.flow,a.out)
