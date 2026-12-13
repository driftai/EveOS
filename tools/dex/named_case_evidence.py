"""Join exact written test identities to independently bounded named execution."""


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


def test_vitality_prerequisites(observations, cases=()):
    """Project only bounded producer evidence; never use another case as substitute proof."""
    passed={unit for unit,row in observations.items() if row['result']=='PASS'}
    written=any(unit.startswith('fixture-written-') or
                (unit.startswith('written-target-') and unit.rsplit('-',1)[-1].isdigit())
                for unit in passed)
    joined=any(unit.startswith('fixture-reported-pass-') for unit in passed)
    if written:
        # Some cases can be joined while others on the same cell still lack a
        # registered route or exact input/receipt binding. Neither subsumes the other.
        result=set()
        if joined:
            result.add('test-vitality-independent-effect-and-exact-case-review')
        if not joined or any(case['namedExecution']!='MATCHED_EXACT_NAMED_RECEIPT' for case in cases):
            result.add('test-vitality-bind-exact-named-execution-or-establish-route')
        return result
    if any(unit.startswith('current-fixture-') or unit in
           ('direct-fixture-results','native-qualification-contract') for unit in passed):
        return {'test-vitality-bind-written-predicate-to-recorded-outcome'}
    return {'test-vitality-establish-exact-written-target'}


def summarize_proof_gaps(receipts):
    from collections import Counter

    proof=sorted((row for receipt in receipts for row in receipt.pop('testProof')),key=lambda row:row['cell'])
    proof_counts=Counter(case['namedExecution'] for row in proof for case in row['cases'])
    proof_sample=[dict(row,cases=row['cases'][:8],omittedCases=max(0,len(row['cases'])-8)) for row in proof[:12]]
    return dict(scope='SELECTED_PRODUCER_BOUNDED_TEST_CASES_ONLY',
                        countsByNamedExecution=proof_counts,cells=proof_sample,omittedCells=max(0,len(proof)-12),
                        fixtureOutcomeCarried=False, independentSensitivityCarried=False, operationAuthorityGranted=False)
