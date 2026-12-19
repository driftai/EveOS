"""Build a portable draft ledger from independently reconciled Genesis evidence."""
from pathlib import Path
from collections import Counter, defaultdict
from contextlib import closing
import argparse
import hashlib
import json
import re
import sqlite3
import sys
import uuid
from snapshot import git, snapshot
from identity import NAMESPACE
from classification import classify
from ledger import bound_active_records, reconcile, seed, transition, valid_path, validate
from taxonomy import refine
def canonical(obj):
    return (json.dumps(obj,sort_keys=True,ensure_ascii=True,separators=(',',':'))+'\n').encode()
def profiles_from_draft(commit, tree, entries, draft):
    """Reconcile classification against the preserved draft ledger's exact snapshot."""
    records = bound_active_records(commit,tree,entries,draft)
    profiles = []
    for entry in entries:
        record = records[entry.path]
        subsystem, category, placement, basis = classify(entry)
        category, placement, basis = refine(entry.path, category, placement, basis)
        profiles.append(dict(id=record['id'],path=entry.path,category=category,placement=placement,
                             basis=basis,subsystem=subsystem,assessment='not-assessed'))
    return profiles
def path_object(repo, commit, path):
    raw = git(repo,'ls-tree','-z',commit,'--',':(literal)'+path)
    if not raw:
        return None
    meta, name = raw[:-1].split(b'\t',1)
    mode, kind, oid = meta.decode('ascii').split()
    if name.decode('utf-8')!=path:
        raise ValueError('Restoration witness path does not resolve exactly')
    return mode, oid
def restoration_proofs(repo, base, sides, witnesses):
    """Prove exact revival and uninterrupted same-path, same-mode edits in draft history."""
    from cell_review_policy import read_json

    accepted, chains, evidence = set(), {}, []
    original = {r['id']:r for r in base['records'] if r['state']=='retired'}
    for side, uid, path, draft_file, digest in witnesses:
        if side not in ('left','right') or not valid_path(path):
            raise ValueError('Invalid restoration witness side or path')
        index = int(side=='right')
        key = index,uid
        branch = sides[index]
        before = original.get(uid)
        end = next((row for row in branch['records'] if row['id']==uid),None)
        if not before or not end or key in accepted:
            raise ValueError('Restoration witness must identify one reserved cell per branch')
        if index not in chains:
            prev, chain = base['commit'], {}
            revision_range = prev+'..'+branch['commit']
            for line in git(repo,'log','--reverse','--format=%H %P',revision_range).decode().splitlines():
                rev, *parents = line.split()
                if parents!=[prev]:
                    raise ValueError('Restoration witness requires a linear branch history')
                chain[rev] = prev, True
                prev = rev
            if prev!=branch['commit']:
                raise ValueError('Restoration witness does not reach verified branch tip')
            chains[index] = chain
        chain = chains[index]
        draft = validate(read_json(Path(draft_file).absolute(), digest))
        restored = draft['commit']
        if restored not in chain:
            raise ValueError('Restoration commit must be an exact object on the witnessed branch')
        if draft['tree']!=git(repo,'rev-parse',restored+'^{tree}').decode().strip():
            raise ValueError('Restoration draft tree mismatch')
        mapped = dict(before,path=path,state='active')
        mapped.pop('retired',None)
        if mapped!=next((r for r in draft['records'] if r['id']==uid),None):
            raise ValueError('Restoration draft does not bind the exact retired identity')
        old = before['mode'], before['oid']
        retired = before.get('retired','')
        if not isinstance(retired,str) or not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}',retired) or git(
                repo,'merge-base',retired,base['commit']).decode().strip()!=retired:
            raise ValueError('Retirement must be anchored in common Git history')
        _, *retirement_parents = git(repo,'rev-list','--parents','-n','1',retired).decode().split()
        if (len(retirement_parents)!=1 or path_object(repo,retirement_parents[0],before['path'])!=old
                or path_object(repo,retired,before['path']) is not None):
            raise ValueError('Retirement witness does not match the frozen object')
        previous, _ = chain[restored]
        if previous!=base['commit']:
            prior = path_object(repo,base['commit'],path)
            changes = git(repo,'log','--reverse','--full-history','--no-renames','--format=%H',
                          base['commit']+'..'+previous,'--',':(literal)'+path).decode().splitlines()
            for step in changes:
                obj = path_object(repo,step,path)
                if prior is None and obj==old:
                    raise ValueError('Earlier exact-object introduction needs explicit restoration lineage: '+uid)
                prior = obj
        if path_object(repo,previous,path) is not None or path_object(repo,restored,path)!=old:
            raise ValueError('Restoration must introduce the exact retired object and mode')
        require_continuous_branch_path(repo,mapped,restored,branch['commit'],chain,
            lambda rev,name:path_object(repo,rev,name),'Restoration')
        expected = dict(before,path=path,state='active',oid=end['oid'])
        expected.pop('retired')
        if end!=expected:
            raise ValueError('Restoration witness does not describe the active branch record')
        accepted.add(key)
        evidence.append(dict(side=side,id=uid,path=path,retiredCommit=retired,restoredCommit=restored,draftSha256=digest))
    return accepted,evidence
def branch_history(repo, common, tip, label):
    previous, chain = common, {}
    for line in git(repo,'log','--reverse','--first-parent','--format=%H %P',common+'..'+tip).decode().splitlines():
        step,*parents = line.split()
        if parents[:1]!=[previous]:
            raise ValueError(label+' requires the exact common first-parent history')
        chain[step] = previous, len(parents)==1
        previous = step
    if previous!=tip:
        raise ValueError(label+' history does not reach the exact branch tip')
    return chain
def simple_branch_birth(row, chain, object_at, label):
    uid,path,start = row['id'],row['path'],row.get('born')
    if (not isinstance(start,str) or start not in chain or row.get('parents')
            or str(uuid.uuid5(NAMESPACE,start+'\0'+path))!=uid):
        raise ValueError(label+' lacks an exact simple birth: '+uid)
    parent,single = chain[start]
    obj = object_at(start,path)
    if not single or object_at(parent,path) is not None or not obj or obj[0]!=row['mode']:
        raise ValueError(label+' birth object or mode is unsupported: '+uid)
    return start
def require_continuous_branch_path(repo, row, start, stop, chain, object_at, label, *, allow_merges=False):
    if stop==start:
        return
    path = row['path']
    changes = git(repo,'log','--reverse','--full-history','--no-renames','--format=%H',
                  start+'..'+stop,'--',':(literal)'+path).decode().splitlines()
    for rev in changes:
        obj = object_at(rev,path)
        if (not allow_merges and (rev not in chain or not chain[rev][1])) or not obj or obj[0]!=row['mode']:
            raise ValueError(label+' path history needs explicit lineage review: '+row['id'])
def verify_established_active_paths(repo, base, branches, *, verified_moves=()):
    """Use full path history even when the branch tip still has identical bytes."""
    original = {row['id']:row for row in base['records'] if row['state']=='active'}
    common = base['commit']
    for side,draft in enumerate(branches):
        if not draft['records']: continue  # A fully replayed side has no endpoint-only work.
        tip = draft['commit']
        changed = set(git(repo,'log','--format=','--name-only','-z','--no-renames','--full-history',
                          '--diff-merges=separate',common+'..'+tip).decode('utf-8').split('\0'))
        for row in draft['records']:
            prior = original.get(row['id'])
            if prior is None or row['state']!='active':
                continue
            if (row['path'],row['mode'])!=(prior['path'],prior['mode']):
                if (side,row['id']) not in verified_moves:
                    raise ValueError('Established identity move or mode change needs explicit lineage review: '+row['id'])
                continue
            if row['path'] in changed:
                require_continuous_branch_path(repo,row,common,tip,None,
                    lambda rev,path:path_object(repo,rev,path),'Established active',allow_merges=True)

def established_move_proofs(repo, base, sides, moves):
    """Prove a declared single committed move, with continuous history either side."""
    original = {row['id']:row for row in base['records'] if row['state']=='active'}
    common, proofs, verified, chains = base['commit'], [], set(), {}
    def object_at(commit,path):
        return path_object(repo,commit,path)

    for label,uid,edge in moves:
        if label not in ('left','right'):
            raise ValueError('Invalid branch move witness side')
        side = int(label=='right')
        before = original.get(uid)
        branch = sides[side]
        after = next((row for row in branch['records'] if row['id']==uid and row['state']=='active'),None)
        if not before or not after or (side,uid) in verified or before['path']==after['path'] or before['mode']!=after['mode']:
            raise ValueError('Branch move witness must name one established same-mode identity and different paths')
        tip = branch['commit']
        if side not in chains:
            chains[side] = branch_history(repo,common,tip,'Established move')
        chain = chains[side]
        if edge not in chain or not chain[edge][1]:
            raise ValueError('Branch move witness must name an exact single-parent edge on the selected branch')
        parent = chain[edge][0]
        old,new = before['path'],after['path']
        obj = object_at(parent,old)
        if (not obj or obj[0]!=before['mode'] or object_at(parent,new) is not None
                or object_at(edge,old) is not None or object_at(edge,new)!=obj):
            raise ValueError('Branch move must move the exact prior object and mode without competing paths')
        require_continuous_branch_path(repo,before,common,parent,chain,object_at,'Established move source')
        require_continuous_branch_path(repo,after,edge,tip,chain,object_at,'Established move destination')
        verified.add((side,uid))
        proofs.append(dict(side=label,id=uid,fromPath=old,toPath=new,moveCommit=edge,tipCommit=tip,mode=obj[0],oid=obj[1]))
    return verified,sorted(proofs,key=lambda proof:(proof['side'],proof['id']))

def branch_active_birth_proofs(repo, base, branches):
    """Prove simple new active identities, not explicit complex lineage."""
    prior = {row['id'] for row in base['records']}
    proofs = []
    def object_at(commit,path):
        return path_object(repo,commit,path)

    for side, draft in zip(('left','right'),branches):
        fresh = [row for row in draft['records'] if row['state']=='active' and row['id'] not in prior]
        if not fresh:
            continue
        tip = draft['commit']
        chain = branch_history(repo,base['commit'],tip,'Active birth')
        for row in fresh:
            start = simple_branch_birth(row,chain,object_at,'Active branch identity')
            require_continuous_branch_path(repo,row,start,tip,chain,object_at,'Active birth')
            proofs.append(dict(side=side,id=row['id'],path=row['path'],bornCommit=start,
                               tipCommit=tip,mode=row['mode'],oid=row['oid']))
    return sorted(proofs,key=lambda proof:(proof['side'],proof['id']))

def branch_retirement_proofs(repo, base, branches):
    """Verify new tombstones; absent rows cannot be checked against a tip tree."""
    prior = {row['id']:row for row in base['records']}
    proofs, objects = [], {}
    def object_at(commit,path):
        key = commit,path
        if key not in objects:
            objects[key] = path_object(repo,commit,path)
        return objects[key]

    for label, draft in zip(('left','right'),branches):
        retired = [row for row in draft['records'] if row['state']=='retired'
                   and prior.get(row['id'],{}).get('state')!='retired']
        if not retired:
            continue
        common = base['commit']
        chain = branch_history(repo,common,draft['commit'],'Retirement')
        order = {rev:i for i,rev in enumerate(chain)}
        for row in retired:
            uid,path,stop = row['id'],row['path'],row.get('retired')
            if not isinstance(stop,str) or stop not in chain:
                raise ValueError('Retirement must belong to the exact witnessed branch: '+uid)
            parent,single = chain[stop]
            terminal = row['mode'],row['oid']
            if not single or object_at(parent,path)!=terminal or object_at(stop,path) is not None:
                raise ValueError('Retirement must remove the exact last object and mode: '+uid)
            established = prior.get(uid)
            if established:
                start = common
                if (path,row['mode'])!=(established['path'],established['mode']):
                    raise ValueError('Retirement after a move or type change requires exact lineage review: '+uid)
            else:
                start = simple_branch_birth(row,chain,object_at,'Retirement of a branch-born cell')
                if order[start]>=order[stop]:
                    raise ValueError('Retirement of a branch-born cell lacks an exact simple birth: '+uid)
            require_continuous_branch_path(repo,row,start,parent,chain,object_at,'Retirement')
            proofs.append(dict(side=label,id=uid,path=path,retiredCommit=stop,lastPresentCommit=parent,
                               mode=row['mode'],oid=row['oid']))
    return sorted(proofs,key=lambda proof:(proof['side'],proof['id']))

def merge_inputs(repo, base_path, left_path, right_path, input_pins, *, moves=(), branch_steps=()):
    from cell_review import read_bounded, unique_fields
    from cell_review_policy import read_json

    if len(input_pins)!=3 or (any(pin is not None for pin in input_pins)
                              and any(pin is None for pin in input_pins)):
        raise ValueError('Supply all three branch draft SHA-256 pins or none')
    if moves and input_pins[0] is None:
        raise ValueError('Branch moves require all three exact draft pins')
    if branch_steps and input_pins[0] is None:
        raise ValueError('Branch replay requires all three exact draft pins')
    histories, digests = [], {}
    for label,file,pin in zip(('base','left','right'),(base_path,left_path,right_path),input_pins):
        if pin is None:
            raw = read_bounded(file.absolute())
            draft, digest = json.loads(raw, object_pairs_hook=unique_fields), hashlib.sha256(raw).hexdigest()
            if not isinstance(draft, dict):
                raise ValueError('Draft evidence must be a JSON object')
        else:
            draft, digest = read_json(file.absolute(),pin), pin
        digests[label] = digest
        commit,tree,entries = snapshot(repo,draft['commit'])
        bound_active_records(commit,tree,entries,draft)
        histories.append(draft)
    base,left,right = histories
    sides = [left['commit'],right['commit']]
    if sides[0] == sides[1] or git(repo,'merge-base','--all',*sides).decode().splitlines() != [base['commit']]:
        raise ValueError('Branch merge base must match the single verified common draft')
    return histories,digests

def merge_edge(repo, base_path, left_path, right_path, ref, *, restorations=(), moves=(), branch_steps=(),
               input_pins=(None,None,None),replay_budget=None,allow_merge_steps=True,_observe=None,
               allow_depth_three=None,_depth=None):
    """Compute the native merge packet from exact Git inputs without writing."""
    from ledger_branch_replay import verify_branch_replays, depth_context
    _depth=depth_context(repo,(base_path,left_path,right_path),input_pins,branch_steps,
                         allow_depth_three,_depth,replay_budget,allow_merge_steps)
    histories,digests=merge_inputs(repo,base_path,left_path,right_path,input_pins,moves=moves,branch_steps=branch_steps)
    base,left,right=histories
    sides=[left['commit'],right['commit']]
    commit,tree,entries,parents = snapshot(repo,ref,with_parents=True)
    if len(parents) != 2 or set(parents) != set(sides) or (_depth is not None and parents != sides):
        raise ValueError('Verify the exact two-parent merge candidate first')
    pending=[]
    observer=(lambda *args:pending.append(args)) if _depth is not None and _observe is not None else _observe
    branches = (left,right)
    replayed = verify_branch_replays(repo,base,base_path,branches,digests,branch_steps,
                                     budget=replay_budget,allow_merge_steps=allow_merge_steps,observe=observer,_depth=_depth)
    if any(w[0] in replayed for w in (*moves,*restorations)):
        raise ValueError('Do not mix branch replay with individual witnesses on the same side')
    # A full replay proves every transition on its side; legacy checks cover the other side.
    legacy = tuple(dict(branch,records=[]) if label in replayed else branch
                   for label,branch in zip(('left','right'),branches))
    verified_moves,move_evidence = established_move_proofs(repo,base,legacy,moves)
    verify_established_active_paths(repo,base,legacy,verified_moves=verified_moves)
    birth_evidence = branch_active_birth_proofs(repo,base,legacy)
    retirement_evidence = branch_retirement_proofs(repo,base,legacy)
    verified,proofs = restoration_proofs(repo,base,legacy,restorations)
    reserved = {row['id'] for row in base['records'] if row['state']=='retired'}
    verified_retirements = set()
    for side,draft in enumerate((left,right)):
        for row in draft['records']:
            if row['id'] in reserved and ('left','right')[side] in replayed:
                (verified if row['state']=='active' else verified_retirements).add((side,row['id']))
            if row['state']=='active' and row['id'] in reserved and (side,row['id']) not in verified:
                raise ValueError('Retired identity restoration requires an exact Git witness: '+row['id'])
    ledger,events = reconcile(*histories,commit,tree,entries,verified_restorations=verified,
                              verified_retirements=verified_retirements)
    ledger_bytes,event_bytes = canonical(ledger),canonical(events)
    summary = dict(commit=commit,tree=tree,parents=parents,base=base['commit'],records=len(ledger['records']),
                   ledgerSha256=hashlib.sha256(ledger_bytes).hexdigest(),
                   mergeEventsSha256=hashlib.sha256(event_bytes).hexdigest(),
                   inputLedgerSha256=digests,
                   inputLedgerBinding='VERIFIED_EXACT_PINS' if input_pins[0] is not None else 'UNPINNED_DRAFT_INPUTS',
                   events=len(events),identityIssuance='DRAFT_NOT_ISSUED',publicationQualification='HELD')
    if replayed:
        summary['branchReplayWitnesses'] = replayed
    if proofs:
        summary['restorationWitnesses'] = proofs
    if move_evidence:
        summary['moveWitnesses'] = move_evidence
    if birth_evidence:
        summary['activeBirthWitnesses'] = birth_evidence
    if retirement_evidence:
        summary['retirementWitnesses'] = retirement_evidence
    for item in pending:
        _observe(*item)
    return {'identity-ledger-draft.json':ledger_bytes,
            'lineage-merge-events.json':event_bytes,'summary.json':canonical(summary)},summary
def reconcile_branches(repo, base_path, left_path, right_path, ref, output, **options):
    from cohort_packet import publish_packet

    output = output.resolve()
    if output.is_relative_to(repo.resolve()):
        raise ValueError('Draft merge evidence must be outside the checkout')
    packet,summary = merge_edge(repo,base_path,left_path,right_path,ref,**options)
    publish_packet(output,packet)
    print(f"DEX_LEDGER_MERGE_DRAFT records={summary['records']} events={summary['events']}")
    return summary

def advance_edge(repo, prior, digest, ref, *, moves=(), restorations=(), derivations=()):
    """Build the canonical native packet for one exact Git edge without writing."""
    commit,tree,entries,parents = snapshot(repo,ref,with_parents=True)
    if parents != [prior['commit']]:
        raise ValueError('Draft advance requires the exact single committed parent')
    mapping,revivals = dict(moves),dict(restorations)
    if len(mapping)!=len(moves) or len(revivals)!=len(restorations):
        raise ValueError('Duplicate explicit transition source')
    parents = defaultdict(list)
    for path,parent in derivations:
        parents[path].append(parent)
    ledger,events = transition(prior,commit,tree,entries,moves=mapping,restores=revivals,derived_from=parents)
    raw = canonical(ledger)
    summary=dict(commit=commit,tree=tree,parent=prior['commit'],priorLedgerSha256=digest,
                 ledgerSha256=hashlib.sha256(raw).hexdigest(),events=dict(Counter(e['kind'] for e in events)),
                 identityIssuance='DRAFT_NOT_ISSUED',publicationQualification='HELD')
    return ledger,{'identity-ledger-draft.json':raw,'lineage-advance-events.json':canonical(events),
                   'summary.json':canonical(summary)},summary

def advance_draft(repo, prior_path, digest, ref, output, *, moves=(), restorations=(), derivations=()):
    """Replay one exact committed parent edge; merges retain their separate review path."""
    from cell_review_policy import read_json
    from cohort_packet import publish_packet

    prior = read_json(prior_path.resolve(),digest)
    bound_active_records(*snapshot(repo,prior['commit']),prior)
    _,packet,summary = advance_edge(repo,prior,digest,ref,moves=moves,restorations=restorations,derivations=derivations)
    output = output.resolve()
    if output.is_relative_to(repo.resolve()):
        raise ValueError('Draft advance evidence must be outside the checkout')
    publish_packet(output,packet)
    print('DEX_LEDGER_ADVANCE_DRAFT',json.dumps(summary,sort_keys=True))
    return summary

def build(root, ref, dbpath, out):
    from cohort_packet import publish_packet

    out = Path(out).resolve()
    if out.is_relative_to(Path(root).resolve()):
        raise ValueError('Draft bootstrap evidence must be outside the checkout')
    commit,tree,entries = snapshot(root,ref)
    if not entries: raise ValueError('Empty snapshot')
    with closing(sqlite3.connect(Path(dbpath).resolve().as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA trusted_schema=OFF')
        if db.execute('PRAGMA integrity_check').fetchall()[0][0]!='ok': raise ValueError('Registry integrity failed')
        meta=[tuple(x) for x in db.execute('SELECT commit_id,tree_id,schema_version FROM snapshot')]
        if meta!=[(commit,tree,1)]: raise ValueError('Registry snapshot mismatch')
        rows = {}
        for row in db.execute('SELECT * FROM cells'):
            path = row['path']
            if path in rows:
                raise ValueError('Duplicate raw registry path: '+path)
            rows[path] = dict(row)
    if set(rows)!={e.path for e in entries}: raise ValueError('Registry path coverage mismatch')
    ids, profiles, counts = {}, [], Counter()
    for e in entries:
        r=rows[e.path]
        if (r['oid'],r['mode'],r['bytes'])!=(e.oid,e.mode,e.size):
            raise ValueError('Registry object mismatch: '+e.path)
        expected=str(uuid.uuid5(NAMESPACE,commit+'\0'+e.path))
        if r['identity_state']!='genesis-proposed' or r['id']!=expected:
            raise ValueError('Genesis identity mismatch: '+e.path)
        ids[e.path]=expected
        category,placement,basis=refine(e.path,r['category'],r['placement'],r['basis'])
        counts[category]+=1
        profiles.append(dict(id=expected,path=e.path,category=category,placement=placement,
                             basis=basis,subsystem=r['subsystem'],assessment='not-assessed'))
    draft=seed(commit,tree,entries,ids)
    ledger_bytes=canonical(draft)
    report=dict(status='DEX02_LEDGER_DRAFT_PASS',commit=commit,tree=tree,inventoryCount=len(entries),
                preservedIds=len(ids),categories=dict(counts),unclassified=counts['unclassified'],
                ledgerSha256=hashlib.sha256(ledger_bytes).hexdigest(),qualification='NOT_QUALIFIED',
                issuance='DRAFT_NOT_ISSUED',healthScore=None)
    publish_packet(out,{'identity-ledger-draft.json':ledger_bytes,
                        'profiles.jsonl':b''.join(map(canonical,profiles)),
                        'summary.json':canonical(report)})
    print('DEX02_LEDGER_DRAFT_PASS',json.dumps(report),flush=True)
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for a in ('repo','registry','out'): p.add_argument('--'+a,required=True,type=Path)
    p.add_argument('--ref',default='HEAD');a=p.parse_args()
    try: build(a.repo,a.ref,a.registry,a.out)
    except (ValueError,OSError,sqlite3.Error) as e: print('DEX02_ERROR',e,file=sys.stderr);sys.exit(1)
