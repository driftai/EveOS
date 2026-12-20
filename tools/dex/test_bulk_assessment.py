"""Check bulk evidence boundaries and interrupted registry work."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import json
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from bulk_assessment import advance, apply
from bulk_methods import group_index, project
from cell_registry import SCHEMA
from cell_review import canonical, sha
from documentation_observations import UNIT
from registry import build, connect_readonly
from snapshot import Entry

class IndependentAdverseProjectionTests(unittest.TestCase):
    def test_named_adverse_obligations_remain_distinct_and_revision_bound(self):
        from advisory_health import attach_independent_subjects, independent_adverse_work_queue, independent_adverse_continuity
        ref=dict(kind='contract-divergence',witness='observations.json',claimSha256='claim')
        review=dict(commit='reviewed',scopeSha256='scope',cells=[dict(id='consumer',clauses=[ref])],
                    witnesses={'observations.json':'witness'})
        outcomes=dict(results={'refused-visit':'FAIL','accepted-retry':'FAIL','durable':'UNKNOWN','signal':'PASS'},
                      scopeFingerprint='row')
        producer=dict(path='core.js',mode='100644',revision='original',clauses={})
        consumer=dict(id='consumer',path='visit.js',mode='100644',revision='fixed-id',clauses={'contract-divergence':{}})
        scope=dict(scopes=[dict(id='consumer',kind='contract-divergence',dependencies={'core.js':dict(mode='100644',oid='original')},absentPaths=['new-input.js'])])
        scope['scopes'][0].update(unit='artifact-contract-subjects',units=[*outcomes['results'],'unobserved'])
        outcomes['interpretation']='The signal was observed only in the stated scope.'
        attach_independent_subjects([consumer],scope,review,{('observations.json','consumer','contract-divergence'):outcomes},'review')
        named=consumer['clauses']['contract-divergence']['subjectReview']
        self.assertEqual(named['subjects'],{**outcomes['results'],'unobserved':'UNKNOWN'})
        self.assertEqual((named['reviewerNote'],named['omittedSubjects'],named['wholeClauseCarried']),(outcomes['interpretation'],0,False))
        self.assertEqual(independent_adverse_work_queue({'consumer':consumer}),{'independently-reviewed-adverse-work':['consumer']})
        copied=dict(consumer,clauses={'contract-divergence':{'independentScope':consumer['clauses']['contract-divergence']}})
        evidence=copied['clauses']['contract-divergence']['independentScope']['adverseReview']
        self.assertEqual(evidence['subjects'],['accepted-retry','refused-visit'])
        self.assertEqual((evidence['witnessSha256'],evidence['correctionAuthority']),('witness','NOT_GRANTED_BY_REVIEW'))
        before={'consumer':copied,'core':producer}
        for after,state,recheck in (
                (before,'HISTORICAL_ADVERSE_NOT_RENEWED',[]),
                ({**before,'core':dict(producer,revision='edited')},'HISTORICAL_REASSESSMENT_REQUIRED',['consumer']),
                ({**before,'core':dict(path='core.js',revision='original')},'HISTORICAL_DEPENDENCY_EVIDENCE_UNAVAILABLE',[]),
                ({**before,'core':dict(path='core.js',revision='original'), 'new':dict(path='new-input.js',mode='100644',revision='new')},
                 'HISTORICAL_REASSESSMENT_REQUIRED',['consumer']),
                ({'different-id':copied,'core':producer},'HISTORICAL_TARGET_NOT_ACTIVE',[])):
            projected=independent_adverse_continuity(before,after)
            prior,=projected['observations']
            self.assertEqual((prior['state'],projected['reassessmentCandidates']),(state,recheck))
            self.assertFalse(prior['reviewCarried'])

class BulkAssessmentTest(unittest.TestCase):
    def test_presence_hints_require_the_verified_scorecard_lifecycle_scope(self):
        from advisory import cohort_presence_inputs
        view=SimpleNamespace(rows={'cell':dict(path='restored.py'),'other':dict(path='other.py')})
        proof=dict(comparisonScope='VERIFIED_LINEAR_REPLAY',oldLedgerSha256='prior',newLedgerSha256='tip',
                   lifecycleEventKinds={'cell':['retire','restore'],'other':['revise'],'new':['birth']})
        self.assertEqual(cohort_presence_inputs(view,proof,'prior','tip'),{'restored.py'})
        self.assertEqual(cohort_presence_inputs(view,{'cells':proof},'prior','tip'),{'restored.py'})
        self.assertFalse(cohort_presence_inputs(view,dict(proof,comparisonScope='ENDPOINTS_ONLY'),'prior','tip'))
        with self.assertRaisesRegex(ValueError,'does not bind'):
            cohort_presence_inputs(view,proof,'older','tip')
    def test_staged_receipt_only_and_assessment_only_dependencies_reopen_different_premises(self):
        from advisory import cohort_reassessment_inputs, include_historical_cohort_dependencies
        cell=dict(id='resolver',path='resolver.py',clauses={'dead-code':dict(observations={
            'statement-1':dict(runtimeWitnesses=[dict(receiptSha256='receipt')])})})
        scope=dict(scopes=[dict(id='resolver',kind='dead-code',dependencies={'resolver.py':{},'guide.md':{}},
                                absentPaths=['new-entry.py'])])
        inputs=cohort_reassessment_inputs(dict(cells=[cell]),scope,[('receipt',b'{"dependencies":{"catalog.json":"o"}}')])
        cohort=dict(runtimeObservedUnits=1,reassessmentInputs=inputs['resolver','dead-code'])
        row=dict(cell,clauses={'dead-code':dict(producerCohort=cohort)})
        view=SimpleNamespace(rows={'resolver':row})
        def preview(*paths, current=None):
            events=[dict(path=path) if isinstance(path,str) else path for path in paths]
            return include_historical_cohort_dependencies(view,dict(events=events,
                affectedCandidates=[],affectedCandidateCount=0),**({} if current is None else dict(current_rows=current)))
        receipt,=preview('catalog.json')['historicalCohortRechecks']
        self.assertEqual((receipt['changedAssessmentInputs'],receipt['changedRuntimeInputs']),
                         ([],{'receipt':['catalog.json']}))
        scope_only,=preview('guide.md')['historicalCohortRechecks']
        self.assertEqual((scope_only['changedAssessmentInputs'],scope_only['changedRuntimeInputs']),(['guide.md'],{}))
        self.assertFalse(receipt['wholeAssessmentCarried'])
        self.assertTrue(preview('new-entry.py')['historicalCohortRechecks'])
        self.assertFalse(preview('unrelated.py')['affectedCandidates'])
        self.assertFalse(preview('resolver.py')['historicalCohortRechecks'])
        mixed,=preview('resolver.py','catalog.json','guide.md')['historicalCohortRechecks']
        self.assertEqual((mixed['changedAssessmentInputs'],mixed['changedRuntimeInputs']),(['guide.md'],{'receipt':['catalog.json']}))
        moved,=preview('resolver.py','guide.md',current={'resolver':{'path':'moved.py'}})['historicalCohortRechecks']
        self.assertEqual(moved['path'],'moved.py')
        self.assertFalse(preview('resolver.py','catalog.json',current={})['affectedCandidates'])
        self.assertFalse(preview(dict(id='resolver',kind='retirement-proposal',path='resolver.py'),'catalog.json')['affectedCandidates'])
        cohort.pop('reassessmentInputs')
        old=preview('catalog.json')
        self.assertEqual(old['historicalCohortProvenanceUnavailable'][0]['state'],'PROVENANCE_UNAVAILABLE')
        self.assertFalse(old['affectedCandidates'])
        cohort.update(assessmentId='semantic-review',populationEstablished=True,eligible=1,runtimeObservedUnits=0)
        semantic=preview('catalog.json')
        self.assertEqual(semantic['historicalCohortProvenanceUnavailable'][0]['state'],'PROVENANCE_UNAVAILABLE')
        self.assertFalse(semantic['affectedCandidates'])
        cohort.update(populationEstablished=False,eligible=0)
        self.assertFalse(preview('catalog.json')['historicalCohortProvenanceUnavailable'])
    def test_staged_owner_change_selects_only_the_unchanged_predecessor(self):
        from index_admission import include_historical_contract_peers
        active=[(k,k+'.js','oid','100644') for k in ('old','new','unrelated')]
        route=dict(id='route',kind='guarded-owner-route',status='INVESTIGATE',members=['old','new'],
                   ownerRoute=dict(predecessor='old',successor='new'))
        view=SimpleNamespace(group_membership=dict(old=[route],new=[route]),
            graph=dict(nodes=[dict(id=row[0],subsystem='source') for row in active]))
        def impact(*ids):
            result=dict(events=[dict(id=key,kind='revision-proposal') for key in ids],
                        affectedCandidates=[],affectedCandidateCount=0)
            return include_historical_contract_peers(view,result,active)
        owner=impact('new')
        self.assertEqual(owner['affectedCandidates'],[dict(id='old',path='old.js',state='reassessment-candidate',
            reasons=['historical-advisory-peer:guarded-owner-route'])])
        self.assertEqual(owner['historicalPeerReviewSubsystems'],['source'])
        for staged in (('old',),('unrelated',),('old','new')):
            self.assertEqual(impact(*staged)['affectedCandidates'],[])
    def test_guarded_written_owner_route_is_a_predecessor_only_candidate(self):
        import os
        from advisory import candidates
        from advisory_source import SourceInventory
        from producer_methods import ProducerMethods
        facade = ("Old.run = function(input) { if (window.New && typeof New.run === 'function') "
                  "return New.run(input); return []; };")
        scripts = {'old.js':facade, 'new.js':'New.run = input => actual(input);',
                   'overlap.js':facade.replace('Old.run','Overlap.run').replace('return New.run(input)', 'return New.run(5)'),
                   'shadow.js':facade.replace('Old.run','Shadow.run').replace('return [];', 'var New = {};'),
                   'misc.js':'Other.run = input => actual(input);',
                   'nested.js':'register(() => { '+facade.replace('Old.run','Nested.run')+' });'}
        rows={p:dict(path=p,category='source-candidate',subsystem='fixture') for p in scripts}
        with SourceInventory(Path(os.environ['DEX_TEST_PARSER'])) as inventory:
            for name,body in scripts.items():
                inventory.observe(name,SimpleNamespace(path=name),{},body,())
            groups,_,_=candidates(rows,inventory.cells,{'groups':[]})
        route,=[group for group in groups if group['kind']=='guarded-owner-route']
        self.assertEqual(route['members'],['old.js','new.js'])
        self.assertTrue(route['ownerRoute']['hasExplicitFallback'])
        indexed=group_index(dict(groups=groups),rows.keys())
        self.assertNotIn('outdated-code',indexed['new.js'])
        result=project(dict(path='old.js',category='unclassified',advisory=dict(populations={},deprecationLines=[2])),
                       indexed['old.js'])
        evidence,=[record for record in result if record[0]=='outdated-code']
        self.assertEqual(evidence[1:3],('CANDIDATE',0))
        self.assertIn(b'guarded-owner-route',evidence[4])
        self.assertIn(b'source-deprecation-annotation',evidence[4])
        self.assertEqual(route['status'],'INVESTIGATE')
        owner=ProducerMethods.__new__(ProducerMethods)
        owner.view=SimpleNamespace(group_membership={'old.js':[route]},rows=rows,
                                   relationship_rows=lambda *a: ())
        owner.source=SimpleNamespace(exact={p:{'mode':'100644'} for p in rows})
        proposal=owner.partial(dict(id='old.js',path='old.js',advisory={}), 'outdated-code')
        self.assertEqual(proposal['subjects']['guarded-owner-route-1']['path'],'new.js')
        self.assertTrue(all(o['result']=='UNKNOWN' for o in proposal['observations'].values()))
        rows['ambiguous.js']=rows['new.js']
        ambiguous=dict(inventory.cells)
        ambiguous['ambiguous.js']=ambiguous['new.js']
        self.assertFalse(any(g['kind']=='guarded-owner-route' for g in candidates(rows,ambiguous,{'groups':[]})[0]))

    def prepare_bulk_fixture(self):
        temp = TemporaryDirectory(prefix='dex-bulk-test-')
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.repo = root/'repo'
        self.repo.mkdir()
        self.source = root/'sealed.sqlite3'
        self.output = root/'working.sqlite3'
        self.scorecard = root/'scorecard'
        self.scorecard.mkdir()
        commit,tree,ledger = 'a'*40,'b'*40,'e'*64
        cells, score_rows = [], []
        for identity,category,population in (
            ('a','source-candidate',{'registered-functional-use':{'unknown':1},
                                     'first-party-line-policy':{'beneficial':1}}),
            ('b','source-candidate',{'first-party-line-policy':{'adverse':1},
                                     'direct-suite-reachability':{'beneficial':1,'unknown':3}}),
            ('c','unclassified',{}),
        ):
            path,revision = ('a.md' if identity=='a' else identity+'.js'),'c'*40
            cells.append((identity,path,revision,'100644',12,'test',category,'source','draft-ledger','fixture',1,'not-assessed'))
            score_rows.append(dict(id=identity,path=path,revision=revision,mode='100644',subsystem='test',category=category,
                functionalMemberships=1,advisory=dict(populations=population)))
        score_rows[1]['advisory']['executionReceipts']=['f'*64]
        build(self.source,commit,tree,cells)
        with closing(sqlite3.connect(self.source)) as db, db:
            db.executescript(SCHEMA)
            db.execute('INSERT INTO evidence VALUES (?,?,?)',(ledger,'PRODUCER_DRAFT',10))
            db.execute('INSERT INTO producer_assessments VALUES (?,?,?,?,?,?,?,?,?)',
                       ('a','structural-hygiene','READY_FOR_REVIEW','id','scope','packet','release','manual',0))
        raw = b''.join(canonical(row) for row in score_rows)
        candidates = canonical(dict(groups=[dict(kind='shared-api-literal',id='known',members=['a','b'])]))
        (self.scorecard/'cell-scorecard.jsonl').write_bytes(raw)
        (self.scorecard/'advisory-candidates.json').write_bytes(candidates)
        summary=canonical(dict(advisory=dict(schema='eveos.dex.advisory.v1',runtimeReceiptDigests=['f'*64]),commit=commit,tree=tree,ledgerSha256=ledger,
            activeCells=3,cellRowsSha256=sha(raw),artifactHashes={'cell-scorecard.jsonl':sha(raw),
                                                                'advisory-candidates.json':sha(candidates)}))
        (self.scorecard/'summary.json').write_bytes(summary)
        self.registry_pin = sha(self.source.read_bytes())
        self.score_pin = sha(summary)
        entries=[Entry(row[1],row[3],'blob',row[2],12) for row in cells]
        fake = patch('bulk_assessment.snapshot', return_value=(commit,tree,entries))
        self.addCleanup(fake.stop)
        fake.start()

    def run_bulk(self, **options):
        return apply(self.repo,'HEAD',self.source,self.registry_pin,self.scorecard,self.score_pin,self.output,**options)
    def test_exact_cartesian_census_resume_and_bounds(self):
        self.prepare_bulk_fixture()
        partial = self.run_bulk(batch_size=1,max_batches=1)
        self.assertEqual((partial['obligations'],partial['processedCells'],partial['complete']),(30,1,False))
        self.assertEqual(partial['clauses']['structural-hygiene']['producer'],{'READY_FOR_REVIEW':1,'UNASSESSED':2})
        self.assertEqual(partial['clauses']['dead-code']['bulk'],{'PENDING':2,'UNRESOLVED':1})
        finished = self.run_bulk(batch_size=2)
        self.assertTrue(finished['complete'])
        self.assertEqual(finished['run']['cellsProcessed'],2)
        self.assertEqual(finished['wholeClauseDecisionsAdded'],0)
        self.assertEqual(finished['methodCoverage']['contract-divergence']['candidate:shared-api-literal'],
                         dict(obligations=2,candidateSightings=2))
        self.assertEqual(finished['methodCoverage']['dead-file']['population:registered-functional-use'],
                         dict(obligations=1,measuredUnits=0,unknownUnits=1))
        self.assertEqual(finished['inputEvidence'],dict(runtimeReceipts=1,qualificationReports=0,
                          producerPacketObligations=1,historicalEvidenceImported=False))
        with closing(connect_readonly(self.output)) as db:
            states={(r[0],r[1]):(r[2],r[3]) for r in db.execute(
                'SELECT cell,clause,bulk_status,measured_units FROM assessment_obligations')}
            self.assertEqual(len(states),30)
            self.assertEqual(states['a','structural-hygiene'],('PRODUCER_PACKET',0))
            self.assertEqual(states['a','dead-file'],('UNRESOLVED',0))
            self.assertEqual(states['b','structural-hygiene'],('BOUNDED_FINDING',1))
            self.assertEqual(states['b','dead-code'],('BOUNDED_MEASURED',1))
            self.assertEqual(states['b','contract-divergence'],('CANDIDATE',0))
            self.assertEqual(states['c','categorization'],('UNRESOLVED',0))
        repeated = self.run_bulk()
        self.assertEqual(repeated['run']['cellsProcessed'],0)
        self.assertEqual(repeated['clauses'],finished['clauses'])
        self.assertEqual(sha(self.source.read_bytes()),self.registry_pin)

    def test_bulk_projects_exact_retained_execution_inputs(self):
        self.prepare_bulk_fixture()
        rowsfile = self.scorecard/'cell-scorecard.jsonl'
        rows = [json.loads(line) for line in rowsfile.read_bytes().splitlines()]
        item = rows[1]['advisory']
        item['populations']['native-qualification-contract'] = {'beneficial':1}
        binding = dict(sha256='1'*64, profile='affected',
                       fixtureLogEvidence=dict(state='MATCHED_SEALED_GATE_LOG'))
        contract = dict(fixture='smoke', revision=rows[1]['revision'],
                        dependenciesSha256='2'*64, evidenceKind='VALIDATED_FIXTURE_CONTRACT',
                        qualificationReports=[binding])
        item['nativeContracts']=[contract]
        summaryfile = self.scorecard/'summary.json'
        summary = json.loads(summaryfile.read_bytes())
        summary['advisory']['nativeQualification']=dict(reports=[dict(sha256='1'*64,profile='affected')])

        def repin():
            raw = b''.join(canonical(row) for row in rows)
            rowsfile.write_bytes(raw)
            summary['artifactHashes']['cell-scorecard.jsonl']=summary['cellRowsSha256']=sha(raw)
            raw = canonical(summary)
            summaryfile.write_bytes(raw)
            self.score_pin = sha(raw)

        for source,key,wrong in ((binding,'sha256','3'*64),(binding,'profile','release'),
                                 (contract,'revision','4'*40),(item,'executionReceipts',['5'*64])):
            old = source[key]
            source[key]=wrong
            repin()
            with self.assertRaisesRegex(ValueError,'differs from its scorecard evidence'):
                self.run_bulk(batch_size=3)
            self.assertFalse(self.output.exists())
            source[key]=old
        repin()
        report=self.run_bulk(batch_size=3)
        self.assertEqual(report['wholeClauseDecisionsAdded'],0)
        with closing(connect_readonly(self.output)) as db:
            retained = {kind:json.loads(body)['retainedExecutionReference'] for kind,body in db.execute(
                "SELECT clause,body FROM bulk_clause_evidence JOIN bulk_witnesses ON digest=witness_sha256 "
                "WHERE cell='b' AND clause IN ('dead-code','test-vitality')")}
        self.assertEqual(retained['dead-code']['runtimeReceiptSha256'],['f'*64])
        self.assertEqual(retained['test-vitality']['nativeFixtureContracts'][0]['qualificationReports'],[binding])
        self.assertTrue(all(ref['wholeClauseCarried'] is False for ref in retained.values()))

    def test_parsed_without_a_peer_is_not_a_dup_code_candidate(self):
        from advisory import clause_coverage
        def row(cell,peers):
            return dict(id=cell,category='unclassified',advisory=dict(populations={},
                definitionOverlap=dict(eligible=3,withExactPeer=peers)))
        rows=[row('shape-only',0),row('renamed-a',0),row('renamed-b',0),row('exact',1)]
        group=dict(kind='binding-name-independent-definition',id='rename-group',members=['renamed-a','renamed-b'])
        by_cell=group_index(dict(groups=[group]),{item['id'] for item in rows})
        self.assertEqual(project(rows[0],by_cell['shape-only']),[])
        for item in rows[1:]:
            projected,=project(item,by_cell[item['id']])
            self.assertEqual(projected[:3],('dup-code','CANDIDATE',0))
        self.assertEqual(clause_coverage(rows,[group])['dup-code']['scannedCells'],4)
        self.assertEqual(clause_coverage(rows,[group])['dup-code']['cells'],3)

    def test_advisory_peer_review_binds_raw_spans_without_issuing_a_verdict(self):
        from advisory_query import View
        from test_dex import GenesisContract

        f=GenesisContract()
        self.addCleanup(f.doCleanups)
        f.setUp()
        view=View.__new__(View)
        view.repo,view.commit=f.root,f.git('rev-parse','HEAD').decode().strip()
        view.rows,view.nodes,spans={},{},[]
        for cid,path in [('a','tools/demo/a.js'),('b','tools/demo/b.js')]:
            revision=f.git('rev-parse','HEAD:'+path).decode().strip()
            view.rows[cid]=dict(id=cid,path=path,revision=revision,subsystem='demo',category='source-candidate')
            view.nodes[cid]=dict(path=path,mode='100644',oid=revision,category='source-candidate',coverage='candidate-analysis')
            spans.append(dict(cell=cid,line=1,endLine=1,symbol=cid))
        view.group_membership={'a':[dict(kind='binding-name-independent-definition',id='pair',members=['a','b'],definitions=spans)]}
        result,=view.definition_peer_review('a',1)
        self.assertEqual(result['state'],'STRUCTURAL_PEER_BEHAVIOR_UNREVIEWED')
        self.assertEqual(result['left']['spanSha256'],sha(f.git('show','HEAD:tools/demo/a.js')))
        self.assertEqual(result['right']['spanSha256'],sha(f.git('show','HEAD:tools/demo/b.js')))
        spans[-1]['endLine']=2
        with self.assertRaisesRegex(ValueError,'outside the exact source'):
            view.definition_peer_review('a',1)
        spans[-1]['endLine']=1
        view.rows['b']['revision']='0'*40
        with self.assertRaisesRegex(ValueError,'exact source revision'):
            view.definition_peer_review('a',1)

    def test_boolean_acknowledgment_is_not_completion(self):
        from structural_measurement import completion_signal_observation
        def row(ack,post,claim):
            return dict(acknowledged=ack,postcondition=post,completionClaim=claim)
        cases=dict(pending=row(True,False,False),completed=row(True,True,True),
                   refused=row(False,False,False),failed=row(True,False,False),missing=row(None,False,False))
        self.assertEqual(completion_signal_observation(cases)['state'],'UNKNOWN')
        result=completion_signal_observation(cases,same_operation=True)
        self.assertEqual(result['state'],'COMPATIBLE_WITHIN_OBSERVED_PHASES')
        self.assertFalse(result['wholeContractEstablished'])
        collapsed=dict(cases,pending=row(True,False,True))
        self.assertEqual(completion_signal_observation(collapsed,same_operation=True)['counterexample'],'pending')
        no_receipt=dict(cases,missing=row(None,False,True))
        self.assertEqual(completion_signal_observation(no_receipt,same_operation=True)['counterexample'],'missing')
        incomplete=dict(cases); incomplete.pop('refused')
        self.assertEqual(completion_signal_observation(incomplete,same_operation=True)['state'],'UNKNOWN')
        one_exact={'refused':row(False,False,True)}
        self.assertEqual(completion_signal_observation(one_exact,same_operation=True)['counterexample'],'refused')
        self.assertEqual(completion_signal_observation(one_exact)['state'],'UNKNOWN')
        self.assertEqual(completion_signal_observation({'refused':row(None,False,True)},same_operation=True)['state'],'UNKNOWN')

    def test_signal_candidate_witness_reopens_only_changed_observations(self):
        ids={'a','b','c'}
        stable=dict(kind='boolean-signal-contract',id='stable-signal',members=['a','b'],
                    signalSites=[dict(cell='a',role='write',line=1),dict(cell='b',role='compare',line=5)])
        control=dict(kind='shared-api-literal',id='control',members=['b','c'])
        changed=dict(stable,signalSites=[dict(cell='a',role='write',line=1),dict(cell='b',role='compare',line=6)])
        previous=group_index(dict(groups=[stable,control]),ids)
        current=group_index(dict(groups=[changed,control]),ids)
        def result(index,cell):
            row=dict(category='unclassified',advisory=dict(populations={}))
            return project(row,index[cell])
        for cell in ('a','b'):
            first,=result(previous,cell)
            second,=result(current,cell)
            self.assertEqual(first[:3],('contract-divergence','CANDIDATE',0))
            self.assertEqual(second[:3],first[:3])
            self.assertNotEqual(first[3],second[3])
        self.assertEqual(result(previous,'c'),result(current,'c'))

    def test_unresolved_producer_packet_does_not_suppress_bulk_evidence(self):
        self.prepare_bulk_fixture()
        with closing(sqlite3.connect(self.source)) as db, db:
            db.executemany('INSERT INTO producer_assessments VALUES (?,?,?,?,?,?,?,?,?)',[
                ('b',clause,'UNRESOLVED',clause,'scope','partial-packet',None,'manual',1)
                for clause in ('structural-hygiene','test-vitality')])
        self.registry_pin=sha(self.source.read_bytes())
        report=self.run_bulk()
        self.assertEqual(report['wholeClauseDecisionsAdded'],0)
        with closing(connect_readonly(self.output)) as db:
            evidence=dict((r[0],tuple(r[1:])) for r in db.execute('''
                SELECT clause,producer_status,bulk_status,measured_units,packet_sha256
                FROM assessment_obligations WHERE cell='b' AND packet_sha256 IS NOT NULL'''))
        self.assertEqual(evidence,{
            'structural-hygiene':('UNRESOLVED','BOUNDED_FINDING',1,'partial-packet'),
            'test-vitality':('UNRESOLVED','UNRESOLVED',0,'partial-packet')})

    def test_file_use_candidate_never_represents_execution_or_displaces_producer(self):
        self.prepare_bulk_fixture()
        path,revision='a.md','c'*40
        proof=dict(state='REGISTERED_NOT_EXECUTION',path=path,revision=revision,fixture='demo',role='declared-source')
        with patch('bulk_assessment.declared_file_uses',return_value={path:[proof,dict(proof,fixture='other')]}):
            report=self.run_bulk()
            self.assertEqual(report['wholeClauseDecisionsAdded'],0)
            self.assertEqual(report['clauses']['dead-file']['bulk'],{'CANDIDATE':1,'UNRESOLVED':2})
            self.assertEqual(report['methodCoverage']['dead-file']['candidate:source-bound-file-use'],
                             dict(obligations=1,candidateSightings=2))
            with closing(connect_readonly(self.output)) as db:
                body,units=db.execute("""SELECT body,measured_units FROM bulk_witnesses JOIN bulk_clause_evidence
                    ON digest=witness_sha256 WHERE cell='a' AND clause='dead-file'""").fetchone()
                self.assertEqual(units,0)
                self.assertEqual({item['fixture'] for item in json.loads(body)['candidates']},{'demo','other'})
                self.assertEqual(db.execute("SELECT bulk_status FROM assessment_obligations WHERE cell='a' AND "
                                             "clause='structural-hygiene'").fetchone()[0],'PRODUCER_PACKET')
            with self.assertRaisesRegex(ValueError,'current revision or method'):
                with patch('bulk_assessment.declared_file_uses',return_value={path:[dict(proof,path='same-blob.md')]}):
                    self.run_bulk()

    def test_backlink_witnesses_require_both_revisions_and_deduplicate_sources(self):
        self.prepare_bulk_fixture()
        artifact='documentation-file-links.json'
        revision='c'*40
        valid=dict(line=12,destination='c.js',result='PASS',targetRevision=revision)
        summary=json.loads((self.scorecard/'summary.json').read_bytes())

        def pin_links(source_revision, links):
            evidence=canonical({'a.md':dict(unit=UNIT,revision=source_revision,links=links)})
            (self.scorecard/artifact).write_bytes(evidence)
            summary['artifactHashes'][artifact]=sha(evidence)
            payload=canonical(summary)
            (self.scorecard/'summary.json').write_bytes(payload)
            self.score_pin=sha(payload)

        for source, link, error in (
            ('d'*40,valid,'source revision'),
            (revision,dict(valid,targetRevision='d'*40),'target revision'),
            (revision,dict(valid,destination='untracked.js'),'target is not tracked'),
        ):
            pin_links(source,[link])
            with self.assertRaisesRegex(ValueError,error):
                self.run_bulk()
            self.assertFalse(self.output.exists())
        pin_links(revision,[valid,dict(valid,line=3),dict(valid,destination='a.md'),
                            dict(valid,destination='missing.js',result='FAIL')])
        self.run_bulk(batch_size=1,max_batches=2)
        finished=self.run_bulk()
        counts=finished['clauses']['documentation-vitality']
        self.assertEqual(counts['bulk'],{'BOUNDED_MEASURED':1,'UNRESOLVED':2})
        self.assertEqual(finished['wholeClauseDecisionsAdded'],0)
        with closing(connect_readonly(self.output)) as db:
            row=db.execute("""SELECT body FROM bulk_witnesses JOIN bulk_clause_evidence
                ON digest=witness_sha256 WHERE cell='c' AND clause='documentation-vitality'""").fetchone()
        self.assertEqual(json.loads(row[0])['trackedDocumentationBacklinks'],dict(
            targetPath='c.js',targetRevision=revision,
            sources=[dict(cell='a',path='a.md',revision=revision,line=3)]))

    def test_concurrent_batches_advance_the_shared_cursor_once(self):
        self.prepare_bulk_fixture()
        with ThreadPoolExecutor(max_workers=2) as workers:
            futures=[workers.submit(self.run_bulk,batch_size=1) for _ in range(2)]
            reports=[task.result(timeout=15) for task in futures]
        self.assertEqual(sum(report['run']['cellsProcessed'] for report in reports),3)
        self.assertTrue(all(report['complete'] for report in reports))

    def test_wrong_input_pins_and_changed_working_rows_fail_closed(self):
        self.prepare_bulk_fixture()
        pin,self.score_pin = self.score_pin,'0'*64
        with self.assertRaisesRegex(ValueError,'Bulk input digest'):
            self.run_bulk()
        self.assertFalse(self.output.exists())
        self.score_pin=pin
        self.run_bulk(batch_size=1,max_batches=1)
        with closing(sqlite3.connect(self.output)) as db, db:
            db.execute("UPDATE bulk_clause_evidence SET status='CANDIDATE' WHERE clause='dead-file'")
        with self.assertRaisesRegex(ValueError,'evidence differs'):
            self.run_bulk()
        with closing(connect_readonly(self.output)) as db:
            self.assertEqual(db.execute('SELECT processed_cells FROM bulk_checkpoint').fetchone()[0],1)

    def test_batch_failure_rolls_back_cursor_and_witnesses(self):
        self.prepare_bulk_fixture()
        self.run_bulk(batch_size=1,max_batches=1)
        with closing(sqlite3.connect(self.output)) as db, db:
            initial=db.execute('SELECT count(*) FROM bulk_witnesses').fetchone()
        def interrupted(db,*args):
            db.execute("""CREATE TEMP TRIGGER fixture_interrupt BEFORE INSERT ON bulk_clause_evidence
                       WHEN new.cell='b' BEGIN SELECT RAISE(ABORT,'fixture interrupted'); END""")
            return advance(db,*args)
        with patch('bulk_assessment.advance',side_effect=interrupted):
            with self.assertRaisesRegex(sqlite3.IntegrityError,'fixture interrupted'):
                self.run_bulk()
        with closing(sqlite3.connect(self.output)) as db, db:
            self.assertEqual(db.execute('SELECT processed_cells FROM bulk_checkpoint').fetchone(),(1,))
            self.assertEqual(db.execute('SELECT count(*) FROM bulk_witnesses').fetchone(),initial)
        self.assertTrue(self.run_bulk()['complete'])

if __name__=='__main__':
    unittest.main()
