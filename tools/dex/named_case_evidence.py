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
            state=('REPORTED_GUARDRAIL_NAMED_PASS_MATCH' if matched else
                   'NO_BOUND_NAMED_RECEIPT' if (entry,name.partition('.')[0]) in registered else
                   'NAMED_ROUTE_UNESTABLISHED')
            next_proof={
                'REPORTED_GUARDRAIL_NAMED_PASS_MATCH':'CONFIRM_RETAINED_GUARDRAIL_NAMED_RECEIPT',
                'NO_BOUND_NAMED_RECEIPT':'LOOK_FOR_EXISTING_EXACT_RECEIPT',
                'NAMED_ROUTE_UNESTABLISHED':'CHECK_EXISTING_ENTRY_AND_RESULT_CAPTURE',
            }[state]
            rows.append(dict(entry=entry,case=name,written='BOUNDED_WRITTEN_RELATIONSHIP',
                             namedExecution=state,sensitivity='NOT_ESTABLISHED_BY_THIS_PROJECTION',
                             nextProof=next_proof))
            if matched and receipt_pins and (pin:=receipt_pins.get((entry,name))):
                rows[-1]['reportedReceipt']=pin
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

EVENT_BUS_SUBJECT = 'recorded-event-bus-normal-emergency-handoff'


def event_bus_subject(source, path, binding):
    """Reopen pinned evidence at population construction, not trust the advisory summary."""
    import json
    from pathlib import Path
    from cell_review import HEX, read_bounded, sha, unique_fields
    from qualification_log_evidence import EVENT_BUS_PINS, event_bus_case_readback
    if (path not in {p for p in EVENT_BUS_PINS if p.startswith('js/config/manifest/')}
            or not isinstance(binding,dict) or set(binding)!={'reportPath','reportSha256'}):
        return None
    try:
        repo=Path(source.arguments[0]).resolve()
        relative=Path(binding['reportPath']); pin=binding['reportSha256']
        if relative.is_absolute() or '..' in relative.parts or not HEX.fullmatch(pin): return None
        report=repo/relative; raw=read_bounded(report)
        if sha(raw)!=pin: return None
        witness=event_bus_case_readback(repo,source.ledger['commit'],source.ledger['tree'],
                                       json.loads(raw,object_pairs_hook=unique_fields),report)
        if not witness or any(source.exact.get(p)!=obj for p,obj in witness['dependencies'].items()):
            return None
        return dict(witness,reportSha256=pin)
    except (OSError,RuntimeError,ValueError,KeyError,TypeError):
        return None


def event_bus_binding(row, source, view):
    """Only the two exact declaration identities may receive this prospective observation."""
    from qualification_log_evidence import EVENT_BUS_GENERATIONS
    path=row['path']; obj=source.exact.get(path,{})
    if (not path.startswith('js/config/manifest/') or not obj.get('oid') in {pins.get(path) for pins in EVENT_BUS_GENERATIONS if path in pins}
            or (row.get('revision'),row.get('mode'))!=(obj.get('oid'),obj.get('mode'))
            or row.get('id')!=getattr(source,'by_path',{}).get(path,{}).get('id')):
        return None
    gates=view.summary.get('advisory',{}).get('nativeQualification',{}).get('affectedEngineeringGates',())
    candidates=[dict(reportPath=g['eventBusCaseReceipt'].get('reportPath'),reportSha256=g.get('reportSha256'))
                for g in gates if isinstance(g,dict) and isinstance(g.get('eventBusCaseReceipt'),dict)]
    return candidates[0] if len(candidates)==1 and event_bus_subject(source,path,candidates[0]) else None


def test_vitality_inputs(row, source, view, blob_sizes, observation, *, advisory=False):
    """Reuse the same written and execution owners for producer and advisory readers."""
    from catalog_observations import fixture_identity_subjects
    from clause_evidence import written_test_vitality_subjects
    from named_unittest_evidence import written_cli_vitality_subjects, written_config_vitality_subjects

    path=row['path']
    linked={}
    written,written_inputs=written_test_vitality_subjects(row,source,view,blob_sizes,
                                                          observation,linked_cases=linked)
    cli,cli_inputs=written_cli_vitality_subjects(row,source,view,blob_sizes,observation,linked)
    config,config_inputs=written_config_vitality_subjects(row,source,blob_sizes,observation,linked)
    fixture,fixture_inputs=fixture_identity_subjects(path,source,observation)
    pins={} if advisory else None
    executed,execution_inputs=fixture_case_execution_subjects(path,source,view,fixture,observation,
                                                              linked_cases=linked,receipt_pins=pins)
    cases=named_case_proof_gaps(path,fixture,linked,executed,receipt_pins=pins) if advisory else ()
    return {**written,**cli,**config,**fixture,**executed},(*written_inputs,*cli_inputs,*config_inputs,*fixture_inputs,*execution_inputs),cases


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
    from qualification_log_evidence import affected_log_comparator
    compare_log = affected_log_comparator(repo, earlier, current)

    def fixture_rows(view):
        return {(cell['id'],contract['fixture']): (cell,contract)
                for cell in view.rows.values() for contract in cell['advisory'].get('nativeContracts', ())}

    before, after = fixture_rows(earlier), fixture_rows(current)
    checked=registered_input_checks(repo,earlier,current,before,after) if repo is not None else {}
    changes = []
    for key in sorted(before.keys() | after.keys()):
        prior_cell, prior = before.get(key, ({},{}))
        cell, observed = after.get(key, (current.rows.get(key[0],{}),{}))
        log_check = {}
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
            state, log_check = compare_log(prior, observed)
            state = 'FRESH_OBSERVATION_' + state
        else:
            state = 'FRESH_OBSERVATION_CHANGED_INPUTS'
        changes.append(dict(currentQualificationCarried=False,executionComparability='NOT_ESTABLISHED',**log_check,**checked.get(key,{}),
                            id=key[0],path=(cell or prior_cell)['path'],fixture=key[1],state=state,
                            priorRevision=prior_cell.get('revision'),revision=cell.get('revision'),
                            priorInputs=prior.get('dependenciesSha256'),inputs=observed.get('dependenciesSha256')))
    return dict(counts=dict(Counter(row['state'] for row in changes)), observations=changes)

_WRITTEN_EFFECT_ENTRY = 'tools/dex/test_documentation_renderer_scope.py'
_WRITTEN_EFFECT_CELL = '08b136d2-bc31-56b6-bcaf-bd58221456aa'
_WRITTEN_EFFECT_MECHANISM = 'tools/dex/cohort_packet.py'
_WRITTEN_EFFECT_CASE = 'MarkdownRendererScopeTest.test_wide_exact_documentation_dependencies_invalidate_without_carried_review'
_WRITTEN_EFFECT_MAPPING = {
    'evidence-budget-refuses-65th-input': (48, 'with self.assertRaisesRegex(ValueError, "exact tracked regular files"):',
        'Refuse the 65th exact tracked evidence input after accepting the first 64.'),
    'wide-scope-does-not-drop-late-exact-dependency': (54, 'self.assertEqual(row["changedDependencies"], [paths[63]])',
        'Retain the last of 64 exact dependencies in the invalidation comparison and surface the changed anchor.'),
}
_WRITTEN_EFFECT_PINS = {_WRITTEN_EFFECT_ENTRY:'f96b0ae810812f3a13469d95852b63f3cb884f63',
    _WRITTEN_EFFECT_MECHANISM:'48b5e3e96235f7fb0e8bc67ec2d487bf1db782fc',
    'tools/dex/advisory_source.py':'92269cff1450b2bb0540955103bdf62c4661808d',
    'tools/dex/unittest_observations.py':'b5bc1e973887c9fba30032abf6961175669b599c',
    'tools/dex/relationships.py':'6a11eafb6cee925e8c5e4d9be93b4b303cfaeff3'}
# A1's extraction preserves the exact target method and assertion coordinates.
_WRITTEN_EFFECT_A1_PINS = dict(_WRITTEN_EFFECT_PINS, **{
    _WRITTEN_EFFECT_ENTRY: '07f7468f73947be82e1819862d098dfdbe8cf641',
    'tools/dex/advisory_source.py': '384b9f574e155fd3424d7ee8e00e9b8eff01bad2'})
# A5 adds only early cohort shape refusals; both reviewed written effects remain unchanged.
_WRITTEN_EFFECT_A5_PINS = dict(_WRITTEN_EFFECT_A1_PINS, **{
    _WRITTEN_EFFECT_MECHANISM: '5c98f6410ab0a7fb696dfef211424bb19ba7d0de'})
# A6 binds JavaScript responses; the exact Python assertion resolver is unchanged.
_WRITTEN_EFFECT_A6_PINS = dict(_WRITTEN_EFFECT_A5_PINS, **{
    'tools/dex/advisory_source.py': '8e44726118a73d39a5a30c91eb3c4585725a6ddc'})
# Direct TestCase recognition preserves the two exact A6 written effects only.
_WRITTEN_EFFECT_TESTCASE_PINS = dict(_WRITTEN_EFFECT_A6_PINS, **{'tools/dex/relationships.py':'9b83c1b12be90bae08fcc0b306afe75e4e9d73d2'})
_QUALIFIED_BASE_PINS = dict(_WRITTEN_EFFECT_A6_PINS, **{'tools/dex/relationships.py':'982ad2cc3bee77b9936de90f7cec8c4a9c222bcf'})
def _written_effect_pins(exact):
    return next((pins for pins in (_WRITTEN_EFFECT_PINS,_WRITTEN_EFFECT_A1_PINS,_WRITTEN_EFFECT_A5_PINS,_WRITTEN_EFFECT_A6_PINS,_WRITTEN_EFFECT_TESTCASE_PINS,_QUALIFIED_BASE_PINS)
                 if all(exact.get(path)==dict(mode='100644',oid=oid) for path,oid in pins.items())),None)
_WRITTEN_EFFECT_OWNERS = ('tools/dex/named_case_evidence.py', 'tools/dex/cohort_populations.py')

def owned_written_effect_subjects(exact, target, cell, kind):
    """New producer plans only: abstain unless the reviewed identity is exact."""
    entry, mechanism = _WRITTEN_EFFECT_ENTRY, _WRITTEN_EFFECT_MECHANISM
    if ((target,cell,kind)!=(entry,_WRITTEN_EFFECT_CELL,'test-vitality')
            or _written_effect_pins(exact) is None
            or any(exact.get(path,{}).get('mode')!='100644' for path in _WRITTEN_EFFECT_OWNERS)):
        return {}
    return {unit:dict(path=mechanism,contract=contract,assertionBinding=dict(cell=cell,testPath=entry,
        test=_WRITTEN_EFFECT_CASE,line=line,text=text,testObject=exact[entry],sourcePath=mechanism,sourceObject=exact[mechanism]))
        for unit,(line,text,contract) in _WRITTEN_EFFECT_MAPPING.items()}


def owned_written_effect(repo, exact, target, cell, kind, unit, subject, verify):
    """Bind the reviewed written route, never infer execution or sensitivity.

    Extend this existing case owner with individually reviewed effect mappings;
    a producer cannot create one by supplying a plausible assertion coordinate.
    Unstructured historical subjects do not enter this path.
    """
    from cell_review import canonical, require, sha
    from snapshot import git
    entry = _WRITTEN_EFFECT_ENTRY
    require((target,cell,kind)==(entry,_WRITTEN_EFFECT_CELL,'test-vitality')
            and unit in _WRITTEN_EFFECT_MAPPING, 'Written effect has no owned mapping for this cell or clause')
    owned = owned_written_effect_subjects(exact,target,cell,kind)
    require(unit in owned, 'Owned written effect source differs from the reviewed objects')
    require(subject == owned[unit], 'Written effect assertion differs from its owned mapping')
    expected = owned[unit]['assertionBinding']
    pins = _written_effect_pins(exact)
    dependencies = sorted({*pins,*_WRITTEN_EFFECT_OWNERS})
    for path in dependencies:
        verify(path)
    from advisory_source import written_unittest_assertion
    from unittest_observations import written_rejection_operand
    witness = written_unittest_assertion(git(repo,'cat-file','blob',pins[entry]).decode('utf-8'),
                                        expected['test'],expected['line'],expected['text'],context_operand=written_rejection_operand)
    require(witness is not None, 'Owned written effect assertion is not uniquely resolved')
    body = dict(unit=unit, **expected, assertion=witness,
                dependencies={path:exact[path] for path in dependencies},
                writtenBinding='BOUND_EXACT_WRITTEN_ASSERTION', execution='NOT_ESTABLISHED',
                sensitivity='NOT_ESTABLISHED', wholeClauseCarried=False)
    return dict(body,bindingSha256=sha(canonical(body))), dependencies

def advisory_boot_declaration(view,row,entries):
    from advisory_test_vitality import advisory_boot_declaration as project
    return project(view,row,entries)
def advisory_test_vitality(view,row,entries,limit,*,retained=None):
    from advisory_test_vitality import advisory_test_vitality as project
    return project(view,row,entries,limit,retained=retained)
def reported_python_capture(links,entries,limit):
    from advisory_test_vitality import reported_python_capture as project
    return project(links,entries,limit)

def attach_event_bus_population(result, source, path, kind, binding):
    from cell_review import require
    witness=event_bus_subject(source,path,binding) if kind=='test-vitality' else None
    require(witness and 'populationHold' not in result,'Unverified event-bus case receipt or subject')
    result['observations'][EVENT_BUS_SUBJECT]=dict(result='PASS',reason=(
        'Exact fresh scoped fast report records normal and emergency handoff assertions; '
        'not assertion sensitivity, statement coverage or full protected behavior.'))
    result['units']=sorted(result['observations'])
    result['nativeOnly']=[*result.get('nativeOnly',()),EVENT_BUS_SUBJECT]
    result['dependencies']=sorted(set(result['dependencies'])|witness['dependencies'].keys())
    result['measurement']['eventBusReceipt']=witness
    return result

def owned_producer_effects(row,kind,source,subjects,observation,reason):
    """Emit only reviewed written mapping subjects, never a producer verdict."""
    from cell_review import require
    if kind!='test-vitality' or source is None:
        return {}
    exact,path=source.exact,row['path']
    owned=owned_written_effect_subjects(exact,path,row['id'],kind) if exact.get(path,{}).get('oid')==row.get('revision') else {}
    if owned:
        for policy in ('tools/dex/producer_methods.py','tools/dex/named_case_evidence.py','tools/dex/cohort_populations.py'):
            source.verify_policy(policy)
        require(not (owned.keys() & subjects.keys()), 'Owned written effect collides with an existing subject')
        subjects.update({key:(item['path'],item['contract'],observation('UNKNOWN',reason)) for key,item in owned.items()})
    return owned
