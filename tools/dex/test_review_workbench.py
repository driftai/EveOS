import copy
import json
from pathlib import Path
import unittest
from review_workbench import adjudicate, summarize_cells
from clause_evidence import canonical, sha


class Tests(unittest.TestCase):
    def setUp(self):
        self.p=dict(groupId='g',kind='exact-object',partition='source',priority=True,members=[dict(id='a',path='a.js',revision='r1'),dict(id='b',path='b.js',revision='r2')]);self.p['packetFingerprint']=sha(canonical(self.p))
        self.c=dict(groupId='g',packetFingerprint=self.p['packetFingerprint'],disposition='EXTRACTION_CANDIDATE',reviewer='fixture',rationale='Review needed for all consumers before extraction.',sources=[dict(path='a.js',revision='r1'),dict(path='b.js',revision='r2')])
        self.cells={i:dict(id=i,path=i+'.js',revision='r'+str(j),mode='100644',category='source-candidate',evidenceFingerprint='ev'+i,evidence={'groups':['g'] if i!='c' else []}) for j,i in enumerate('abc',1)}
    def test_staged_fingerprint_is_reconciled_with_the_actual_direct_commit(self):
        from types import SimpleNamespace
        from awareness import build_graph
        from index_admission import preview_index, reconcile_committed_preview
        from ledger import seed, transition
        from snapshot import snapshot
        from test_dex import GenesisContract
        from uuid import NAMESPACE_URL, uuid5

        fixture=GenesisContract('test_complete_snapshot')
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        repo=fixture.root
        base,tree,entries=snapshot(repo)
        ids={entry.path:str(uuid5(NAMESPACE_URL,entry.path)) for entry in entries}
        ledger=seed(base,tree,entries,ids)
        graph=build_graph(repo,base,ledger,None)
        earlier=SimpleNamespace(commit=base,tree=tree,graph=graph,rows={cid:{} for cid in ids.values()},
                                scorecard_sha256='a'*64,summary={'ledgerSha256':'b'*64})
        path,birth='tools/demo/a.js','tools/new-pending-owner.py'
        fixture.write(path,b'export const a = 2;\n')
        fixture.write(birth,b'print(1)\n')
        fixture.git('add',path,birth)
        preview=preview_index(repo,earlier,base,tree)
        self.assertEqual(preview['stagedChanges'],2)
        key=ids['tools/demo/b.js']
        inputs=dict(dependencies={path:{}},absentPaths=[birth],scopeFingerprint='c'*64,claimSha256='d'*64)
        prior=[dict(cell=key,clause='dead-file',state='HISTORICAL_REASSESSMENT_REQUIRED',
                    prior=dict(inputs,reviewSha256=pin*64),obligationSha256=pin*64,reviewCarried=False)
               for pin in ('1','2')]
        earlier.rows[key]=dict(path='tools/demo/b.js')
        earlier.summary['historicalCohortContinuity']=dict(independentReviewContinuity=dict(observations=prior))
        bound=preview_index(repo,earlier,base,tree)
        candidate=next(row for row in bound['affectedCandidates'] if row['id']==key)
        matches=candidate['stagedReviewInputs']
        self.assertEqual({x['reviewSha256'] for x in matches},{'1'*64,'2'*64})
        self.assertTrue(all(x['stagedInputs']==sorted([path,birth]) and not x['qualificationCarried']
                            and 'obligationSha256' not in x for x in matches))
        self.assertEqual(len(candidate['reasons']),len(set(candidate['reasons'])))
        proposal,=[e for e in preview['events'] if e['path']==birth]
        self.assertEqual(proposal['kind'],'birth-proposal')
        fixture.git('restore','--staged',path,birth)
        withdrawn=preview_index(repo,earlier,base,tree)
        self.assertEqual(withdrawn['stagedChanges'],0)
        fixture.git('add',path,birth)
        artifact=fixture.base/'staged-preview.json'
        preview.update(scorecardSha256=earlier.scorecard_sha256,ledgerSha256=earlier.summary['ledgerSha256'])
        raw=canonical(preview)
        artifact.write_bytes(raw)
        # Only the index is committed; a competing worktree value must not be used.
        fixture.write(path,b'export const a = 3;\n')
        fixture.git('commit','-qm','Exact staged tree')
        exact=SimpleNamespace(commit=fixture.head())
        committed,tree,entries=snapshot(repo,exact.commit)
        draft,_=transition(ledger,committed,tree,entries)
        born,=[r for r in draft['records'] if r['path']==birth and r['state']=='active']
        self.assertNotEqual(born['id'],proposal['id'])
        self.assertNotIn(proposal['id'],{r['id'] for r in draft['records']})
        comparison=dict(candidateImpacts=[dict(id=ids[path])])
        matched=reconcile_committed_preview(repo,earlier,exact,comparison,artifact,sha(raw))
        self.assertEqual(matched['state'],'EXACT_STAGED_DELTA_COMMITTED')
        self.assertEqual(matched['stagedDeltaSha256'],matched['committedDeltaSha256'])
        self.assertFalse(matched['qualificationCarried'])
        self.assertFalse(matched['identityCarried'])
        self.assertEqual(matched['candidateOverlapAuthority'],'NONE')
        withdrawn.update(scorecardSha256=earlier.scorecard_sha256,ledgerSha256=earlier.summary['ledgerSha256'])
        empty=canonical(withdrawn)
        artifact.write_bytes(empty)
        cleared=reconcile_committed_preview(repo,earlier,exact,comparison,artifact,sha(empty))
        self.assertEqual(cleared['state'],'NO_STAGED_CHANGES')
        for field,change in (('affectedCandidates',dict(path='wrong.py')),('events',dict(kind='retirement-proposal'))):
            forged=copy.deepcopy(preview)
            row=next(row for row in forged[field] if row['path']==path)
            row.update(change)
            payload=canonical(forged)
            artifact.write_bytes(payload)
            with self.assertRaisesRegex(ValueError,'exact identity and path|exact committed delta'):
                reconcile_committed_preview(repo,earlier,exact,comparison,artifact,sha(payload))
        artifact.write_bytes(raw)
        with self.assertRaisesRegex(ValueError,'Staged preview digest differs'):
            reconcile_committed_preview(repo,earlier,exact,comparison,artifact,'0'*64)

        fixture.git('restore','--worktree',path)
        fixture.git('checkout','-q','--detach',base)
        fixture.write(path,b'export const a = 4;\n')
        fixture.git('add',path)
        fixture.git('commit','-qm','Different direct tree')
        other=SimpleNamespace(commit=fixture.head())
        differs=reconcile_committed_preview(repo,earlier,other,comparison,artifact,sha(raw))
        self.assertEqual(differs['state'],'COMMITTED_DELTA_DIFFERS')
        self.assertNotEqual(differs['stagedDeltaSha256'],differs['committedDeltaSha256'])
        fixture.git('commit','--allow-empty','-qm','Subsequent successor')
        later=SimpleNamespace(commit=fixture.head())
        result=reconcile_committed_preview(repo,earlier,later,comparison,artifact,sha(raw))
        self.assertEqual(result['state'],'NOT_A_DIRECT_LINEAR_SUCCESSOR')
        forged=canonical(dict(preview,qualification='PASS'))
        artifact.write_bytes(forged)
        with self.assertRaisesRegex(ValueError,'non-provisional status'):
            reconcile_committed_preview(repo,earlier,exact,comparison,artifact,sha(forged))

    def test_stable_adverse_watch_survives_unchanged_successor_and_reopens_only_changed_owner(self):
        from advisory_health import independent_review_continuity, retain_pending_independent_reviews
        kind='contract-divergence'
        def row(name,revision='original',**fields):
            return dict(id=name,path=name+'.py',mode='100644',revision=revision,clauses={},**fields)
        baseline={k:row(k) for k in ('first','second','owner-a','owner-b')}
        def review(target,owner,result='FAIL',commit='source'):
            pin='a' if commit=='source' else 'b'
            input_pins=dict(reviewSha256=pin*64,scopeFingerprint='c'*64,claimSha256='d'*64,
                reviewCommit=commit,witnessSha256='e'*64,dependencies={owner+'.py':dict(mode='100644',oid='original')},
                absentPaths=[],subjectPopulationEvidenceSha256='7'*64,subjectPopulationMeasured=True,
                reviewPopulation=dict(unit='artifact-contract-subjects',units=['observed'],applicability='eligible'))
            scope=dict(reviewedInputs=input_pins,subjectReview=dict(subjects=dict(observed=result)))
            if result=='FAIL': scope['adverseReview']=input_pins
            return dict(baseline[target],clauses={kind:dict(independentScope=scope)})
        reviewed=dict(baseline,first=review('first','owner-a'),second=review('second','owner-b'))
        def advance(before,after,prior=None,**kw):
            summary=dict(historicalCohortContinuity=dict(independentReviewContinuity=prior)) if prior else {}
            return retain_pending_independent_reviews(independent_review_continuity(before,after),summary,after,
                                                      commit='source',scorecard='source-pin',**kw)
        def by_id(x): return {v['cell']:v for v in x['observations']}
        first=advance(reviewed,baseline)
        self.assertEqual(first['reassessmentCandidates'],[])
        self.assertEqual({v['state'] for v in first['observations']},{'HISTORICAL_ADVERSE_NOT_RENEWED'})
        stale={**baseline,'owner-a':row('owner-a',revision='later')}
        change=advance(baseline,stale,first)
        self.assertEqual(change['reassessmentCandidates'],['first'])
        self.assertEqual(by_id(change)['first']['changedDependencies'],['owner-a.py'])
        self.assertEqual(by_id(change)['second']['state'],'HISTORICAL_ADVERSE_NOT_RENEWED')
        self.assertEqual(by_id(change)['first']['origin']['scorecardSha256'],'source-pin')
        self.assertTrue(all(not v['reviewCarried'] for v in change['observations']))
        missing={**baseline,'owner-a':row('owner-a',revision=None)}
        unavailable=advance(baseline,missing,first)
        self.assertEqual(by_id(unavailable)['first']['state'],'HISTORICAL_DEPENDENCY_EVIDENCE_UNAVAILABLE')
        self.assertEqual(advance(missing,baseline,unavailable)['reassessmentCandidates'],[])
        self.assertEqual(advance(missing,stale,unavailable)['reassessmentCandidates'],['first'])
        # A replacement at the same path is no authority for the retired identity.
        gone={k:v for k,v in baseline.items() if k!='first'}
        gone['replacement']=dict(row('replacement'),path='first.py')
        inactive_watch=advance(baseline,gone,first)
        self.assertEqual(by_id(inactive_watch)['first']['state'],'HISTORICAL_TARGET_NOT_ACTIVE')
        changed_gone={**gone,'owner-a':stale['owner-a']}
        inactive=advance(gone,changed_gone,inactive_watch)
        self.assertEqual(inactive['reassessmentCandidates'],[])
        self.assertEqual(by_id(inactive)['first']['state'],'HISTORICAL_REASSESSMENT_DORMANT')
        self.assertEqual(by_id(advance(changed_gone,stale,inactive))['first']['state'],'HISTORICAL_REASSESSMENT_RESTORE_UNVERIFIED')
        self.assertEqual(advance(gone,stale,inactive,verified_restorations={'first'})['reassessmentCandidates'],['first'])
        renewal=dict(baseline,first=review('first','owner-a','PASS','successor'))
        self.assertEqual(by_id(advance(baseline,renewal,first))['first']['state'],'HISTORICAL_ADVERSE_SUPERSEDED')
        renamed=copy.deepcopy(renewal)
        renamed['first']['clauses'][kind]['independentScope']['reviewedInputs']['subjectPopulationEvidenceSha256']='8'*64
        self.assertEqual(by_id(advance(baseline,renamed,first))['first']['state'],'HISTORICAL_ADVERSE_NOT_RENEWED')
        from advisory_health import reassessment_covers_obligation
        pending=by_id(change)['first']
        link=dict(obligationSha256=pending['obligationSha256'])
        bound=renewal['first']['clauses'][kind]['independentScope']['reviewedInputs']
        self.assertTrue(reassessment_covers_obligation(pending,bound,link))
        self.assertFalse(reassessment_covers_obligation(pending,dict(bound,subjectPopulationEvidenceSha256='8'*64),link))
        without_pin=lambda row:{k:v for k,v in row.items() if k!='subjectPopulationEvidenceSha256'}
        self.assertFalse(reassessment_covers_obligation(dict(pending,prior=without_pin(pending['prior'])),without_pin(bound),link))
        incomplete=dict(baseline,first=review('first','owner-a','UNKNOWN','successor'))
        self.assertEqual(by_id(advance(baseline,incomplete,first))['first']['state'],'HISTORICAL_ADVERSE_NOT_RENEWED')
        self.assertEqual(advance(stale,{**stale,'first':renewal['first']},change)['reassessmentCandidates'],['first'])

        # Positive dependencies must survive two unchanged snapshots without renewing a verdict.
        from advisory_health import staged_review_reassessments
        positive=dict(baseline,first=review('first','owner-a','PASS'),second=review('second','owner-b','PASS'))
        watch=advance(positive,baseline)
        later_watch=advance(baseline,baseline,watch)
        self.assertEqual(later_watch['reassessmentCandidates'],[])
        self.assertEqual({x['state'] for x in later_watch['observations']},{'HISTORICAL_REVIEW_NOT_RENEWED'})
        later_summary=dict(historicalCohortContinuity=dict(independentReviewContinuity=later_watch))
        staged,_=staged_review_reassessments(baseline,[dict(path='owner-a.py',id='owner-a',kind='revision-proposal')],
                                              summary=later_summary)
        self.assertEqual(staged,[('first','first.py',kind)])
        without,_=staged_review_reassessments(baseline,[dict(path='unrelated.py',id='new',kind='revision-proposal')],
                                               summary=later_summary)
        self.assertEqual(without,[])
        reopened=advance(baseline,stale,later_watch)
        self.assertEqual(reopened['reassessmentCandidates'],advance(positive,stale)['reassessmentCandidates'])
        self.assertEqual(reopened['reassessmentCandidates'],['first'])
        self.assertEqual(by_id(reopened)['first']['origin'],by_id(watch)['first']['origin'])
        self.assertFalse(by_id(reopened)['first']['isAdverse'])
        self.assertTrue(all(not x['reviewCarried'] for x in reopened['observations']))

    def test_queue_keeps_partial_resolution_separate_from_another_population(self):
        from cell_review_policy import project_reassessments
        prior=dict(reviewCommit='earlier',reviewSha256='a'*64,claimSha256='b'*64,scopeFingerprint='c'*64)
        pending=dict(cell='manifest',clause='contract-divergence',prior=prior,
                     state='HISTORICAL_REASSESSMENT_REQUIRED',obligationSha256='d'*64)
        closed=dict(pending,prior=dict(prior,scopeFingerprint='e'*64),obligationSha256='f'*64,
                    state='HISTORICAL_REASSESSMENT_RESOLVED',resolvedBy=dict(reviewSha256='1'*64))
        queue=[dict(id='manifest'),dict(id='reader')]
        prior['reviewPopulation']=dict(units=['runtime'])
        inputs=dict(reviewPopulation=dict(units=['historical']))
        scope=dict(reviewedInputs=inputs,coverage='INCOMPLETE')
        current={'manifest':dict(clauses={'contract-divergence':dict(independentScope=scope)})}
        project_reassessments(dict(observations=[closed,pending,dict(pending,cell='reader',
                              state='HISTORICAL_REVIEW_NOT_RENEWED')]),queue,current)
        first,second=queue[0]['independentReassessments']
        self.assertEqual(first['obligationSha256'],pending['obligationSha256'])
        self.assertNotIn('resolvedBy',first)
        self.assertEqual(second['resolvedBy'],closed['resolvedBy'])
        self.assertNotIn('independentReassessments',queue[1])
        self.assertEqual(first['currentEvidence'],'DIFFERENT_POPULATION')
        inputs['reviewPopulation']=prior['reviewPopulation']
        project_reassessments(dict(observations=[pending]),queue,current)
        self.assertEqual(queue[0]['independentReassessments'][0]['currentEvidence'],'INCOMPLETE_SCOPE')
        legacy=[dict(id='manifest')]
        project_reassessments(dict(observations=[dict(pending,prior={})]),legacy,current)
        self.assertIsNone(legacy[0]['independentReassessments'][0]['reviewSha256'])

    def test_bound_graph_and_scorecard_must_agree_with_active_ledger_objects(self):
        from advisory_query import View
        from types import SimpleNamespace
        entry=dict(id='id',path='a.py',mode='100644',oid='a',state='active')
        draft=dict(records=[entry])
        view=SimpleNamespace(summary=dict(ledgerSha256='pin'),graph=dict(nodes=[entry]),
                             rows={'id':dict(entry,revision='a')})
        self.assertEqual(View.verify_ledger(view,draft,'pin','Test'),{('id','a.py','a','100644')})
        for field,value in [('path','other.py'),('mode','100755'),('oid','new'),('id','replacement')]:
            view.graph['nodes']=[dict(entry,**{field:value})]
            with self.assertRaisesRegex(ValueError,'graph and exact draft'):
                View.verify_ledger(view,draft,'pin','Test')
        view.graph['nodes']=[entry]
        view.rows['id']['revision']='new'
        with self.assertRaisesRegex(ValueError,'scorecard rows'):
            View.verify_ledger(view,draft,'pin','Test')

    def test_analyzer_change_alone_does_not_change_test_source(self):
        from test_awareness import node,graph
        from invalidation import plan
        target=node('target','target')
        test=node('test','test',category='test-candidate')
        base=graph([test,target],[('test','target','test-reference-candidate')])
        result=plan(dict(base,analyzerIdentity='earlier'),dict(base,analyzerIdentity='later'))
        self.assertEqual(set(result['changedIds']),{'target','test'})
        reasons={row['id']:row['reasons'] for row in result['candidates']}
        self.assertIn('graph-analyzer-changed',reasons['test'])
        self.assertNotIn('changed-source-or-relationship',reasons['test'])
        self.assertNotIn('supporting-evidence-changed',reasons['target'])
        self.assertIn('supporting-evidence-impact-unverified',reasons['target'])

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
    def test_staged_and_scorecard_share_registration_obligation(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from advisory_source import include_written_delegation_impact
        from index_admission import include_staged_delegation_rechecks
        from role_obligations import registrations
        paths={path:dict(id=cid,path=path,revision=cid+'1',mode='100644',subsystem='test')
               for path,cid in (('p.cjs','p'),('c.cjs','c'),('package.json','m'))}
        initial=b'{"scripts":{"smoke:p":"node p.cjs"}}'
        roles,_=registrations(initial,paths['package.json'],paths)
        parent,child=paths['p.cjs'],paths['c.cjs']
        hit=dict(parent=parent,childRevision='c1',writtenScope='DIRECT_WITHIN_FUNCTION_BODY',
                 executionEstablished=False,parentRegistration=roles)
        rows={r['id']:r for r in paths.values()}
        rows['c']=dict(child,advisory={'writtenDelegatedUse':{'leads':[hit]}})
        from cell_review import canonical
        prior=SimpleNamespace(rows=rows,summary={'artifactHashes':{'registered-roles.json':'pin'}},
                              artifact=lambda name:canonical(roles))
        common=dict(reviewSubsystems=[],events=[dict(path='package.json',id='m',kind='revision-proposal')])
        delta={'package.json':dict(newOid='m2',newMode='100644',status='M')}
        for raw,reason in ((b'{"scripts":{}}','recheck'),(b'[]','unavailable'),(initial,None)):
            with patch('index_admission.git',side_effect=[str(len(raw)).encode(),raw]):
                stage=include_staged_delegation_rechecks(None,prior,delta,dict(common,affectedCandidates=[]))
            expected=[] if reason is None else ['historical-written-delegation-registration-'+reason]
            self.assertEqual([r for row in stage['affectedCandidates'] for r in row['reasons']],expected)
            graph={'nodes':[dict(row,oid=row['revision']) for row in paths.values()]}
            card=include_written_delegation_impact(dict(common,candidates=[]),prior,graph,
                                                   None if reason=='unavailable' else [] if reason else roles)
            self.assertEqual(card['candidates'],stage['affectedCandidates'])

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

        fx=GenesisContract(); self.addCleanup(fx.doCleanups); fx.setUp()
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
        from unittest.mock import patch
        with patch('awareness.analyzer_identity',return_value='a'*64):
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
        impact=json.loads((card/'impact.json').read_bytes())
        self.assertEqual(set(impact['changedIds']),set(ids.values()))
        self.assertTrue(all('graph-analyzer-changed' in row['reasons'] for row in impact['candidates']))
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
