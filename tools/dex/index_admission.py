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

HISTORICAL_LITERAL_SOURCE_LIMIT = 64


def decode_delta(raw):
    parts = raw.split(b'\0')
    require(parts[-1]==b'' and len(parts)%2==1, 'Invalid index diff')
    result={}
    for header,path in zip(parts[0:-1:2],parts[1:-1:2]):
        before,after,old,new,status=header.decode('ascii').split()
        require(before.startswith(':') and status in ('A','D','M','T'),'Unsupported/unmerged index state')
        p=path.decode('utf-8',errors='strict')
        require(p not in result,'Duplicate staged path')
        result[p]=dict(oldMode=before[1:],newMode=after,oldOid=old,newOid=new,status=status)
    return result


def index_delta(repo, base=BASE):
    # --cached excludes intent-to-add entries and never reads worktree content.
    raw = git(repo,'diff','--cached','--raw','--no-abbrev','--no-renames','-z',base,'--')
    require(not git(repo,'ls-files','--unmerged','-z'),'Unmerged index')
    return decode_delta(raw)


def staged_birth_id(base, fingerprint, path):
    basis=fingerprint if base==BASE else base+'\0'+fingerprint
    return str(uuid.uuid5(NAMESPACE,'index-draft\0'+basis+'\0'+path))


def staged_correspondence_claims(stage, earlier, fingerprint):
    """Check ID/path claims before using a retained artifact for overlap diagnostics."""
    prior={node['id']:node['path'] for node in earlier.graph['nodes']}
    prior_paths=set(prior.values())
    events,rows=stage.get('events'),stage.get('affectedCandidates')
    require(isinstance(events,list) and type(stage.get('stagedChanges')) is int
            and stage['stagedChanges']==len(events) and isinstance(rows,list)
            and type(stage.get('affectedCandidateCount')) is int and stage['affectedCandidateCount']==len(rows),
            'Invalid staged correspondence counts')
    event_paths,declared,births={},{},{}
    for event in events:
        require(isinstance(event,dict),'Invalid staged event')
        cid,path,kind=event.get('id'),event.get('path'),event.get('kind')
        require(isinstance(cid,str) and isinstance(path,str) and path and cid not in declared
                and path not in event_paths,'Duplicate or invalid staged event identity')
        if kind=='birth-proposal':
            require(cid not in prior and path not in prior_paths and cid==staged_birth_id(earlier.commit,fingerprint,path),
                    'Staged birth proposal differs from its exact draft identity')
            births[cid]=path
        else:
            require(kind in ('revision-proposal','retirement-proposal') and prior.get(cid)==path,
                    'Staged event differs from the exact predecessor identity and path')
        declared[cid]=path
        event_paths[path]=kind
    require(bool(events)==(fingerprint!=sha(canonical({}))),'Staged event population contradicts its delta fingerprint')
    known,seen=prior|births,set()
    for row in rows:
        require(isinstance(row,dict) and isinstance(row.get('id'),str)
                and row['id'] in known and row['id'] not in seen and known[row['id']]==row.get('path'),
                'Staged candidate differs from its exact identity and path')
        seen.add(row['id'])
    return event_paths,seen & prior.keys()


def reconcile_committed_preview(repo, earlier, current, comparison, path, digest):
    """Relate a pinned provisional preview to Git without consuming its conclusions."""
    import json
    from cell_review import HEX, read_bounded, unique_fields
    require(HEX.fullmatch(digest),'An exact staged preview SHA-256 is required')
    raw=read_bounded(path.absolute())
    require(sha(raw)==digest,'Staged preview digest differs')
    stage=json.loads(raw,object_pairs_hook=unique_fields)
    require(stage.get('schema')=='eveos.dex.index-admission-preview.v1'
            and (stage.get('base'),stage.get('baseTree'),stage.get('scorecardSha256'),stage.get('ledgerSha256'))
                ==(earlier.commit,earlier.tree,earlier.scorecard_sha256,earlier.summary['ledgerSha256'])
            and stage.get('qualification')=='NOT_QUALIFIED' and stage.get('identityIssuance')=='DRAFT_NOT_ISSUED',
            'Staged preview does not bind the exact predecessor or has non-provisional status')
    staged=stage.get('indexDeltaFingerprint')
    require(isinstance(staged,str) and HEX.fullmatch(staged),'Invalid staged delta fingerprint')
    events,staged_ids=staged_correspondence_claims(stage,earlier,staged)
    parents=git(repo,'rev-list','--parents','-n','1',current.commit).decode('ascii').split()
    base=dict(previewSha256=digest,stagedDeltaSha256=staged,qualificationCarried=False,
              identityCarried=False,committedReassessmentSource='EXACT_COMMITTED_COMPARISON')
    if parents!=[current.commit,earlier.commit]:
        return dict(**base,state='NOT_A_DIRECT_LINEAR_SUCCESSOR')
    committed=decode_delta(git(repo,'diff-tree','--no-commit-id','-r','--raw','--no-abbrev','--no-renames','-z',
                               earlier.commit,current.commit,'--'))
    fingerprint=sha(canonical(committed))
    state=('NO_STAGED_CHANGES' if staged==sha(canonical({})) else
           'EXACT_STAGED_DELTA_COMMITTED' if staged==fingerprint else 'COMMITTED_DELTA_DIFFERS')
    if state=='EXACT_STAGED_DELTA_COMMITTED':
        kinds={'A':'birth-proposal','D':'retirement-proposal','M':'revision-proposal','T':'revision-proposal'}
        require(events=={p:kinds[row['status']] for p,row in committed.items()},
                'Staged event population differs from the exact committed delta')
    real_ids={row['id'] for row in comparison['candidateImpacts']}
    return dict(**base,state=state,committedDeltaSha256=fingerprint,candidateOverlapAuthority='NONE',
                previewExistingCandidates=len(staged_ids),sharedCandidateIds=len(staged_ids & real_ids),
                previewOnly=len(staged_ids-real_ids),committedOnly=len(real_ids-staged_ids))


def preview(repo, w):
    w.verify_repo(repo)
    return preview_index(repo,w,BASE,TREE)


def preview_current(repo, scorecard, scorecard_pin, ledger_path):
    from advisory import include_historical_cohort_dependencies
    from advisory_query import View
    from scorecard import exact_ledger
    require(scorecard_pin,'Current staged preview requires a pinned advisory scorecard')
    view=View(repo,'HEAD',scorecard,scorecard_pin)
    ledger,_,pin=exact_ledger(repo,view.commit,ledger_path)
    active=view.verify_ledger(ledger,pin,'Staged preview')
    reserved={row['id'] for row in ledger['records'] if row['state']=='retired'}
    stage=preview_index(repo,view,view.commit,view.tree,reserved=reserved)
    stage=include_historical_contract_peers(view,stage,active)
    stage=include_historical_cohort_dependencies(view,stage)
    return dict(stage,ledgerSha256=pin,scorecardSha256=view.scorecard_sha256,
                historicalCohortContinuity=view.summary.get('historicalCohortContinuity',
                    dict(state='LEGACY_SCORECARD_PROVENANCE_UNAVAILABLE')))


def include_historical_contract_peers(view, result, active):
    """Carry only a recheck hint for peers in the pinned, pre-stage evidence."""
    paths={cid:path for cid,path,_,_ in active}
    staged={event['id'] for event in result['events'] if event['id'] in paths}
    groups={group['id']:group for cell in staged for group in view.group_membership.get(cell,())
            if group['kind'] in ('boolean-signal-contract','guarded-owner-route')
            and group['status']=='INVESTIGATE'}
    if not groups:
        return dict(result,historicalPeerReviewSubsystems=[])
    affected={row['id']:row for row in result['affectedCandidates']}
    subsystems={node['id']:node['subsystem'] for node in view.graph['nodes']}
    peer_subsystems=set()
    for group in groups.values():
        kind=group['kind']
        require(all(cid in paths for cid in group['members']),'Historical advisory peer differs from exact draft ledger')
        peers=set(group['members'])-staged
        if kind=='guarded-owner-route':
            route=group['ownerRoute']
            predecessor,successor=route['predecessor'],route['successor']
            require(predecessor!=successor and {predecessor,successor}==set(group['members']),
                    'Historical guarded route differs from exact draft members')
            # Reopen the affected predecessor, not the successor's Outdated Code clause.
            peers=peers & {predecessor} if successor in staged else set()
        reason='historical-advisory-peer:'+kind
        for cid in peers:
            row=affected.setdefault(cid,dict(id=cid,path=paths[cid],state='reassessment-candidate',reasons=[]))
            row['reasons']=sorted(set(row['reasons'])|{reason})
            peer_subsystems.add(subsystems[cid])
    return dict(result,affectedCandidates=[affected[cid] for cid in sorted(affected)],affectedCandidateCount=len(affected),
                historicalPeerReviewSubsystems=sorted(peer_subsystems))

def include_staged_delegation_rechecks(repo, view, delta, result):
    """Use exact staged objects for historical delegation leads, not test execution or admission."""
    from advisory_health import merge_review_reassessments
    from advisory_source import written_delegation_rechecks
    from role_obligations import recorded_registration_roles, registrations, written_delegation_role_recheck
    if not delta or not getattr(view,'rows',None):
        return result
    current=dict(view.rows)
    for event in result['events']:
        cid,path=event['id'],event['path']
        if event['kind']=='retirement-proposal':
            current.pop(cid,None)
        else:
            obj=delta[path]
            current[cid]=dict(id=cid,path=path,revision=obj['newOid'],mode=obj['newMode'])
    compare_roles=None
    if obj:=delta.get('package.json'):
        def staged_roles():
            if obj['status']=='D':
                return []
            oid=obj['newOid']
            if obj['newMode'] not in ('100644','100755') or int(git(repo,'cat-file','-s',oid))>1024*1024:
                return None
            paths={r['path']:r for r in current.values()}
            raw=git(repo,'cat-file','blob',oid)
            try:
                return registrations(raw,paths['package.json'],paths)[0]
            except (ValueError,AttributeError):
                return None
        compare_roles=written_delegation_role_recheck(lambda:recorded_registration_roles(view),staged_roles)
    changes=list(written_delegation_rechecks(view.rows,current,role_recheck=compare_roles))
    if not changes:
        return result
    candidates=merge_review_reassessments(result['affectedCandidates'],changes,exact_reasons=True)
    subsystems={view.rows[c]['subsystem'] for c,_,_ in changes}
    return dict(result,affectedCandidates=candidates,affectedCandidateCount=len(candidates),
                reviewSubsystems=sorted(set(result['reviewSubsystems'])|subsystems))


def preview_index(repo, view, base, tree, *, reserved=()):
    delta=index_delta(repo,base)
    out=plan_delta(view,delta,lambda oid: git(repo,'cat-file','blob',oid),
                   lambda oid:int(git(repo,'cat-file','-s',oid)),base=base,tree=tree,reserved=reserved)
    out=include_staged_delegation_rechecks(repo,view,delta,out)
    require(index_delta(repo,base)==delta and git(repo,'rev-parse','HEAD').decode().strip()==base,
            'Index or HEAD changed during preview')
    from advisory_health import merge_review_reassessments, staged_review_reassessments
    from cell_review_policy import REASSESSMENT_PINS, reassessment_pins
    touched=defaultdict(list)
    def record(cid,kind,evidence,prior,paths):
        item=dict(clause=kind,stagedInputs=paths,priorState=prior['state'] if prior else 'CURRENT_REVIEW',
                  priorObligationSha256=(prior or {}).get('obligationSha256'),qualificationCarried=False)
        if pins:=reassessment_pins(evidence):
            item.update(zip(REASSESSMENT_PINS,pins))
        else:
            item['binding']='PRIOR_REVIEW_PINS_UNAVAILABLE'
        touched[cid].append(item)
    rechecks,unavailable=staged_review_reassessments(getattr(view,'rows',{}),out['events'],
                                                    summary=getattr(view,'summary',None),on_match=record)
    if unavailable:
        out['independentReviewInputsUnavailable']=unavailable
    if rechecks:
        candidates=merge_review_reassessments(out['affectedCandidates'],rechecks)
        for row in candidates:
            if matches:=touched.get(row['id']):
                row['stagedReviewInputs']=sorted(matches,key=canonical)
        out.update(affectedCandidates=candidates,affectedCandidateCount=len(candidates))
    return out


def plan_delta(w, delta, read_blob, size_blob, *, base=BASE, tree=TREE, reserved=()):
    old={n['id']:n for n in w.graph['nodes']}; paths={n['path']:dict(n) for n in old.values()}
    ids=set(old)|set(reserved); events=[]; changed=set(); blocked=[]; retired=set(); new_paths=set()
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
            uid=staged_birth_id(base,fingerprint,path);kind='birth-proposal'
            require(uid not in ids,'Proposed identity collision');ids.add(uid);new_paths.add(path)
        e=Entry(path,mode,'commit' if mode=='160000' else 'blob',oid,None)
        subsystem,category,placement,basis=classify(e);category,placement,basis=refine(path,category,placement,basis)
        paths[path]=dict(id=uid,path=path,oid=oid,mode=mode,category=category,subsystem=subsystem,
                         coverage='pending-staged-analysis',flags=[])
        changed.add(uid);events.append(dict(path=path,id=uid,kind=kind))
        if category=='unclassified':blocked.append('classification required: '+path)
    # Keep existing edges as historical candidates unless source changed; re-discover changed sources.
    nodes={n['id']:n for n in paths.values()}; current=set(nodes); path_names=set(paths)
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
        links,names,flags=inspect(path,text,path_names,n['category'])
        n['coverage']='staged-candidate-analysis';n['flags']=flags
        for target,k in links:edges.add((i,paths[target]['id'],k))
        if n['category']=='source-candidate':
            for name in names:groups['name-overlap-candidate',hashlib.sha256(name.encode()).hexdigest()].add(i)
            if size:groups['exact-blob-candidate',oid].add(i)
    # An exact prior source with an unresolved relative reference may acquire its first edge.
    # Recheck only that known class, and admit no claims about remaining dynamic or absent consumers.
    historical=sorted((n for n in nodes.values() if n['id'] not in changed
                       and 'unresolved-relative-reference' in n['flags']),key=lambda n:n['path']) if new_paths else []
    rechecked=0
    for n in historical[:HISTORICAL_LITERAL_SOURCE_LIMIT]:
        mode,oid=n['mode'],n['oid']
        size=size_blob(oid) if mode in ('100644','100755') else None
        e=Entry(n['path'],mode,'blob',oid,size)
        if read_reason(e,n) or read+size>budget:
            continue
        data=read_blob(oid);require(len(data)==size,'Truncated historical blob');read+=size
        try:
            text=data.decode('utf-8-sig') if b'\0' not in data else None
        except UnicodeDecodeError:
            text=None
        if text is None:
            continue
        rechecked+=1
        links,_,_=inspect(n['path'],text,path_names,n['category'])
        edges.update((n['id'],paths[target]['id'],kind) for target,kind in links if target in new_paths)
    graph=dict(w.graph,nodes=list(nodes.values()),edges=[dict(source=a,target=b,kind=k) for a,b,k in sorted(edges)],
               groups=[dict(kind=k,key=v,ids=sorted(m)) for (k,v),m in sorted(groups.items()) if m],tree='index-draft:'+fingerprint)
    # Reuse existing adaptive invalidation engine, not a second propagation algorithm.
    impact=plan(w.graph,graph)
    return dict(schema='eveos.dex.index-admission-preview.v1',base=base,baseTree=tree,indexDeltaFingerprint=fingerprint,
                stagedChanges=len(delta),candidateCells=len(nodes),events=events,eventCounts=dict(Counter(e['kind'] for e in events)),
                affectedCandidates=impact['candidates'],affectedCandidateCount=len(impact['candidates']),reviewSubsystems=impact['reviewSubsystems'],
                bytesRead=read,additionalBlockers=sorted(set(blocked)),
                historicalLiteralBirthRecheck=dict(eligible=len(historical),rechecked=rechecked,
                                                    incomplete=rechecked!=len(historical)),
                qualification='NOT_QUALIFIED',identityIssuance='DRAFT_NOT_ISSUED',
                evidenceStatus='HISTORICAL_BASELINE_ONLY' if delta else 'BASELINE_UNQUALIFIED',
                completeness='UNPROVEN',limitations=['Changed staged blobs plus a bounded recheck of previously unresolved relative references on staged births',
                'New asset/manifest/dynamic connections and semantic equivalence not fully reassessed',
                'An omitted cell is not established unaffected',
                'No score or identity issuance; no commit/push authorization'])
