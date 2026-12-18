"""Plan candidate evidence invalidation without modifying scores or source."""
from collections import defaultdict, deque
import argparse
import json
from pathlib import Path
import posixpath
import re
from subprocess import CalledProcessError

from awareness import SCHEMA
from cell_review import sha, unique_fields
from cell_review_policy import DOC_FORMATS, ROUTE_DATA_EXCLUSION, ROUTE_DATA_PINS, excludes_executable_scope, registered_route_premises
from documentation_observations import ATX, CAP, document_lines
from snapshot import git


def browser_case_name_change(measurement, current, *, probes=None):
    # Match registered names only; do not carry runtime results. A missing
    # probe filter denotes the whole registry, not the prior lane set.
    from cohort_populations import browser_case_names_valid
    prior = {(row['lane'],row['case']):(key,row.get('probe')) for key,row in measurement.items()}
    if len(prior)!=len(measurement) or not browser_case_names_valid(current):
        raise ValueError('Ambiguous browser case registrations')
    target = {(lane,name):(f'{lane}-case-{i}',(probes or {}).get(lane))
              for lane,cases in current.items() if probes is None or lane in probes
              for i,name in enumerate(cases,1)}
    def records(keys, *, with_probe=False):
        return [dict(lane=k[0],case=k[1],oldUnit=prior.get(k,(None,None))[0],newUnit=target.get(k,(None,None))[0],
                     **(dict(oldProbe=prior[k][1],newProbe=target[k][1]) if with_probe else {})) for k in sorted(keys)]
    shared = prior.keys() & target.keys()
    rebound = {k for k in shared if probes is not None and prior[k][1]!=target[k][1]}
    moved = {k for k in shared if prior[k][0]!=target[k][0]}
    return dict(state='REGISTERED_NAMES_RECONCILED',
                unchangedOrdinalCount=len(shared-moved-rebound),moved=records(moved-rebound),
                rebound=records(rebound,with_probe=True),
                added=records(target.keys()-prior.keys()),removed=records(prior.keys()-target.keys()),
                wholeAssessmentCarried=False,outcomeEvidenceCarried=False)


def browser_case_continuity(repo, commit, path, measurement, dependencies, exact):
    from cohort_populations import (BROWSER_CONTRACTS, INVENTORY, POLICY, ROUTE_POLICY,
                                    browser_case_probe_scope, require_evaluator, storage_inventory)
    try:
        if (any(not dependencies.get(p) or dependencies[p]!=exact.get(p) for p in (POLICY,ROUTE_POLICY))
                or any(exact[p]['mode'] not in ('100644','100755') or
                       int(git(repo,'cat-file','-s',exact[p]['oid']))>262144 for p in (BROWSER_CONTRACTS,INVENTORY))):
            raise ValueError('Changed evaluator or unverified fixture case source')
        require_evaluator(repo,exact,POLICY)
        fixture,inventory=storage_inventory(repo,exact)
        raw=git(repo,'show',f'{commit}:{BROWSER_CONTRACTS}')
        cases=json.loads(raw,object_pairs_hook=unique_fields)
        probes=browser_case_probe_scope(fixture,inventory,cases,path)
        if any(exact.get(probe,{}).get('mode') not in ('100644','100755') for probe in probes.values()):
            raise ValueError('Browser case probe is not a tracked regular file')
        return browser_case_name_change(measurement,cases,probes=probes)
    except (ValueError,KeyError,TypeError,OSError,CalledProcessError):
        return dict(state='RECHECK_REQUIRED',wholeAssessmentCarried=False,outcomeEvidenceCarried=False)


def storage_route_delta(before, after):
    def keyed(rows):
        keyed_rows = {(row['lane'],row['route']):(unit,row) for unit,row in rows.items()}
        if len(keyed_rows)!=len(rows):
            raise ValueError('Ambiguous storage route bindings')
        return keyed_rows
    old,new=keyed(before),keyed(after)
    def binding(entries,key):
        return dict(unit=entries[key][0],path=entries[key][1]['path'],object=entries[key][1]['object']) if key in entries else None
    def records(keys):
        return [dict(lane=key[0],route=key[1],before=binding(old,key),after=binding(new,key)) for key in sorted(keys)]
    shared=old.keys()&new.keys()
    changed={key for key in shared if old[key][1]!=new[key][1]}
    moved={key for key in shared-changed if old[key][0]!=new[key][0]}
    return dict(state='DECLARED_BINDINGS_RECONCILED',added=records(new.keys()-old.keys()),
                removed=records(old.keys()-new.keys()),changed=records(changed),moved=records(moved),
                unchangedCount=len(shared-changed-moved),initializationEvidenceCarried=False,
                outcomeEvidenceCarried=False,wholeAssessmentCarried=False)


def storage_route_continuity(repo, measurement, dependencies, exact):
    from cohort_populations import INVENTORY, POLICY, ROUTE_POLICY, require_evaluator, storage_inventory, storage_route_rows
    try:
        obj=exact.get(INVENTORY,{})
        if (any(not dependencies.get(path) or dependencies[path]!=exact.get(path) for path in (POLICY,ROUTE_POLICY))
                or obj.get('mode') not in ('100644','100755')
                or int(git(repo,'cat-file','-s',obj['oid']))>262144):
            raise ValueError('Changed evaluator or unverified route inventory')
        require_evaluator(repo,exact,POLICY)
        fixture,inventory=storage_inventory(repo,exact)
        return storage_route_delta(measurement,storage_route_rows(fixture,inventory,exact))
    except (ValueError,KeyError,TypeError,CalledProcessError):
        return dict(state='RECHECK_REQUIRED',initializationEvidenceCarried=False,
                    outcomeEvidenceCarried=False,wholeAssessmentCarried=False)


def index(graph):
    if graph['schema'] != SCHEMA: raise ValueError('Unsupported graph schema')
    nodes={n['id']:n for n in graph['nodes']}
    if len(nodes)!=len(graph['nodes']) or len({n['path'] for n in nodes.values()})!=len(nodes):
        raise ValueError('Duplicate graph identity or path')
    for node in nodes.values():
        ancestry = node.get('declaredParentLineage',[])
        if (not isinstance(ancestry,list) or any(not isinstance(row,dict) or set(row)!={'id','recordSha256'}
                or not isinstance(row['id'],str) or not row['id'] or row['id']==node['id']
                or not isinstance(row['recordSha256'],str) or not re.fullmatch(r'[0-9a-f]{64}',row['recordSha256'])
                for row in ancestry) or len({row['id'] for row in ancestry})!=len(ancestry)):
            raise ValueError('Invalid declared parent lineage')
    for e in graph['edges']:
        if e['source'] not in nodes or e['target'] not in nodes: raise ValueError('Dangling relationship')
    for g in graph['groups']:
        if not set(g['ids'])<=nodes.keys() or len(set(g['ids']))!=len(g['ids']): raise ValueError('Invalid group members')
    return nodes


def plan(old,new,*,responsibility_rechecks=(),_lifecycle_rechecks=(),_merge_replay=False):
    """Compare graph endpoints without interpreting intervening lifecycle events."""
    a,b=index(old),index(new)
    ids=a.keys()|b.keys()
    node_without_lineage=lambda n:{k:v for k,v in n.items() if k!='declaredParentLineage'}
    changed={i for i in ids if i not in a or i not in b or node_without_lineage(a[i])!=node_without_lineage(b[i])}
    edges=lambda g:{(e['source'],e['target'],e['kind']) for e in g['edges']}
    ea,eb=edges(old),edges(new)
    changed.update(i for e in ea^eb for i in e[:2])
    group_set=lambda g:{(x['kind'],x['key'],tuple(sorted(x['ids']))) for x in g['groups']}
    changed.update(i for _,_,members in group_set(old)^group_set(new) for i in members)
    supporting_changed=changed.copy()
    drift=old.get('analyzerIdentity')!=new.get('analyzerIdentity')
    if drift: changed.update(ids)
    reviewed=set(responsibility_rechecks)
    if not reviewed<=a.keys()|b.keys(): raise ValueError("Unknown responsibility reassessment cell")
    reasons=defaultdict(set)
    for i in sorted(ids):
        before,after = [g.get(i,{}).get('declaredParentLineage',[]) for g in (a,b)]
        if before!=after:
            changed.add(i)
            reasons[i].add('declared-parent-lineage-changed')
            for row in (*before,*after):
                if row['id'] in a or row['id'] in b:
                    reasons[row['id']].add('declared-lineage-peer')
    history=set(_lifecycle_rechecks)
    if not history<=ids: raise ValueError("Unknown lifecycle reassessment cell")
    affected=changed|reviewed|history
    reverse,forward=defaultdict(set),defaultdict(set)
    for src,dst,kind in ea|eb:
        reverse[dst].add((src,kind));forward[src].add((dst,kind))
    queue=deque(sorted(affected));visited=set(affected)
    for i in reviewed: reasons[i].add("responsibility-applicability-recheck")
    for i in history: reasons[i].add("verified-merge-lifecycle-impact" if _merge_replay else "verified-linear-lifecycle-impact")
    for i in changed:
        if drift: reasons[i].add('graph-analyzer-changed')
        if i in supporting_changed: reasons[i].add('birth' if i not in a else 'retirement' if i not in b else 'changed-source-or-relationship')
    while queue:
        i=queue.popleft()
        for consumer,kind in sorted(reverse[i]):
            reasons[consumer].add('dependent:'+kind)
            if consumer not in visited: visited.add(consumer);queue.append(consumer)
        # A changed test or doc invalidates its target's qualification/documentation evidence.
        for target,kind in sorted(forward[i]):
            if kind.startswith(('test-','documentation-')) or (a.get(i,b.get(i)) or {}).get('category')=='test-candidate':
                # A traversed candidate dependency is not proof that the
                # supporting test/document's exact relevant input changed.
                reason=('supporting-evidence-changed' if i in supporting_changed else
                        'supporting-evidence-impact-unverified')
                reasons[target].add(reason)
    # Candidate groups cover newly introduced overlap even without import edges.
    for g in old['groups']+new['groups']:
        ids=set(g['ids'])
        if ids&affected and len(ids)>1:
            for i in ids: reasons[i].add(g['kind'])
    # A subsystem review is a candidate hint only. Cross-subsystem gaps remain explicit.
    affected_subsystems={n['subsystem'] for i in affected for n in (a.get(i),b.get(i)) if n}
    return dict(schema='eveos.dex.invalidation-plan.v1',oldTree=old['tree'],newTree=new['tree'],
                comparisonScope='ENDPOINTS_ONLY',
                changedIds=sorted(changed),reviewSubsystems=sorted(affected_subsystems),
                candidates=[dict(id=i,path=(b.get(i) or a[i])['path'],state='reassessment-candidate' if i in b else 'retired',reasons=sorted(r)) for i,r in sorted(reasons.items())],
                completeness='UNPROVEN' if affected else 'NO_DETECTED_CHANGE',qualification='NOT_QUALIFIED')


def lifecycle_plan(repo, old, old_pin, new, new_pin, verify, *, _graphs=None):
    """Use only evidence returned by the complete native verification callback."""
    from awareness import build_graph
    from ledger_branch_replay import ancestry, verified_event_paths
    children=defaultdict(set)
    observed,witnessed_steps=defaultdict(set),[]

    def observe(relations, events, proof=None):
        for child,parent in relations:
            children[parent].add(child)
        step_events=[]
        for event in events:
            observed[event['id']].add(event['kind'])
            step_events.append({k:event[k] for k in ('id','kind','fromBranch') if k in event})
        if proof is not None:
            witnessed_steps.append(dict(proof,events=step_events,presencePaths=verified_event_paths(events)))

    observe(ancestry(old),[])
    verify(observe)
    old_graph,new_graph=_graphs if _graphs is not None else [
        build_graph(repo,draft['commit'],draft,None) for draft in (old,new)]
    for graph,draft in zip((old_graph,new_graph),(old,new)):
        exact=lambda rows:{(r['id'],r['path'],r['oid'],r['mode']) for r in rows}
        if (graph['commit'],graph['tree'])!=(draft['commit'],draft['tree']) or exact(graph['nodes'])!=exact(
                r for r in draft['records'] if r['state']=='active'):
            raise ValueError('Lifecycle graph does not match its pinned draft')
    visible=index(old_graph).keys() | index(new_graph).keys()
    affected=set(observed)
    pending=deque(sorted(affected))
    while pending:
        for child in sorted(children[pending.popleft()]-affected):
            affected.add(child)
            pending.append(child)
    merge=any(s['kind']=='merge' for s in witnessed_steps)
    result=plan(old_graph,new_graph,_lifecycle_rechecks=affected & visible,_merge_replay=merge)
    scope='VERIFIED_BOUNDED_MERGE_REPLAY' if merge else 'VERIFIED_LINEAR_REPLAY'
    result.update(comparisonScope=scope,oldLedgerSha256=old_pin,newLedgerSha256=new_pin,
                  lifecycleSteps=witnessed_steps,
                  lifecycleEventKinds={i:sorted(observed[i]) for i in sorted(observed)})
    if _graphs is None: result['predecessorAnalyzerEvidence']='HISTORICAL_ANALYZER_UNVERIFIED'
    if observed:
        result['completeness']='UNPROVEN'
    return result

def plan_linear_history(repo, old_path, old_pin, new_path, new_pin, steps, *, allow_bounded_merge=False, _graphs=None):
    """Select advisory reassessment from a fully recomputed, pinned range."""
    from ledger_branch_replay import bind_linear_range
    repo,old,new,verify=bind_linear_range(repo,old_path,old_pin,new_path,new_pin,steps,
                                         allow_bounded_merge=allow_bounded_merge)
    return lifecycle_plan(repo,old,old_pin,new,new_pin,verify,_graphs=_graphs)

def unverified_markdown_link_evaluators(repo, prior, current):
    """Fence exact-link rechecks when the native Markdown method is not comparable."""
    from cohort_populations import DOC_POLICY, FRAGMENT_POLICY, require_evaluator
    unverified = []
    for path in (DOC_POLICY, FRAGMENT_POLICY):
        if not prior.get(path) or prior[path] != current.get(path):
            unverified.append(path)
            continue
        try:
            require_evaluator(repo,current,path)
        except (ValueError,OSError,CalledProcessError):
            unverified.append(path)
    return unverified

def closed_boolean_recheck(repo, obj, names, prior, current):
    from cohort_populations import POLICY, PopulationEvaluatorUnavailable, bound_boolean_observation, require_evaluator
    if not prior.get(POLICY) or prior[POLICY]!=current.get(POLICY):
        return dict(state='RECHECK_REQUIRED',reason='Boolean evaluator changed or was not pinned.')
    try:
        require_evaluator(repo,current,POLICY)
    except PopulationEvaluatorUnavailable:
        return dict(state='RECHECK_REQUIRED',reason='Exact target Boolean evaluator unavailable locally.')
    witness,observation = bound_boolean_observation(repo,obj,names)
    return dict(state='RECOMPUTED_PRODUCER_OBSERVATION',observation=observation,truthTable=witness)

def markdown_consumers(repo, commit, path, objects, *, occurrence=None, _searches=None):
    """Find tracked, literal references outside the documentation formats."""
    name = Path(path).name
    unique = sum(Path(item).name.casefold()==name.casefold() for item in objects)==1
    literals = re.compile(r'(?<![\w./-])(?:[\w./-]*/)?'+re.escape(name)+r'(?![\w./-])',re.IGNORECASE)
    target = path.casefold()
    try:
        raw = git(repo,'grep','-n','-z','-F','-I','-i','-e',name,commit,'--',_memo=_searches)
    except CalledProcessError as error:
        if error.returncode!=1:
            raise
        raw = b''
    matches = {}
    for line in raw.split(b'\n'):
        if not line:
            continue
        source,number,text = line.decode('utf8',errors='replace').split('\0',2)
        source = source.removeprefix(commit+':')
        if source==path or Path(source).suffix.lower() in DOC_FORMATS:
            continue
        text = text.replace('\\','/')
        for match in literals.finditer(text):
            candidate=match[0]; literal=candidate.casefold()
            resolved = posixpath.normpath(posixpath.join(posixpath.dirname(source),candidate)).casefold()
            if (literal.lstrip('/')==target or literal.endswith('/'+target) or resolved==target
                    or (unique and literal in (name.casefold(),'./'+name.casefold()))):
                matches[source] = objects[source]
                if occurrence is None: break
                occurrence(source,int(number),match.start(),match.end(),text)
    return matches

def markdown_applicability(repo, base, target, path, old, current, *, _searches=None):
    """Compare the narrow applicability premises of an existing Markdown exclusion."""
    def held(reason):
        return dict(state='REVIEW_REQUIRED',reason=reason)

    obj = current.get(path)
    if obj!=old.get(path) or not obj or obj['mode']!='100644':
        return held('Markdown source or mode changed.')
    if Path(path).suffix.lower()!='.md' or int(git(repo,'cat-file','-s',obj['oid']))>CAP:
        return held('Artifact is outside the bounded Markdown review method.')
    lines = git(repo,'cat-file','blob',obj['oid']).decode('utf-8-sig',errors='replace').splitlines()
    if (not any(ATX.match(line) for _,line in document_lines(lines))
            or (lines and lines[0].strip()=='---')
            or any(re.match(r'\s*(?:<script\b|#!/|(?:`{3,}|~{3,})\{(?:exec|eval|code-cell)\b)',line,re.I)
                   or '\x00' in line or '\ufffd' in line for line in lines)):
        return held('Markdown may contain generated or executable inputs.')
    after = markdown_consumers(repo,target,path,current,_searches=_searches)
    before = after if base==target else markdown_consumers(repo,base,path,old,_searches=_searches)
    return dict(state='UNCHANGED_EXCLUSION_PREMISES' if before==after else 'REVIEW_REQUIRED',
                trackedLiteralConsumersBefore=before,trackedLiteralConsumersAfter=after,
                limits='Computed, indirect, wildcard, and external consumers require separate evidence.')


def registered_route_continuity(path, prior, current):
    reason = ROUTE_DATA_EXCLUSION
    policy = 'tools/dex/cell_review_policy.py'
    premises = set(registered_route_premises(prior) or ROUTE_DATA_PINS)|{policy}
    mismatches = sorted(name for name in premises if name not in prior or prior[name]!=current.get(name))
    retained = not mismatches and excludes_executable_scope(path,prior.get(path,{}).get('mode'),reason,prior)
    return dict(state='UNCHANGED_EXCLUSION_PREMISES' if retained else 'REVIEW_REQUIRED',
                currentApplicability='NON_EXECUTABLE_WITHIN_REGISTERED_ROUTE_SCOPE' if retained else 'REVIEW_REQUIRED',
                recheckedPremises=sorted(premises),changedPremises=mismatches,
                limits='Only the exact reviewed declaration and consuming premises; other consumers are unverified.',
                wholeAssessmentCarried=False)

def runtime_receipt_dependencies(execution, current, *, repo=None, commit=None):
    # The compare entry point supplies only receipts verified on the original snapshot.
    if not execution:
        return {}
    from qualification_evidence import CATALOG, catalog, registered_dependencies
    from runtime_statement_evidence import PYTHON_FIXTURES, fixture_files
    regular = {path:obj for path,obj in current.items() if obj['mode'] in ('100644','100755')}
    registered, inputs = {}, {}
    policy = None
    for pin, raw in execution:
        if sha(raw)!=pin:
            continue
        doc = json.loads(raw,object_pairs_hook=unique_fields)
        fixture, deps = doc.get('fixture',''), doc['dependencies']
        if fixture in PYTHON_FIXTURES and fixture not in registered:
            registered[fixture] = fixture_files(fixture,regular)
        if fixture.startswith('qualification:') and CATALOG in deps and regular.get(CATALOG,{}).get('oid')==deps[CATALOG]:
            # An unchanged registration can still acquire a new member through a registered prefix.
            # Changed or removed catalog objects are already handled by the exact old input check.
            try:
                if fixture not in registered:
                    if policy is None:
                        policy = catalog(repo,commit) if repo is not None and commit is not None else {}
                    registered[fixture] = registered_dependencies(policy[fixture.removeprefix('qualification:')],regular)
            except (KeyError,TypeError,ValueError,OSError,CalledProcessError):
                continue
        added = registered.get(fixture,set())-deps.keys()
        inputs[pin] = (deps, sorted(added))
    return inputs

def cohort_lifecycle_events(impacts, prior_pin, current_pin):
    plan=(impacts or {}).get('cells',impacts or {})
    if plan.get('comparisonScope') not in ('VERIFIED_LINEAR_REPLAY','VERIFIED_BOUNDED_MERGE_REPLAY'):
        return {}
    if (plan.get('oldLedgerSha256'),plan.get('newLedgerSha256'))!=(prior_pin,current_pin):
        raise ValueError('Historical cohort lifecycle replay does not bind the exact source and successor')
    return plan.get('lifecycleEventKinds',{})

def cohort_presence_inputs(view, impacts, prior_pin, current_pin):
    from ledger_branch_replay import partial_merge_presence
    if (partial := partial_merge_presence(impacts,prior_pin,current_pin)) is not None:
        return partial
    events=cohort_lifecycle_events(impacts,prior_pin,current_pin)
    steps=(impacts or {}).get('cells',impacts or {}).get('lifecycleSteps',()) if events else ()
    return ({view.rows[cid]['path'] for cid,kinds in events.items() if cid in view.rows and {'retire','restore'}.intersection(kinds)}
            | {path for step in steps for path in step.get('presencePaths',())})


def pending_cohort_changes(previous, change, interrupted, *, subject=None):
    pending=previous.get('pendingChanges',{})
    inputs=previous.get('reassessmentInputs') or {}
    paths=set(inputs.get('assessmentPaths',()))|{p for values in inputs.get('runtimePaths',{}).values() for p in values}
    lifecycle=sorted(set(pending.get('presenceInputs',()))|interrupted.intersection(paths))
    assessment=sorted(set(pending.get('assessmentInputs',()))|(set(change.get('changedAssessmentInputs',()))-{subject}))
    runtime={pin:set(values) for pin,values in pending.get('runtimeInputs',{}).items()}
    for pin,values in change.get('changedRuntimeInputs',{}).items():
        if changed:=set(values)-{subject}:
            runtime.setdefault(pin,set()).update(changed)
    return dict(assessmentInputs=assessment,presenceInputs=lifecycle,
                runtimeInputs={pin:sorted(values) for pin,values in sorted(runtime.items())})


def runtime_statement_continuity(clause, receipts, prior, current, history=None):
    from cell_review_policy import verified_presence_events
    units = {unit:sorted({w['receiptSha256'] for w in finding.get('runtimeWitnesses',[])})
             for unit,finding in clause.get('observations',{}).items() if finding.get('runtimeWitnesses')}
    evidence = {}
    for pin in sorted({pin for pins in units.values() for pin in pins}):
        deps, added = receipts.get(pin, ({}, []))
        if not deps:
            evidence[pin] = dict(state='PROVENANCE_UNAVAILABLE',changedInputs=[])
            continue
        changed = sorted(path for path,oid in deps.items() if prior.get(path,{}).get('oid')!=oid
                         or current.get(path)!=prior[path])
        events=verified_presence_events(deps,history)
        state=('RECHECK_REQUIRED' if changed or added else 'CURRENT_APPLICABILITY_REVIEW_REQUIRED' if events
               else 'EXACT_INPUT_OBJECTS_UNCHANGED')
        evidence[pin] = dict(state=state,changedInputs=changed)
        if events:
            evidence[pin]['verifiedPresenceEvents']=events
        if added:
            evidence[pin]['addedRegisteredInputs'] = added
    def unit_state(pins):
        states={evidence[pin]['state'] for pin in pins}
        return ('HAS_UNCHANGED_INPUT_WITNESS' if 'EXACT_INPUT_OBJECTS_UNCHANGED' in states else
                'CURRENT_APPLICABILITY_REVIEW_REQUIRED' if 'CURRENT_APPLICABILITY_REVIEW_REQUIRED' in states
                else 'RECHECK_REQUIRED')
    return dict(units={unit:unit_state(pins) for unit,pins in sorted(units.items())},
                receipts=evidence,wholeAssessmentCarried=False)



def pinned_scorecard_impact(repo, base, pair):
    """Bind retained scorecard endpoints to Git; don't run another assessment."""
    from advisory_query import View
    from snapshot import snapshot

    if any(not re.fullmatch(r'[a-f0-9]{64}', pair[i]) for i in (1, 3)):
        raise ValueError('Scorecard impact requires two exact SHA-256 summary pins')
    head = git(repo, 'rev-parse', '--verify', 'HEAD^{commit}').decode().strip()
    old = git(repo, 'rev-parse', '--verify', '--end-of-options', base+'^{commit}').decode().strip()
    if old == head or git(repo, 'merge-base', old, head).decode().strip() != old:
        raise ValueError('Scorecard impact requires a distinct exact ancestor base')
    if git(repo, 'status', '--porcelain=v1', '-z', '--untracked-files=all'):
        raise ValueError('Scorecard impact requires a clean candidate checkout')
    views = []
    for ref, directory, pin in ((old, *pair[:2]), (head, *pair[2:])):
        view = View(repo, ref, Path(directory).resolve(), pin)
        _, _, entries = snapshot(repo, ref)
        git_objects = {(e.path, e.oid, e.mode) for e in entries}
        graph_objects = {(n['path'], n['oid'], n['mode']) for n in view.graph['nodes']}
        row_objects = {(n['path'], n['revision'], n['mode']) for n in view.rows.values()}
        graph_ids = {(n['id'], n['path']) for n in view.graph['nodes']}
        row_ids = {(n['id'], n['path']) for n in view.rows.values()}
        if (len(view.graph['nodes']) != len(entries) or len(view.rows) != len(entries)
                or git_objects != graph_objects or git_objects != row_objects or graph_ids != row_ids):
            raise ValueError('Pinned scorecard graph and census do not match exact Git objects')
        views.append(view)
    prior, current = views
    identity = prior.graph.get('analyzerIdentity')
    if not identity or identity != current.graph.get('analyzerIdentity'):
        raise ValueError('Pinned scorecard analyzers differ or are unavailable')
    result = plan(prior.graph, current.graph)
    if git(repo, 'rev-parse', '--verify', 'HEAD^{commit}').decode().strip() != head or git(
            repo, 'status', '--porcelain=v1', '-z', '--untracked-files=all'):
        raise ValueError('Candidate moved while generating DEX impact receipt')
    return dict(result, sourceScorecardPins=dict(old=pair[1], new=pair[3]), oldCommit=old, newCommit=head)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--old',type=Path);p.add_argument('--new',type=Path)
    p.add_argument('--base')
    p.add_argument('--scorecard-pair',nargs=4,metavar=('PRIOR','PRIOR_SHA256','CURRENT','CURRENT_SHA256'))
    p.add_argument('--repo',type=Path);p.add_argument('--old-pin');p.add_argument('--new-pin')
    p.add_argument('--step',nargs=2,action='append',metavar=('PACKET','SUMMARY_SHA256'))
    p.add_argument('--allow-bounded-merge',action='store_true')
    for side in ('merge-packet','left','right'):
        p.add_argument('--'+side,nargs=2,metavar=('PATH','SHA256'))
    p.add_argument('--branch-step',nargs=3,action='append',metavar=('SIDE','PACKET_OR_PLAN','SUMMARY_SHA256'))
    p.add_argument('--allow-partial-history',action='store_true')
    a=p.parse_args()
    if a.scorecard_pair:
        if not a.repo or not a.base or any((a.old,a.new,a.old_pin,a.new_pin,a.step,
                a.merge_packet,a.left,a.right,a.branch_step,a.allow_bounded_merge,a.allow_partial_history)):
            p.error('Pinned scorecard comparison requires only --repo, --base and --scorecard-pair')
        try:
            result=pinned_scorecard_impact(a.repo,a.base,a.scorecard_pair)
        except (ValueError, OSError, CalledProcessError, KeyError, TypeError) as error:
            p.error(str(error))
        print(json.dumps(result, separators=(',', ':')))
        raise SystemExit(0)
    if a.old is None or a.base is not None:
        p.error('Provide --old for ledger/graph comparison, or --base with --scorecard-pair')
    if any((a.merge_packet,a.left,a.right,a.branch_step,a.allow_partial_history)):
        if not all((a.repo,a.old_pin,a.merge_packet,a.left,a.right,a.branch_step)) or any(
                (a.new,a.new_pin,a.step,a.allow_bounded_merge)):
            p.error('Top-level merge assessment requires its exact packet, base/side ledgers and parent branch steps')
        from ledger_branch_replay import assess_merge_packet
        result=assess_merge_packet(a.repo,*a.merge_packet,(a.old,a.left[0],a.right[0]),
                                   (a.old_pin,a.left[1],a.right[1]),
                                   [(side,Path(path),pin) for side,path,pin in a.branch_step],
                                   allow_partial=a.allow_partial_history)
    elif any((a.repo,a.old_pin,a.new_pin,a.step,a.allow_bounded_merge)):
        if not all((a.repo,a.old,a.new,a.old_pin,a.new_pin,a.step)):
            p.error('Native linear replay requires --repo, both ledger pins and ordered --step arguments')
        result=plan_linear_history(a.repo,a.old,a.old_pin,a.new,a.new_pin,a.step,
                                   allow_bounded_merge=a.allow_bounded_merge)
    else:
        if a.new is None: p.error('Endpoint comparison requires --new')
        result=plan(json.loads(a.old.read_bytes()),json.loads(a.new.read_bytes()))
    print(json.dumps(result,indent=2))
