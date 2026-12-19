"""Ordinary read-only Test Vitality projection; named evidence stays with its existing owner."""
def reported_python_capture(links, entries, limit):
    """Project scorecard-reported captures, not authenticated receipts or per-call traces."""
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
    return dict(scope='REPORTED_CAPTURE_WRITTEN_RELATIONSHIP_ONLY',total=len(rows),cases=rows[:limit],
                omitted=omitted+max(0,len(rows)-limit),
                causalityEstablished=False,wholeClauseCarried=False) if rows else None


def advisory_boot_declaration(view, row, entries):
    """Separate the shared version audit from a test of boot behavior."""
    from cell_review import HEX
    from manifest_observations import BOUND_AUDITS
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
        from current_asset_audit import matches_current_asset_binding
        if (inputs not in BOUND_AUDITS and not matches_current_asset_binding(audit)) or any(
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


def advisory_test_vitality(view, row, entries, limit, *, retained=None):
    """Explain the next proof using exact Git, not an assessment or authority record."""
    from collections import Counter
    from named_case_evidence import test_vitality_inputs
    from types import SimpleNamespace
    from cohort_populations import PopulationEvaluatorUnavailable, require_evaluator

    path=row['path']
    boot=path.startswith('js/config/manifest/') and path.endswith('.js')
    from named_unittest_evidence import CONFIG_VITALITY_ROUTES
    if not boot and not path.endswith(('.py','.md')) and path not in CONFIG_VITALITY_ROUTES and path!='tools/fixtures/catalog.json':
        return None
    scope=dict(scope='BOUNDED_TEST_VITALITY_ADVISORY_ONLY',authorityGranted=False,wholeClauseCarried=False)
    entry=entries.get(path)
    if entry is None or (entry.oid,entry.mode)!=(row['revision'],row.get('mode')):
        return dict(scope,state='EXACT_TARGET_UNAVAILABLE')
    if boot:
        boot_proof=advisory_boot_declaration(view,row,entries)
        return dict(scope,bootDeclaration=boot_proof) if boot_proof else None
    if path.endswith('.md'):
        from advisory_search import advisory_path_presence
        checks=advisory_path_presence(row,entries,limit,view=view)
        return dict(scope,**checks) if checks else None
    from named_unittest_evidence import named_test_entry_execution
    entry_execution=named_test_entry_execution(view,entry,retained=retained)
    entry_proof={'namedEntryExecution':entry_execution} if entry_execution else {}
    from governed_subjects import TEST_PATH, CASE, CASE_BLOB, effect_binding
    if path==TEST_PATH:
        effect=effect_binding({p:dict(mode=e.mode,oid=e.oid) for p,e in entries.items()},row['id'])
        case=dict(entry=path,case=CASE,namedExecution='NO_BOUND_NAMED_RECEIPT')
        if effect['dependencies'].get(TEST_PATH,{}).get('oid')==CASE_BLOB:
            from named_unittest_evidence import project_advisory_case_receipts
            project_advisory_case_receipts(view,entries,[case],retained=retained)
        entry_proof['governedEffects']=[dict(effect,namedCase=case)]
    captured=reported_python_capture(row.get('advisory',{}).get('pythonTestLinks'),entries,64)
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
        return dict(scope,state='EXACT_EVALUATOR_UNAVAILABLE',**entry_proof,
                    **({'reportedPythonCapture':captured} if captured else {}))
    if cases:
        from named_unittest_evidence import project_advisory_case_receipts
        project_advisory_case_receipts(view,entries,cases,retained=retained)
    if captured:
        from pathlib import PurePosixPath
        observed={(case['entry'],case['case']) for case in captured['cases']}
        # A scorecard may point to a retained capture, never authenticate it.
        # Do not replace an exact receipt match with a weaker projection.
        for case in cases:
            entry=case['entry']
            exact_name=PurePosixPath(entry).stem+'.'+case['case']
            if (case['namedExecution'] in ('NO_BOUND_NAMED_RECEIPT','NAMED_ROUTE_UNESTABLISHED')
                    and (entry,exact_name) in observed):
                case.update(namedExecution='REPORTED_PYTHON_CAPTURE_MATCH',
                            nextProof='CONFIRM_RETAINED_PYTHON_CAPTURE')
        captured['omitted']+=max(0,len(captured['cases'])-limit)
        captured['cases']=captured['cases'][:limit]
    counts=Counter(item['namedExecution'] for item in cases)
    native=bool(row.get('advisory',{}).get('nativeContracts'))
    if cases or captured:
        next_proof=None
    elif entry_execution:
        next_proof=entry_execution['nextProof']
    elif native:
        next_proof='BIND_WRITTEN_PREDICATE_TO_RECORDED_OUTCOME'
    else:
        next_proof='ESTABLISH_EXACT_WRITTEN_TARGET'
    return dict(scope,countsByNamedExecution=counts,**entry_proof,
                cases=cases[:limit],omittedCases=max(0,len(cases)-limit),nextProof=next_proof,
                writtenProjectionBounded='written-target-projection-bounds' in subjects,
                nativeContractObservationPresent=native,
                **({'reportedPythonCapture':captured} if captured else {}))
