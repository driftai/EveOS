"""Controls for optional report-to-log correspondence in the existing native consumer."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cell_review import canonical, sha
from qualification_evidence import contract_observations, verify_origin
from qualification_log_evidence import fixture_log_readback


class FixtureLogEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.folder=TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.repo=Path(self.folder.name).resolve()
        self.run=self.repo/'data/runtime/smoke-results/timed-qualification/affected-20261213T212917937808Z'
        self.run.mkdir(parents=True)
        self.report=self.run/'report.json'
        self.log=self.run/'example.log'
        self.pin='c'*64
        self.log.write_bytes(b'EXAMPLE_PASS details\r\nDEX_QUALIFICATION_CAPTURE sample '+self.pin.encode()+b'\r\n')
        self.gate=dict(gate='example',status='PASS',execution='executed',exitCode=0,
                       log=self.log.relative_to(self.repo).as_posix(),logSha256=sha(self.log.read_bytes()),
                       qualificationNpmScript='smoke:example',qualificationObservationMarkers=['EXAMPLE_PASS'],
                       qualificationCaptures=[dict(fixture='sample',sha256=self.pin)])
        self.policy={'sample':dict(collector='python',sources=['subject.py'],gate='example',marker='EXAMPLE_PASS',
                                   entry='fixture.py',scope='Bound fixture scope')}
        self.ledger=dict(commit='1'*40,tree='2'*40)
        self.manifest=canonical(dict(gates=[dict(id='example',script='smoke:example',legacyScript='smoke:example')]))

    def reopen(self, **change):
        data=dict(schema='eveos.timed-qualification.v3',inputSourceStable=True,profile='affected',status='PASS',
                  releaseEligible=False,inputSourceMaterial=dict(head='1'*40,tree='2'*40,status=[],workingChanges={}),
                  gates=[dict(self.gate,**change)])
        raw=canonical(data)
        self.report.write_bytes(raw)
        source=SimpleNamespace(path='subject.py',kind='blob',mode='100644',oid='3'*40)
        with patch('qualification_evidence.git',return_value=self.manifest), \
             patch('qualification_evidence.catalog',return_value=self.policy), \
             patch('qualification_evidence.registered_dependencies',return_value={'subject.py'}):
            rows,reports=contract_observations(self.repo,[source],self.ledger,[(self.report,sha(raw))])
        return rows,reports

    def test_historical_fixture_reopens_native_report_and_checks_every_input_edge(self):
        from qualification_evidence import (ADAPTER,CATALOG,RUNNER,historical_fixture_references,
                                            qualification_generations)
        from cohort_packet import RELEASE_MANIFEST
        from snapshot import git,snapshot
        from bulk_methods import project
        def commit(message):
            git(self.repo,'add','-A','--','.',':(exclude)data')
            git(self.repo,'-c','user.name=Fixture','-c','user.email=fixture@example.invalid',
                'commit','-qm',message)
            return snapshot(self.repo)
        git(self.repo,'init','-q')
        policy=dict(self.policy['sample'],dependencies=['dependency.txt'])
        for path,raw in {CATALOG:canonical(dict(schema='eveos.dex.qualification-observations.v1',
                    fixtures={'sample':policy})),RELEASE_MANIFEST:self.manifest,ADAPTER:b'adapter',
                    RUNNER:b'runner','tools/dex/qualification_capture.py':b'capture',
                    'tools/dex/runtime_js_runner.cjs':b'node','tools/dex/runtime_python_trace.py':b'python','package.json':b'{}','subject.py':b'subject',
                    'fixture.py':b'fixture','dependency.txt':b'dependency'}.items():
            dest=self.repo/path
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes(raw)
        original,tree,_=commit('origin')
        raw=canonical(dict(schema='eveos.timed-qualification.v3',inputSourceStable=True,profile='affected',
                   status='PASS',releaseEligible=False,inputSourceMaterial=dict(head=original,tree=tree,
                   status=[],workingChanges={}),gates=[self.gate]))
        self.report.write_bytes(raw)
        (self.repo/'unrelated.txt').write_text('unrelated')
        head,current_tree,entries=commit('unrelated')
        subject=next(e for e in entries if e.path=='subject.py')
        cell=dict(id='sample-cell',state='active',path=subject.path,mode=subject.mode,oid=subject.oid,born=original)
        ledger=dict(commit=head,tree=current_tree,records=[cell])
        _,historical=qualification_generations(self.repo,ledger,[(self.report,sha(raw))])
        rows,summary=historical_fixture_references(self.repo,entries,ledger,historical)
        prior,=rows['subject.py']
        self.assertEqual((prior['originalCommit'],prior['reportSha256'],summary[0]['reusedFixturePairs']),
                         (original,sha(raw),1))
        row=dict(id=cell['id'],path=subject.path,revision=subject.oid,category='unclassified',
                 advisory=dict(populations={},historicalFixtureContracts=[prior]))
        clause,state,measured,_,_=project(row,{},commit=head,historical_pins={sha(raw):(original,tree)})[0]
        self.assertEqual((clause,state,measured),('test-vitality','CANDIDATE',0))
        with self.assertRaisesRegex(ValueError,'exact bindings'):
            project(row,{},commit=head,historical_pins={sha(raw):(head,tree)})
        wrong=dict(ledger,records=[dict(cell,born=head)])
        self.assertFalse(historical_fixture_references(self.repo,entries,wrong,historical)[0])
        log=self.log.read_bytes()
        self.log.write_bytes(b'foreign log')
        self.assertFalse(historical_fixture_references(self.repo,entries,ledger,historical)[0])
        self.log.write_bytes(log)
        with self.assertRaisesRegex(ValueError,'digest'):
            qualification_generations(self.repo,ledger,[(self.report,'0'*64)])
        dependency=self.repo/'dependency.txt'
        dependency.write_bytes(b'changed')
        commit('changed dependency')
        dependency.write_bytes(b'dependency')
        later,later_tree,entries=commit('restored dependency')
        self.assertFalse(historical_fixture_references(self.repo,entries,
            dict(ledger,commit=later,tree=later_tree),historical)[0])

    def state(self, **change):
        rows,_=self.reopen(**change)
        return rows['subject.py'][0]['qualificationReports'][0]['fixtureLogEvidence']

    def test_exact_log_and_capture_token_reopen_through_the_stock_consumer(self):
        rows,reports=self.reopen()
        relation=rows['subject.py'][0]['qualificationReports'][0]
        self.assertEqual(relation['fixtureLogEvidence'],dict(state='MATCHED_SEALED_GATE_LOG',
            logSha256=self.gate['logSha256'],reportedCaptureSha256=self.pin))
        self.assertEqual(verify_origin(dict(fixture='qualification:sample',qualificationCaptureSha256=self.pin),
                                      reports[relation['sha256']],self.policy),'sample')

    def test_historical_unavailable_and_contradictory_records_do_not_gain_a_log_witness(self):
        self.assertEqual(self.state(logSha256=None)['state'],'UNSEALED_REPORT')
        self.assertEqual(self.state(logSha256='bad')['state'],'CONTRADICTED_LOG_SEAL')
        self.assertEqual(self.state(log='elsewhere.log')['state'],'UNAVAILABLE_GATE_LOG')
        self.assertEqual(self.state(logSha256='d'*64)['state'],'CONTRADICTED_LOG_SEAL')
        self.assertEqual(self.state(qualificationCaptures=[])['state'],'CONTRADICTED_LOG_TOKENS')
        self.log.write_bytes(b'prefix EXAMPLE_PASS\r\nEXAMPLE_PASS_EXTRA\r\n')
        self.assertEqual(self.state(logSha256=sha(self.log.read_bytes()))['state'],'CONTRADICTED_LOG_TOKENS')
        self.log.unlink()
        self.assertEqual(self.state()['state'],'UNAVAILABLE_GATE_LOG')

    def test_unexecuted_wrong_command_and_wrong_source_are_rejected_before_optional_readback(self):
        for case in (dict(execution='reused'),dict(status='FAIL'),dict(exitCode=False),
                     dict(qualificationNpmScript='unexpected')):
            with self.subTest(case=case), patch('qualification_evidence.fixture_log_readback') as read:
                self.assertEqual(self.reopen(**case)[0],{})
                read.assert_not_called()
        with patch('qualification_evidence.fixture_log_readback') as read, self.assertRaisesRegex(ValueError,'stale'):
            self.ledger['commit']='9'*40
            self.reopen()
        read.assert_not_called()

    def test_does_not_bind_a_foreign_receipt_or_credit_unregistered_tokens(self):
        foreign=self.report.with_name('mirror.json')
        self.assertEqual(fixture_log_readback(self.repo,foreign,self.gate,self.policy)['state'],'UNAVAILABLE_GATE_LOG')
        with self.log.open('ab') as f:
            f.write(b'UNRELATED_PASS\nDEX_QUALIFICATION_CAPTURE outside '+b'b'*64+b'\n')
        self.assertEqual(self.state(logSha256=sha(self.log.read_bytes()))['state'],'MATCHED_SEALED_GATE_LOG')

    def test_report_only_affected_claim_does_not_reach_use_health_or_producer_pass(self):
        from advisory_health import cell_outcomes
        from producer_methods import ProducerMethods
        from qualification_log_evidence import partition_fixture_contracts

        row=dict(id='one',path='subject.py',revision='3'*40,category='source-candidate',clauses={
            name:{} for name in ('documentation-vitality','structural-hygiene','test-vitality','dead-file')})
        methods=ProducerMethods.__new__(ProducerMethods)
        methods.view=SimpleNamespace(group_membership={'one':[]},relationship_rows=lambda *_: [])
        methods.source=SimpleNamespace(exact={})
        for change in ({},dict(logSha256=None),dict(logSha256='a'*64),dict(qualificationCaptures=[])):
            with self.subTest(change=change):
                records,_=self.reopen(**change)
                earned,reported=partition_fixture_contracts(records)
                exact=not change
                self.assertEqual(bool(earned),exact)
                self.assertEqual(bool(reported),not exact)
                row['advisory']=dict(nativeContracts=earned.get('subject.py',[]),reportedFixtureContracts=reported.get('subject.py',[]))
                health=cell_outcomes(row,None,{},True,row['advisory']['nativeContracts'])
                self.assertEqual('native-qualification-contract' in health,exact)
                self.assertEqual(health['registered-functional-use'],{'beneficial' if exact else 'unknown':1})
                row['advisory']['populations']=health
                proof=methods.partial(row,'test-vitality')
                self.assertEqual('tools/dex/advisory_health.py' in proof['evidence'],exact)
                self.assertEqual('current-fixture-1' in (proof.get('observations') or {}),exact)
                self.assertEqual(bool(proof.get('fixtureClaims')),exact)

    def test_release_behavior_is_unchanged_and_one_valid_log_does_not_confirm_others(self):
        from advisory_health import MEASURES
        from qualification_log_evidence import fixture_contract_kind
        contract=MEASURES['native-qualification-contract']['contract']
        self.assertIn('release/verify',contract)
        self.assertIn('sealed affected gate log',contract)
        self.assertIn('not release qualification',contract)
        old=[dict(profile='affected',fixtureLogEvidence=dict(state='CONTRADICTED_LOG_SEAL'))]
        self.assertEqual(fixture_contract_kind(old),'REPORTED_FIXTURE_CONTRACT_ONLY')
        self.assertEqual(fixture_contract_kind([*old,dict(profile='release')]),'VALIDATED_FIXTURE_CONTRACT')
        self.assertEqual(fixture_contract_kind([*old,dict(profile='verify')]),'VALIDATED_FIXTURE_CONTRACT')
        self.assertEqual(fixture_contract_kind([*old,dict(profile='affected',
                         fixtureLogEvidence=dict(state='MATCHED_SEALED_GATE_LOG'))]),'VALIDATED_FIXTURE_CONTRACT')
        self.assertEqual(old[0]['fixtureLogEvidence']['state'],'CONTRADICTED_LOG_SEAL')

    def test_known_log_contradiction_cannot_bind_capture_origin(self):
        claim=dict(fixture='qualification:sample',qualificationCaptureSha256=self.pin)
        for replacement in (dict(logSha256='d'*64),dict(qualificationCaptures=[])):
            rows,reports=self.reopen(**replacement)
            self.assertEqual(rows['subject.py'][0]['evidenceKind'],'REPORTED_FIXTURE_CONTRACT_ONLY')
            with self.assertRaisesRegex(ValueError,'exact passing gate'):
                verify_origin(claim,next(iter(reports.values())),self.policy)
        # Missing modern logs do not become established log proof; the historical
        # path still independently verifies actual capture bytes and populations.
        rows,reports=self.reopen(logSha256=None)
        self.assertEqual(rows['subject.py'][0]['evidenceKind'],'REPORTED_FIXTURE_CONTRACT_ONLY')
        self.assertEqual(verify_origin(claim,next(iter(reports.values())),self.policy),'sample')

    def test_bind_uses_the_same_log_guard_before_touching_capture_output(self):
        from qualification_evidence import bind
        _,reports=self.reopen(logSha256='d'*64)
        pin,=reports
        fake_entry=SimpleNamespace(path='subject.py',kind='blob',mode='100644',oid='3'*40)
        destination=self.repo/'not-created'
        def git(_repo, action, *_):
            return self.manifest if action=='show' else b''
        with patch('scorecard.exact_ledger',return_value=(dict(self.ledger,records=[]),[fake_entry],'1'*64)), \
             patch('qualification_evidence.git',side_effect=git), \
             patch('qualification_evidence.catalog',return_value=self.policy), \
             self.assertRaisesRegex(ValueError,'No registered qualification captures'):
            bind(self.repo,self.repo/'unused-ledger',self.repo/'unused-parser',self.report,pin,
                 self.repo/'unused-capture',destination)
        self.assertFalse(destination.exists())

    def test_capture_bundle_is_not_published_until_all_receipts_verify(self):
        from contextlib import ExitStack
        from qualification_evidence import bind
        import io
        from contextlib import redirect_stdout

        source = b'pass\n'
        entry = SimpleNamespace(path='subject.py', kind='blob', mode='100644', oid='3'*40)
        from runtime_statement_evidence import COLLECTOR
        adapter = SimpleNamespace(path=COLLECTOR, mode='100644', kind='blob', oid='4'*40)
        ledger = dict(self.ledger, records=[dict(id='one', path=entry.path, state='active')])
        policy = dict(self.policy['sample'], dependencies=[])
        policies = {'sample': policy, 'second': policy}
        body = dict(schema='eveos.dex.qualification-capture.v1', collector='python', environment={},
                    cells=[dict(path=entry.path, sha256=sha(source), events=[])])
        captures = {name: canonical(dict(body, fixture=name)) for name in policies}
        gate = ({'example': {'EXAMPLE_PASS'}}, {name: ('example', sha(raw)) for name, raw in captures.items()},
                'affected', {})
        root = self.repo / 'fixture'
        (root / 'example').mkdir(parents=True)
        (root / 'example/sample.json').write_bytes(captures['sample'])
        with ExitStack() as stack:
            destination = Path(stack.enter_context(TemporaryDirectory())).resolve() / 'receipts'
            mocks = {
                'scorecard.exact_ledger': (ledger, [entry, adapter], 'a'*64),
                'qualification_evidence.catalog': policies, 'qualification_evidence.gate_results': gate,
                'qualification_evidence.registered_dependencies': {entry.path},
                'review_pack_measurement.measure_review_scopes': {'one': {'measurement': {'units': [], 'language': 'python'}}},
            }
            for target, value in mocks.items():
                stack.enter_context(patch(target, return_value=value))
            stack.enter_context(patch('qualification_evidence.git',
                                      side_effect=lambda _repo, cmd, *_: source if cmd == 'cat-file' else b''))
            verify = stack.enter_context(patch('runtime_statement_evidence.verify_receipts'))
            printed = stack.enter_context(redirect_stdout(io.StringIO()))
            args = self.repo, self.repo/'ledger', None, self.report, 'c'*64, root, destination
            with self.assertRaisesRegex(ValueError, 'Witness must be a regular file'):
                bind(*args)
            verify.assert_called_once()  # The first receipt passed before the second failed.
            self.assertFalse(destination.exists())
            self.assertEqual(printed.getvalue(), '')
            (root / 'example/second.json').write_bytes(captures['second'])
            bind(*args)
            first = {p.name: p.read_bytes() for p in destination.iterdir()}
            self.assertEqual(first.keys(), {'sample.json', 'second.json'})
            self.assertEqual(verify.call_count, 3)
            bind(*args)
            self.assertEqual({p.name: p.read_bytes() for p in destination.iterdir()}, first)
            self.assertEqual(printed.getvalue().splitlines(), ['DEX_QUALIFICATION_BOUND 2 0']*2)

    def test_literal_fixture_membership_binds_only_the_exact_ordered_profile(self):
        from unittest_observations import fixture_written_anchors
        raw=b'''import importlib.util,unittest
from pathlib import Path
HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('fixture_runner', HERE / 'run.py')
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)
class Scenario(unittest.TestCase):
    def setUp(self): self.data,self.ids=r.catalog()
    def test_context(self):
        self.assertEqual([item['id'] for item in r.plan(self.data,self.ids,'context')],['x.one','x.two'])
'''
        profiles={'context':['x.one','x.two'],'other':['x.two','x.one']}
        self.assertEqual(fixture_written_anchors(raw,profiles),
             (('ordered-profile','Scenario','test_context',10,('context',('x.one','x.two'))),))
        self.assertEqual(fixture_written_anchors(raw,{'context':['x.one']}),())
        self.assertEqual(fixture_written_anchors(raw,{'context':['x.two','x.one']}),())
        for old,new in ((b"r.catalog()",b"other.catalog()"),
                        (b"'context')",b"'other')"),(b"item in r.plan",b"item in other.plan"),
                        (b"item['id'] for",b"item['owner'] for"),(b"self.ids,'context')",b"self.ids,'context') if item")):
            with self.subTest(new=new):
                self.assertEqual(fixture_written_anchors(raw.replace(old,new),profiles),())

    def test_written_config_case_links_only_exact_reader_and_assertion(self):
        from collections import Counter
        from named_case_evidence import named_case_proof_gaps
        from named_unittest_evidence import (
            CONFIG_VITALITY_ROUTES, _CONFIG_CASE, _CONFIG_TEST, _CONFIG_ROUTE_PINS,
            _CONFIG_TIMED, _unambiguous_written_assertions, written_config_vitality_subjects,
        )

        test_text = (Path(__file__).parent/Path(_CONFIG_TEST).name).read_text(encoding='utf-8')
        self.assertIn(_CONFIG_CASE, {cls+'.'+name for cls,name,_ in _unambiguous_written_assertions(test_text)})
        def result(row, revisions):
            linked={}
            source=SimpleNamespace(exact=revisions,verify_policy=lambda _path: None)
            subjects,pins=written_config_vitality_subjects(row,source,{row['path']:700},dict_result,linked)
            return subjects,pins,linked

        def dict_result(state, reason):
            return dict(result=state,reason=reason)

        cases = Counter()
        for path in CONFIG_VITALITY_ROUTES:
            row=dict(path=path,revision='d'*40)
            exact={name:dict(mode='100644',oid=oid) for name,oid in _CONFIG_ROUTE_PINS.items()}
            exact[path]=dict(mode='100644',oid=row['revision'])
            subjects,pins,linked=result(row,exact)
            self.assertIn(path,pins)
            unit,=subjects.values()
            self.assertIn('does not execute the configured gate',unit[-1]['reason'])
            gap,=named_case_proof_gaps(path,subjects,linked,{})
            self.assertEqual(gap['namedExecution'],'NAMED_ROUTE_UNESTABLISHED')
            cases[gap['entry'],gap['case']]+=1
            for changed in (path,_CONFIG_TEST,CONFIG_VITALITY_ROUTES[path][0]):
                for key, value in [('oid','e'*40),('mode','120000')]:
                    mismatch=dict(exact,**{changed:dict(exact[changed],**{key:value})})
                    self.assertEqual(result(row,mismatch),({},(),{}))
            if CONFIG_VITALITY_ROUTES[path][0]!=_CONFIG_TIMED:
                del exact[_CONFIG_TIMED]
                self.assertTrue(result(row,exact)[0])
        self.assertEqual(cases,{(_CONFIG_TEST,_CONFIG_CASE):2})

    def test_manifest_preserves_exact_scheduler_resource_names(self):
        from copy import deepcopy
        from tools.qualification.eveos_qualification_manifest import (
            gate_specs,load_manifest,load_package,ManifestError,validate_manifest,
        )
        manifest,package=load_manifest(),load_package()
        gates=gate_specs(validate_manifest(manifest,package))
        self.assertEqual(next(row['resources'] for row in gates if row['label']=='guardrails'),['build-output'])
        for field,value in (
                ('resources','build-output'),('resources',{'build-output':True}),
                ('resources',['build-output ']),('resources',[None]),
                ('dependsOn','guardrails'),('dependsOn',{'guardrails':True}),('dependsOn',[' '])):
            with self.subTest(field=field,value=value):
                broken=deepcopy(manifest)
                broken['gates'][0][field]=value
                self.assertRaisesRegex(ManifestError,f'requires {field} as an array',
                                       validate_manifest,broken,package)
        self.assertEqual(gate_specs(validate_manifest(manifest,package)),gates)

class FixtureLogEvaluatorContinuity(unittest.TestCase):
    def test_same_fixture_inputs_require_exact_reader_for_affected_only_evidence(self):
        from named_case_evidence import native_contract_changes
        from subprocess import CalledProcessError
        pin = 'e'*64
        affected = dict(profile='affected',fixtureLogEvidence=dict(state='MATCHED_SEALED_GATE_LOG',logSha256=pin))
        release = dict(profile='release')
        prior_ref, current_ref = 'a'*40, 'b'*40
        helper = b'tools/dex/qualification_log_evidence.py'

        def view(commit, reports):
            record=dict(fixture='sample',dependenciesSha256=pin,qualificationReports=reports)
            row=dict(id='id',path='subject.py',revision='c'*40,advisory=dict(nativeContracts=[record]))
            return SimpleNamespace(commit=commit,rows={'id':row})

        def reader(blob):
            return b'100644 blob '+blob.encode()+b'\t'+helper+b'\0'

        repo = Path.cwd()
        before = view(prior_ref,[affected])
        after = view(current_ref,[affected])
        cases=((reader('1'*40),reader('1'*40),'FRESH_OBSERVATION_SAME_INPUTS','EXACT_AFFECTED_LOG_READER_UNCHANGED'),
               (reader('1'*40),reader('2'*40),'FRESH_OBSERVATION_CHANGED_EVIDENCE_READER','AFFECTED_LOG_READER_CHANGED'),
               (reader('1'*40),b'','FRESH_OBSERVATION_EVIDENCE_READER_UNVERIFIED','AFFECTED_LOG_READER_UNVERIFIED'),
               (reader('1'*40),reader('1'*40).replace(b'100644',b'120000'),
                'FRESH_OBSERVATION_EVIDENCE_READER_UNVERIFIED','AFFECTED_LOG_READER_UNVERIFIED'),
               (reader('1'*40),CalledProcessError(128,'git'),
                'FRESH_OBSERVATION_EVIDENCE_READER_UNVERIFIED','AFFECTED_LOG_READER_UNVERIFIED'))
        for first,last,status,check in cases:
            with self.subTest(check=check),patch('snapshot.git',side_effect=(first,last)) as read:
                result,=native_contract_changes(before,after,repo=repo)['observations']
                self.assertEqual(result['state'],status)
                self.assertEqual(result['affectedLogReaderCheck'],check)
                self.assertEqual(result['priorInputs'],result['inputs'])
                self.assertFalse(result['currentQualificationCarried'])
                self.assertEqual(result['executionComparability'],'NOT_ESTABLISHED')
                self.assertEqual(read.call_count,2)
        with patch('snapshot.git') as read:
            mixed,=native_contract_changes(view(prior_ref,[release,affected]),view(current_ref,[release]),repo=repo)['observations']
            self.assertEqual(mixed['state'],'FRESH_OBSERVATION_SAME_INPUTS')
            self.assertNotIn('affectedLogReaderCheck',mixed)
            different,=native_contract_changes(before,view(current_ref,[release,affected]),repo=repo)['observations']
            self.assertEqual(different['state'],'FRESH_OBSERVATION_DIFFERENT_EVIDENCE_BASIS')
            for bad in ({'profile':'affected'},dict(affected,fixtureLogEvidence=dict(
                        state='MATCHED_SEALED_GATE_LOG',logSha256=1))):
                legacy,=native_contract_changes(view(prior_ref,[bad]),after,repo=repo)['observations']
                self.assertEqual(legacy['state'],'FRESH_OBSERVATION_EVIDENCE_READER_UNVERIFIED')
            read.assert_not_called()
        unknown,=native_contract_changes(before,after)['observations']
        self.assertEqual(unknown['state'],'FRESH_OBSERVATION_EVIDENCE_READER_UNVERIFIED')


class ExplicitCombinedNamedReadback(unittest.TestCase):
    def test_historical_plan_never_runs_when_trusted_owner_is_missing_or_differs(self):
        from tempfile import TemporaryDirectory
        from qualification_log_evidence import trusted_historical_affected_plan
        with TemporaryDirectory() as folder, patch('snapshot.git',return_value=b'historical') as read:
            installed=Path(folder).resolve()
            root=installed/'historical-checkout'
            executable='trusted-python'
            from unittest.mock import Mock
            plan=Mock()
            check=lambda: trusted_historical_affected_plan(installed,root,'1'*40,'2'*40,{},plan,executable)
            with self.assertRaises(FileNotFoundError):
                check()
            owner=installed/'package.json'
            owner.write_bytes(b'changed installed package')
            self.assertEqual(check(),{})
            read.assert_called_once_with(root,'show','1'*40+':package.json')
            plan.assert_not_called()

    def test_combined_readback_projects_only_verified_named_engineering_evidence(self):
        from named_unittest_evidence import verify_retained_named_run
        from qualification_evidence import parse_report

        head, tree = '1'*40, '2'*40
        path = Path('report.json')
        view = SimpleNamespace(repo=Path('.'),commit=head,tree=tree)
        ran = dict(status='PASS',execution='executed',exitCode=0)
        fast, dex, worker = [dict(ran,gate=label) for label in ('fast','dex-contracts','nexus-index-worker-parity')]
        manifest = canonical(dict(gates=[dict(id=name,script=name,legacyScript=name) for name in ('fast','nexus-index-worker-parity','release')]))
        report = dict(schema='eveos.timed-qualification.v3',profile='affected',status='PASS',
                      inputSourceStable=True, releaseEligible=False, qualificationScope='partial',
                      dependencyClosureComplete=True, expectedGates=3,observedGates=3,executedChecks=3,reusedChecks=0,
                      inputSourceMaterial=dict(head=head,tree=tree,status=[],workingChanges={}),
                      metadata=dict(changedFiles=['tools/dex/snapshot.py']), gates=[fast,dex,worker],
                      skippedChecks=[dict(gate='release',reason='not selected by affected profile')])
        named=dict(namedDexOutcomes=dict(scope='SEALED_NAMED_DEX_OUTCOMES'))
        witness=dict(selectionAttestation='VERIFIED_AFFECTED_SELECTION')
        with (patch('qualification_evidence.git',return_value=manifest),
              patch('snapshot.git',return_value=manifest),
              patch('role_obligations.affected_dex_command',return_value=witness) as selection,
              patch('named_unittest_evidence._dex_named_evidence',return_value=named) as read,
              patch('qualification_evidence.read_bounded') as artifact):
            def explicit(doc):
                data=canonical(doc)
                artifact.return_value=data
                return verify_retained_named_run(view,(path,sha(data)))

            engineering={}
            parse_report(view.repo,dict(commit=head,tree=tree),canonical(report),engineering=engineering,report_path=path)
            self.assertEqual(engineering[sha(canonical(report))]['namedDexOutcomes'],named['namedDexOutcomes'])
            self.assertFalse(engineering[sha(canonical(report))]['wholeClauseCarried'])
            selection.reset_mock()
            read.reset_mock()
            result=explicit(report)
            self.assertTrue(result['combinedNamedReadback'])
            self.assertFalse(result['releaseQualification'])
            read.assert_called_once_with(view.repo,head,path,dex,witness)
            for change in (dict(gates=[fast,dex,dex]),dict(gates=[fast,dex,dict(worker,execution='reused')]),
                           dict(gates=[fast,dex,dict(worker,status='FAIL')]),dict(reusedChecks=False),
                           dict(skippedChecks=[]),dict(dependencyClosureComplete=False)):
                with self.subTest(change=change), self.assertRaisesRegex(ValueError,'no verified exact named'):
                    explicit(dict(report,**change))
            read.assert_called_once()
            selection.return_value=dict(selectionAttestation='CONTRADICTED_AFFECTED_SELECTION')
            with self.assertRaisesRegex(ValueError,'no verified exact named'):
                explicit(dict(report,gates=[dex,fast,worker]))
            read.assert_called_once()
            selection.return_value=witness
            read.return_value={}
            with self.assertRaisesRegex(ValueError,'no verified exact named'):
                explicit(report)
            with self.assertRaisesRegex(ValueError,'incomplete or stale'):
                explicit(dict(report,inputSourceMaterial=dict(report['inputSourceMaterial'],head='f'*40)))
