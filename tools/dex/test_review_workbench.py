import copy
from pathlib import Path
import unittest
from review_workbench import adjudicate, summarize_cells
from clause_evidence import canonical, sha


class Tests(unittest.TestCase):
    def setUp(self):
        self.p=dict(groupId='g',kind='exact-object',partition='source',priority=True,members=[dict(id='a',path='a.js',revision='r1'),dict(id='b',path='b.js',revision='r2')]);self.p['packetFingerprint']=sha(canonical(self.p))
        self.c=dict(groupId='g',packetFingerprint=self.p['packetFingerprint'],disposition='EXTRACTION_CANDIDATE',reviewer='fixture',rationale='Review needed for all consumers before extraction.',sources=[dict(path='a.js',revision='r1'),dict(path='b.js',revision='r2')])
        self.cells={i:dict(id=i,path=i+'.js',revision='r'+str(j),mode='100644',category='source-candidate',evidenceFingerprint='ev'+i,evidence={'groups':['g'] if i!='c' else []}) for j,i in enumerate('abc',1)}
    def test_valid(self):
        self.assertEqual(adjudicate([self.p],[self.c])[0]['reviewState'],'TRIAGED_NOT_PROVEN')
    def test_stale(self):
        self.c['packetFingerprint']='old';self.assertRaises(ValueError,adjudicate,[self.p],[self.c])
    def test_unknown(self):
        self.c['groupId']='other';self.assertRaises(ValueError,adjudicate,[self.p],[self.c])
    def test_repeat(self):
        self.assertRaises(ValueError,adjudicate,[self.p],[self.c,self.c])
    def test_wrong_revision(self):
        self.c['sources'][0]['revision']='wrong';self.assertRaises(ValueError,adjudicate,[self.p],[self.c])
    def test_missing_peer(self):
        self.c['sources'].pop();self.assertRaises(ValueError,adjudicate,[self.p],[self.c])
    def test_duplicate_source(self):
        self.c['sources'].append(copy.deepcopy(self.c['sources'][0]));self.assertRaises(ValueError,adjudicate,[self.p],[self.c])
    def test_no_score_injection(self):
        self.c['score']=100;self.assertRaises(ValueError,adjudicate,[self.p],[self.c])
    def test_no_proven_retirement(self):
        self.c['disposition']='SAFE_TO_DELETE';self.assertRaises(ValueError,adjudicate,[self.p],[self.c])
    def test_reason(self):
        self.c['rationale']='';self.assertRaises(ValueError,adjudicate,[self.p],[self.c])
    def test_no_claims(self):
        r=summarize_cells(self.cells,[self.p],[]);self.assertEqual(r[0]['reviewCoveragePercent'],0);self.assertIsNone(r[2]['reviewCoveragePercent']);self.assertTrue(all(x['healthScore'] is None for x in r))
    def test_progress(self):
        r=summarize_cells(self.cells,[self.p],adjudicate([self.p],[self.c]));self.assertEqual(r[0]['reviewCoveragePercent'],100);self.assertIsNone(r[0]['redundancyScore']);self.assertEqual(r[0]['qualification'],'NOT_QUALIFIED')
    def test_group_mismatch(self):
        self.cells['a']['evidence']['groups']=[];self.assertRaises(ValueError,summarize_cells,self.cells,[self.p],[])
    def test_determinism(self):
        self.assertEqual(adjudicate([self.p],[self.c]),adjudicate([self.p],[copy.deepcopy(self.c)]))

class IndependentReviewLifecycle(unittest.TestCase):
    def test_pending_review_survives_target_retirement_without_transferring_by_path(self):
        import uuid
        from advisory import METHODS
        from cell_review import canonical, sha
        from cell_review_policy import AUTHORITY, SCHEMA, SCOPE
        from ledger import seed
        from ledger_genesis import advance_draft
        from scorecard import SIZE_POLICY, run
        from snapshot import snapshot
        from test_dex import GenesisContract

        fx=GenesisContract(); fx.setUp(); self.addCleanup(fx.doCleanups)
        path,dependency='docs/README.md','tools/demo/a.js'
        guide=(fx.root/path).read_bytes()
        other,second,absent='tools/demo/tests/a.test.js','tools/demo/b.js','tools/demo/override.py'
        original=(fx.root/second).read_bytes()
        own=Path(__file__).resolve().parent
        for name in (*(f'tools/dex/{part}' for part in METHODS),SIZE_POLICY):
            fx.write(name,(own.parents[1]/name).read_bytes())
        fx.git('add','tools');fx.git('commit','-qm','Pin advisory evaluators')
        head,tree,entries=snapshot(fx.root)
        ids={e.path:str(uuid.uuid4()) for e in entries}; cid=ids[path]; kind='structural-hygiene'
        ledger=fx.base/'initial.json';ledger.write_bytes(canonical(seed(head,tree,entries,ids)))
        common=dict(commit=head,tree=tree,ledgerSha256=sha(ledger.read_bytes()))
        exact={e.path:dict(mode=e.mode,oid=e.oid) for e in entries}
        scoped=dict(id=cid,kind=kind,unit='artifact-contract-subjects',applicability='eligible',
                    analyzer=path,dependencies={p:exact[p] for p in (path,dependency,second)},units=['role'],absentPaths=[absent])
        concurrent=dict(scoped,id=ids[other],analyzer=other,dependencies={p:exact[p] for p in (other,dependency)},absentPaths=[])
        scope=dict(common,schema=SCOPE,scopes=[scoped,concurrent]); scope_pin=sha(canonical(scope))
        observations=[dict(id=s['id'],kind=kind,scopeFingerprint=sha(canonical(s)),results={'role':'PASS'},disqualifying={})
                      for s in scope['scopes']]
        witness=dict(schema='eveos.dex.review-observations.v1',scopeSha256=scope_pin,observations=observations)
        review=dict(common,schema=SCHEMA,producer='fixture-producer',reviewer='fixture-reviewer',
                    scopeSha256=scope_pin,witnesses={'observations.json':sha(canonical(witness))},
                    cells=[dict(id=o['id'],criticality='normal',clauses=[dict(kind=kind,witness='observations.json',
                        claimSha256=sha(canonical(o)))]) for o in observations])
        review_pin=sha(canonical(review))
        authority=dict(common,schema=AUTHORITY,producer=review['producer'],reviewer=review['reviewer'],
                       scopeSha256=scope_pin,reviewSha256=review_pin)
        bundle=fx.base/'review';bundle.mkdir()
        for name,doc in (('scope',scope),('review',review),('authority',authority),('observations',witness)):
            (bundle/(name+'.json')).write_bytes(canonical(doc))
        card=fx.base/'A'
        run(fx.root,head,ledger,card,advisory=True,
            review_binding=(bundle,review_pin,bundle/'authority.json',sha(canonical(authority))))

        def edge(label,restorations=(),*,with_proof=True):
            nonlocal ledger,card
            fx.git('add','--',path,dependency);fx.git('commit','-qm',label)
            transition=fx.base/(label+'-packet')
            advance_draft(fx.root,ledger,sha(ledger.read_bytes()),'HEAD',transition,restorations=restorations)
            next_ledger=transition/'identity-ledger-draft.json'; next_card=fx.base/label
            binding=(card,sha((card/'summary.json').read_bytes()))
            unproved=None
            if not with_proof:
                unproved=run(fx.root,'HEAD',next_ledger,fx.base/(label+'-unproved'),advisory=True,prior_path=ledger,
                             prior_scorecard_binding=binding)['historicalCohortContinuity']['independentReviewContinuity']
            receipt=run(fx.root,'HEAD',next_ledger,next_card,advisory=True,prior_path=ledger,
                        prior_scorecard_binding=binding,prior_replay=[(transition,sha((transition/'summary.json').read_bytes()))])
            ledger,card=next_ledger,next_card
            return receipt['historicalCohortContinuity']['independentReviewContinuity'],unproved

        def historical(report,id=cid):
            result,=(x for x in report['observations'] if x['cell']==id)
            return result
        fx.write(dependency,b'export const a = 2;\n')
        (fx.root/other).unlink();fx.git('add','--',other)
        pending,_=edge('B');self.assertEqual(pending['reassessmentCandidates'],[cid])
        concurrent=historical(pending,ids[other])
        self.assertEqual((concurrent['state'],concurrent['changedDependencies']),
                         ('HISTORICAL_REASSESSMENT_DORMANT',[dependency]))
        (fx.root/path).unlink()
        retired,_=edge('C')
        self.assertEqual(retired['reassessmentCandidates'],[])
        self.assertEqual(historical(retired)['state'],'HISTORICAL_REASSESSMENT_DORMANT')
        fx.write(path,guide);fx.write(second,b'export const b = 3;\n');fx.write(absent,b'# transient\n')
        fx.git('add','--',second,absent)
        replacement,_=edge('D');self.assertEqual(replacement['reassessmentCandidates'],[])
        self.assertEqual({r['cell'] for r in replacement['observations']},{cid,ids[other]})
        (fx.root/path).unlink();(fx.root/absent).unlink()
        fx.write(second,original);fx.git('add','--',second,absent)
        dormant,_=edge('E'); retained=historical(dormant)
        self.assertEqual(retained['prior']['reviewSha256'],review_pin)
        self.assertIn(second,retained['changedDependencies'])
        self.assertIn(absent,retained['verifiedPresenceInputs'])
        self.assertEqual(historical(dormant,ids[other])['changedDependencies'],[dependency])
        from advisory_query import View, compare
        def view(ref,directory):
            return View(fx.root,ref,directory,sha((directory/'summary.json').read_bytes()))
        previous=view('HEAD',card)
        fx.write(path,guide)
        restored,unproved=edge('F',[(cid,path)],with_proof=False)
        self.assertEqual(unproved['reassessmentCandidates'],[])
        self.assertEqual(historical(unproved)['state'],'HISTORICAL_REASSESSMENT_RESTORE_UNVERIFIED')
        self.assertEqual(restored['reassessmentCandidates'],[cid])
        reopened=historical(restored)
        self.assertIn(second,reopened['changedDependencies'])
        self.assertIn(absent,reopened['verifiedPresenceInputs'])
        self.assertEqual((reopened['state'],reopened['prior']['reviewSha256'],reopened['reviewCarried']),
                         ('HISTORICAL_REASSESSMENT_REQUIRED',review_pin,False))
        self.assertEqual(reopened['correctionAuthority'],'NOT_GRANTED_BY_REVIEW')
        compared=compare(fx.root,previous,view('HEAD',card))['independentReviewContinuity']
        self.assertEqual(compared['reassessmentCandidates'],[cid])
        self.assertEqual(compared['verifiedRestoredTargets'],[cid])
        self.assertEqual(historical(compared)['verifiedPresenceInputs'],reopened['verifiedPresenceInputs'])
        foreign_prior=compare(fx.root,view('HEAD~2',fx.base/'D'),view('HEAD',card))['independentReviewContinuity']
        self.assertEqual(foreign_prior['reassessmentCandidates'],[])
        self.assertEqual(historical(foreign_prior)['state'],'HISTORICAL_REASSESSMENT_RESTORE_UNVERIFIED')
        from advisory_health import retain_pending_independent_reviews
        resolved=dict(observations=[dict(reopened,state='HISTORICAL_REASSESSMENT_RESOLVED')])
        predecessor=dict(historicalCohortContinuity=dict(independentReviewContinuity=resolved))
        no_reopening=retain_pending_independent_reviews(dict(observations=[]),predecessor,
            view('HEAD',card).rows,commit=previous.commit,scorecard=previous.scorecard_sha256,verified_restorations={cid})
        self.assertEqual(no_reopening['reassessmentCandidates'],[])



if __name__=='__main__':unittest.main(verbosity=2)
