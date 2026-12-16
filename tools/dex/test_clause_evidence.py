"""Synthetic adversarial checks for the evidence merger."""
import copy
import json
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from role_obligations import affected_dex_selection
from clause_evidence import group_reconstruction, exact_reconstruction, indexed, reconcile, canonical, sha


def fixture():
    a=[]; b=[]; c=[]
    for i in ('a','b','c'):
        common=dict(id=i,path=i+'.js',revision='rev'+i,mode='100644',category='source-candidate',qualification='NOT_QUALIFIED')
        a.append(dict(**common,evidenceFingerprint='a',clauses={'dup-code':{'score':None}},reviewFlags=[]))
        base=dict(**common,partition='source',freshnessScore=None,redundancyScore=None,outdatedScore=None)
        b.append(dict(**base,evidenceFingerprint='b',exactObjectState='MEASURED',exactObjectPeer=False,pythonState='NOT_APPLICABLE',eligiblePythonDefinitions=0,matchedPythonDefinitions=0,structuralOverlapPercent=None,units=[]))
        c.append(dict(**base,evidenceFingerprint='c',jsState='MEASURED',eligibleJSDefinitions=1,matchedJSDefinitions=int(i!='c'),jsStructuralOverlapPercent=100.0 if i!='c' else 0.0,units=[dict(ordinal=0,fingerprint='same' if i!='c' else 'different')]))
    group=dict(kind='javascript-exact-ast-candidate',partition='source',key='same',members=[dict(id=i,ordinal=0) for i in ('a','b')])
    s=[dict(commit='commit',tree='tree',records=3,evidenceFingerprint=i) for i in ('a','b','c')]
    ar=[{'observations.jsonl':canonical(a)},{'measurements.jsonl':canonical(b),'clone-groups.json':canonical([])},{'js-clone-groups.json':canonical([group])}]
    for j in (1,2):s[j].update(priorEvidenceFingerprint=s[j-1]['evidenceFingerprint'],inputHashes={k:sha(v) for k,v in ar[j-1].items()})
    return a,b,c,s,ar


class Tests(unittest.TestCase):
    def test_written_rejection_projection_keeps_regex_and_callable_out_of_result_checks(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from clause_evidence import written_test_vitality_subjects

        owner='tools/dex/owner.py'
        test='tools/dex/test_owner.py'
        paths=(owner,test,*(f'tools/dex/{name}.py' for name in
                            ('clause_evidence','advisory_source','relationships','flow_evidence','unittest_observations','python_assertion_bindings')))
        exact={path:dict(mode='100644',oid=path) for path in paths}
        source=SimpleNamespace(exact=exact,arguments=[None],verify_policy=Mock())
        view=SimpleNamespace(relationship_rows=lambda *_:[dict(path=test,revision=test,relationship='python-import-candidate')])
        test_source=(b'import unittest\nfrom owner import f\nclass Suite(unittest.TestCase):\n    def test_probe(self):\n'
                     b'        self.assertRaises(ValueError, f, 1)\n'
                     b'        with self.assertRaisesRegex(ValueError, "blocked"): f(1)\n'
                     b'        self.assertEqual(f(0), 0)\n')
        observation=lambda result,reason:dict(result=result,reason=reason)
        with patch('snapshot.git',side_effect=lambda *args: {owner:b'def f(x): return x\n',test:test_source}[args[-1]]):
            result,_=written_test_vitality_subjects(dict(path=owner,id='cell',revision=owner),source,view,dict.fromkeys(paths,100),observation)
        self.assertEqual(set(result),{'written-target-assertion-1','written-target-rejection-1','written-target-rejection-2'})
        self.assertIn('names the bound callable',result['written-target-rejection-1'][2]['reason'])
        self.assertIn('encloses a single call',result['written-target-rejection-2'][2]['reason'])

    def test_equal_reported_totals_do_not_hide_which_cell_lost_coverage(self):
        from types import SimpleNamespace
        from clause_evidence import measurement_coverage_comparison

        method='tracked-markdown-destinations'
        def view(cell):
            summary={'advisory':{'instrument':{'schema':'fixture'}}}
            row=dict(path=cell+'.md',advisory={'populations':{method:{'adverse':1}}})
            return SimpleNamespace(rows={cell:row},summary=summary)
        result=measurement_coverage_comparison(view('before'),view('after'))
        change,=result['differences']
        self.assertEqual(change['prior'],change['current'])
        self.assertEqual(change['coverageLossExamples'][0]['cell'],'before')
        self.assertEqual(change['interpretation'],'RECORDED_COVERAGE_LOSS')
        self.assertFalse(result['wholeHealthImprovementEstablished'])

    def test_native_comparison_distinguishes_lost_measurement_from_a_repaired_link(self):
        import uuid
        from pathlib import Path
        from advisory import METHODS
        from advisory_query import View, compare
        from ledger import seed
        from ledger_genesis import advance_draft
        from scorecard import SIZE_POLICY, run
        from snapshot import snapshot
        from test_dex import GenesisContract

        fixture=GenesisContract(); self.addCleanup(fixture.doCleanups); fixture.setUp()
        root=Path(__file__).resolve().parents[2]
        for path in {SIZE_POLICY,*(f'tools/dex/{name}' for name in METHODS)}:
            fixture.write(path,(root/path).read_bytes())
        filepath='docs/unstable.md'
        original=b'# Guide\n[Missing target](./not-present.md)\n'
        fixture.write('docs/README.md',b'# Guide\n[Existing target](../tools/demo/a.js)\n')
        from documentation_observations import CAP
        from unittest.mock import patch
        quoted='docs/quoted.md'
        fixture.write(quoted,b'> [Guide](README.md)')
        fixture.write('docs/empty.md',b'# No literal links')
        fixture.write('docs/over.md',b'x'*(CAP+1))
        fixture.write(filepath,original)
        fixture.git('add','--','tools','docs'); fixture.git('commit','-qm','One good and one broken link')
        initial=snapshot(fixture.root)
        ids={e.path:str(uuid.uuid4()) for e in initial[2]}
        ledger=fixture.base/'coverage-ledger.json'; ledger.write_bytes(canonical(seed(*initial,ids)))
        before=fixture.base/'before-coverage'
        def render_quote(bodies):
            self.assertIn(quoted,bodies)
            return {},{quoted:['README.md'],filepath:['not-present.md']},{}
        with patch('markdown_renderer.bind_reference',return_value=render_quote):
            run(fixture.root,initial[0],ledger,before,advisory=True,markdown_reference_pwsh='fixture')
        prior=View(fixture.root,initial[0],before)

        def advance(path,previous):
            folder=fixture.base/path
            advance_draft(fixture.root,previous,sha(previous.read_bytes()),'HEAD',folder)
            copy=folder/'identity-ledger-draft.json'
            viewdir=folder/'scorecard'; run(fixture.root,'HEAD',copy,viewdir,advisory=True)
            return View(fixture.root,'HEAD',viewdir),copy

        fixture.write(filepath,b'\x00\xffopaque\n')
        fixture.git('add','--',filepath); fixture.git('commit','-qm','Remove observability, not the bad cell')
        opaque,opaque_ledger=advance('opaque',ledger)
        fixture.write(filepath,original); fixture.write('docs/not-present.md',b'# Now maintained\n')
        fixture.git('add','--','docs'); fixture.git('commit','-qm','Add the missing target without changing its link')
        repaired,_=advance('repaired',opaque_ledger)
        self.assertEqual({prior.paths[filepath],opaque.paths[filepath],repaired.paths[filepath]},{ids[filepath]})
        def bounds_report(view):
            full=compare(fixture.root,prior,view)['measurementCoverageContinuity']
            self.assertFalse(full['wholeHealthImprovementEstablished'])
            return next(r for r in full['differences'] if r['method']=='tracked-markdown-destinations')
        from bulk_methods import project
        def scan(view,path,expected,eligible):
            row=view.rows[ids[path]]
            clause=row['clauses']['documentation-vitality']
            self.assertEqual(clause['literalDestinationScan'],dict(state=expected,eligible=eligible))
            self.assertEqual(clause['wholeClause'],'UNKNOWN')
            if expected!='MEASURED':
                self.assertNotIn('reproducibleObservation',clause)
                self.assertNotIn('tracked-markdown-destinations',row['advisory']['populations'])
                record,=[r for r in project(row,{}) if r[0]=='documentation-vitality']
                self.assertEqual(record[1:3],('UNRESOLVED',0))
                self.assertEqual(json.loads(record[-1])['nextEvidence']['literalDestinationScan'],
                                 clause['literalDestinationScan'])
        scan(prior,'docs/empty.md','EMPTY',0)
        scan(prior,'docs/over.md','BYTE_LIMIT',None)
        scan(prior,filepath,'MEASURED',1)
        scan(opaque,filepath,'UNSUPPORTED_TEXT',None)
        historical=copy.deepcopy(opaque.rows[ids[filepath]])
        historical['clauses']['documentation-vitality'].pop('literalDestinationScan')
        self.assertFalse(any(r[0]=='documentation-vitality' for r in project(historical,{})))
        for bad in (None,{},dict(state='EMPTY',eligible=False),dict(state='UNSUPPORTED_TEXT',eligible=0)):
            historical['clauses']['documentation-vitality']['literalDestinationScan']=bad
            with self.assertRaisesRegex(ValueError,'[Ll]iteral destination scan'):
                project(historical,{})
        rendered=copy.deepcopy(prior.rows[ids[quoted]])
        record,=[r for r in project(rendered,{}) if r[0]=='documentation-vitality']
        self.assertEqual(record[1:3],('UNRESOLVED',0))
        guidance=json.loads(record[-1])['nextEvidence']
        self.assertEqual(guidance['literalDestinationScan'],dict(state='EMPTY',eligible=0))
        self.assertEqual(guidance['renderedFileLinks'],{'PASS':1})
        mixed,=[r for r in project(prior.rows[ids[filepath]],{}) if r[0]=='documentation-vitality']
        self.assertEqual(mixed[1:3],('BOUNDED_FINDING',1))
        self.assertEqual(json.loads(mixed[-1])['nextEvidence']['renderedFileLinks'],{'FAIL':1})
        with patch.dict(rendered['advisory']['populations'],{'tracked-markdown-fragments':{'beneficial':1}}):
            with self.assertRaisesRegex(ValueError,'unbound fragment'):
                project(rendered,{})
        observation=rendered['clauses']['documentation-vitality']['reproducibleObservation']
        for bad in ({'eligible':1},{'failed':1},{'renderedFileLinks':{'PASS':True}}):
            with patch.dict(observation,bad),self.assertRaisesRegex(ValueError,'Literal destination scan'):
                project(rendered,{})
        for path in (quoted,'docs/empty.md',filepath):
            forged=copy.deepcopy(prior.rows[ids[path]])
            forged['advisory']['populations']['tracked-markdown-destinations']={'beneficial':1,'adverse':0}
            with self.assertRaisesRegex(ValueError,'Literal destination scan'):
                project(forged,{})
        aborted=fixture.base/'interrupted-scorecard'
        with patch('documentation_observations.link_destinations',side_effect=RuntimeError('analyzer failed')):
            with self.assertRaisesRegex(RuntimeError,'analyzer failed'):
                run(fixture.root,initial[0],ledger,aborted,advisory=True)
        self.assertFalse(aborted.exists())
        lost= bounds_report(opaque)
        self.assertEqual((lost['prior']['eligible'],lost['current']['eligible']), (2,1))
        self.assertEqual((lost['interpretation'],lost['coverageLossCells']),('RECORDED_COVERAGE_LOSS',1))
        self.assertEqual(lost['coverageLossExamples'][0]['cell'],ids[filepath])
        self.assertTrue(lost['adverseReductionRequiresCoverageReview'])
        fixed=bounds_report(repaired)
        self.assertEqual((fixed['prior']['eligible'],fixed['current']['eligible']), (2,2))
        self.assertEqual((fixed['prior']['adverse'],fixed['current']['adverse'],fixed['coverageLossCells']), (1,0,0))
        self.assertFalse(fixed['adverseReductionRequiresCoverageReview'])

    def test_native_comparison_reopens_held_scope_after_same_byte_dependency_restoration(self):
        import uuid
        from pathlib import Path
        from advisory import METHODS
        from advisory_query import View, compare
        from cohort_packet import POLICY, PURPOSES, ROLE_PLAN, prepare
        from cohort_populations import POLICY as POPULATIONS
        from ledger import seed
        from ledger_genesis import advance_draft
        from scorecard import SIZE_POLICY, run
        from snapshot import snapshot
        from test_dex import GenesisContract

        fixture=GenesisContract(); self.addCleanup(fixture.doCleanups); fixture.setUp()
        owner='tools/demo/a.js'; dependency='tools/demo/b.js'
        original=(fixture.root/dependency).read_bytes()
        for file in {*POLICY,POPULATIONS,SIZE_POLICY,*(f'tools/dex/{name}' for name in METHODS)}:
            fixture.write(file,(Path(__file__).resolve().parents[2]/file).read_bytes())
        fixture.git('add','tools'); fixture.git('commit','-qm','Pin held producer evaluators')
        initial=snapshot(fixture.root)
        ids={e.path:str(uuid.uuid4()) for e in initial[2]}
        ledger=fixture.base/'initial-ledger.json'; ledger.write_bytes(canonical(seed(*initial,ids)))
        plan=fixture.base/'held-plan.json'; packet=fixture.base/'held-packet'
        clauses={kind:dict(method='unestablished-population',applicability='undetermined',evidence=[owner],
            denominator='All unrelated populations stay unresolved.',counterevidence='No closure or admission assumed.') for kind in PURPOSES}
        clauses['outdated-code'].update(method='artifact-contract-subjects',evidence=[owner,dependency],
            subjects={'bounded-observation':dict(path=dependency,contract='Examine the selected bounded dependency.')},
            observations={'bounded-observation':dict(result='PASS',reason='A bounded synthetic finding; applicability remains held.')})
        plan.write_bytes(canonical(dict(schema=ROLE_PLAN,cohort='held-replay',producer='test-fixture',cells=[
            dict(path=owner,role='One held producer source.',criticality='unreviewed',clauses=clauses)])))
        prepare(fixture.root,initial[0],ledger,plan,packet,None)
        prior=fixture.base/'prior-scorecard'
        run(fixture.root,initial[0],ledger,prior,advisory=True,cohort_bindings=[(packet,sha((packet/'packet.json').read_bytes()))])
        earlier=View(fixture.root,initial[0],prior)
        self.assertEqual(earlier.rows[ids[owner]]['clauses']['outdated-code']['producerCohort']['reassessmentInputs']['provenance'],
                         'HELD_PRODUCER_ONLY')
        fixture.git('rm','-q','--',dependency); fixture.git('commit','-qm','Temporarily retire one exact dependency')
        retired=fixture.base/'retired'
        advance_draft(fixture.root,ledger,sha(ledger.read_bytes()),'HEAD',retired)
        fixture.write(dependency,original)
        fixture.git('add','--',dependency); fixture.git('commit','-qm','Restore the same input bytes and cell ID')
        restored=fixture.base/'restored'; previous=retired/'identity-ledger-draft.json'
        advance_draft(fixture.root,previous,sha(previous.read_bytes()),'HEAD',restored,restorations=[(ids[dependency],dependency)])
        current=fixture.base/'current-scorecard'
        replay=[(folder,sha((folder/'summary.json').read_bytes())) for folder in (retired,restored)]
        run(fixture.root,'HEAD',restored/'identity-ledger-draft.json',current,advisory=True,prior_path=ledger,
            prior_scorecard_binding=(prior,earlier.scorecard_sha256),prior_replay=replay)
        now=View(fixture.root,'HEAD',current)
        self.assertEqual(earlier.tree,now.tree)
        hint,=now.rows[ids[owner]]['clauses']['outdated-code']['historicalProducerCohorts']
        self.assertEqual(hint['pendingChanges']['presenceInputs'],[dependency])
        review=compare(fixture.root,earlier,now)
        recheck,=review['historicalCohortRechecks']
        self.assertEqual((recheck['id'],recheck['verifiedPresenceInputs'],recheck['changedAssessmentInputs']),
                         (ids[owner],[dependency],[]))
        self.assertEqual(recheck['provenance'],'HELD_PRODUCER_ONLY')
        self.assertFalse(recheck['wholeAssessmentCarried'])
        self.assertEqual(review['semanticReuseApproved'],0)
        from unittest.mock import patch
        with patch.dict(now.summary,{'historicalCohortContinuity':{}}):
            endpoint_only=compare(fixture.root,earlier,now)
        self.assertFalse(endpoint_only['historicalCohortRechecks'])
        from bulk_methods import project
        bulk,=[record for record in project(now.rows[ids[owner]],{}) if record[0]=='outdated-code']
        self.assertEqual(bulk[:3],('outdated-code','UNRESOLVED',0))
        guidance=json.loads(bulk[4])['nextEvidence']
        self.assertEqual(guidance['kind'],'RECHECK_HELD_PRODUCER_INPUTS')
        self.assertEqual(guidance['heldProducerRechecks'][0]['verifiedPresenceInputs'],[dependency])
        self.assertFalse(guidance['heldProducerRechecks'][0]['wholeClauseCarried'])
        from contextlib import closing
        import sqlite3
        from bulk_assessment import apply
        from cell_registry import build as build_registry
        fixture.write('docs/README.md',b'# Unrelated successor\n')
        fixture.git('commit','-qam','Advance unrelated text after verified restoration')
        following=fixture.base/'following'; current_ledger=restored/'identity-ledger-draft.json'
        advance_draft(fixture.root,current_ledger,sha(current_ledger.read_bytes()),'HEAD',following)
        future=fixture.base/'following-scorecard'; future_ledger=following/'identity-ledger-draft.json'
        run(fixture.root,'HEAD',future_ledger,future,advisory=True,prior_path=current_ledger,
            prior_scorecard_binding=(current,now.scorecard_sha256),
            prior_replay=[(following,sha((following/'summary.json').read_bytes()))])
        baseline=fixture.base/'sealed'; working=fixture.base/'bulk'
        pin=build_registry(fixture.root,'HEAD',future_ledger,sha(future_ledger.read_bytes()),baseline)['registrySha256']
        apply(fixture.root,'HEAD',baseline,pin,future,sha((future/'summary.json').read_bytes()),working)
        with closing(sqlite3.connect(working.as_uri()+'?mode=ro',uri=True)) as db:
            status,measured,action,witness=db.execute(
                'SELECT a.bulk_status,a.measured_units,a.next_evidence,w.body FROM assessment_obligations a '
                'JOIN bulk_witnesses w ON w.digest=a.witness_sha256 WHERE a.cell=? AND a.clause=?',
                (ids[owner],'outdated-code')).fetchone()
        self.assertEqual((status,measured,action),('UNRESOLVED',0,guidance['action']))
        self.assertEqual(json.loads(witness)['nextEvidence'],guidance)

    def test_categorization_reuses_class_method_bindings_only_for_exact_test_pairs(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from producer_methods import ProducerMethods

        consumer,owner='checks/test_caller.py','checks/test_fixture.py'
        methods=ProducerMethods.__new__(ProducerMethods)
        methods.source=SimpleNamespace(exact={consumer:{'oid':'exact'}},arguments=('.',))
        methods.blob_sizes={consumer:500}
        edge=dict(path=consumer,revision='exact',category='test-candidate',relationship='python-import-candidate')
        methods.view=SimpleNamespace(relationship_rows=lambda *_:[edge])
        raw=(b'class Cases:\n    def test_held(self):\n        from test_fixture import Fixture\n'
             b'        fixture = Fixture()\n    def test_reference(self):\n        from test_fixture import Fixture\n'
             b'        return Fixture\n    def test_shadowed(self):\n        from test_fixture import Fixture\n'
             b'        Fixture = lambda: None\n        return Fixture()\n')
        row=dict(id='owner',path=owner,category='test-candidate')
        with patch('producer_methods.git',return_value=raw):
            subjects,policies=methods.categorical_call_observations(row)
            candidate,=subjects.values()
            self.assertIn('Cases.test_held contains a direct call to imported Fixture (line 4)', candidate[2]['reason'])
            self.assertEqual(policies,('tools/dex/relationships.py',))
            self.assertEqual(methods.categorical_call_observations(dict(row,category='source-candidate')),({},()))
            edge['category']='source-candidate'
            self.assertEqual(methods.categorical_call_observations(row),({},()))
            edge.update(category='test-candidate',revision='stale')
            self.assertEqual(methods.categorical_call_observations(row),({},()))

    def test_held_producer_reassessment_is_namespaced_and_never_a_review_scope(self):
        from types import SimpleNamespace
        from advisory import cohort_hint_key, include_historical_cohort_dependencies
        from clause_evidence import cohort_reassessment_inputs
        observed=dict(id='cell',kind='dup-code',dependencies={'EveOS.html':{}})
        producer=dict(scopeFingerprint=sha(canonical(observed)),observations={'placement':{'result':'PASS'}})
        packet={'cells':[dict(id='cell',clauses={'dup-code':producer})]}
        official={'scopes':[]}
        self.assertEqual(cohort_reassessment_inputs(packet,official,()),{})
        held,=cohort_reassessment_inputs(packet,official,(),{('cell','dup-code'):['EveOS.html']}).values()
        reviewable,=cohort_reassessment_inputs(packet,{'scopes':[observed]},()).values()
        self.assertEqual(held['producerScopeFingerprint'],reviewable['scopeFingerprint'])
        self.assertNotEqual(cohort_hint_key({'reassessmentInputs':held}),cohort_hint_key({'reassessmentInputs':reviewable}))
        self.assertEqual(official,{'scopes':[]})
        view=SimpleNamespace(rows={'cell':dict(path='theme.js',clauses={'dup-code':{
            'producerCohort':dict(reassessmentInputs=held)}})})
        def compare(path):
            return include_historical_cohort_dependencies(view,dict(events=[dict(path=path)],affectedCandidates=[]))
        recheck,=compare('EveOS.html')['historicalCohortRechecks']
        self.assertEqual(recheck['provenance'],'HELD_PRODUCER_ONLY')
        self.assertFalse(recheck['wholeAssessmentCarried'])
        self.assertFalse(compare('unrelated.js')['affectedCandidates'])
        with self.assertRaisesRegex(ValueError,'overlaps'):
            cohort_reassessment_inputs(packet,{'scopes':[observed]},(),{('cell','dup-code'):['EveOS.html']})

    def test_valid(self):
        f=fixture();r,g,q,s=reconcile(*f);self.assertEqual([x['id'] for x in r],['a','b','c']);self.assertEqual(g,json.loads(f[4][2]['js-clone-groups.json']));self.assertEqual(q['structural-priority-review'],['a','b']);self.assertIsNone(s['healthScore'])
    def test_no_match_not_healthy(self):
        r,*_=reconcile(*fixture());self.assertEqual(r[2]['duplicationObservation']['priority'],'NO_MATCH_DETECTED');self.assertIsNone(r[2]['clauses']['dup-code']['score'])
    def test_typed_historical_reference_requires_cohort_pin_and_contained_bytes(self):
        import tempfile
        from pathlib import Path
        from clause_evidence import canonical,sha,read_historical_contrast_reference
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'reference.json'
            packet=dict(commit='a',tree='t',scopeSha256='scope')
            scope=dict(commit='a',tree='t')
            doc=dict(schema='eveos.dex.historical-contrast-reference.v1',cohort=dict(packetSha256=sha(canonical(packet)),scopeSha256='scope'),
                     artifacts={k:dict(path='../outside.json',sha256='a'*64) for k in
                                ('diagnostic','referenceLedger','adverseLedger','adverseReview','adverseAuthority','mappingLedger','mappingReview','mappingAuthority')})
            raw=canonical(doc);path.write_bytes(raw)
            check=lambda pin,p=packet:read_historical_contrast_reference(None,(path,pin),p,scope,'a')
            with self.assertRaisesRegex(ValueError,'digest differs'):check('0'*64)
            with self.assertRaisesRegex(ValueError,'different cohort'):check(sha(raw),dict(packet,scopeSha256='other'))
            with self.assertRaisesRegex(ValueError,'escapes the evidence root'):check(sha(raw))
            path.write_bytes(canonical(dict(schema='legacy')))
            self.assertIsNone(check(sha(path.read_bytes())))

    def test_deterministic(self):self.assertEqual(reconcile(*fixture()),reconcile(*fixture()))
    def test_stale(self):
        f=fixture();f[2][0]['evidenceFingerprint']='stale'
        with self.assertRaises(ValueError):reconcile(*f)
    def test_revision(self):
        f=fixture();f[2][0]['revision']='wrong'
        with self.assertRaises(ValueError):reconcile(*f)
    def test_duplicate_id(self):
        f=fixture();f[2][1]['id']='a'
        with self.assertRaisesRegex(ValueError,'^Inventory mismatch$'):reconcile(*f)
    def test_partition(self):
        f=fixture();f[2][0]['partition']='test'
        with self.assertRaisesRegex(ValueError,'^Partition mismatch$'):reconcile(*f)
    def test_forged_score(self):
        f=fixture();f[2][0]['jsStructuralOverlapPercent']=99
        with self.assertRaises(ValueError):reconcile(*f)
    def test_forged_health(self):
        f=fixture();f[2][0]['redundancyScore']=100
        with self.assertRaises(ValueError):reconcile(*f)
    def test_duplicate_unit(self):
        f=fixture();f[2][0]['units']*=2
        with self.assertRaisesRegex(ValueError,'^Invalid definition inventory$'):reconcile(*f)
    def test_group_tamper(self):
        f=fixture();f[4][2]['js-clone-groups.json']=canonical([])
        with self.assertRaises(ValueError):reconcile(*f)
    def test_chain_tamper(self):
        f=fixture();f[4][0]['observations.jsonl']=b'wrong'
        with self.assertRaises(ValueError):reconcile(*f)
    def test_exact_tamper(self):
        f=fixture();f[1][0]['exactObjectPeer']=True
        with self.assertRaises(ValueError):reconcile(*f)
    def test_source_test_separate(self):
        f=fixture();rows={r['id']:r for r in f[2]};rows['b']['partition']='test'
        for r in rows.values():r['matchedJSDefinitions']=0;r['jsStructuralOverlapPercent']=0.0
        g,_=group_reconstruction(rows,'javascript-exact-ast-candidate','eligibleJSDefinitions','matchedJSDefinitions','jsStructuralOverlapPercent','jsState');self.assertEqual(g,[])
    def test_same_cell_not_clone(self):
        f=fixture();r=f[2][0];r['units']+=[dict(ordinal=1,fingerprint='same')];r['eligibleJSDefinitions']=2;r['matchedJSDefinitions']=0;r['jsStructuralOverlapPercent']=0.0
        g,_=group_reconstruction({'a':r},'javascript-exact-ast-candidate','eligibleJSDefinitions','matchedJSDefinitions','jsStructuralOverlapPercent','jsState');self.assertEqual(g,[])

class AffectedSelectionReceiptTests(unittest.TestCase):
    def test_only_the_exact_installed_plan_can_bind_receipt_selection(self):
        import sys
        from subprocess import TimeoutExpired
        root=Path(__file__).resolve().parents[2]
        head,base='a'*40,'b'*40
        path='tools/dex/ledger.py'
        second='tools/dex/snapshot.py'
        unknown='tools/dex/new_edge.py'
        resolution={'comparisonBaseCommit':base,'dexContractInputs':[path,second],
                    'changedFiles':[path,second],'affectedClasses':['dex-contracts'],'unclassifiedFiles':[]}
        guard=dict(label='guardrails',dependsOn=[],category='build-dependent',resources=['build-output'])
        dex=dict(label='dex-contracts',dependsOn=['guardrails'],category='browser-owned',resources=['playwright'],
                 argv=[sys.executable,'-B','-m','unittest','discover','-s','tools/dex','-q'])
        plan=dict(profile='affected',metadata=resolution,gates=[guard,dex])
        reported=[dict(gate=g['label'],dependencies=g['dependsOn'],category=g['category'],resources=g['resources']) for g in plan['gates']]
        receipt=dict(metadata=deepcopy(resolution),gates=reported,inputSourceMaterial={'indexSha256':sha(b'index')})
        command=dict(comparisonBaseCommit=base,logicalArgv=['python',*dex['argv'][1:]])
        def git(repo,*args):
            self.assertEqual(repo,root)
            if args[0]=='rev-parse': return head.encode()
            if args[0]=='status': return b''
            if args[0]=='ls-files': return b'index'
            if args[0]=='show': return (root/args[1].split(':',1)[1]).read_bytes()
            self.fail(args)
        def bind(candidate, response=plan, *, requested_head=head):
            with patch('role_obligations.git',side_effect=git), patch('subprocess.run',
                    return_value=SimpleNamespace(stdout=canonical(response))) as execute:
                result=affected_dex_selection(root,requested_head,candidate,command)
                if requested_head==head:
                    execute.assert_called_once()
                    self.assertEqual(execute.call_args.args[0][-5:],['--profile','affected','--base',base,'--plan'])
                else:
                    execute.assert_not_called()
                return result
        self.assertEqual(bind(receipt),'VERIFIED_AFFECTED_SELECTION')
        wrong_command=deepcopy(plan);wrong_command['gates'][1]['argv'][-1]='-v'
        self.assertEqual(bind(receipt,wrong_command),'CONTRADICTED_AFFECTED_SELECTION')
        plan['gates'][0]['argv']=['npm.cmd','run','--silent','test:guardrails:shared']
        attested=deepcopy(receipt)
        attested['gates'][0]['commandEvidence']={'logicalArgv':plan['gates'][0]['argv'][:]}
        self.assertEqual(bind(attested),'VERIFIED_AFFECTED_SELECTION')
        attested['gates'][0]['commandEvidence']['logicalArgv'].append('--')
        self.assertEqual(bind(attested),'CONTRADICTED_AFFECTED_SELECTION')
        omit=deepcopy(receipt);omit['metadata']['dexContractInputs']=[path]
        self.assertEqual(bind(omit),'CONTRADICTED_AFFECTED_SELECTION')
        added=deepcopy(receipt);additional=deepcopy(plan)
        added['metadata']['changedFiles'].append(unknown)
        added['metadata']['dexContractInputs'].append(unknown)
        additional['metadata'].update(changedFiles=[path,second,unknown],unclassifiedFiles=[unknown],
                                       affectedClasses=['dex-contracts','fast-fallback'])
        additional['gates'].append(dict(guard,label='fast'))
        self.assertEqual(bind(added,additional),'CONTRADICTED_AFFECTED_SELECTION')
        self.assertEqual(bind(receipt,additional),'CONTRADICTED_AFFECTED_SELECTION')
        self.assertEqual(bind(receipt,requested_head='f'*40),'UNVERIFIED_AFFECTED_SELECTION')
        with patch('role_obligations.git',side_effect=git), patch('subprocess.run',side_effect=TimeoutExpired('plan',30)):
            self.assertEqual(affected_dex_selection(root,head,receipt,command),'UNVERIFIED_AFFECTED_SELECTION')

if __name__=='__main__':unittest.main(verbosity=2)
