"""Read-only staged-index admission preview. Not a publication gate."""
from collections import defaultdict, Counter
import hashlib
import uuid
from snapshot import git, Entry
from identity import MARKER_PREFIX_LINES, NAMESPACE, identity
from classification import classify
from taxonomy import refine
from awareness import read_reason
from relationships import inspect
from invalidation import plan
from workbench import BASE, TREE, canonical, require, sha


def index_delta(repo, base=BASE):
    # --cached excludes intent-to-add entries and never reads worktree content.
    raw = git(repo, 'diff', '--cached', '--raw', '--no-abbrev', '--no-renames', '-z', base, '--')
    parts = raw.split(b'\0')
    require(parts[-1]==b'' and len(parts)%2==1, 'Invalid index diff')
    result={}
    for header,path in zip(parts[0:-1:2],parts[1:-1:2]):
        before,after,old,new,status=header.decode('ascii').split()
        require(before.startswith(':') and status in ('A','D','M','T'),'Unsupported/unmerged index state')
        p=path.decode('utf-8',errors='strict')
        require(p not in result,'Duplicate staged path')
        result[p]=dict(oldMode=before[1:],newMode=after,oldOid=old,newOid=new,status=status)
    # Check unmerged entries independently even when no raw diff is produced.
    require(not git(repo,'ls-files','--unmerged','-z'),'Unmerged index')
    return result


def preview(repo, w):
    w.verify_repo(repo)
    delta=index_delta(repo)
    out=plan_delta(w,delta,lambda oid: git(repo,'cat-file','blob',oid),
                   lambda oid:int(git(repo,'cat-file','-s',oid)))
    require(index_delta(repo)==delta and git(repo,'rev-parse','HEAD').decode().strip()==BASE,
            'Index or HEAD changed during preview')
    return out


def plan_delta(w, delta, read_blob, size_blob):
    old={n['id']:n for n in w.graph['nodes']}; paths={n['path']:dict(n) for n in old.values()}
    ids=set(old); events=[]; changed=set(); blocked=[]; retired=set(); new_paths=set()
    # A removed and added path is ambiguous until lineage is authorized. No retirement is issued.
    removed={p for p,d in delta.items() if d['status']=='D'}
    added={p for p,d in delta.items() if d['status']=='A'}
    if removed and added: blocked.append('possible move/split/merge: explicit lineage review required')
    fingerprint=sha(canonical(delta))
    for path,d in sorted(delta.items()):
        prior=paths.get(path);status=d['status']
        require((prior is None)==(status=='A'),'Staged path/base mismatch')
        if prior:require((prior['mode'],prior['oid'])==(d['oldMode'],d['oldOid']),'Staged base object mismatch')
        if status=='D':
            retired.add(prior['id']);changed.add(prior['id']);del paths[path]
            events.append(dict(path=path,id=prior['id'],kind='retirement-proposal'));continue
        mode,oid=d['newMode'],d['newOid']
        require(mode in ('100644','100755','120000','160000'),'Unexpected staged mode')
        if prior:
            uid=prior['id'];kind='revision-proposal'
            if prior['mode']!=mode:blocked.append('mode change requires review: '+path)
        else:
            uid=str(uuid.uuid5(NAMESPACE,'index-draft\0'+fingerprint+'\0'+path));kind='birth-proposal'
            require(uid not in ids,'Proposed identity collision');ids.add(uid);new_paths.add(path)
        e=Entry(path,mode,'commit' if mode=='160000' else 'blob',oid,None)
        subsystem,category,placement,basis=classify(e);category,placement,basis=refine(path,category,placement,basis)
        paths[path]=dict(id=uid,path=path,oid=oid,mode=mode,category=category,subsystem=subsystem,
                         coverage='pending-staged-analysis',flags=[])
        changed.add(uid);events.append(dict(path=path,id=uid,kind=kind))
        if category=='unclassified':blocked.append('classification required: '+path)
    # Keep existing edges as historical candidates unless source changed; re-discover changed sources.
    nodes={n['id']:n for n in paths.values()}; current=set(nodes)
    edges={(e['source'],e['target'],e['kind']) for e in w.graph['edges'] if e['source'] in current-changed and e['target'] in current}
    groups=defaultdict(set)
    for g in w.graph['groups']:
        groups[g['kind'],g['key']].update(set(g['ids']) & (current-changed))
    budget=16*1024*1024;read=0
    marker_ids={i:i for i in ids}
    for path in sorted(paths):
        n=paths[path];i=n['id']
        if i not in changed:continue
        mode=n['mode'];oid=n['oid'];size=size_blob(oid) if mode in ('100644','100755') else None
        e=Entry(path,mode,'blob' if mode!='160000' else 'commit',oid,size)
        reason=read_reason(e,n)
        if reason or read+size>budget:
            n['coverage']=reason or 'staged-budget-metadata-only';continue
        data=read_blob(oid);require(len(data)==size,'Truncated staged blob');read+=size
        try:text=data.decode('utf-8-sig') if b'\0' not in data else None
        except UnicodeDecodeError:text=None
        if text is None:n['coverage']='nontext-metadata-only';continue
        # Detect supported inline markers; never adopt an unreviewed ID automatically.
        proposal,state=identity(e,'index-draft',text.splitlines()[:MARKER_PREFIX_LINES],'inline-candidate')
        if state=='observed-unqualified' and proposal!=i:
            blocked.append(('duplicate or conflicting' if proposal in marker_ids else 'unregistered')+' inline identity: '+path)
            marker_ids[proposal]=i
        links,names,flags=inspect(path,text,set(paths),n['category'])
        n['coverage']='staged-candidate-analysis';n['flags']=flags
        for target,k in links:edges.add((i,paths[target]['id'],k))
        if n['category']=='source-candidate':
            for name in names:groups['name-overlap-candidate',hashlib.sha256(name.encode()).hexdigest()].add(i)
            if size:groups['exact-blob-candidate',oid].add(i)
    graph=dict(w.graph,nodes=list(nodes.values()),edges=[dict(source=a,target=b,kind=k) for a,b,k in sorted(edges)],
               groups=[dict(kind=k,key=v,ids=sorted(m)) for (k,v),m in sorted(groups.items()) if m],tree='index-draft:'+fingerprint)
    # Reuse existing adaptive invalidation engine, not a second propagation algorithm.
    impact=plan(w.graph,graph)
    return dict(schema='eveos.dex.index-admission-preview.v1',base=BASE,baseTree=TREE,indexDeltaFingerprint=fingerprint,
                stagedChanges=len(delta),candidateCells=len(nodes),events=events,eventCounts=dict(Counter(e['kind'] for e in events)),
                affectedCandidates=impact['candidates'],affectedCandidateCount=len(impact['candidates']),reviewSubsystems=impact['reviewSubsystems'],
                bytesRead=read,additionalBlockers=sorted(set(blocked)),
                qualification='NOT_QUALIFIED',identityIssuance='DRAFT_NOT_ISSUED',
                evidenceStatus='HISTORICAL_BASELINE_ONLY' if delta else 'BASELINE_UNQUALIFIED',
                completeness='UNPROVEN',limitations=['Only changed staged blobs scanned; existing unresolved references may gain new targets',
                'New asset/manifest/dynamic connections and semantic equivalence not fully reassessed',
                'No score or identity issuance; no commit/push authorization'])
