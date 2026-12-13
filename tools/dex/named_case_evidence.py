"""Project bounded test evidence and compare exact qualification inputs."""


def written_case_routes(path, written, linked_cases):
    """Exact names discovered by existing written-evidence producers."""
    by_entry={entry:set(cases) for entry,cases in (linked_cases or {}).items()}
    if path=='tools/fixtures/catalog.json':
        by_entry.setdefault('tools/fixtures/test_catalog.py',set()).update(
            unit.rsplit('-',1)[-1] for unit in written if unit.startswith('fixture-written-'))
    return by_entry


def named_case_proof_gaps(path, written, linked_cases, executed, *, receipt_pins=None):
    """Advise the smallest next proof for each bounded case, without scheduling work."""
    from unittest_observations import GUARDRAIL_TEST_SUITES

    registered={(entry,suite) for _,_,_,suite,entry,owners in GUARDRAIL_TEST_SUITES
                if path in (entry,'package.json','tools/qualification/eveos_timed_qualification_execution.py',*owners)}
    joined={(entry,unit.removeprefix('fixture-reported-pass-')) for unit,(entry,_,_) in executed.items()}
    rows=[]
    for entry,cases in sorted(written_case_routes(path,written,linked_cases).items()):
        for name in sorted(cases):
            matched=(entry,name) in joined
            state=('MATCHED_EXACT_NAMED_RECEIPT' if matched else
                   'NO_BOUND_NAMED_RECEIPT' if (entry,name.partition('.')[0]) in registered else
                   'NAMED_ROUTE_UNESTABLISHED')
            next_proof={
                'MATCHED_EXACT_NAMED_RECEIPT':'REVIEW_INDEPENDENT_EFFECT_TO_EXACT_CASE',
                'NO_BOUND_NAMED_RECEIPT':'LOOK_FOR_EXISTING_EXACT_RECEIPT',
                'NAMED_ROUTE_UNESTABLISHED':'CHECK_EXISTING_ENTRY_AND_RESULT_CAPTURE',
            }[state]
            rows.append(dict(entry=entry,case=name,written='BOUNDED_WRITTEN_RELATIONSHIP',
                             namedExecution=state,sensitivity='NOT_ESTABLISHED_BY_THIS_PROJECTION',
                             nextProof=next_proof))
            if matched and receipt_pins and (pin:=receipt_pins.get((entry,name))):
                rows[-1]['namedReceipt']=pin
    return rows


def fixture_case_execution_subjects(path, source, view, written, observation, *,
                                    linked_cases=None, receipt_pins=None):
    """Join bounded written claims to same-snapshot case outcomes, not protection."""
    from cell_review import HEX, sha
    from cohort_populations import PopulationEvaluatorUnavailable
    from snapshot import git
    from unittest_observations import GUARDRAIL_TEST_SUITES, named_fixture_engineering_gates
    if not hasattr(source,'ledger'):
        return {},()
    by_entry=written_case_routes(path,written,linked_cases)
    policy=('tools/dex/unittest_observations.py','tools/dex/qualification_evidence.py')
    matches=[]
    for field,scope,_,suite,entry,owners in GUARDRAIL_TEST_SUITES:
        direct={entry,'package.json','tools/qualification/eveos_timed_qualification_execution.py',*owners}
        if path not in direct or not by_entry.get(entry) or any(
                source.exact.get(p,{}).get('mode') not in ('100644','100755') for p in direct|set(policy)):
            continue
        objects={p:source.exact[p]['oid'] for p in direct}
        modes={p:source.exact[p]['mode'] for p in direct}
        for gate in named_fixture_engineering_gates(view):
            if not isinstance(gate,dict):
                continue
            row,cmd=gate.get(field),gate.get('commandEvidence')
            if not isinstance(row,dict) or not isinstance(cmd,dict):
                continue
            if ((gate.get('commit'),gate.get('tree'))!=(source.ledger['commit'],source.ledger['tree'])
                    or gate.get('scope')!='RECORDED_AFFECTED_ENGINEERING_GATE_ONLY'
                    or gate.get('recordedOutcome')!='EXECUTED_PASS' or gate.get('releaseQualification') is not False
                    or cmd.get('selectionAttestation')!='VERIFIED_AFFECTED_SELECTION'
                    or (row.get('scope'),row.get('entry'),row.get('suite'))!=(scope,entry,suite)
                    or row.get('directInputs')!=objects or row.get('directInputModes')!=modes
                    or any(row.get(key) is not False for key in
                           ('assertionSensitivity','fixtureOutcomeCoverage','wholeClauseCarried'))):
                continue
            names=row.get('caseNames')
            if not isinstance(names,list) or not 0<len(names)<=128 or any(not isinstance(name,str) for name in names):
                continue
            cases={f'{suite}.{name}' for name in names}
            report,log=gate.get('reportSha256'),row.get('logSha256')
            if (len(cases)!=len(names) or not cases&by_entry[entry]
                    or not all(isinstance(pin,str) and HEX.fullmatch(pin) for pin in (report,log))):
                continue
            matches.append((report,log,entry,cases&by_entry[entry],direct,row.get('evaluatorSourceSha256')))
    if not matches:
        return {},()
    joiner='tools/dex/named_case_evidence.py'
    try:
        for name in (joiner,*policy):
            source.verify_policy(name)
    except PopulationEvaluatorUnavailable:
        return {},()
    evaluator={p:sha(git(source.arguments[0],'cat-file','blob',source.exact[p]['oid']).replace(b'\r\n',b'\n'))
               for p in policy}
    subjects,dependencies={},set()
    for report,log,entry,cases,direct,bound in sorted(matches,key=lambda item:item[0]):
        if bound!=evaluator:
            continue
        dependencies.update(direct)
        for case in sorted(cases):
            if receipt_pins is not None:
                receipt_pins.setdefault((entry,case),dict(reportSha256=report,logSha256=log))
            subjects.setdefault('fixture-reported-pass-'+case,(entry,
                f'Check whether the same-source guardrails receipt reports {case} passed.',
                observation('PASS',f'Reported passing name in qualification {report}, sealed log {log}. '
                            'Named execution is not assertion sensitivity or an observed fixture outcome.')))
    return subjects,tuple(sorted(dependencies|set(policy)|{joiner})) if subjects else ()

def test_vitality_inputs(row, source, view, blob_sizes, observation, *, advisory=False):
    """Reuse the same written and execution owners for producer and advisory readers."""
    from catalog_observations import fixture_identity_subjects
    from clause_evidence import written_test_vitality_subjects

    path=row['path']
    linked={}
    written,written_inputs=written_test_vitality_subjects(row,source,view,blob_sizes,
                                                          observation,linked_cases=linked)
    fixture,fixture_inputs=fixture_identity_subjects(path,source,observation)
    pins={} if advisory else None
    executed,execution_inputs=fixture_case_execution_subjects(path,source,view,fixture,observation,
                                                              linked_cases=linked,receipt_pins=pins)
    cases=named_case_proof_gaps(path,fixture,linked,executed,receipt_pins=pins) if advisory else ()
    return {**written,**fixture,**executed},(*written_inputs,*fixture_inputs,*execution_inputs),cases


def captured_python_proof(links, entries, limit):
    """Project already verified scorecard captures, not a new or per-call trace."""
    from cell_review import HEX

    if not isinstance(links,dict) or links.get('scope')!='SAME_CAPTURE_TEST_NAME_AND_WRITTEN_TARGET':
        return None
    observations=links.get('observations')
    omitted=links.get('omitted')
    if not isinstance(observations,list) or len(observations)>64 or type(omitted) is not int or omitted<0:
        return None
    rows=[]
    for observation in observations:
        if not isinstance(observation,dict):
            continue
        test,revision,test_name,receipt=(observation.get(key) for key in
                                        ('test','testRevision','successfulTest','receiptSha256'))
        entry=entries.get(test) if isinstance(test,str) else None
        if (entry is None or entry.mode not in ('100644','100755') or entry.oid!=revision
                or not isinstance(test_name,str) or not isinstance(receipt,str) or not HEX.fullmatch(receipt)):
            continue
        spans={key:observation.get(key) for key in ('targetCall','assertionCall')}
        if any(value not in ('OBSERVED_IN_SUITE','UNKNOWN') for value in spans.values()):
            continue
        rows.append(dict(**spans,entry=test,entryRevision=revision,case=test_name,receiptSha256=receipt,
                         assertionLine=observation.get('assertionLine'),sensitivity='UNKNOWN',
                         nextProof='REVIEW_INDEPENDENT_EFFECT_TO_EXACT_CASE'))
    return dict(scope='VERIFIED_CAPTURE_WRITTEN_RELATIONSHIP_ONLY',total=len(rows),cases=rows[:limit],
                omitted=omitted+max(0,len(rows)-limit),
                causalityEstablished=False,wholeClauseCarried=False) if rows else None


def repository_index_audit(repo, head, guard, raw):
    """Attribute the unique observed report to the exact tracked-path check owner."""
    import json
    import re
    from advisory_search import _PATH_PRESENCE_READERS
    from cell_review import sha, unique_fields
    from snapshot import git

    marker=rb'EVEOS_REPO_HYGIENE_OK tracked=([1-9][0-9]*) scriptTargets=[1-9][0-9]* durable=[1-9][0-9]* ignoreProbes=[1-9][0-9]* qualificationRoots=[1-9][0-9]*'
    lines=[line for line in raw.splitlines() if line.startswith(b'EVEOS_REPO_HYGIENE_')]
    if len(lines)!=1 or not (match:=re.fullmatch(marker,lines[0])) or sha(raw)!=guard.get('logSha256'):
        return None
    path,revision,*_=_PATH_PRESENCE_READERS[0]
    package='package.json'
    objects={}
    for entry in filter(None,git(repo,'ls-tree','-z',head,'--',path,package).split(b'\0')):
        meta,name=entry.decode('ascii').split('\t',1)
        mode,kind,oid=meta.split()
        if mode!='100644' or kind!='blob':
            return None
        objects[name]=oid
    if objects.get(path)!=revision or objects.keys()!={path,package}:
        return None
    scripts=json.loads(git(repo,'cat-file','blob',objects[package]),object_pairs_hook=unique_fields)['scripts']
    if (scripts.get('audit:repo-hygiene')!='node '+path
            or scripts['test:guardrails:shared'].split(' && ').count('npm run --silent audit:repo-hygiene')!=1):
        return None
    tracked=git(repo,'ls-tree','-r','-z','--name-only',head).count(b'\0')
    if int(match[1])!=tracked:
        return None
    return dict(scope='REPORTED_REPOSITORY_INDEX_AUDIT_ONLY',entry=path,entryRevision=revision,
                packageRevision=objects[package],logSha256=guard['logSha256'],tracked=tracked,
                contentTestEstablished=False)


def optional_repository_index_audit(repo, head, guard, raw):
    from subprocess import CalledProcessError

    try:
        result=repository_index_audit(repo,head,guard,raw)
    except (OSError, ValueError, CalledProcessError, KeyError, TypeError):
        return {}
    return {'repositoryIndexAudit':result} if result else {}


def bound_index_audit_receipt(view, entries, reader, entry):
    from cell_review import HEX
    from unittest_observations import named_fixture_engineering_gates

    package=entries.get('package.json')
    if package is None or package.mode!='100644':
        return None
    for gate in named_fixture_engineering_gates(view):
        row=gate.get('repositoryIndexAudit')
        if not isinstance(row,dict):
            continue
        if ((gate.get('commit'),gate.get('tree'))!=(view.commit,view.tree)
                or gate.get('scope')!='RECORDED_AFFECTED_ENGINEERING_GATE_ONLY'
                or gate.get('recordedOutcome')!='EXECUTED_PASS' or gate.get('releaseQualification') is not False
                or gate.get('commandEvidence',{}).get('selectionAttestation')!='VERIFIED_AFFECTED_SELECTION'
                or row.get('scope')!='REPORTED_REPOSITORY_INDEX_AUDIT_ONLY'
                or (row.get('entry'),row.get('entryRevision'),row.get('packageRevision'))!=(reader,entry.oid,package.oid)
                or row.get('contentTestEstablished') is not False):
            continue
        report,log=gate.get('reportSha256'),row.get('logSha256')
        if all(isinstance(pin,str) and HEX.fullmatch(pin) for pin in (report,log)):
            return dict(reportSha256=report,logSha256=log)
    return None


def advisory_path_presence(row, entries, limit, *, view=None):
    """A written existence or tracking check is not a documentation content check."""
    uses=[]
    checks=row.get('advisory',{}).get('writtenPathPresenceUses',[])
    if not isinstance(checks,list):
        return None
    for witness in checks:
        if not isinstance(witness,dict):
            continue
        reader,check=witness.get('reader'),witness.get('check')
        entry=entries.get(reader) if isinstance(reader,str) else None
        if (witness.get('scope')=='WRITTEN_PATH_PRESENCE_REQUIREMENT' and entry is not None
                and entry.mode=='100644' and entry.oid==witness.get('readerRevision')
                and check in ('git-index-membership','filesystem-existence')):
            receipt=bound_index_audit_receipt(view,entries,reader,entry) if view is not None and check=='git-index-membership' else None
            uses.append(dict(entry=reader,entryRevision=entry.oid,check=check,contentTest='NOT_ESTABLISHED',
                             execution='REPORTED_BOUND_INDEX_AUDIT_PASS' if receipt else 'NOT_ESTABLISHED',
                             nextProof='REVIEW_INDEX_PRESENCE_SCOPE_ONLY' if receipt else 'BIND_EXISTING_CHECK_RECEIPT_TO_EXACT_PATH',
                             **({'receipt':receipt} if receipt else {})))
    return dict(pathChecks=uses[:limit],omittedPathChecks=max(0,len(uses)-limit)) if uses else None


def advisory_boot_declaration(view, row, entries):
    """Separate the shared version audit from a test of boot behavior."""
    from cell_review import HEX
    from manifest_observations import AUDIT_INPUTS
    from unittest_observations import named_fixture_engineering_gates

    route=row.get('advisory',{}).get('writtenLoaderRoute')
    if not isinstance(route,dict) or (route.get('role'),route.get('scope'))!=('declaration','WRITTEN_LOADER_ROUTE_ONLY'):
        return None
    for gate in named_fixture_engineering_gates(view):
        audit=gate.get('assetVersionAudit',{})
        if (not isinstance(audit,dict) or (gate.get('commit'),gate.get('tree'))!=(view.commit,view.tree)
                or gate.get('scope')!='RECORDED_AFFECTED_ENGINEERING_GATE_ONLY'
                or gate.get('recordedOutcome')!='EXECUTED_PASS' or gate.get('releaseQualification') is not False
                or gate.get('commandEvidence',{}).get('selectionAttestation')!='VERIFIED_AFFECTED_SELECTION'
                or audit.get('scope')!='SHARED_ASSET_VERSION_RELATIONSHIPS_ONLY'
                or audit.get('commandAttestation')!='BOUND_EXECUTED_ARGV' or type(audit.get('executions')) is not int
                or audit['executions']!=1):
            continue
        inputs=audit.get('inputs')
        if not isinstance(inputs,dict) or inputs.keys()!=AUDIT_INPUTS.keys() or any(
                path not in entries or entries[path].mode not in ('100644','100755') or entries[path].oid!=revision
                for path,revision in inputs.items()):
            continue
        declarations=audit.get('declarations')
        if not isinstance(declarations,list) or any(not isinstance(x,dict) for x in declarations):
            continue
        declared=[x for x in declarations if x.get('path')==row['path']]
        if len(declared)!=1 or declared[0].get('revision')!=row['revision']:
            continue
        bound=declared[0]
        pins=(gate.get('reportSha256'),audit.get('logSha256'),bound.get('relationshipsSha256'))
        if (type(bound.get('checked')) is not int or bound['checked']<=0
                or not all(isinstance(pin,str) and HEX.fullmatch(pin) for pin in pins)):
            continue
        return dict(state='EXACT_SHARED_VERSION_AUDIT',checkedRelationships=bound['checked'],
                    sharedAuditExecutions=1,reportSha256=pins[0],logSha256=pins[1],relationshipsSha256=pins[2],
                    bootBehaviorTest='NOT_ESTABLISHED',nextProof='IDENTIFY_EXISTING_BOOT_BEHAVIOR_PREDICATE')
    return dict(state='NO_BOUND_SHARED_VERSION_AUDIT',bootBehaviorTest='NOT_ESTABLISHED',
                nextProof='LOOK_FOR_EXISTING_EXACT_AUDIT_OR_BOOT_BEHAVIOR_EVIDENCE')


def advisory_test_vitality(view, row, entries, limit):
    """Explain the next proof using exact Git, not an assessment or authority record."""
    from collections import Counter
    from types import SimpleNamespace
    from cohort_populations import PopulationEvaluatorUnavailable, require_evaluator

    path=row['path']
    boot=path.startswith('js/config/manifest/') and path.endswith('.js')
    if not boot and not path.endswith(('.py','.md')) and path!='tools/fixtures/catalog.json':
        return None
    scope=dict(scope='BOUNDED_TEST_VITALITY_ADVISORY_ONLY',authorityGranted=False,wholeClauseCarried=False)
    entry=entries.get(path)
    if entry is None or (entry.oid,entry.mode)!=(row['revision'],row.get('mode')):
        return dict(scope,state='EXACT_TARGET_UNAVAILABLE')
    if boot:
        boot_proof=advisory_boot_declaration(view,row,entries)
        return dict(scope,bootDeclaration=boot_proof) if boot_proof else None
    if path.endswith('.md'):
        checks=advisory_path_presence(row,entries,limit,view=view)
        return dict(scope,**checks) if checks else None
    captured=captured_python_proof(row.get('advisory',{}).get('pythonTestLinks'),entries,64)
    exact={name:dict(mode=item.mode,oid=item.oid) for name,item in entries.items()}
    source=SimpleNamespace(arguments=(view.repo,),ledger=dict(commit=view.commit,tree=view.tree),exact=exact,
                           verify_policy=lambda name:require_evaluator(view.repo,exact,name))
    sizes={p:e.size for p,e in entries.items() if e.kind=='blob' and isinstance(e.size,int)}
    try:
        subjects,_,cases=test_vitality_inputs(row,source,view,sizes,lambda result,reason:dict(result=result,reason=reason),
                                             advisory=True)
    except PopulationEvaluatorUnavailable:
        if captured:
            captured['omitted']+=max(0,len(captured['cases'])-limit)
            captured['cases']=captured['cases'][:limit]
        return dict(scope,state='EXACT_EVALUATOR_UNAVAILABLE',
                    **({'verifiedPythonCapture':captured} if captured else {}))
    if captured:
        from pathlib import PurePosixPath
        observed={(case['entry'],case['case']) for case in captured['cases']}
        # Do not recommend capture again when the existing verified capture has
        # the same tracked entry and exact module-qualified method.
        for case in cases:
            entry=case['entry']
            exact_name=PurePosixPath(entry).stem+'.'+case['case']
            if case['namedExecution']!='MATCHED_EXACT_NAMED_RECEIPT' and (entry,exact_name) in observed:
                case.update(namedExecution='MATCHED_VERIFIED_PYTHON_CAPTURE',
                            nextProof='REVIEW_INDEPENDENT_EFFECT_TO_EXACT_CASE')
        captured['omitted']+=max(0,len(captured['cases'])-limit)
        captured['cases']=captured['cases'][:limit]
    if cases:
        from named_unittest_evidence import reported_case_pass_references
        pending = [case for case in cases if case['namedExecution'] in
                   ('NO_BOUND_NAMED_RECEIPT', 'NAMED_ROUTE_UNESTABLISHED')]
        receipts = reported_case_pass_references(view, entries, pending)
        for case in pending:
            if pin := receipts.get((case.get('entry'), case.get('case'))):
                case.update(namedExecution='REPORTED_DEX_NAMED_PASS_MATCH', reportedReceipt=pin,
                            nextProof='CONFIRM_RETAINED_DEX_NAMED_RECEIPT')
    counts=Counter(item['namedExecution'] for item in cases)
    native=bool(row.get('advisory',{}).get('nativeContracts'))
    if cases or captured:
        next_proof=None
    elif native:
        next_proof='BIND_WRITTEN_PREDICATE_TO_RECORDED_OUTCOME'
    else:
        next_proof='ESTABLISH_EXACT_WRITTEN_TARGET'
    return dict(scope,countsByNamedExecution=counts,
                cases=cases[:limit],omittedCases=max(0,len(cases)-limit),nextProof=next_proof,
                writtenProjectionBounded='written-target-projection-bounds' in subjects,
                nativeContractObservationPresent=native,
                **({'verifiedPythonCapture':captured} if captured else {}))


def written_registered_input_objects(literals, fixture, exact):
    paths={*literals.values(),'package.json','tools/qualification/eveos_qualification_manifest.v3.json',
           fixture['entry'],*fixture['sources'],*fixture['dependencies']}
    if prefix:=fixture.get('dependencyPrefix'):
        paths.update(p for p in exact if p.startswith(prefix) and p.endswith('.py'))
    if fixture.get('collector') in {'node','python'}:
        paths.update(('tools/dex/qualification_capture.py','tools/dex/runtime_js_runner.cjs','tools/dex/runtime_python_trace.py'))
    return ({p:(exact[p]['mode'],exact[p]['oid']) for p in sorted(paths)}
            if all(exact[p]['mode'] in ('100644','100755') for p in paths) else None)


def registered_input_checks(repo, earlier, current, before, after):
    """Explain missing fresh receipts with exact Git inputs, never reused authority."""
    from cell_review import canonical, require, sha
    from qualification_evidence import CATALOG, catalog, registered_dependencies
    from snapshot import snapshot
    from runtime_statement_evidence import regular
    def inventory(view):
        _,_,entries=snapshot(repo,view.commit)
        exact=regular(entries)
        if CATALOG not in exact or exact[CATALOG].mode not in ('100644','100755'):
            return exact,None
        try:
            policies=catalog(repo,view.commit)
        except (KeyError,TypeError,ValueError):
            return exact,None
        return exact,policies if isinstance(policies,dict) else None

    def objects(policy, exact):
        paths=registered_dependencies(policy,exact)
        require(all(path in exact and exact[path].kind=='blob' and exact[path].mode in ('100644','100755')
                    for path in paths),'Registered inputs are not complete regular files')
        return {path:(exact[path].mode,exact[path].oid) for path in paths}

    def reconcile(fixture):
        try:
            if old_policy is None or new_policy is None or fixture not in old_policy:
                return None
            prior=objects(old_policy[fixture],old)
            digest=sha(canonical({path:obj[1] for path,obj in prior.items()}))
            if fixture not in new_policy:
                return digest,dict(registeredInputCheck='REGISTRATION_REMOVED')
            checked=objects(new_policy[fixture],new)
            changes={path:('added' if path not in prior else 'removed' if path not in checked else 'revised')
                     for path in sorted(prior.keys()|checked.keys()) if prior.get(path)!=checked.get(path)}
            return digest, (dict(registeredInputCheck='REGISTERED_INPUTS_CHANGED',registeredInputChanges=changes)
                            if changes else dict(registeredInputCheck='EXACT_REGISTERED_INPUTS_UNCHANGED'))
        except (KeyError,TypeError,ValueError):
            return None

    if not (missing:=before.keys()-after.keys()):
        return {}
    (old,old_policy),(new,new_policy)=map(inventory,(earlier,current))
    fixtures={name:reconcile(name) for name in {name for _,name in missing}}
    return {key:(matched[1] if (matched:=fixtures[key[1]])
                 and before[key][1].get('dependenciesSha256')==matched[0] else dict(registeredInputCheck='UNVERIFIED')) for key in missing}


def native_contract_changes(earlier, current, *, repo=None):
    from collections import Counter

    def fixture_rows(view):
        return {(cell['id'],contract['fixture']): (cell,contract)
                for cell in view.rows.values() for contract in cell['advisory'].get('nativeContracts', ())}

    before, after = fixture_rows(earlier), fixture_rows(current)
    checked=registered_input_checks(repo,earlier,current,before,after) if repo is not None else {}
    changes = []
    for key in sorted(before.keys() | after.keys()):
        prior_cell, prior = before.get(key, ({},{}))
        cell, observed = after.get(key, (current.rows.get(key[0],{}),{}))
        if not prior:
            state = 'FIRST_OBSERVATION'
        elif not observed:
            if not cell:
                state = 'CELL_RETIRED'
            elif (prior_cell['path'],prior_cell['revision']) != (cell['path'],cell['revision']):
                state = 'HISTORICAL_ONLY_CHANGED_SUBJECT'
            else:
                state = 'HISTORICAL_ONLY'
        elif (prior_cell['path'],prior_cell['revision'],prior['dependenciesSha256']) == (
              cell['path'],cell['revision'],observed['dependenciesSha256']):
            state = 'FRESH_OBSERVATION_SAME_INPUTS'
        else:
            state = 'FRESH_OBSERVATION_CHANGED_INPUTS'
        changes.append(dict(currentQualificationCarried=False,executionComparability='NOT_ESTABLISHED',**checked.get(key,{}),
                            id=key[0],path=(cell or prior_cell)['path'],fixture=key[1],state=state,
                            priorRevision=prior_cell.get('revision'),revision=cell.get('revision'),
                            priorInputs=prior.get('dependenciesSha256'),inputs=observed.get('dependenciesSha256')))
    return dict(counts=dict(Counter(row['state'] for row in changes)), observations=changes)
