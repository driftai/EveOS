"""Recompose linear branch draft evidence by replaying the native advance packet."""
import json
from pathlib import Path
import re
import stat

from cell_review import read_bounded, require, sha, unique_fields
from cell_review_policy import read_json

SUMMARY = 'summary.json'
LEDGER = 'identity-ledger-draft.json'
EVENTS = 'lineage-advance-events.json'
MERGE_EVENTS = 'lineage-merge-events.json'
MAX_STEPS_PER_BRANCH = 32
MAX_TOTAL_STEPS = 64
OBJECT = re.compile(r'[0-9a-f]{40}|[0-9a-f]{64}')


def checked_path(repo, value, *, directory=None):
    """Complete replay evidence paths must remain local, with no redirected component."""
    path = Path(value).absolute()
    require('..' not in path.parts and not path.is_relative_to(Path(repo).resolve()),
            'Depth-three evidence must be outside the checkout without traversal')
    for part in reversed((path, *path.parents)):
        info = part.lstat()
        require(not stat.S_ISLNK(info.st_mode) and not (getattr(info, 'st_file_attributes', 0) & 0x400),
                'Depth-three evidence must not contain symlinks or reparse points')
    require(path.resolve() == path and not path.resolve().is_relative_to(Path(repo).resolve()),
            'Depth-three evidence path must not be redirected')
    require(path.is_dir() if directory is True else path.is_file() if directory is False
            else path.is_dir() or path.is_file(), 'Invalid depth-three evidence artifact type')
    return path


class _DepthReplay:
    """Caller-owned bounded context. Only the root selects depth; children share state."""
    def __init__(self, repo, remaining=3, budget=None, seen=None):
        self.repo, self.remaining = Path(repo).resolve(), remaining
        self.budget = [MAX_TOTAL_STEPS] if budget is None else budget
        self.seen = set() if seen is None else seen

    def child(self):
        require(self.remaining > 1, 'Depth-three merge replay depth exceeded')
        return _DepthReplay(self.repo, self.remaining-1, self.budget, self.seen)

    def path(self, value, directory=None):
        return checked_path(self.repo, value, directory=directory)

    def plan(self, path, pin, commit):
        info = path.stat()
        keys = {('path', path), ('plan', pin), ('commit', commit)}
        if info.st_ino:
            keys.add(('file', info.st_dev, info.st_ino))
        require(not self.seen.intersection(keys), 'Repeated merge plan or alias in depth-three replay')
        self.seen.update(keys)


def full_replay(steps):
    return (isinstance(steps, (tuple, list)) and bool(steps)
            and all(isinstance(step, (tuple, list)) and len(step) == 3
                    and isinstance(step[0], str) for step in steps)
            and {step[0] for step in steps} == {'left', 'right'})


def depth_context(repo, inputs, pins, steps, opt_in, context, budget, allow_merge_steps):
    # Complete rooted replay uses the current verifier by default. Explicit
    # legacy replay, endpoint-only reconciliation and partial history are distinct.
    if opt_in is None:
        opt_in = context is None and allow_merge_steps and full_replay(steps)
    if opt_in:
        require(context is None and budget is None and allow_merge_steps,
                'Depth-three replay requires one root context and the native shared budget')
        context = _DepthReplay(repo)
    if context is not None:
        require(isinstance(context, _DepthReplay) and context.repo == Path(repo).resolve()
                and budget is None, 'Invalid depth-three replay context')
        require(isinstance(steps,(list,tuple)) and all(isinstance(step,(list,tuple)) and len(step)==3
                for step in steps), 'Invalid depth-three branch step population')
        require(len(pins)==3 and all(isinstance(pin,str) and re.fullmatch(r'[0-9a-f]{64}',pin) for pin in pins)
                and {step[0] for step in steps}=={'left','right'},
                'Depth-three replay requires all exact draft pins and both complete parent proofs')
        for path in inputs:
            context.path(path, False)
    return context


def declarations(data):
    events = json.loads(data, object_pairs_hook=unique_fields)
    require(isinstance(events, list), 'Branch step events must be a JSON array')
    moves, restores, derivations = [], [], []
    for event in events:
        require(isinstance(event, dict), 'Branch step event must be a JSON object')
        kind = event.get('kind')
        if kind=='birth' and 'parents' in event:
            path,parents = event.get('path'),event['parents']
            require(isinstance(path,str) and isinstance(parents,list) and parents and
                    all(isinstance(parent,str) for parent in parents), 'Invalid derived birth declaration')
            derivations.extend((path,parent) for parent in parents)
        if kind not in ('move', 'restore'):
            continue
        source = event.get('priorPath' if kind == 'move' else 'id')
        target = event.get('path')
        require(isinstance(source, str) and isinstance(target, str),
                'Branch step transition declaration must name an exact source and path')
        (moves if kind == 'move' else restores).append((source, target))
    return moves, restores, derivations


def local_ref(root, value):
    require(isinstance(value,str) and value and '\\' not in value and ':' not in value,
            'Merge replay references must be relative to the pinned plan')
    relative = Path(value)
    require(not relative.is_absolute() and '..' not in relative.parts and relative.parts,
            'Merge replay reference leaves the plan directory')
    path = root / relative
    require(path.resolve() == path.absolute(), 'Merge replay reference must not be redirected')
    return path


def ancestry(ledger):
    return [(row['id'],parent) for row in ledger['records'] for parent in row.get('parents',[])]


def verified_event_paths(events):
    """Project paths from recomputed native presence events, not merge summaries."""
    return sorted({event[key] for event in events
                   if event['kind'] in ('birth','retire','restore','move')
                   for key in (('path','priorPath') if event['kind']=='move' else ('path',))
                   if event.get(key)})


def reconciliation_events(data):
    return [dict(id=e['id'],kind='reconcile-'+e['state'],fromBranch=e['fromBranch'])
            for e in json.loads(data)]


def verify_merge_step(repo, plan_file, plan_pin, prior, prior_path, digest, budget, *, observe=None, position=None, _depth=None):
    from ledger_genesis import merge_edge

    plan = read_json(plan_file,plan_pin)
    require(set(plan)=={'schema','packet','summarySha256','left','right','steps'} and
            plan['schema']=='eveos.dex.merge-replay-plan.v1', 'Invalid merge replay plan')
    root = plan_file.parent
    directory = local_ref(root,plan['packet'])
    if _depth is not None:
        _depth.path(directory, True)
        for name in (SUMMARY, LEDGER, MERGE_EVENTS):
            _depth.path(directory / name, False)
    pin = plan['summarySha256']
    summary = read_json(directory / SUMMARY,pin)
    require(isinstance(summary.get('commit'),str) and OBJECT.fullmatch(summary['commit']),
            'Merge replay commit must be an exact Git object')
    if _depth is not None:
        _depth.plan(plan_file, plan_pin, summary['commit'])
    pins = summary.get('inputLedgerSha256')
    require(isinstance(pins,dict) and set(pins)=={'base','left','right'} and pins['base']==digest and
            summary.get('base')==prior['commit'], 'Merge replay is disconnected from the preceding pinned draft')
    steps = plan['steps']
    require(isinstance(steps,list) and len(steps)<=2*MAX_STEPS_PER_BRANCH,
            'Invalid merge replay step population')
    parents = []
    for step in steps:
        require(isinstance(step,dict) and set(step)=={'side','packet','sha256'} and
                step['side'] in ('left','right'), 'Invalid merge parent step')
        artifact = local_ref(root,step['packet'])
        if _depth is None:
            require(artifact.is_dir(), 'Nested merge replay supports linear parent packets only')
        else:
            _depth.path(artifact)
            require(artifact.is_dir() or _depth.remaining > 1, 'Depth-three merge replay depth exceeded')
        parents.append((step['side'],artifact,step['sha256']))
    require({step[0] for step in parents}=={'left','right'},
            'Merge replay requires complete proofs for both parents')
    pending=[]

    def branch_observe(label, tip, relations, events, proof):
        enclosing=dict(merge=summary['commit'],side=label,tip=tip)
        pending.append((relations,events,dict(proof,scope=[enclosing,*proof['scope']])))

    left,right=local_ref(root,plan['left']),local_ref(root,plan['right'])
    packet,generated = merge_edge(repo,prior_path,left,right,
                                  summary['commit'],input_pins=tuple(pins[k] for k in ('base','left','right')),
                                  branch_steps=parents,replay_budget=budget if _depth is None else None,
                                  allow_merge_steps=_depth is not None and _depth.remaining > 1,_depth=_depth,
                                  _observe=branch_observe if observe is not None else None)
    require(sha(packet[SUMMARY])==pin,'Merge replay summary does not match native recomputation')
    for name in (LEDGER,MERGE_EVENTS):
        require(packet[name]==read_bounded(directory / name),'Merge replay output differs: '+name)
    current=json.loads(packet[LEDGER])
    proof=dict(kind='merge',commit=generated['commit'],tree=generated['tree'],planSha256=plan_pin,
               summarySha256=pin,priorLedgerSha256=digest,ledgerSha256=generated['ledgerSha256'])
    if observe is not None:
        for record in pending:
            observe(*record)
        events=reconciliation_events(packet[MERGE_EVENTS])
        observe(ancestry(current),events,dict(proof,scope=[],position=position,parents=generated['parents'],
                                   eventsSha256=sha(packet[MERGE_EVENTS])))
    return current,directory / LEDGER,proof


def verify_side(repo, base, base_path, base_pin, expected, tip_pin, steps, budget, allow_merge_steps, *, observe=None, _depth=None):
    # Delayed import retains the native ledger/cell-review module ownership.
    from ledger_genesis import advance_edge

    prior, prior_path, digest, proofs = base, base_path, base_pin, []
    pending=[]
    collect=(lambda *args:pending.append(args)) if observe is not None else None
    for position,(folder, pin) in enumerate(steps,1):
        require(budget[0]>0,'Total branch replay step budget exceeded')
        budget[0]-=1
        directory = Path(folder).absolute()
        require(not directory.resolve().is_relative_to(repo.resolve()),
                'Branch step evidence must be outside the checkout')
        if _depth is not None:
            _depth.path(directory)
        if directory.is_file():
            require(allow_merge_steps,'Nested merge replay supports linear parent packets only')
            prior,prior_path,proof = verify_merge_step(repo,directory,pin,prior,prior_path,digest,budget,
                                                       observe=collect,position=position,
                                                       _depth=_depth.child() if _depth is not None else None)
            digest = proof['ledgerSha256']
            proofs.append(proof)
            continue
        if _depth is not None:
            for name in (SUMMARY, LEDGER, EVENTS):
                _depth.path(directory / name, False)
        summary = read_json(directory / SUMMARY, pin)
        require(isinstance(summary.get('commit'), str) and OBJECT.fullmatch(summary['commit']),
                'Branch step commit must be an exact Git object')
        require(summary.get('priorLedgerSha256') == digest and summary.get('parent') == prior['commit'],
                'Branch step does not bind the preceding pinned draft and parent')
        recorded_events = read_bounded(directory / EVENTS)
        moves, restorations, derivations = declarations(recorded_events)
        current, packet, generated = advance_edge(repo, prior, digest, summary['commit'],
                                                  moves=moves, restorations=restorations, derivations=derivations)
        require(sha(packet[SUMMARY]) == pin,
                'Branch step summary does not match native replay')
        require(packet[EVENTS] == recorded_events,
                'Branch step events do not match native replay')
        require(packet[LEDGER] == read_bounded(directory / LEDGER),
                'Branch step ledger does not match native replay')
        proof = dict(commit=generated['commit'], tree=generated['tree'], summarySha256=pin,
                     priorLedgerSha256=generated['priorLedgerSha256'], ledgerSha256=generated['ledgerSha256'])
        if observe is not None:
            collect(ancestry(current),json.loads(packet[EVENTS]),
                    dict(proof,kind='linear',scope=[],position=position,parents=[generated['parent']],
                         eventsSha256=sha(packet[EVENTS])))
        digest = generated['ledgerSha256']
        proofs.append(proof)
        prior,prior_path = current,directory / LEDGER
    require(prior == expected and digest == tip_pin,
            'Branch replay does not reach the exact pinned tip ledger')
    for record in pending:
        observe(*record)
    return proofs


def verify_branch_replays(repo, base, base_path, sides, digests, witnesses, *, budget=None,
                          allow_merge_steps=True, observe=None, _depth=None):
    if _depth is not None:
        require(budget is None, 'Depth-three replay cannot reset its shared budget')
        budget = _depth.budget
    if budget is None:
        budget = [MAX_TOTAL_STEPS]
    grouped = {'left': [], 'right': []}
    for label, folder, pin in witnesses:
        require(label in grouped, 'Invalid branch step witness side')
        require(len(grouped[label]) < MAX_STEPS_PER_BRANCH, 'Branch step limit exceeded')
        grouped[label].append((folder, pin))
    return {label: verify_side(repo,base,base_path,digests['base'],side,digests[label],grouped[label],budget,allow_merge_steps,_depth=_depth,
                               observe=(lambda *args,label=label,tip=side['commit']:observe(label,tip,*args))
                               if observe is not None else None)
            for label, side in zip(('left', 'right'), sides) if grouped[label]}


def scorecard_merge_impact(repo, request, base, base_pin, tip_pin, graphs):
    packet,pin,left,right,steps,partial=request
    return assess_merge_packet(repo,packet,pin,(base,left[0],right[0]),(base_pin,left[1],right[1]),steps,
                               allow_partial=partial,_graphs=graphs,_tip_pin=tip_pin)


def partial_merge_presence(impacts, prior_pin, current_pin):
    """Project only proven-side presence, never restore or complete-lineage authority."""
    plan = (impacts or {}).get('cells', impacts or {})
    if plan.get('comparisonScope') != 'VERIFIED_PARTIAL_MERGE_REPLAY':
        return None
    require((plan.get('oldLedgerSha256'), plan.get('newLedgerSha256')) == (prior_pin, current_pin),
            'Historical cohort lifecycle replay does not bind the exact source and successor')
    coverage, steps = plan.get('historicalCoverage'), plan.get('lifecycleSteps')
    if (not isinstance(coverage, dict) or coverage.keys() != {'left', 'right'}
            or (coverage['left'], coverage['right']) not in (('VERIFIED_REPLAY', 'LEGACY_ENDPOINT_ONLY'),
                                                           ('LEGACY_ENDPOINT_ONLY', 'VERIFIED_REPLAY'))
            or not isinstance(steps, list) or not steps or not isinstance(steps[-1], dict)):
        return set()
    root = steps[-1]
    if (root.get('kind') != 'merge' or root.get('scope') != [] or not isinstance(root.get('commit'), str)
            or not isinstance(root.get('parents'), list) or len(root['parents']) != 2 or
            (root.get('priorLedgerSha256'), root.get('ledgerSha256')) != (prior_pin, current_pin)):
        return set()
    side = next(label for label in ('left', 'right') if coverage[label] == 'VERIFIED_REPLAY')
    tips = plan.get('verifiedReplayTips')
    if (not isinstance(tips, dict) or tips.keys() != {side} or not isinstance(tips[side], str)
            or tips[side] not in root['parents']):
        return set()

    def from_proven_side(step):
        scope = step.get('scope') if isinstance(step, dict) else None
        if not isinstance(scope, list) or not scope or not isinstance(scope[0], dict):
            return False
        frame = scope[0]
        return ((frame.get('merge'), frame.get('side'), frame.get('tip')) == (root['commit'], side, tips[side])
                and isinstance(step.get('presencePaths'), list))
    return {path for step in steps[:-1] if from_proven_side(step)
            for path in step.get('presencePaths', ()) if isinstance(path, str)}



def bind_linear_range(repo, old_path, old_pin, new_path, new_pin, steps, *, allow_bounded_merge=False):
    """Bind the native range once; callers choose which verified output to consume."""
    from ledger import bound_active_records
    from snapshot import snapshot

    if allow_bounded_merge:
        for path in (old_path,new_path):
            checked_path(repo,path,directory=False)
    repo,old_path,new_path=(Path(p).resolve() for p in (repo,old_path,new_path))
    require(not any(p.is_relative_to(repo) for p in (old_path,new_path)),
            'Lifecycle assessment ledgers must be outside the checkout')
    require(0<len(steps)<=MAX_STEPS_PER_BRANCH,'Invalid linear lifecycle replay population')
    old,new=read_json(old_path,old_pin),read_json(new_path,new_pin)
    bound_active_records(*snapshot(repo,old['commit']),old)
    steps=[(Path(folder),pin) for folder,pin in steps]

    def verify(observe):
        # The enclosing linear range is not a merge level. Its first merge
        # may use three levels, with one budget for the entire verified range.
        context = _DepthReplay(repo, remaining=4) if allow_bounded_merge else None
        verify_side(repo,old,old_path,old_pin,new,new_pin,steps,
                    context.budget if context is not None else [MAX_STEPS_PER_BRANCH],
                    allow_bounded_merge,observe=observe,_depth=context)

    return repo,old,new,verify


def assess_merge_packet(repo, packet_dir, summary_pin, inputs, pins, steps, *, allow_partial=False,
                        allow_depth_three=None, _graphs=None, _tip_pin=None):
    """Read-only use of the existing top-level merge authority and its packet."""
    from invalidation import lifecycle_plan
    from ledger_genesis import merge_edge

    if allow_depth_three is None:
        allow_depth_three = full_replay(steps)
    if allow_depth_three:
        require(full_replay(steps), 'Depth-three replay requires both complete parent proofs')
        checked_path(repo, packet_dir, directory=True)
        for path in (*inputs, *(Path(packet_dir)/name for name in (SUMMARY, LEDGER, MERGE_EVENTS))):
            checked_path(repo, path, directory=False)
    repo,packet_dir=Path(repo).resolve(),Path(packet_dir).resolve()
    inputs=tuple(Path(path).resolve() for path in inputs)
    require(not any(path.is_relative_to(repo) for path in (*inputs,packet_dir)),
            'Lifecycle assessment evidence must be outside the checkout')
    sides={row[0] for row in steps}
    require(sides=={'left','right'} or (allow_partial and sides in ({'left'},{'right'})),
            'Assessment needs both complete parent replays unless partial history is explicit')
    summary=read_json(packet_dir / SUMMARY,summary_pin)
    require(_tip_pin is None or summary['ledgerSha256']==_tip_pin,
            'Merge replay does not describe the exact scorecard tip ledger')
    old,new=read_json(inputs[0],pins[0]),read_json(packet_dir / LEDGER,summary['ledgerSha256'])

    def verify(observe):
        pending=[]

        def collect(label, tip, relations, events, proof):
            parent=dict(merge=summary['commit'],side=label,tip=tip)
            pending.append((relations,events,dict(proof,scope=[parent,*proof['scope']])))

        packet,proof=merge_edge(repo,*inputs,summary['commit'],input_pins=pins,branch_steps=steps,
                                allow_depth_three=allow_depth_three,_observe=collect)
        require(sha(packet[SUMMARY])==summary_pin,'Top-level merge summary differs from native replay')
        for name in (LEDGER,MERGE_EVENTS):
            require(packet[name]==read_bounded(packet_dir / name),'Top-level merge output differs: '+name)
        for item in pending:
            observe(*item)
        events=reconciliation_events(packet[MERGE_EVENTS])
        observe(ancestry(new),events,dict(kind='merge',commit=proof['commit'],tree=proof['tree'],scope=[],position=1,
                parents=proof['parents'],summarySha256=summary_pin,priorLedgerSha256=pins[0],
                ledgerSha256=proof['ledgerSha256'],eventsSha256=proof['mergeEventsSha256']))

    result=lifecycle_plan(repo,old,pins[0],new,summary['ledgerSha256'],verify,_graphs=_graphs)
    result['historicalCoverage']={side:'VERIFIED_REPLAY' if side in sides else 'LEGACY_ENDPOINT_ONLY'
                                  for side in ('left','right')}
    if len(sides)==1:
        # The recomputed summary binds each declared branch label to its verified tip.
        # Git's parent order is independent of the caller's left/right labels.
        tips={side:summary['branchReplayWitnesses'][side][-1]['commit'] for side in sides}
        result.update(comparisonScope='VERIFIED_PARTIAL_MERGE_REPLAY',completeness='UNPROVEN',verifiedReplayTips=tips)
    return result

