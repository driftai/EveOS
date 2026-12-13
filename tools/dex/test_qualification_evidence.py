"""Negative controls for fresh gate provenance and exact raw capture replay."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory

from cell_review import canonical, sha
from advisory_reviews import qualified_remediation
from qualification_evidence import acquisition, capture_rows, contract_observations, parse_report, replay_events, verify_origin
from runtime_statement_evidence import COLLECTOR, SCHEMA, verify_receipts

class QualificationEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.ledger=dict(commit='1'*40,tree='2'*40,records=[dict(path='subject.py',id='row',oid='3'*40,state='active')])
        self.policy=dict(collector='python',sources=['subject.py'],gate='example',marker='EXAMPLE_PASS',
                         entry='fixture.py',scope='Bound fixture scope')
        self.manifest=canonical(dict(gates=[dict(id='example',script='smoke:example',legacyScript='smoke:example')]))
        self.capture=canonical(dict(schema='eveos.dex.qualification-capture.v1',fixture='sample',collector='python',
            environment={'python':'3.12'},cells=[dict(path='subject.py',sha256=sha(b'x=1\n'),events=[[1,0,1,1,'STORE_NAME']])]))

    def test_sensitivity_needs_a_violation_and_exact_assertion_failure(self):
        from qualification_evidence import sensitivity_observation
        cases=(
            ('PASS','EXACT_ASSERTION_FAILURE','VIOLATED','DETECTED'),
            ('PASS','PASS','VIOLATED','NOT_DETECTED'),
            ('PASS','PASS','EQUIVALENT','EQUIVALENT_CONTROL'),
            ('PASS','PASS','UNRELATED','OUTSIDE_CONTRACT'),
            ('PASS','EXACT_ASSERTION_FAILURE','UNRELATED','OUTSIDE_CONTRACT'),
            ('PASS','IMPORT_ERROR','VIOLATED','NO_WITNESS'),
            ('PASS','SETUP_ERROR','VIOLATED','NO_WITNESS'),
            ('PASS','UNATTRIBUTED_ASSERTION','VIOLATED','NO_WITNESS'),
            ('SKIPPED','EXACT_ASSERTION_FAILURE','VIOLATED','NO_WITNESS'),
            ('PASS','PASS','UNKNOWN','UNCONFIRMED'),
            ('PASS','EXACT_ASSERTION_FAILURE','EQUIVALENT','UNCONFIRMED'),
        )
        for reference,changed,effect,expected in cases:
            with self.subTest(reference=reference,changed=changed,effect=effect):
                self.assertEqual(sensitivity_observation(reference=reference,changed=changed,contract_effect=effect),
                                 expected)

    def test_partial_qualification_requires_the_fresh_registered_command(self):
        passed=dict(gate='example',status='PASS',execution='executed',exitCode=0,qualificationNpmScript='smoke:example',
                    qualificationObservationMarkers=['EXAMPLE_PASS'],qualificationCaptures=[dict(fixture='sample',sha256=sha(self.capture))])
        report=dict(schema='eveos.timed-qualification.v3',inputSourceStable=True,profile='affected',status='FAIL',
                    releaseEligible=False,inputSourceMaterial=dict(head='1'*40,tree='2'*40,status=[],workingChanges={}),gates=[passed])
        doc=dict(fixture='qualification:sample',qualificationCaptureSha256=sha(self.capture))
        with patch('qualification_evidence.git',return_value=self.manifest):
            accepted=parse_report(Path('.'),self.ledger,canonical(report))
            self.assertEqual(verify_origin(doc,accepted,{'sample':self.policy}),'sample')
            controls=({'execution':'reused'}, {'qualificationNpmScript':'smoke:other'}, {'status':'FAIL'},
                      {'exitCode':False}, {'exitCode':0.0}, {'qualificationObservationMarkers':['OTHER_PASS']},
                      {'qualificationCaptures':[dict(fixture='sample',sha256='d'*64)]})
            for changes in controls:
                with self.subTest(changes=changes):
                    wrong=dict(report,gates=[dict(passed,**changes)])
                    with self.assertRaisesRegex(ValueError,'exact passing gate'):
                        verify_origin(doc,parse_report(Path('.'),self.ledger,canonical(wrong)),{'sample':self.policy})
            source=report['inputSourceMaterial']
            sources=(dict(source,status=[' M x']),{k:v for k,v in source.items() if k!='workingChanges'},
                     dict(source,workingChanges=False),dict(source,workingChanges=[]),None)
            for suspect in [dict(inputSourceStable=False),*(dict(inputSourceMaterial=s) for s in sources)]:
                with self.subTest(suspect=suspect), self.assertRaisesRegex(ValueError,'stale'):
                    parse_report(Path('.'),self.ledger,canonical(dict(report,**suspect)))
    def test_runtime_binds_raw_events_even_when_measurement_is_not_selected(self):
        record=SimpleNamespace(path='subject.py',kind='blob',mode='100644',oid='3'*40)
        collector=SimpleNamespace(path=COLLECTOR,kind='blob',mode='100644',oid='4'*40)
        env,cells=capture_rows(self.capture,'sample',self.policy,sha(self.capture))
        raw_source=b'x=1\n'
        events=replay_events(cells['subject.py'],raw_source,'python')
        doc=dict(schema=SCHEMA,status='PASS',commit=self.ledger['commit'],tree=self.ledger['tree'],ledgerSha256='a'*64,
            fixture='qualification:sample',environment=env,dependencies={'subject.py':record.oid,COLLECTOR:collector.oid},
            qualificationReportSha256='b'*64,qualificationCaptureSha256=sha(self.capture),qualificationCaptureUtf8=self.capture.decode(),
            cells=[dict(id='row',path='subject.py',revision=record.oid,sourceSha256=sha(raw_source),events=events)])

        def verify(payload):
            raw=canonical(payload)
            return verify_receipts(Path('.'),[record,collector],self.ledger,'a'*64,{},[(sha(raw),raw)])

        with patch('qualification_evidence.catalog',return_value={'sample':self.policy}), \
                patch('qualification_evidence.registered_dependencies',return_value={record.path}), \
                patch('runtime_statement_evidence.git',return_value=raw_source):
            self.assertEqual(verify(doc),{})
            edited=deepcopy(doc)
            edited['cells'][0]['events']=[]
            with self.assertRaisesRegex(ValueError,'events differ'):
                verify(edited)
            changed_source=deepcopy(doc)
            changed_source['cells'][0]['sourceSha256']='0'*64
            with self.assertRaisesRegex(ValueError,'different revision'):
                verify(changed_source)
            with self.assertRaisesRegex(ValueError,'stale'):
                verify(dict(doc,tree='5'*40))
            substituted=dict(doc,qualificationCaptureUtf8=self.capture.decode().replace('STORE_NAME','LOAD_CONST'))
            with self.assertRaisesRegex(ValueError,'capture digest'):
                verify(substituted)

    def test_working_source_refuses_wrong_case_for_same_git_bytes(self):
        from runtime_statement_evidence import working_source
        from snapshot import snapshot
        from test_dex import GenesisContract

        fixture=GenesisContract()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        path,alias='case-example.py','CASE-EXAMPLE.py'
        fixture.write(path,b'x=1\n')
        fixture.git('add',path)
        oid=fixture.git('rev-parse',':'+path).decode().strip()
        fixture.git('update-index','--add','--cacheinfo','100644',oid,alias)
        fixture.git('commit','-qm','Distinct Git paths with identical bytes')
        entries={entry.path:entry for entry in snapshot(fixture.root)[2]}
        self.assertEqual(entries[path].oid,entries[alias].oid)
        self.assertTrue(working_source(fixture.root.resolve(),entries[path]))
        with self.assertRaisesRegex(ValueError,'redirected'):
            working_source(fixture.root.resolve(),entries[alias])

    def test_real_git_snapshot_keeps_identical_cells_and_raw_events_separate(self):
        import uuid
        from cohort_packet import RELEASE_MANIFEST
        from flow_evidence import python_sites
        from ledger import seed
        from qualification_evidence import CATALOG, registered_dependencies
        from review_pack_measurement import StatementUnits
        from runtime_statement_evidence import PYTHON, mapped
        from snapshot import snapshot
        from test_dex import GenesisContract

        fixture=GenesisContract()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        active,dormant='first/owner.py','second/owner.py'
        source=b'x=1\n'
        policy=dict(self.policy,sources=[active,dormant],dependencies=[])
        for path in registered_dependencies(policy,{})|{COLLECTOR,RELEASE_MANIFEST}:
            fixture.write(path,(Path(__file__).resolve().parents[2]/PYTHON).read_bytes() if path==PYTHON
                          else b'# Git fixture input\n')
        fixture.write(CATALOG,canonical(dict(schema='eveos.dex.qualification-observations.v1',fixtures={'sample':policy})))
        for path in (active,dormant):
            fixture.write(path,source)
        fixture.git('add','.')
        fixture.git('commit','-qm','Capture bindings for identical source cells')
        head,tree,entries=snapshot(fixture.root)
        ids={entry.path:str(uuid.uuid5(uuid.NAMESPACE_URL,entry.path)) for entry in entries}
        objects={entry.path:entry.oid for entry in entries}
        self.assertEqual(objects[active],objects[dormant])
        ledger=seed(head,tree,entries,ids)
        ledger_hash=sha(canonical(ledger))
        env={'python':'3.12'}
        event=[[1,0,1,1,'STORE_NAME']]
        capture=canonical(dict(schema='eveos.dex.qualification-capture.v1',fixture='sample',collector='python',
            environment=env,cells=[dict(path=path,sha256=sha(source),events=points)
                                    for path,points in ((active,event),(dormant,[]))]))
        measurement=StatementUnits._report('python',python_sites(source,include_units=True))
        cells=[dict(id=ids[path],path=path,revision=objects[path],sourceSha256=sha(source),events=points,
                    measurementSha256=sha(canonical(measurement)),observed=mapped(measurement,points))
               for path,points in ((active,event),(dormant,[]))]
        doc=dict(schema=SCHEMA,status='PASS',commit=head,tree=tree,ledgerSha256=ledger_hash,fixture='qualification:sample',
            environment=env,qualificationReportSha256='0'*64,qualificationCaptureSha256=sha(capture),
            qualificationCaptureUtf8=capture.decode(),
            dependencies={path:objects[path] for path in registered_dependencies(policy,objects)|{COLLECTOR}},cells=cells)
        measured={ids[path]:dict(measurement=measurement) for path in (active,dormant)}
        def verify(changed):
            raw=canonical(changed)
            return verify_receipts(fixture.root,entries,ledger,ledger_hash,measured,[(sha(raw),raw)])
        self.assertEqual(set(verify(doc)),{ids[active]})
        swapped=deepcopy(doc)
        for row,other in zip(swapped['cells'],reversed(cells)):
            row.update(events=other['events'],observed=other['observed'])
        with self.assertRaisesRegex(ValueError,'events differ'):
            verify(swapped)
        wrong_id=deepcopy(doc)
        wrong_id['cells'][0]['id'],wrong_id['cells'][1]['id']=ids[dormant],ids[active]
        with self.assertRaisesRegex(ValueError,'different revision'):
            verify(wrong_id)


    def test_callback_origin_union_retains_only_explained_statement_points(self):
        from runtime_statement_evidence import require_callback_origins

        source='()=>1;\n()=>2;'
        a=dict(start=0,end=5,sha256=sha(b'()=>1'),points=[0])
        b=dict(start=7,end=12,sha256=sha(b'()=>2'),points=[0])
        first,second,node=['POINT',0,1],['POINT',7,8],['ENTRY',0,5]
        full=dict(pageCallbacks=[a,b],nodeEvents=[node,first],events=[node,first,second])
        require_callback_origins(full,source)
        require_callback_origins(dict(full,pageCallbacks=[b]),source)  # first also observed by Node
        with self.assertRaisesRegex(ValueError,'exact combined events'):
            require_callback_origins(dict(full,pageCallbacks=[a]),source)
        with self.assertRaisesRegex(ValueError,'Separate Node origin'):
            require_callback_origins({k:v for k,v in full.items() if k!='nodeEvents'},source)

    def test_multiple_reports_do_not_duplicate_contract_units(self):
        hint={'example':{'EXAMPLE_PASS'}}
        bindings=[(Path('first'),'a'*64),(Path('second'),'b'*64)]
        entry=SimpleNamespace(path='subject.py',oid='3'*40,mode='100644',kind='blob')
        nonregular=SimpleNamespace(path='other.py',oid='4'*40,mode='120000',kind='blob')
        with patch('qualification_evidence.catalog',return_value={'sample':self.policy}), \
                patch('qualification_evidence.registered_dependencies',return_value={entry.path}) as closure, \
                patch('qualification_evidence.gate_results',side_effect=[(hint,{},'release',{}),(hint,{},'affected',{})]):
            records,reports=contract_observations(Path('.'),[entry,nonregular],self.ledger,bindings)
        closure.assert_called_once_with(self.policy,{entry.path:entry})
        self.assertEqual((len(records[entry.path]),len(records[entry.path][0]['qualificationReports']),len(reports)),(1,2,2))

    def test_acquisition_accounts_for_shared_sites_and_full_gate_time(self):
        manifest=canonical(dict(gates=[dict(id='example',script='smoke:example'),
                                       dict(id='another',script='smoke:another'),
                                       dict(id='unbound',script='smoke:unbound')]))
        policies={'sample':self.policy,'peer':dict(self.policy,gate='another')}
        reports={'a':({'example':set(),'another':set()},{},'release',{'example':2,'another':1}),
                 'b':({'example':set()},{},'affected',{'example':3})}
        contract={'subject.py':[dict(gate='example',fixture='sample')]}
        source='qualification:sample'
        execution={'row':{'overlap':[dict(fixture=source),dict(fixture='qualification:peer')],
                          'sole':[dict(fixture=source),dict(fixture=source)]}}
        rows={'row':dict(path='subject.py',criticality='critical',
                         advisory=dict(populations={'registered-functional-use':{}}))}
        with patch('qualification_evidence.git',return_value=manifest):
            result=acquisition(Path('.'),self.ledger['commit'],policies,reports,contract,execution,rows)
        first, other, unbound=result
        self.assertEqual((first['gate'],first['seconds'],first['distinctStatements'],first['exclusiveStatements'],
                          first['contractPairs'],first['functionalUseCells'],first['exclusiveStatementsPerSecond']),
                         ('example',5,2,1,1,1,.2))
        self.assertEqual((other['distinctStatements'],other['exclusiveStatements']),(1,0))
        self.assertEqual((unbound['registeredFixtures'],unbound['passingRuns']),([],0))

    def test_remediation_gate_binds_the_changed_subject_and_fixture(self):
        view=SimpleNamespace(commit='1'*40,tree='2'*40)
        with TemporaryDirectory() as temporary:
            root=Path(temporary).resolve()
            raw=canonical({'controlled':'gate input'})
            (root/'report.json').write_bytes(raw)
            repair=dict(path='subject.py',qualification=dict(fixture='sample',report=dict(path='report.json',sha256=sha(raw))))
            with patch('qualification_evidence.parse_report',return_value=({'example':{'EXAMPLE_PASS'}},{},'release',{})), \
                    patch('qualification_evidence.catalog',return_value={'sample':self.policy}):
                proof=qualified_remediation(Path('.'),view,root,repair,[{'path':'fixture.py'}])
                self.assertEqual(proof['gate'],'example')
                with self.assertRaisesRegex(ValueError,'must exercise'):
                    qualified_remediation(Path('.'),view,root,repair,[{'path':'wrong.py'}])

class QualificationUseDeclarationsTests(unittest.TestCase):
    def test_operator_recipes_require_exact_target_near_same_section_link(self):
        from role_obligations import operator_invocations

        path='tools/ops/prepare.ps1'
        command=f'./{path} -Input <public-key.pub>'
        cases=[
            (['### Operator','[Tool](ops/prepare.ps1)','```powershell',command,'```'],[2],True),
            (['[Tool](ops/prepare.ps1)',command],[1],False),
            (['[Tool](ops/prepare.ps1)','```text',command,'```'],[1],False),
            (['[Tool](ops/prepare.ps1)','### Other','```pwsh',command,'```'],[1],False),
            (['[Tool](ops/prepare.ps1)','```pwsh',command.replace('ops/','decoy/'),'```'],[1],False),
            (['[Tool](ops/prepare.ps1)','```pwsh',command+' -input duplicate','```'],[1],False),
            (['[Tool](ops/prepare.ps1)','```pwsh',command+' ; write','```'],[1],False),
            (['[Tool](ops/prepare.ps1)','```pwsh','Write-Output '+chr(96),command,'```'],[1],False),
            (['[Tool](ops/prepare.ps1)','```pwsh',command],[1],False),
            (['[Tool](ops/prepare.ps1)','```pwsh',command,'```'],[],False),
        ]
        for lines,links,eligible in cases:
            with self.subTest(lines=lines,links=links):
                evidence=list(operator_invocations(lines,path,links))
                if eligible:
                    self.assertEqual(evidence,[dict(commandLine=4,linkLine=2,writtenOptions=['Input'])])
                else:
                    self.assertFalse(evidence)

    def test_qualification_declarations_bind_exact_paths_without_executing(self):
        from cohort_packet import RELEASE_MANIFEST
        from qualification_evidence import CATALOG
        from role_obligations import CAPTURE, declared_file_uses
        from snapshot import git, snapshot

        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        repo=Path(temp.name)
        for command in (('init','-q'),('config','user.name','Fixture'),('config','user.email','fixture@example.invalid'),
                        ('config','core.autocrlf','false')):
            git(repo,*command)

        entry,source,dependency='checks/entry.py','store/recovery.py','store/contract.json'
        unlisted='another/recovery.py'
        fixture=dict(entry=entry,gate='recovery',collector='python',sources=[source],dependencies=[dependency])
        docs={
            CATALOG: canonical(dict(schema='eveos.dex.qualification-observations.v1',fixtures={'recover':fixture})),
            RELEASE_MANIFEST: canonical(dict(schema='eveos.qualification-manifest.v3',
                gates=[dict(id='recovery',script='recover',legacyScript='legacy')])),
            'package.json': canonical(dict(scripts={'recover':f'python -B {CAPTURE} recover {entry}',
                                                'legacy':f'python {entry}'})),
            **{path:b'raise RuntimeError("must not execute")\n' for path in (entry,source,dependency,unlisted,CAPTURE)},
        }
        for name,body in docs.items():
            path=repo/name
            path.parent.mkdir(exist_ok=True,parents=True)
            path.write_bytes(body)
        git(repo,'add','.')
        git(repo,'commit','-qm','Register recovery fixture')
        commit,_,entries=snapshot(repo)
        uses=declared_file_uses(repo,commit,entries)
        self.assertEqual({path:items[0]['role'] for path,items in uses.items()},
                         {entry:'fixture-entry',source:'declared-source',dependency:'declared-dependency'})
        for path,items in uses.items():
            witness,=items
            self.assertEqual(witness['gateCommands'],{'legacy':'literal-entry','recover':'literal-capture-entry'})
            self.assertEqual(witness['state'],'REGISTERED_NOT_EXECUTION')
            self.assertEqual(witness['revision'],git(repo,'rev-parse',f'{commit}:{path}').decode().strip())
            self.assertIn(CAPTURE,witness['bindings'])
        (repo/'package.json').write_bytes(canonical(dict(scripts={
            'recover':f'python -B {CAPTURE} different {entry}',
            'legacy':f'node script.js "{entry}"'})))
        git(repo,'add','package.json')
        git(repo,'commit','-qm','Keep declaration but remove recognized invocation')
        next_commit,_,next_entries=snapshot(repo)
        witness,=declared_file_uses(repo,next_commit,next_entries)[source]
        self.assertEqual(witness['gateCommands'],{})
        self.assertNotIn(CAPTURE,witness['bindings'])
        self.assertEqual(declared_file_uses(repo,commit,entries),uses)

class ProducerSensitivityBindingTests(unittest.TestCase):
    def test_report_bytes_setup_failure_and_revision_are_separate_boundaries(self):
        from pathlib import Path
        import tempfile
        from qualification_evidence import (SENSITIVITY_METHOD, SENSITIVITY_SOURCE, SENSITIVITY_TEST,
            SENSITIVITY_SUBJECT, SENSITIVITY_SUBJECT_CONTRACT, SENSITIVITY_TEST_PATH, verify_producer_sensitivity)
        from snapshot import Entry

        a,b,t='a'*40,'b'*40,'c'*40
        names=(SENSITIVITY_SOURCE,SENSITIVITY_TEST_PATH,SENSITIVITY_METHOD)
        entries=[Entry(path,'100644','blob',str(i)*40,1) for i,path in enumerate(names,1)]
        deps={e.path:dict(mode=e.mode,oid=e.oid) for e in entries}
        source=b"def method_coverage():\n    stats['candidateSightings']+=count*cells\n"
        old="stats['candidateSightings']+=count*cells"
        new="stats['candidateSightings']+=cells"
        assertion="assert report['candidate:source-bound-file-use']"
        test=f'class BulkAssessmentTest:\n    def {SENSITIVITY_TEST.split(".")[1]}(self):\n        {assertion}\n'
        witness=dict(result='PASS')
        packet=dict(commit=a,tree=t,cells=[dict(id='cell',path=names[0],clauses={
            'test-vitality':dict(subjects={SENSITIVITY_SUBJECT:SENSITIVITY_SUBJECT_CONTRACT},observations={SENSITIVITY_SUBJECT:witness})})])
        scope=dict(scopes=[dict(id='cell',kind='test-vitality',units=[SENSITIVITY_SUBJECT],dependencies=deps)])
        report=dict(schema='eveos.dex.bounded-test-sensitivity-observation.v1',commit=a,tree=t,test=SENSITIVITY_TEST,
            objects=deps,dependencies=deps,dependenciesSha256=sha(canonical(deps)),
            environment=dict(python='3.12',platform='Windows',sqlite='3'),
            control=dict(path=names[0],changeFrom=old,changeTo=new,originalFunctionSha256=sha(source),
                         changedFunctionSha256=sha(source.replace(old.encode(),new.encode()))),
            probes=dict(healthy=dict(result='PASS'),**{'collapse-repeated-sightings':dict(
                result='EXACT_ASSERTION_FAILURE',line=3,assertion=assertion,failure="'candidateSightings': 1 != 'candidateSightings': 2")}))
        def snap(_,ref):
            current=[Entry(names[0],'100644','blob','4'*40,1),*entries[1:]] if ref==b else entries
            return ref,t,current
        with (tempfile.TemporaryDirectory() as tmp, patch('snapshot.snapshot',side_effect=snap),
              patch('runtime_statement_evidence.fixture_files',return_value=set(names)),
              patch('qualification_evidence.git',side_effect=lambda _,*args:source if args[-1]=='1'*40 else test.encode())):
            p=Path(tmp)/'sensitivity.json'
            def put():
                raw=canonical(report)
                p.write_bytes(raw)
                witness['reason']='Bound proof SHA-256 '+sha(raw)+'.'
                return p,sha(raw)
            binding=put()
            self.assertEqual(verify_producer_sensitivity(Path(tmp),packet,scope,a,binding)['state'],
                             'VERIFIED_RECORDED_OBSERVATION')
            self.assertEqual(verify_producer_sensitivity(Path(tmp),packet,scope,b,binding)['changedDependencies'],[names[0]])
            self.assertEqual(verify_producer_sensitivity(Path(tmp),packet,scope,a)['state'],'UNRESOLVED_MISSING_REPORT')
            p.write_bytes(b'{}')
            with self.assertRaisesRegex(ValueError,'pinned producer'):
                verify_producer_sensitivity(Path(tmp),packet,scope,a,binding)
            report['probes']['collapse-repeated-sightings']['result']='SETUP_FAILURE'
            with self.assertRaisesRegex(ValueError,'maintained counting assertion'):
                verify_producer_sensitivity(Path(tmp),packet,scope,a,put())

    def test_native_cohort_packet_requires_machine_checked_sensitivity(self):
        from uuid import uuid4
        from cohort_packet import PLAN, POLICY, PURPOSES, prepare, verified_packet
        from ledger import seed
        from qualification_evidence import (ADAPTER, SENSITIVITY_ARTIFACT, SENSITIVITY_METHOD, SENSITIVITY_PIN,
            SENSITIVITY_SOURCE, SENSITIVITY_SUBJECT, SENSITIVITY_SUBJECT_CONTRACT, SENSITIVITY_TEST, SENSITIVITY_TEST_PATH)
        from runtime_statement_evidence import PYTHON, fixture_files
        from snapshot import snapshot
        from test_dex import GenesisContract

        f=GenesisContract()
        self.addCleanup(f.doCleanups)
        f.setUp()
        for name in {*POLICY,ADAPTER,COLLECTOR,PYTHON,SENSITIVITY_METHOD}:
            f.write(name,(Path(__file__).resolve().parents[2]/name).read_bytes())
        old,new="stats['candidateSightings']+=count*cells","stats['candidateSightings']+=cells"
        function=f'def method_coverage():\n    {old}\n'.encode()
        assertion="assert report['candidate:source-bound-file-use']"
        f.write(SENSITIVITY_SOURCE,function)
        f.write(SENSITIVITY_TEST_PATH,f'class BulkAssessmentTest:\n    def {SENSITIVITY_TEST.split(".")[1]}(self):\n        {assertion}\n'.encode())
        f.git('add','tools')
        f.git('commit','-qm','Bounded sensitivity packet fixture')
        commit,tree,entries=snapshot(f.root)
        objects={e.path:dict(mode=e.mode,oid=e.oid) for e in entries}
        deps={p:objects[p] for p in fixture_files('dex-native',objects)}
        ledger,plan_file,report_file=(f.base/p for p in ('ledger.json','plan.json','report.json'))
        ledger.write_bytes(canonical(seed(commit,tree,entries,{p:str(uuid4()) for p in objects})))
        report=dict(schema='eveos.dex.bounded-test-sensitivity-observation.v1',commit=commit,tree=tree,test=SENSITIVITY_TEST,
            objects={p:objects[p] for p in (SENSITIVITY_SOURCE,SENSITIVITY_TEST_PATH,SENSITIVITY_METHOD)},
            dependencies=deps,dependenciesSha256=sha(canonical(deps)),environment=dict(python='fixture',platform='fixture',sqlite='fixture'),
            control=dict(path=SENSITIVITY_SOURCE,changeFrom=old,changeTo=new,originalFunctionSha256=sha(function),
                         changedFunctionSha256=sha(function.replace(old.encode(),new.encode()))),
            probes=dict(healthy=dict(result='PASS'),**{'collapse-repeated-sightings':dict(
                result='EXACT_ASSERTION_FAILURE',line=3,assertion=assertion,failure="'candidateSightings': 1 != 'candidateSightings': 2")}))
        findings=lambda keys:{key:dict(result='PASS',reason='A sealed producer observation.') for key in keys}
        clauses={kind:dict(applicability='eligible',units=list(keys),observations=findings(keys),denominator='Complete fixture set.',
            counterevidence='Controls outside the claim are omitted.',evidence=[SENSITIVITY_SOURCE]) for kind,keys in PURPOSES.items()}
        vitality=clauses['test-vitality']
        vitality['units'].append(SENSITIVITY_SUBJECT)
        vitality['observations'].update(findings([SENSITIVITY_SUBJECT]))
        vitality['evidence'].extend((SENSITIVITY_TEST_PATH,SENSITIVITY_METHOD)); vitality['subjects']={SENSITIVITY_SUBJECT:SENSITIVITY_SUBJECT_CONTRACT}
        plan=dict(schema=PLAN,cohort='sensitivity-fixture',producer='fixture',
            cells=[dict(path=SENSITIVITY_SOURCE,role='Synthetic producer fixture.',criticality='normal',clauses=clauses)])
        plan_file.write_bytes(canonical(plan))
        packet=prepare(f.root,commit,ledger,plan_file,f.base/'missing',None)
        checked,_=verified_packet(f.root,commit,ledger,f.base/'missing',sha(canonical(packet)))
        cell=checked['cells'][0]['clauses']
        self.assertEqual(cell['test-vitality']['observations'][SENSITIVITY_SUBJECT]['result'],'UNKNOWN')
        self.assertEqual(cell['test-vitality']['disposition'],'UNRESOLVED')
        self.assertEqual(cell['structural-hygiene']['disposition'],'READY_FOR_REVIEW')
        payload=canonical(report)
        report_file.write_bytes(payload)
        plan[SENSITIVITY_PIN]=sha(payload)
        plan_file.write_bytes(canonical(plan))
        out=f.base/'exact'
        packet=prepare(f.root,commit,ledger,plan_file,out,None,sensitivity_report=report_file)
        pin=sha(canonical(packet))
        checked,scope=verified_packet(f.root,commit,ledger,out,pin)
        self.assertEqual(checked['cells'][0]['clauses']['test-vitality']['observations'][SENSITIVITY_SUBJECT]['result'],'PASS')
        witness=next(s for s in scope['scopes'] if s['kind']=='test-vitality')
        self.assertEqual(witness[SENSITIVITY_PIN],sha(payload))
        artifact=out/SENSITIVITY_ARTIFACT
        self.assertEqual(artifact.read_bytes(),payload)
        artifact.write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError,'structured pin'):
            verified_packet(f.root,commit,ledger,out,pin)
        artifact.unlink()
        with self.assertRaisesRegex(ValueError,'regular file'):
            verified_packet(f.root,commit,ledger,out,pin)
        self.assertEqual((out/'packet.json').read_bytes(),canonical(packet))
