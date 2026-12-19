"""Deterministic catalog admission tests, independent of app or browser."""
import hashlib,importlib.util,io,json,sys,tempfile,unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock,patch
HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('fixture_runner',HERE/'run.py')
r=importlib.util.module_from_spec(spec);spec.loader.exec_module(r)
sys.path.insert(0,str(HERE/'storage'))
from eveos_storage_fixture_inputs import INVENTORY, LANES, bind_browser_inputs, browser_scripts, browser_script_phases, check_browser_initialization, input_paths, read_inventory


CORE_PERSIST_OBSERVATIONS = 116


class CatalogTests(unittest.TestCase):
    def setUp(self):self.data,self.ids=r.catalog()
    def test_storage_fixture_refuses_conflicting_and_noncanonical_routes(self):
        for route in ('/probe.js', '/store-seed.js', '/store/42.js', '/audio-unowned.js',
                      '/api/eve-state/modular/synthetic.js', '/module/../unsafe.js',
                      '/module/./unsafe.js', '/module//unsafe.js', '/module/%2E%2E/unsafe.js'):
            with self.subTest(route=route):
                data = read_inventory(r.ROOT)
                data['browserRoutes']['idb'][route] = 'js/synthetic.js'
                with self.assertRaisesRegex(ValueError, 'reserved route|ownership is malformed'):
                    read_inventory(r.ROOT, lambda _: json.dumps(data))
        invalid_source = read_inventory(r.ROOT)
        invalid_source['browserRoutes']['idb']['/idb.js'] = 'js/../noncanonical.js'
        with self.assertRaisesRegex(ValueError,'^Storage fixture script ownership is malformed$'):
            read_inventory(r.ROOT,lambda _:json.dumps(invalid_source))
        for collision in ('ordinary-source', 'cross-group-alias'):
            with self.subTest(collision=collision):
                data = read_inventory(r.ROOT)
                groups = data['browserRoutes']
                unique_route, unique_source = '/core/fixture-collision-control.js', 'js/fixture-collision-control.js'
                groups['core'][unique_route] = unique_source
                self.assertEqual(read_inventory(r.ROOT, lambda _:json.dumps(data)), data)
                del groups['core'][unique_route]
                if collision == 'ordinary-source':
                    groups['core'][unique_route] = groups['modules']['/module/shared.js']
                else:
                    groups['core']['/module/shared.js'] = unique_source
                with self.assertRaisesRegex(ValueError, '^Storage fixture script ownership is malformed$'):
                    read_inventory(r.ROOT, lambda _:json.dumps(data))
        for group, route in (('modules', '/module/api.store.js'), ('settings', '/module/core.js'),
                             ('audio', '/audio-recovery.js'), ('audio', '/audio-mirror.js')):
            with self.subTest(group=group, route=route):
                data = read_inventory(r.ROOT)
                del data['browserRoutes'][group][route]
                with self.assertRaisesRegex(ValueError, 'required routes'):
                    read_inventory(r.ROOT, lambda _: json.dumps(data))
        raw = (r.ROOT / INVENTORY).read_text('utf-8').replace('"browserRoutes": {', '"browserRoutes": null, "browserRoutes": {')
        with self.assertRaisesRegex(ValueError, 'Duplicate storage fixture inventory key'):
            read_inventory(r.ROOT, lambda _: raw)

    def test_light_browser_receipt_seals_named_outcomes_without_claiming_trace(self):
        raw=b'{"rows":[{"name":"owned-probe","pass":true}]}\n'
        digest=hashlib.sha256(raw).hexdigest()
        row=dict(id='storage.browser.fake',adapter='browser',lane='owned',expected=1)
        for instrumented in (False,True):
            def lane(_deps,_source,_case,out,name,*,statement_execution):
                self.assertIs(statement_execution,instrumented)
                (out/(name+'-browser.json')).write_bytes(raw)
                result=dict(rows=[{'name':'owned-probe','pass':True}],node='fixture',
                            playwright='fixture',chromium='fixture')
                if instrumented:
                    result['statementExecution']={'schema':1}
                return result
            with tempfile.TemporaryDirectory() as temp, patch('drive.run_lane',side_effect=lane), patch(
                    'eveos_storage_fixture_inputs.bind_browser_inputs',return_value={'digest':'bound fixture inputs'}):
                root=Path(temp)
                for parent in (root/'scratch',root/'evidence'): parent.mkdir()
                sealed=r.run_fixture(row,r.ROOT,r.ROOT,root/'scratch',root/'evidence',{'commit':'fixture'},
                                     statement_execution=instrumented)
                self.assertEqual(sealed['browserReportSha256'],digest)
                self.assertEqual(sealed.get('executionReportSha256'),digest if instrumented else None)

    def test_native_request_containment_requires_every_owned_phase(self):
        from drive import check_native_request_containment
        labels = ('main', 'cold-restart', 'cold-knowledge-resume', 'cold-audio-interrupt',
                  'cold-audio-resume', 'cold-archive-cold')
        phases = [dict(label=label, continued=3, blocked=0) for label in labels]
        report = dict(initialization=dict(scriptOrder=['/idb.js','/probe.js']),
                      statementExecution=dict(phases=[dict(label=label) for label in labels]),
                      requestContainment=dict(schema=1,scope='intercepted-browser-http',phases=phases))
        check_native_request_containment(report)
        for altered in (phases[:-1], [phases[1], phases[0], *phases[2:]],
                        [dict(phases[0],continued=True), *phases[1:]],
                        [dict(phases[0],continued=2), *phases[1:]],
                        [dict(phases[0],blocked=1), *phases[1:]]):
            with self.subTest(altered=altered), self.assertRaisesRegex(RuntimeError,'containment'):
                check_native_request_containment(dict(report, requestContainment=dict(
                    report['requestContainment'], phases=altered)))

    def test_browser_driver_refuses_duplicate_case_registry_before_startup(self):
        import drive
        duplicate = b'{"store":["one"],"store":["two"]}'
        with patch.object(Path,'read_bytes',return_value=duplicate), patch.object(drive.subprocess,'Popen') as start:
            with self.assertRaisesRegex(ValueError,'Duplicate.*key: store'):
                drive.run_lane(r.ROOT,r.ROOT,Path('must-not-create'),Path('must-not-create'),'store')
        start.assert_not_called()

    def test_browser_driver_refuses_incomplete_or_inconsistent_evidence(self):
        import drive
        source = read_inventory(r.ROOT)
        contracts = json.loads((drive.H/'browser-contracts.json').read_bytes())
        rows = lambda names: [{'name':name,'pass':True} for name in names]
        reload = rows(['reload-no-fixture-pending-reseed','reload-exact-pending-wire-recovered',
                       'reload-conflict-reacquired','reload-no-write','reload-winner-preserved',
                       'reload-journal-still-exact'])
        leaf = hashlib.sha256(b'fixture').hexdigest()
        fp = '1:'+hashlib.sha256(json.dumps([['owned.json',leaf]],separators=(',',':')).encode()).hexdigest()
        scenarios = (
            ('backup',None,None), ('backup','wrong-name','Browser evidence incomplete'),
            ('backup','false-row','Browser evidence incomplete'),
            ('backup','wrong-bytes','Snapshot bytes mismatch'),
            ('store',None,None), ('store','missing-reload','Journal reload/tab evidence incomplete: reload'),
        )
        for lane, defect, error in scenarios:
            with self.subTest(lane=lane,defect=defect), tempfile.TemporaryDirectory() as scratch:
                root=Path(scratch)
                out=root/'result';out.mkdir()
                order=[route for phase in browser_script_phases(source,lane) for route in phase]
                readiness=dict(idb=True,modules=True,probe=True)
                if lane=='store': readiness['store']=True
                report=dict(status='QUALIFIED', rows=rows(contracts[lane]), pageErrors=[],
                            initialization=dict(scriptOrder=order,dependencies=readiness))
                if lane=='backup':
                    report['findings']=[dict(name='exact-backup-fingerprint',fingerprint=fp)]
                else:
                    report.update(reload=dict(status='QUALIFIED',rows=reload),
                                  secondTab=dict(status='QUALIFIED',rows=reload))
                if defect=='wrong-name': report['rows'][0]['name']='unregistered-observation'
                if defect=='false-row': report['rows'][0]['pass']=False
                if defect=='wrong-bytes': report['findings'][0]['fingerprint']='1:'+'0'*64
                if defect=='missing-reload': del report['reload']
                def fixture_server(argv, **kwargs):
                    Path(argv[6]).write_text('{"port":1}',encoding='utf-8')
                    return Mock(poll=lambda:None)
                def browser(argv, *, cwd, **kwargs):
                    if lane=='backup':
                        snapshot=cwd/'snapshot-good';snapshot.mkdir()
                        (snapshot/'owned.json').write_bytes(b'fixture')
                    Path(argv[4]).write_text(json.dumps(report),encoding='utf-8')
                    return Mock(returncode=0)
                with patch.object(drive.subprocess,'Popen',side_effect=fixture_server), \
                     patch.object(drive.subprocess,'run',side_effect=browser), redirect_stdout(io.StringIO()):
                    if error:
                        with self.assertRaisesRegex(RuntimeError,error):
                            drive.run_lane(r.ROOT,r.ROOT,root,out,lane)
                    else:
                        self.assertEqual(drive.run_lane(r.ROOT,r.ROOT,root,out,lane),report)

    def test_storage_indexeddb_order_schema_and_probe_ownership(self):
        for mutate, error in (
            (lambda data: data['browserRoutes']['idb'].pop('/idb.js'), 'IndexedDB entry'),
            (lambda data: data['browserRoutes']['idb'].update({'/idb.js':'js/wrong.js'}), 'IndexedDB entry'),
            (lambda data: data['browserRoutes'].update(idb=dict(reversed(list(data['browserRoutes']['idb'].items())))),
             'IndexedDB entry'),
            (lambda data: data.update(unknown=True), 'owning schema'),
            (lambda data: data['probes'].update({'core-persist':data['probes']['synthetic']}), 'probe ownership'),
            (lambda data: data.update(storeSeed='tools/fixtures/storage/wrong-seed.js'),'probe ownership'),
        ):
            data = read_inventory(r.ROOT)
            mutate(data)
            with self.subTest(error=error,data=data['probes']), self.assertRaisesRegex(ValueError,error):
                read_inventory(r.ROOT,lambda _:json.dumps(data))
        data = read_inventory(r.ROOT)
        self.assertEqual(data['probes']['store'],data['probes']['store-apply'])

    def test_storage_minimum_initializers_and_store_order(self):
        for mutate, message in (
            (lambda data:data['browserRoutes']['core'].pop('/core/storage.runtime.io.js'),'required routes'),
            (lambda data:data['browserRoutes']['modules'].pop('/module/shared.js'),'required routes'),
            (lambda data:data['browserRoutes']['audio'].update({'/audio-extra.js':'js/extra.js'}),'required routes'),
            (lambda data:data['storePaths'].reverse(),'Store owner must follow'),
        ):
            data=read_inventory(r.ROOT)
            mutate(data)
            with self.assertRaisesRegex(ValueError,message):
                read_inventory(r.ROOT,lambda _:json.dumps(data))
        data=read_inventory(r.ROOT)
        modules=data['browserRoutes']['modules']
        codec,full='/module/capture.codec.js','/module/capture.full.js'
        modules[codec],modules[full]=modules[full],modules[codec]
        self.assertEqual(read_inventory(r.ROOT,lambda _:json.dumps(data)),data)

    def test_fixture_route_groups_fail_closed_and_settings_keeps_its_owners(self):
        with self.assertRaisesRegex(ValueError,'must be an object'):
            read_inventory(r.ROOT,lambda _: '[]')
        for field,value in (('storePaths',[]),('browserRoutes',{}),('probes',{})):
            with self.subTest(field=field):
                inventory=read_inventory(r.ROOT)
                inventory[field]=value
                with self.assertRaisesRegex(ValueError,'ownership groups'):
                    read_inventory(r.ROOT,lambda _: json.dumps(inventory))
        inventory=read_inventory(r.ROOT)
        routes={lane:browser_scripts(inventory,lane) for lane in LANES}
        settings=inventory['browserRoutes']['settings']
        for lane,entries in routes.items():
            self.assertEqual(set(entries)&set(settings),set(settings) if lane=='settings' else set())
            self.assertEqual(entries['/probe.js'],inventory['probes'][lane])

    def test_browser_phase_partition_refuses_unassigned_owned_script(self):
        data = read_inventory(r.ROOT)
        bindings = browser_scripts(data,'core-persist')
        self.assertIn('/core/restore-coordinator.js', bindings)
        browser_script_phases(data,'core-persist')
        # A later change to mounted-script composition must not silently
        # leave a served script outside all ordered initialization phases.
        changed = dict(bindings, **{'/fixture-new.js':'js/fixture-new.js'})
        substituted = dict(changed)
        # Probe is unconditionally placed, unlike the filtered core routes.
        # Replacing its binding leaves phase cardinality intact but changes the set.
        del substituted['/probe.js']
        self.assertEqual(len(substituted),len(bindings))
        for invalid in (changed,substituted):
            with patch('eveos_storage_fixture_inputs.browser_scripts',return_value=invalid):
                with self.assertRaisesRegex(ValueError,'script phases differ from owned routes'):
                    browser_script_phases(data,'core-persist')

    def test_browser_initialization_requires_exact_order_for_all_lanes(self):
        data = read_inventory(r.ROOT)
        for lane in LANES:
            with self.subTest(lane=lane):
                order = [route for phase in browser_script_phases(data,lane) for route in phase]
                self.assertEqual(set(order),set(browser_scripts(data,lane)))
                self.assertEqual(order[-1],'/probe.js')
                keys = ['idb','probe']
                if lane != 'core-persist': keys.append('modules')
                if lane in ('core-persist','selection-store','selection-native'): keys.append('core')
                if lane in ('store','store-apply','selection-store','selection-native'): keys.append('store')
                dependencies = dict.fromkeys(keys,True)
                check_browser_initialization(data,lane,dict(scriptOrder=order,dependencies=dependencies))
                swapped = order[:]
                swapped[0],swapped[1] = swapped[1],swapped[0]
                for invalid in (swapped,order[:-1],order+[order[0]]):
                    with self.assertRaisesRegex(RuntimeError,'mounted scripts'):
                        check_browser_initialization(data,lane,dict(scriptOrder=invalid,dependencies=dependencies))
                for invalid in (None,[],{},dict(dependencies,idb=False),dict(dependencies,idb=1),dict(dependencies,unexpected=True)):
                    with self.assertRaisesRegex(RuntimeError,'mounted scripts'):
                        check_browser_initialization(data,lane,dict(scriptOrder=order,dependencies=invalid))
                for invalid in (None,[],{}):
                    with self.subTest(lane=lane,initialization=invalid),self.assertRaises(RuntimeError):
                        check_browser_initialization(data,lane,invalid)
        with self.assertRaisesRegex(ValueError,'Unsupported browser fixture lane'):
            browser_script_phases(data,'unknown')

    def test_browser_obligation_binds_committed_routes_and_runner(self):
        lane = 'selection-store'
        manifest = r.ROOT/INVENTORY
        paths = input_paths(read_inventory(r.ROOT),lane)
        changed = 'js/modules/core/storage.load.js'
        self.assertIn(changed,paths)
        self.assertNotIn('tools/fixtures/storage/settings-probe.js',paths)
        with tempfile.TemporaryDirectory(prefix='fixture-input-test-') as tmp:
            repo = Path(tmp).resolve()
            r.git(repo,'init','-q')
            for filename in paths:
                target = repo/filename
                target.parent.mkdir(parents=True,exist_ok=True)
                target.write_bytes(manifest.read_bytes() if filename==INVENTORY else b'initial\n')
            def commit():
                r.git(repo,'add','.')
                r.git(repo,'-c','user.name=Fixture','-c','user.email=fixture@example.invalid',
                      'commit','-qm','fixture inputs')
                return r.git(repo,'rev-parse','HEAD').decode().strip()
            first = commit()
            first_binding = bind_browser_inputs(repo,first,lane,r.git)
            (repo/changed).write_bytes(b'different\n')
            self.assertEqual(first_binding,bind_browser_inputs(repo,first,lane,r.git))
            second = commit()
            self.assertNotEqual(first_binding['sha256'],bind_browser_inputs(repo,second,lane,r.git)['sha256'])

            def redirected_git(path, *args):
                raw=r.git(path,*args)
                if args[0]=='ls-tree':
                    return raw.replace(b'100644 blob ',b'120000 blob ',1)
                return raw

            with self.assertRaisesRegex(ValueError,'not a regular Git blob'):
                bind_browser_inputs(repo,second,lane,redirected_git)
            (repo/changed).unlink()
            with self.assertRaisesRegex(ValueError,'absent from the source snapshot'):
                bind_browser_inputs(repo,commit(),lane,r.git)

    def test_unique(self):self.assertEqual(len(self.ids),19)
    def test_browser(self):self.assertEqual(sum(x['expected'] for x in r.plan(self.data,self.ids,'browser')),506)
    def test_all(self):
        actual = [row['id'] for row in r.plan(self.data, self.ids, 'all')]
        self.assertEqual(len(actual), 18)
        self.assertEqual(actual, self.data['profiles']['all'])
    def test_strict_selection(self):self.assertIn('storage.selection.conditional',self.data['profiles']['all']);self.assertNotIn('storage.selection.characterize',self.data['profiles']['all'])
    def test_quick_selection(self):
        self.assertIn('storage.selection.conditional',self.data['profiles']['quick'])
        self.assertNotIn('storage.selection.characterize',self.data['profiles']['quick'])
        self.assertCountEqual([row['id'] for row in r.plan(self.data,self.ids,'quick')], [
            'storage.selection.conditional','storage.profile.small','storage.consumers',
            'storage.selection.review','storage.selection.commit'])
    def test_capability(self):self.assertEqual({x['id'] for x in r.plan(self.data,self.ids,capabilities=['reload'])},{'storage.browser.store'})
    def test_dedup(self):
        expected = self.data['profiles']['browser']
        overlap = 'storage.browser.store'
        self.assertIn(overlap, expected)
        actual = r.plan(self.data, self.ids, 'browser', [overlap])
        self.assertEqual([row['id'] for row in actual], expected)
    def test_settings(self):
        self.assertEqual([(x['id'],x['expected']) for x in r.plan(self.data,self.ids,capabilities=['settings-consumers'])],[('storage.browser.settings',31)])
    def test_target_review(self):
        self.assertEqual([(x['id'],x['expected']) for x in r.plan(self.data,self.ids,capabilities=['target-review'])],[('storage.selection.review',22)])
        self.assertIn('storage.selection.review',self.data['profiles']['quick'])
    def test_reviewed_commit(self):
        self.assertEqual([(x['id'],x['expected']) for x in r.plan(self.data,self.ids,capabilities=['reviewed-commit'])],[('storage.selection.commit',26)])
    def test_selection_journal(self):
        self.assertEqual([(x['id'],x['expected']) for x in r.plan(self.data,self.ids,capabilities=['selection-journal'])],[('storage.browser.selection',52)])
    def test_actual_store_selection(self):
        self.assertEqual([(x['id'],x['expected']) for x in r.plan(self.data,self.ids,capabilities=['actual-store-selection'])],[('storage.browser.selection-store',155)])
    def test_integrated_store_owner(self):
        self.assertEqual([(x['id'],x['expected']) for x in r.plan(self.data,self.ids,capabilities=['integrated-store-owner-durability'])],[('storage.browser.selection-store',155)])
    def test_reviewed_full_replacement(self):
        self.assertEqual([(x['id'],x['expected']) for x in r.plan(self.data,self.ids,capabilities=['reviewed-full-replacement'])],[('storage.browser.selection-store',155)])
    def test_mirror_and_settlement_fence(self):
        self.assertEqual([(x['id'],x['expected']) for x in r.plan(self.data,self.ids,capabilities=['audioflix-indexed-mirror-witness'])],[('storage.browser.selection-store',155)])
        self.assertEqual([(x['id'],x['expected']) for x in r.plan(self.data,self.ids,capabilities=['selection-settlement-fence'])],[('storage.browser.selection',52)])
    def test_legacy_mirror_and_owner_preflight(self):
        for capability in ('audioflix-legacy-mirror-witness','audioflix-owner-preflight'):
            self.assertEqual([(x['id'],x['expected']) for x in r.plan(self.data,self.ids,capabilities=[capability])],[('storage.browser.selection-store',155)])
    def test_combined_audioflix_recovery(self):
        self.assertEqual([(x['id'],x['expected']) for x in r.plan(self.data,self.ids,capabilities=['audioflix-combined-recovery-witness'])],[('storage.browser.selection-store',155)])
    def test_core_persistence(self):
        self.assertEqual([(x['id'],x['expected']) for x in r.plan(self.data,self.ids,capabilities=['core-persistence'])],[('storage.browser.core-persist',CORE_PERSIST_OBSERVATIONS)])
    def test_core_library_hydration(self):
        self.assertEqual([(x['id'],x['expected']) for x in r.plan(self.data,self.ids,capabilities=['core-library-hydration'])],[('storage.browser.core-persist',CORE_PERSIST_OBSERVATIONS)])
    def test_owner_durability_witness(self):
        self.assertEqual([(x['id'],x['expected']) for x in r.plan(self.data,self.ids,capabilities=['owner-durability-witness'])],[('storage.browser.core-persist',CORE_PERSIST_OBSERVATIONS)])
    def test_owner_flush(self):
        self.assertEqual([(x['id'],x['expected']) for x in r.plan(self.data,self.ids,capabilities=['owner-flush-acknowledgement'])],[('storage.browser.core-persist',CORE_PERSIST_OBSERVATIONS)])
        self.assertEqual([(x['id'],x['expected']) for x in r.plan(self.data,self.ids,capabilities=['reviewed-owner-flush'])],[('storage.browser.selection',52)])
    def test_unknown(self):
        with self.assertRaisesRegex(ValueError,'UNKNOWN_FIXTURE'):r.plan(self.data,self.ids,names=['unknown'])
    def _committed_catalog(self, root):
        source=root/'source'; path=source/'tools/fixtures/catalog.json'
        path.parent.mkdir(parents=True); path.write_text(json.dumps(self.data),encoding='utf-8')
        r.git(source,'init','-q'); r.git(source,'add','.')
        r.git(source,'-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','Catalog')
        return source,path
    def test_heavy(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp).resolve(); source,_=self._committed_catalog(root)
            with patch.object(r,'run_fixture',return_value={'status':'PASS'}) as child, redirect_stdout(io.StringIO()):
                with self.assertRaisesRegex(ValueError,'HEAVY_OPT_IN_REQUIRED'):
                    r.execute(('performance',(),()),root/'refused',None,False,source=source)
                child.assert_not_called(); self.assertFalse((root/'refused').exists())
                self.assertEqual(r.execute(('performance',(),()),root/'allowed',None,True,source=source),0)
                self.assertEqual(list(r.read(root/'allowed/summary.json')['results']),self.data['profiles']['performance'])
    def test_run_selection_uses_same_committed_catalog_as_terminal_receipt(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp).resolve(); self.assertEqual(len(r.plan(self.data,self.ids,'context')),2)
            self.data['profiles']['context']=['storage.consumers']
            source,path=self._committed_catalog(root); execute=r.execute
            with patch.object(r,'execute',side_effect=lambda *a,**kw:execute(*a,source=source,**kw)), \
                    patch.object(r,'run_fixture',return_value={'status':'PASS'}) as child, redirect_stdout(io.StringIO()), \
                    patch.object(sys,'argv',['run.py','run','--profile','context','--out',str(root/'output')]):
                self.assertEqual(r.main(),0)
                self.assertEqual([call.args[0]['id'] for call in child.call_args_list],['storage.consumers'])
            final=r.read(root/'output/summary.json')
            self.assertEqual(list(final['results']),['storage.consumers'])
            self.assertEqual(final['catalogSha256'],hashlib.sha256(r.git(source,'show','HEAD:tools/fixtures/catalog.json')).hexdigest())
            with patch.object(r,'run_fixture') as child:
                path.write_text('{}',encoding='utf-8')
                with self.assertRaisesRegex(ValueError,'SOURCE_NOT_CLEAN'):
                    r.execute(('context',(),()),root/'dirty',None,False,source=source)
                child.assert_not_called(); self.assertFalse((root/'dirty').exists())
                r.git(source,'add','.'); r.git(source,'-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','Invalid catalog')
                with self.assertRaises((ValueError,KeyError)):
                    r.execute(('context',(),()),root/'invalid',None,False,source=source)
                child.assert_not_called(); self.assertFalse((root/'invalid').exists())
    def test_internal_output(self):
        with self.assertRaisesRegex(ValueError,'OUTPUT_MUST_BE_EXTERNAL'):r.external_output(r.ROOT,r.ROOT/'output')
    def test_duplicate_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'catalog.json';self.data['fixtures'].append(self.data['fixtures'][0]);p.write_text(json.dumps(self.data))
            with self.assertRaisesRegex(ValueError,'DUPLICATE_FIXTURE_ID'):r.catalog(p)
    def test_both_catalog_readers_refuse_duplicate_fields(self):
        sys.path.insert(0,str(r.ROOT/'tools/qualification'))
        try:
            from eveos_affected_selection import storage_fixture_impact
        finally:
            sys.path.pop(0)
        path = HERE/'catalog.json'
        raw = path.read_bytes()
        seed = b'"schema": 1,'
        nested = b'"adapter": "browser",'
        self.assertEqual(raw.count(seed),1)
        self.assertIn(nested,raw)
        source = str(path.relative_to(r.ROOT).as_posix())
        planned = lambda: storage_fixture_impact([source],r.ROOT)
        self.assertEqual((len(r.catalog()[1]),len(planned())),(19,10))
        self.assertEqual(len(storage_fixture_impact(['tools/fixtures/fixture_catalog_reader.py'],r.ROOT)),10)
        read = Path.read_bytes
        for sample in (raw.replace(seed,seed+seed,1),
                       raw.replace(seed,b'"schema": 2,'+seed,1),
                       raw.replace(nested,nested+nested,1)):
            with patch.object(Path,'read_bytes',lambda p:sample if p==path else read(p)):
                for consumer in (r.catalog,planned):
                    with self.assertRaisesRegex(ValueError,'DUPLICATE_CATALOG_FIELD'):
                        consumer()

    def test_context_profile(self):
        self.assertEqual([x['id'] for x in r.plan(self.data,self.ids,'context')],['engineering.context.inventory','storage.consumers'])
    def test_context_inventory(self):
        from context_inventory import inventory_from_tree
        oid='a'*40;commit='b'*40
        names=['docs/example.md','tools/smoke/example.js','tools/qualification/example.py','tests/example.js','tools/fixtures/example.py','data/private.md','tools/X/data/secret.md','tools/X/runtime/secret.md','tools/X/node_modules/test.md']
        raw=b''.join(('100644 blob '+oid+'\t'+n+'\0').encode() for n in names)
        result=inventory_from_tree(raw,commit)
        self.assertEqual(result['counts'],dict.fromkeys(('docs','tests','smokes','qualification','fixtures'),1))
        self.assertNotIn('secret',json.dumps(result))
    def test_context_duplicate_and_symlink(self):
        from context_inventory import inventory_from_tree
        blob=('100644 blob '+'a'*40+'\tdocs/example.md\0').encode()
        with self.assertRaisesRegex(ValueError,'CONTEXT_TREE_IDENTITY'):inventory_from_tree(blob*2,'b'*40)
        link=('120000 blob '+'a'*40+'\tdocs/example.md\0').encode()
        self.assertEqual(inventory_from_tree(link,'b'*40)['counts']['docs'],0)
    def test_existing_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError,'OUTPUT_ALREADY_EXISTS'):r.external_output(r.ROOT,Path(tmp))
if __name__=='__main__':unittest.main(verbosity=2)
