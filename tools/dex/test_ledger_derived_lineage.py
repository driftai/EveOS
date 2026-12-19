"""Native DEX fixtures for explicit derived identity and replay."""
from contextlib import closing, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import runpy
import unittest
from unittest import mock
import uuid

import test_dex
from awareness import build_graph
from cell_registry import build as project_registry
from invalidation import cohort_lifecycle_events, cohort_presence_inputs, index, plan as plan_invalidation, plan_linear_history
from test_awareness import graph, node
from ledger import seed, transition
from ledger_genesis import advance_draft, canonical, reconcile_branches
import ledger_genesis
from ledger_branch_replay import assess_merge_packet, verify_side
from snapshot import Entry, snapshot

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class DerivedLineage(unittest.TestCase):
    def test_copied_object_binds_its_own_birth_commit(self):
        a,b=(Entry(path,'100644','blob','a'*40,1) for path in ('original.py','copy.py'))
        before=seed('1'*40,'2'*40,[a],{a.path:str(uuid.uuid4())})
        after,_=transition(before,'3'*40,'4'*40,[a,b])
        self.assertEqual(next(r for r in after['records'] if r['path']==b.path)['born'],'3'*40)
    def test_native_ancestry_survives_lifecycle_and_bounded_nested_merge(self):
        from scorecard import SIZE_POLICY
        fx = test_dex.GenesisContract()
        self.addCleanup(fx.doCleanups)
        fx.setUp()
        fx.write(SIZE_POLICY,(Path(__file__).resolve().parents[2]/SIZE_POLICY).read_bytes())
        fx.git('add','--',SIZE_POLICY)
        fx.git('commit','-qm','Add the canonical scorecard size policy')
        initial = snapshot(fx.root)
        ids = {entry.path: str(uuid.uuid4()) for entry in initial[2]}
        a,b,retired_parent = (ids[p] for p in ('tools/demo/a.js','tools/demo/b.js','vendor/lib.js'))
        other_active = ids['package.json']
        expected_parents = sorted([a,b])
        draft = seed(*initial,ids)
        fx.git('rm','-q','--','vendor/lib.js')
        fx.git('commit','-qm','Reserve a retired identity in the common draft')
        base,_ = transition(draft,*snapshot(fx.root))
        base_file = fx.base / 'base.json'
        base_file.write_bytes(canonical(base))
        target,moved = 'tools/demo/derived.js','tools/demo/derived-moved.js'
        original,revised = b'export const derived = 1;\n',b'export const derived = 2;\n'
        fx.write(target,original)
        fx.git('add','--',target)
        fx.git('commit','-qm','Create declared derived cell')
        birth_commit = fx.head()
        for label,parents in [('unknown',[a,str(uuid.uuid4())]),('retired',[a,retired_parent]),
                              ('duplicate',[a,a])]:
            out = fx.base / label
            with self.subTest(parent=label), self.assertRaisesRegex(ValueError,'distinct active prior identities'):
                advance_draft(fx.root,base_file,sha(base_file),birth_commit,out,
                              derivations=[(target,p) for p in parents])
            self.assertFalse(out.exists())
        started = fx.base / 'derived-birth'
        cli = Path(__file__).with_name('dex.py')
        result = subprocess.run([sys.executable,'-B',str(cli),'advance-ledger-draft',
            '--repo',str(fx.root),'--prior-ledger',str(base_file),'--prior-sha256',sha(base_file),
            '--ref',birth_commit,'--out',str(started),'--derived-from',target,a,
            '--derived-from',target,b],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr + result.stdout)
        left_tip = started / 'identity-ledger-draft.json'
        child = next(r for r in json.loads(left_tip.read_bytes())['records'] if r['path']==target)
        uid = child['id']
        self.assertEqual(child['parents'],expected_parents)
        self.assertEqual(json.loads((started / 'lineage-advance-events.json').read_bytes())[0]['parents'],
                         expected_parents)
        traces = [('left',started,sha(started / 'summary.json'))]
        def take(label, prior, **kwargs):
            packet = fx.base / label
            advance_draft(fx.root,prior,sha(prior),'HEAD',packet,**kwargs)
            return packet / 'identity-ledger-draft.json'
        def retain(label, prior, **kwargs):
            path = take(label,prior,**kwargs)
            row = next(r for r in json.loads(path.read_bytes())['records'] if r['id']==uid)
            self.assertEqual(row['parents'],expected_parents)
            traces.append(('left',path.parent,sha(path.parent / 'summary.json')))
            return path
        fx.write(target,revised)
        fx.git('commit','-qam','Revise derived child')
        left_tip = retain('derived-revised',left_tip)
        fx.git('mv','--',target,moved)
        fx.git('commit','-qm','Move derived child')
        left_tip = retain('derived-moved',left_tip,moves=[(target,moved)])
        fx.git('rm','-q','--',moved)
        fx.git('commit','-qm','Retire derived child')
        left_tip = retain('derived-retired',left_tip)
        fx.write(moved,revised)
        fx.git('add','--',moved)
        fx.git('commit','-qm','Restore derived child')
        left_tip = retain('derived-restored',left_tip,restorations=[(uid,moved)])
        left_commit = fx.head()
        fx.git('switch','-q','--detach',base['commit'])
        fx.write('docs/README.md',b'# Inner independent revision\n')
        fx.git('commit','-qam','Edit independent inner parent')
        right_tip = take('inner-right',base_file)
        traces.append(('right',right_tip.parent,sha(right_tip.parent / 'summary.json')))
        right_commit = fx.head()
        fx.git('switch','-q','--detach',left_commit)
        fx.git('merge','--no-ff','-qm','Merge both verified inner sides',right_commit)
        inner_commit = fx.head()
        paths = (base_file,left_tip,right_tip)
        pins = tuple(map(sha,paths))
        unproved = fx.base / 'unproved-derived'
        with self.assertRaisesRegex(ValueError,'exact simple birth'):
            reconcile_branches(fx.root,*paths,inner_commit,unproved,input_pins=pins)
        self.assertFalse(unproved.exists())
        event_file = started / 'lineage-advance-events.json'
        authentic = event_file.read_bytes()
        substitute = json.loads(authentic)
        substitute[0]['parents'] = sorted([a,other_active])
        event_file.write_bytes(canonical(substitute))
        with self.assertRaisesRegex(ValueError,'summary does not match native replay'):
            reconcile_branches(fx.root,*paths,inner_commit,unproved,input_pins=pins,branch_steps=traces)
        self.assertFalse(unproved.exists())
        event_file.write_bytes(authentic)
        inner = fx.base / 'inner-derived'
        reconcile_branches(fx.root,*paths,inner_commit,inner,input_pins=pins,branch_steps=traces)
        plan = fx.base / 'inner-plan.json'
        plan.write_bytes(canonical({'schema':'eveos.dex.merge-replay-plan.v1','packet':inner.name,
            'summarySha256':sha(inner / 'summary.json'),'left':left_tip.relative_to(fx.base).as_posix(),
            'right':right_tip.relative_to(fx.base).as_posix(),
            'steps':[{'side':side,'packet':packet.name,'sha256':pin} for side,packet,pin in traces]}))
        inner_ledger=inner / 'identity-ledger-draft.json'
        scope_args=(fx.root,base_file,sha(base_file),inner_ledger,sha(inner_ledger),[(plan,sha(plan))])
        with self.assertRaisesRegex(ValueError,'linear parent packets only'):
            plan_linear_history(*scope_args)
        with mock.patch.object(ledger_genesis,'advance_edge',wraps=ledger_genesis.advance_edge) as advances:
            scoped=plan_linear_history(*scope_args,allow_bounded_merge=True)
            self.assertEqual(advances.call_count,len(traces))
        steps=scoped['lifecycleSteps']
        self.assertEqual(scoped['comparisonScope'],'VERIFIED_BOUNDED_MERGE_REPLAY')
        self.assertEqual(steps[-1]['scope'],[])
        self.assertEqual(steps[-1]['eventsSha256'],sha(inner / 'lineage-merge-events.json'))
        right_commit=json.loads(right_tip.read_bytes())['commit']
        self.assertEqual({(step['scope'][0]['side'],step['scope'][0]['tip'])
                          for step in steps[:-1]}, {('left',left_commit),('right',right_commit)})
        self.assertTrue(all(step['scope'][0]['merge']==inner_commit for step in steps[:-1]))
        self.assertEqual(scoped['qualification'],'NOT_QUALIFIED')
        self.assertIn('verified-merge-lifecycle-impact', next(row['reasons'] for row in scoped['candidates'] if row['id']==uid))
        observed=mock.Mock()
        with self.assertRaisesRegex(ValueError,'does not reach the exact pinned tip'):
            verify_side(fx.root,base,base_file,sha(base_file),json.loads(inner_ledger.read_bytes()),
                        sha(inner_ledger),[(started,sha(started / 'summary.json'))],[32],False,observe=observed)
        observed.assert_not_called()
        merge_events=inner / 'lineage-merge-events.json'
        authentic=merge_events.read_bytes()
        merge_events.write_bytes(b'[]\n')
        try:
            with self.assertRaisesRegex(ValueError,'Merge replay output differs'):
                verify_side(fx.root,base,base_file,sha(base_file),json.loads(inner_ledger.read_bytes()),
                            sha(inner_ledger),[(plan,sha(plan))],[64],True,observe=observed)
            observed.assert_not_called()
        finally:
            merge_events.write_bytes(authentic)
        fx.git('switch','-q','--detach',base['commit'])
        fx.write('tools/demo/tests/a.test.js',b'// Independent outer revision\n')
        fx.git('commit','-qam','Edit independent outer parent')
        outer_right = take('outer-right',base_file)
        outer_right_commit = fx.head()
        fx.git('switch','-q','--detach',inner_commit)
        fx.git('merge','--no-ff','-qm','Compose bounded inner merge',outer_right_commit)
        paths = (base_file,inner / 'identity-ledger-draft.json',outer_right)
        out = fx.base / 'outer-derived'
        outer_steps=[('left',plan,sha(plan)),('right',outer_right.parent,sha(outer_right.parent / 'summary.json'))]
        report = reconcile_branches(fx.root,*paths,'HEAD',out,input_pins=tuple(map(sha,paths)),
                                    branch_steps=outer_steps)
        final_row = next(r for r in json.loads((out / 'identity-ledger-draft.json').read_bytes())['records']
                         if r['id']==uid)
        self.assertEqual((final_row['path'],final_row['parents'],final_row['state']),
                         (moved,expected_parents,'active'))
        self.assertEqual(report['branchReplayWitnesses']['left'][0]['kind'],'merge')
        self.assertEqual(report['identityIssuance'],'DRAFT_NOT_ISSUED')
        options=(fx.root,out,sha(out / 'summary.json'),paths,tuple(map(sha,paths)))
        with self.assertRaisesRegex(ValueError,'both complete parent replays'):
            assess_merge_packet(*options,outer_steps[:1])
        bad_sibling=[outer_steps[0],(*outer_steps[1][:2],'0'*64)]
        with mock.patch('invalidation.lifecycle_plan',side_effect=lambda *args,**_:args[5](observed)):
            with self.assertRaisesRegex(ValueError,'Pinned artifact hash mismatch'):
                assess_merge_packet(*options,bad_sibling)
        observed.assert_not_called()
        entry=Path(__file__).with_name('invalidation.py')
        args=[str(entry),'--repo',str(fx.root),'--old',str(base_file),'--old-pin',sha(base_file),
              '--merge-packet',str(out),options[2],'--left',str(paths[1]),sha(paths[1]),
              '--right',str(paths[2]),sha(paths[2])]
        for side,packet,pin in outer_steps:
            args.extend(['--branch-step',side,str(packet),pin])
        capture=io.StringIO()
        with mock.patch.object(ledger_genesis,'advance_edge',wraps=ledger_genesis.advance_edge) as advances, \
             mock.patch.object(sys,'argv',args), redirect_stdout(capture):
            runpy.run_path(str(entry),run_name='__main__')
            self.assertEqual(advances.call_count,len(traces)+1)
        outer=json.loads(capture.getvalue())
        self.assertEqual({tuple(s['side'] for s in proof['scope']) for proof in outer['lifecycleSteps']},
                         {(),('left',),('right',),('left','left'),('left','right')})
        self.assertEqual(outer['lifecycleSteps'][-1]['summarySha256'],options[2])
        self.assertEqual(outer['historicalCoverage'],{'left':'VERIFIED_REPLAY','right':'VERIFIED_REPLAY'})
        raw_merge=json.loads((out / 'lineage-merge-events.json').read_bytes())
        self.assertEqual([event['fromBranch'] for event in outer['lifecycleSteps'][-1]['events']],
                         [event['fromBranch'] for event in raw_merge])
        self.assertEqual(outer['qualification'],'NOT_QUALIFIED')
        with self.assertRaisesRegex(ValueError,'exact scorecard tip ledger'):
            assess_merge_packet(*options,outer_steps,_tip_pin='0'*64)
        merge_card=fx.base / 'merge-scorecard'
        cmd=[sys.executable,'-B',str(Path(__file__).with_name('dex.py')),'scorecard','--repo',str(fx.root),
             '--ledger',str(out / 'identity-ledger-draft.json'),'--prior-ledger',str(base_file),'--out',str(merge_card),
             '--prior-merge-packet',str(out),options[2],'--prior-left',str(paths[1]),sha(paths[1]),
             '--prior-right',str(paths[2]),sha(paths[2])]
        for side,packet,pin in outer_steps:
            cmd.extend(['--prior-branch-step',side,str(packet),pin])
        score=subprocess.run(cmd,capture_output=True,text=True)
        self.assertEqual(score.returncode,0,score.stderr)
        merge_impact=json.loads((merge_card / 'impact.json').read_bytes())
        self.assertEqual(merge_impact['lifecycleSteps'],outer['lifecycleSteps'])
        self.assertEqual(merge_impact['historicalCoverage'],outer['historicalCoverage'])
        rows=[json.loads(line) for line in (merge_card / 'cell-scorecard.jsonl').read_bytes().splitlines()]
        cell=next(row for row in rows if row['id']==uid)
        self.assertIn('verified-merge-lifecycle-impact',cell['candidateImpactReasons'])
        self.assertTrue(all(clause['wholeClause']=='UNKNOWN' for clause in cell['clauses'].values()))
        partial_out=fx.base / 'outer-partial'
        reconcile_branches(fx.root,*paths,'HEAD',partial_out,input_pins=options[-1],branch_steps=outer_steps[:1])
        partial=assess_merge_packet(fx.root,partial_out,sha(partial_out / 'summary.json'),paths,options[-1],
                                    outer_steps[:1],allow_partial=True)
        self.assertEqual((partial['comparisonScope'],partial['historicalCoverage']),('VERIFIED_PARTIAL_MERGE_REPLAY',{'left':'VERIFIED_REPLAY','right':'LEGACY_ENDPOINT_ONLY'}))
        self.assertNotIn(('right',),{tuple(s['side'] for s in proof['scope']) for proof in partial['lifecycleSteps']})
        self.assertEqual(partial['qualification'],'NOT_QUALIFIED')
        pins=(sha(base_file),sha(out / 'identity-ledger-draft.json'))
        self.assertEqual(partial['verifiedReplayTips'],{'left':inner_commit})
        self.assertIn(moved,cohort_presence_inputs(None,partial,*pins))
        forged=dict(partial,lifecycleSteps=[dict(p,scope=[dict(p['scope'][0],tip=partial['lifecycleSteps'][-1]['parents'][1]),*p['scope'][1:]]) if p['scope'] else p for p in partial['lifecycleSteps']])
        self.assertNotEqual(partial['lifecycleSteps'][-1]['parents'][1],inner_commit)
        self.assertFalse(cohort_presence_inputs(None,forged,*pins))
        self.assertFalse(cohort_lifecycle_events(partial,*pins))
        ledger_path = out / 'identity-ledger-draft.json'
        db_path = fx.base / 'derived-registry.sqlite3'
        projection = project_registry(fx.root,'HEAD',ledger_path,sha(ledger_path),db_path)
        self.assertEqual(projection['independentlyAdmittedCells'],0)
        with closing(sqlite3.connect(db_path)) as registry:
            self.assertEqual(registry.execute('SELECT parent FROM parent_ids WHERE child=? ORDER BY parent',(uid,)).fetchall(),
                             [(p,) for p in expected_parents])
            self.assertEqual(registry.execute('SELECT authority FROM evidence').fetchall(),[('PRODUCER_DRAFT',)])
        descendant_path='tools/demo/descendant.js'
        fx.write(descendant_path,b'export const distant = 11;\n')
        fx.git('add','--',descendant_path)
        fx.git('commit','-qm','Declare a second-generation descendant')
        ledger_path=take('descendant-birth',ledger_path,derivations=[(descendant_path,uid)])
        before = build_graph(fx.root,'HEAD',json.loads(ledger_path.read_bytes()),None)
        grandchild=next(row['id'] for row in before['nodes'] if row['path']==descendant_path)
        fx.write('tools/demo/a.js',b'export const origin_lineage_changed = 42;\n')
        fx.git('commit','-qam','Revise a declared parent without editing its derived child')
        current = take('parent-revision',ledger_path)
        after = build_graph(fx.root,'HEAD',json.loads(current.read_bytes()),None)
        by_id = lambda graph: {r['id']:r for r in graph['nodes']}
        self.assertEqual(by_id(before)[uid]['oid'],by_id(after)[uid]['oid'])
        self.assertFalse(any(e['source']==uid and e['target']==a for e in after['edges']))
        plan = plan_invalidation(before,after)
        candidates = {item['id']:item['reasons'] for item in plan['candidates']}
        self.assertIn('declared-parent-lineage-changed',candidates[uid])
        self.assertIn('declared-lineage-peer',candidates[b])
        self.assertNotIn(ids['docs/README.md'],candidates)
        self.assertEqual(plan['qualification'],'NOT_QUALIFIED')
        parent_path = 'tools/demo/a.js'
        fx.git('rm','-q','--',parent_path)
        fx.git('commit','-qm','Retire a declared parent while retaining the child')
        retired_ledger = take('lineage-parent-retired',current)
        retired_graph = build_graph(fx.root,'HEAD',json.loads(retired_ledger.read_bytes()),None)
        self.assertNotIn(a,by_id(retired_graph))
        self.assertIn(a,[r['id'] for r in by_id(retired_graph)[uid]['declaredParentLineage']])
        retired_plan = plan_invalidation(after,retired_graph)
        rechecks = {r['id']:r['reasons'] for r in retired_plan['candidates']}
        self.assertIn('declared-parent-lineage-changed',rechecks[uid])
        # A real retire/restore round trip can be invisible at the endpoints.
        fx.write(parent_path,b'export const origin_lineage_changed = 42;\n')
        fx.git('add','--',parent_path)
        fx.git('commit','-qm','Restore the declared parent at its exact prior blob')
        restored = take('lineage-parent-restored',retired_ledger,restorations=[(a,parent_path)])
        restored_graph = build_graph(fx.root,'HEAD',json.loads(restored.read_bytes()),None)
        self.assertNotEqual(after['commit'],restored_graph['commit'])
        self.assertEqual(after['tree'],restored_graph['tree'])
        self.assertEqual(by_id(after)[uid],by_id(restored_graph)[uid])
        restore_events = json.loads((restored.parent / 'lineage-advance-events.json').read_bytes())
        self.assertTrue(any(e['id']==a and e['kind']=='restore' for e in restore_events))
        endpoint_only = plan_invalidation(after,restored_graph)
        self.assertEqual(endpoint_only['candidates'],[])
        self.assertEqual(endpoint_only['comparisonScope'],'ENDPOINTS_ONLY')
        self.assertEqual(endpoint_only['qualification'],'NOT_QUALIFIED')
        replay_steps=[(p.parent,sha(p.parent / 'summary.json')) for p in (retired_ledger,restored)]
        with self.assertRaisesRegex(ValueError,'does not reach the exact pinned tip'):
            plan_linear_history(fx.root,current,sha(current),restored,sha(restored),replay_steps[:1])
        event_file = restored.parent / 'lineage-advance-events.json'
        authentic = event_file.read_bytes()
        wrong = json.loads(authentic)
        wrong[0]['priorPath'] = 'tools/demo/not-the-original-parent.js'
        event_file.write_bytes(canonical(wrong))
        try:
            with self.assertRaisesRegex(ValueError,'events do not match native replay'):
                plan_linear_history(fx.root,current,sha(current),restored,sha(restored),replay_steps)
        finally:
            event_file.write_bytes(authentic)
        args=[sys.executable,'-B',str(Path(__file__).with_name('invalidation.py')),
              '--repo',str(fx.root),'--old',str(current),'--old-pin',sha(current),
              '--new',str(restored),'--new-pin',sha(restored)]
        for directory,pin in replay_steps:
            args.extend(['--step',str(directory),pin])
        native = subprocess.run(args,capture_output=True,text=True)
        self.assertEqual(native.returncode,0,native.stderr)
        history = json.loads(native.stdout)
        rechecks = {r['id']:r['reasons'] for r in history['candidates']}
        self.assertEqual(history['comparisonScope'],'VERIFIED_LINEAR_REPLAY')
        self.assertEqual(history['lifecycleEventKinds'][a],['restore','retire'])
        self.assertIn('verified-linear-lifecycle-impact',rechecks[uid])
        self.assertIn('verified-linear-lifecycle-impact',rechecks[grandchild])
        self.assertNotIn(ids['docs/README.md'],rechecks)
        self.assertEqual(history['qualification'],'NOT_QUALIFIED')
        score_out=fx.base / 'lifecycle-scorecard'
        command=[sys.executable,'-B',str(cli),'scorecard','--repo',str(fx.root),'--ledger',str(restored),
                 '--prior-ledger',str(current),'--out',str(score_out)]
        for folder,pin in replay_steps:
            command.extend(['--prior-replay-step',str(folder),pin])
        score=subprocess.run(command,capture_output=True,text=True)
        self.assertEqual(score.returncode,0,score.stderr)
        rows=[json.loads(line) for line in (score_out / 'cell-scorecard.jsonl').read_bytes().splitlines()]
        cell=next(row for row in rows if row['id']==grandchild)
        self.assertIn('verified-linear-lifecycle-impact',cell['candidateImpactReasons'])
        self.assertFalse(cell['revisionChanged'])
        self.assertTrue(all(clause['wholeClause']=='UNKNOWN' for clause in cell['clauses'].values()))
        score_impact=json.loads((score_out / 'impact.json').read_bytes())
        self.assertEqual(score_impact['comparisonScope'],'VERIFIED_LINEAR_REPLAY')
        from cohort_admission import compare_history
        from cohort_packet import change_report
        historical=json.loads(current.read_bytes())
        index={r['id']:r for r in historical['records'] if r['state']=='active'}
        dep=lambda i:{key:index[i][key] for key in ('oid','mode')}
        def scope_for(dependency):
            return dict(id=grandchild,kind='dead-file',unit='registered-file-execution-witness',
                        units=['registered-file-use'],applicability='eligible',
                        populationMethod='registered-file-execution-witness',runtimeEvidenceSha256='1'*64,
                        dependencies={descendant_path:dep(grandchild),index[dependency]['path']:dep(dependency)})
        affected,quiet=scope_for(a),scope_for(b)
        packet=dict(commit=historical['commit'],ledgerSha256=sha(current),cells=[dict(id=grandchild,path=descendant_path)])
        scopes=dict(scopes=[affected,quiet])
        history_args=(fx.root,'HEAD',current,sha(current),(restored,sha(restored)),replay_steps)
        history=compare_history(*history_args)
        self.assertEqual([e['kind'] for e in history['events'][a]],['retire','restore'])
        before_scope=canonical(scopes)
        report=change_report(fx.root,'HEAD',packet,scopes,lifecycle_history=history)
        a_use,b_use=(row['registeredFileUseApplicability'] for row in report['rows'])
        self.assertEqual(a_use['state'],'CURRENT_APPLICABILITY_REVIEW_REQUIRED')
        self.assertEqual(a_use['contract'],'POINT_IN_TIME_EXECUTION')
        self.assertEqual(a_use['originalScopeFingerprint'],hashlib.sha256(canonical(affected)).hexdigest())
        self.assertEqual(a_use['changedDependencies'],[])
        self.assertEqual([e['dependency'] for e in a_use['verifiedPresenceEvents']],[parent_path,parent_path])
        self.assertEqual(b_use['state'],'NO_BOUND_INTERRUPTION_OBSERVED')
        self.assertFalse(a_use['wholeAssessmentCarried'])
        self.assertEqual(report['assessmentsReused'],0)
        self.assertEqual(canonical(scopes),before_scope)
        with self.assertRaisesRegex(ValueError,'does not bind this cohort comparison'):
            change_report(fx.root,'HEAD',dict(packet,ledgerSha256='0'*64),scopes,lifecycle_history=history)
        with self.assertRaisesRegex(ValueError,'exact comparison target'):
            compare_history(fx.root,historical['commit'],*history_args[2:])
        no_history=change_report(fx.root,'HEAD',packet,dict(scopes=[affected]))['rows'][0]
        self.assertEqual(no_history['registeredFileUseApplicability']['state'],'HISTORY_NOT_SUPPLIED')
        stale=change_report(fx.root,json.loads(retired_ledger.read_bytes())['commit'],packet,dict(scopes=[affected]))['rows'][0]
        self.assertEqual(stale['registeredFileUseApplicability']['state'],'STALE_DEPENDENCY_BINDING')
        from invalidation import runtime_statement_continuity
        quiet_path=index[b]['path']
        exact_inputs={parent_path:dep(a),quiet_path:dep(b)}
        receipts={'cycled':({parent_path:dep(a)['oid']},[]),'untouched':({quiet_path:dep(b)['oid']},[])}
        def witness(*pins):
            return dict(runtimeWitnesses=[dict(receiptSha256=pin) for pin in pins])
        clause=dict(observations={'dependent':witness('cycled'),'alternative':witness('cycled','untouched')})
        runtime=runtime_statement_continuity(clause,receipts,exact_inputs,exact_inputs,history)
        self.assertEqual(runtime['units'],{'dependent':'CURRENT_APPLICABILITY_REVIEW_REQUIRED',
                                          'alternative':'HAS_UNCHANGED_INPUT_WITNESS'})
        self.assertEqual([event['kind'] for event in runtime['receipts']['cycled']['verifiedPresenceEvents']],
                         ['retire','restore'])
        self.assertNotIn('verifiedPresenceEvents',runtime['receipts']['untouched'])
        self.assertFalse(runtime['wholeAssessmentCarried'])
    def test_declared_lineage_recheck_does_not_claim_supporting_test_changed(self):
        target,parent=node('target','target'),node('parent','parent')
        test=dict(node('test','test',category='test-candidate'),
                  declaredParentLineage=[dict(id='parent',recordSha256='a'*64)])
        successor=dict(test,declaredParentLineage=[dict(id='parent',recordSha256='b'*64)])
        edges=[('test','target','test-reference-candidate')]
        result=plan_invalidation(graph([target,parent,test],edges),graph([target,parent,successor],edges))
        reasons={row['id']:row['reasons'] for row in result['candidates']}
        self.assertIn('declared-parent-lineage-changed',reasons['test'])
        self.assertIn('declared-lineage-peer',reasons['parent'])
        self.assertIn('supporting-evidence-impact-unverified',reasons['target'])
        self.assertNotIn('supporting-evidence-changed',reasons['target'])
        with self.assertRaisesRegex(ValueError,'Invalid declared parent lineage'):
            index(graph([target,parent,dict(test,declaredParentLineage=test['declaredParentLineage']*2)],edges))

    def test_verified_linear_replay_retains_a_cell_absent_at_both_endpoints(self):
        fx = test_dex.GenesisContract()
        self.addCleanup(fx.doCleanups)
        fx.setUp()
        initial = snapshot(fx.root)
        ids = {entry.path:str(uuid.uuid4()) for entry in initial[2]}
        old = fx.base / 'before-transient.json'
        old.write_bytes(canonical(seed(*initial,ids)))
        target='tools/demo/temporary-derived.js'
        fx.write(target,b'export const temporaryDerived = 37;\n')
        fx.git('add','--',target)
        fx.git('commit','-qm','Create short-lived derived cell')
        born=fx.base / 'transient-birth'
        advance_draft(fx.root,old,sha(old),'HEAD',born,derivations=[(target,ids['tools/demo/a.js'])])
        after_birth=born / 'identity-ledger-draft.json'
        uid=next(r['id'] for r in json.loads(after_birth.read_bytes())['records'] if r['path']==target)
        fx.git('rm','-q','--',target)
        fx.git('commit','-qm','Retire short-lived derived cell')
        retired=fx.base / 'transient-retirement'
        advance_draft(fx.root,after_birth,sha(after_birth),'HEAD',retired)
        end=retired / 'identity-ledger-draft.json'
        steps=[(p,sha(p / 'summary.json')) for p in (born,retired)]
        history=plan_linear_history(fx.root,old,sha(old),end,sha(end),steps)
        self.assertEqual(history['lifecycleEventKinds'][uid],['birth','retire'])
        self.assertEqual([s['events'] for s in history['lifecycleSteps']],
                         [[dict(id=uid,kind='birth')],[dict(id=uid,kind='retire')]])
        self.assertEqual([s['eventsSha256'] for s in history['lifecycleSteps']],
                         [sha(p / 'lineage-advance-events.json') for p in (born,retired)])
        self.assertNotIn(uid,{r['id'] for r in history['candidates']})
        self.assertEqual(history['oldTree'],history['newTree'])
        self.assertEqual((history['qualification'],history['predecessorAnalyzerEvidence']),('NOT_QUALIFIED','HISTORICAL_ANALYZER_UNVERIFIED'))

if __name__ == '__main__':
    unittest.main(verbosity=2)
