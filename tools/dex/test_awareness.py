"""DEX-3 focused tests; use only synthetic Git fixtures."""
import json
import tempfile
from pathlib import Path
import subprocess
import unittest
from cohort_packet import change_report
from invalidation import browser_case_name_change
import uuid
from relationships import connected_browser_roles, inspect, literal_browser_roles, resolve
from awareness import build_graph, summarize, SCHEMA
from invalidation import plan,index
from snapshot import snapshot
from ledger import seed


def node(i,path,oid='a',category='source-candidate'):
    return dict(id=i,path=path,oid=oid,mode='100644',category=category,subsystem='fixture',coverage='candidate-analysis',flags=[])


def graph(nodes,edges=(),groups=()):
    return dict(schema=SCHEMA,tree='fixture',nodes=nodes,edges=[dict(source=a,target=b,kind=c) for a,b,c in edges],groups=list(groups))


class AwarenessTests(unittest.TestCase):
    def test_js_module(self):
        edges,names,flags=inspect('src/a.js','import {b} from "./b";\nexport function queueAdvance() {}',{'src/a.js','src/b.js'},'source-candidate')
        self.assertIn(('src/b.js','js-module-candidate'),edges);self.assertIn('queueadvance',names)
        self.assertIn('javascript-lexical-only',flags)
    def test_computed_module_references_are_unknown(self):
        files = {'src/a.js','src/b.js'}
        candidate = 'import("./b.js"); require("./b.js" + suffix); import(name);'
        edges, _, flags = inspect('src/a.js', candidate, files, 'source-candidate')
        self.assertIn(('src/b.js','js-module-candidate'), edges)
        self.assertIn('computed-module-reference-candidate', flags)
        computed, _, _ = inspect('src/a.js', 'require("./b.js" + suffix);', files, 'source-candidate')
        self.assertNotIn(('src/b.js','js-module-candidate'),computed)
        self.assertNotIn('computed-module-reference-candidate',
                         inspect('src/a.js', 'import("./b.js", options)', files, 'source-candidate')[2])
        _, _, py_flags = inspect('src/app.py', 'importlib.import_module(name)', set(), 'source-candidate')
        self.assertIn('dynamic-module-reference-candidate', py_flags)

    def test_typed_literal_roles_qualify_only_candidate_relationships(self):
        script = """
        document.addEventListener("eve:test", handler);
        window.dispatchEvent(new CustomEvent('eve:ready', {detail: payload}));
        localStorage.getItem("state");
        window.localStorage.setItem(key, value);
        """
        roles,flags=literal_browser_roles('src/test.js',script)
        self.assertEqual(roles,{('event','read','eve:test'),('event','write','eve:ready'),
                                ('browser-storage','read','state')})
        self.assertIn('computed-browser-storage-reference-candidate',flags)
        edges,unknown=connected_browser_roles({
            ('browser-storage','hash'):{'read':{'browser','same'}, 'write':{'writer','same'}},
            ('event','other'):{'read':{'consumer'}, 'write':{'producer'}},
        })
        self.assertIn(('browser','writer','shared-browser-storage-candidate'),edges)
        self.assertIn(('consumer','producer','script-event-candidate'),edges)
        self.assertNotIn(('same','same','shared-browser-storage-candidate'),edges)
        self.assertFalse(unknown)

    def test_classic_global_function_roles_and_ambiguity(self):
        definitions,flags=literal_browser_roles('src/load.js','window.Admit = async function () {};')
        calls,_=literal_browser_roles('src/io.js','await window.Admit(); globalThis.Admit?.();')
        self.assertIn(('global-function','write','Admit'),definitions)
        self.assertIn(('global-function','read','Admit'),calls)
        self.assertIn('global-function-lexical-candidate',flags)
        registry={('global-function','Admit'):{'read':{'io','mirror'},'write':{'load'}}}
        edges,unknown=connected_browser_roles(registry)
        self.assertEqual(edges,{('io','load','global-function-call-candidate'),('mirror','load','global-function-call-candidate')})
        self.assertFalse(unknown)
        registry[('global-function','Admit')]['write'].add('other')
        edges,unknown=connected_browser_roles(registry)
        self.assertFalse(edges);self.assertEqual(unknown,{'io','mirror','load','other'})

    def test_large_role_fanout_remains_unknown(self):
        users={str(index) for index in range(300)}
        edges,unknown=connected_browser_roles({('event','hash'):{'read':users, 'write':{'producer'}}})
        self.assertFalse(edges)
        self.assertEqual(unknown,users|{'producer'})

    def test_python_relative(self):
        edges,names,_=inspect('src/a.py','from . import b\ndef advance_queue(): pass',{'src/a.py','src/b.py'},'source-candidate')
        self.assertIn(('src/b.py','python-import-candidate'),edges);self.assertIn('advancequeue',names)
    def test_escape(self):
        self.assertEqual(resolve({'secret.js'},'a.js','../secret.js'),[])
        self.assertEqual(resolve({'secret.js'},'a.js','https://host/secret.js'),[])
    def test_ambiguous(self):
        _,_,flags=inspect('src/a.js','require("./b")',{'src/a.js','src/b.js','src/b.json'},'source-candidate')
        self.assertIn('ambiguous-reference',flags)
    def test_docs(self):
        edges,_,_=inspect('docs/a.md','[help](../src/a.js#x)',{'docs/a.md','src/a.js'},'documentation')
        self.assertIn(('src/a.js','documentation-reference-candidate'),edges)
    def test_no_change(self):
        g=graph([node('a','a')]);self.assertEqual(plan(g,g)['candidates'],[])
    def test_transitive_cycle(self):
        a,b,c=[node(i,i) for i in 'abc'];edges=[('b','a','import'),('c','b','import'),('a','c','import')]
        result=plan(graph([a,b,c],edges),graph([dict(a,oid='b'),b,c],edges))
        self.assertEqual({x['id'] for x in result['candidates']},set('abc'))
    def test_new_overlap(self):
        a,b=node('a','a'),node('b','b');g=dict(kind='name-overlap-candidate',key='x',ids=['a','b'])
        r=plan(graph([a]),graph([a,b],groups=[g]));self.assertEqual({x['id'] for x in r['candidates']},set('ab'))
    def test_retirement(self):
        a,b=node('a','a'),node('b','b');r=plan(graph([a,b],[('b','a','import')]),graph([b]))
        self.assertEqual({x['id']:x['state'] for x in r['candidates']},{'a':'retired','b':'reassessment-candidate'})
    def test_test_evidence(self):
        a,t=node('a','a'),node('t','t',category='test-candidate');edges=[('t','a','python-import-candidate')]
        r=plan(graph([a,t],edges),graph([a,dict(t,oid='b')],edges));self.assertIn('supporting-evidence-changed',next(x for x in r['candidates'] if x['id']=='a')['reasons'])
    def test_transitive_test_touch_does_not_claim_referenced_evidence_changed(self):
        target,helper=node('target','target'),node('helper','helper')
        test=node('test','test',category='test-candidate')
        edges=[('test','helper','python-import-candidate'),('test','target','test-reference-candidate')]
        result=plan(graph([target,helper,test],edges),graph([target,dict(helper,oid='b'),test],edges))
        reasons={row['id']:row['reasons'] for row in result['candidates']}
        self.assertIn('supporting-evidence-impact-unverified',reasons['target'])
        self.assertNotIn('supporting-evidence-changed',reasons['target'])
        self.assertEqual(result['qualification'],'NOT_QUALIFIED')

    def test_invalid_graph(self):
        with self.assertRaises(ValueError):index(graph([node('a','a')],[('a','b','import')]))
    def test_snapshot_isolation(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            def git(*args):return subprocess.check_output(['git','-C',d,*args],stderr=subprocess.DEVNULL)
            git('init');git('config','user.name','Fixture');git('config','user.email','fixture@example.invalid')
            hooks=root/'.git'/'fixture-hooks';hooks.mkdir();git('config','core.hooksPath',str(hooks));git('config','core.autocrlf','false')
            for name,content in {'a.js':'import "./b.js";','b.js':'export function queueAdvance() {}','server.key':'private fixture','large.js':'x'*(512*1024+1)}.items(): (root/name).write_text(content)
            git('add','.');git('commit','-m','fixture');commit,tree,entries=snapshot(root)
            self.assertEqual(snapshot(root,with_parents=True),(commit,tree,entries,[]))
            self.assertEqual(snapshot(root,'HEAD^{commit}',with_parents=True),(commit,tree,entries,[]))
            with self.assertRaises(subprocess.CalledProcessError):
                snapshot(root,'HEAD..HEAD',with_parents=True)
            ids={e.path:str(uuid.uuid4()) for e in entries};draft=seed(commit,tree,entries,ids)
            profiles=[dict(id=ids[e.path],path=e.path,category='source-candidate',subsystem='fixture') for e in entries]
            (root/'a.js').write_text('modified worktree');(root/'untracked.js').write_text('untracked')
            g=build_graph(root,'HEAD',draft,profiles);self.assertEqual(g,build_graph(root,'HEAD',draft,profiles))
            self.assertEqual(len(g['nodes']),4);self.assertEqual(summarize(g)['relationshipCandidates'],2)
            self.assertEqual({n['path']:n['coverage'] for n in g['nodes']}['server.key'],'sensitive-name-metadata-only')
            self.assertEqual({n['path']:n['coverage'] for n in g['nodes']}['large.js'],'size-budget-metadata-only')
            self.assertNotIn('private fixture',str(g))
            derived = build_graph(root,'HEAD',draft,None)
            self.assertEqual({n['id'] for n in derived['nodes']},set(ids.values()))
            wrong = dict(draft, records=[dict(r,oid='0'*40) if r['path']=='a.js' else r for r in draft['records']])
            with self.assertRaisesRegex(ValueError,'Ledger object mismatch'):
                build_graph(root,'HEAD',wrong,None)



class RuntimeInputContinuityTests(unittest.TestCase):

    def test_runtime_coverage_rechecks_new_registered_suite_inputs_only(self):
        from cell_review import canonical, sha
        from runtime_statement_evidence import COLLECTOR, PYTHON, fixture_files
        from test_dex import GenesisContract

        fx=GenesisContract()
        self.addCleanup(fx.doCleanups)
        fx.setUp()
        subject='subject.py'
        for name in (subject,COLLECTOR,PYTHON,'tools/fixtures/test_catalog.py'):
            fx.write(name,b'pass\n')
        fx.git('add',subject,'tools')
        fx.git('commit','-qm','Register two Python fixture closures')
        base,_,entries=snapshot(fx.root)
        objects={e.path:dict(mode=e.mode,oid=e.oid) for e in entries}
        def receipt(fixture):
            paths=fixture_files(fixture,objects)|{subject} if fixture!='storage-browser' else {subject}
            raw=canonical(dict(fixture=fixture,dependencies={p:objects[p]['oid'] for p in paths}))
            return sha(raw),raw
        execution=[receipt(fixture) for fixture in ('dex-native','fixture-catalog','storage-browser')]
        observations={f'statement-{i}':dict(runtimeWitnesses=[dict(receiptSha256=pin)])
                      for i,(pin,_) in enumerate(execution,1)}
        cell=dict(id='cell',path=subject,clauses={'dead-code':dict(observations=observations)})
        scope=dict(scopes=[dict(id='cell',kind='dead-code',applicability='eligible',
                                dependencies={subject:objects[subject]})])
        def compare(path):
            fx.write(path,b'pass\n')
            fx.git('add',path)
            fx.git('commit','-qm','Add an unfamiliar path')
            result=change_report(fx.root,'HEAD',dict(commit=base,cells=[cell]),scope,execution=execution)
            self.assertEqual(result['assessmentsReused'],0)
            return result['rows'][0]['runtimeWitnessContinuity']
        stable=compare('tools/dex/guide.md')
        self.assertEqual(set(stable['units'].values()),{'HAS_UNCHANGED_INPUT_WITNESS'})
        new_test='tools/dex/test_fresh.py'
        result=compare(new_test)
        self.assertEqual(result['units'],{'statement-1':'RECHECK_REQUIRED',
            'statement-2':'HAS_UNCHANGED_INPUT_WITNESS','statement-3':'HAS_UNCHANGED_INPUT_WITNESS'})
        self.assertEqual(result['receipts'][execution[0][0]],dict(
            state='RECHECK_REQUIRED',changedInputs=[],addedRegisteredInputs=[new_test]))
        self.assertFalse(result['wholeAssessmentCarried'])

    def test_unfamiliar_mixed_graph_prioritizes_only_affected_runtime_witness(self):
        from cell_review import canonical, sha
        from test_dex import GenesisContract

        fixture=GenesisContract()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        left,right,adapter,leaf,shared=(f'mixed/{name}.js' for name in
                                       ('weekly','monthly','adapter','calendar','currency'))
        sources={
            left:b'import "./adapter.js"; import "./currency.js";\n',
            right:b'import "./currency.js";\n',
            adapter:b'import "./calendar.js";\n',
            leaf:b'export const cutoff = 17;\n',
            shared:b'export const units = 100;\n',
        }
        for path,raw in sources.items():
            fixture.write(path,raw)
        fixture.git('add',*sources)
        fixture.git('commit','-qm','Two consumers sharing one stable input')
        base,tree,entries=snapshot(fixture.root)
        ids={e.path:str(uuid.uuid5(uuid.NAMESPACE_URL,e.path)) for e in entries}
        objects={e.path:dict(mode=e.mode,oid=e.oid) for e in entries}
        before=build_graph(fixture.root,base,seed(base,tree,entries,ids),None)
        closures={left: (left,adapter,leaf,shared),right: (right,shared)}
        receipts={subject:canonical(dict(dependencies={p:objects[p]['oid'] for p in closure}))
                  for subject,closure in closures.items()}
        pins={subject:sha(raw) for subject,raw in receipts.items()}
        cells=[dict(id=ids[subject],path=subject,clauses={'dead-code':dict(observations={
            'statement-1':dict(runtimeWitnesses=[dict(receiptSha256=pins[subject])])})}) for subject in closures]
        direct={left:(left,adapter,shared),right:(right,shared)}
        rows=[dict(id=ids[subject],kind='dead-code',applicability='eligible',
                   dependencies={p:objects[p] for p in paths}) for subject,paths in direct.items()]
        fixture.write(leaf,b'export const cutoff = 18;\n')
        fixture.git('add',leaf)
        fixture.git('commit','-qm','Update only weekly calendar closure')
        target,tree,entries=snapshot(fixture.root)
        after=build_graph(fixture.root,target,seed(target,tree,entries,ids),None)
        effect=plan(before,after)
        self.assertEqual(effect['changedIds'],[ids[leaf]])
        self.assertEqual({r['path'] for r in effect['candidates']},{left,adapter,leaf})
        self.assertEqual(effect['qualification'],'NOT_QUALIFIED')
        report=change_report(fixture.root,target,dict(commit=base,cells=cells),dict(scopes=rows),
                             execution=[(pins[p],raw) for p,raw in receipts.items()])
        by_id={r['id']:r for r in report['rows']}
        self.assertEqual((report['gitEvidenceReused'],report['assessmentsReused']),(2,0))
        for subject,expected in [(left,'RECHECK_REQUIRED'),(right,'HAS_UNCHANGED_INPUT_WITNESS')]:
            result=by_id[ids[subject]]
            self.assertEqual(result['changedDependencies'],[])
            self.assertEqual(result['semanticAssessment'],'STALE_CLOSURE_UNPROVEN')
            continuity=result['runtimeWitnessContinuity']
            self.assertFalse(continuity['wholeAssessmentCarried'])
            self.assertEqual(continuity['units'],{'statement-1':expected})
            pinned=continuity['receipts'][pins[subject]]
            self.assertEqual(pinned['changedInputs'],[leaf] if subject==left else [])
            self.assertEqual(pinned['state'],
                             'RECHECK_REQUIRED' if subject==left else 'EXACT_INPUT_OBJECTS_UNCHANGED')

    def test_changed_indirect_runtime_input_invalidates_only_its_witness(self):
        from cell_review import canonical, sha
        from test_dex import GenesisContract
        fx=GenesisContract()
        self.addCleanup(fx.doCleanups)
        fx.setUp()
        fx.write('subject.py',b'value = 1\n')
        fx.write('fixture.py',b'first = 1\n')
        fx.write('other.py',b'second = 2\n')
        fx.git('add','.')
        fx.git('commit','-qm','runtime inputs')
        base=fx.git('rev-parse','HEAD')
        base=base.strip().decode() if isinstance(base,bytes) else base.strip()
        objects={e.path:dict(mode=e.mode,oid=e.oid) for e in snapshot(fx.root,base)[2]}
        raw=[canonical(dict(dependencies={name:objects[name]['oid'],'subject.py':objects['subject.py']['oid']}))
             for name in ('fixture.py','other.py','subject.py')]
        pins=[sha(item) for item in raw]
        def witness(*indices):
            return dict(runtimeWitnesses=[dict(receiptSha256=pins[i]) for i in indices])
        dead=dict(observations={'statement-1':witness(0,1),'statement-2':witness(0),'statement-3':witness(1)})
        packet=dict(commit=base,executionReceipts=sorted(pins),cells=[dict(id='cell',path='subject.py',
                    clauses={'dead-code':dead})])
        scope=dict(scopes=[dict(id='cell',kind='dead-code',applicability='eligible',
                     dependencies={'subject.py':objects['subject.py']})])
        fx.write('fixture.py',b'first = 3\n')
        fx.git('add','fixture.py')
        fx.git('commit','-qm','change one indirect runtime dependency')
        report=change_report(fx.root,'HEAD',packet,scope,execution=tuple(zip(pins,raw)))
        row,=report['rows']
        self.assertEqual(row['changedDependencies'],[])
        self.assertEqual(row['semanticAssessment'],'STALE_CLOSURE_UNPROVEN')
        self.assertEqual(report['assessmentsReused'],0)
        runtime=row['runtimeWitnessContinuity']
        self.assertEqual(runtime['units']['statement-1'],'HAS_UNCHANGED_INPUT_WITNESS')
        self.assertEqual(runtime['units']['statement-2'],'RECHECK_REQUIRED')
        self.assertEqual(runtime['units']['statement-3'],'HAS_UNCHANGED_INPUT_WITNESS')
        self.assertEqual(runtime['receipts'][pins[0]]['changedInputs'],['fixture.py'])
        self.assertNotIn(pins[2],runtime['receipts'])
        missing=change_report(fx.root,'HEAD',packet,scope)['rows'][0]['runtimeWitnessContinuity']
        self.assertEqual(missing['units']['statement-3'],'RECHECK_REQUIRED')
        self.assertEqual(missing['receipts'][pins[1]]['state'],'PROVENANCE_UNAVAILABLE')


class BrowserCaseContinuityTests(unittest.TestCase):
    def test_git_case_compare_fences_changed_evaluator(self):
        from cohort_populations import BROWSER_CONTRACTS as registry, INVENTORY, POLICY, ROUTE_POLICY, Populations
        source=Path(__file__).resolve().parents[2]
        manifests={p:(source/p).read_text(encoding='utf-8') for p in (POLICY, ROUTE_POLICY, INVENTORY)}
        probes=json.loads(manifests[INVENTORY])['probes']
        manifests.update({p:'// synthetic browser probe\n' for p in probes.values()})
        with tempfile.TemporaryDirectory() as scratch:
            repo=Path(scratch)
            def git(*args):
                return subprocess.check_output(['git','-C',str(repo),*args],stderr=subprocess.STDOUT).decode().strip()
            git('init','-q')
            git('config','core.hooksPath',str(repo/'isolated-hooks'))
            git('config','user.name','Synthetic case ledger')
            git('config','user.email','test@example.invalid')
            def commit(files):
                for name,raw in files.items():
                    target=repo/name
                    target.parent.mkdir(parents=True,exist_ok=True)
                    target.write_text(raw,encoding='utf-8')
                git('add','--all')
                git('commit','-qm','case registry')
                return git('rev-parse','HEAD')
            cases={lane:['start','end'] for lane in probes}
            base=commit({registry:json.dumps(cases),**manifests})
            objects={v.path:dict(mode=v.mode,oid=v.oid) for v in snapshot(repo,base)[2]}
            row=dict(id='fixture',kind='test-vitality',applicability='eligible',dependencies=objects)
            clause=dict(populationMethod='registered-storage-browser-cases',
                        measurement={f'store-case-{i}':dict(lane='store',case=case,probe=probes['store'])
                                     for i,case in enumerate(cases['store'],1)})
            packet=dict(commit=base,cells=[dict(id='fixture',path=registry,clauses={'test-vitality':clause})])
            target=commit({registry:json.dumps({**cases,'store':['start','new','end']})})
            result=change_report(repo,target,packet,dict(scopes=[row]))
            continuity=result['rows'][0]['registeredBrowserCaseContinuity']
            self.assertEqual(continuity['moved'][0]['newUnit'],'store-case-3')
            self.assertEqual({r['lane'] for r in continuity['added']},set(probes))
            self.assertEqual(result['assessmentsReused'],0)
            probe_packet=dict(packet,cells=[dict(packet['cells'][0],path=probes['store'])])
            narrow=change_report(repo,target,probe_packet,dict(scopes=[row]))['rows'][0]['registeredBrowserCaseContinuity']
            self.assertEqual({r['lane'] for r in narrow['added']},{l for l,p in probes.items() if p==probes['store']})
            self.assertFalse(narrow['wholeAssessmentCarried'] or narrow['outcomeEvidenceCarried'])

            def produce(ref,path):
                obj=Populations.__new__(Populations)
                obj.repo=repo
                obj.exact={v.path:dict(mode=v.mode,oid=v.oid) for v in snapshot(repo,ref)[2]}
                obj.fixture=obj.manifest=None
                return obj.browser_cases(path)

            self.assertEqual(set(produce(target,registry)['units']),
                             {row['newUnit'] for row in continuity['added']+continuity['moved']}|{'store-case-1'})
            probe=probes['store']
            edited=commit({registry:json.dumps(cases),probe:'// changed owned browser probe bytes\n'})
            report=change_report(repo,edited,probe_packet,dict(scopes=[row]))
            edited_row=report['rows'][0]
            same_names=edited_row['registeredBrowserCaseContinuity']
            self.assertEqual(edited_row['changedDependencies'],[probe])
            self.assertEqual(same_names['unchangedOrdinalCount'],len(clause['measurement']))
            self.assertFalse(same_names['wholeAssessmentCarried'] or same_names['outcomeEvidenceCarried'])
            self.assertEqual(report['assessmentsReused'],0)

            damaged_lane=next(lane for lane,probe in probes.items() if probe!=probes['store'])
            damaged=commit({registry:json.dumps({**cases,damaged_lane:['duplicated','duplicated']})})
            with self.assertRaisesRegex(ValueError,'Malformed browser case population'):
                produce(damaged,probes['store'])
            denied=change_report(repo,damaged,probe_packet,dict(scopes=[row]))['rows'][0]['registeredBrowserCaseContinuity']
            self.assertEqual(denied['state'],'RECHECK_REQUIRED')
            malformed=commit({registry:json.dumps({**cases,'unregistered':['out-of-policy']})})
            result=change_report(repo,malformed,packet,dict(scopes=[row]))
            self.assertEqual(result['rows'][0]['registeredBrowserCaseContinuity']['state'],'RECHECK_REQUIRED')
            cases['store']=['start','end']
            changed=commit({registry:json.dumps(cases),ROUTE_POLICY:manifests[ROUTE_POLICY]+'\n# changed route evaluator\n'})
            result=change_report(repo,changed,packet,dict(scopes=[row]))
            self.assertEqual(result['rows'][0]['registeredBrowserCaseContinuity']['state'],'RECHECK_REQUIRED')

    def test_inserted_case_tracks_names_without_transferring_results(self):
        old={'store-case-1':dict(lane='store',case='start'),
             'store-case-2':dict(lane='store',case='end'),
             'apply-case-1':dict(lane='apply',case='start')}
        current={'store':['start','new','end']}
        result=browser_case_name_change(old,current)
        self.assertEqual(result['unchangedOrdinalCount'],1)
        self.assertEqual(result['moved'],[dict(lane='store',case='end',oldUnit='store-case-2',newUnit='store-case-3')])
        self.assertEqual(result['added'],[dict(lane='store',case='new',oldUnit=None,newUnit='store-case-2')])
        self.assertEqual(result['removed'],[dict(lane='apply',case='start',oldUnit='apply-case-1',newUnit=None)])
        self.assertFalse(result['wholeAssessmentCarried'])
        self.assertFalse(result['outcomeEvidenceCarried'])
        with self.assertRaisesRegex(ValueError,'Ambiguous browser case registrations'):
            browser_case_name_change(old,{'store':['start','start']})

    def test_new_registry_lane_and_probe_scope_are_distinct(self):
        old={'store-case-1':dict(lane='store',case='start',probe='old-probe.js')}
        current={'store':['start'],'cold-new':['initial','retry']}
        whole=browser_case_name_change(old,current)
        self.assertEqual([x['newUnit'] for x in whole['added']],['cold-new-case-1','cold-new-case-2'])
        with self.assertRaisesRegex(ValueError,'Ambiguous browser case registrations'):
            browser_case_name_change(old,{**current,'cold-new':['bad','bad']})
        narrow=browser_case_name_change(old,current,probes={'store':'new-probe.js'})
        self.assertEqual(narrow['added'],[])
        self.assertEqual(narrow['unchangedOrdinalCount'],0)
        self.assertEqual(narrow['rebound'],[dict(lane='store',case='start',oldUnit='store-case-1',
            newUnit='store-case-1',oldProbe='old-probe.js',newProbe='new-probe.js')])


class StorageRouteContinuityTests(unittest.TestCase):
    def test_git_route_comparison_rechecks_only_declared_binding_deltas(self):
        from cohort_populations import INVENTORY, POLICY, ROUTE_POLICY, storage_inventory, storage_route_rows
        from test_dex import GenesisContract
        fx=GenesisContract()
        self.addCleanup(fx.doCleanups)
        fx.setUp()
        source=Path(__file__).resolve().parents[2]
        manifest=json.loads((source/INVENTORY).read_bytes())
        seed=manifest['storePaths'][0]
        for path in (INVENTORY,POLICY,ROUTE_POLICY):
            fx.write(path,(source/path).read_bytes())
        fx.write(seed,b'// original source\n')
        fx.git('add','--all')
        fx.git('commit','-qm','Original routes')
        base=fx.head()
        objects={v.path:dict(mode=v.mode,oid=v.oid) for v in snapshot(fx.root,base)[2]}
        fixture,original=storage_inventory(fx.root,objects)
        clause=dict(populationMethod='storage-fixture-route-bindings',measurement=storage_route_rows(fixture,original,objects))
        row=dict(id='fixture',kind='contract-divergence',applicability='eligible',dependencies=objects)
        packet=dict(commit=base,cells=[dict(id='fixture',path=INVENTORY,clauses={'contract-divergence':clause})])
        extra='js/modules/added-fixture-example.js'
        manifest['browserRoutes']['modules']['/added-fixture-example.js']=extra
        fx.write(INVENTORY,json.dumps(manifest).encode())
        fx.write(seed,b'// changed mapped source\n')
        fx.write(extra,b'// extra fixture source\n')
        fx.git('add','--all')
        fx.git('commit','-qm','Add mapped alias and revise existing input')
        result=change_report(fx.root,'HEAD',packet,dict(scopes=[row]))
        delta=result['rows'][0]['storageRouteBindingContinuity']
        self.assertEqual(delta['state'],'DECLARED_BINDINGS_RECONCILED')
        self.assertTrue(delta['added'] and delta['changed'] and delta['moved'])
        self.assertFalse(delta['removed'] or delta['initializationEvidenceCarried']
                         or delta['outcomeEvidenceCarried'] or delta['wholeAssessmentCarried'])
        self.assertEqual(result['assessmentsReused'],0)
        fx.write(ROUTE_POLICY,(source/ROUTE_POLICY).read_bytes()+b'\n# changed resolver\n')
        fx.git('commit','-qam','Alter resolver')
        result=change_report(fx.root,'HEAD',packet,dict(scopes=[row]))
        self.assertEqual(result['rows'][0]['storageRouteBindingContinuity']['state'],'RECHECK_REQUIRED')


if __name__=='__main__':unittest.main(verbosity=2)
