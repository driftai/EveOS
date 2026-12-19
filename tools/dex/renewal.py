"""Prepare an evidence-bound held renewal. Never edit a live source or issue health scores."""
import argparse
import difflib
import hashlib
import json
import os
from pathlib import Path
import subprocess
import zipfile

BASE='874e94b5eff431f5206a0a663bfd4d54ebc3e47b'
TREE='76496fc1a139dea1bd2463a0094aa580569e5dec'
TARGET='js/modules/features/scraper/storage/cache-wikipedia-components/cw-view.js'
ID='d4b8a193-b3cf-568f-ae84-9c7a5f85a510'
REV='293c7d3176893376b73f939bf452a376712a27bd'
PARSER_SHA='fdb08546776ec6228b03e8d02b40d4ab3255bae5f401adba7ff5dad927ac5c9c'
REMOVAL='''
        if (!entryData) {
            if (window.CacheUI) {
                CacheUI.showToast('No cached data. Search within this entry to populate cache.', 'warning');
            }
            return;
        }

        if (window.CacheUI) {
            CacheUI.displayCachedData(entryData, title);
        }
'''


def sha(data):return hashlib.sha256(data).hexdigest()
def canonical(obj):return (json.dumps(obj,sort_keys=True,separators=(',',':'),ensure_ascii=False)+'\n').encode('utf-8')
def blob(data):return hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
def require(ok,msg):
    if not ok:raise ValueError(msg)


def read_bundle(p,prefix):
    with zipfile.ZipFile(p) as z:
        names=z.namelist();require(len(names)==len(set(names)), 'Duplicate ZIP entries')
        s=json.loads(z.read(prefix+'/summary.json'));r=json.loads(z.read('receipt.json'))
        require(r['summary']==s,'Receipt summary mismatch')
        require((s['commit'],s['tree'])==(BASE,TREE),'Wrong evidence baseline')
        artifacts={n:z.read(prefix+'/'+n) for n in s['artifactHashes']}
        require(all(sha(v)==s['artifactHashes'][n] for n,v in artifacts.items()),'Artifact mismatch')
        return s,artifacts


def candidate(source):
    require(blob(source)==REV,'Original blob mismatch')
    old=source.decode('utf-8');anchor='        return;\n'+REMOVAL
    require(old.count(anchor)==1,'Missing unique removal anchor')
    new=old.replace(anchor,'        return;\n',1)
    require(len(old.splitlines())-len(new.splitlines())==11,'Unexpected deletion scope')
    return new.encode('utf-8')


def build(source,bounds,flow,discovery):
    bs,ba=bounds;fs,fa=flow;ds,da=discovery
    require(bs['priorEvidenceFingerprints'][-1]==fs['evidenceFingerprint'],'Flow chain mismatch')
    rows=[json.loads(l) for l in ba['clause-bounds.jsonl'].splitlines()]
    byid={r['id']:r for r in rows};require(len(rows)==len(byid)==len({r['path'] for r in rows})==5241,'Inventory mismatch')
    row=byid[ID];d=row['clauses']['dead-code']
    require((row['path'],row['revision'],row['mode'])==(TARGET,REV,'100644'),'Cell mismatch')
    require((d['sites'],d['unreachable'],d['score'],d['removableCodeConfirmed'])==(32,2,None,False),'Unexpected clause evidence')
    witnesses=json.loads(fa['unreachable-review.json']);require(len(witnesses)==1,'Unexpected witness population')
    w=witnesses[0];require((w['id'],w['path'],w['revision'])==(ID,TARGET,REV),'Witness binding mismatch')
    frows=[json.loads(l) for l in fa['flow-evidence.jsonl'].splitlines()]
    matches=[f for f in frows if f['id']==ID];require(len(matches)==1,'Flow identity mismatch')
    f=matches[0];require(f['flow']==w['flow'] and f['evidenceFingerprint']==w['evidenceFingerprint'] and sha(canonical({k:v for k,v in f.items() if k!='evidenceFingerprint'}))==w['evidenceFingerprint'],'Flow record mismatch')
    require(sha(canonical({k:v for k,v in row.items() if k!='evidenceFingerprint'}))==row['evidenceFingerprint'],'Clause record mismatch')
    require([(v['line'],v['terminatorLine'],v['kind']) for v in w['flow']['witnesses']]==[(64,62,'IfStatement'),(71,62,'IfStatement')],'Witness positions mismatch')
    graph=json.loads(da['graph.json']);ctx=json.loads(da['contexts.json']);nodes={n['id']:n for n in graph['nodes']}
    require(len(nodes)==len(byid) and all((nodes[i]['path'],nodes[i]['oid'],nodes[i]['mode'])==(r['path'],r['revision'],r['mode']) for i,r in byid.items()),'Graph identity mismatch')
    contexts={c['id']:c for c in ctx['contexts']}
    affected=[dict(kind=e['kind'],source=nodes[e['source']]['path'],target=nodes[e['target']]['path']) for e in graph['edges'] if ID in (e['source'],e['target'])]
    memberships=sorted({contexts[m['context']]['label'] for m in ctx['memberships'] if m['cell']==ID and contexts[m['context']]['kind']=='entry-candidate'})
    new=candidate(source)
    patch=''.join(difflib.unified_diff(source.decode().splitlines(True),new.decode().splitlines(True),fromfile='a/'+TARGET,tofile='b/'+TARGET)).encode()
    summary=dict(schema='eveos.dex.held-renewal.v1',status='HELD_NOT_APPLIED',base=BASE,tree=TREE,cellId=ID,path=TARGET,originalRevision=REV,candidateRevision=blob(new),identityAction='PRESERVE_ON_QUALIFIED_ADMISSION',removedPhysicalLines=11,priorEvidenceFingerprint=bs['evidenceFingerprint'],flowEvidenceFingerprint=fs['evidenceFingerprint'],discoveryGraphSha256=ds['artifactHashes']['graph.json'],candidateRelationships=affected,candidateContexts=memberships,healthScore=None,publicationQualification='NOT_QUALIFIED',requires=['runtime asset fingerprint synchronization','affected existing smoke and guardrails','exact candidate tree reassessment','explicit publication admission'])
    return new,patch,summary,w['flow']['witnesses']


def git(repo,*args):
    env={k:v for k,v in os.environ.items() if not k.upper().startswith('GIT_')}
    env.update(GIT_OPTIONAL_LOCKS='0',GIT_NO_REPLACE_OBJECTS='1')
    return subprocess.check_output(['git','-C',str(repo),*args],env=env)


def run(repo,prior,flow,discovery,parser,out):
    require(git(repo,'rev-parse','HEAD').decode().strip()==BASE and git(repo,'rev-parse','HEAD^{tree}').decode().strip()==TREE,'Git baseline mismatch')
    require(git(repo,'rev-parse','HEAD:'+TARGET).decode().strip()==REV,'Target blob mismatch')
    require(sha(parser.read_bytes())==PARSER_SHA,'Parser integrity mismatch')
    source=git(repo,'cat-file','blob',REV)
    new,patch,s,w=build(source,read_bundle(prior,'assessment'),read_bundle(flow,'assessment'),read_bundle(discovery,'discovery'))
    out.mkdir(parents=True,exist_ok=False)
    # Temporary source copies are outside the repository and removed after the focused test.
    import tempfile
    with tempfile.TemporaryDirectory(prefix='dex-renewal-') as tmp:
        t=Path(tmp);a=t/'before.js';b=t/'after.js';a.write_bytes(source);b.write_bytes(new)
        env={k:v for k,v in os.environ.items() if k.upper() not in ('NODE_OPTIONS','NODE_PATH') and not k.upper().startswith('GIT_')}
        raw=subprocess.check_output(['node',str(Path(__file__).with_name('test_cache_renewal.cjs')),str(a),str(b),str(parser.resolve())],env=env,timeout=30)
    test=json.loads(raw);require(test['status']=='DEX04H_CACHE_BEHAVIOR_PASS' and test['before']['witnesses']==w and test['after']['witnesses']==[],'Focused proof mismatch')
    (out/'renewal.patch').write_bytes(patch);(out/'behavior.json').write_bytes(canonical(test))
    # Exact-index check only; no application, staging, or source change.
    git(repo,'apply','--check','--cached',str((out/'renewal.patch').resolve()))
    s.update(status='DEX04H_HELD_RENEWAL_PASS',focusedCases=test['cases'],negativeControl=test['negativeControl'],beforeSites=test['before']['sites'],afterSites=test['after']['sites'],beforeWitnesses=len(w),afterWitnesses=0,indexPatchCheck='PASS',artifactHashes={n:sha((out/n).read_bytes()) for n in ('renewal.patch','behavior.json')})
    s['evidenceFingerprint']=sha(canonical(s));(out/'summary.json').write_bytes(canonical(s));print(s['status'],json.dumps(s,sort_keys=True));return s


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('repo','prior','flow','discovery','parser','out'):p.add_argument('--'+n,type=Path,required=True)
    a=p.parse_args();run(a.repo,a.prior,a.flow,a.discovery,a.parser,a.out)
