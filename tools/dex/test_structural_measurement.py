"""Synthetic immutable Git fixture for the structural sensor."""
import copy
import pathlib
import subprocess
import tempfile
import unittest
from structural_measurement import definitions, measure, validate_rows, sha
from snapshot import snapshot
from ledger_genesis import canonical
FUNC='''def process(items):
    result = []
    for item in items:
        if item > 0:
            result.append(item * 2)
        else:
            result.append(0)
    return result
'''

class Tests(unittest.TestCase):
    def test_bound_retained_route_does_not_certify_global_supersession(self):
        import os
        from advisory_reviews import compare_supersession
        from snapshot import git
        with tempfile.TemporaryDirectory() as temp:
            root=pathlib.Path(temp)
            repo=root/'source'
            repo.mkdir()
            git(repo,'init','-q')
            git(repo,'config','user.email','fixture@example.invalid')
            git(repo,'config','user.name','Fixture')
            sources={'old.js':("Old.run = function(input) { if (window.New && typeof New.run === 'function') "
                               "return New.run(input); console.warn('not ready'); return []; };"),
                     'new.js':'New.run = input => execute(input);',
                     'caller.js':("(function () { Caller.open = function(input) { console.log('attempt'); "
                                  "if (window.Old && typeof Old.run === 'function') return Old.run(input); "
                                  "return Caller.backup(input); }; })();")}
            for name,body in sources.items():
                (repo/name).write_bytes(body.encode('utf-8'))
            git(repo,'add','.')
            git(repo,'commit','-qm','Test three exact route roles')
            def current():
                commit,tree,entries=snapshot(repo)
                return commit,tree,{row.path:row.oid for row in entries}
            commit,tree,revisions=current()
            bindings={key:dict(path=path,revision=revisions[path],symbol=symbol) for key,path,symbol in
                      (('predecessor','old.js','Old.run'),('successor','new.js','New.run'),
                       ('consumer','caller.js','Caller.open'))}
            report=dict(schema='eveos.dex.retained-route-observation.v1',commit=commit,tree=tree,bindings=bindings,
                        obligation='route',cases=dict(both='delegated',successorMissing='facade-empty',
                                                      predecessorMissing='caller-fallback'))
            observation_path=root/'receipt.json'
            raw_report=canonical(report)
            observation_path.write_bytes(raw_report)
            def compare(*, use=True, proof_digest=None, parser=True):
                commit,tree,revisions=current()
                premise=canonical(dict(schema='eveos.dex.supersession-premise.v1',commit=commit,tree=tree,
                    revisions=revisions,predecessor='old.js',successor='new.js',scope='Exact written compatibility lane',
                    consumerClosure='bounded',retainedRouteEvidence='receipt.json',obligations={'route':dict(
                        consumer='caller.js',coverage='equivalent',activation='routed',basis='Claimed complete migration.')}))
                (root/'premise.json').write_bytes(premise)
                proofs=[dict(path='premise.json',sha256=sha(premise))]
                if use:
                    proofs.append(dict(path='receipt.json',sha256=proof_digest or sha(observation_path.read_bytes())))
                cells=[dict(path=path,revision=rev) for path,rev in revisions.items()]
                acorn=pathlib.Path(os.environ['DEX_TEST_PARSER']) if parser else None
                return compare_supersession(repo,root,proofs,'premise.json',cells,commit,tree,acorn)
            proven=compare()
            self.assertEqual((proven['result'],proven['retained']),('RETAINED_OBLIGATION',['route']))
            self.assertEqual(proven['corroboration']['reportedFixtureExecution'],'NOT_INDEPENDENTLY_REPLAYED')
            self.assertFalse(proven['retirementAuthorized'])
            self.assertEqual(compare(use=False)['result'],'UNKNOWN')
            self.assertEqual(compare(parser=False)['result'],'UNKNOWN')
            observation_path.write_bytes(canonical(dict(report,cases=dict(both='delegated'))))
            self.assertEqual(compare()['result'],'UNKNOWN')
            with self.assertRaisesRegex(ValueError,'digest differs'):
                compare(proof_digest=sha(raw_report))
            observation_path.write_bytes(raw_report)
            (repo/'guide.md').write_bytes(b'# Unrelated documentation')
            git(repo,'add','guide.md')
            git(repo,'commit','-qm','Keep the route sources unchanged')
            retained=compare()['corroboration']
            self.assertEqual((retained['state'],retained['sameSnapshot']),('SOURCE_CORROBORATED',False))
            (repo/'new.js').write_bytes(b'New.run = input => aDifferentImplementation(input);')
            git(repo,'commit','-qam','Change relevant successor object')
            self.assertEqual(compare()['corroboration']['state'],'HISTORICAL_UNREVIEWED')
            commit,tree,revisions=current()
            (repo/'caller.js').write_bytes(b'Caller.open = input => New.run(input);')
            git(repo,'commit','-qam','Move caller directly to the successor')
            commit,tree,revisions=current()
            bindings['consumer']['revision']=revisions['caller.js']
            bindings['successor']['revision']=revisions['new.js']
            observation_path.write_bytes(canonical(dict(report,commit=commit,tree=tree,bindings=bindings)))
            self.assertEqual(compare()['corroboration']['reason'],'WRITTEN_ROUTE_CONTRAST_NOT_CORROBORATED')

    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory();cls.root=pathlib.Path(cls.tmp.name)
        files={'a.py':FUNC,'b.py':'# comment\n'+FUNC,'c.py':FUNC.replace('item * 2','item * 3'),
               'test_a.py':FUNC,'tiny.py':'def f(): return 1\n','invalid.py':'def nope(:\n',
               'token_secret.py':FUNC,'x.js':'same\n','y.js':'same\n','empty.py':'',
               'doc.md':'doc','same.py':FUNC+'\n'+FUNC,'excluded.py':FUNC,
               'isolated.py':(FUNC.replace('process','isolated')+'\n')*2}
        def git(*args):subprocess.run(['git','-C',str(cls.root),*args],check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        git('init','-q');git('config','user.email','fixture@example.invalid');git('config','user.name','Fixture')
        for n,v in files.items():(cls.root/n).write_text(v,encoding='utf-8')
        git('add','.');git('commit','-qm','fixture')
        c,t,e=snapshot(cls.root);cls.entries=e
        cls.rows=[dict(id='id-'+x.path,path=x.path,revision=x.oid,mode=x.mode,
            category=('test-candidate' if x.path=='test_a.py' else 'documentation' if x.path=='doc.md' else 'excluded-scope' if x.path=='excluded.py' else 'source-candidate'),
            coverage='candidate-analysis',evidenceFingerprint='fixture',qualification='NOT_QUALIFIED',clauses={'dup-code':{'score':None}}) for x in e]
        cls.prior=dict(commit=c,tree=t,records=len(e),evidenceFingerprint='fixture')
        cls.records,cls.groups,cls.summary=measure(cls.root,cls.rows,cls.prior)
        cls.profiles={p['path']:p for p in cls.records}

    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def test_coverage(self):self.assertEqual(len(self.records),len(self.entries))
    def test_comment_normalization(self):self.assertEqual(definitions(FUNC)[0]['fingerprint'],definitions('# comment\n'+FUNC)[0]['fingerprint'])
    def test_behavior_difference(self):self.assertNotEqual(definitions(FUNC)[0]['fingerprint'],definitions(FUNC.replace('item * 2','item * 3'))[0]['fingerprint'])
    def test_clone_measurement(self):
        self.assertEqual(self.profiles['a.py']['structuralOverlapPercent'],100)
        self.assertEqual(self.profiles['c.py']['structuralOverlapPercent'],0)
        self.assertEqual(self.summary['structuralPeerCells'],3)
    def test_partition(self):self.assertEqual(self.profiles['test_a.py']['structuralOverlapPercent'],0)
    def test_exact(self):
        self.assertTrue(self.profiles['x.js']['exactObjectPeer']);self.assertTrue(self.profiles['y.js']['exactObjectPeer'])
        self.assertFalse(self.profiles['a.py']['exactObjectPeer']);self.assertEqual(self.summary['exactObjectPeerCells'],2)
    def test_metadata_only(self):
        self.assertEqual(self.profiles['token_secret.py']['pythonState'],'NOT_MEASURED')
        self.assertIsNone(self.profiles['token_secret.py']['exactObjectPeer'])
        self.assertEqual(self.profiles['excluded.py']['pythonState'],'NOT_APPLICABLE')
    def test_tiny_empty_invalid(self):
        for name,state in [('tiny.py','NO_ELIGIBLE_DEFINITIONS'),('empty.py','EMPTY_NOT_MEASURED'),('invalid.py','PARSE_OR_BUDGET_UNAVAILABLE')]:
            self.assertEqual(self.profiles[name]['pythonState'],state);self.assertIsNone(self.profiles[name]['structuralOverlapPercent'])
    def test_never_health(self):
        self.assertTrue(all(p['redundancyScore'] is None and p['freshnessScore'] is None and p['outdatedScore'] is None and p['qualification']=='NOT_QUALIFIED' for p in self.records))
    def test_revision_mismatch(self):
        rows=copy.deepcopy(self.rows);rows[0]['revision']='bad'
        with self.assertRaises(ValueError):measure(self.root,rows,self.prior)
    def test_duplicate(self):
        with self.assertRaises(ValueError):measure(self.root,self.rows+[self.rows[0]],self.prior)
    def test_missing(self):
        with self.assertRaises(ValueError):measure(self.root,self.rows[1:],self.prior)
    def test_snapshot_mismatch(self):
        with self.assertRaises(ValueError):measure(self.root,self.rows,dict(self.prior,tree='bad'))
    def test_worktree_isolation(self):
        p=self.root/'a.py';before=p.read_bytes()
        try:
            p.write_text('uncommitted',encoding='utf-8')
            self.assertEqual(measure(self.root,self.rows,self.prior),(self.records,self.groups,self.summary))
        finally:p.write_bytes(before)
    def test_same_cell_no_cross_file(self):
        self.assertEqual(self.profiles['same.py']['matchedPythonDefinitions'],2)
        self.assertEqual(self.profiles['isolated.py']['structuralOverlapPercent'],0)
        self.assertEqual(len([g for g in self.groups if g['kind']=='python-exact-ast']),1)


class ForwarderScopeTest(unittest.TestCase):
    def test_exact_helper_binding_and_effects_replay_through_native_cohort(self):
        import json
        import uuid
        from cohort_packet import PURPOSES, ROLE_PLAN, change_report, prepare, verified_packet
        from cohort_populations import POLICY, SEMANTIC
        from ledger import seed
        from scorecard import SIZE_POLICY, run
        import sys
        from snapshot import git

        wrapper = ('from OWNER import normalize\ndef quote(flag):\n'
                   '    if type(flag) is not bool: raise TypeError\n    return normalize(flag)\n')
        pure = 'def normalize(flag):\n    return not flag\n'
        with tempfile.TemporaryDirectory() as directory:
            root=pathlib.Path(directory).resolve()
            repo=root/'repo'
            repo.mkdir()
            for args in [('init','--template='),('config','user.name','Fixture'),
                         ('config','user.email','fixture@example.invalid'),('config','commit.gpgsign','false')]:
                git(repo,*args)
            from advisory import METHODS
            from cohort_packet import POLICY as FOUNDATION_POLICY
            source=pathlib.Path(__file__).resolve().parents[2]
            for name in dict.fromkeys((*FOUNDATION_POLICY,POLICY,SIZE_POLICY,*('tools/dex/'+method for method in METHODS))):
                dest=repo/name
                dest.parent.mkdir(exist_ok=True,parents=True)
                dest.write_bytes((source/name).read_bytes())
            samples={'alpha.py':wrapper.replace('OWNER','pure_owner'),
                     'beta.py':'# Different file revision\n'+wrapper.replace('OWNER','pure_owner'),
                     'gamma.py':wrapper.replace('OWNER','state_owner'),
                     'rebound.py':wrapper.replace('OWNER','pure_owner')+'normalize = lambda flag: flag\n',
                     'pure_owner.py':pure,
                     'state_owner.py':'history=[]\n'+pure.replace('    return','    history.append(flag)\n    return')}
            for name,body in samples.items():
                (repo/name).write_text(body,encoding='utf-8')
            git(repo,'add','.')
            git(repo,'commit','-qm','Pinned independent forwarder bindings')
            commit,tree,entries=snapshot(repo)
            ledger=root/'ledger.json'
            ledger.write_bytes(canonical(seed(commit,tree,entries,{e.path:str(uuid.uuid4()) for e in entries})))
            cases={'same-owner':('beta.py',['pure_owner']),
                   'side-effect':('gamma.py',['pure_owner','state_owner']),
                   'unbound':('gamma.py',['pure_owner']),'rebound':('rebound.py',['pure_owner'])}
            subjects={key:dict(path='alpha.py',contract='Compare bounded forwarder behavior '+key,
                boundBooleanForwarders=dict(peer=peer,owners=owners)) for key,(peer,owners) in cases.items()}
            clauses={name:dict(applicability='undetermined',method='unestablished-population',evidence=['alpha.py'],
                               denominator='Out of scope.',counterevidence='No conclusion.') for name in PURPOSES}
            clauses['dup-code']=dict(method=SEMANTIC,applicability='eligible',evidence=['alpha.py'],
                                     denominator='Bounded forwarding comparisons.',counterevidence='Owner substitution remains open.',
                                     subjects=subjects)
            only=dict(clauses)
            only['dup-code']=dict(clauses['dup-code'],subjects={'bounded-distinction':dict(
                path='gamma.py',contract='Confirm bounded effect contrast only.',
                boundBooleanForwarders=dict(peer='alpha.py',owners=['pure_owner','state_owner']))})
            plan=root/'plan.json'
            plan.write_bytes(canonical(dict(schema=ROLE_PLAN,cohort='forwarder-fixture',producer='fixture-producer',
                cells=[dict(path='alpha.py',role='Controlled forwarding',criticality='unreviewed',clauses=clauses),
                       dict(path='gamma.py',role='Controlled contrast',criticality='unreviewed',clauses=only)])))
            output=root/'packet'
            prepare(repo,commit,ledger,plan,output,None)
            packet,scope=verified_packet(repo,commit,ledger,output,sha((output/'packet.json').read_bytes()))
            result=packet['cells'][0]['clauses']['dup-code']
            self.assertEqual({key:value['result'] for key,value in result['observations'].items()},
                             {'same-owner':'UNKNOWN','side-effect':'PASS','unbound':'UNKNOWN','rebound':'UNKNOWN'})
            witness=result['measurement']
            self.assertEqual(witness['same-owner']['forwarderComparison']['state'],'EQUIVALENT_WITHIN_MODEL')
            self.assertEqual(witness['side-effect']['forwarderComparison']['counterexample'],
                             dict(argument=False,returns=[True,True],appends=[False,True]))
            self.assertEqual(witness['unbound']['forwarderComparison']['state'],'UNKNOWN')
            self.assertEqual(witness['rebound']['forwarderComparison']['state'],'UNKNOWN')
            probe=('import json,sys; sys.path.insert(0,sys.argv[1]); '
                   'import alpha,beta,gamma,rebound,state_owner; '
                   'print(json.dumps([alpha.quote(False),beta.quote(False),gamma.quote(False),'
                   'rebound.quote(False),state_owner.history]))')
            runtime=json.loads(subprocess.check_output([sys.executable,'-I','-B','-c',probe,str(repo)],timeout=10))
            self.assertEqual(runtime,[True,True,True,False,[False]])
            producer=next(cell for cell in packet['cells'] if cell['path']=='gamma.py')
            self.assertEqual(producer['clauses']['dup-code']['disposition'],'READY_FOR_REVIEW')
            scorecard=root/'scorecard'
            report=run(repo,commit,ledger,scorecard,advisory=True,
                       cohort_bindings=[(output,sha((output/'packet.json').read_bytes()))])
            rows=[json.loads(line) for line in (scorecard/'cell-scorecard.jsonl').read_bytes().splitlines()]
            measured=next(row for row in rows if row['path']=='gamma.py')['clauses']['dup-code']
            self.assertEqual((measured['wholeClause'],measured['score'],report['completeWholeClauses']),
                             ('UNKNOWN',None,0))
            self.assertEqual(packet['admission'],'AWAITING_INDEPENDENT_REVIEW_AND_AUTHORITY')
            from advisory_query import View, compare
            identities={row['path']:row['id'] for row in rows}
            (repo/'unrelated.md').write_text('# No dependent change\n',encoding='utf-8')
            git(repo,'add','unrelated.md')
            git(repo,'commit','-qm','Unrelated middle revision')
            identities['unrelated.md']=str(uuid.uuid4())
            mid_commit,mid_tree,mid_entries=snapshot(repo)
            middle=root/'middle-ledger.json'
            middle.write_bytes(canonical(seed(mid_commit,mid_tree,mid_entries,identities)))
            without=root/'middle-without-projection'
            baseline=run(repo,mid_commit,middle,without,advisory=True,prior_path=ledger)
            self.assertEqual(baseline['historicalCohortContinuity']['state'],'PREDECESSOR_SCORECARD_NOT_SUPPLIED')
            self.assertEqual(json.loads((without/'impact.json').read_bytes())['predecessorAnalyzerEvidence'],'HISTORICAL_ANALYZER_UNVERIFIED')
            mid_card=root/'middle-scorecard'
            base_pin=sha((scorecard/'summary.json').read_bytes())
            middle_summary=run(repo,mid_commit,middle,mid_card,advisory=True,prior_path=ledger,
                               prior_scorecard_binding=(scorecard,base_pin))
            self.assertEqual(middle_summary['historicalCohortContinuity']['pendingReviewHints'],0)
            self.assertEqual(json.loads((mid_card/'impact.json').read_bytes())['predecessorAnalyzerEvidence'],'PINNED_PREDECESSOR_GRAPH')
            middle_view=View(repo,mid_commit,mid_card)
            evidence=middle_view.rows[identities['gamma.py']]['clauses']['dup-code']
            self.assertFalse(evidence.get('producerCohort'))
            carried,=evidence['historicalProducerCohorts']
            self.assertEqual(carried['sourceCommit'],commit)
            self.assertFalse(carried['wholeAssessmentCarried'])
            (repo/'state_owner.py').write_text(pure,encoding='utf-8')
            from index_admission import preview_current
            git(repo,'add','state_owner.py')
            middle_pin=sha((mid_card/'summary.json').read_bytes())
            stage=preview_current(repo,mid_card,middle_pin,middle)
            self.assertTrue(any(x['path']=='gamma.py' and not x['wholeAssessmentCarried']
                                for x in stage['historicalCohortRechecks']))
            git(repo,'commit','-qam','Owner revision changes without changing the forwarding cell')
            new_commit,new_tree,new_entries=snapshot(repo)
            successor=root/'successor-ledger.json'
            successor.write_bytes(canonical(seed(new_commit,new_tree,new_entries,identities)))
            new_card=root/'successor-scorecard'
            latest=run(repo,new_commit,successor,new_card,advisory=True,prior_path=middle,
                       prior_scorecard_binding=(mid_card,middle_pin))
            self.assertGreater(latest['historicalCohortContinuity']['pendingReviewHints'],0)
            new_view=View(repo,new_commit,new_card)
            impact=compare(repo,middle_view,new_view)
            missing=compare(repo,View(repo,mid_commit,without),new_view)
            self.assertEqual(missing['priorHistoricalCohortContinuity']['state'],'PREDECESSOR_SCORECARD_NOT_SUPPLIED')
            self.assertFalse(missing['historicalCohortRechecks'])
            self.assertTrue(any(x['path']=='gamma.py' and not x['wholeAssessmentCarried']
                                for x in impact['historicalCohortRechecks']))
            report=change_report(repo,'HEAD',packet,scope)
            changed=next(row for row in report['rows'] if row['kind']=='dup-code')
            self.assertEqual(changed['semanticAssessment'],'STALE_CLOSURE_UNPROVEN')
            self.assertEqual(report['assessmentsReused'],0)
            # D: a genuine new-but-narrower verified producer packet is not a resolution.
            (repo/'unrelated.md').write_text('# Another unrelated change\n',encoding='utf-8')
            git(repo,'commit','-qam','Prepare narrower successor without resolving original scope')
            tip,tip_tree,tip_entries=snapshot(repo)
            tip_ledger=root/'tip-ledger.json'
            tip_ledger.write_bytes(canonical(seed(tip,tip_tree,tip_entries,identities)))
            narrow_plan=root/'narrow-plan.json'
            narrow=dict(clauses)
            narrow['dup-code']=dict(method=SEMANTIC,applicability='eligible',evidence=['gamma.py'],
                denominator='One narrower reconsideration only.',counterevidence='Original owner remains pending.',
                subjects={'small-scope':dict(path='gamma.py',contract='Review only the exact forwarding cell.')},
                observations={'small-scope':dict(result='UNKNOWN',reason='Not independently resolved.')})
            narrow_plan.write_bytes(canonical(dict(schema=ROLE_PLAN,cohort='narrow-successor',producer='fixture-producer',
                cells=[dict(path='gamma.py',role='Controlled contrast',criticality='unreviewed',clauses=narrow)])))
            narrow_packet=root/'narrow-packet'
            prepare(repo,tip,tip_ledger,narrow_plan,narrow_packet,None)
            tip_card=root/'tip-card'
            tip_summary=run(repo,tip,tip_ledger,tip_card,advisory=True,prior_path=successor,
                cohort_bindings=[(narrow_packet,sha((narrow_packet/'packet.json').read_bytes()))],
                prior_scorecard_binding=(new_card,sha((new_card/'summary.json').read_bytes())))
            self.assertGreater(tip_summary['historicalCohortContinuity']['pendingReviewHints'],0)
            tip_view=View(repo,tip,tip_card)
            retained=tip_view.rows[identities['gamma.py']]['clauses']['dup-code']
            self.assertEqual(retained['producerCohort']['disposition'],'UNRESOLVED')
            old,=retained['historicalProducerCohorts']
            self.assertIn('state_owner.py',old['pendingChanges']['assessmentInputs'])
            self.assertNotIn('state_owner.py',retained['producerCohort']['reassessmentInputs']['assessmentPaths'])
            (repo/'state_owner.py').write_text(pure+'# Subsequent owner edit\n',encoding='utf-8')
            git(repo,'add','state_owner.py')
            next_stage=preview_current(repo,tip_card,sha((tip_card/'summary.json').read_bytes()),tip_ledger)
            self.assertTrue(any(x['path']=='gamma.py' and x['changedAssessmentInputs']==['state_owner.py']
                                for x in next_stage['historicalCohortRechecks']))
            # E: revision of the assessed subject itself does not discharge the old pending responsibility.
            (repo/'state_owner.py').write_text(pure,encoding='utf-8')
            (repo/'gamma.py').write_text(samples['gamma.py']+'# Subject revision\n',encoding='utf-8')
            git(repo,'add','state_owner.py','gamma.py')
            git(repo,'commit','-qm','Revise subject without resolving owner obligation')
            revised,revised_tree,revised_entries=snapshot(repo)
            revised_ledger=root/'revised-ledger.json'
            revised_ledger.write_bytes(canonical(seed(revised,revised_tree,revised_entries,identities)))
            revised_card=root/'revised-card'
            run(repo,revised,revised_ledger,revised_card,advisory=True,prior_path=tip_ledger,
                prior_scorecard_binding=(tip_card,sha((tip_card/'summary.json').read_bytes())))
            subject=View(repo,revised,revised_card).rows[identities['gamma.py']]
            stale,=subject['clauses']['dup-code']['historicalProducerCohorts']
            self.assertEqual(stale['subjectState'],'REVISED_SUBJECT_REVIEW_REQUIRED')
            self.assertNotEqual(stale['sourceSubject']['revision'],subject['revision'])
            self.assertIn('state_owner.py',stale['pendingChanges']['assessmentInputs'])
            self.assertFalse(stale['wholeAssessmentCarried'])
            # F/G: ordinary verified ledger edges distinguish relocation from retirement.
            from ledger_genesis import advance_draft
            def transition_scorecard(previous_ledger, previous_card, label, **options):
                step,card=root/(label+'-step'),root/(label+'-card')
                advance_draft(repo,previous_ledger,sha(previous_ledger.read_bytes()),'HEAD',step,**options)
                commit=git(repo,'rev-parse','HEAD').decode().strip()
                summary=run(repo,commit,step/'identity-ledger-draft.json',card,advisory=True,prior_path=previous_ledger,
                    prior_replay=[(step,sha((step/'summary.json').read_bytes()))],
                    prior_scorecard_binding=(previous_card,sha((previous_card/'summary.json').read_bytes())))
                return View(repo,commit,card),step/'identity-ledger-draft.json',card,summary
            git(repo,'mv','gamma.py','renewed.py')
            git(repo,'commit','-qm','Relocate the same draft identity')
            moved,moved_ledger,moved_card,_=transition_scorecard(revised_ledger,revised_card,'moved',moves=[('gamma.py','renewed.py')])
            moved_scope,=moved.rows[identities['gamma.py']]['clauses']['dup-code']['historicalProducerCohorts']
            self.assertEqual(moved_scope['subjectState'],'VERIFIED_MOVE_REVIEW_REQUIRED')
            self.assertEqual(moved_scope['sourceSubject']['path'],'gamma.py')
            self.assertIn('state_owner.py',moved_scope['pendingChanges']['assessmentInputs'])
            git(repo,'rm','renewed.py')
            git(repo,'commit','-qm','Retire without closing historical review')
            retired,_,_,retired_summary=transition_scorecard(moved_ledger,moved_card,'retired')
            self.assertNotIn(identities['gamma.py'],retired.rows)
            self.assertGreater(retired_summary['historicalCohortContinuity']['retiredPendingScopes'],0)
            # Branch from A before any review is pending: only an actual bound owner edit should survive.
            for label,dependency in [('paired','state_owner.py'),('unrelated','separate-note.md')]:
                git(repo,'checkout','-q','--detach',commit)
                (repo/'gamma.py').write_text(samples['gamma.py']+'# Subject change\n',encoding='utf-8')
                (repo/dependency).write_text(pure if label=='paired' else '# Separate\n',encoding='utf-8')
                git(repo,'add','gamma.py',dependency)
                git(repo,'commit','-qm','Change subject and '+dependency)
                branch,_,_,_=transition_scorecard(ledger,scorecard,label)
                current=branch.rows[identities['gamma.py']]['clauses']['dup-code']
                old_scopes=current.get('historicalProducerCohorts',[])
                self.assertEqual(bool(old_scopes),label=='paired')
                if old_scopes:
                    self.assertEqual(old_scopes[0]['pendingChanges']['assessmentInputs'],['state_owner.py'])

class SharedPythonSourceShapeTests(unittest.TestCase):
    def test_shared_shape_preserves_separate_sensors_and_compile_guard(self):
        from unittest.mock import patch
        from advisory_source import SourceInventory, python_shape
        from flow_evidence import python_sites, python_tree_sites
        from structural_measurement import definitions, tree_definitions
        from snapshot import Entry
        source='def check(flag):\n    if flag:\n        return 1\n    return 0\n    value = 3\n'
        tree,count,symbols,omitted=python_shape(source)
        self.assertEqual(python_tree_sites(tree,count,include_units=True),python_sites(source,include_units=True))
        self.assertEqual(tree_definitions(tree,count),definitions(source))
        self.assertEqual([row['name'] for row in symbols],['check'])
        self.assertEqual(omitted,0)
        inventory=SourceInventory(None)
        entry=Entry('check.py','100644','blob','1'*40,len(source))
        with patch('ast.parse',wraps=__import__('ast').parse) as parse:
            inventory.observe('test',entry,{},source,())
            self.assertEqual(parse.call_count,1)
        tree,count,_,_=python_shape('return 1\n')
        self.assertEqual(python_tree_sites(tree,count)['state'],'PARSE_OR_BUDGET_UNAVAILABLE')


class CanonicalRepresentationTests(unittest.TestCase):
    def test_recognizes_only_exact_source_forms(self):
        from structural_measurement import canonical_json_representation as identify
        raw=(b'import json\n'
             b'def serialize(x):\n'
             b'    return (json.dumps(x, sort_keys=True, separators=(",", ":"), '
             b'ensure_ascii=True)+"\\n").encode()\n')
        self.assertIs(identify(raw,'serialize'),True)
        self.assertIs(identify(raw.replace(b'ensure_ascii=True',b'ensure_ascii=False')
                               .replace(b'.encode()',b'.encode("utf-8")'),'serialize'),False)
        for changed in (raw.replace(b'sort_keys=True',b'sort_keys=False'),
                        raw.replace(b'.encode()',b'.encode("utf-16")'),
                        raw+b'\njson = replacement\n',raw+b'\nimport alternate as json\n',
                        raw+b'\njson.dumps = replacement\n',
                        raw.replace(b'serialize(x)',b'serialize(json)').replace(b'dumps(x,',b'dumps(json,'),
                        raw+b'\ndef serialize(x): return x\n',
                        raw.replace(b'import json\n',b'from other import json\n')):
            with self.subTest(changed=changed):
                self.assertIsNone(identify(changed,'serialize'))


    def test_del_is_ascii_but_is_not_printable_and_bytes_differ(self):
        import json
        from structural_measurement import canonical_json_byte_contract
        compare=lambda domain:canonical_json_byte_contract([True,False],domain,'same-bytes-required')
        report=compare('ascii-json')
        self.assertEqual(report['result'],'BYTE_DIVERGENCE')
        diff=report['counterexample']
        self.assertEqual(diff['input']['label'],'\x7f')
        a,b=map(bytes.fromhex,diff['bytesHex'])
        self.assertNotEqual(a,b)
        self.assertEqual(json.loads(a),json.loads(b))
        self.assertEqual(compare('printable-ascii-json')['result'],'COMPATIBLE_IN_MODEL')
        self.assertEqual(compare('unknown')['result'],'UNKNOWN')


if __name__=='__main__':unittest.main(verbosity=2)
