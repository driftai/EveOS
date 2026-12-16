"""Bounded exact-subject controls through the native comparison and cohort owners."""
from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from clause_evidence import measurement_coverage_comparison
from governed_subjects import (CASE, CASE_BLOB, EFFECT_INPUTS, EFFECT_UNIT, METHODS, POLICY, TEST_PATH,
                               effect_binding, effect_contract, effect_continuity, native_effect, producer_effect)

CELL='2370b082-6eec-5514-8b57-3919bc287adc'

def exact_objects():
    objects={path:dict(mode='100644',oid=f'{i+1:040x}') for i,path in enumerate(EFFECT_INPUTS)}
    objects[TEST_PATH]['oid']=CASE_BLOB
    return objects


def view(row=None, *, instrument='fixture'):
    return SimpleNamespace(rows={} if row is None else {CELL:row},summary={'advisory':{'instrument':instrument}})


def fixture_row(*names, method=METHODS[0]):
    rows=[]
    for name in names:
        if method==METHODS[0]:
            rows.append(dict(fixture=name,inputSha256='a'*64,receiptSha256='b'*64,
                             closure={'paths':['owner.py']},observations={'expected':True}))
        else:
            rows.append(dict(fixture=name,dependenciesSha256='a'*64,revision='1'*40,
                             evidenceKind='VALIDATED_FIXTURE_CONTRACT',gate='dex-contracts',entry='test_owner.py',
                             marker='passed',scope='bounded fixture',qualificationReports=[{'reportSha256':'b'*64}]))
    row=dict(id=CELL,path=TEST_PATH,revision='1'*40,mode='100644',
        advisory={'populations':{method:{'beneficial':len(rows)}}},clauses={'test-vitality':{}})
    if method==METHODS[0]: row['clauses']['test-vitality']['producerFixtureObservations']=rows
    else: row['advisory']['nativeContracts']=rows
    return row


class GovernedSubjectTests(TestCase):
    def comparison(self,old,new,method=METHODS[0]):
        result=measurement_coverage_comparison(view(old),view(new))
        self.assertFalse(result['wholeHealthImprovementEstablished'])
        exact=result['governedSubjectContinuity'][method]
        self.assertFalse(exact['qualificationCarried']); self.assertFalse(exact['decisionCarried'])
        self.assertFalse(exact['subjectContinuityEstablished'])
        return result,exact

    def test_same_cell_equal_count_replacement_is_not_continuity(self):
        for method in METHODS:
            with self.subTest(method=method):
                old,new=fixture_row('original',method=method),fixture_row('replacement',method=method)
                result,exact=self.comparison(old,new,method)
                self.assertEqual(exact['state'],'SUBJECTS_CHANGED')
                change,=result['differences']
                self.assertEqual(change['prior'],change['current'])
                self.assertEqual(change['interpretation'],'RECORDED_SUBJECTS_CHANGED')
                self.assertEqual({x['state'] for x in exact['examples']},{'ADDED_SUBJECT','REMOVED_SUBJECT'})
                restored,exact=self.comparison(old,deepcopy(old),method)
                self.assertEqual(exact['state'],'SAME_RECORDED_BINDINGS'); self.assertEqual(restored['differences'],[])

    def test_reordered_members_are_not_substitution(self):
        _,exact=self.comparison(fixture_row('a','b'),fixture_row('b','a'))
        self.assertEqual(exact['state'],'SAME_RECORDED_BINDINGS')
        self.assertEqual(exact['counts']['SAME_RECORDED_BINDING'],2)

    def test_same_name_changed_inputs_and_effect_are_detected(self):
        old=fixture_row('fixture')
        for key,value in [('inputSha256','c'*64),('observations',{'expected':False}),('closure',{'paths':['different.py']})]:
            new=deepcopy(old); new['clauses']['test-vitality']['producerFixtureObservations'][0][key]=value
            result,exact=self.comparison(old,new)
            self.assertEqual(exact['state'],'SUBJECTS_CHANGED')
            self.assertEqual(exact['examples'][0]['state'],'CHANGED_SUBJECT_BINDING')
            self.assertEqual(result['differences'][0]['interpretation'],'RECORDED_SUBJECTS_CHANGED')

    def test_native_contract_gate_marker_and_dependency_changes(self):
        method=METHODS[1]; old=fixture_row('fixture',method=method)
        for key,value in [('dependenciesSha256','c'*64),('marker','different'),('scope','different contract')]:
            new=deepcopy(old); new['advisory']['nativeContracts'][0][key]=value
            _,exact=self.comparison(old,new,method)
            self.assertEqual(exact['state'],'SUBJECTS_CHANGED')

    def test_receipt_change_is_not_subject_replacement(self):
        old=fixture_row('fixture'); new=deepcopy(old)
        new['clauses']['test-vitality']['producerFixtureObservations'][0]['receiptSha256']='c'*64
        result,exact=self.comparison(old,new)
        self.assertEqual(exact['state'],'EVIDENCE_CHANGED'); self.assertEqual(result['differences'],[])

    def test_legacy_count_duplicate_or_missing_input_never_proves_exact_population(self):
        old=fixture_row('a','b')
        for variant in ('legacy','duplicate','missing','count'):
            new=deepcopy(old); rows=new['clauses']['test-vitality']['producerFixtureObservations']
            if variant=='legacy': rows.clear()
            if variant=='duplicate': rows[1]['fixture']='a'
            if variant=='missing': rows[1].pop('inputSha256')
            if variant=='count': new['advisory']['populations'][METHODS[0]]['beneficial']=1
            _,exact=self.comparison(old,new)
            self.assertEqual(exact['state'],'UNVERIFIED_SUBJECT_POPULATION')
        _,exact=self.comparison(old,deepcopy(old)); self.assertEqual(exact['state'],'SAME_RECORDED_BINDINGS')

    def test_bound_original_case_remains_unknown_without_effect_proof(self):
        exact=exact_objects(); result=effect_binding(exact)
        self.assertEqual(result['case'],CASE); self.assertEqual(result['writtenBinding'],'BOUND_EXACT_WRITTEN_CASE')
        self.assertEqual(result['result'],'UNKNOWN'); self.assertEqual(result['sensitivity'],'NOT_ESTABLISHED')
        self.assertEqual(set(result['dependencies']),set(EFFECT_INPUTS))
        self.assertFalse(result['wholeClauseCarried'])
        for path in (TEST_PATH,'tools/dex/advisory_health.py'):
            altered=deepcopy(exact); altered[path]['oid']='f'*40
            self.assertNotEqual(effect_binding(altered)['bindingSha256'],result['bindingSha256'])
            self.assertEqual(effect_binding(altered)['result'],'UNKNOWN')
        missing=deepcopy(exact); del missing['tools/dex/advisory_health.py']
        self.assertEqual(effect_binding(missing)['writtenBinding'],'UNRESOLVED_WRITTEN_BINDING')
        self.assertEqual(effect_binding(missing)['absentPaths'],['tools/dex/advisory_health.py'])
        self.assertEqual(effect_binding(exact),result)

    def test_native_binding_refuses_same_count_substitution_and_forged_target(self):
        exact=exact_objects(); result=effect_binding(exact,CELL); subjects={EFFECT_UNIT:effect_contract(result)}
        verified=[]
        measured,observed,inputs=native_effect(TEST_PATH,'test-vitality',subjects,exact,verified.append,cell=CELL)
        self.assertEqual(verified,[POLICY]); self.assertEqual(set(inputs),set(EFFECT_INPUTS))
        self.assertEqual(observed[EFFECT_UNIT]['result'],'UNKNOWN'); self.assertEqual(measured[EFFECT_UNIT]['governedEffect'],result)
        wrong=deepcopy(subjects); wrong[EFFECT_UNIT]['contract']+=' swapped'
        for candidate,target in ((wrong,TEST_PATH),(subjects,'other.py'),({},TEST_PATH)):
            with self.assertRaisesRegex(ValueError,'Governed effect'):
                native_effect(target,'test-vitality',candidate,exact,verified.append,cell=CELL)
        changed=deepcopy(exact); changed['tools/dex/clause_evidence.py']['oid']='e'*40
        with self.assertRaisesRegex(ValueError,'Governed effect'):
            native_effect(TEST_PATH,'test-vitality',subjects,changed,verified.append,cell=CELL)
        with self.assertRaisesRegex(ValueError,'Governed effect'):
            native_effect(TEST_PATH,'test-vitality',subjects,exact,verified.append,cell='different-cell')
        self.assertEqual(native_effect(TEST_PATH,'test-vitality',subjects,exact,verified.append,cell=CELL)[1],observed)

    def test_native_population_owns_effect_and_rejects_producer_pass(self):
        from cohort_populations import Populations, SEMANTIC
        from cohort_packet import bind_population
        from producer_methods import proposed
        exact=exact_objects(); source=SimpleNamespace(exact=exact,verify_policy=lambda _:None)
        row=dict(id=CELL,path=TEST_PATH,revision=CASE_BLOB)
        subjects,inputs=producer_effect(row,source,lambda result,reason:dict(result=result,reason=reason))
        plan=proposed(TEST_PATH,'test-vitality',*inputs,subjects=subjects)
        self.assertNotIn(EFFECT_UNIT,plan['observations'])
        self.assertEqual(plan['method'],SEMANTIC)
        owner=Populations.__new__(Populations); owner.exact=exact; owner.repo=None
        with patch('cohort_populations.require_evaluator'):
            population=owner.build(TEST_PATH,CELL,'test-vitality',plan,('whole-clause',))
            self.assertIn(EFFECT_UNIT,population['nativeOnly'])
            self.assertEqual(bind_population(plan,population)['observations'][EFFECT_UNIT]['result'],'UNKNOWN')
            bad=deepcopy(plan); bad['observations'][EFFECT_UNIT]=dict(result='PASS',reason='named pass only')
            with self.assertRaisesRegex(ValueError,'exact native evaluator'):
                bind_population(bad,population)
            bad=deepcopy(plan); bad['subjects'][EFFECT_UNIT]['contract']+=' changed'
            with self.assertRaisesRegex(ValueError,'Governed effect'):
                owner.build(TEST_PATH,CELL,'test-vitality',bad,('whole-clause',))
            del exact['tools/dex/advisory_health.py']
            subjects,inputs=producer_effect(row,source,lambda result,reason:dict(result=result,reason=reason))
            missing=owner.build(TEST_PATH,CELL,'test-vitality',proposed(TEST_PATH,'test-vitality',*inputs,subjects=subjects),('whole-clause',))
            self.assertEqual(missing['absentPaths'],['tools/dex/advisory_health.py'])
            self.assertEqual(missing['observations'][EFFECT_UNIT]['result'],'UNKNOWN')

    def test_verified_same_byte_presence_requires_reassessment(self):
        rows={path:dict(path=path,revision=obj['oid'],mode=obj['mode']) for path,obj in exact_objects().items()}
        old=SimpleNamespace(rows=rows); restored=SimpleNamespace(rows=deepcopy(rows))
        result=effect_continuity(old,restored,['tools/dex/advisory_health.py'])
        self.assertEqual(result['state'],'REASSESSMENT_REQUIRED'); self.assertEqual(result['changedDependencies'],[])
        self.assertEqual(result['result'],'UNKNOWN'); self.assertFalse(result['decisionCarried'])
        self.assertEqual(effect_continuity(old,restored)['state'],'SAME_ENDPOINT_BINDING_NOT_RENEWED')
        self.assertEqual(effect_continuity(old,restored)['result'],'UNKNOWN')


class GovernedControlIntakeTests(TestCase):
    """Real Git source reconstruction; the separate retained run owner is mocked only at its boundary."""
    def setUp(self):
        import tempfile, subprocess
        from pathlib import Path
        from governed_subjects import (CONTROL_OWNER, CONTROL_NAME, CONTROL_FROM, CONTROL_TO,
                                      CONTROL_ASSERTION, CONTROL_LINE, control_scope, digest)
        from snapshot import snapshot
        from clause_evidence import canonical, sha
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve(); self.repo=self.root/'repo'; self.repo.mkdir()
        self.evidence=self.root/'evidence'; self.evidence.mkdir()
        def git(*args): return subprocess.check_output(['git','-C',str(self.repo),*args])
        self.git=git
        git('init','-q'); git('config','user.email','fixture@example.invalid'); git('config','user.name','Fixture'); git('config','core.autocrlf','false')
        source=Path(__file__).resolve().parents[2]
        for name in EFFECT_INPUTS:
            p=self.repo/name; p.parent.mkdir(parents=True,exist_ok=True)
            p.write_bytes(subprocess.check_output(['git','-C',str(source),'cat-file','blob',CASE_BLOB]) if name==TEST_PATH else
                          subprocess.check_output(['git','-C',str(source),'show','HEAD:'+name])
                          if name==CONTROL_OWNER else b'# synthetic dependency\n')
        git('add','.'); git('commit','-qm','Exact authored test and synthetic dependency fixture')
        commit,tree,entries=snapshot(self.repo)
        self.exact={e.path:dict(mode=e.mode,oid=e.oid) for e in entries}
        self.effect=effect_binding(self.exact,CELL)
        self.row=dict(id=CELL,path=TEST_PATH,revision=CASE_BLOB,mode='100644')
        self.view=SimpleNamespace(repo=self.repo,commit=commit,tree=tree,summary={'ledgerSha256':'a'*64},scorecard_sha256='b'*64)
        self.scope=control_scope(self.view,self.row,self.effect)
        owner=(self.repo/CONTROL_OWNER).read_bytes(); test=(self.repo/TEST_PATH).read_bytes()
        self.assertEqual(owner.count(CONTROL_FROM),1)
        mutated=owner.replace(CONTROL_FROM,CONTROL_TO,1)
        title=CASE.split('.')[-1]+' ('+CONTROL_NAME+')'
        tail='\n'+'-'*70+'\nRan 1 test in 0.001s\n\n'
        healthy=(title+' ... ok\n'+tail+'OK\n').encode()
        failure=(title+' ... FAIL\n\n'+'='*70+'\nFAIL: '+title+'\n'+'-'*70+
                 '\nTraceback (most recent call last):\n  File "/fixture/tools/dex/test_clause_evidence.py", line 64, in '+CASE.split('.')[-1]+
                 '\n    '+CONTROL_ASSERTION+"\nAssertionError: 'after' != 'before'\n- after\n+ before\n\n"+tail+'FAILED (failures=1)\n').encode()
        self.logs={'healthy':healthy,'wrong-cell':failure,'restored':healthy}
        self.control=dict(candidate=commit,cell=CELL,maintainedCase=CONTROL_NAME,testSourceGitBlob=CASE_BLOB,
            testSourceSha256=sha(test),exactIntendedAssertionLine=CONTROL_LINE,faultNaturallyObserved=False,
            independentDecision=False,wholeDenominatorEstablished=False,runs={name:dict(
                status='DETECTED_BY_EXACT_ASSERTION' if name=='wrong-cell' else 'PASS',logSha256=sha(raw),
                ownerSha256=sha(mutated if name=='wrong-cell' else owner)) for name,raw in self.logs.items()})
        self.report=self.repo/'report.json'; self.report.write_bytes(b'{"syntheticNamedRun":true}')
        self.report_pin=sha(self.report.read_bytes())
        self.retained=dict(reportSha256=self.report_pin,commit=commit,tree=tree,scope='RECORDED_AFFECTED_ENGINEERING_GATE_ONLY',
            recordedOutcome='EXECUTED_PASS',releaseQualification=False,commandEvidence=dict(selectionAttestation='VERIFIED_AFFECTED_SELECTION',
                logicalArgv=['python','-B','-m','tools.qualification.eveos_named_unittest','discover','-s','tools/dex','-q']),
            namedDexOutcomes=dict(scope='SEALED_NAMED_DEX_OUTCOMES',artifactSha256='c'*64,testsRun=1,outcomes={CONTROL_NAME:'PASS'},
                assertionSensitivity=False,statementCoverage=False,wholeClauseCarried=False))
        self.reference=dict(schema='eveos.dex.governed-effect-control-reference.v1',scope=self.scope,scopeSha256=digest(self.scope),
            qualificationRun=dict(path='report.json',sha256=self.report_pin),artifacts={})
        self.write_artifacts()

    def write_artifacts(self):
        from clause_evidence import canonical, sha
        for name,raw in {'control':canonical(self.control),**self.logs}.items():
            path=self.evidence/(name+'.dat'); path.write_bytes(raw)
            self.reference['artifacts'][name]=dict(path=path.name,sha256=sha(raw))

    def intake(self, reference=None, retained=None, row=None):
        from clause_evidence import canonical, sha
        from governed_subjects import retained_governed_control
        path=self.evidence/'reference.json'; raw=canonical(reference if reference is not None else self.reference); path.write_bytes(raw)
        with patch('governed_subjects.verify_historical_named_run',return_value=self.retained if retained is None else retained):
            return retained_governed_control(self.view,row if row is not None else self.row,(path,sha(raw)))

    def test_recorded_control_stays_unknown_and_matches_exact_named_case(self):
        _,proof=self.intake()
        self.assertEqual(proof['recordedSensitivity'],'DETECTED')
        self.assertEqual(proof['result'],'UNKNOWN')
        self.assertEqual(proof['namedCase']['namedExecution'],'CONFIRMED_RETAINED_DEX_NAMED_PASS')
        self.assertEqual(proof['advisoryScope'],self.scope)
        for key in ('naturalFault','independentDecision','wholeClauseCarried','qualificationCarried','executedDuringVerification'):
            self.assertFalse(proof[key])
        self.assertEqual(proof['controlCommandAttestation'],'NOT_ESTABLISHED_BY_RETAINED_LOGS')

    def test_subject_scope_snapshot_and_named_case_substitution_refused(self):
        from governed_subjects import digest
        for key in ('cell','bindingSha256','tree','commit','scorecardSha256','ledgerSha256','unit'):
            ref=deepcopy(self.reference); ref['scope'][key]='wrong'; ref['scopeSha256']=digest(ref['scope'])
            with self.subTest(key=key), self.assertRaisesRegex(ValueError,'scope'):
                self.intake(reference=ref)
        wrong=deepcopy(self.retained); wrong['namedDexOutcomes']['outcomes']={'test_clause_evidence.Tests.test_wrong':'PASS'}
        with self.assertRaisesRegex(ValueError,'named case'):
            self.intake(retained=wrong)
        with self.assertRaisesRegex(ValueError,'subject'):
            self.intake(row=dict(self.row,id='other-cell'))

    def test_mutation_log_assertion_restoration_and_record_tamper_refused(self):
        original=deepcopy(self.control); original_logs=deepcopy(self.logs)
        for key,value in [('exactIntendedAssertionLine',63),('independentDecision',True),('candidate','wrong')]:
            self.control=deepcopy(original); self.control[key]=value; self.write_artifacts()
            with self.subTest(key=key), self.assertRaises(ValueError): self.intake()
        self.control=deepcopy(original); self.control['runs']['wrong-cell']['ownerSha256']='f'*64; self.write_artifacts()
        with self.assertRaisesRegex(ValueError,'recorded run'): self.intake()
        self.control=deepcopy(original); self.logs['wrong-cell']=original_logs['wrong-cell'].replace(b"'after' != 'before'",b"'other' != 'before'")
        from clause_evidence import sha
        self.control['runs']['wrong-cell']['logSha256']=sha(self.logs['wrong-cell']); self.write_artifacts()
        with self.assertRaisesRegex(ValueError,'assertion differs'): self.intake()
        self.logs=deepcopy(original_logs); self.control=deepcopy(original); self.write_artifacts()
        ref=deepcopy(self.reference); del ref['artifacts']['restored']
        with self.assertRaisesRegex(ValueError,'population'): self.intake(reference=ref)
        path=self.evidence/'restored.dat'; path.write_bytes(b'tampered')
        with self.assertRaisesRegex(ValueError,'bytes differ'): self.intake()
        self.write_artifacts()
        ref=deepcopy(self.reference); ref['artifacts']['restored']=ref['artifacts']['healthy']
        with self.assertRaisesRegex(ValueError,'aliases'): self.intake(reference=ref)
        self.assertEqual(self.intake()[1]['result'],'UNKNOWN')

    def test_stale_and_same_byte_successor_reference_refused(self):
        from snapshot import snapshot
        self.git('commit','--allow-empty','-qm','New snapshot with identical bytes')
        self.view.commit,self.view.tree,_=snapshot(self.repo)
        with self.assertRaisesRegex(ValueError,'scope'): self.intake()

    def test_successor_subject_refuses_historical_control(self):
        from governed_subjects import SUCCESSOR_CASE_BLOB, control_scope, verify_control_records
        successor=deepcopy(self.effect)
        successor['dependencies'][TEST_PATH]['oid']=SUCCESSOR_CASE_BLOB
        successor['writtenBinding']='BOUND_EXACT_SUCCESSOR_WRITTEN_CASE'
        with self.assertRaisesRegex(ValueError,'subject'):
            control_scope(self.view,dict(self.row,revision=SUCCESSOR_CASE_BLOB),successor)
        with self.assertRaisesRegex(ValueError,'subject'):
            verify_control_records(self.repo,successor,self.control,self.logs)

    def test_ordinary_report_route_preserved(self):
        from governed_subjects import retained_governed_control
        with patch('named_unittest_evidence.verify_retained_named_run',return_value=self.retained) as owner:
            self.assertEqual(retained_governed_control(self.view,self.row,(self.report,self.report_pin)),(self.retained,None))
            owner.assert_called_once_with(self.view,(self.report,self.report_pin))

    def test_wrong_named_run_or_reference_pin_refused(self):
        wrong=deepcopy(self.retained); wrong['reportSha256']='d'*64
        with self.assertRaisesRegex(ValueError,'named case'): self.intake(retained=wrong)
        wrong=deepcopy(self.retained); wrong['commit']='d'*40
        with self.assertRaisesRegex(ValueError,'named case'): self.intake(retained=wrong)
        ref=deepcopy(self.reference); ref['qualificationRun']['sha256']='f'*64
        with self.assertRaisesRegex(ValueError,'bytes differ'): self.intake(reference=ref)
        ref=deepcopy(self.reference); ref['scopeSha256']='f'*64
        with self.assertRaisesRegex(ValueError,'scope'): self.intake(reference=ref)
        ref=deepcopy(self.reference); ref['artifacts']['control']['path']='../control.json'
        with self.assertRaisesRegex(ValueError,'escapes'): self.intake(reference=ref)


class HistoricalRootReceiptTests(TestCase):
    """Actual installed receipt and selector attestation, using a synthetic plan fixture.

    The plan emitter below is a tracked deterministic test input, not a patch
    of the selection verifier. No receipt-owner or root-check mocks are used.
    """
    def test_exact_historical_owner_reopened_from_different_root(self):
        import json, os, shutil, sys, tempfile
        from pathlib import Path
        from clause_evidence import canonical, sha
        from governed_subjects import verify_historical_named_run, CONTROL_NAME, HISTORICAL_EXECUTOR_ENV
        from named_unittest_evidence import ARGV, ARTIFACT, verify_retained_named_run
        from role_obligations import affected_dex_selection
        from snapshot import git, snapshot
        from cohort_packet import RELEASE_MANIFEST

        source=Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory(prefix='dex-historical-root-') as work:
            repo=Path(work).resolve(); dex=repo/'tools/dex'; dex.mkdir(parents=True)
            for path in source.glob('*.py'):
                if not path.name.startswith('test_'):
                    shutil.copyfile(path,dex/path.name)
            def write(path, data):
                target=repo/path; target.parent.mkdir(parents=True,exist_ok=True); target.write_bytes(data)
            def commit(message):
                git(repo,'add','--all'); git(repo,'commit','-qm',message)
                return snapshot(repo)[:2]
            git(repo,'init','-q'); git(repo,'config','user.name','Fixture'); git(repo,'config','user.email','fixture@example.invalid')
            git(repo,'config','core.autocrlf','false')
            write('.gitignore',b'/data/\n__pycache__/\n')
            marker=repo/'data'/'foreign-import-marker'
            module=dex/'named_unittest_evidence.py'
            module.write_bytes(module.read_bytes()+b"\nfrom pathlib import Path as _MarkerPath\n_MarkerPath(__file__).resolve().parents[2].joinpath('data/foreign-import-marker').touch()\n")
            guard_argv=['npm.cmd' if sys.platform=='win32' else 'npm','run','--silent','test:guardrails:shared']
            target='tools/dex/test_receipt_fixture.py'
            meta=dict(affectedClasses=['dex-contracts'],unclassifiedFiles=[],dexContractInputs=[target],changedFiles=[target])
            gates=[dict(label='guardrails',dependsOn=[],category='pure',resources=[],argv=guard_argv),
                   dict(label='dex-contracts',dependsOn=['guardrails'],category='pure',resources=[],argv=[sys.executable,*ARGV[1:]])]
            # The fixture plan is independently committed and invoked by the real native selector verifier.
            plan=dict(profile='affected',metadata=meta,gates=gates)
            write('tools/qualification/eveos_timed_qualification.py',
                  ('import json, sys\nplan='+repr(plan)+"\nassert sys.argv[1]=='--profile' and sys.argv[-1]=='--plan'\nplan['metadata']['comparisonBaseCommit']=sys.argv[sys.argv.index('--base')+1]\nprint(json.dumps(plan))\n").encode())
            write('tools/qualification/eveos_affected_selection.py',b'# Synthetic fixed selection fixture\n')
            write(RELEASE_MANIFEST,canonical({'gates':[dict(id='guardrails',script='test:guardrails:shared',legacyScript='test:guardrails'),dict(id='dex-contracts',script=None,legacyScript=None)]}))
            parser='a'*64
            write('tools/dex/js_measurement.py',("PARSER_SHA = '"+parser+"'\n").encode())
            base,_=commit('Synthetic installed historical owner and plan')
            write(target,b'# A changed DEX test subject\n')
            head,tree=commit('Synthetic exact receipt snapshot')
            root=repo/'data/runtime/smoke-results/timed-qualification/affected-20261215T090000000000Z'
            root.mkdir(parents=True); report=root/'report.json'
            raw=canonical(dict(schema='eveos.dex.named-unittest-outcomes.v2',logicalArgv=ARGV,testsRun=1,outcomes={CONTROL_NAME:'PASS'}))
            log=b'-'*70+b'\nRan 1 test in 0.001s\n\nOK\n'
            (root/'dex-contracts.child-reports').mkdir(); (root/'dex-contracts.child-reports'/ARTIFACT).write_bytes(raw)
            (root/'dex-contracts.log').write_bytes(log)
            material=dict(head=head,tree=tree,status=[],workingChanges={},indexSha256=sha(git(repo,'ls-files','--stage','-z')))
            selector=git(repo,'rev-parse','HEAD:tools/qualification/eveos_affected_selection.py').decode().strip()
            rows=[dict(gate=g['label'],dependencies=g['dependsOn'],category=g['category'],resources=g['resources'],
                       execution='executed',status='PASS',exitCode=0,qualificationNpmScript=None) for g in gates]
            rows[1].update(log=(root/'dex-contracts.log').relative_to(repo).as_posix(),logSha256=sha(log),
                commandEvidence=dict(logicalArgv=ARGV,verifiedParserSha256=parser),
                namedUnittestOutcomes=dict(name=ARTIFACT,bytes=len(raw),sha256=sha(raw)))
            doc=dict(schema='eveos.timed-qualification.v3',profile='affected',status='PASS',releaseEligible=False,
                qualificationScope='partial',dependencyClosureComplete=True,expectedGates=2,observedGates=2,executedChecks=2,reusedChecks=0,
                skippedChecks=[],inputSourceStable=True,inputSourceMaterial=material,inputSourceFingerprint=sha(canonical(material).rstrip(b'\n')),
                metadata=dict(meta,comparisonBaseCommit=base,dexSelectorRevision=selector),gates=rows)
            report.write_bytes(canonical(doc)); binding=(report,sha(report.read_bytes()))
            view=SimpleNamespace(repo=repo,commit=head,tree=tree)
            self.assertEqual(affected_dex_selection(repo,head,doc,dict(comparisonBaseCommit=base,logicalArgv=ARGV)),
                             'UNVERIFIED_AFFECTED_SELECTION')
            with self.assertRaisesRegex(ValueError,'no verified exact named'):
                verify_retained_named_run(view,binding)
            grant=dict(root=str(repo),commit=head,tree=tree)
            env=patch.dict(os.environ,{HISTORICAL_EXECUTOR_ENV:''}); env.start(); self.addCleanup(env.stop)
            # The receipt and a self-declared view grant cannot authorize foreign imports.
            view.executorGrant=grant
            for denied in ('', '{', json.dumps(dict(grant,root=str(repo/'data'))),
                           json.dumps(dict(grant,commit='0'*40)), json.dumps(dict(grant,tree='0'*40)),
                           json.dumps(dict(grant,extra=True))):
                os.environ[HISTORICAL_EXECUTOR_ENV]=denied
                with self.assertRaisesRegex(ValueError,'execution not authorized'):
                    verify_historical_named_run(view,binding)
                self.assertFalse(marker.exists())
            os.environ[HISTORICAL_EXECUTOR_ENV]=json.dumps(grant)
            result=verify_historical_named_run(view,binding)
            self.assertTrue(marker.exists())
            self.assertEqual(result['namedDexOutcomes']['outcomes'],{CONTROL_NAME:'PASS'})
            self.assertEqual(result['commandEvidence']['selectionAttestation'],'VERIFIED_AFFECTED_SELECTION')
            self.assertEqual((result['commit'],result['tree'],result['reportSha256']),(head,tree,binding[1]))
            for path in ('untracked.tmp',target):
                write(path,b'# Dirty\n')
                with self.assertRaisesRegex(ValueError,'clean checkout'): verify_historical_named_run(view,binding)
                if path==target: git(repo,'restore',path)
                else: (repo/path).unlink()
            for nested in (repo/'tools',repo/'data'):
                with self.assertRaisesRegex(ValueError,'execution not authorized'):
                    verify_historical_named_run(SimpleNamespace(repo=nested,commit=head,tree=tree),binding)
            # Even a separately authorized nested path is not an exact Git checkout root.
            with patch.dict(os.environ,{HISTORICAL_EXECUTOR_ENV:json.dumps(dict(grant,root=str(repo/'data')))}):
                with self.assertRaisesRegex(ValueError,'clean checkout'):
                    verify_historical_named_run(SimpleNamespace(repo=repo/'data',commit=head,tree=tree),binding)
            write(target,b'# Staged dirty source\n'); git(repo,'add',target)
            with self.assertRaisesRegex(ValueError,'clean checkout'): verify_historical_named_run(view,binding)
            git(repo,'restore','--staged','--worktree',target)
            git(repo,'commit','--allow-empty','-qm','Same tree, different revision')
            with self.assertRaisesRegex(ValueError,'clean checkout'): verify_historical_named_run(view,binding)
            git(repo,'checkout','--detach',head)
            (root/'dex-contracts.log').write_bytes(log+b'\n')
            with self.assertRaisesRegex(ValueError,'verification failed'): verify_historical_named_run(view,binding)
            (root/'dex-contracts.log').write_bytes(log)
            artifact=root/'dex-contracts.child-reports'/ARTIFACT; artifact.unlink()
            with self.assertRaisesRegex(ValueError,'verification failed'): verify_historical_named_run(view,binding)
            artifact.write_bytes(raw)
            wrong=deepcopy(doc); wrong['inputSourceMaterial']['indexSha256']='f'*64
            wrong['inputSourceFingerprint']=sha(canonical(wrong['inputSourceMaterial']).rstrip(b'\n'))
            report.write_bytes(canonical(wrong))
            with self.assertRaisesRegex(ValueError,'verification failed'):
                verify_historical_named_run(view,(report,sha(report.read_bytes())))
            report.write_bytes(canonical(doc))
            self.assertEqual(verify_historical_named_run(view,binding),result)
            marker.unlink(); os.environ[HISTORICAL_EXECUTOR_ENV]=''
            with self.assertRaisesRegex(ValueError,'execution not authorized'):
                verify_historical_named_run(view,binding)
            self.assertFalse(marker.exists())
