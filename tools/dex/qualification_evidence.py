"""Bind fresh qualification outcomes and selected instrumented fixtures to exact cells."""
from collections import Counter, defaultdict
import json
from math import isfinite
from pathlib import Path

from cell_review import HEX, canonical, read_bounded, require, sha, unique_fields
from snapshot import git
from qualification_log_evidence import fixture_contract_kind, fixture_log_readback, fixture_report_matches
from clause_evidence import read_historical_contrast_reference, verify_historical_test_contrast

CATALOG='tools/dex/qualification_observations.json'
ADAPTER='tools/dex/qualification_evidence.py'
RUNNER='tools/qualification/eveos_timed_qualification_execution.py'
CAPTURE_LIMIT=2*1024*1024
def sensitivity_observation(*, reference, changed, contract_effect):
    """Interpret a controlled test witness, not a qualification or coverage score.

    The caller establishes the contract effect independently and attributes an
    assertion failure to the exact selected test. Neither follows from exit status.
    """
    if reference!='PASS' or changed not in ('PASS','EXACT_ASSERTION_FAILURE'):
        return 'NO_WITNESS'
    if contract_effect=='VIOLATED':
        return 'DETECTED' if changed=='EXACT_ASSERTION_FAILURE' else 'NOT_DETECTED'
    if contract_effect=='UNRELATED':
        return 'OUTSIDE_CONTRACT'
    if changed=='PASS' and contract_effect=='EQUIVALENT':
        return 'EQUIVALENT_CONTROL'
    return 'UNCONFIRMED'

def catalog(repo, commit):
    raw=git(repo,'show',f'{commit}:{CATALOG}')
    policy=json.loads(raw,object_pairs_hook=unique_fields)
    require(policy['schema']=='eveos.dex.qualification-observations.v1','Unknown native qualification observation policy')
    return policy['fixtures']

def registered_dependencies(policy, exact):
    paths={CATALOG,ADAPTER,RUNNER,'package.json','tools/qualification/eveos_qualification_manifest.v3.json',
           policy['entry'],*policy['sources'],*policy['dependencies']}
    if policy.get('dependencyPrefix'):
        paths.update(path for path in exact if path.startswith(policy['dependencyPrefix']) and path.endswith('.py'))
    if policy.get('collector') in {'node','python'}:
        paths.update(('tools/dex/qualification_capture.py','tools/dex/runtime_js_runner.cjs','tools/dex/runtime_python_trace.py'))
    return paths


def parse_report(repo, ledger, raw, *, release_only=False, engineering=None, report_path=None, fixture_logs=None, fixture_log_root=None):
    from cohort_packet import RELEASE_MANIFEST, qualified_release
    head,tree=ledger['commit'],ledger['tree']
    manifest=json.loads(git(repo,'show',f'{head}:{RELEASE_MANIFEST}'))
    report=json.loads(raw,object_pairs_hook=unique_fields)
    source=report.get('inputSourceMaterial',{})
    require(report.get('schema')=='eveos.timed-qualification.v3'
            and report.get('inputSourceStable') is True
            and isinstance(source,dict) and tuple(source.get(k) for k in ('head','tree','status','workingChanges'))==(head,tree,[],{}),
            'Qualification evidence source is incomplete or stale')
    if release_only or report.get('profile') in ('release','verify'):
        qualified_release(raw,head,tree,manifest)
    else:
        require(report.get('profile')=='affected' and report.get('releaseEligible') is False
                and report.get('status') in ('PASS','FAIL'),
                'Native advisory evidence requires a fresh release or completed affected run')
    scripts={row['id']:{row['script'],row['legacyScript']} for row in manifest['gates']}
    observed, captures, seconds = {}, {}, {}
    for row in report['gates']:
        gate=row['gate']
        if gate not in scripts or row.get('qualificationNpmScript') not in scripts[gate]:
            continue
        if row['status']!='PASS' or row.get('execution')!='executed' or type(row.get('exitCode')) is not int or row['exitCode']!=0:
            continue
        require(gate not in observed,'Repeated native qualification gate')
        markers=row.get('qualificationObservationMarkers',[])
        require(isinstance(markers,list) and all(isinstance(item,str) and len(item)<=100 for item in markers),
                'Invalid qualification observation markers')
        observed[gate]=set(markers)
        duration = row.get('seconds')
        if type(duration) in (int, float) and isfinite(duration) and duration > 0:
            seconds[gate] = duration
        for entry in row.get('qualificationCaptures',[]):
            name,digest=entry['fixture'],entry['sha256']
            require(name not in captures and HEX.fullmatch(digest),'Repeated or invalid native qualification capture')
            captures[name]=gate,digest
        if fixture_logs and markers and report['profile']=='affected':
            fixture_logs[1][gate]=fixture_log_readback(fixture_log_root or repo, report_path, row, fixture_logs[0])
    if engineering is not None and not release_only:
        from qualification_log_evidence import collect_engineering
        collect_engineering(repo,head,tree,report_path,report,sha(raw),engineering)
    if fixture_logs:
        captures={name:pair for name,pair in captures.items() if not fixture_logs[1].get(pair[0],{}).get('state','').startswith('CONTRADICTED_')}
    return observed,captures,report['profile'],seconds
def gate_results(repo, ledger, binding, *, engineering=None, fixture_logs=None, fixture_log_root=None):
    path,pin=binding
    raw=read_bounded(path.absolute())
    require(HEX.fullmatch(pin) and sha(raw)==pin,'Qualification evidence digest differs')
    return parse_report(repo,ledger,raw,engineering=engineering,report_path=path,fixture_logs=fixture_logs,fixture_log_root=fixture_log_root)


def verify_origin(doc, gate_data, policies):
    name=doc['fixture'].removeprefix('qualification:')
    policy=policies[name]
    gates,captures,_,_=gate_data
    require(captures.get(name)==(policy['gate'],doc['qualificationCaptureSha256'])
            and policy['marker'] in gates.get(policy['gate'],set()),
            'Qualification statements lack the exact passing gate and capture pins')
    return name


def capture_rows(raw, name, policy, pin):
    require(len(raw)<=CAPTURE_LIMIT and sha(raw)==pin,'Qualification capture digest or size differs')
    data=json.loads(raw,object_pairs_hook=unique_fields)
    cells={row['path']:row for row in data['cells']}
    require(data['schema']=='eveos.dex.qualification-capture.v1' and data['fixture']==name
            and data['collector']==policy['collector'] and isinstance(data['environment'],dict)
            and len(cells)==len(data['cells']) and cells.keys()==set(policy['sources']),
            'Qualification capture population differs from the registered fixture')
    return data['environment'],cells

def replay_events(capture, source, collector):
    from runtime_statement_evidence import convert_ranges
    lf=source.replace(b'\r\n',b'\n')
    run=next((raw for raw in (source,lf,lf.replace(b'\n',b'\r\n')) if sha(raw)==capture['sha256']),None)
    require(run is not None,'Execution capture bytes differ from the source snapshot')
    events=capture['events']
    require(isinstance(events,list) and len(events)<=50000,'Invalid qualification capture events')
    if collector=='python':
        return events
    return [list(row) for row in convert_ranges(events,run.decode('utf-8-sig'),source.decode('utf-8-sig'))]


def contract_observations(repo, entries, ledger, bindings, *, engineering=None, fixture_log_root=None):
    if not bindings:
        return {},{}
    from runtime_statement_evidence import regular
    exact=regular(entries)
    policies=catalog(repo,ledger['commit'])
    require(len(bindings)<=12 and len({pin for _,pin in bindings})==len(bindings),'Repeated qualification report')
    readbacks={pin:{} for _,pin in bindings}
    options={'fixture_log_root':fixture_log_root} if fixture_log_root is not None else {}
    reports={pin:gate_results(repo,ledger,(path,pin),engineering=engineering,
                              fixture_logs=(policies,readbacks[pin]),**options) for path,pin in bindings}
    observations=defaultdict(list)
    for name,policy in sorted(policies.items()):
        matching=fixture_report_matches(reports,readbacks,name,policy)
        if matching:
            dependencies=registered_dependencies(policy,exact)
            require(dependencies<=exact.keys(),'Native qualification contract inputs are absent')
            record=dict(fixture=name,gate=policy['gate'],entry=policy['entry'],marker=policy['marker'],scope=policy['scope'],
                evidenceKind=fixture_contract_kind(matching),qualificationReports=matching,dependenciesSha256=sha(canonical(
                    {path:exact[path].oid for path in dependencies})))
            for path in policy['sources']:
                observations[path].append(dict(record,revision=exact[path].oid))
    return observations,reports


def qualification_generations(repo, ledger, bindings):
    """Partition exact-current reports and authenticate historical source coordinates."""
    from snapshot import commit_coordinates
    import re

    current, historical = [], []
    require(len(bindings)<=12 and len({pin for _,pin in bindings})==len(bindings),
            'Repeated or excessive qualification reports')
    for path,pin in bindings:
        raw = read_bounded(path.absolute())
        require(isinstance(pin,str) and HEX.fullmatch(pin) and sha(raw)==pin,
                'Qualification evidence digest differs')
        report=json.loads(raw,object_pairs_hook=unique_fields)
        source=report.get('inputSourceMaterial') or {}
        original=source.get('head')
        require(isinstance(original,str) and re.fullmatch(r'[0-9a-f]{40}',original),
                'Qualification evidence lacks an exact source commit')
        if original==ledger['commit']:
            current.append((path,pin))
        else:
            origin=commit_coordinates(repo,original)
            require(origin==(original,source.get('tree')),'Historical qualification source tree differs')
            historical.append((path,pin,*origin))
    return current,historical


def historical_fixture_references(repo, entries, ledger, historical):
    """Reuse only native fixture evidence with uninterrupted known registered inputs."""
    from runtime_statement_evidence import regular
    from snapshot import snapshot, commit_coordinates
    from subprocess import CalledProcessError

    if not historical:
        return {},[]
    head=ledger['commit']
    active={r['path']:r for r in ledger['records'] if r['state']=='active'}
    current=regular(entries)
    current_catalog=catalog(repo,head)
    result=defaultdict(list)
    summary=[]
    for path,pin,original,tree in historical:
        # A native affected log lives under its original checkout, not the current one.
        resolved=path.resolve()
        owner=repo
        if len(resolved.parents)>=6 and tuple(p.name for p in resolved.parents[1:5])==(
                'timed-qualification','smoke-results','runtime','data'):
            owner=resolved.parents[5]
        old_head,old_tree,old_entries=snapshot(repo,original)
        require((old_head,old_tree)==(original,tree),'Historical qualification coordinates differ')
        records,_=contract_observations(repo,old_entries,dict(commit=original,tree=tree),[(path,pin)],fixture_log_root=owner)
        old=regular(old_entries)
        old_catalog=catalog(repo,original)
        edge_changes=set()
        cursor=head
        uninterrupted=False
        for _ in range(65):
            if cursor==original:
                uninterrupted=True
                break
            _,_,parents=commit_coordinates(repo,cursor,with_parents=True)
            if len(parents)!=1:
                break
            parent,=parents
            changed=git(repo,'diff','--no-ext-diff','--no-renames','--name-only','-z',parent,cursor,'--')
            edge_changes.update(name.decode('utf-8') for name in changed.split(b'\0') if name)
            cursor=parent
        pairs=0
        for subject,contracts in records.items():
            cell=active.get(subject)
            if not cell or not uninterrupted:
                continue
            try:
                git(repo,'merge-base','--is-ancestor',cell['born'],original)
            except (KeyError,CalledProcessError):
                continue
            for contract in contracts:
                fixture=contract['fixture']
                policy=old_catalog[fixture]
                if (contract['evidenceKind']!='VALIDATED_FIXTURE_CONTRACT' or policy!=current_catalog.get(fixture)
                        or subject not in policy['sources']):
                    continue
                lockfiles={'package-lock.json','npm-shrinkwrap.json'} & (old.keys() | current.keys())
                known=registered_dependencies(policy,old) | lockfiles
                prefix=policy.get('dependencyPrefix')
                if prefix and any(k.startswith(prefix) for k in edge_changes):
                    continue
                if (known!=(registered_dependencies(policy,current) | lockfiles) or known & edge_changes
                        or not known<=old.keys() or not known<=current.keys()
                        or any((old[k].mode,old[k].oid)!=(current[k].mode,current[k].oid) for k in known)
                        or (cell['mode'],cell['oid'],contract['revision'])!=(
                            current[subject].mode,current[subject].oid,current[subject].oid)):
                    continue
                exact={k:dict(mode=old[k].mode,oid=old[k].oid) for k in sorted(known)}
                result[subject].append(dict(fixture=fixture,cell=cell['id'],sourceRevision=cell['oid'],
                    originalCommit=original,originalTree=tree,reportSha256=pin,
                    registeredDependenciesSha256=sha(canonical(exact)),registeredDependencyCount=len(exact),
                    state='HISTORICAL_BOUNDED_FIXTURE_REFERENCE',wholeClauseCarried=False))
                pairs+=1
        summary.append(dict(sha256=pin,originalCommit=original,originalTree=tree,
                            reusedFixturePairs=pairs,wholeClauseCarried=False))
    return result,summary


def acquisition(repo, commit, policies, reports, contracts, execution, rows):
    """Rank existing gates by distinct evidence and recorded execution cost."""
    from cohort_packet import RELEASE_MANIFEST
    if not reports:
        return []
    gates = json.loads(git(repo, 'show', f'{commit}:{RELEASE_MANIFEST}'))['gates']
    statements, statement_sources = defaultdict(set), defaultdict(set)
    pairs, use_cells, registered = defaultdict(set), defaultdict(set), defaultdict(list)
    for name, policy in policies.items():
        registered[policy['gate']].append(name)
    for cid, observed in execution.items():
        for unit, receipts in observed.items():
            for row in receipts:
                name = row['fixture'].removeprefix('qualification:')
                if row['fixture'] == 'qualification:' + name:
                    gate = policies[name]['gate']
                    statements[gate].add((cid, unit))
                    statement_sources[cid, unit].add(gate)
                    use_cells[gate].add(cid)
    ids = {row['path']: cid for cid, row in rows.items()}
    for path, observations in contracts.items():
        for row in observations:
            pairs[row['gate']].add((path, row['fixture']))
            if 'registered-functional-use' in rows[ids[path]]['advisory']['populations']:
                use_cells[row['gate']].add(ids[path])
    inventory = []
    for gate in gates:
        key = gate['id']
        durations = [timing.get(key) for passed, _, _, timing in reports.values() if key in passed]
        seconds = round(sum(durations), 3) if durations and all(durations) else None
        exclusive = sum(statement_sources[unit] == {key} for unit in statements[key])
        inventory.append(dict(gate=key, npmScript=gate['script'], registeredFixtures=sorted(registered[key]),
            passingRuns=len(durations), seconds=seconds, distinctStatements=len(statements[key]),
            exclusiveStatements=exclusive, contractPairs=len(pairs[key]), functionalUseCells=len(use_cells[key]),
            criticality=dict(sorted(Counter(rows[cid]['criticality'] for cid in use_cells[key]).items())),
            exclusiveStatementsPerSecond=round(exclusive/seconds, 3) if seconds else None))
    return sorted(inventory, key=lambda row: (-(row['exclusiveStatementsPerSecond'] or 0),
                                               -row['contractPairs'], row['gate']))


def bind(repo, ledger_path, parser, report, report_sha256, capture_root, out):
    from cohort_packet import external, publish_packet
    from runtime_statement_evidence import COLLECTOR, SCHEMA, mapped, regular, verify_receipts
    from review_pack_measurement import measure_review_scopes
    from scorecard import exact_ledger
    repo=repo.resolve()
    ledger,entries,ledger_digest=exact_ledger(repo,'HEAD',ledger_path)
    require(not git(repo,'status','--porcelain'),'Qualification binding requires a clean source checkout')
    exact=regular(entries)
    cells={row['path']:row for row in ledger['records'] if row['state']=='active'}
    policies=catalog(repo,ledger['commit'])
    gates,captures,_,_=gate_results(repo,ledger,(report,report_sha256),fixture_logs=(policies,{}))
    require(captures and captures.keys()<=policies.keys(),'No registered qualification captures')
    root=capture_root.resolve(strict=True)
    output=external(out,repo)
    total,artifacts=0,{}
    for name,(gate,digest) in sorted(captures.items()):
        policy=policies[name]
        require(gate==policy['gate'] and policy['marker'] in gates[gate] and policy.get('collector'),
                'Qualification capture did not pass its registered fixture')
        source_path=root/gate/f'{name}.json'
        raw=read_bounded(source_path)
        environment,source_rows=capture_rows(raw,name,policy,digest)
        paths=set(policy['sources'])
        namespace=dict(scopes=[dict(id=cells[path]['id'],basis=True) for path in sorted(paths)])
        measured=measure_review_scopes(repo,entries,ledger,namespace,parser)
        rows=[]
        for path in sorted(paths):
            source=git(repo,'cat-file','blob',exact[path].oid)
            events=replay_events(source_rows[path],source,policy['collector'])
            cid=cells[path]['id']
            measurement=measured[cid]['measurement']
            observed=mapped(measurement,events)
            rows.append(dict(id=cid,path=path,revision=exact[path].oid,sourceSha256=sha(source),events=events,
                             measurementSha256=sha(canonical(measurement)),observed=observed))
            total+=len(observed)
        dependencies=registered_dependencies(policy,exact)|{COLLECTOR}
        doc=canonical(dict(schema=SCHEMA,status='PASS',commit=ledger['commit'],tree=ledger['tree'],ledgerSha256=ledger_digest,
            fixture='qualification:'+name,environment=environment,dependencies={path:exact[path].oid for path in dependencies},
            qualificationCaptureSha256=digest,qualificationReportSha256=report_sha256,qualificationCaptureUtf8=raw.decode('utf-8'),cells=rows,
            limitation='Exact execution coordinates witnessed in the named fixture. Unobserved sites remain unresolved.'))
        verify_receipts(repo,entries,ledger,ledger_digest,measured,[(sha(doc),doc)])
        artifacts[f'{name}.json']=doc
    publish_packet(output,artifacts)
    print('DEX_QUALIFICATION_BOUND',len(captures),total)


SENSITIVITY_TEST = 'BulkAssessmentTest.test_file_use_candidate_never_represents_execution_or_displaces_producer'
SENSITIVITY_SUBJECT = 'separate-obligations-from-sightings'
SENSITIVITY_SOURCE = 'tools/dex/bulk_assessment.py'
SENSITIVITY_TEST_PATH = 'tools/dex/test_bulk_assessment.py'
SENSITIVITY_METHOD = 'tools/dex/bulk_methods.py'
SENSITIVITY_SUBJECT_CONTRACT = {
    'path':SENSITIVITY_TEST_PATH,
    'contract':'Reject collapsing two written source-use candidate sightings associated with one obligation.',
}
SENSITIVITY_ARTIFACT = 'test-sensitivity-report.json'
SENSITIVITY_PIN = 'testSensitivityReportSha256'


def condition_producer_fixtures(source, path, kind, proposed, release):
    claims=proposed.get('fixtureClaims',{})
    findings=proposed.get('observations') or {}
    require(isinstance(findings,dict) and all(isinstance(unit,str) and isinstance(row,dict) for unit,row in findings.items()),
            'Fixture observations must be an object of named findings')
    reserved={unit for unit in findings if unit.startswith('current-fixture-')}
    subjects=proposed.get('subjects',{})
    repo=source.arguments[0]
    policies={}
    if kind in ('test-vitality','outdated-code') and subjects and CATALOG in source.exact:
        if not hasattr(source,'_producer_fixture_policies'):
            source._producer_fixture_policies=catalog(repo,source.ledger['commit'])
        policies=source._producer_fixture_policies
        entries={policy['entry'] for policy in policies.values() if path in policy['sources']}
        reserved.update(unit for unit,subject in subjects.items() if unit in findings and subject['path'] in entries)
    require(isinstance(claims,dict) and claims.keys()<=reserved
            and all(isinstance(name,str) for name in claims.values()) and len(set(claims.values()))==len(claims)
            and (not claims or kind in ('test-vitality','outdated-code')),
            'Fixture claims must bind their reserved producer units')
    if not reserved:
        return proposed,set()
    dependencies=set()
    findings=dict(findings)
    for unit in sorted(reserved):
        outcome=findings[unit].get('result')
        if outcome=='FAIL':
            findings[unit]=dict(result='UNKNOWN',reason='This fixture contract verifies fresh success markers, not adverse test evidence.')
            continue
        if outcome!='PASS':
            continue
        if not release or unit not in claims:
            findings[unit]=dict(result='UNKNOWN',reason='No bundled exact native fixture evidence supports this observation.')
            continue
        source.verify_policy(ADAPTER)
        if getattr(source,'_producer_fixture_report',None) is None or source._producer_fixture_report[0]!=release:
            source._producer_fixture_report=(release,parse_report(repo,source.ledger,release,release_only=True)[0])
        _,gates=source._producer_fixture_report
        fixture=claims[unit]
        policy=policies.get(fixture)
        require(policy and path in policy['sources'] and proposed.get('subjects',{}).get(unit)=={
            'path':policy['entry'],'contract':f'Verify the registered {fixture} contract is exercised.'},
            'Native fixture does not bind the declared producer subject')
        inputs=registered_dependencies(policy,source.exact)
        require(inputs<=source.exact.keys(),'Native fixture evidence dependencies are missing')
        if policy['marker'] not in gates.get(policy['gate'],set()):
            findings[unit]=dict(result='UNKNOWN',reason='The bundled native run has no fresh result for this registered fixture.')
            continue
        dependencies.update(inputs)
        findings[unit]=dict(result='PASS',reason=f"Bundled native gate {policy['gate']} emitted the registered marker for {fixture}.")
    return dict(proposed,observations=findings),dependencies


def condition_producer_sensitivity(path, kind, proposed, digest):
    if (path,kind)!=(SENSITIVITY_SOURCE,'test-vitality'):
        return proposed,False
    findings=proposed['observations']
    if findings.get(SENSITIVITY_SUBJECT,{}).get('result')!='PASS':
        return proposed,False
    if digest is None:
        finding=dict(result='UNKNOWN',reason='The original controlled test sensitivity report is not attached.')
        return dict(proposed,observations={**findings,SENSITIVITY_SUBJECT:finding}),False
    return proposed,True


def verify_cohort_sensitivity(repo, packet, scope, plan, raw):
    pin=plan.get(SENSITIVITY_PIN)
    require((pin is None and raw is None) or
            (isinstance(pin,str) and HEX.fullmatch(pin) and isinstance(raw,bytes) and sha(raw)==pin),
            'Cohort Test Vitality report is missing or differs from its structured pin')
    if raw is not None:
        packet[SENSITIVITY_PIN]=pin
        result=verify_producer_sensitivity(repo,packet,scope,packet['commit'],report_bytes=raw)
        require(result and result['state']=='VERIFIED_RECORDED_OBSERVATION',
                'Test Vitality report does not establish a recorded observation for this cohort')


def sensitivity_applicability(original, target, ledger_pin, inputs, changed, history):
    """Report bounded applicability, not evidence execution or independent authority."""
    missing,events=[],[]
    if history is not None:
        require((history['baseLedgerSha256'],history['targetCommit'])==(ledger_pin,target),
                'Lifecycle replay does not bind the sensitivity comparison')
        before,after=history['bindings'],history['targetBindings']
        missing=sorted(path for path in inputs if path not in before or before[path]!=after.get(path))
        events=[dict(event,dependency=path) for path in sorted(inputs)
                for event in history['events'].get(before.get(path),())]
    state=('STALE_DEPENDENCY_BINDING' if changed else 'ORIGINAL_ONLY' if original==target else
           'HISTORY_NOT_SUPPLIED' if history is None else
           'DEPENDENCY_IDENTITY_NOT_CONTINUOUS' if missing else 'BOUND_DEPENDENCY_EVENTS_REQUIRE_REVIEW' if events else
           'UNCHANGED_BOUND_PREMISES')
    return dict(state=state,unmatchedDependencyIdentities=missing,verifiedDependencyEvents=events,
                targetLedgerSha256=history['targetLedgerSha256'] if history else None,wholeAssessmentCarried=False)


def verify_producer_sensitivity(repo, packet, scope, target, binding=None, *, report_bytes=None, lifecycle=None):
    """Verify the one maintained bulk-counting control without executing the report or a test."""
    import re
    from advisory_source import written_python_function, written_unittest_assertion
    from runtime_statement_evidence import fixture_files
    from snapshot import snapshot

    cell = next((item for item in packet['cells'] if item['path']==SENSITIVITY_SOURCE),None)
    clause = cell and cell['clauses']['test-vitality']
    witness = clause and clause['observations'].get(SENSITIVITY_SUBJECT)
    if witness is None or not witness:
        require(binding is None and report_bytes is None,'Sensitivity report has no matching producer observation')
        return None
    ref = re.search(r'\bBound proof SHA-256 ([0-9a-f]{64})\.',witness.get('reason',''))
    structured=packet.get(SENSITIVITY_PIN)
    expected_pin=structured if structured is not None else ref[1] if ref else None
    if binding is None and report_bytes is None:
        return dict(unit=SENSITIVITY_SUBJECT,state='UNRESOLVED_MISSING_REPORT',currentQualificationCarried=False)
    if report_bytes is None:
        path,pin=binding
        raw=read_bounded(Path(path).absolute())
    else:
        pin,raw=structured,report_bytes
    require(pin is not None and pin==expected_pin and sha(raw)==pin,'Sensitivity report differs from the pinned producer observation')
    require(clause.get('subjects',{}).get(SENSITIVITY_SUBJECT)==SENSITIVITY_SUBJECT_CONTRACT,
            'Sensitivity report does not cover the declared assessment subject')
    report=json.loads(raw,object_pairs_hook=unique_fields)
    require(report.get('schema')=='eveos.dex.bounded-test-sensitivity-observation.v1'
            and report.get('test')==SENSITIVITY_TEST and witness.get('result')=='PASS'
            and (report.get('commit'),report.get('tree'))==(packet['commit'],packet['tree']),
            'Sensitivity observation or source snapshot differs')
    commit,tree,entries=snapshot(repo,packet['commit'])
    require((commit,tree)==(packet['commit'],packet['tree']),'Sensitivity snapshot differs from Git')
    original={e.path:dict(mode=e.mode,oid=e.oid) for e in entries}
    owners=(SENSITIVITY_SOURCE,SENSITIVITY_TEST_PATH,SENSITIVITY_METHOD)
    expected={name:original[name] for name in sorted(fixture_files('dex-native',original))}
    require(report['objects']=={name:original[name] for name in owners}
            and report['dependencies']==expected and report['dependenciesSha256']==sha(canonical(expected)),
            'Sensitivity control dependencies differ from exact Git objects')
    row=next((item for item in scope['scopes'] if (item['id'],item['kind'])==(cell['id'],'test-vitality')),None)
    require(row is not None and (structured is None or row.get(SENSITIVITY_PIN)==pin)
            and SENSITIVITY_SUBJECT in row['units']
            and all(row['dependencies'].get(name)==original[name] for name in owners),
            'Sensitivity control differs from its exact Test Vitality scope')
    require(all(isinstance(report['environment'].get(key),str) and report['environment'][key].strip()
                for key in ('python','platform','sqlite')),'Missing reported sensitivity environment')

    control=report['control']
    source=git(repo,'cat-file','blob',original[SENSITIVITY_SOURCE]['oid']).decode().replace('\r\n','\n')
    function=written_python_function(source,'method_coverage')
    require(function is not None,'Sensitivity source function is unavailable')
    old="stats['candidateSightings']+=count*cells"
    new="stats['candidateSightings']+=cells"
    require(control['path']==SENSITIVITY_SOURCE and control['changeFrom']==old and control['changeTo']==new
            and function.count(old)==1 and sha(function.encode())==control['originalFunctionSha256']
            and sha(function.replace(old,new).encode())==control['changedFunctionSha256'],
            'Sensitivity change differs from the recorded one-line control')
    probes=report['probes']
    failure=probes.get('collapse-repeated-sightings',{})
    test=git(repo,'cat-file','blob',original[SENSITIVITY_TEST_PATH]['oid']).decode()
    line=failure.get('line')
    require(set(probes)=={'healthy','collapse-repeated-sightings'} and probes['healthy']=={'result':'PASS'}
            and failure.get('result')=='EXACT_ASSERTION_FAILURE'
            and written_unittest_assertion(test,SENSITIVITY_TEST,line,failure.get('assertion'))
            and "['candidate:source-bound-file-use']" in failure['assertion']
            and "'candidateSightings': 1" in failure.get('failure','')
            and "'candidateSightings': 2" in failure['failure'],
            'Sensitivity result does not identify the maintained counting assertion')
    if target==commit:
        head,current=commit,original
    else:
        head,_,entries=snapshot(repo,target)
        current={e.path:dict(mode=e.mode,oid=e.oid) for e in entries}
    changed=sorted({name for name,before in {**row['dependencies'],**expected}.items() if current.get(name)!=before}
                   | (fixture_files('dex-native',current)^expected.keys()))
    return dict(unit=SENSITIVITY_SUBJECT,reportSha256=pin,originalCommit=commit,targetCommit=head,
                state='VERIFIED_HISTORICAL_ONLY_CHANGED_INPUTS' if changed else 'VERIFIED_RECORDED_OBSERVATION',
                changedDependencies=changed,assertionLine=line,environment=report['environment'],
                boundedApplicability=sensitivity_applicability(commit,head,packet.get('ledgerSha256'),
                    expected.keys()|row['dependencies'].keys(),changed,lifecycle),
                recordedSensitivity='DETECTED',currentQualificationCarried=False,executedDuringVerification=False)
