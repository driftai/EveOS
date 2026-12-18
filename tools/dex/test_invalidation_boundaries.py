from copy import deepcopy
import json
from pathlib import Path
from subprocess import CalledProcessError
import sys
import unittest
from unittest.mock import patch
from awareness import SCHEMA
from cohort_populations import DOC_POLICY, FRAGMENT_POLICY
from interconnectivity import SCHEMA as CONTEXT_SCHEMA
from flow_evidence import python_sites
from invalidation import (browser_case_name_change, markdown_applicability, markdown_consumers,
                          plan, runtime_receipt_dependencies, storage_route_delta,
                          unverified_markdown_link_evaluators)
from review_pack_measurement import StatementUnits
from runtime_python_trace import Trace
from runtime_statement_evidence import mapped
from snapshot import snapshot
class PinnedScorecardImpactTests(unittest.TestCase):
    def test_native_generation_binds_scorecard_pins_and_exact_git_census(self):
        from tempfile import TemporaryDirectory
        from cell_review import canonical, sha
        from invalidation import pinned_scorecard_impact
        from snapshot import git

        with TemporaryDirectory() as directory:
            home=Path(directory).resolve()
            repo=home/'repo'
            repo.mkdir()
            git(repo,'init','-q')
            git(repo,'config','user.name','Fixture')
            git(repo,'config','user.email','fixture@example.invalid')
            git(repo,'config','commit.gpgsign','false')
            git(repo,'config','core.autocrlf','false')
            source=repo/'fixture.py'
            stable=repo/'unchanged.py'
            stable.write_text('stable = 1\n',encoding='utf-8')

            def card(label, value):
                source.write_text(f'value = {value}\n',encoding='utf-8')
                git(repo,'add','--',source.name,stable.name)
                git(repo,'commit','-qm',label)
                commit,tree,entries=snapshot(repo)
                nodes=[dict(id=e.path,path=e.path,oid=e.oid,mode=e.mode,
                            subsystem='fixture',category='source-candidate') for e in entries]
                graph=dict(schema=SCHEMA,commit=commit,tree=tree,analyzerIdentity='a'*64,
                           nodes=nodes,edges=[],groups=[])
                context=dict(schema=CONTEXT_SCHEMA,commit=commit,tree=tree,
                             contexts=[],memberships=[],links=[])
                artifacts={'graph.json':canonical(graph),'contexts.json':canonical(context),
                           'advisory-candidates.json':canonical({'groups':[]}),
                           'cell-scorecard.jsonl':b''.join(canonical(dict(
                               id=n['id'],path=n['path'],revision=n['oid'],mode=n['mode'])) for n in nodes)}
                target=home/label
                target.mkdir()
                for name,raw in artifacts.items():
                    (target/name).write_bytes(raw)
                summary=dict(commit=commit,tree=tree,activeCells=len(nodes),advisory={'schema':'eveos.dex.advisory.v1'},
                             artifactHashes={name:sha(raw) for name,raw in artifacts.items()})
                body=canonical(summary)
                (target/'summary.json').write_bytes(body)
                return commit,target,sha(body)

            old,prior,prior_pin=card('prior',1)
            head,current,current_pin=card('current',2)
            pair=str(prior),prior_pin,str(current),current_pin
            result=pinned_scorecard_impact(repo,old,pair)
            self.assertEqual((result['oldCommit'],result['newCommit']),(old,head))
            self.assertEqual(result['sourceScorecardPins'],dict(old=prior_pin,new=current_pin))
            self.assertEqual([row['path'] for row in result['candidates']],[source.name])
            self.assertEqual(result['qualification'],'NOT_QUALIFIED')
            with self.assertRaisesRegex(ValueError,'stale for this ref'):
                pinned_scorecard_impact(repo,old,(*pair[:2], str(prior), prior_pin))
            with self.assertRaisesRegex(ValueError,'summary digest differs'):
                pinned_scorecard_impact(repo,old,(*pair[:3], '0'*64))

            graph_path=current/'graph.json'
            summary_path=current/'summary.json'
            original_graph=graph_path.read_bytes()
            original_summary=summary_path.read_bytes()
            for field,wrong,error in (
                ('oid','0'*40,'census do not match exact Git objects'),
                ('analyzerIdentity','b'*64,'analyzers differ or are unavailable'),
            ):
                with self.subTest(field=field):
                    graph=json.loads(original_graph)
                    if field=='oid':
                        graph['nodes'][0][field]=wrong
                    else:
                        graph[field]=wrong
                    graph_path.write_bytes(canonical(graph))
                    summary=json.loads(original_summary)
                    summary['artifactHashes']['graph.json']=sha(graph_path.read_bytes())
                    summary_path.write_bytes(canonical(summary))
                    with self.assertRaisesRegex(ValueError,error):
                        pinned_scorecard_impact(repo,old,(*pair[:3],sha(summary_path.read_bytes())))
            graph_path.write_bytes(original_graph)
            summary_path.write_bytes(original_summary)
            source.write_text('uncommitted = True\n',encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'requires a clean candidate checkout'):
                pinned_scorecard_impact(repo,old,pair)


class ReviewedDependencyComparisonTests(unittest.TestCase):
    def test_separate_reviews_merge_only_disjoint_current_scopes(self):
        from advisory_health import independent_scopes
        def bundle(key,scope,criticality='unreviewed'):
            result=dict(witness=key,coverage='INCOMPLETE',disqualifying={'unit':'broken-required-contract'} if key=='second' else {})
            holds=['EVIDENCE_INCOMPLETE']+(['DISQUALIFYING_FINDING'] if result['disqualifying'] else [])+['CLAUSE_DENOMINATOR_UNVERIFIED']
            row=dict(id='cell',criticality=criticality,clauses={scope:result},holds=holds)
            return {'cell':row},{('cell',scope)},{'cell'},{'reviewSha256':key}
        pick='advisory_health.verified_independent_scope'
        def load(left,right):
            with patch(pick,side_effect=[left,right]):
                return independent_scopes(None,[],{},'head',object(),None,additional=[object()])
        first=bundle('first','test-vitality')
        rows,summary=load(first,bundle('second','contract-divergence'))
        self.assertEqual({k:v['witness'] for k,v in rows['cell']['clauses'].items()},{'test-vitality':'first','contract-divergence':'second'})
        reversed_rows,_=load(bundle('second','contract-divergence'),bundle('first','test-vitality'))
        self.assertEqual(rows['cell']['holds'],reversed_rows['cell']['holds'])
        self.assertIn('DISQUALIFYING_FINDING',rows['cell']['holds'])
        self.assertEqual(summary['admissionAuthority'],'NOT_GRANTED')
        with self.assertRaisesRegex(ValueError,'Overlapping independent review scopes'):
            load(bundle('first','test-vitality'),bundle('second','test-vitality'))
        with self.assertRaisesRegex(ValueError,'Inconsistent independent criticality'):
            load(bundle('first','test-vitality','critical'),bundle('second','contract-divergence','normal'))

    def test_current_storage_data_scope_binds_ancillary_callers(self):
        from cell_review_policy import ROUTE_DATA_PATH, ROUTE_DATA_EXCLUSION, ROUTE_DATA_PINS
        from cell_review_policy import excludes_executable_scope, registered_route_premises, _ROUTE_DATA_PIN_SETS
        from invalidation import registered_route_continuity
        repo=Path(__file__).resolve().parents[2]
        _,_,entries=snapshot(repo)
        tip={row.path:dict(mode=row.mode,oid=row.oid) for row in entries}
        pins=next(value for value in reversed(_ROUTE_DATA_PIN_SETS) if value[ROUTE_DATA_PATH]=='162f8288a3e0d2622db83848e49f24167f6df675')
        exact={path:dict(mode='100644',oid=oid) for path,oid in pins.items()}
        current=set(registered_route_premises(exact))
        extra={'tools/fixtures/run.py','tools/fixtures/catalog.json','tools/qualification/eveos_affected_selection.py','tools/fixtures/fixture_catalog_reader.py'}
        self.assertEqual(current,set(ROUTE_DATA_PINS)|extra)
        self.assertTrue(excludes_executable_scope(ROUTE_DATA_PATH,'100644',ROUTE_DATA_EXCLUSION,exact))
        if tip.get(ROUTE_DATA_PATH)==exact[ROUTE_DATA_PATH] and not any(all(tip.get(k)==dict(mode='100644',oid=v) for k,v in item.items()) for item in _ROUTE_DATA_PIN_SETS):
            self.assertFalse(excludes_executable_scope(ROUTE_DATA_PATH,'100644',ROUTE_DATA_EXCLUSION,tip))
        prior=dict(exact,**{'tools/dex/cell_review_policy.py':tip['tools/dex/cell_review_policy.py']})
        for path in sorted(current):
            changed=dict(prior,**{path:dict(mode='100644',oid='0'*40)})
            old=dict(prior,**{path:dict(mode='100644',oid=ROUTE_DATA_PINS.get(path,'0'*40))})
            self.assertFalse(excludes_executable_scope(ROUTE_DATA_PATH,'100644',ROUTE_DATA_EXCLUSION,old))
            self.assertIn(path,registered_route_continuity(ROUTE_DATA_PATH,prior,changed)['changedPremises'])
            self.assertFalse(excludes_executable_scope(ROUTE_DATA_PATH,'100644',ROUTE_DATA_EXCLUSION,changed))
            self.assertFalse(excludes_executable_scope(ROUTE_DATA_PATH,'100644',ROUTE_DATA_EXCLUSION,{k:v for k,v in prior.items() if k!=path}))
        self.assertFalse(excludes_executable_scope('other.json','100644',ROUTE_DATA_EXCLUSION,exact))

    def test_exact_adverse_dependency_enters_ordinary_committed_candidates(self):
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from advisory_query import compare
        from index_admission import preview_index
        from awareness import build_graph
        from ledger import seed
        from uuid import uuid5, NAMESPACE_URL
        from snapshot import git

        with TemporaryDirectory() as directory:
            repo=Path(directory).resolve()
            git(repo,'init','-q')
            git(repo,'config','user.name','Fixture')
            git(repo,'config','user.email','fixture@example.invalid')
            git(repo,'config','core.autocrlf','false')
            for name in ('consumer','bound','separate'):
                (repo/(name+'.py')).write_bytes(f'{name}=1\n'.encode())

            def view(label, prior=False):
                git(repo,'add','.')
                git(repo,'commit','-qm',label)
                commit,tree,entries=snapshot(repo)
                rows={e.path[:-3]:dict(id=e.path[:-3],path=e.path,revision=e.oid,mode=e.mode,
                                     subsystem='fixture',advisory={},clauses={}) for e in entries}
                if prior:
                    dep=rows['bound']
                    rows['consumer']['clauses']['contract-divergence']={'independentScope':{'adverseReview':dict(
                        subjects=['one-exact-failure'],dependencies={'bound.py':dict(mode=dep['mode'],oid=dep['revision'])},
                        absentPaths=[],reviewCommit=commit)}}
                ids={e.path:str(uuid5(NAMESPACE_URL,e.path)) for e in entries}
                graph=build_graph(repo,commit,seed(commit,tree,entries,ids),None)
                rows={ids[row['path']]:dict(row,id=ids[row['path']]) for row in rows.values()}
                return SimpleNamespace(commit=commit,rows=rows,context_view=dict(schema=CONTEXT_SCHEMA,contexts=[],memberships=[],links=[]),candidates={'groups':[]},summary={},
                                       graph=graph,scorecard_sha256='0'*64,result=lambda **fields:fields)

            origin=view('Exact prior scope',prior=True)
            target_id=str(uuid5(NAMESPACE_URL,'consumer.py'))
            # A true index-only edit is visible before the real committed comparison.
            (repo/'separate.py').write_bytes(b'separate=2\n')
            git(repo,'add','separate.py')
            staged=preview_index(repo,origin,origin.commit,origin.graph['tree'])
            self.assertNotIn(target_id,{r['id'] for r in staged['affectedCandidates']})
            (repo/'bound.py').write_bytes(b'bound=2\n')
            git(repo,'add','bound.py')
            (repo/'bound.py').write_bytes(b'bound=1\n')
            staged=preview_index(repo,origin,origin.commit,origin.graph['tree'])
            self.assertEqual({r['id']:r for r in staged['affectedCandidates']}[target_id]['reasons'],
                             ['historical-independent-review-input:contract-divergence'])
            self.assertEqual(staged['qualification'],'NOT_QUALIFIED')
            (repo/'separate.py').write_bytes(b'separate=2\n')
            unrelated=compare(repo,origin,view('Unrelated edit'))
            self.assertNotIn(target_id,{r['id'] for r in unrelated['candidateImpacts']})
            (repo/'bound.py').write_bytes(b'bound=2\n')
            current=compare(repo,origin,view('Bound dependency edit'))
            self.assertEqual(current['independentAdverseContinuity']['reassessmentCandidates'],[target_id])
            target={r['id']:r for r in current['candidateImpacts']}[target_id]
            self.assertEqual(target['reasons'],['historical-independent-review-input:contract-divergence'])
            self.assertEqual(current['semanticReuseApproved'],0)
            self.assertFalse(current['independentAdverseContinuity']['reviewCarried'])


class CompoundAttributionTests(unittest.TestCase):
    @unittest.skipUnless(sys.version_info[:2] >= (3, 11), 'Requires exact CPython opcode positions')
    def test_single_shared_event_only_supports_try_and_direct_first_child(self):
        children = [
            ('if not flag:\n            skipped()', 'If'),
            ('value=callback()', 'Assign'),
            ('callback()', 'Expr'),
            ('raw=callback()', 'Assign'),
        ]
        for body, kind in children:
            with self.subTest(body=body):
                raw = ('def run(flag, callback):\n'
                       '    try:\n'
                       f'        {body}\n'
                       '    except ValueError:\n'
                       '        skipped()\n'
                       '    finally:\n'
                       '        pass\n'
                       'def other(callback):\n'
                       '    callback()\n').encode()
                path = Path.cwd()/'dex-compound-owned.py'
                trace = Trace([('compound',path,raw)])
                measure = StatementUnits._report('python',python_sites(raw,include_units=True))

                def execute():
                    scope = {}
                    exec(compile(raw,str(path),'exec',dont_inherit=True),scope)
                    self.assertFalse(mapped(measure,[list(row) for row in trace.events['compound']]))
                    scope['run'](True,lambda: 7)

                trace.run(execute)
                events = [list(row) for row in trace.events['compound']]
                observations = mapped(measure,events)
                by_key = {f"statement-{row['ordinal']}":(row['line'],row['kind']) for row in measure['units']}
                pair = {key for key,unit in by_key.items() if unit in {(2,'Try'),(3,kind)}}
                self.assertEqual(len(pair),2)
                self.assertEqual(set(observations),pair)
                self.assertEqual(len({tuple(observations[key]) for key in pair}),1)
                selected = observations[next(iter(pair))]
                self.assertEqual(set(mapped(measure,[selected])),pair)

    @unittest.skipUnless(sys.version_info[:2] >= (3, 11), 'Requires exact CPython opcode positions')
    def test_nested_try_entry_does_not_credit_skipped_paths(self):
        raw = b"""def run(flag, callback):
    try:
        try:
            if not flag:
                callback()
        except ValueError:
            callback()
        finally:
            pass
    finally:
        pass
"""
        path = Path.cwd()/'dex-nested-compound-owned.py'
        trace = Trace([('compound',path,raw)])
        measure = StatementUnits._report('python',python_sites(raw,include_units=True))

        def execute():
            scope = {}
            exec(compile(raw,str(path),'exec',dont_inherit=True),scope)
            def skipped():
                self.fail('Skipped paths must not execute')
            scope['run'](True,skipped)

        trace.run(execute)
        observations = mapped(measure,[list(row) for row in trace.events['compound']])
        entry = {f"statement-{row['ordinal']}" for row in measure['units']
                 if (row['line'],row['kind']) in {(2,'Try'),(3,'Try'),(4,'If')}}
        self.assertEqual(len(entry),3)
        self.assertEqual(set(observations),entry)
        self.assertEqual(len({tuple(event) for event in observations.values()}),1)
        self.assertEqual(set(mapped(measure,[next(iter(observations.values()))])),entry)

    @unittest.skipUnless(sys.version_info[:2] >= (3, 11), 'Requires exact CPython opcode positions')
    def test_entry_chain_does_not_descend_into_unselected_if_body(self):
        raw = b"""def run(flag):
    try:
        if flag:
            try:
                value = 10
            finally:
                value = 20
        else:
            value = 30
    finally:
        value += 1
    return value
"""
        path = Path.cwd()/'dex-conditional-compound-owned.py'
        trace = Trace([('compound',path,raw)])

        def execute():
            scope = {}
            exec(compile(raw,str(path),'exec',dont_inherit=True),scope)
            self.assertEqual(scope['run'](False),31)

        trace.run(execute)
        measure = StatementUnits._report('python',python_sites(raw,include_units=True))
        observations = mapped(measure,[list(row) for row in trace.events['compound']])
        by_line = {row['line']:f"statement-{row['ordinal']}" for row in measure['units']}
        self.assertTrue({by_line[line] for line in (2,3,9,11,12)} <= observations.keys())
        self.assertFalse({by_line[line] for line in (4,5,7)} & observations.keys())
        self.assertEqual(observations[by_line[2]],observations[by_line[3]])


class InvalidationRefusalTests(unittest.TestCase):
    def test_invalid_graph_inputs_refuse_and_analyzer_drift_only_marks_candidates(self):
        nodes = [dict(id='left',path='a.py',subsystem='fixture'),dict(id='right',path='b.py',subsystem='fixture')]
        base = dict(schema=SCHEMA,tree='old',analyzerIdentity='original',nodes=nodes,edges=[],groups=[])
        for edit, message in (
            (lambda graph: graph.update(schema='foreign'), 'Unsupported graph schema'),
            (lambda graph: graph['nodes'][1].update(path='a.py'), 'Duplicate graph'),
            (lambda graph: graph['groups'].append(dict(kind='roles',key='g',ids=['foreign'])), 'Invalid group'),
        ):
            changed=deepcopy(base)
            edit(changed)
            with self.assertRaisesRegex(ValueError,message):
                plan(base,changed)
        unchanged = plan(base,{**base,'tree':'new'})
        self.assertEqual(unchanged['candidates'],[])
        drift = plan(base,{**base,'tree':'new','analyzerIdentity':'different'})
        self.assertEqual(drift['changedIds'],['left','right'])
        self.assertEqual({row['state'] for row in drift['candidates']},{'reassessment-candidate'})
        self.assertEqual((drift['qualification'],drift['completeness']),('NOT_QUALIFIED','UNPROVEN'))


    def test_graph_producer_identity_is_not_the_comparator_revision(self):
        from awareness import GRAPH_ANALYZERS, build_graph
        from ledger import seed, transition
        from test_dex import GenesisContract
        from uuid import uuid5, NAMESPACE_URL

        fx=GenesisContract()
        self.addCleanup(fx.doCleanups)
        fx.setUp()
        directory='tools/dex/'
        files={directory+name for name in (*GRAPH_ANALYZERS,'invalidation.py')}
        for path in files:
            fx.write(path,('# Evidence input '+path+'\n').encode())
        fx.write('left.py',b'left = 1\n')
        fx.write('right.py',b'right = 2\n')
        fx.git('add','.')
        fx.git('commit','-qm','Bound producer and separate consumer')
        head,tree,entries=snapshot(fx.root,'HEAD')
        draft=seed(head,tree,entries,{item.path:str(uuid5(NAMESPACE_URL,item.path)) for item in entries})

        def advance(previous,path):
            fx.write(path,('# Changed '+path+'\n').encode())
            fx.git('commit','-qam','One cell revision')
            current,tree,entries=snapshot(fx.root,'HEAD')
            return transition(previous,current,tree,entries)[0]

        with patch('awareness.__file__',str(fx.root/directory/'awareness.py')):
            first=build_graph(fx.root,head,draft,None)
            next_draft=advance(draft,directory+'invalidation.py')
            next_graph=build_graph(fx.root,'HEAD',next_draft,None)
            self.assertEqual(first['analyzerIdentity'],next_graph['analyzerIdentity'])
            change=plan(first,next_graph)
            self.assertEqual([r['path'] for r in change['candidates']],[directory+'invalidation.py'])
            latest=advance(next_draft,directory+'ledger.py')
            latest_graph=build_graph(fx.root,'HEAD',latest,None)
            self.assertNotEqual(next_graph['analyzerIdentity'],latest_graph['analyzerIdentity'])
            change=plan(next_graph,latest_graph)
            self.assertEqual(len(change['changedIds']),len(latest_graph['nodes']))
            self.assertEqual((change['qualification'],change['completeness']),('NOT_QUALIFIED','UNPROVEN'))

    def test_ambiguous_route_and_receipt_identity_are_not_reused(self):
        route=dict(lane='browser',route='/module.js',path='module.js',object='a'*40)
        with self.assertRaisesRegex(ValueError,'Ambiguous storage route bindings'):
            storage_route_delta({'a':route},{'a':route,'b':{**route,'path':'other.js'}})
        browser=dict(lane='browser',case='duplicate',probe='probe.js')
        with self.assertRaisesRegex(ValueError,'Ambiguous browser case registrations'):
            browser_case_name_change({'a':browser,'b':browser},{'browser':['duplicate']})
        self.assertEqual(runtime_receipt_dependencies([('0'*64,b'not a matching receipt')],{}),{})


    def test_registered_qualification_prefix_growth_invalidates_only_affected_witness(self):
        from cell_review import canonical, sha
        from cohort_packet import change_report
        from qualification_evidence import CATALOG, catalog, registered_dependencies
        from runtime_statement_evidence import COLLECTOR
        from test_dex import GenesisContract

        fx=GenesisContract()
        self.addCleanup(fx.doCleanups)
        fx.setUp()
        root=Path(__file__).resolve().parents[2]
        fixtures=json.loads((root/CATALOG).read_bytes())
        policy=fixtures['fixtures']['reader-recovery']
        subject=policy['sources'][0]
        fx.write(CATALOG,canonical(fixtures))
        fx.write(COLLECTOR,b'pass\n')
        for path in registered_dependencies(policy,{})-{CATALOG}:
            fx.write(path,b'pass\n')
        fx.git('add','.')
        fx.git('commit','-qm','Pinned native qualification membership')
        base,_,entries=snapshot(fx.root)
        exact={row.path:dict(mode=row.mode,oid=row.oid) for row in entries}
        self.assertEqual(catalog(fx.root,base)['reader-recovery'],policy)
        paths=registered_dependencies(policy,exact)|{COLLECTOR}
        execution=[canonical(dict(fixture=fixture,dependencies={path:exact[path]['oid'] for path in inputs}))
                   for fixture,inputs in [('qualification:reader-recovery',paths),('storage-browser',{subject})]]
        receipts=[(sha(raw),raw) for raw in execution]
        observations={key:dict(runtimeWitnesses=[dict(receiptSha256=pin)])
                      for key,(pin,_) in zip(('affected','control'),receipts)}
        packet=dict(commit=base,cells=[dict(id='subject',path=subject,clauses={'dead-code':dict(observations=observations)})])
        scope=dict(scopes=[dict(id='subject',kind='dead-code',applicability='eligible',dependencies={subject:exact[subject]})])

        def extend_tree(path):
            fx.write(path,b'pass\n')
            fx.git('add',path)
            fx.git('commit','-qm','Add one possible member')
            report=change_report(fx.root,'HEAD',packet,scope,execution=receipts)
            self.assertEqual(report['assessmentsReused'],0)
            return report['rows'][0]['runtimeWitnessContinuity']

        unchanged=extend_tree('unrelated.py')
        self.assertEqual(unchanged['units']['affected'],'HAS_UNCHANGED_INPUT_WITNESS')
        new_member=policy['dependencyPrefix']+'new_fixture_input.py'
        changed=extend_tree(new_member)
        self.assertEqual(changed['units'],dict(affected='RECHECK_REQUIRED',control='HAS_UNCHANGED_INPUT_WITNESS'))
        self.assertEqual(changed['receipts'][receipts[0][0]],dict(state='RECHECK_REQUIRED',changedInputs=[],
                                                                addedRegisteredInputs=[new_member]))
        self.assertFalse(changed['wholeAssessmentCarried'])
        former=policy['sources'][1]
        fx.git('mv',former,'moved-outside-prefix.py')
        fx.git('commit','-qm','Move one exact input outside its registration')
        after={row.path:row.oid for row in snapshot(fx.root,'HEAD')[2]}
        self.assertEqual(after['moved-outside-prefix.py'],exact[former]['oid'])
        report=change_report(fx.root,'HEAD',packet,scope,execution=receipts)
        continuity=report['rows'][0]['runtimeWitnessContinuity']
        self.assertEqual(continuity['units'],dict(affected='RECHECK_REQUIRED',control='HAS_UNCHANGED_INPUT_WITNESS'))
        self.assertEqual(continuity['receipts'][receipts[0][0]]['changedInputs'],[former])
        self.assertEqual(report['assessmentsReused'],0)

    def test_unavailable_exact_boolean_evaluator_only_holds_affected_unit(self):
        from cohort_packet import change_report
        from cohort_populations import POLICY
        from test_dex import GenesisContract

        fixture=GenesisContract()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        path='tools/dispatch.py'
        body=("def decide(flag, alternate):\n"
              "    if type(flag) is not bool or type(alternate) is not bool: raise TypeError\n"
              "    def _one(value): return not value\n"
              "    def _two(value): return SECOND\n"
              "    return _two(flag) if alternate else _one(flag)\n")
        fixture.write(POLICY,Path(POLICY).read_bytes())
        fixture.write(path,body.replace('SECOND','not value').encode())
        fixture.git('add','tools')
        fixture.git('commit','-qm','Exact Boolean producer evidence base')
        base,_,entries=snapshot(fixture.root)
        objects={e.path:dict(mode=e.mode,oid=e.oid) for e in entries}
        clause=dict(subjects={'same-role':dict(path=path,closedBooleanPair=['decide','_one','_two'])})
        packet=dict(commit=base,cells=[dict(id='boolean',path=path,clauses={'dup-code':clause})])
        control='docs/README.md'
        scope=dict(scopes=[dict(id='boolean',kind='dup-code',applicability='eligible',
                                dependencies={p:objects[p] for p in (path,POLICY)}),
                           dict(id='stable',kind='documentation-vitality',applicability='eligible',
                                dependencies={control:objects[control]})])
        fixture.write(path,body.replace('SECOND','value').encode())
        fixture.git('commit','-qam','Change only a private alternative')
        good=change_report(fixture.root,'HEAD',packet,scope)
        self.assertEqual(good['rows'][0]['closedBooleanContinuity'][0]['observation']['result'],'PASS')
        with patch('cohort_populations.__file__',str(fixture.root/POLICY)):
            fixture.write(POLICY,b'# Different unstaged evaluator implementation\n')
            held=change_report(fixture.root,'HEAD',packet,scope)
        proof=held['rows'][0]['closedBooleanContinuity'][0]
        self.assertEqual(proof['state'],'RECHECK_REQUIRED')
        self.assertNotIn('observation',proof)
        self.assertFalse(proof['wholeAssessmentCarried'])
        self.assertEqual(held['rows'][1],good['rows'][1])
        self.assertEqual(held['assessmentsReused'],0)
        with patch('cohort_populations.__file__',str(fixture.root/'not-materialized'/POLICY)):
            absent=change_report(fixture.root,'HEAD',packet,scope)
        self.assertEqual(absent,held)
        with patch('cohort_populations.require_evaluator',side_effect=ValueError('invalid evidence')):
            with self.assertRaisesRegex(ValueError,'invalid evidence'):
                change_report(fixture.root,'HEAD',packet,scope)
        with patch('cohort_populations.require_evaluator',side_effect=CalledProcessError(128,['git','cat-file'])):
            with self.assertRaises(CalledProcessError):
                change_report(fixture.root,'HEAD',packet,scope)

    def test_literal_scope_and_changed_evaluator_refuse_on_exact_git(self):
        from test_dex import GenesisContract

        fixture=GenesisContract()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.write(DOC_POLICY,b'# Not the reviewed evaluator\n')
        fixture.write(FRAGMENT_POLICY,Path(FRAGMENT_POLICY).read_bytes())
        fixture.write('docs/ordinary.md',b'# Ordinary\n')
        fixture.write('docs/generated.md',b'---\ntitle: Risk\n---\n# Generated\n')
        fixture.write('docs/reference.txt',b'# Not Markdown\n')
        fixture.git('add','docs','tools')
        fixture.git('commit','-qm','Bound Markdown and evaluator refusals')
        commit,_,entries=snapshot(fixture.root)
        objects={row.path:dict(mode=row.mode,oid=row.oid) for row in entries}
        self.assertEqual(unverified_markdown_link_evaluators(fixture.root,objects,objects),[DOC_POLICY])
        answers={path:markdown_applicability(fixture.root,commit,commit,path,objects,objects)
                 for path in ('docs/ordinary.md','docs/generated.md','docs/reference.txt')}
        self.assertEqual(answers['docs/ordinary.md']['state'],'UNCHANGED_EXCLUSION_PREMISES')
        self.assertEqual(answers['docs/generated.md']['reason'],'Markdown may contain generated or executable inputs.')
        self.assertEqual(answers['docs/reference.txt']['reason'],'Artifact is outside the bounded Markdown review method.')
        with patch('invalidation.git',side_effect=CalledProcessError(128,['git','grep'])):
            with self.assertRaises(CalledProcessError):
                markdown_consumers(fixture.root,commit,'docs/ordinary.md',objects)
