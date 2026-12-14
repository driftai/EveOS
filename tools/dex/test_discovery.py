"""Static discovery and isolated Git integration checks."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from asset_discovery import extract, resolve_asset
from discovery import enrich, run
from interconnectivity import build
from ledger_genesis import canonical
from snapshot import snapshot


class DiscoveryTests(unittest.TestCase):
    def test_versioned_html(self):
        links,_=extract('index.html','<script src="js/a.js?v=123"></script><link href="css/a.css#x">',{'js/a.js','css/a.css'})
        self.assertIn(('js/a.js','html-asset'),links);self.assertIn(('css/a.css','html-asset'),links)
    def test_unquoted_html(self):
        self.assertIn(('a.js','html-asset'),extract('index.html','<script src=a.js></script>',{'a.js'})[0])
    def test_bare_manifest(self):
        self.assertEqual(extract('app/manifest.json','["01-layer.js.part"]',{'app/01-layer.js.part'})[0],{('app/01-layer.js.part','json-asset')})
    def test_css(self):
        self.assertIn(('css/a.css','css-asset'),extract('css/main.css','@import "a.css?v=2";',{'css/a.css'})[0])
    def test_external(self):
        for v in ('https://foo/a.js','//foo/a.js','data:a.js','${x}/a.js','C:\\a.js'):
            self.assertEqual(resolve_asset('index.html',v,{'a.js'}),((),False))
    def test_ambiguity(self):
        links,flags=extract('tools/x/index.html','<script src="js/a.js"></script>',{'js/a.js','tools/x/js/a.js'})
        self.assertFalse(links);self.assertIn('ambiguous-asset-reference',flags)
    def test_public_relative(self):
        self.assertEqual(resolve_asset('tools/x/public/index.html','/client/a.js',{'tools/x/public/client/a.js'})[0],('tools/x/public/client/a.js',))
    def test_package_scripts_not_runtime(self):
        links,_=extract('package.json','{"scripts":{"test":"test.js"},"main":"main.js"}',{'test.js','main.js'})
        self.assertEqual(links,{('main.js','json-asset')})
    def test_query_root(self):
        self.assertIn(('js/a.js','quoted-asset'),extract('js/config/manifest/styles.js',"'js/a.js?v=123'",{'js/a.js'})[0])
    def test_parent_traversal(self):
        self.assertFalse(resolve_asset('index.html','../a.js',{'a.js'})[0])
    def test_unknown_file(self):
        self.assertEqual(extract('notes.md','"js/a.js"',{'js/a.js'})[0],set())
    def test_missing_reference(self):
        self.assertIn('unresolved-asset-candidate',extract('index.html','<script src="missing.js"></script>',set())[1])
    def test_invalid_json(self):
        self.assertIn('json-parse-unavailable',extract('manifest.json','["a.js",]',{'a.js'})[1])
    def fixture(self,root):
        def git(*args):subprocess.run(['git','-C',str(root),*args],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        git('init');git('config','user.email','fixture@example.invalid');git('config','user.name','Fixture')
        for n,v in {'index.html':'<script src="shared.js?v=2"></script>','second.html':'<script src="shared.js?v=3"></script>','shared.js':'// shared','secret.json':'["unrelated.js"]','unrelated.js':'// dormant'}.items():(root/n).write_text(v,encoding='utf-8')
        git('add','.');git('commit','-m','fixture');commit,tree,entries=snapshot(root)
        return dict(schema='eveos.dex.awareness.v1',commit=commit,tree=tree,nodes=[dict(id=e.path,path=e.path,oid=e.oid,mode=e.mode,category='configuration' if e.path.endswith('.json') else 'source-candidate',subsystem='root',coverage='candidate-analysis',flags=[]) for e in entries],edges=[],groups=[])
    def test_affect_only_dex_execution_is_not_promoted_to_release_or_statement_evidence(self):
        from qualification_evidence import parse_report
        from unittest.mock import patch
        ledger=dict(commit='1'*40,tree='2'*40)
        ran=dict(status='PASS',execution='executed',exitCode=0)
        gate=dict(ran,gate='dex-contracts',dependencies=['guardrails'],category='browser-owned',
                  resources=['playwright'],seconds=4)
        guard=dict(ran,gate='guardrails',dependencies=[])
        report=dict(schema='eveos.timed-qualification.v3',inputSourceStable=True,profile='affected',
                    status='PASS',releaseEligible=False,qualificationScope='partial',dependencyClosureComplete=True,
                    expectedGates=2,observedGates=2,executedChecks=2,reusedChecks=0,skippedChecks=[],inputSourceMaterial=dict(head=ledger['commit'],tree=ledger['tree'],status=[],workingChanges={}),
                    metadata=dict(affectedClasses=['dex-contracts'],dexContractInputs=['tools/dex/snapshot.py'],
                                  changedFiles=['tools/dex/snapshot.py'],unclassifiedFiles=[]),gates=[guard,gate])
        with patch('qualification_evidence.git',return_value=canonical({'gates':[]})):
            for selected in ('tools/dex/snapshot.py','tools/smoke/quick_pins_live_first_context_smoke.js'):
                engineering={}
                meta=dict(report['metadata'],changedFiles=[selected],dexContractInputs=[selected])
                result=parse_report(Path('.'),ledger,canonical(dict(report,metadata=meta)),engineering=engineering)
                self.assertEqual(result[:3],({}, {}, 'affected'))
                bounded,=engineering.values()
                self.assertEqual((bounded['scope'],bounded['selectedInputs']),('RECORDED_AFFECTED_ENGINEERING_GATE_ONLY',[selected]))
                self.assertFalse(bounded['releaseQualification'] or bounded['statementCoverage'] or bounded['wholeClauseCarried'])
            for replacement_guard,replacement_gate in (
                    (guard,dict(gate,execution='reused')),(guard,dict(gate,exitCode=1)),
                    (guard,dict(gate,dependencies=[])),(dict(guard,dependencies=['dex-contracts']),gate)):
                no_outcome={}
                parse_report(Path('.'),ledger,canonical(dict(report,gates=[replacement_guard,replacement_gate])),
                             engineering=no_outcome)
                self.assertEqual(no_outcome,{})
            for change in (dict(expectedGates=2.0),dict(executedChecks=1),dict(reusedChecks=False),
                           dict(gates=[gate,guard]),dict(skippedChecks=[dict(gate='dex-contracts')])):
                parse_report(Path('.'),ledger,canonical(dict(report,**change)),engineering=no_outcome)
                self.assertEqual(no_outcome,{})

    def test_dex_command_projection_requires_real_git_selector_and_change_pins(self):
        from qualification_evidence import parse_report, sha
        from snapshot import git
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder); self.fixture(root)
            paths=('tools/qualification/eveos_affected_selection.py','tools/dex/js_measurement.py',
                   'tools/qualification/eveos_qualification_manifest.v3.json')
            digest='a'*64
            for name,body in zip(paths,('# pinned selector',f"PARSER_SHA = '{digest}'\n",'{"gates":[]}')):
                file=root/name; file.parent.mkdir(parents=True,exist_ok=True);file.write_text(body)
            git(root,'add','.');git(root,'commit','-qm','qualification owners')
            base=git(root,'rev-parse','HEAD').decode().strip()
            path='tools/dex/ledger.py'
            (root/path).write_text('# selected change')
            git(root,'add',path);git(root,'commit','-qm','selected change')
            head,tree,_=snapshot(root)
            ledger=dict(commit=head,tree=tree)
            selector=git(root,'rev-parse',head+':'+paths[0]).decode().strip()
            source=dict(head=head,tree=tree,status=[],workingChanges={})
            run=dict(status='PASS',execution='executed',exitCode=0)
            command=dict(logicalArgv=['python','-B','-m','unittest','discover','-s','tools/dex','-q'],
                         verifiedParserSha256=digest)
            gate=dict(run,gate='dex-contracts',category='browser-owned',resources=['playwright'],
                      dependencies=['guardrails'],commandEvidence=command)
            guard=dict(run,gate='guardrails',dependencies=[])
            meta=dict(affectedClasses=['dex-contracts'],dexContractInputs=[path],changedFiles=[path],
                      unclassifiedFiles=[],comparisonBaseCommit=base,dexSelectorRevision=selector)
            report=dict(schema='eveos.timed-qualification.v3',profile='affected',releaseEligible=False,
                        status='PASS',inputSourceStable=True,qualificationScope='partial',
                        expectedGates=2,observedGates=2,executedChecks=2,reusedChecks=0,skippedChecks=[],dependencyClosureComplete=True,metadata=meta,
                        inputSourceMaterial=source,inputSourceFingerprint=sha(canonical(source).rstrip(b'\n')),
                        gates=[guard,gate])

            def outcome(doc):
                projected={}
                observed,captures,_,_=parse_report(root,ledger,canonical(doc),engineering=projected)
                self.assertEqual((observed,captures),({},{}))
                return next(iter(projected.values()))

            value=outcome(report); self.assertEqual(value['commandAttestation'],'BOUND_RECORDED_LOGICAL_COMMAND')
            self.assertEqual(value['commandEvidence']['selectionAttestation'],'UNVERIFIED_AFFECTED_SELECTION')
            for change in (
                    dict(report,inputSourceFingerprint='f'*64),
                    dict(report,metadata=dict(meta,dexSelectorRevision='f'*40)),
                    dict(report,metadata=dict(meta,changedFiles=[path,'extra.md'])),
                    dict(report,metadata=dict(meta,comparisonBaseCommit=head)),
                    dict(report,gates=[guard,dict(gate,commandEvidence=dict(command,verifiedParserSha256='f'*64))]),
                    dict(report,gates=[guard,dict(gate,commandEvidence=dict(command,logicalArgv=['python','-c','pass']))])):
                value=outcome(change)
                self.assertEqual(value['commandAttestation'],'UNVERIFIED_REPORT_COMMAND')
                self.assertNotIn('commandEvidence',value)

    def test_context_review_distinguishes_role_changes_from_witness_rerouting(self):
        from copy import deepcopy
        from interconnectivity import context_index, context_review
        from test_interconnectivity import fixture
        graph=fixture()
        graph['edges'] += [dict(source='a',target='b',kind='js-module-candidate'),
                           dict(source='b',target='a',kind='js-module-candidate')]
        owner,ancestor='declared:scope','declared:parent'
        declarations=lambda root: [(owner,[root]),(ancestor,['c'])]
        old=build(graph,declarations=declarations('a'),parent_links=[(ancestor,owner)])
        new=build(graph,declarations=declarations('b'),parent_links=[(ancestor,owner)])
        self.assertEqual(context_index(old)[2],context_index(new)[2])
        self.assertEqual(old['links'],new['links'])
        result=context_review(old,new,())
        self.assertEqual(result['reviewContexts'],sorted([owner,ancestor]))
        self.assertEqual(result['reviewCellCandidates'],['a','b'])
        self.assertEqual(result['qualification'],'NOT_QUALIFIED')
        self.assertEqual([(r['cell'],r['priorKinds'],r['currentKinds']) for r in result['membershipRoleChanges']],
                         [('a',['declared-root'],['reachable-candidate']),
                          ('b',['reachable-candidate'],['declared-root'])])
        other='declared:child'
        base_declarations=[(ancestor,['c']),(other,['t'])]
        links=[(ancestor,owner),(owner,other)]
        direct=build(graph,declarations=[*base_declarations,(owner,['a','t'])],parent_links=links)
        inherited=build(graph,declarations=[*base_declarations,(owner,['a'])],parent_links=links)
        self.assertEqual(context_index(direct)[2],context_index(inherited)[2])
        result=context_review(direct,inherited,())
        self.assertEqual(result['reviewCellCandidates'],['t'])
        self.assertEqual(result['membershipRoleChanges'],[dict(context=owner,cell='t',
            priorKinds=['declared-root'],currentKinds=['inherited-context-candidate'])])
        twin=deepcopy(old)
        twin['memberships'].append(dict(context=owner,cell='a',kind='reachable-candidate',via='b',
                                        edge='js-module-candidate'))
        one,=context_review(twin,old,())['membershipRoleChanges']
        self.assertEqual((one['priorKinds'],one['currentKinds']),
                         (['declared-root','reachable-candidate'],['declared-root']))
        graph['edges'].append(dict(source='b',target='s',kind='js-module-candidate'))
        routed=build(graph); graph['edges'].pop()
        rerouted=build(graph)
        self.assertNotEqual(routed['memberships'],rerouted['memberships'])
        rerouted['memberships'].reverse()
        unchanged=context_review(routed,rerouted,())
        self.assertEqual((unchanged['membershipRoleChanges'],unchanged['state']),
                         ([], 'NO_DETECTED_CONTEXT_CHANGE'))

    def test_context_assessment_emits_role_review_through_existing_consumer(self):
        from io import StringIO
        from contextlib import redirect_stdout
        from context_assessment import main
        from test_interconnectivity import fixture
        from unittest.mock import patch
        graph=fixture()
        graph['edges'] += [dict(source='a',target='b',kind='js-module-candidate'),
                           dict(source='b',target='a',kind='js-module-candidate')]
        graph['commit']='1'*40
        label='declared:scope'
        old=build(graph,declarations=[(label,['a'])])
        new=build(graph,declarations=[(label,['b'])])
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'graph.json'; path.write_bytes(canonical(graph))
            out=Path(folder)/'assessment'
            with patch('sys.argv',['context_assessment','--graph',str(path),'--previous',str(path),'--out',str(out)]), patch(
                    'context_assessment.build',side_effect=[new,old]), redirect_stdout(StringIO()):
                main()
            result=json.loads((out/'context-review.json').read_bytes())
            self.assertEqual(result['reviewContexts'],[label])
            self.assertEqual(result['reviewCellCandidates'],['a','b'])
            self.assertEqual(len(result['membershipRoleChanges']),2)
            self.assertEqual(result['qualification'],'NOT_QUALIFIED')

    def test_normal_advisory_comparison_exposes_context_roles_without_general_queue_lift(self):
        from advisory_query import View, compare
        from qualification_evidence import sha
        from test_advisory import AdvisorySnapshotTests
        case=AdvisorySnapshotTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        label='declared:queue'
        views=[]
        for revision,root in ((case.old,'scheduler'),(case.new,'consumer')):
            directory,_=case.fixture(revision,('scheduler','consumer'))
            gp,cp,sp=(directory/name for name in ('graph.json','contexts.json','summary.json'))
            evidence=json.loads(sp.read_bytes())
            graph=json.loads(gp.read_bytes())
            graph['edges'].append(dict(source='scheduler',target='consumer',kind='js-module-candidate'))
            for path,doc in ((gp,graph),(cp,build(graph,declarations=[(label,[root])]))):
                raw=canonical(doc);path.write_bytes(raw)
                evidence['artifactHashes'][path.name]=sha(raw)
            sp.write_bytes(canonical(evidence))
            views.append(View(case.repo,revision,directory,sha(sp.read_bytes())))
        delta=compare(case.repo,*views)
        review=delta['contextContinuity']
        self.assertEqual(review['reviewContexts'],[label])
        self.assertEqual(review['reviewCellCandidates'],['consumer','scheduler'])
        self.assertEqual(len(review['membershipRoleChanges']),2)
        self.assertEqual((delta['candidateImpactCount'],delta['semanticReuseApproved']),(0,0))

    def test_observation_catalog_accepts_only_current_reviewed_consumer_and_known_fields(self):
        from producer_methods import CATALOGS, CONSUMER_REVISIONS, catalog_rule
        path='tools/dex/qualification_observations.json'
        spec=CATALOGS[path]; owner=spec[0]
        body=dict(schema='eveos.dex.qualification-observations.v1',fixtures={'sample':{'gate':'example'}})
        documents={path:[json.dumps(body)],owner:[Path(path).name]}
        exact={owner:{'oid':CONSUMER_REVISIONS[owner]}}
        self.assertIsNotNone(catalog_rule(path,spec,documents,exact))
        stale={owner:{'oid':'3563f327ea6b328e7fadf6b29dc4b4ee191bba90'}}
        self.assertIsNone(catalog_rule(path,spec,documents,stale))
        body['fixtures']['sample']['unreviewedResponsibility']=True
        documents[path]=[json.dumps(body)]
        self.assertIsNone(catalog_rule(path,spec,documents,exact))

    def test_release_evidence_requires_stable_source_and_actually_executed_gates(self):
        from cohort_packet import qualified_release
        from qualification_evidence import sha
        manifest=dict(schema='eveos.qualification-manifest.v3',gates=[dict(id='fixture')])
        head,tree='1'*40,'2'*40
        gate=dict(gate='fixture',status='PASS',execution='executed',exitCode=0,dependencies=[])
        source=dict(head=head,tree=tree,status=[],workingChanges={})
        report=dict(schema='eveos.timed-qualification.v3',profile='release',qualificationScope='full-release',
                    status='PASS',releaseEligible=True,reusedChecks=0,skippedChecks=[],expectedGates=1,
                    observedGates=1,executedChecks=1,inputSourceStable=True,dependencyClosureComplete=True,
                    coverageManifestIdentity=sha(canonical(manifest).rstrip(b'\n')),inputSourceMaterial=source,gates=[gate])
        self.assertEqual(qualified_release(canonical(report),head,tree,manifest),['fixture'])
        for variant in (
                dict(gates=[dict(gate,execution='not-executed',exitCode=None)]),
                dict(gates=[dict(gate,exitCode=False)]),dict(gates=[dict(gate,exitCode=1)]),
                dict(inputSourceStable=False),dict(dependencyClosureComplete=False),dict(observedGates=0),
                dict(qualificationScope='partial'),dict(inputSourceMaterial=dict(source,status=[' M source.py'])),
                dict(expectedGates=True,observedGates=True,executedChecks=True,reusedChecks=False),
                dict(expectedGates=1.0),dict(gates=[dict(gate,dependencies=['fixture'])])):
            with self.subTest(variant=variant), self.assertRaisesRegex(ValueError,'is not fresh'):
                qualified_release(canonical(dict(report,**variant)),head,tree,manifest)
        cycle=dict(manifest,gates=[dict(id='fixture',dependsOn=['fixture'])])
        contradictory=dict(report,gates=[dict(gate,dependencies=['fixture'])],
                           coverageManifestIdentity=sha(canonical(cycle).rstrip(b'\n')))
        with self.assertRaisesRegex(ValueError,'is not fresh'):
            qualified_release(canonical(contradictory),head,tree,cycle)
        chain=dict(manifest,gates=[dict(id='fixture',dependsOn=[]),dict(id='second',dependsOn=['fixture'])])
        completed=dict(report,expectedGates=2,observedGates=2,executedChecks=2,
                       gates=[gate,dict(gate,gate='second',dependencies=['fixture'])],
                       coverageManifestIdentity=sha(canonical(chain).rstrip(b'\n')))
        self.assertEqual(qualified_release(canonical(completed),head,tree,chain),['fixture','second'])
        with self.assertRaisesRegex(ValueError,'is not fresh'):
            qualified_release(canonical(dict(completed,gates=completed['gates'][::-1])),head,tree,chain)

    def test_producer_python_scope_reuses_exact_git_size_and_refuses_large_or_foreign_sources(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from producer_methods import ProducerMethods
        from snapshot import git
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder); self.fixture(root)
            for path,contents in (('selector.py','def select(): return 1'),
                                  ('caller.py','from selector import select\ndef run(): return select()'),
                                  ('large.py','#'+'x'*262145)):
                (root/path).write_text(contents)
            git(root,'add','selector.py','caller.py','large.py');git(root,'commit','-qm','Python source sizes')
            _,_,entries=snapshot(root)
            exact={e.path:dict(mode=e.mode,oid=e.oid) for e in entries}
            relation=lambda name,revision:dict(path=name,revision=revision,relationship='python-import-candidate')
            view=SimpleNamespace(artifact=lambda _:b'{}',relationship_rows=lambda *args:[
                relation('caller.py',exact['caller.py']['oid']),relation('large.py',exact['large.py']['oid']),
                relation('caller.py','f'*40),relation('missing.py','x'*40)])
            methods=ProducerMethods(SimpleNamespace(entries=entries,exact=exact,arguments=(root,),asset_manifest={}),view)
            with patch('producer_methods.git',wraps=git) as read:
                subjects,_=methods.categorical_call_observations(dict(id='cell',path='selector.py'))
            self.assertEqual([(unit,data[0],data[2]['result']) for unit,data in subjects.items()],
                             [('local-use-1','caller.py','PASS')])
            self.assertEqual([call.args for call in read.call_args_list],
                             [(root,'cat-file','blob',exact['caller.py']['oid'])])

    def test_qualification_deadline_keeps_completed_but_not_late_result(self):
        from concurrent.futures import Future
        from unittest.mock import Mock, patch
        from tools.qualification import eveos_timed_qualification_execution as execution

        for finish,already_observed in ((1,False),(3,True)):
            with self.subTest(finish=finish):
                tick=[0]
                pool=Mock()
                def submit(target,*args,**kwargs):
                    future=Future()
                    future.set_result(target(*args,**kwargs))
                    return future
                pool.submit.side_effect=submit

                def run(spec,*args,**kwargs):
                    tick[0]=finish
                    return dict(gate=spec['label'],status='PASS',seconds=finish)

                def observed(futures,**kwargs):
                    tick[0]=3
                    return (set(futures) if already_observed else set()),set()

                gate=dict(label='isolated',argv=[],dependsOn=[],resources=[])
                with patch.object(execution,'ThreadPoolExecutor',return_value=pool), patch.object(
                        execution.time,'monotonic',side_effect=lambda:tick[0]), patch.object(execution,'wait',side_effect=observed):
                    results,skipped,interrupted=execution.run_dag([gate],None,jobs=1,heartbeat=5,slow_warning=60,
                        runner=run,quiet=True,wall_deadline=2)
                if finish<2:
                    self.assertEqual([(row['gate'],row['status']) for row in results],[('isolated','PASS')])
                    self.assertEqual((skipped,interrupted),([],False))
                else:
                    self.assertEqual((results,interrupted),([],True))
                    self.assertEqual(skipped,[{'gate':'isolated','reason':'wall budget expired without a completed result'}])

        tick[0]=0
        gate=dict(label='parent',argv=[],dependsOn=[],resources=[])
        child=dict(gate,label='child',dependsOn=['parent'])
        with patch.object(execution,'ThreadPoolExecutor',return_value=pool), patch.object(
                execution.time,'monotonic',side_effect=lambda:tick[0]):
            results,skipped,interrupted=execution.run_dag([gate,child],None,jobs=1,heartbeat=5,
                slow_warning=60,runner=run,quiet=True)
        self.assertEqual([(row['gate'],row['dependencyWaitSeconds']) for row in results],[('parent',0),('child',3)])
        self.assertEqual((skipped,interrupted),([],False))

    def test_registered_file_uses_follow_pinned_literal_command_trails_but_not_unknown_evaluators(self):
        from cohort_packet import RELEASE_MANIFEST
        from qualification_evidence import CATALOG
        from role_obligations import CAPTURE, declared_file_uses
        from snapshot import git
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder); self.fixture(root); traversal='tools/qualification/eveos_qualification_manifest.py'
            tool=Path(__file__).resolve().parents[2]/traversal
            direct,node='tools/demo/browser.js','tools/demo/node.js'; switch='root-commands'
            fixtures={name:dict(gate='example',entry=target,marker='FIXTURE_OK',sources=[],dependencies=[],collector=collector)
                      for name,target,collector in (('owned-browser',direct,'browser'),('owned-node',node,'node'))}
            inputs={traversal:tool.read_bytes(),direct:b'// no execution',node:b'// no execution',CAPTURE:b'# no execution',
                    RELEASE_MANIFEST:canonical(dict(schema='eveos.qualification-manifest.v3',
                        gates=[dict(id='example',script=switch,legacyScript=switch)])),
                    CATALOG:canonical(dict(schema='eveos.dex.qualification-observations.v1',fixtures=fixtures)),
                    'package.json':canonical(dict(scripts={switch:'npm run --silent nested-browser && npm run nested-node',
                        'nested-browser':f'node {direct}','nested-node':f'python -B {CAPTURE} owned-node {node}'}))}
            for path,raw in inputs.items():
                dest=root/path;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(raw)
            git(root,'add','.');git(root,'commit','-qm','Exact nested registration')
            commit,_,entries=snapshot(root); evidence=declared_file_uses(root,commit,entries)
            for path,kind,alias in ((direct,'literal-entry','nested-browser'),(node,'literal-capture-entry','nested-node')):
                row,=evidence[path]; self.assertEqual(row['state'],'REGISTERED_NOT_EXECUTION')
                self.assertEqual(row['gateCommands'],{switch:kind})
                self.assertEqual(row['gateCommandTrails'],{switch:[dict(kind=kind,trail=[switch,alias,'command:0'])]})
                self.assertIn(traversal,row['bindings'])
            pair=(f'node {node}',f'python -B {CAPTURE} owned-node {node}')
            registration=json.loads((root/'package.json').read_bytes())
            for order in (pair,pair[::-1]):
                registration['scripts']['nested-node']=' && '.join(order)
                (root/'package.json').write_bytes(canonical(registration))
                git(root,'add','package.json');git(root,'commit','-qm','Both nested route kinds')
                head,_,inventory=snapshot(root)
                mixed,=declared_file_uses(root,head,inventory)[node]; self.assertEqual(mixed['gateCommands'],{switch:'literal-entry'})
                self.assertEqual({trail['kind'] for trail in mixed['gateCommandTrails'][switch]},
                                 {'literal-entry','literal-capture-entry'})
                self.assertIn(CAPTURE,mixed['bindings'])
            for aliases in ({switch: 'cd elsewhere && npm run nested-node'}, {'nested-node': f'cd elsewhere && node {node}'}):
                opaque=json.loads(inputs['package.json']); opaque['scripts'].update(aliases)
                (root/'package.json').write_bytes(canonical(opaque))
                git(root,'add','package.json'); git(root,'commit','-qm','Opaque shell context')
                head,_,inventory=snapshot(root); row,=declared_file_uses(root,head,inventory)[node]
                self.assertEqual(row['gateCommands'],{})
            (root/'package.json').write_bytes(inputs['package.json']); git(root,'add','package.json')
            evaluator=root/traversal; evaluator.write_bytes(evaluator.read_bytes()+b'\n# Different evaluator purpose.\n')
            git(root,'add',traversal); git(root,'commit','-qm','Unreviewed evaluator'); changed,_,entries=snapshot(root)
            for path in (direct,node):
                row,=declared_file_uses(root,changed,entries)[path]
                self.assertEqual(row['gateCommands'],{})
                self.assertNotIn('gateCommandTrails',row)

    def test_pinned_git_snapshot_combines_commit_and_tree_without_changing_inventory(self):
        from snapshot import git
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); self.fixture(root)
            git(root,'tag','-a','snapshot-contract','-m','fixture tag')
            commit=git(root,'rev-parse','--verify','HEAD^{commit}').decode().strip()
            tree=git(root,'rev-parse',commit+'^{tree}').decode().strip()
            expected=snapshot(root,commit)
            self.assertEqual(expected[:2],(commit,tree))
            with patch('snapshot.git',wraps=git) as calls:
                self.assertEqual(snapshot(root,'snapshot-contract'),expected)
            self.assertEqual(calls.call_count,2)
            self.assertEqual(snapshot(root,'HEAD'),expected)
            git(root,'commit','--allow-empty','-qm','second')
            self.assertEqual(snapshot(root,'snapshot-contract^{}'),expected)
            for revision_set in ('HEAD^..HEAD','HEAD...HEAD^','HEAD^..HEAD~0'):
                with self.subTest(revision_set=revision_set), self.assertRaises(subprocess.CalledProcessError):
                    snapshot(root,revision_set)

    def test_git_integration(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);g=self.fixture(root);old=build(g)
            (root/'index.html').write_text('<script src="unrelated.js"></script>')
            x,e=enrich(root,g);self.assertEqual(e['newEdges'],2);self.assertEqual(e['coverage']['sensitive-name-metadata-only'],1)
            self.assertFalse(any(z['target']=='unrelated.js' for z in x['edges']))
            s=run(root,canonical(g),canonical(old),root/'out');self.assertEqual(s['functionalMultiMembershipCells'],1)
            self.assertEqual(s['inventoryCount'],5);self.assertEqual(s['qualification'],'NOT_QUALIFIED')
    def test_wrong_revision(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);g=self.fixture(root);g['nodes'][0]['oid']='0'*40
            with self.assertRaises(ValueError):enrich(root,g)
    def test_repeatable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);g=self.fixture(root);self.assertEqual(enrich(root,g),enrich(root,g))

if __name__=='__main__':unittest.main(verbosity=2)
