"""Scoped facade gate: mock IO contracts and real HTTP/writer startup cases."""
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from modular_storage_facade_smoke import install_scope, payload, request_json
ROOT=Path(__file__).resolve().parents[2]
if '--case' not in sys.argv:
    from modular_storage_scoped_merge_smoke import project, merge
    install_scope(ROOT)
    from server_modules.eve_state_store_transaction import scan, StaleGeneration
    from server_modules.eve_state_store_transaction_facade import FullStoreFacade
    from server_modules.eve_state_store_paths import resolve_store_target


def paths(root):
    return root/'tabs'/'main', root/'tabs'/'main'/'cards'/'Fixture', root/'tabs'/'other'


def fixture(label='old'):
    value=payload(label)
    value['bookmarks']['links'].extend([
        {'id':'extra-a','title':'Extra','url':'https://example.invalid/extra','workspace':'main','category':'Fixture'},
        {'id':'sibling-a','title':'Sibling','url':'https://example.invalid/sibling','workspace':'main','category':'Sibling'},
        {'id':'shared-a','title':'Shared','url':'https://example.invalid/shared','workspace':'other','category':'Fixture'}])
    value['audioflix']['music']=[{'id':'music-fixture'}]
    return value


class HelperContracts(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()/'store';self.settings=self.root.parent/'settings.json'
        self.tab,self.card,self.other=paths(self.root)
        stub=types.ModuleType('server_modules.eve_state_store_layers');stub.extract_layer_state=project;stub.merge_layer_state=merge
        ctx=patch.dict(sys.modules,{'server_modules.eve_state_store_layers':stub});ctx.start();self.addCleanup(ctx.stop)
        def read(root):return json.loads((root/'_meta'/'state.json').read_text(encoding='utf8'))
        def write(root,state,progress):
            (root/'_meta').mkdir(parents=True);(root/'_meta'/'state.json').write_text(json.dumps(state),encoding='utf8')
            for ws,cat in [('main','Fixture'),('main','Sibling'),('other','Other'),('other','Fixture')]:
                tab=root/'tabs'/ws;card=tab/'cards'/cat; (card/'entries').mkdir(parents=True)
                (tab/'tab.json').write_text(json.dumps({'schema':'eveos.tab.v1','id':ws}),encoding='utf8')
                (card/'card.json').write_text(json.dumps({'schema':'eveos.card.v2','workspaceId':ws,'categoryName':cat}),encoding='utf8')
                for link in state['bookmarks']['links']:
                    if (link['workspace'],link['category'])==(ws,cat):
                        (card/'entries'/(link['id']+'.json')).write_text(json.dumps({'schema':'eveos.bookmark.v1','bookmark':link}),encoding='utf8')
            return {'ok':True}
        self.kwargs=dict(default=self.root,settings=self.settings,resolve_target=resolve_store_target,load_settings=lambda:(self.root,False),read=read,write=write,status=lambda root:{'path':str(root)},lock=threading.RLock(),scoped_enabled=True)
        self.facade=FullStoreFacade(**self.kwargs);self.facade.startup();self.facade.save(fixture(),expected=self.facade.load()[1]['generation'])
    def select(self,path):self.facade.switch(path);return self.facade.load()
    def test_scope_epoch_and_alias(self):
        full,t=self.facade.load();tab,a=self.select(self.tab);card,b=self.select(self.card/'entries')
        self.assertEqual(len(tab['bookmarks']['links']),3);self.assertEqual(len(card['bookmarks']['links']),2)
        self.assertEqual(self.facade.selected()['requestedPath'],str(self.card))
        self.assertEqual(json.loads(self.settings.read_text())['activePath'],str(self.root))
        for token in (t,a):self.assertRaises(StaleGeneration,self.facade.save,card,expected=token['generation'])
        self.select(self.tab/'cards');self.select(self.card)
        self.assertRaises(StaleGeneration,self.facade.save,card,expected=b['generation'])
        self.assertFalse(any(self.root.rglob('*.dex-lock')))
    def test_scope_merge_and_valid_deletion(self):
        base,_=self.facade.load();state,status=self.select(self.card)
        state['bookmarks']['links'].pop();state['bookmarks']['links'][0]['title']='changed'
        self.facade.save(state,expected=status['generation']);loaded,_=self.facade.load();self.assertEqual(len(loaded['bookmarks']['links']),1)
        full,_=self.select(self.root);self.assertEqual(len(full['bookmarks']['links']),4)
        self.assertEqual(full['audioflix'],base['audioflix']);self.assertEqual(full['knowledge'],base['knowledge']);self.assertEqual(full['bookmarks']['config'],base['bookmarks']['config'])
        self.assertEqual([r for r in full['bookmarks']['links'] if r['workspace']=='other'],[r for r in base['bookmarks']['links'] if r['workspace']=='other'])
    def test_scoped_save_scan_budget_and_external_mutation(self):
        from server_modules import eve_state_store_transaction as core
        state,status=self.select(self.card);state['bookmarks']['links'][0]['title']='changed'
        with patch.object(core,'scan',wraps=core.scan) as scans:
            self.facade.save(state,expected=status['generation'])
        self.assertEqual(scans.call_count,9)
        state,status=self.facade.load();original=self.facade.read_raw
        def mutate(copy):
            value=original(copy)
            (self.root/'external.txt').write_text('external',encoding='utf8')
            return value
        with patch.object(self.facade,'read_raw',side_effect=mutate):
            self.assertRaisesRegex(ValueError,'Active store changed during read',self.facade.save,state,expected=status['generation'])
        self.assertEqual((self.root/'external.txt').read_text(),'external')
        self.assertFalse(self.facade.service.txn.control.exists())

    def test_scope_payload_collision_and_global_edit(self):
        state,status=self.select(self.card);before=scan(self.root)
        state['bookmarks']['links'][0]['id']='shared-a';self.assertRaises(ValueError,self.facade.save,state,expected=status['generation'])
        state,_=self.facade.load();state['knowledge']['scopedStorage']['test']='unsafe';self.assertRaises(ValueError,self.facade.save,state,expected=status['generation'])
        self.assertEqual(scan(self.root),before)
    def test_unknown_files_hold(self):
        for opaque in (self.card/'opaque.bin',self.other/'opaque.bin'):
            opaque.write_bytes(b'preserve');state,status=self.select(self.card);before=scan(self.root)
            self.assertRaises(ValueError,self.facade.save,state,expected=status['generation']);self.assertEqual(scan(self.root),before);self.assertEqual(opaque.read_bytes(),b'preserve');opaque.unlink()
    def test_missing_selection_no_widening(self):
        state,status=self.select(self.card);shutil.rmtree(self.card)
        for fn in (self.facade.load,self.facade.poll,lambda:self.facade.save(state,expected=status['generation'])):self.assertRaises((ValueError,FileNotFoundError),fn)
    def test_invalid_metadata_no_selection(self):
        (self.card/'card.json').write_text(json.dumps({'workspaceId':'main','categoryName':'Fixture'}))
        before=self.facade.load()[1]['generation'];self.assertRaises(ValueError,self.facade.switch,self.card)
        self.assertEqual(self.facade.load()[1]['generation'],before)
    def test_duplicate_scope_identity_held(self):
        duplicate=self.root/'tabs'/'duplicate';shutil.copytree(self.tab,duplicate)
        self.assertRaises(ValueError,self.facade.switch,self.tab)
        shutil.rmtree(duplicate);duplicate=self.tab/'cards'/'duplicate';shutil.copytree(self.card,duplicate)
        self.assertRaises(ValueError,self.facade.switch,self.card)
        self.assertEqual(self.facade.selected()['layer'],'store')
    def test_failed_scoped_settings_persistence(self):
        state,status=self.select(self.tab);saved=self.settings.read_bytes()
        with patch('server_modules.eve_state_store_transaction_facade.os.replace',side_effect=OSError('injected')):
            self.assertRaises(OSError,self.facade.switch,self.card)
        self.assertEqual(self.settings.read_bytes(),saved);self.assertEqual(self.facade.load()[1]['generation'],status['generation'])
    def test_unrelated_order_rejection(self):
        base,_=self.facade.load();scope=dict(layer='card',workspace_id='main',category_name='Fixture');state=project(base,**scope)
        from server_modules.eve_state_store_scoped_merge import merge_scoped_state
        def reorder(b,i,**s):
            result=merge(b,i,**s);result['bookmarks']['links'].reverse();return result
        self.assertRaises(ValueError,merge_scoped_state,base,state,**scope,extract=project,merge=reorder)



    def test_peer_settings_switch_holds_stale_facade(self):
        peer=FullStoreFacade(**self.kwargs);peer.startup();state,status=peer.load();before=scan(self.root)
        self.select(self.card)
        for fn in (peer.load,peer.poll,peer.root,peer.selected,lambda:peer.save(state,expected=status['generation']),lambda:peer.switch(self.root)):
            self.assertRaises(ValueError,fn)
        self.assertEqual(scan(self.root),before)
        self.assertEqual(self.facade.selected()['layer'],'card')
    def test_same_selection_republication_rotates_shared_witness(self):
        self.select(self.root);peer=FullStoreFacade(**self.kwargs);peer.startup();old=self.settings.read_bytes()
        self.select(self.root);self.assertNotEqual(old,self.settings.read_bytes());self.assertRaises(ValueError,peer.load)
    def test_same_bytes_settings_replacement_holds(self):
        self.select(self.root);old=self.settings.read_bytes();replacement=self.settings.with_suffix('.replacement')
        replacement.write_bytes(old);os.replace(replacement,self.settings)
        self.assertRaises(ValueError,self.facade.load);self.assertRaises(ValueError,self.facade.poll)
    def test_external_corrupt_settings_hold(self):
        self.select(self.card);state,status=self.facade.load();before=scan(self.root)
        self.settings.write_text('{',encoding='utf8')
        self.assertRaises(ValueError,self.facade.save,state,expected=status['generation']);self.assertEqual(scan(self.root),before)
    def test_settings_lock_excludes_peer_and_releases_after_death(self):
        from server_modules.eve_state_store_transaction import root_lock, BusyError
        marker=self.root.parent/'settings-owner-ready'
        bootstrap='import sys;from pathlib import Path;sys.path.insert(0,sys.argv[1]);from server_modules.eve_state_store_transaction import root_lock;root=Path(sys.argv[2]);marker=Path(sys.argv[3]);\nwith root_lock(root):\n marker.write_text("ready");sys.stdin.read()'
        # Only the transaction module is needed in this synthetic peer. Stub package init.
        bootstrap=bootstrap.replace('from server_modules.eve_state_store_transaction import root_lock;','import types;pkg=types.ModuleType("server_modules");pkg.__path__=[str(Path(sys.argv[1])/"server_modules")];sys.modules["server_modules"]=pkg;from server_modules.eve_state_store_transaction import root_lock;')
        child=subprocess.Popen([sys.executable,'-I','-B','-c',bootstrap,str(ROOT),str(self.settings),str(marker)],stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
        try:
            deadline=time.monotonic()+15
            while not marker.exists() and child.poll() is None and time.monotonic()<deadline:time.sleep(.025)
            self.assertTrue(marker.exists(),'Peer lock not acquired')
            with self.assertRaises(BusyError):
                with root_lock(self.settings,timeout=.1):pass
            with ThreadPoolExecutor(max_workers=1) as pool:
                work=pool.submit(self.facade.load)
                try:
                    with self.assertRaises(FuturesTimeoutError):work.result(timeout=.15)
                    self.assertFalse(work.done(), "Operation completed while peer held settings lock")
                finally:
                    child.kill();child.wait(timeout=10)
                self.assertEqual(len(work.result(timeout=15)[0]['bookmarks']['links']),5)
        finally:
            if child.poll() is None:child.kill();child.wait(timeout=10)
            child.stdin.close();child.stderr.close()

def actual_case(source,case,mode):
    assert Path.cwd().resolve()==case and source not in case.parents
    install_scope(source);os.environ['EVEOS_STORAGE_TRANSACTION_GATE']='1';os.environ['EVEOS_STORAGE_SCOPED_GATE']='1'
    from server_modules import eve_state_store_transaction as core, eve_state_store_io_write as wr, eve_state_store_runtime as rt
    from server_modules.eve_state_store_session import save_store_settings
    scan=core.scan
    root=case/'data'/'modular-state';settings=root.parent/'modular-store-settings.json';root.parent.mkdir()
    def write(target,state):
        meta,tabs=target/'_meta',target/'tabs'
        assert wr.write_modular_state_full(state,store_root=target,meta_dir=meta,tabs_dir=tabs,format_version=1,
            ensure_clean_store=lambda:rt.ensure_clean_store(target,meta,tabs),collect_status=lambda:rt.collect_status(target))['ok']
    initial=fixture()
    if mode=='pins':initial['bookmarks']['links'][0]['pinned']=True
    if mode=='api':
        initial['bookmarks']['config']['futureExtension']={'enabled': True}
        for record in initial['bookmarks']['links']:
            if record['id'] in ('old-a','sibling-a','old-b'):
                record['futureExtension']={'rules':[{'enabled': True,'weight': 1}]}
    write(root,initial)
    def find(parent,name,field,value):return next(p.parent for p in parent.rglob(name) if json.loads(p.read_text(encoding='utf8')).get(field)==value)
    tab=find(root,'tab.json','id','main');card=find(tab,'card.json','categoryName','Fixture');other=find(root,'tab.json','id','other')
    if mode not in ('api','settings','detached','pins'):
        save_store_settings(root.parent,settings,1,root,requested_path=card)
        if mode=='missing':shutil.rmtree(card)
        else:
            tx=core.Transaction(root);tx.control.mkdir();changed=copy.deepcopy(initial);changed['bookmarks']['links'][0]['title']='new generation';write(tx.stage,changed);tx.write_plan(tx.snapshot(root),tx.snapshot(tx.stage));root.rename(tx.backup)
            if mode=='new-promoted':tx.stage.rename(root)
    settings_before=settings.read_bytes() if settings.exists() else None
    from server_modules import eve_state_store as api
    assert Path(api.__file__).resolve()==source/'server_modules'/'eve_state_store.py'
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            if not api.handle_get_request(self,self.path,{}):self.send_error(404)
        def do_POST(self):
            if not api.handle_post_request(self,self.path):self.send_error(404)
    with ThreadingHTTPServer(('127.0.0.1',0),Handler) as server:
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        def req(path,body=None,token=None):
            return request_json(server.server_port,path,body,token,representation='2' if mode=='detached' else None)
        def expect(code,path,body=None,token=None):
            got,value=req(path,body,token);assert got==code,(path,got,value);return value
        def select(path):return expect(200,'path',{'path':str(path)},expect(200,'load')['status']['generation'])
        try:
            if mode=='missing':
                expect(503,'load');expect(503,'status');expect(503,'save',initial,'absent');assert settings.read_bytes()==settings_before
            elif mode in ('old-moved','new-promoted'):
                loaded=expect(200,'load');links=loaded['state']['bookmarks']['links'];assert len(links)==2
                assert next(r['title'] for r in links if r['id']=='old-a')==('old' if mode=='old-moved' else 'new generation')
                assert settings.read_bytes()==settings_before and not tx.control.exists() and loaded['status']['generation'].startswith('v3:')
            elif mode=='settings':
                full=expect(200,'load');initial_token=full['status']['generation'];before=scan(root)
                # A separate real facade process switches away and back under the shared settings lock.
                peer_code='import sys;from pathlib import Path;sys.path.insert(0,sys.argv[1]);from modular_storage_facade_smoke import install_scope;install_scope(Path(sys.argv[2]));from server_modules import eve_state_store as api;api.set_active_store_root(Path(sys.argv[3]));api.set_active_store_root(Path(sys.argv[4]));print("PEER_SETTINGS_SWITCH_PASS")'
                result=subprocess.run([sys.executable,'-I','-B','-c',peer_code,str(Path(__file__).resolve().parent),str(source),str(card),str(root)],cwd=case,env=os.environ.copy(),capture_output=True,text=True,timeout=40)
                assert result.returncode==0 and 'PEER_SETTINGS_SWITCH_PASS' in result.stdout,(result.stdout,result.stderr)
                expect(503,'load');expect(503,'status');expect(503,'save',full['state'],initial_token);expect(503,'path',{'path':str(root)})
                assert scan(root)==before
                assert json.loads(settings.read_text(encoding='utf8'))['activePath']==str(root)
                # Restart obtains a new selection epoch and observes the unchanged datapack.
                restart_code='import sys;from pathlib import Path;sys.path.insert(0,sys.argv[1]);from modular_storage_facade_smoke import install_scope;install_scope(Path(sys.argv[2]));from server_modules import eve_state_store as api;assert api.get_active_store_root()==Path(sys.argv[3]);assert len(api.read_modular_state()["bookmarks"]["links"])==5;print("PEER_RESTART_PASS")'
                result=subprocess.run([sys.executable,'-I','-B','-c',restart_code,str(Path(__file__).resolve().parent),str(source),str(root)],cwd=case,env=os.environ.copy(),capture_output=True,text=True,timeout=40)
                assert result.returncode==0 and 'PEER_RESTART_PASS' in result.stdout,(result.stdout,result.stderr)
                assert scan(root)==before
            elif mode=='pins':
                initial_state=expect(200,'load')['state'];pins_path=root/'_meta'/'pins.json'
                assert initial_state['bookmarks']['pins']==[], 'Explicit empty pins revived a legacy bookmark flag'
                pins_path.unlink()
                absent=expect(200,'load')
                assert [p['targetId'] for p in absent['state']['bookmarks']['pins']]==['old-a']
                represented=copy.deepcopy(absent['state'])
                pins=[
                    {'id':'card-pin','targetType':'card','targetId':'main::Fixture','scopeType':'tab','order':0},
                    {'id':'folder-pin','targetType':'folder','targetId':'main::Fixture::folder-a','scopeType':'card','order':1},
                    {'id':'bookmark-pin','targetType':'bookmark','targetId':'old-a','scopeType':'folder','order':2},
                ]
                represented['bookmarks']['folders']['main::Fixture']={'nodes':[{'id':'folder-a','name':'Witness',
                    'parentId':None,'order':0,'createdAt':'2026-01-01T00:00:00Z','updatedAt':'2026-01-01T00:00:00Z'}]}
                represented['bookmarks']['pins']=pins
                expect(200,'save',represented,absent['status']['generation'])
                full=expect(200,'load')
                assert full['state']['bookmarks']['pins']==pins
                assert json.loads(pins_path.read_bytes())['pins']==pins
                select(card);scoped=expect(200,'load')
                assert scoped['state']['bookmarks']['pins']==pins
                before=scan(root);dangling=copy.deepcopy(scoped['state'])
                dangling['bookmarks']['folders']={}
                code,refused=req('save',dangling,scoped['status']['generation'])
                assert code!=200 and 'Folder Quick Pin target' in refused.get('error',''),refused
                assert scan(root)==before and expect(200,'load')['status']['generation']==scoped['status']['generation']
                scoped['state']['bookmarks']['links'][0]['title']='scope edit with three canonical pins'
                expect(200,'save',scoped['state'],scoped['status']['generation'])
                select(root);full=expect(200,'load')
                assert full['state']['bookmarks']['pins']==pins
                exact=pins_path.read_bytes();pins_path.write_bytes(b'{"schema":"unsupported","pins":[]}')
                assert req('load')[0]!=200
                pins_path.write_bytes(exact)
                assert expect(200,'load')['state']['bookmarks']['pins']==pins
                select(card);remove=expect(200,'load')
                remove['state']['bookmarks']['folders']={}
                remove['state']['bookmarks']['pins']=[{**pin,'order':i} for i,pin in enumerate((pins[0],pins[2]))]
                expect(200,'save',remove['state'],remove['status']['generation'])
                assert [p['id'] for p in expect(200,'load')['state']['bookmarks']['pins']]==['card-pin','bookmark-pin']
                # Read-only compatibility for an already orphaned historical pin.
                pins_path.write_text(json.dumps({'schema':'eveos.quick-pins.v1','pins':pins}),encoding='utf8')
                prior=expect(200,'load');before=scan(root)
                retarget=copy.deepcopy(prior['state']);retarget['bookmarks']['pins'][1]['targetId']='main::Fixture::other-folder'
                assert req('save',retarget,prior['status']['generation'])[0]!=200 and scan(root)==before
                prior['state']['bookmarks']['links'][0]['title']='unrelated edit, historical orphan retained'
                expect(200,'save',prior['state'],prior['status']['generation'])
                assert expect(200,'load')['state']['bookmarks']['pins']==pins
            elif mode=='detached':
                from server_modules.eve_state_store_detached import FIELD, FILENAME, exact_wire
                from server_modules.eve_state_store_layers import extract_layer_state
                full=expect(200,'load');legacy=full['state'];token=full['status']['generation']
                sidecar=root/'_meta'/FILENAME
                assert legacy['metadata']['version']==1 and FIELD not in legacy and not sidecar.exists()

                old_backup=case/'legacy-before-upgrade'
                snapshot=expect(200,'backup-layer',{'mode':'exact-snapshot-v1','layer':'store',
                    'destinationPath':str(old_backup),'overwrite':False},token)
                represented=copy.deepcopy(legacy)
                represented['metadata']['version']=2
                represented[FIELD]={}
                expect(200,'save',represented,token)
                full=expect(200,'load');token=full['status']['generation'];before=scan(root)
                assert full['state']['metadata']['version']==2 and full['state'][FIELD]=={} and sidecar.is_file()
                for old_read in (None,'1','3'):
                    code,refused=request_json(server.server_port,'load',representation=old_read)
                    assert code==409 and refused['code']=='STORE_REPRESENTATION_UNSUPPORTED' and 'state' not in refused
                restore={'mode':'exact-snapshot-v1','layer':'store','sourcePath':str(old_backup),
                    'sourceFingerprint':snapshot['sourceFingerprint'],'replaceExisting':True}
                assert expect(400,'import-layer',restore,token)['code']=='SNAPSHOT_HELD'
                assert scan(root)==before and expect(200,'load')['status']['generation']==token
                assert extract_layer_state(full['state'],'store')[FIELD]=={}
                assert FIELD not in extract_layer_state(full['state'],'card',workspace_id='main',category_name='Fixture')

                invalid=[legacy]
                for version,value in ((2,None),(2,[]),(3,{}),(1,{}),(2,{'main':{'constructor':1}})):
                    candidate=copy.deepcopy(represented);candidate['metadata']['version']=version;candidate[FIELD]=value;invalid.append(candidate)
                omitted=copy.deepcopy(represented);omitted.pop(FIELD);invalid.append(omitted)
                for candidate in invalid:
                    assert req('save',candidate,token)[0]!=200
                    assert scan(root)==before and expect(200,'load')['status']['generation']==token
                try:write(root,legacy)
                except ValueError as error:assert 'version-aware Store' in str(error),str(error)
                else:raise AssertionError('Legacy in-place writer reached the v2 root')
                assert scan(root)==before

                represented[FIELD]={'main':[{'kind':'folder','id':'detached-proof','folder':{'rootId':'root',
                    'nodes':[{'id':'root','parentId':None}], 'links':[]},'extension':{'on':True,'count':1,'ordered':[False,0,3.25]}}]}
                expect(200,'save',represented,token)
                observed=expect(200,'load')['state'];wire=exact_wire(represented[FIELD]);persisted=sidecar.read_bytes()
                assert exact_wire(observed[FIELD])==wire
                live=expect(200,'load');token=live['status']['generation'];before=scan(root)
                service=api._TRANSACTION_FACADE.service;write_stage=service.write_raw
                def lose_stage(target,state,progress):
                    result=write_stage(target,state,progress)
                    staged=target/'_meta'/FILENAME;record=json.loads(staged.read_bytes());record['state']={}
                    staged.write_text(json.dumps(record),encoding='utf8')
                    return result
                with patch.object(service,'write_raw',side_effect=lose_stage):
                    assert req('save',live['state'],token)[0]!=200
                assert scan(root)==before and expect(200,'load')['status']['generation']==token
                assert sidecar.read_bytes()==persisted and not service.txn.control.exists()
                select(card);scoped=expect(200,'load');current=scoped['status']['generation'];before=scan(root)
                assert FIELD not in scoped['state'] and scoped['state']['metadata']['version']==1
                code,ordinary_read=request_json(server.server_port,'load')
                assert code==200 and FIELD not in ordinary_read['state']
                forbidden=copy.deepcopy(scoped['state']);forbidden[FIELD]={}
                assert req('save',forbidden,current)[0]!=200 and scan(root)==before
                scoped['state']['bookmarks']['links'][0]['title']='scoped detached pass-through'
                expect(200,'save',scoped['state'],current);select(root)
                final=expect(200,'load')['state']
                assert exact_wire(final[FIELD])==wire and sidecar.read_bytes()==persisted
                assert any(r['title']=='scoped detached pass-through' for r in final['bookmarks']['links'])
                sidecar.write_bytes(b'{"schema":"unknown","state":{}}')
                assert req('load')[0]!=200
                sidecar.write_bytes(persisted)
                assert exact_wire(expect(200,'load')['state'][FIELD])==wire
            elif mode=='api':
                full=expect(200,'load');base=full['state'];token=full['status']['generation'];before=scan(root)
                selected=select(tab/'cards');assert selected['rootPath']==str(root) and selected['selection']['layer']=='tab'
                workspace=expect(200,'load');assert len(workspace['state']['bookmarks']['links'])==3
                selected=select(card/'entries');assert selected['activePath']==str(card) and selected['rootPath']==str(root) and selected['selection']['layer']=='card'
                loaded=expect(200,'load');state=loaded['state'];current=loaded['status']['generation'];assert len(state['bookmarks']['links'])==2 and scan(root)==before
                expect(428,'save',state);expect(409,'save',state,token);expect(409,'save',state,workspace['status']['generation'])
                wrong=copy.deepcopy(state);wrong['bookmarks']['config']['futureExtension']['enabled']=1
                refused,reason=req('save',wrong,current)
                assert refused!=200 and 'Global configuration or knowledge change held' in reason.get('error',''),reason
                assert scan(root)==before and expect(200,'load')['status']['generation']==current
                assert {record['id'] for record in state['bookmarks']['links']}=={'old-a','extra-a'}
                next(r for r in state['bookmarks']['links'] if r['id']=='old-a')['title']='edited'
                state['bookmarks']['links']=[r for r in state['bookmarks']['links'] if r['id']!='extra-a']
                saved=expect(200,'save',state,current);assert saved['status']['generation']!=current
                expect(409,'save',state,current);observed=expect(200,'load');assert len(observed['state']['bookmarks']['links'])==1
                stale=observed['status']['generation'];select(other);select(card);expect(409,'save',observed['state'],stale)
                try:api.read_modular_state(apply_selection=False)
                except RuntimeError:pass
                else:raise AssertionError('Unscoped read bypass')
                select(tab);workspace=expect(200,'load');state=workspace['state'];assert len(state['bookmarks']['links'])==2
                next(r for r in state['bookmarks']['links'] if r['id']=='sibling-a')['title']='workspace edit'
                expect(200,'save',state,workspace['status']['generation'])
                select(card);loaded=expect(200,'load');current=loaded['status']['generation']
                def compete(name):
                    candidate=copy.deepcopy(loaded['state']);candidate['bookmarks']['links'][0]['title']=name
                    return req('save',candidate,current)[0]
                with ThreadPoolExecutor(max_workers=2) as pool:assert sorted(pool.map(compete,('one','two')))==[200,409]
                for route in ('backup-layer','import-layer','normalize-filenames'):expect(409,route,{})
                opaque=card/'opaque.bin';opaque.write_bytes(b'keep');loaded=expect(200,'load');before=scan(root)
                got,_=req('save',loaded['state'],loaded['status']['generation']);assert got!=200 and scan(root)==before and opaque.read_bytes()==b'keep';opaque.unlink()
                select(root);after=expect(200,'load')['state'];assert len(after['bookmarks']['links'])==4
                for key in ('audioflix','knowledge'):assert after[key]==base[key]
                assert after['bookmarks']['config']==base['bookmarks']['config']
                assert next(r['title'] for r in after['bookmarks']['links'] if r['id']=='sibling-a')=='workspace edit'
                extension={'rules':[{'enabled': True,'weight': 1}]}
                preserved={r['id']:r.get('futureExtension') for r in after['bookmarks']['links']}
                for identifier in ('old-a','sibling-a','old-b'):
                    assert json.dumps(preserved.get(identifier),sort_keys=True)==json.dumps(extension,sort_keys=True), (identifier,preserved)
                assert [r for r in after['bookmarks']['links'] if r['workspace']=='other']==[r for r in base['bookmarks']['links'] if r['workspace']=='other']
                assert not any(root.rglob('*.dex-lock'))
            else:raise ValueError(mode)
        finally:server.shutdown();thread.join(5)
    print('ACTUAL_SCOPED_FACADE_PASS '+mode,flush=True)


class ActualContracts(unittest.TestCase):
    def run_case(self,mode):
        with tempfile.TemporaryDirectory(prefix='eve-scoped-facade-') as d:
            parent=Path(d).resolve();source=parent/'source';case=parent/'case';case.mkdir();(source/'server_modules').mkdir(parents=True)
            for path in sorted((ROOT/'server_modules').glob('eve_state_store*.py')):
                assert path.is_file() and not path.is_symlink() and not getattr(path.lstat(),'st_file_attributes',0)&0x400
                shutil.copyfile(path,source/'server_modules'/path.name)
            # -I excludes user paths; insert only the test directory explicitly for shared fixture helpers.
            env={k:v for k,v in os.environ.items() if k.upper() in {'PATH','PATHEXT','SYSTEMROOT','WINDIR','COMSPEC','TEMP','TMP','USERPROFILE','LOCALAPPDATA','APPDATA','HOME','SYSTEMDRIVE','LANG','LC_ALL'}}
            bootstrap='import runpy,sys;sys.path.insert(0,sys.argv[1]);sys.argv=sys.argv[2:];runpy.run_path(sys.argv[0],run_name="__main__")'
            result=subprocess.run([sys.executable,'-I','-B','-c',bootstrap,str(Path(__file__).resolve().parent),str(Path(__file__).resolve()),'--case',str(source),str(case),mode],cwd=case,env=env,capture_output=True,text=True,encoding='utf8',errors='replace',timeout=150)
            self.assertEqual(result.returncode,0,result.stdout+'\n'+result.stderr);self.assertIn('ACTUAL_SCOPED_FACADE_PASS '+mode,result.stdout);print(result.stdout.strip(),flush=True)
    def test_pins(self):self.run_case('pins')
    def test_detached(self):self.run_case('detached')
    def test_api(self):self.run_case('api')
    def test_old_moved(self):self.run_case('old-moved')
    def test_new_promoted(self):self.run_case('new-promoted')
    def test_missing(self):self.run_case('missing')
    def test_shared_settings(self):self.run_case('settings')

if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='--case':actual_case(Path(sys.argv[2]).resolve(),Path(sys.argv[3]).resolve(),sys.argv[4])
    elif '--helper-only' in sys.argv:unittest.main(argv=[sys.argv[0],'HelperContracts'],verbosity=2)
    else:unittest.main(verbosity=2)
