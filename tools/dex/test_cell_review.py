"""Independent negative controls for admission scope and evidence aggregation."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
import uuid

from cell_review import SCHEMA, assess, sha, trusted_review, measure, write_assessment_readback
from ledger import seed
from snapshot import Entry


def sample(ident, path, oid, *, passed, failed=0, unknown=0, criticality='normal'):
    return dict(id=ident,path=path,mode='100644',revision=oid,criticality=criticality,
                clauses=[{'kind':'test-vitality','unit':'negative-control','pass':passed,
                          'fail':failed,'unknown':unknown,'witness':'test.log'}])


class WrittenBootAssetUse(unittest.TestCase):
    def test_mixed_literal_chunk_keeps_only_unique_bound_local_roles(self):
        from manifest_observations import (ASSET_ASSEMBLY, ASSET_OWNER, CHUNK_ASSEMBLY, CHUNK_LOADER,
            CHUNK_START, ENTRY_PAGE, POLICY, READERS, asset_use_candidates, boot_population, declarations)

        reader,pin=READERS['script-chunk']
        peer,mixed,target='js/peer.js','js/mixed.js','js/target.js'
        external='https://example.invalid/declaration.js'
        ordered=(peer,mixed,CHUNK_LOADER,ASSET_OWNER,reader)
        tags=[f'<script src="{p}"></script>' for p in ordered]
        exact={p:dict(mode='100644',oid='a'*40) for p in (*ordered,ENTRY_PAGE,POLICY,'js/other.js',target)}
        exact[reader]['oid']=pin
        chunk=lambda *items:(CHUNK_START+repr(list(items))+');').splitlines()
        original={ENTRY_PAGE:tags,CHUNK_LOADER:CHUNK_ASSEMBLY,ASSET_OWNER:ASSET_ASSEMBLY,
                  peer:chunk('js/other.js'),mixed:chunk(external,target)}
        def read(path=target,documents=original):
            known=declarations(exact,documents)
            return list(asset_use_candidates(path,exact,known,boot_population(exact,documents,known)))
        result,=read()
        self.assertEqual((result['declaration'],result['ordinal'],result['reader']),(mixed,2,reader))
        self.assertEqual(result['declarationKind'],'MIXED_LITERAL_CHUNK_LOCAL_TARGET')
        self.assertFalse(result['runtimeLoadingEstablished'] or result['wholeClauseCarried'])
        self.assertEqual(set(result['dependencies']),{target,ENTRY_PAGE,*ordered,POLICY})
        from collections import defaultdict
        from types import SimpleNamespace
        from producer_methods import ProducerMethods
        method=ProducerMethods.__new__(ProducerMethods)
        method.view=SimpleNamespace(group_membership=defaultdict(list))
        def proposal(docs):
            known=declarations(exact,docs)
            method.source=SimpleNamespace(exact=exact,asset_inventory=(known,boot_population(exact,docs,known)))
            return method.partial(dict(id='target',path=target,advisory={}), 'dead-file')
        plan=proposal(original)
        self.assertEqual(plan['applicability'],'undetermined')
        self.assertEqual({k:v['result'] for k,v in plan['observations'].items()},
                         {'written-boot-role-1':'PASS','whole-clause-closure':'UNKNOWN'})
        self.assertTrue({target,ENTRY_PAGE,*ordered,POLICY}<=set(plan['evidence']))
        self.assertFalse(read(external))
        self.assertFalse(read(documents=dict(original,**{ENTRY_PAGE:[*tags[:2],'<script>opaque()</script>',*tags[2:]]})))
        duplicates=dict(original,**{peer:chunk('js/other.js',target)})
        self.assertEqual([row['declaration'] for row in read(documents=duplicates)],[peer])
        exact[reader]['oid']='b'*40
        self.assertFalse(read())
        self.assertFalse(proposal(original).get('observations'))


class WrittenTargetAssertion(unittest.TestCase):
    def test_binds_actual_operand_and_refuses_unrelated_or_ambiguous_targets(self):
        from flow_evidence import written_target_assertions

        owner=b'def check(value):\n    return value+1\n'
        original=(b'import unittest\nfrom owner import check as verified\n'
                  b'class Suite(unittest.TestCase):\n    def test_case(self):\n'
                  b'        self.assertEqual(\n            verified(1), 2)\n')
        self.assertEqual(written_target_assertions(owner,original,'owner'),
                         (('Suite.test_case','check',5,'assertEqual',2,6,12),))
        variants=(
            original.replace(b'verified(1), 2',b'2, verified(1)'),
            original.replace(b'verified(1), 2',b'True or verified(1), 2'),
            original.replace(b'        self.assertEqual(',b'        verified(1)\n        self.assertEqual(')
                    .replace(b'verified(1), 2',b'2, 2'),
            original.replace(b'from owner import',b'from elsewhere import check\nfrom owner import')
                    .replace(b'verified(1), 2',b'check(1), verified(2)'),
            original.replace(b'        self.assertEqual(',b'        self.assertEqual=lambda *args: None\n        self.assertEqual('),
            original.replace(b'    def test_case',b'    def assertEqual(self,*args): pass\n    def test_case'),
            original.replace(b'        self.assertEqual(',b'        setattr(self,"assertEqual",lambda *args: None)\n        self.assertEqual('),
        )
        for altered in variants:
            self.assertEqual(written_target_assertions(owner,altered,'owner'),())
        self.assertEqual(written_target_assertions(owner+owner,original,'owner'),())


    def test_marks_only_single_call_exception_intent_without_runtime_credit(self):
        from flow_evidence import written_target_assertions

        owner=b'def check(value):\n    return value+1\n'
        original=(b'import unittest\nfrom owner import check as verified\n'
                  b'class Suite(unittest.TestCase):\n    def test_case(self):\n'
                  b'        with self.assertRaises(ValueError):\n'
                  b'            verified(1)\n')
        self.assertEqual(written_target_assertions(owner,original,'owner'),
                         (('Suite.test_case','check',5,'assertRaises(ValueError)',2,6,12),))
        exact_regex=original.replace(b'assertRaises(ValueError)',b'assertRaisesRegex(ValueError, "refused")')
        self.assertEqual(written_target_assertions(owner,exact_regex,'owner'),
                         (('Suite.test_case','check',5,"assertRaisesRegex(ValueError, 'refused')",2,6,12),))
        for edited in (exact_regex.replace(b'"refused"',b'expected'),
                       exact_regex.replace(b'ValueError',b'Exception'),
                       exact_regex.replace(b'"refused"',b'""'),
                       exact_regex.replace(b'"refused"',b'"["'),
                       exact_regex.replace(b'"refused"',b'"x{9999999999999999999999}"'),
                       exact_regex.replace(b'    def test_case',b'    def assertRaisesRegex(self,*args): pass\n    def test_case')):
            self.assertEqual(written_target_assertions(owner,edited,'owner'),())
        for altered in (
            original.replace(b'ValueError',b'Exception'),
            original.replace(b'verified(1)',b'other(verified(1))'),
            original.replace(b'            verified(1)',b'            other()\n            verified(1)'),
            original.replace(b'ValueError):',b'ValueError) as observed:'),
            original.replace(b'    def test_case',b'    def assertRaises(self,*args): pass\n    def test_case'),
        ):
            self.assertEqual(written_target_assertions(owner,altered,'owner'),())


    def test_exception_budget_cannot_displace_direct_assertions(self):
        from flow_evidence import written_target_assertions

        header='import unittest\nfrom owner import check\nclass Suite(unittest.TestCase):\n'
        rejections=''.join(f'    def test_a{i}(self):\n        with self.assertRaises(ValueError): check(1)\n'
                           for i in range(10))
        direct='    def test_z(self):\n        self.assertEqual(check(1), 2)\n'
        result=written_target_assertions(b'def check(value): return value+1\n',(header+rejections+direct).encode(),'owner')
        self.assertEqual((len(result),result[0][0]),(9,'Suite.test_z'))
        self.assertTrue(all(row[3]=='assertRaises(ValueError)' for row in result[1:]))


    def test_materialization_only_follows_unshadowed_single_operand_wrapper(self):
        from flow_evidence import written_target_assertions

        owner=b'def check(value):\n    yield value\n'
        original=(b'import unittest\nfrom owner import check\nclass Suite(unittest.TestCase):\n'
                  b'    def test_case(self):\n        self.assertEqual(list(check(1)), [1])\n')
        fact,=written_target_assertions(owner,original,'owner')
        self.assertEqual((fact[1],fact[3]),('check','assertEqual via list'))
        for altered in (
            original.replace(b'list(check(1))',b'sorted(check(1))'),
            original.replace(b'list(check(1))',b'list(other(check(1)))'),
            original.replace(b'        self.assertEqual',b'        list=lambda value: [1]\n        self.assertEqual'),
            original.replace(b'list(check(1)), [1]',b'[1], list(check(1))'),
        ):
            self.assertEqual(written_target_assertions(owner,altered,'owner'),())


    def test_local_result_must_be_adjacent_and_literal(self):
        from flow_evidence import written_target_assertions

        owner=b"def grab(): return {'status': 1}\n"
        base=(b'import unittest\nfrom owner import grab\nclass Suite(unittest.TestCase):\n    def test_a(self):\n'
              b'        result=grab()\n        self.assertEqual(result["status"],1)\n')
        fact,=written_target_assertions(owner,base,'owner')
        self.assertEqual(fact[1:4],('grab',6,"assertEqual via local literal field 'status'"))
        self.assertEqual(written_target_assertions(owner,base.replace(b'result["status"]',b'result'),'owner')[0][3],
                         'assertEqual via local whole binding')
        for altered in (
            base.replace(b'        self.assertEqual',b'        result["status"]=2\n        self.assertEqual'),
            base.replace(b'        self.assertEqual',b'        result=other()\n        self.assertEqual'),
            base.replace(b'result["status"]',b'result[other()]'),
            base.replace(b'        result=grab',b'        global result\n        result=grab'),
            base.replace(b'result=grab()',b'result,=grab()'),
            base.replace(b'result["status"],1',b'1,result["status"]'),
        ):
            self.assertEqual(written_target_assertions(owner,altered,'owner'),())


class ReviewContract(unittest.TestCase):
    def setUp(self):
        self.entries=[Entry('a.js','100644','blob','1'*40,1), Entry('b.js','100644','blob','2'*40,1)]
        self.ids={e.path:str(uuid.uuid4()) for e in self.entries}
        self.ledger=seed('a'*40,'b'*40,self.entries,self.ids)
        self.review=dict(schema=SCHEMA,commit='a'*40,tree='b'*40,witnesses={'test.log':sha(b'proof')},
                         cells=[sample(self.ids['a.js'],'a.js','1'*40,passed=3,unknown=1,criticality='critical'),
                                sample(self.ids['b.js'],'b.js','2'*40,passed=0,failed=1)])
    def test_bounds_are_distinct_from_observed_rate(self):
        rows, report=assess(self.entries,self.ledger,self.review,'fixture')
        measured=next(r for r in rows if r['path']=='a.js')['assessments']['test-vitality']
        self.assertEqual((measured['observedPercent'],measured['coveragePercent']), (100,75))
        self.assertEqual((measured['lowerPercent'],measured['upperPercent']), (75,100))
        self.assertEqual(report['heldCells'],2)
        self.assertEqual(report['unreviewedCriticalCells'],1)
        group=report['aggregates'][0]
        self.assertEqual(group['denominatorWeightedRange'],[60,80])
        self.assertEqual(group['equalCellWeightRange'],[37.5,50])

    def test_categorization_and_other_omissions_hold(self):
        rows,_=assess(self.entries,self.ledger,{**self.review,'cells':[]},'fixture')
        self.assertTrue(all(r['admission']=='HELD' and r['states']['categorization']=='UNREVIEWED' for r in rows))

    def test_changed_revision_and_unknown_witness_rejected(self):
        for field,new in [('revision','3'*40),('id',str(uuid.uuid4()))]:
            changed=copy.deepcopy(self.review)
            changed['cells'][0][field]=new
            with self.assertRaises(ValueError):
                assess(self.entries,self.ledger,changed,'fixture')
        altered=copy.deepcopy(self.review)
        altered['cells'][0]['clauses'][0]['witness']='missing.log'
        with self.assertRaisesRegex(ValueError,'missing independent witness'):
            assess(self.entries,self.ledger,altered,'fixture')

    def test_compact_readback_keeps_full_authority_summary_and_exact_rows(self):
        rows, report = assess(self.entries, self.ledger, self.review, 'fixture')
        ident = self.ids['a.js']
        with tempfile.TemporaryDirectory(prefix='dex-cell-readback-') as tmp:
            root = Path(tmp)
            write_assessment_readback(root, rows, report, declared_ids={ident})
            raw = (root/'reviewed-scoped-cells.jsonl').read_bytes()
            self.assertEqual(json.loads(raw), next(row for row in rows if row['id']==ident))
            self.assertEqual(report['heldCells'], 2)
            self.assertEqual(report['artifactScope']['omittedUnclaimedRows'], 1)
            self.assertEqual(report['artifactHashes'], {'reviewed-scoped-cells.jsonl':sha(raw)})
            self.assertFalse((root/'reviewed-cells.jsonl').exists())

    def test_no_empty_or_boolean_coverage(self):
        clause=self.review['cells'][0]['clauses'][0]
        for changes in [{'pass':True},{'pass':0,'unknown':0},{'fail':-1}]:
            with self.assertRaises(ValueError):
                measure({**clause,**changes})

    def test_exact_review_and_artifact_binding(self):
        with tempfile.TemporaryDirectory(prefix='dex-cell-review-') as directory:
            root=Path(directory).resolve()
            raw=json.dumps(self.review).encode()
            (root/'review.json').write_bytes(raw)
            (root/'test.log').write_bytes(b'proof')
            self.assertEqual(trusted_review(root,sha(raw)),self.review)
            with self.assertRaisesRegex(ValueError,'review digest mismatch'):
                trusted_review(root,'0'*64)
            (root/'test.log').write_bytes(b'tamper')
            with self.assertRaisesRegex(ValueError,'witness hash mismatch'):
                trusted_review(root,sha(raw))


    def test_bulk_retains_exact_bounded_reference_without_promoting_outcomes(self):
        from bulk_methods import project
        commit, path, oid = 'a'*40, 'subject.js', 'c'*40
        bound = dict(reviewCommit=commit, dependencies={path:dict(mode='100644',oid=oid)})
        bound.update({key:'b'*64 for key in ('reviewSha256','scopeSha256','scopeFingerprint','claimSha256','witnessSha256')})
        clause = dict(wholeClause='UNKNOWN', independentScope=dict(coverage='COMPLETE',reviewedInputs=bound,
                      adverseReview=dict(subjects=['refusal']),unknown=0))
        row = dict(path=path,mode='100644',revision=oid,category='unclassified',
                   advisory=dict(populations={}),clauses={'contract-divergence':clause})
        value, = project(row,{},commit=commit,review_pins={('b'*64,'b'*64)})
        ref = json.loads(value[4])['independentReviewReference']
        self.assertEqual(value[:3],('contract-divergence','UNRESOLVED',0))
        self.assertEqual((ref['reviewScopeCoverage'],ref['adverseSubjectCount'],ref['wholeClauseCarried']),('COMPLETE',1,False))
        for changes in (dict(commit='d'*40),dict(revision='e'*40),dict(wholeClause='PASS'),dict(unlisted=True)):
            with self.assertRaisesRegex(ValueError,'exact cell and snapshot'):
                project(dict(row,revision=changes.get('revision',oid),clauses={
                    'contract-divergence':dict(clause,wholeClause=changes.get('wholeClause','UNKNOWN'))}),
                    {},commit=changes.get('commit',commit),review_pins=() if changes.get('unlisted') else {('b'*64,'b'*64)})



    def test_bulk_next_evidence_separates_exact_fixture_from_changed_review(self):
        from bulk_methods import scoped_next_evidence
        pin, fixture = 'a'*64, 'b'*64
        clause = 'test-vitality'
        row = dict(id='subject',clauses={clause:dict(producerFixtureObservations=[
            dict(fixture='sync',observations=38,closure='DIRECT_INPUTS_ONLY',receiptSha256=fixture)])})
        held=dict(state='HISTORICAL_REVIEW_HINT_ONLY',wholeAssessmentCarried=False,sourceScorecardSha256='c'*64,
            reassessmentInputs=dict(provenance='HELD_PRODUCER_ONLY',scopeFingerprint='d'*64,
                producerScopeFingerprint='e'*64,assessmentPaths=['bound.js'],runtimePaths={}),
            pendingChanges=dict(assessmentInputs=[],presenceInputs=['bound.js'],runtimeInputs={}))
        row['clauses'][clause]['historicalProducerCohorts']=[held]
        self.assertEqual(scoped_next_evidence(row,{})[clause]['kind'],'EXACT_FIXTURE_ASSERTION_SCOPE')
        row['independentReassessments'] = [dict(state='HISTORICAL_REASSESSMENT_REQUIRED',
                                             clause=clause,obligationSha256=pin,currentEvidence='NO_CURRENT_REVIEW')]
        scope = dict(cell='subject',clause=clause,changedDependencies=['smoke.js'],verifiedPresenceInputs=[])
        item = scoped_next_evidence(row,{pin:scope})[clause]
        self.assertEqual(item['kind'],'CHANGED_REVIEW_INPUTS')
        self.assertEqual(item['heldProducerRechecks'][0]['verifiedPresenceInputs'],['bound.js'])
        self.assertEqual(item['obligations'][0]['changedInputs'],['smoke.js'])
        with self.assertRaisesRegex(ValueError,'scorecard subject'):
            scoped_next_evidence(row,{pin:dict(scope,cell='different-cell')})
        self.assertEqual(scoped_next_evidence(dict(row,clauses={}),{}),{})
        held_only=dict(row,independentReassessments=[],clauses={clause:{'historicalProducerCohorts':[held]}})
        self.assertEqual(scoped_next_evidence(held_only,{})[clause]['kind'],'RECHECK_HELD_PRODUCER_INPUTS')
        held['pendingChanges']['presenceInputs']=['outside.js']
        with self.assertRaisesRegex(ValueError,'verified input bindings'):
            scoped_next_evidence(held_only,{})


def exact_admission_review(test, scope, packet, review_dir, ledger_path, scope_dir, packet_pin):
    from cell_review import canonical
    from cell_review_policy import AUTHORITY, SCHEMA as REVIEW_SCHEMA, WITNESS
    from cohort_admission import AUTHORITY as COHORT_AUTHORITY, admit
    commit, tree = packet['commit'], packet['tree']
    cell = packet['cells'][0]['path']
    cell_id = packet['cells'][0]['id']
    scope_digest=packet['scopeSha256']
    review_dir.mkdir()
    (review_dir/'scope.json').write_bytes(canonical(scope))
    rows=[dict(id=row['id'],kind=row['kind'],scopeFingerprint=sha(canonical(row)),
          disqualifying={},results={unit:'PASS' for unit in row['units']}) for row in scope['scopes']]
    for row in rows:
        if row['kind']=='dead-code':
            row['reason']='documentation-excluded-from-executable-scope'
    witness=dict(schema=WITNESS,scopeSha256=scope_digest,observations=rows)
    (review_dir/'units.json').write_bytes(canonical(witness))
    refs=[dict(kind=row['kind'],witness='units.json',claimSha256=sha(canonical(row))) for row in rows]
    approvals=[dict(id=row['id'],kind=row['kind'],scopeFingerprint=row['scopeFingerprint'],
                closureRationale='Complete synthetic object and fixture control scope.',
                closureEvidence=[cell],
                disposition='WHOLE_CLAUSE_DENOMINATOR',openObjections=[]) for row in rows]
    shared=dict(commit=commit,tree=tree,ledgerSha256=packet['ledgerSha256'],scopeSha256=scope_digest,
                producer='fixture-producer',reviewer='fixture-reviewer')
    review=dict(schema=REVIEW_SCHEMA,**shared,witnesses={'units.json':sha(canonical(witness))},
                cells=[dict(id=cell_id,criticality='normal',clauses=refs)],denominatorApprovals=approvals)
    authority_file=test.base/'authority.json'
    def exercise(reviewed,admitter,selected=(scope_dir,packet_pin)):
        body=canonical(reviewed)
        (review_dir/'review.json').write_bytes(body)
        authority=dict(schema=AUTHORITY,cohortAuthoritySchema=COHORT_AUTHORITY,**shared,
                       reviewSha256=sha(body),packetSha256=selected[1],releaseSha256=packet['releaseSha256'],
                       admitter=admitter,decision='ADMIT_EXACT_COHORT_ONLY')
        authority_file.write_bytes(canonical(authority))
        return admit(test.root,commit,ledger_path,*selected,review_dir,sha(body),
                     authority_file,sha(canonical(authority)))
    return review, approvals, exercise


class AssetEngineeringEvidence(unittest.TestCase):
    def test_raw_seal_precedes_unique_marker_and_historical_reports_get_no_credit(self):
        from manifest_observations import asset_audit_receipt, sealed_asset_count
        good=b'preceding\r\nRUNTIME_ASSET_VERSIONS_OK (3 assets checked)\n'
        self.assertEqual(sealed_asset_count(good,sha(good)),3)
        for raw in (good.replace(b'\r\n',b'\n'),good+good,b'invalid'):
            with self.assertRaisesRegex(ValueError,'digest differs'):
                sealed_asset_count(raw,sha(good))
        for raw in (good+good,b'',b'prefix '+good.splitlines()[1],good+b'RUNTIME_ASSET_VERSIONS_FAILED'):
            with self.assertRaisesRegex(ValueError,'one exact'):
                sealed_asset_count(raw,sha(raw))
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve()
            directory=root/'data/runtime/smoke-results/timed-qualification/affected-test'
            directory.mkdir(parents=True)
            path=directory/'report.json'
            log=directory/'guardrails.log'
            log.write_bytes(good)
            guard=dict(qualificationNpmScript='test:guardrails:shared',log=str(log.relative_to(root)))
            self.assertIsNone(asset_audit_receipt(root,'HEAD',path,guard))
            guard['logSha256']=sha(good)
            release=dict(guard,qualificationNpmScript='test:guardrails')
            self.assertIsNone(asset_audit_receipt(root,'HEAD',path,release))
            with self.assertRaisesRegex(ValueError,'another run'):
                asset_audit_receipt(root,'HEAD',path,dict(guard,log='../guardrails.log'))
            log.write_bytes(good+b' ')
            with self.assertRaisesRegex(ValueError,'digest differs'):
                asset_audit_receipt(root,'HEAD',path,guard)

    def test_checked_relationships_need_applicable_exact_ordered_membership(self):
        from manifest_observations import checked_relationships
        p,a,b='boot.js','a.js','b.css'
        known={p:dict(assets=(a,b))}
        objects={p:'1'*40,a:'2'*40,b:'3'*40}
        literals=[[0,a,a],[7,b,b]]
        data=dict(rows=[[p,literals]],graph=[[p,[a,b]],[a,[]],[b,[]]],reachable=[p,a,b])
        def check(d=data,oids=objects,n=3):
            return checked_relationships(d,known,oids,n)
        result=check()
        self.assertEqual((result['checked'],result['skipped']),(2,0))
        self.assertNotEqual(result['declarations'],check(oids={**objects,a:'4'*40})['declarations'])
        with self.assertRaises(ValueError):
            check(n=4)
        for changed in (dict(rows=[]),dict(rows=[[p,literals[::-1]]]),dict(rows=[[p,literals[:1]]]),
                        dict(reachable=[p,a]),dict(graph=[[p,[a]],[a,[]],[b,[]]])):
            with self.assertRaises(ValueError):
                check(dict(data,**changed))



class CohortDispatchCompleteness(unittest.TestCase):
    # Expected names come from the role-plan and consumer contracts, not from
    # the dispatcher's reported output. This tests routing, not clause closure.
    CASES = (
        ('direct-suite-statement-sites','dead-code','a.py','statements'),
        ('registered-file-execution-witness','dead-file','a.py',None),
        ('literal-relative-markdown-file-destination','documentation-vitality','a.md','documentation'),
        ('storage-fixture-route-bindings','contract-divergence','tools/fixtures/storage/store-scripts.json','routes'),
        ('registered-storage-browser-cases','test-vitality','a.js','browser_cases'),
        ('first-party-physical-line-limit','structural-hygiene','a.py','structural'),
        ('first-party-size-and-structure-contracts','structural-hygiene','a.py','structural_contracts'),
        ('registered-literal-asset-declaration','categorization','a.js','asset_declaration'),
        ('artifact-contract-subjects','dup-code','a.js','semantic'),
    )

    def test_expected_methods_match_dispatch_and_accept_their_registered_route(self):
        import ast
        import inspect
        import textwrap
        from unittest.mock import Mock
        import cohort_populations as population

        branch = ast.parse(textwrap.dedent(inspect.getsource(population.Populations.build)))
        observed=set()
        for n in ast.walk(branch):
            if not isinstance(n,ast.Compare) or not isinstance(n.left,ast.Name) or n.left.id!='method':
                continue
            selected,=n.comparators
            items=selected.elts if isinstance(selected,ast.Tuple) else (selected,)
            observed.update(getattr(population,item.id) for item in items)
        self.assertEqual(observed,{m for m,_,_,_ in self.CASES}|{'unestablished-population'})
        implementation=population.Populations.__new__(population.Populations)
        implementation.measured={'checked':None}
        for method,_,_,handler in self.CASES:
            if handler:
                setattr(implementation,handler,Mock(return_value=method))
        for method,kind,path,handler in self.CASES:
            with self.subTest(method=method):
                output=implementation.build(path,'checked',kind,dict(method=method),())
                if handler:
                    self.assertEqual(output,method)
                    getattr(implementation,handler).assert_called_once()
                else:
                    self.assertEqual(output['observations']['registered-file-use']['result'],'UNKNOWN')
                if handler!='semantic':
                    with self.assertRaises(ValueError):
                        wrong='dead-code' if handler=='asset_declaration' else 'dup-code'
                        implementation.build(path,'unmeasured',wrong,dict(method=method),())

    def test_unestablished_and_unregistered_routes_cannot_carry_outcomes(self):
        from cohort_populations import Populations
        consumer=Populations.__new__(Populations); consumer.measured={}
        held=consumer.build('a.py','missing','test-vitality',{},())
        self.assertEqual((held['unit'],held['observations'],held['units']),
                         ('unestablished-population',{},[]))
        for plan in (dict(method='unknown'),dict(units=['invented']),
                     dict(observations={'invented':{'result':'PASS'}})):
            with self.assertRaises(ValueError):
                consumer.build('a.py','missing','test-vitality',plan,())
        from types import SimpleNamespace
        from unittest.mock import patch
        from cohort_populations import ROUTE_DATA_EXCLUSION
        consumer.repo=None; consumer.source=SimpleNamespace(ledger={'commit':'owned'});consumer.exact={'route.json':{'mode':'100644'}}
        consumer.storage_inventory=lambda:None
        with patch('cohort_populations.documented_exclusion_population',return_value='verified-doc'):
            self.assertEqual(consumer.build('a.md','missing','dead-code',dict(applicability='not-applicable'),()),'verified-doc')
        with patch('cohort_populations.excludes_executable_scope',return_value=True), patch('cohort_populations.registered_route_premises'):
            self.assertEqual(consumer.build('route.json','missing','dead-code',dict(applicability='not-applicable',reason=ROUTE_DATA_EXCLUSION),())['unit'],'registered-data-exclusion')


if __name__=='__main__':
    unittest.main()
