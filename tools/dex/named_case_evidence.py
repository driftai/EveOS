"""Join exact written test identities to independently bounded named execution."""


def fixture_case_execution_subjects(path, source, view, written, observation, *, linked_cases=None):
    """Join bounded written claims to same-snapshot case outcomes, not protection."""
    from cell_review import HEX, sha
    from cohort_populations import PopulationEvaluatorUnavailable
    from snapshot import git
    from unittest_observations import GUARDRAIL_TEST_SUITES, named_fixture_engineering_gates
    if not hasattr(source,'ledger'):
        return {},()
    by_entry={entry:set(cases) for entry,cases in (linked_cases or {}).items()}
    catalog,test='tools/fixtures/catalog.json','tools/fixtures/test_catalog.py'
    if path==catalog:
        by_entry.setdefault(test,set()).update(
            unit.rsplit('-',1)[-1] for unit in written if unit.startswith('fixture-written-'))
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
            subjects.setdefault('fixture-reported-pass-'+case,(entry,
                f'Check whether the same-source guardrails receipt reports {case} passed.',
                observation('PASS',f'Reported passing name in qualification {report}, sealed log {log}. '
                            'Named execution is not assertion sensitivity or an observed fixture outcome.')))
    return subjects,tuple(sorted(dependencies|set(policy)|{joiner})) if subjects else ()
