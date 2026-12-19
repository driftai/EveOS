"""Independent controls for written fixture assertion fact extraction."""
import unittest


class FixtureWrittenAssertions(unittest.TestCase):
    def test_profile_scope_exact_owners_and_written_limits(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from pathlib import Path
        from manifest_observations import manifest_file_subjects
        from markdown_npm_evidence import ARCHIVE, GUIDE, MANIFEST_OWNER, PROFILE_OWNER, PINS, SCOPE, STRICT_PROFILE_MANIFEST_OWNER
        from producer_methods import observation
        from snapshot import git
        repo=Path(__file__).resolve().parents[2]
        exact={p:dict(mode='100644',oid=o) for p,o in PINS.items()}
        source=SimpleNamespace(arguments=(repo,),exact=exact,verify_policy=lambda _:None)
        for owner in (PINS[MANIFEST_OWNER],STRICT_PROFILE_MANIFEST_OWNER):
            exact[MANIFEST_OWNER]['oid']=owner
            for path,kind,passes in ((GUIDE,'contract-divergence',3),(ARCHIVE,'contract-divergence',1),(ARCHIVE,'outdated-code',2)):
                with self.subTest(owner=owner,path=path,kind=kind):
                    rows, inputs=manifest_file_subjects(path,kind,source,observation)
                    self.assertEqual(sum(row[2]['result']=='PASS' for row in rows.values()),passes)
                    self.assertEqual(sum(row[2]['result']=='UNKNOWN' for row in rows.values()),1)
                    self.assertEqual(len({row[:2] for row in rows.values()}),len(rows))
                    self.assertTrue({MANIFEST_OWNER,PROFILE_OWNER}<=set(inputs))
        body=git(repo,'cat-file','blob',PINS[GUIDE]); marker=SCOPE[-1].encode()
        with patch('snapshot.git',return_value=body.replace(marker,b'<!--\n'+marker+b'\n-->')):
            self.assertEqual(manifest_file_subjects(GUIDE,'contract-divergence',source,observation),({},()))
        for path,mode,oid in ((PROFILE_OWNER,'100644','0'*40),(MANIFEST_OWNER,'100644','0'*40),
                              (MANIFEST_OWNER,'100755',STRICT_PROFILE_MANIFEST_OWNER)):
            with patch.dict(exact,{path:dict(mode=mode,oid=oid)}), patch('snapshot.git') as read:
                self.assertEqual(manifest_file_subjects(GUIDE,'contract-divergence',source,observation),({},()))
                read.assert_not_called()
    def test_boot_audit_remains_one_shared_version_check_not_boot_protection(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from named_case_evidence import advisory_test_vitality

        from manifest_observations import COMMAND_INPUTS
        owner='tools/audit/sync-runtime-asset-versions.js'
        target='js/config/manifest/scripts.parts/00-core.js'
        entries={p:SimpleNamespace(mode='100644',oid=r) for p,r in {**COMMAND_INPUTS,target:'a'*40}.items()}
        row=dict(path=target,mode='100644',revision='a'*40,advisory=dict(writtenLoaderRoute=dict(
            role='declaration',scope='WRITTEN_LOADER_ROUTE_ONLY')))
        base=dict(commit='commit',tree='tree')
        gate=dict(**base,scope='RECORDED_AFFECTED_ENGINEERING_GATE_ONLY',recordedOutcome='EXECUTED_PASS',
                  releaseQualification=False,commandEvidence=dict(selectionAttestation='VERIFIED_AFFECTED_SELECTION'),
                  reportSha256='b'*64)
        declaration=dict(path=target,revision='a'*40,checked=28,relationshipsSha256='c'*64)
        audit=dict(scope='SHARED_ASSET_VERSION_RELATIONSHIPS_ONLY',commandAttestation='BOUND_EXECUTED_ARGV',
                   executions=1,logSha256='d'*64,inputs=dict(COMMAND_INPUTS),declarations=[declaration])
        def project(record, **opts):
            with patch('unittest_observations.named_fixture_engineering_gates',return_value=[dict(gate,assetVersionAudit=record,**opts)]):
                return advisory_test_vitality(SimpleNamespace(**base),row,entries,4)
        actual=project(audit)
        self.assertEqual(actual['bootDeclaration']['checkedRelationships'],28)
        self.assertEqual(actual['bootDeclaration']['sharedAuditExecutions'],1)
        self.assertEqual(actual['bootDeclaration']['bootBehaviorTest'],'NOT_ESTABLISHED')
        self.assertFalse(actual['wholeClauseCarried'] or actual['authorityGranted'])
        for wrong in (dict(audit,inputs=dict(audit['inputs'],**{owner:'f'*40})),dict(audit,executions=True),
                      dict(audit,declarations=[declaration,declaration]),
                      dict(audit,declarations=[dict(declaration,revision='f'*40)])):
            self.assertEqual(project(wrong)['bootDeclaration']['state'],'NO_BOUND_SHARED_VERSION_AUDIT')
    def test_index_audit_requires_unique_sealed_marker_exact_owner_and_route(self):
        import json
        from unittest.mock import patch
        from advisory_search import _PATH_PRESENCE_READERS
        from cell_review import sha
        from named_case_evidence import optional_repository_index_audit

        path,revision,*_=_PATH_PRESENCE_READERS[0]
        marker=b'EVEOS_REPO_HYGIENE_OK tracked=2 scriptTargets=1 durable=1 ignoreProbes=1 qualificationRoots=1'
        healthy=marker+b'\n'
        def capture(raw, *, oid=revision, mode='100644', package_command='node '+path, copies=1, seal=None):
            owners=f'{mode} blob {oid}\t{path}\0' + f'100644 blob {"e"*40}\tpackage.json\0'
            scripts={'audit:repo-hygiene':package_command,
                     'test:guardrails:shared':' && '.join(['npm run --silent audit:repo-hygiene']*copies)}
            with patch('snapshot.git',side_effect=[owners.encode(),json.dumps(dict(scripts=scripts)).encode(),b'a\0b\0']):
                return optional_repository_index_audit('repo','head',dict(logSha256=seal or sha(raw)),raw)
        result=capture(healthy)['repositoryIndexAudit']
        self.assertEqual(result['entryRevision'],revision)
        self.assertFalse(result['contentTestEstablished'])
        for altered in (capture(healthy+healthy),capture(healthy,seal='0'*64),capture(healthy,oid='f'*40),
                        capture(healthy,mode='100755'),capture(healthy,package_command='unexpected'),
                        capture(healthy,copies=2),capture(healthy.replace(b'tracked=2',b'tracked=3'))):
            self.assertEqual(altered,{})
    def test_existing_trace_and_document_checks_do_not_promote_coverage(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from cohort_populations import PopulationEvaluatorUnavailable
        from named_case_evidence import advisory_test_vitality

        doc='docs/REPOSITORY-LAYOUT.md'
        guard='tools/audit/eveos_repo_hygiene_guard.mjs'
        target='tools/dex/bulk_methods.py'
        test='tools/dex/test_bulk_assessment.py'
        entries={p:SimpleNamespace(oid='a'*40,mode='100644',kind='blob',size=214) for p in (doc,guard,target,test)}
        view=SimpleNamespace(repo='repo',commit='head',tree='tree')
        row=lambda p,advisory:dict(path=p,revision='a'*40,mode='100644',advisory=advisory)
        check=dict(scope='WRITTEN_PATH_PRESENCE_REQUIREMENT',reader=guard,readerRevision='a'*40,
                   check='git-index-membership')
        result=advisory_test_vitality(view,row(doc,dict(writtenPathPresenceUses=[check])),entries,8)
        only,=result['pathChecks']
        self.assertEqual(only['execution'],only['contentTest'])
        self.assertEqual(only['contentTest'],'NOT_ESTABLISHED')
        self.assertFalse(result['wholeClauseCarried'] or result['authorityGranted'])
        self.assertIsNone(advisory_test_vitality(view,row(doc,dict(writtenPathPresenceUses=[
            dict(check,readerRevision='f'*40)])),entries,8))
        item=dict(test=test,testRevision='a'*40,successfulTest='test_bulk_assessment.Exact.test_seen',
                  receiptSha256='b'*64,assertionLine=18,targetCall='UNKNOWN',assertionCall='OBSERVED_IN_SUITE')
        links=dict(scope='SAME_CAPTURE_TEST_NAME_AND_WRITTEN_TARGET',observations=[
            item,dict(item,testRevision='f'*40),dict(item,receiptSha256='not a digest')],omitted=0)
        with patch('named_case_evidence.test_vitality_inputs',side_effect=PopulationEvaluatorUnavailable):
            proof=advisory_test_vitality(view,row(target,dict(pythonTestLinks=links)),entries,8)
        trace=proof['reportedPythonCapture']
        self.assertEqual(proof['state'],'EXACT_EVALUATOR_UNAVAILABLE')
        self.assertEqual(trace['total'],1)
        self.assertEqual(trace['cases'][0]['targetCall'],'UNKNOWN')
        self.assertEqual(trace['cases'][0]['sensitivity'],'UNKNOWN')
        self.assertFalse(trace['causalityEstablished'] or trace['wholeClauseCarried'])
        cases=[
            dict(entry=test,case='Exact.test_seen',namedExecution='NAMED_ROUTE_UNESTABLISHED',
                 nextProof='CHECK_EXISTING_ENTRY_AND_RESULT_CAPTURE'),
            dict(entry=test,case='Exact.test_not_seen',namedExecution='NAMED_ROUTE_UNESTABLISHED',
                 nextProof='CHECK_EXISTING_ENTRY_AND_RESULT_CAPTURE'),
        ]
        with patch('named_case_evidence.test_vitality_inputs',return_value=({},(),cases)):
            proof=advisory_test_vitality(view,row(target,dict(pythonTestLinks=links)),entries,5)
        self.assertEqual(proof['countsByNamedExecution'],
                         {'REPORTED_PYTHON_CAPTURE_MATCH':1,'NAMED_ROUTE_UNESTABLISHED':1})
        self.assertEqual(proof['cases'][0]['nextProof'],'CONFIRM_RETAINED_PYTHON_CAPTURE')
        self.assertEqual(proof['cases'][1]['nextProof'],'CHECK_EXISTING_ENTRY_AND_RESULT_CAPTURE')
    def test_advisory_proof_cap_keeps_counts_and_abstains_on_stale_target(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from named_case_evidence import advisory_test_vitality
        path='tools/dex/target.py'
        view=SimpleNamespace(repo='exact-repo',commit='head',tree='tree')
        row=dict(path=path,revision='object',mode='100644')
        entries={path:SimpleNamespace(oid='object',mode='100644',kind='blob',size=20)}
        cases=[dict(namedExecution=state) for state in ('REPORTED_GUARDRAIL_NAMED_PASS_MATCH','NAMED_ROUTE_UNESTABLISHED')]
        with patch('named_case_evidence.test_vitality_inputs',return_value=({},(),cases)) as gather:
            result=advisory_test_vitality(view,row,entries,1)
            self.assertEqual(result['omittedCases'],1)
            self.assertEqual(dict(result['countsByNamedExecution']),{v['namedExecution']:1 for v in cases})
            self.assertEqual(result['cases'],cases[:1])
            self.assertFalse(result['authorityGranted'] or result['wholeClauseCarried'])
            rejected=advisory_test_vitality(view,dict(row,revision='old'),entries,1)
            self.assertEqual(rejected['state'],'EXACT_TARGET_UNAVAILABLE')
            self.assertEqual(gather.call_count,1)

    def test_mixed_named_case_proof_uses_exact_entry_and_never_claims_authority(self):
        from named_case_evidence import named_case_proof_gaps
        owner='tools/fixtures/context_awareness.py'
        entry='tools/fixtures/test_context_awareness.py'
        foreign='tools/fixtures/test_other.py'
        matched='AwarenessTests.test_report_status_promotion_rejected'
        missing='AwarenessTests.test_report_dropped_finding_rejected'
        case={entry:{matched,missing},foreign:{matched}}
        pins={(entry,matched):dict(reportSha256='a'*64,logSha256='b'*64)}
        proof=named_case_proof_gaps(owner,{},case,{'fixture-reported-pass-'+matched:(entry,None,None)},receipt_pins=pins)
        states={(row['entry'],row['case']):row['namedExecution'] for row in proof}
        self.assertEqual(states,{(entry,matched):'REPORTED_GUARDRAIL_NAMED_PASS_MATCH',
                                 (entry,missing):'NO_BOUND_NAMED_RECEIPT',
                                 (foreign,matched):'NAMED_ROUTE_UNESTABLISHED'})
        self.assertEqual({row['sensitivity'] for row in proof},{'NOT_ESTABLISHED_BY_THIS_PROJECTION'})
        reported,= [row for row in proof if row['namedExecution']=='REPORTED_GUARDRAIL_NAMED_PASS_MATCH']
        self.assertEqual((reported['nextProof'],reported['reportedReceipt']),
                         ('CONFIRM_RETAINED_GUARDRAIL_NAMED_RECEIPT',pins[entry,matched]))
        self.assertNotIn('namedReceipt',reported)

    def test_fixed_sibling_loader_binds_only_literal_cardinality_assertions(self):
        from unittest_observations import fixture_cardinality_anchors

        raw=b"""import importlib.util,unittest
from pathlib import Path
HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('fixture_runner', HERE / 'run.py')
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)
class Scenario(unittest.TestCase):
    def test_count(self): self.assertEqual(len(r.plan(data, ids, 'all')), 18)
    def test_other(self): self.assertEqual(len(r.plan(data, ids, 'all')), self.expected)
"""
        self.assertEqual(fixture_cardinality_anchors(raw),(('Scenario','test_count',8,18),))
        for altered in (
            raw.replace(b"HERE / 'run.py'",b"HERE / '../run.py'"),
            raw+b'\nr=other\n', raw+b'\nlen=other\n', raw+b'\nr.plan=other\n',
            raw.replace(b'from pathlib import Path',b'from pathlib import PurePath'),
            raw.replace(b'assertEqual(len(',b'assertNotEqual(len('),
        ):
            self.assertEqual(fixture_cardinality_anchors(altered),())

    def test_ordered_overlap_is_not_cardinality_or_unordered_membership(self):
        from unittest_observations import fixture_written_anchors
        raw=b"""import importlib.util,unittest
from pathlib import Path
HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('fixture_runner', HERE / 'run.py')
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)
class Scenario(unittest.TestCase):
    def setUp(self): self.data,self.ids=r.catalog()
    def test_order(self):
        expected = self.data['profiles']['smoke']
        overlap = 'base.ready'
        self.assertIn(overlap, expected)
        actual = r.plan(self.data, self.ids, 'smoke', [overlap])
        self.assertEqual([row['id'] for row in actual], expected)
"""
        profiles={'smoke':['base.ready','base.second'],'fast':['base.ready','base.second']}
        self.assertEqual(fixture_written_anchors(raw,profiles),
                         (('ordered-overlap','Scenario','test_order',14,('smoke','base.ready')),))
        shifted=raw.replace(b"'smoke'",b"'fast'")
        self.assertEqual(fixture_written_anchors(shifted,profiles)[0][-1],('fast','base.ready'))
        self.assertEqual(fixture_written_anchors(raw,{'smoke':['base.second']}),())
        changes=(
            (b"r.catalog()",b"other.catalog()"),
            (b"self.assertIn",b"self.assertNotIn"),
            (b"'smoke', [overlap]",b"'fast', [overlap]"),
            (b"[row['id'] for row in actual]",b"{row['id'] for row in actual}"),
            (b"[row['id'] for row in actual]",b"len(actual)"),
            (b"actual], expected",b"actual], expected[::-1]"),
        )
        for old,new in changes:
            with self.subTest(replacement=new):
                self.assertEqual(fixture_written_anchors(raw.replace(old,new),profiles),())

    def test_fixture_written_subjects_never_read_with_stale_test_or_evaluator(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from catalog_observations import (_FIXTURE_ASSERTION_POLICIES, _FIXTURE_ASSERTION_REVISION,
            _FIXTURE_ASSERTION_TEST, fixture_written_subjects)
        from cohort_populations import PopulationEvaluatorUnavailable
        from producer_methods import observation

        verify=Mock()
        exact={_FIXTURE_ASSERTION_TEST:dict(mode='100644',oid='f'*40),
               **{policy:dict(mode='100644',oid='0'*40) for policy in _FIXTURE_ASSERTION_POLICIES}}
        source=SimpleNamespace(exact=exact,arguments=('repo',),verify_policy=verify)
        with patch('catalog_observations.git') as read:
            self.assertEqual(fixture_written_subjects(source,observation,{}),{})
            verify.assert_not_called()
            exact[_FIXTURE_ASSERTION_TEST]['oid']=_FIXTURE_ASSERTION_REVISION
            verify.side_effect=PopulationEvaluatorUnavailable('stale relationships')
            self.assertEqual(fixture_written_subjects(source,observation,{}),{})
            verify.assert_called_once_with(_FIXTURE_ASSERTION_POLICIES[0])
            read.assert_not_called()


    def test_sealed_unittest_names_requires_an_exact_complete_passing_block(self):
        from unittest_observations import sealed_unittest_names
        names=('test_count','test_order')
        cases=[f'{name} (__main__.CatalogTests) ... ok'.encode() for name in names]
        tail=[b'',b'-'*70,b'Ran 2 tests in 0.100s',b'',b'OK']
        raw=b'\r\n'.join([b'prior smoke',*cases,*tail,b'next smoke'])
        self.assertEqual(sealed_unittest_names(raw,'__main__.CatalogTests',names),names)
        variants=(raw.replace(b'test_order',b'test_count'),
                  raw.replace(b'Ran 2',b'Ran 3'),raw.replace(b'... ok',b'... skipped',1),
                  raw.replace(b'test_order',b'test_substitute'),raw.replace(b'OK',b'FAILED'),
                  raw+b'\n'+cases[0],raw.replace(cases[1],b'interposed\n'+cases[1]))
        for bad in variants:
            self.assertEqual(sealed_unittest_names(bad,'__main__.CatalogTests',names),())


    def test_named_cases_attach_only_after_affected_selection_attestation(self):
        from pathlib import Path
        from unittest.mock import patch
        from cell_review import canonical
        from qualification_evidence import parse_report

        head,tree='1'*40,'2'*40
        report=canonical(dict(schema='eveos.timed-qualification.v3',profile='affected',
            status='PASS',releaseEligible=False,inputSourceStable=True,
            inputSourceMaterial=dict(head=head,tree=tree,status=[],workingChanges={}),
            gates=[dict(gate='guardrails'),dict(gate='dex-contracts',commandEvidence={})]))
        cases=dict(scope='RECORDED_CATALOG_TEST_CASES_ONLY',caseNames=['test_a'])
        for attestation in ('VERIFIED_AFFECTED_SELECTION','UNVERIFIED_AFFECTED_SELECTION'):
            with (patch('qualification_evidence.git',return_value=b'{"gates":[]}'),
                  patch('role_obligations.recorded_affected_dex_gate',return_value={'recordedOutcome':'EXECUTED_PASS'}),
                  patch('role_obligations.affected_dex_command',return_value=dict(selectionAttestation=attestation)),
                  patch('manifest_observations.asset_audit_receipt',return_value=None),
                  patch('unittest_observations.guardrail_named_cases',return_value={'fixtureCatalogCases':cases}) as read):
                engineering={}
                parse_report(Path('.'),dict(commit=head,tree=tree),report,engineering=engineering,
                             report_path=Path('report.json'))
                result,=engineering.values()
                if attestation=='VERIFIED_AFFECTED_SELECTION':
                    self.assertEqual(result['fixtureCatalogCases'],cases)
                    read.assert_called_once()
                else:
                    self.assertNotIn('fixtureCatalogCases',result)
                    read.assert_not_called()


    def test_unavailable_optional_fixture_evidence_withholds_without_invalidating_receipt(self):
        from unittest.mock import patch
        from unittest_observations import catalog_guardrail_cases
        from subprocess import CalledProcessError

        for error in (FileNotFoundError('log vanished'), ValueError('artifact too large'),
                      SyntaxError('unsupported source'), KeyError('missing script'),
                      CalledProcessError(128,['git','show'])):
            with self.subTest(error=type(error).__name__):
                with patch('unittest_observations._catalog_guardrail_cases',side_effect=error):
                    self.assertIsNone(catalog_guardrail_cases(None,None,None,{}))


    def test_named_case_continuity_separates_input_and_interpreter_changes(self):
        from types import SimpleNamespace
        from unittest_observations import named_fixture_case_continuity

        file,runner,other='test.py','run.py','unrelated.py'
        def view(key,changed=False,names=None,evaluator=None,stale=False,mode='100644'):
            pins={file:'1'*40,runner:('2' if changed else '3')*40}
            graph=dict(nodes=[dict(path=path,oid=oid,mode=mode if path==runner else '100644')
                              for path,oid in {**pins,other:key*40}.items()])
            if stale:
                pins[file]='f'*40
            witness=dict(scope='RECORDED_CATALOG_TEST_CASES_ONLY',entry=file,suite='CatalogTests',
                         caseNames=names,directInputs=pins,directInputModes={p:mode if p==runner else '100644' for p in pins})
            if evaluator:
                witness['evaluatorSourceSha256']={'tools/dex/reader.py':evaluator*64}
            gate=dict(tree=key*40,commit=key*40,fixtureCatalogCases=witness)
            return SimpleNamespace(tree=key*40,commit=key*40,graph=graph,
                summary=dict(advisory=dict(nativeQualification=dict(affectedEngineeringGates=[gate] if names else []))))
        old=view('a',names=['test_first','test_second'],evaluator='4')
        clean,=named_fixture_case_continuity(old,view('b',names=['test_first','test_second'],evaluator='5'))
        self.assertEqual((clean['changedDirectInputs'],clean['evaluatorComparison']),([],'CHANGED'))
        mode_changed,=named_fixture_case_continuity(old,view('b',mode='100755'))
        self.assertEqual(mode_changed['changedDirectInputs'],[runner])
        old.summary['advisory']['nativeQualification']['affectedEngineeringGates'][0]['fixtureCatalogCases'].pop('directInputModes')
        old_modes,=named_fixture_case_continuity(old,view('b',mode='100755'))
        self.assertEqual((old_modes['changedDirectInputs'],old_modes['unverifiedDirectInputModes']),([],[runner,file]))
        hist,=named_fixture_case_continuity(old,view('b',changed=True))
        self.assertEqual((hist['state'],hist['changedDirectInputs'],hist['removedNames']),
                         ('HISTORICAL_ONLY',[runner],[]))
        legacy=view('b')
        legacy.graph['nodes'][1].pop('oid')
        incomplete,=named_fixture_case_continuity(old,legacy)
        self.assertEqual((incomplete['changedDirectInputs'],incomplete['unverifiedDirectInputs']),([],[runner]))
        for graph in ({},None,[]):
            legacy.graph=graph
            no_graph,=named_fixture_case_continuity(old,legacy)
            self.assertEqual((no_graph['changedDirectInputs'],no_graph['unverifiedDirectInputs']),([],[runner,file]))
            self.assertEqual(named_fixture_case_continuity(legacy,legacy),[])
        class ViewWithoutEvidence:
            summary={}
            @property
            def graph(self):
                raise AssertionError('No graph access without relevant evidence')
        self.assertEqual(named_fixture_case_continuity(ViewWithoutEvidence(),ViewWithoutEvidence()),[])
        fresh,=named_fixture_case_continuity(old,view('b',changed=True,names=['test_first','test_third']))
        self.assertEqual((fresh['state'],fresh['addedNames'],fresh['removedNames'],fresh['evaluatorComparison']),
                         ('FRESH_AND_PRIOR',['test_third'],['test_second'],'UNESTABLISHED'))
        self.assertFalse(any(fresh[key] for key in ('executionCarried','assertionSensitivityCarried','wholeClauseCarried')))
        stale,=named_fixture_case_continuity(old,view('b',names=['test_first'],stale=True))
        self.assertEqual(stale['state'],'HISTORICAL_ONLY')


    def test_same_source_named_execution_joins_written_cases_without_inferred_protection(self):
        from unittest.mock import patch
        from types import SimpleNamespace
        from cell_review import sha
        from named_case_evidence import fixture_case_execution_subjects
        from producer_methods import observation

        catalog='tools/fixtures/catalog.json'
        test='tools/fixtures/test_catalog.py'
        paths=(test,catalog,'package.json','tools/fixtures/run.py','tools/fixtures/fixture_catalog_reader.py',
               'tools/qualification/eveos_timed_qualification_execution.py')
        policies=('tools/dex/unittest_observations.py','tools/dex/qualification_evidence.py')
        source=SimpleNamespace(arguments=('repo',),ledger=dict(commit='1'*40,tree='2'*40),
            verify_policy=lambda name:None,exact={p:dict(mode='100644',oid='a'*40) for p in paths+policies})
        case=dict(scope='RECORDED_CATALOG_TEST_CASES_ONLY',entry=test,suite='CatalogTests',
            caseNames=['test_a','test_without_written_fact'],directInputs={p:'a'*40 for p in paths},
            directInputModes={p:'100644' for p in paths},
            logSha256='c'*64,evaluatorSourceSha256={p:sha(b'policy') for p in policies},
            assertionSensitivity=False,fixtureOutcomeCoverage=False,wholeClauseCarried=False)
        guard=dict(**source.ledger,scope='RECORDED_AFFECTED_ENGINEERING_GATE_ONLY',recordedOutcome='EXECUTED_PASS',
            releaseQualification=False,reportSha256='d'*64,fixtureCatalogCases=case,
            commandEvidence=dict(selectionAttestation='VERIFIED_AFFECTED_SELECTION'))
        view=SimpleNamespace(summary=dict(advisory=dict(nativeQualification=dict(affectedEngineeringGates=[guard]))))
        written={'fixture-written-cardinality-CatalogTests.test_a':(test,'Written count',{})}
        def get(*, pins=None):
            return fixture_case_execution_subjects(catalog,source,view,written,observation,receipt_pins=pins)
        with patch('snapshot.git',return_value=b'policy'):
            pins={}
            subjects,inputs=get(pins=pins)
            self.assertEqual(pins,{(test,'CatalogTests.test_a'):dict(reportSha256='d'*64,logSha256='c'*64)})
            self.assertEqual(list(subjects),['fixture-reported-pass-CatalogTests.test_a'])
            self.assertIn('not assertion sensitivity',next(iter(subjects.values()))[2]['reason'])
            self.assertTrue(set(paths+policies)<=set(inputs))
            for record,key,bad in ((guard,'commit','f'*40),(case,'assertionSensitivity',True),
                                   (case,'directInputs',{}),(case,'directInputModes',{}),(case,'evaluatorSourceSha256',{})):
                original=record[key]
                record[key]=bad
                rejected={}
                self.assertEqual(get(pins=rejected),({},()))
                self.assertEqual(rejected,{})
                record[key]=original
            # The same join follows a maintained context-awareness assertion to its own suite.
            awareness='tools/fixtures/test_context_awareness.py'
            target='tools/fixtures/context_awareness.py'
            aware_paths=(awareness,target,'tools/fixtures/context_inventory.py','package.json',paths[-1])
            source.exact.update({p:dict(mode='100644',oid='b'*40) for p in aware_paths[:3]})
            aw=dict(case,scope='RECORDED_CONTEXT_AWARENESS_TEST_CASES_ONLY',entry=awareness,suite='AwarenessTests',
                    caseNames=['test_real','test_unbound'],directInputs={p:source.exact[p]['oid'] for p in aware_paths},
                    directInputModes={p:'100644' for p in aware_paths})
            guard['contextAwarenessCases']=aw
            linked={awareness:{'AwarenessTests.test_real'}}
            subjects,used=fixture_case_execution_subjects(target,source,view,{},observation,linked_cases=linked)
            self.assertEqual(set(subjects),{'fixture-reported-pass-AwarenessTests.test_real'})
            self.assertIn(target,used)
            self.assertNotIn(catalog,used)



    def test_one_unsupported_guardrail_family_does_not_erase_the_other(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from cell_review import sha
        from unittest_observations import guardrail_named_cases

        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            out=root/'data/runtime/smoke-results/timed-qualification/affected-example'
            out.mkdir(parents=True)
            log=out/'guardrails.log'
            log.write_bytes(b'sealed')
            guard=dict(gate='guardrails',status='PASS',execution='executed',exitCode=0,
                log=log.relative_to(root).as_posix(),logSha256=sha(b'sealed'),
                qualificationNpmScript='test:guardrails:shared',
                commandEvidence={'logicalArgv':['npm','run','--silent','test:guardrails:shared']})
            with patch('unittest_observations._sealed_guardrail_suite',
                       side_effect=[{'caseNames':['test_a']},ValueError('unavailable awareness input')]) as read:
                result=guardrail_named_cases(root,'a'*40,out/'report.json',guard)
                self.assertEqual(result,{'fixtureCatalogCases':{'caseNames':['test_a']}})
                self.assertEqual(read.call_count,2)
