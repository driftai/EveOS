"""Controls for optional report-to-log correspondence in the existing native consumer."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cell_review import canonical, sha
from qualification_evidence import contract_observations, verify_origin
from qualification_log_evidence import fixture_log_readback


class CrossReaderGenerationTests(unittest.TestCase):
    """Exact finite generations, not runtime settlement or historical receipt carry."""
    def test_desktop_event_bus_cannot_mix_gate_owners(self):
        import qualification_log_evidence as q
        desktop=q._DESKTOP_EVENT_BUS
        exact={p:dict(mode='100644',oid=o) for p,o in desktop.items()}
        self.assertTrue(q.event_bus_owner_generation(exact))
        scraper='js/config/manifest/scripts.parts/11-scraper.core.js'
        for path in (q.EVENT_BUS_ARGV[1], q._DESKTOP_COLLECTOR, q._DESKTOP_EXECUTION, scraper):
            self.assertFalse(q.event_bus_owner_generation({p:r for p,r in exact.items() if p!=path}))
        self.assertFalse(q.event_bus_owner_generation({**exact,scraper:dict(mode='100644',oid='0'*40)}))
        # Owner-retired pins (2026-12-24): runner, execution and collector are Git-at-head inputs, any blob,
        # while every other producer must still match the merged tuple exactly.
        self.assertEqual(q.EVENT_BUS_DERIVED,frozenset({q.EVENT_BUS_ARGV[1],q._DESKTOP_COLLECTOR,q._DESKTOP_EXECUTION}))
        merged={p:dict(mode='100644',oid=o) for p,o in q._MERGED_EVENT_BUS.items()}
        for path in q.EVENT_BUS_DERIVED:
            self.assertTrue(q.event_bus_owner_generation({**merged,path:dict(mode='100644',oid='f'*40)}))
            for bad in ('F'*40,'f'*39,None):
                self.assertFalse(q.event_bus_owner_generation({**merged,path:dict(mode='100644',oid=bad)}))
        for path in set(q._MERGED_EVENT_BUS)-q.EVENT_BUS_DERIVED:
            self.assertFalse(q.event_bus_owner_generation({**merged,path:dict(mode='100644',oid='f'*40)}))

    def test_event_bus_and_asset_owner_generations(self):
        import current_asset_audit as a
        import catalog_observations as c
        import qualification_log_evidence as q
        runner='tools/qualification/eveos_timed_qualification_execution.py'
        log='tools/dex/qualification_log_evidence.py'
        current=q.EVENT_BUS_GENERATIONS[1]
        def exact(pins): return {p:dict(mode='100644',oid=o) for p,o in pins.items()}
        self.assertNotEqual(current[runner],q.EVENT_BUS_PINS[runner])
        self.assertEqual(set(current),set(q.EVENT_BUS_PINS))
        self.assertEqual({p for p in current if current[p]!=q.EVENT_BUS_PINS[p]},{runner})
        for pins in q.EVENT_BUS_GENERATIONS:
            self.assertTrue(q.event_bus_owner_generation(exact(pins)))
        for path in current:
            for wrong in ('f'*40,None):
                bad=exact(current)
                if wrong is None: bad.pop(path)
                else: bad[path]['oid']=wrong
                self.assertFalse(q.event_bus_owner_generation(bad))
        self.assertTrue(q.event_bus_owner_generation(exact(current)))
        profile=q.EVENT_BUS_ARGV[1]; newest=q.EVENT_BUS_GENERATIONS[2]
        self.assertEqual(set(newest),set(current))
        self.assertEqual({p for p in current if current[p]!=newest[p]},{profile})
        self.assertFalse(q.event_bus_owner_generation(exact({**newest,runner:q.EVENT_BUS_PINS[runner]})))
        self.assertEqual(a._PREVIOUS[runner],current[runner])
        # Owner-retired pins: execution and collector are Git-at-head inputs in both readers.
        self.assertEqual(a._PROPORTIONAL[runner],q._MERGED_EVENT_BUS[runner])
        self.assertTrue({runner,q._DESKTOP_COLLECTOR,profile} <= a.DERIVED and not a.DERIVED & set(a.OWNERS))
        self.assertTrue(q.event_bus_owner_generation(exact({**q._MERGED_EVENT_BUS,
            q._DESKTOP_COLLECTOR:q._DESKTOP_EVENT_BUS[q._DESKTOP_COLLECTOR]})))
        from hashlib import sha1
        root=Path(__file__).resolve().parents[2]
        raw=(root/log).read_bytes().replace(b'\r\n',b'\n')
        self.assertEqual(a.OWNERS[log],sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest())
        selector = 'tools/qualification/eveos_affected_selection.py'
        selector_raw = (root/selector).read_bytes().replace(b'\r\n',b'\n')
        selector_blob = sha1(b'blob '+str(len(selector_raw)).encode()+b'\0'+selector_raw).hexdigest()
        # Owner-retired pins (2026-12-24): qualification producers are verified against Git at the audited head.
        self.assertNotIn(selector, a.OWNERS)
        self.assertEqual(a.DERIVED, frozenset(p for p in a._PROPORTIONAL if p == 'package.json' or p == profile
                                              or p.startswith('tools/qualification/')))
        self.assertEqual(a._PROPORTIONAL[selector], '62e774614668fd0d9ae47001b91d08d25ae5a3ea')
        self.assertEqual({p: o for p, o in a._RESULTS_GRAPH.items() if p not in a.DERIVED}, a.OWNERS)
        self.assertTrue(a.asset_owner_generation(a._MONITOR_GRAPH))
        self.assertEqual(a._MONITOR_GRAPH[log], '7ace3bac66a671d0754f45fbb2f57315bccd7033')
        self.assertEqual(a._STATUS_GRAPH, {**a._MONITOR_GRAPH, log: '58e62be46bdaa598ac41952fb31d76f751923b6d'})
        self.assertTrue(a.asset_owner_generation(a._STATUS_GRAPH))
        self.assertEqual(a._RESULTS_GRAPH, {**a._STATUS_GRAPH, log: a.OWNERS[log]})
        self.assertTrue(a.asset_owner_generation(a._URD_GRID_GRAPH))
        self.assertEqual(set(a._MONITOR_GRAPH), set(a._URD_GRID_GRAPH))
        self.assertEqual({p for p in a._MONITOR_GRAPH if a._MONITOR_GRAPH[p] != a._URD_GRID_GRAPH[p]}, {log})
        self.assertEqual(set(a._URD_GRID_GRAPH), set(a._DISCOVERY_GRAPH))
        self.assertEqual({p for p in a._DISCOVERY_GRAPH if a._DISCOVERY_GRAPH[p] != a._URD_GRID_GRAPH[p]}, {log})
        scraper = 'js/config/manifest/scripts.parts/11-scraper.search.js'
        grid, monitor, status, results = q.EVENT_BUS_GENERATIONS[-4:]
        core = 'js/config/manifest/scripts.parts/11-scraper.core.js'
        self.assertEqual(set(grid), set(monitor))
        self.assertEqual({p for p in grid if grid[p] != monitor[p]}, {core})
        self.assertEqual(monitor[core], 'aacb4e66d6824720f07612acfa76e08c7f62dd9a')
        self.assertEqual(set(status), set(monitor))
        self.assertEqual({p for p in status if status[p] != monitor[p]}, {core, scraper})
        self.assertTrue(q.event_bus_owner_generation(exact(status)))
        self.assertEqual(status[scraper], '9afbac6bbbd949efbb85ab23daa5bd2dc1a8bc21')
        self.assertEqual(results, {**status, scraper: '402afbdc6d682297a2aabb2942bca6486a55b42c'})
        for path in (core, scraper):
            self.assertFalse(q.event_bus_owner_generation(exact({**results, path: monitor[path]})))
            self.assertFalse(q.event_bus_owner_generation(exact({p:o for p,o in results.items() if p != path})))
            raw = (root/path).read_bytes().replace(b'\r\n', b'\n')
            self.assertEqual(results[path], sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest())
            self.assertFalse(q.event_bus_owner_generation(exact({**status, path: monitor[path]})))
            self.assertFalse(q.event_bus_owner_generation(exact({p:o for p,o in status.items() if p != path})))
        self.assertTrue(q.event_bus_owner_generation(exact(grid)))
        self.assertTrue(q.event_bus_owner_generation(exact(monitor)))
        self.assertFalse(q.event_bus_owner_generation(exact({p:o for p,o in monitor.items() if p != core})))
        self.assertFalse(q.event_bus_owner_generation(exact({**monitor, core: 'f'*40})))
        self.assertFalse(q.event_bus_owner_generation(exact({**monitor, scraper: q._DISCOVERY_EVENT_BUS[scraper]})))
        self.assertEqual(set(grid), set(q._DISCOVERY_EVENT_BUS))
        self.assertEqual({p for p in grid if grid[p] != q._DISCOVERY_EVENT_BUS[p]}, {scraper})
        self.assertEqual(grid[scraper], 'e14d18fc1e9e74c6189429d9bced9e638da5ccd7')
        self.assertFalse(q.event_bus_owner_generation(exact({**grid, scraper: 'f' * 40})))
        self.assertTrue(any(p.startswith('tools/audit/') for p in a.OWNERS) and log in a.OWNERS)
        self.assertTrue(a.asset_owner_generation(a._DERIVED_PRODUCERS))
        self.assertTrue(a.asset_owner_generation(a._FAST_ASSET_GRAPH))
        self.assertTrue(a.asset_owner_generation(a._DISCOVERY_GRAPH))
        discovery = exact(q._DISCOVERY_EVENT_BUS)
        for path in q._DISCOVERY_EVENT_BUS:
            self.assertFalse(q.event_bus_owner_generation({**discovery, path: dict(mode='100644',oid='f'*40)}))
        self.assertTrue(a.asset_owner_generation({**a._FAST_ASSET_GRAPH, selector: selector_blob}))
        self.assertTrue(a.asset_owner_generation({**a._FAST_ASSET_GRAPH, selector: 'f'*40}))
        self.assertTrue(a.asset_owner_generation(a._CONVERGED))
        self.assertTrue(a.asset_owner_generation(a.OWNERS))
        self.assertTrue(a.asset_owner_generation(a._BEFORE_PROPORTIONAL))
        self.assertTrue(a.asset_owner_generation(a._PROPORTIONAL))
        changed = {p for p in a._PROPORTIONAL if a._PROPORTIONAL[p] != a._BEFORE_PROPORTIONAL[p]}
        self.assertEqual(changed, {'package.json','tools/qualification/eveos_timed_qualification.py',selector})
        for p in changed - a.DERIVED:
            self.assertFalse(a.asset_owner_generation({**a._PROPORTIONAL,p:a._BEFORE_PROPORTIONAL[p]}))
        # Verify the complete current tuple, not only the selector/log-reader subset.
        from repin import revision_bytes, blob_id
        for p,oid in a.OWNERS.items():
            with self.subTest(owner=p):
                actual = revision_bytes(root,None,p)
                self.assertIsNotNone(actual,p)
                self.assertEqual(blob_id(actual),oid,p)
        old_asset={**a._PREVIOUS,profile:current[profile],log:c._A13_ROLE_READERS[log]}
        self.assertTrue(a.asset_owner_generation(old_asset))
        self.assertTrue(a.asset_owner_generation({**a.OWNERS,profile:current[profile]}))
        self.assertFalse(a.asset_owner_generation({**a.OWNERS,log:old_asset[log]}))
        for path in [log, *sorted(p for p in a.OWNERS if p.startswith('tools/audit/'))]:
            bad=dict(a.OWNERS); bad[path]='dbf976de0254476f0c8dda052c531e1cfca67182'
            self.assertFalse(a.asset_owner_generation(bad))
            bad[path]='f'*40; self.assertFalse(a.asset_owner_generation(bad))
            bad.pop(path); self.assertFalse(a.asset_owner_generation(bad))
        self.assertTrue(a.asset_owner_generation(a.OWNERS))

    def test_catalog_written_roles_require_complete_successor(self):
        import catalog_observations as c
        from snapshot import git
        from hashlib import sha1
        root=Path(__file__).resolve().parents[2]
        raw=(root/c.POLICY).read_bytes().replace(b'\r\n',b'\n')
        policy=sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()
        runner='tools/qualification/eveos_timed_qualification_execution.py'
        log='tools/dex/qualification_log_evidence.py'
        self.assertEqual({p for p in c._A12_ROLE_READERS if c._A12_ROLE_READERS[p]!=c._A13_ROLE_READERS[p]},{runner,log})
        self.assertEqual(set(c._A12_ROLE_READERS),set(c._A13_ROLE_READERS))
        catalogs=(c._DISPATCH,c._PLAN,c._EVIDENCE)
        def exact(pins): return {p:dict(mode='100644',oid=o) for p,o in {**pins,c.POLICY:policy}.items()}
        def read(pins):
            src=SimpleNamespace(arguments=(root,),exact=pins,verify_policy=lambda p: self.assertEqual(p,c.POLICY))
            return [c.fragmentation_subjects(p,src,lambda result,reason:dict(result=result,reason=reason)) for p in catalogs]
        current=exact(c._A13_ROLE_READERS); previous=exact(c._A12_ROLE_READERS)
        baseline=read(previous); self.assertEqual(read(current),baseline)
        visible=exact(c._VISIBLE_ROLE_READERS)
        self.assertEqual(read(visible),baseline)
        self.assertEqual(read({**visible,runner:previous[runner]}),[({},())]*3)
        for rows,inputs in baseline:
            self.assertEqual(sum(row[2]['result']=='PASS' for row in rows.values()),3)
            self.assertEqual(rows['complete-cross-owner-settlement'][2]['result'],'UNKNOWN')
            self.assertEqual(set(inputs),set(current))
        for path in (runner,log):
            for bad in (previous[path],dict(mode='100644',oid='f'*40),dict(mode='100755',oid=current[path]['oid']),None):
                trial=dict(current)
                if bad is None: trial.pop(path)
                else: trial[path]=bad
                self.assertEqual(read(trial),[({},())]*3)
        self.assertEqual(read(current),baseline)


class EventBusOwnedCaseReaderTests(unittest.TestCase):
    """Disposable Git and synthetic child only; never a browser qualification."""
    def setUp(self):
        import json, shutil, subprocess, sys
        from qualification_log_evidence import EVENT_BUS_PINS, EVENT_BUS_READERS, EVENT_BUS_ARGV
        self.folder=TemporaryDirectory(); self.addCleanup(self.folder.cleanup)
        self.repo=Path(self.folder.name).resolve(); installed=Path(__file__).resolve().parents[2]
        support={'tools/qualification/eveos_qualification_owned_reports.py',
                 'package.json','tools/qualification/eveos_qualification_manifest.v3.json',
                 'tools/qualification/eveos_named_unittest.py','tools/qualification/eveos_affected_passes.py',
                 'tools/fixtures/catalog.json','tools/fixtures/fixture_catalog_reader.py',
                 'tools/fixtures/storage/eveos_storage_fixture_inputs.py','tools/fixtures/storage/store-scripts.json'}
        for name in set(EVENT_BUS_PINS)|set(EVENT_BUS_READERS)|support:
            dest=self.repo/name; dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes((installed/name).read_bytes().replace(b'\r\n',b'\n'))
        # Equal bytes at another declaration path are not the same governed subject.
        alias='js/config/manifest/scripts.parts/12-scraper.core.js'
        (self.repo/alias).write_bytes((self.repo/'js/config/manifest/scripts.parts/11-scraper.core.js').read_bytes())
        (self.repo/'.gitignore').write_text('/data/runtime/\n__pycache__/\n',encoding='utf-8')
        def git(*args):
            return subprocess.check_output(['git','-C',str(self.repo),*args],stderr=subprocess.PIPE).strip().decode()
        git('init','-q'); git('config','user.email','fixture@example.invalid'); git('config','user.name','Fixture')
        git('config','core.autocrlf','false'); git('add','.'); git('commit','-qm','fixture base'); base=git('rev-parse','HEAD')
        (self.repo/'tools/smoke/synthetic-owned-receipt-control.js').write_text('// plan control\n',encoding='utf-8')
        git('add','.'); git('commit','-qm','fixture successor')
        self.ledger=dict(commit=git('rev-parse','HEAD'),tree=git('rev-parse','HEAD^{tree}'))
        plan=json.loads(subprocess.check_output([sys.executable,'-B',str(self.repo/'tools/qualification/eveos_timed_qualification.py'),
                            '--profile','affected','--base',base,'--plan'],cwd=self.repo))
        spec,=plan['gates']; self.assertEqual(spec['argv'],EVENT_BUS_ARGV)
        from snapshot import snapshot
        exact={e.path:dict(mode=e.mode,oid=e.oid) for e in snapshot(self.repo)[2]}
        paths=[p for p in EVENT_BUS_PINS if p.startswith('js/config/manifest/')]
        self.rows=[dict(id=str(i),path=p,revision=exact[p]['oid'],mode=exact[p]['mode']) for i,p in enumerate(paths)]
        self.source=SimpleNamespace(arguments=(self.repo,),ledger=self.ledger,exact=exact,
                                    by_path={**{r['path']:dict(id=r['id']) for r in self.rows},alias:dict(id='alias')})
        self.run=self.repo/'data/runtime/smoke-results/timed-qualification/affected-20261215T123456123456Z'
        self.run.mkdir(parents=True); self.report=self.run/'report.json'
        from qualification_log_evidence import EVENT_BUS_STAGES
        from tools.qualification import eveos_timed_qualification_execution as execution
        from tools.qualification.eveos_qualification_manifest import validate_manifest, source_fingerprint
        # The actual launch owner, publisher and collector run. Only the child command's work is synthetic.
        cases=dict(schema='eveos.scraper-event-bus-cases.v1',name='scraper-event-bus-boot',status='PASS',ok=True,
                   activeFallback=None,cases=[dict(fallback=f,preservedListeners=True,aliases=True,errors=0) for f in ('normal','emergency')])
        timing=dict(schema='eveos.quiet-child-suite.v1',name='smoke-profile-fast',ok=True,totalSeconds=8,
                    results=[dict(id=name,runtime='npm',exitCode=0,seconds=1) for name in EVENT_BUS_STAGES])
        js=('const p=require("./tools/smoke/helpers/quiet_child_suite.js");'
            'for(const doc of '+json.dumps([cases,timing])+')p.publishOwnedReport(process.cwd(),'
            'process.env.EVEOS_TIMED_CHILD_REPORT_DIR,doc.name,doc);')
        popen=subprocess.Popen
        def synthetic(argv,**kwargs):
            self.assertEqual(argv,EVENT_BUS_ARGV)
            self.assertEqual(kwargs['env'].get('EVEOS_REQUIRE_FRESH_SMOKES'),'1')
            return popen(['node','-e',js],**kwargs)
        import os
        clean_env={k:v for k,v in os.environ.items() if k.upper() not in
                   ('NODE_OPTIONS','NODE_PATH','NPM_CONFIG_SCRIPT_SHELL','NPM_CONFIG_NODE_OPTIONS')}
        with patch.object(execution,'ROOT',self.repo),patch.object(execution.subprocess,'Popen',side_effect=synthetic), \
                patch.object(os, 'environ', clean_env):
            gate=execution.run_gate(spec,self.run,registry=execution.ProcessRegistry(),fresh_nested=True,quiet=True)
        self.assertEqual(gate['status'],'PASS'); self.assertIn('commandEvidence',gate)
        validated=validate_manifest(json.loads((self.repo/'tools/qualification/eveos_qualification_manifest.v3.json').read_bytes()),
                                   json.loads((self.repo/'package.json').read_bytes()))
        fingerprint,material=source_fingerprint(validated,root=self.repo)
        self.doc=dict(schema='eveos.timed-qualification.v3',profile='affected',status='PASS',qualificationScope='partial',
                      releaseEligible=False,dependencyClosureComplete=True,inputSourceStable=True,inputSourceMaterial=material,
                      inputSourceFingerprint=fingerprint,expectedGates=1,observedGates=1,executedChecks=1,reusedChecks=0,
                      skippedChecks=[],metadata=plan['metadata'],gates=[gate])
        self.paths=[self.repo/gate['nestedReports'][0]['path'],self.repo/gate['nestedCaseReports'][0]['path']]
        self.original=[p.read_bytes() for p in self.paths]
        for module in ('qualification_log_evidence','role_obligations'):
            imported=__import__(module); patcher=patch.object(imported,'__file__',str(self.repo/'tools/dex'/f'{module}.py'))
            patcher.start(); self.addCleanup(patcher.stop)

    def read(self, doc):
        from qualification_evidence import gate_results
        raw=canonical(doc); self.report.write_bytes(raw); engineering={}
        gate_results(self.repo,self.ledger,(self.report,sha(raw)),engineering=engineering)
        return [dict(reportSha256=pin,**row) for pin,row in engineering.items() if 'eventBusCaseReceipt' in row]

    def test_event_bus_owned_reader_producer_and_population(self):
        from named_case_evidence import EVENT_BUS_SUBJECT, event_bus_binding
        from producer_methods import ProducerMethods
        from cohort_populations import Populations
        from cohort_packet import bind_population
        from copy import deepcopy
        matches=self.read(self.doc); self.assertEqual(len(matches),1)
        view=SimpleNamespace(summary=dict(advisory=dict(nativeQualification=dict(affectedEngineeringGates=matches))))
        self.source.asset_manifest={r['path']:dict(kind='script-chunk',assets=[],owners=[]) for r in self.rows}
        self.source.asset_inventory=(self.source.asset_manifest,dict(dependencies=[],readers={},assetOwners={},opaque=False,peerDeclarations=2))
        methods=ProducerMethods.__new__(ProducerMethods); methods.source=self.source; methods.view=view; methods.declarations=self.source.asset_manifest
        pop=Populations.__new__(Populations); pop.source=self.source; pop.exact=self.source.exact
        for row in self.rows:
            proposed=methods.clause(row,'test-vitality'); self.assertIn('eventBusReceipt',proposed)
            population=pop.build(row['path'],row['id'],'test-vitality',proposed,())
            observations=bind_population(proposed,population)['observations']
            self.assertEqual(observations[EVENT_BUS_SUBJECT]['result'],'PASS')
            self.assertEqual(observations['protected-behavior']['result'],'UNKNOWN')
            with self.assertRaises(ValueError):
                bind_population(dict(proposed,observations={EVENT_BUS_SUBJECT:dict(result='PASS',reason='invented')}),population)
            self.assertIsNone(event_bus_binding(dict(row,path=row['path'].replace('11-','12-')),self.source,view))
            self.assertIsNone(event_bus_binding(dict(row,id='other-cell'),self.source,view))
        core=next(r for r in self.rows if r['path'].endswith('core.js'))
        alias=dict(core,id='alias',path=core['path'].replace('11-','12-'))
        self.assertEqual(self.source.exact[alias['path']],self.source.exact[core['path']])
        self.assertIsNone(event_bus_binding(alias,self.source,view))
        view.summary['advisory']['nativeQualification']['affectedEngineeringGates']=matches*2
        self.assertNotIn('eventBusReceipt',methods.clause(self.rows[0],'test-vitality'))

    def test_event_bus_owned_reader_refuses_wrong_equal_count_and_raw_seals(self):
        from copy import deepcopy
        import json
        for change in ('argv','fresh','run','gate','reuse','duplicate','route','wrong-case','partial','timing','cross-run','case-bytes','timing-bytes','missing','unlisted-duplicate','stale','synthetic'):
            with self.subTest(change=change):
                doc=deepcopy(self.doc); gate=doc['gates'][0]
                if change=='argv': gate['commandEvidence']['logicalArgv'][-1]='--reuse-pass'
                if change=='fresh': gate['commandEvidence']['freshSmokes']=False
                if change=='run': gate['commandEvidence']['ownedRun']=gate['commandEvidence']['ownedRun'].replace('123456123456','123456123457')
                if change=='gate': gate['gate']='other'
                if change=='reuse': gate['execution']='reused'
                if change=='duplicate': gate['nestedCaseReports']*=2
                if change=='route': doc['metadata']['changedFiles']=['wrong.js']
                if change in ('wrong-case','partial','timing','cross-run'):
                    index=0 if change=='timing' else 1; field='nestedReports' if index==0 else 'nestedCaseReports'
                    data=json.loads(self.original[index])
                    if change=='wrong-case': data['cases'][1]['fallback']='normal'; gate[field][0]['cases']=data['cases']
                    if change=='partial': data['cases'].pop(); gate[field][0]['cases']=data['cases']
                    if change=='timing': data['results'][1]['id']='smoke:wrong'; gate[field][0]['results']=data['results']
                    if change=='cross-run': data['ownedRun']=data['ownedRun'].replace('123456123456','123456123457')
                    raw=canonical(data); self.paths[index].write_bytes(raw); gate[field][0].update(bytes=len(raw),sha256=sha(raw))
                if change=='case-bytes': self.paths[1].write_bytes(self.original[1]+b' ')
                if change=='timing-bytes': self.paths[0].write_bytes(self.original[0]+b' ')
                if change=='missing': self.paths[1].unlink()
                duplicate=self.paths[1].with_name('scraper-event-bus-boot-00000000-0000-4000-8000-000000000000.json')
                if change=='unlisted-duplicate': duplicate.write_bytes(self.original[1])
                if change=='stale': doc['inputSourceMaterial']['head']='0'*40
                if change=='synthetic': doc.update(profile='fast',inputSourceMaterial={})
                try:
                    if change in ('stale','synthetic'):
                        with self.assertRaises(ValueError): self.read(doc)
                    else: self.assertEqual(self.read(doc),[])
                finally:
                    duplicate.unlink(missing_ok=True)
                    for p,raw in zip(self.paths,self.original):p.write_bytes(raw)
        self.assertEqual(len(self.read(self.doc)),1)
        path=self.repo/'js/modules/features/scraper/utils/event-bus.js'; old=path.read_bytes()
        try:
            path.write_bytes(old+b'\n// stale source control\n'); self.assertEqual(self.read(self.doc),[])
        finally: path.write_bytes(old)
        self.assertEqual(len(self.read(self.doc)),1)

    def test_paired_fast_attestation_preserves_ordinary_dex_named_readback(self):
        """Plan-only paired route; synthetic named artifact, no executed qualification."""
        from copy import deepcopy
        import json, subprocess, sys, uuid
        from qualification_log_evidence import EVENT_BUS_ARGV
        from role_obligations import affected_dex_command, affected_dex_selection
        from named_unittest_evidence import ARGV, ARTIFACT, SCHEMA, _named_outcomes
        from tools.qualification.eveos_qualification_manifest import validate_manifest, source_fingerprint

        def git(*args):
            return subprocess.check_output(['git','-C',str(self.repo),*args]).strip().decode()

        # Explicit synthetic parser-owner pin, not an installed parser or a
        # claim about parser execution. The actual command reader reads this
        # committed literal via Git. The smoke change is already in the fixture.
        parser_pin='b'*64
        (self.repo/'tools/dex/js_measurement.py').write_text("PARSER_SHA = '"+parser_pin+"'\n",encoding='utf-8')
        git('add','.'); git('commit','-qm','paired route fixture')
        head=git('rev-parse','HEAD'); base=self.doc['metadata']['comparisonBaseCommit']
        plan=json.loads(subprocess.check_output([sys.executable,'-B',str(self.repo/'tools/qualification/eveos_timed_qualification.py'),
                            '--profile','affected','--base',base,'--plan'],cwd=self.repo))
        self.assertEqual([g['label'] for g in plan['gates']],['fast','dex-contracts'])
        self.assertEqual(plan['gates'][0]['argv'],EVENT_BUS_ARGV)
        self.assertEqual(plan['gates'][1]['argv'],[sys.executable,*ARGV[1:]])
        validated=validate_manifest(json.loads((self.repo/'tools/qualification/eveos_qualification_manifest.v3.json').read_bytes()),
                                   json.loads((self.repo/'package.json').read_bytes()))
        fingerprint,material=source_fingerprint(validated,root=self.repo)
        rows=[dict(gate=g['label'],dependencies=g['dependsOn'],category=g['category'],resources=g['resources'],
                   qualificationNpmScript=None,status='PASS',execution='executed',exitCode=0) for g in plan['gates']]
        fast,dex=rows
        dex['commandEvidence']=dict(logicalArgv=list(ARGV),verifiedParserSha256=parser_pin)
        named=dict(schema=SCHEMA,logicalArgv=list(ARGV),testsRun=2,
                   outcomes={'fixture.Cases.test_one':'PASS','fixture.Cases.test_two':'SKIPPED'})
        raw=canonical(named)
        artifact=self.run/'dex-contracts.child-reports'/ARTIFACT
        artifact.parent.mkdir(); artifact.write_bytes(raw)
        log=self.run/'dex-contracts.log'
        log.write_bytes(b'-'*70+b'\nRan 2 tests in 1.000s\n\nOK (skipped=1)\n')
        dex.update(log=log.relative_to(self.repo).as_posix(),logSha256=sha(log.read_bytes()),
                   namedUnittestOutcomes=dict(name=ARTIFACT,bytes=len(raw),sha256=sha(raw)))
        doc=dict(inputSourceMaterial=material,inputSourceFingerprint=fingerprint,gates=rows,
                 metadata=dict(plan['metadata'],dexSelectorRevision=git('rev-parse',head+':tools/qualification/eveos_affected_selection.py')))
        verified='VERIFIED_AFFECTED_SELECTION'; contradicted='CONTRADICTED_AFFECTED_SELECTION'
        def ordinary(body):
            witness=affected_dex_command(self.repo,head,body)
            return witness, (_named_outcomes(self.repo,self.report,body['gates'][1],witness) if witness else None)
        def accepted(body, fresh, *, check_fast=True):
            witness,found=ordinary(body)
            self.assertIsNotNone(witness)
            self.assertEqual(witness['selectionAttestation'],verified)
            self.assertIsNotNone(found); self.assertEqual(found['outcomes'],named['outcomes'])
            self.assertFalse(found['wholeClauseCarried'])
            if check_fast:
                self.assertEqual(affected_dex_selection(self.repo,head,body,witness,fast_command=EVENT_BUS_ARGV),
                                 verified if fresh else contradicted)
        accepted(doc,False,check_fast=False)  # historical no-attestation route
        legacy=deepcopy(doc); legacy['gates'][0]['commandEvidence']=dict(logicalArgv=list(EVENT_BUS_ARGV))
        accepted(legacy,False,check_fast=False)  # argv-only historical form
        attested=deepcopy(doc)
        attested['gates'][0]['commandEvidence']=dict(logicalArgv=list(EVENT_BUS_ARGV),freshSmokes=True,
                                                     ownedRun=self.run.name+':'+str(uuid.uuid4()))
        accepted(attested,True)
        # Reuse the actual plan-only output for the refusal matrix. All Git,
        # source, command, and receipt checks remain real; no gate is executed.
        real_run=subprocess.run
        def replay(argv,*args,**kwargs):
            if (isinstance(argv,list) and '--plan' in argv and
                    str(self.repo/'tools/qualification/eveos_timed_qualification.py') in argv):
                return SimpleNamespace(stdout=json.dumps(plan).encode())
            return real_run(argv,*args,**kwargs)
        with patch('subprocess.run',side_effect=replay):
            for change in ('argv','fresh-false','fresh-integer','missing-fresh','run','extra','npm','dex-argv','parser','selector','route'):
                with self.subTest(change=change):
                    bad=deepcopy(attested); f,d=bad['gates']; evidence=f['commandEvidence']
                    if change=='argv': evidence['logicalArgv'][-1]='--reuse-pass'
                    if change=='fresh-false': evidence['freshSmokes']=False
                    if change=='fresh-integer': evidence['freshSmokes']=1
                    if change=='missing-fresh': evidence.pop('freshSmokes')
                    if change=='run': evidence['ownedRun']='invalid'
                    if change=='extra': evidence['unbound']=True
                    if change=='npm': f['qualificationNpmScript']='test:smoke'
                    if change=='dex-argv': d['commandEvidence']['logicalArgv'][-1]='-v'
                    if change=='parser': d['commandEvidence']['verifiedParserSha256']='c'*64
                    if change=='selector': bad['metadata']['dexSelectorRevision']='0'*40
                    if change=='route': bad['metadata']['affectedClasses']=[]
                    witness,found=ordinary(bad); self.assertIsNone(found)
                    if change not in ('dex-argv','parser','selector'):
                        self.assertIsNotNone(witness)
                        self.assertEqual(witness['selectionAttestation'],contradicted)
                        self.assertEqual(affected_dex_selection(self.repo,head,bad,witness,fast_command=EVENT_BUS_ARGV),contradicted)
                    else:
                        self.assertIsNone(witness)
        accepted(doc,False); accepted(legacy,False); accepted(attested,True)
        from qualification_evidence import parse_report
        manifest=json.loads((self.repo/'tools/qualification/eveos_qualification_manifest.v3.json').read_bytes())
        report=dict(self.doc)
        report.update(attested,expectedGates=2,observedGates=2,executedChecks=2,reusedChecks=0,
                      skippedChecks=[dict(gate=g['id'],reason='not selected by affected profile')
                                     for g in manifest['gates'] if g['id'] not in ('fast','dex-contracts')])
        engineering={}; raw=canonical(report)
        parse_report(self.repo,dict(commit=head,tree=material['tree']),raw,report_path=self.report,engineering=engineering)
        actual=engineering[sha(raw)]
        self.assertEqual(actual['namedDexOutcomes']['outcomes'],named['outcomes'])
        self.assertNotIn('eventBusCaseReceipt',actual)
        self.assertFalse(actual['wholeClauseCarried'])
