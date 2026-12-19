"""Exact snapshot regressions; real storage/API is exercised in a disposable child."""
import copy
import io
import types
from email.message import Message
from unittest.mock import patch
from http.client import HTTPConnection
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from modular_storage_facade_smoke import install_scope, payload, request_json

ROOT = Path(__file__).resolve().parents[2]
if '--case' not in sys.argv:
    install_scope(ROOT)
    from server_modules.eve_state_store_transaction import Transaction, StaleGeneration, scan
    from server_modules.eve_state_store_transaction_facade import FullStoreFacade
    from server_modules.eve_state_store_snapshot import backup_snapshot, restore_snapshot
    from server_modules.eve_state_store_transaction_service import REVISION_MARKER


class HelperContracts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve(); self.root = self.base/'store'
        self.backup = self.base/'backup'; self.settings = self.base/'settings.json'
        def resolve(root): return root, root, {'layer':'store','requestedPath':str(root)}
        def read(root):
            state = json.loads((root/'_meta'/'config.json').read_text(encoding='utf8'))
            (root/'_meta'/'normalization.tmp').write_text('disposable',encoding='utf8')
            return state
        def write(root,state,progress):
            (root/'_meta').mkdir(parents=True); (root/'tabs').mkdir()
            (root/'_meta'/'store.json').write_text(json.dumps({'format':'eveos.modular-state.v1','version':1}),encoding='utf8')
            (root/'_meta'/'config.json').write_text(json.dumps(state),encoding='utf8')
            return {'ok':True}
        self.facade = FullStoreFacade(default=self.root,settings=self.settings,resolve_target=resolve,
            load_settings=lambda:(self.root,False),read=read,write=write,status=lambda p:{'path':str(p)},lock=threading.RLock())
        self.facade.startup(); self.save('initial')
    def token(self): return self.facade.load()[1]['generation']
    def save(self,label): return self.facade.save(payload(label),expected=self.token())['status']['generation']
    def export(self): return backup_snapshot(self.facade,str(self.backup),expected=self.token())['sourceFingerprint']
    def restore(self,fingerprint,token=None,**kw):
        return restore_snapshot(self.facade,str(self.backup),expected=token or self.token(),source_fingerprint=fingerprint,**kw)
    def test_exact_backup_and_nonmutating_read(self):
        (self.root/'opaque.bin').write_bytes(b'opaque\x00data'); before=scan(self.root); token=self.token()
        fingerprint=self.export(); self.assertEqual(scan(self.backup),before);self.assertEqual(scan(self.root),before)
        self.assertEqual(self.token(),token); self.assertTrue(fingerprint.startswith(str(before['count'])+':'))
        self.assertEqual((self.backup/'opaque.bin').read_bytes(),b'opaque\x00data');self.assertFalse(self.settings.exists())
    def test_restore_exact_except_fresh_marker(self):
        (self.root/'opaque.bin').write_bytes(b'opaque');fp=self.export(); old=self.token();self.save('changed');current=self.token()
        before=scan(self.backup); result=self.restore(fp,current);new=result['status']['generation']
        self.assertNotIn(new,(old,current));self.assertEqual(scan(self.backup),before)
        self.assertEqual(self.facade.load()[0]['bookmarks']['config']['marker'],'initial')
        for file in self.backup.rglob('*'):
            if file.is_file() and file.name != REVISION_MARKER:self.assertEqual(file.read_bytes(),(self.root/file.relative_to(self.backup)).read_bytes())
        self.assertNotEqual((self.root/REVISION_MARKER).read_bytes(),(self.backup/REVISION_MARKER).read_bytes())
    def test_existing_destination_never_overwritten(self):
        self.backup.mkdir();(self.backup/'keep').write_bytes(b'keep');before=scan(self.backup)
        with self.assertRaises(ValueError):self.export()
        self.assertEqual(scan(self.backup),before)
    def test_stale_active_tokens(self):
        token=self.token(); fp=self.export();self.save('new');before=scan(self.root)
        with self.assertRaises(StaleGeneration):self.restore(fp,token)
        with self.assertRaises(StaleGeneration):backup_snapshot(self.facade,str(self.base/'newbackup'),expected=token)
        self.assertEqual(scan(self.root),before);self.assertFalse((self.base/'newbackup').exists())
    def test_source_fingerprint_mismatch(self):
        fp=self.export(); (self.backup/'opaque').write_bytes(b'tamper'); before=scan(self.root)
        with self.assertRaises(ValueError):self.restore(fp)
        self.assertEqual(scan(self.root),before)
    def test_overlap_and_control_paths_rejected(self):
        token=self.token()
        for target in (self.root,self.root/'tabs',self.root.parent,self.settings,self.base/'.other.dex-prototype'/'stage'):
            with self.assertRaises(ValueError):backup_snapshot(self.facade,str(target),expected=token)
    def test_external_journal_held(self):
        tx=Transaction(self.backup);tx.control.mkdir();(tx.control/'unknown').write_bytes(b'keep')
        with self.assertRaises(ValueError):self.export()
        self.assertEqual((tx.control/'unknown').read_bytes(),b'keep')
    def test_scoped_selection_held(self):
        self.facade.selection={'layer':'card','workspaceId':'main','categoryName':'Fixture'}
        with self.assertRaises(ValueError):backup_snapshot(self.facade,str(self.backup),expected='absent')
        self.assertFalse(self.backup.exists())
    def test_restore_rollback_after_old_moved(self):
        fp=self.export();token=self.save('new');before=scan(self.root);src=scan(self.backup)
        def fail(phase):
            if phase=='old-moved':raise OSError('injected')
        with self.assertRaises(OSError):self.restore(fp,token,checkpoint=fail)
        self.assertEqual(scan(self.root),before);self.assertEqual(scan(self.backup),src);self.assertEqual(self.token(),token)
        self.assertFalse(Transaction(self.root).control.exists())
    def test_backup_rollback_before_promotion(self):
        before=scan(self.root)
        def fail(phase):
            if phase=='old-moved':raise OSError('injected')
        with self.assertRaises(OSError):backup_snapshot(self.facade,str(self.backup),expected=self.token(),checkpoint=fail)
        self.assertFalse(self.backup.exists());self.assertFalse(Transaction(self.backup).control.exists());self.assertEqual(scan(self.root),before)
    def test_advisory_token_not_authority(self):
        with self.assertRaises(ValueError):backup_snapshot(self.facade,str(self.backup),expected=self.facade.poll()['changeHint'])
        self.assertFalse(self.backup.exists())
    def test_noncanonical_source_held(self):
        from server_modules.eve_state_store_transaction_service import format_generation
        self.backup.mkdir(); (self.backup/'fake').write_bytes(b'x');before=scan(self.root)
        with self.assertRaises((ValueError,FileNotFoundError)):self.restore(format_generation(scan(self.backup)))
        self.assertEqual(scan(self.root),before)



    def test_held_post_drains_before_response(self):
        from server_modules.eve_state_store_transaction_dispatch import dispatch_post
        from server_modules.eve_state_store_transaction import UncertainTransaction
        body=b'x'*262144
        class Held:
            def ready(self):raise UncertainTransaction('missing selection')
        class Ready:
            def ready(self):return True
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                facade=Held() if self.path.endswith('/save') else Ready()
                self.drained=0
                original=self.rfile
                def read1(n):
                    data=original.read1(n);self.drained+=len(data);return data
                self.rfile=types.SimpleNamespace(read1=read1)
                try:dispatch_post(self,self.path,facade,threading.RLock(),lambda *a:False,
                                  lambda *a:False,lambda *a: self.send_error(500),lambda:{})
                finally:self.rfile=original
        helpers=types.ModuleType('server_modules.eve_state_store_api_helpers')
        def send_json(handler,status,payload):
            data=json.dumps(dict(payload,drained=handler.drained)).encode()
            handler.send_response(status);handler.send_header('Content-Length',str(len(data)))
            handler.end_headers();handler.wfile.write(data)
        helpers.send_json=send_json
        with patch.dict(sys.modules,{helpers.__name__:helpers}), ThreadingHTTPServer(('127.0.0.1',0),Handler) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                for route,code in [('save',503),('normalize-filenames',409)]:
                    con=HTTPConnection('127.0.0.1',server.server_port,timeout=10)
                    try:
                        con.request('POST','/api/eve-state/modular/'+route,body=body)
                        response=con.getresponse();value=json.loads(response.read())
                        self.assertEqual((response.status,value['drained']),(code,len(body)))
                        self.assertFalse(value['ok'])
                    finally:con.close()
            finally:server.shutdown();thread.join(5)

    def test_held_post_invalid_framing_is_not_consumed(self):
        from server_modules.eve_state_store_transaction_dispatch import _hold_unread_post
        for values,transfer in [([],False),(['3','3'],False),(['-1'],False),(['+3'],False),(['99999999'],False),(['3'],True)]:
            headers=Message()
            for v in values:headers['Content-Length']=v
            if transfer:headers['Transfer-Encoding']='chunked'
            handler=types.SimpleNamespace(headers=headers,rfile=io.BytesIO(b'abc'),close_connection=False)
            with patch('server_modules.eve_state_store_transaction_dispatch._hold',return_value=True) as hold:
                self.assertTrue(_hold_unread_post(handler,503,'STORAGE_HELD'))
                hold.assert_called_once_with(handler,503,'STORAGE_HELD')
            self.assertTrue(handler.close_connection);self.assertEqual(handler.rfile.tell(),0)

    def test_held_post_partial_timeout_still_rejects(self):
        from server_modules.eve_state_store_transaction_dispatch import _hold_unread_post
        from unittest.mock import Mock
        headers=Message();headers['Content-Length']='100'
        socket=Mock();socket.gettimeout.return_value=None
        reader=Mock();reader.read1.side_effect=[b'partial',TimeoutError('fixture')]
        handler=types.SimpleNamespace(headers=headers,rfile=reader,connection=socket,close_connection=False)
        with patch('server_modules.eve_state_store_transaction_dispatch._hold',return_value=True) as hold:
            self.assertTrue(_hold_unread_post(handler,503,'STORAGE_HELD'))
            hold.assert_called_once_with(handler,503,'STORAGE_HELD')
        self.assertTrue(handler.close_connection);self.assertEqual(reader.read1.call_count,2)
        self.assertEqual(socket.settimeout.call_args.args,(None,))


class RawGuardContracts(unittest.TestCase):
    def setUp(self):
        from server_modules.eve_state_store_raw_guard import guard_rewrite
        self.guard = guard_rewrite
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()/'old'; self.root.mkdir()
        self.stage = self.root.parent/'stage'; self.stage.mkdir()
    def file(self, root, name, value):
        path = root/name; path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value if isinstance(value, bytes) else json.dumps(value).encode())
        return path
    def record(self, **extras):
        return dict(schema='eveos.bookmark.v1', bookmark={'id':'one'}, library={'linked':False,'connection':None,'entry':None}, **extras)
    def test_detached_bookmark_observation_keeps_global_id_ambiguity(self):
        from modular_storage_transaction_smoke import fixture
        from server_modules import eve_state_store_io_write as writer, eve_state_store_runtime as runtime
        from server_modules.eve_state_store_raw_guard import observe_detached_target_owners
        from server_modules.eve_state_store_snapshot import copy_verified
        from server_modules.eve_state_store_transaction import Transaction, root_lock

        payload=fixture('typed',7)
        payload['metadata']['version']=1
        data=payload['bookmarks']
        links=data['links']
        links[0]['folderId']='inner'
        links[1]['id']=links[0]['id']  # A second valid physical owner, not a second global identity.
        links[3].update(id=links[2]['id'],category=links[2]['category'])
        links[6].update(id=links[5]['id'],workspace='other',category=links[5]['category'])
        data['config']['workspaces'].append({'id':'other','name':'Other','icon':'O','subTabs':[]})
        node={'id':'inner','name':'Inner','parentId':None,'order':0}
        data['folders']={'main::Card 0':{'nodes':[node]},'main::Folder::Only':{'nodes':[dict(node)]}}
        payload['library']['categories']={'main::Empty Card':{'entries':[]}}
        data['pins']=[{'id':'pin-only','targetType':'bookmark','targetId':links[4]['id'],'scopeType':'tab'}]
        root=self.root
        writer.write_modular_state_full(payload,store_root=root,meta_dir=root/'_meta',tabs_dir=root/'tabs',
            format_version=1,ensure_clean_store=lambda:runtime.ensure_clean_store(root,root/'_meta',root/'tabs'),
            collect_status=lambda:runtime.collect_status(root))
        detached=root.parent/'detached'
        with root_lock(root):
            txn=Transaction(root); source=txn.snapshot(root)
            copy_verified(root,detached,source,txn)
        observed=observe_detached_target_owners(detached,source)
        targets=observed['targets']
        self.assertEqual(observed['authority'],'NOT_ASSERTED')
        self.assertEqual(observed['legacyKeyCompatibility'],'NOT_EVALUATED')
        typed={(v['targetType'],v['workspaceId'],v['categoryName'],v['folderId']):v['state']
               for v in observed['typedPhysicalOwners']}
        self.assertEqual(typed['card','main','Empty Card',None],'OBSERVED')
        self.assertEqual(typed['card','main','Folder::Only',None],'OBSERVED')
        self.assertEqual(typed['folder','main','Folder::Only','inner'],'OBSERVED')
        self.assertEqual(typed['folder','main','Card 0','inner'],'OBSERVED')
        self.assertNotIn('pin-only',targets)
        self.assertEqual((targets['typed-0']['state'],targets['typed-0']['recognizedPhysicalRecords']),('AMBIGUOUS',2))
        self.assertEqual({(p['categoryName'],p['folderId']) for p in targets['typed-0']['locations']},
                         {('Card 0','inner'),('Card 1',None)})
        self.assertEqual((targets['typed-2']['state'],targets['typed-2']['recognizedPhysicalRecords']),('AMBIGUOUS',2))
        self.assertEqual(targets['typed-5']['state'],'AMBIGUOUS')
        self.assertEqual({v['workspaceId'] for v in targets['typed-5']['locations']},{'main','other'})
        self.assertEqual(targets['typed-4'],dict(state='OBSERVED',recognizedPhysicalRecords=1,
            locations=[dict(workspaceId='main',categoryName='Card 4',folderId=None)]))
        self.assertEqual(scan(detached),source)
        inner=next(detached.rglob('folder.json'))
        original_folder=inner.read_bytes(); invalid=json.loads(original_folder)
        invalid['parentId']='not-the-physical-parent'
        inner.write_text(json.dumps(invalid),encoding='utf-8')
        invalid_ancestry=observe_detached_target_owners(detached,scan(detached))['targets']['typed-0']
        self.assertEqual((invalid_ancestry['state'],invalid_ancestry['recognizedPhysicalRecords']),('UNRESOLVED',2))
        self.assertEqual([v['categoryName'] for v in invalid_ancestry['locations']],['Card 1'])
        inner.write_bytes(original_folder)
        unique=next(p for p in detached.rglob('typed-4*.json'))
        prior=unique.read_bytes(); contradiction=json.loads(prior)
        contradiction['bookmark']['folderId']='inner'
        unique.write_text(json.dumps(contradiction),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'fingerprint changed'):
            observe_detached_target_owners(detached,source)
        conflict=observe_detached_target_owners(detached,scan(detached))['targets']['typed-4']
        self.assertEqual((conflict['state'],conflict['locations']),('UNRESOLVED',[]))
        unique.write_bytes(prior)
        from server_modules.eve_state_store_files_shared import build_bookmark_filename
        inside=next(p for p in detached.rglob('typed-0*.json') if json.loads(p.read_bytes())['bookmark'].get('folderId')=='inner')
        moved=json.loads(prior); moved['bookmark'].update(category='Card 0',folderId='inner')
        destination=inside.with_name(build_bookmark_filename(moved['bookmark'],category_name='Card 0'))
        destination.write_text(json.dumps(moved),encoding='utf-8')
        ownership=lambda:observe_detached_target_owners(detached,scan(detached))['targets']['typed-4']
        self.assertEqual((ownership()['state'],ownership()['recognizedPhysicalRecords']),('AMBIGUOUS',2))
        unique.unlink()
        self.assertEqual(ownership(),dict(state='OBSERVED',recognizedPhysicalRecords=1,
            locations=[dict(workspaceId='main',categoryName='Card 0',folderId='inner')]))
        destination.unlink(); unique.write_bytes(prior)
        self.assertEqual(observe_detached_target_owners(detached,source)['targets']['typed-4'],targets['typed-4'])
        unsupported=self.file(detached,'tabs/competing-unsupported/tab.json',
            {'schema':'legacy-or-future','id':'main','name':'Main'})
        unclear=observe_detached_target_owners(detached,scan(detached))
        self.assertEqual(unclear['untypedRecords'],1)
        self.assertEqual(unclear['targets']['typed-4']['state'],'UNRESOLVED')
        self.assertFalse(any(owner['state']=='OBSERVED' for owner in unclear['typedPhysicalOwners']))
        unsupported.unlink()
        self.file(detached,unique.relative_to(detached).with_name('old-key.json'),{'id':'legacy-owner-id'})
        legacy=observe_detached_target_owners(detached,scan(detached))
        self.assertEqual(legacy['untypedRecords'],1)
        self.assertNotIn('legacy-owner-id',legacy['targets'])
        self.assertEqual(legacy['targets']['typed-4']['state'],'UNRESOLVED')
        self.assertEqual(scan(root),source)

    def test_detached_nested_owner_requires_declared_workspace_ancestry(self):
        from modular_storage_transaction_smoke import fixture
        from server_modules import eve_state_store_io_write as writer, eve_state_store_runtime as runtime
        from server_modules.eve_state_store_raw_guard import observe_detached_target_owners
        from server_modules.eve_state_store_snapshot import copy_verified
        from server_modules.eve_state_store_transaction import Transaction, root_lock

        state=fixture('nested-owner',1); state['metadata']['version']=1
        data=state['bookmarks']
        data['config']['workspaces'][0]['subTabs']=[dict(id='branch',name='Branch',icon='B',
            subTabs=[dict(id='leaf',name='Leaf',icon='L',subTabs=[])])]
        data['links'][0].update(workspace='leaf',category='Filed::Chronicle',folderId='nested')
        data['folders']={'leaf::Filed::Chronicle':{'nodes':[
            dict(id='outer',name='Outer',parentId=None,order=0),dict(id='nested',name='Nested',parentId='outer',order=0)]}}
        root=self.root; detached=root.parent/'detached'
        writer.write_modular_state_full(state,store_root=root,meta_dir=root/'_meta',tabs_dir=root/'tabs',format_version=1,
            ensure_clean_store=lambda:runtime.ensure_clean_store(root,root/'_meta',root/'tabs'),
            collect_status=lambda:runtime.collect_status(root))
        with root_lock(root):
            txn=Transaction(root); source=txn.snapshot(root); copy_verified(root,detached,source,txn)
        owner='nested-owner-0'
        original=observe_detached_target_owners(detached,source)
        self.assertEqual(original['authority'],'NOT_ASSERTED')
        record=original['targets'][owner]
        self.assertEqual(record,dict(state='OBSERVED',recognizedPhysicalRecords=1,
            locations=[dict(workspaceId='leaf',categoryName='Filed::Chronicle',folderId='nested')]))
        main=next(path for path in (detached/'tabs').glob('*/tab.json') if json.loads(path.read_bytes())['id']=='main')
        old=main.read_bytes(); changed=json.loads(old); changed['subTabs']=[]
        main.write_text(json.dumps(changed),encoding='utf-8')
        broken=observe_detached_target_owners(detached,scan(detached))
        self.assertEqual(broken['untypedRecords'],0)
        self.assertEqual(broken['targets'][owner],dict(state='UNRESOLVED',recognizedPhysicalRecords=1,locations=[]))
        main.write_bytes(old)
        self.assertEqual(observe_detached_target_owners(detached,source)['targets'][owner],record)
        self.assertEqual(scan(root),source)

    def test_root_opaque_carry_forward(self):
        for name, data in [('opaque.bin',b'a\x00b'),('unknown.json',b'{"future":true}')]:
            self.file(self.root,name,data)
        self.guard(self.root,self.stage,full=True)
        self.assertEqual(scan(self.root),scan(self.stage))
    def test_scoped_and_nested_hold(self):
        p=self.file(self.root,'opaque.bin',b'keep')
        with self.assertRaisesRegex(ValueError,'Opaque file change held'):self.guard(self.root,self.stage,full=False)
        p.unlink(); self.file(self.root,'tabs/W/cards/C/future.bin',b'keep')
        with self.assertRaisesRegex(ValueError,'Opaque file change held'):self.guard(self.root,self.stage,full=True)
    def test_opaque_collision_held(self):
        self.file(self.root,'unknown.json',b'old'); self.file(self.stage,'unknown.json',b'new')
        with self.assertRaisesRegex(ValueError,'Opaque file change held'):self.guard(self.root,self.stage,full=True)
        self.file(self.stage,'unknown.json',b'old'); self.guard(self.root,self.stage,full=True)
    def test_canonical_bookmark_delete_and_nested_layout(self):
        for name in ('tabs/W/cards/C/entries/x.json','tabs/W/tabs/X/cards/C/folders/F/folders/G/entries/y.json'):
            self.file(self.root,name,self.record())
        self.guard(self.root,self.stage,full=True)
    def test_unrecognized_managed_record_held(self):
        name='tabs/W/cards/C/entries/x.json';self.file(self.root,name,dict(schema='future',data=1));self.file(self.stage,name,self.record())
        with self.assertRaisesRegex(ValueError,'Opaque file change held'):self.guard(self.root,self.stage,full=True)
        self.file(self.root,name,b'{"schema":"eveos.bookmark.v1","schema":"future"}')
        with self.assertRaisesRegex(ValueError,'Opaque file change held'):self.guard(self.root,self.stage,full=True)
    def test_extended_bookmark_envelope_held_or_preserved(self):
        name='tabs/W/cards/C/entries/x.json';old=self.record(future={'enabled':True});old['library']['future']=1
        self.file(self.root,name,old)
        with self.assertRaisesRegex(ValueError,'Extended record removal held'):self.guard(self.root,self.stage,full=True)
        self.file(self.stage,name,self.record(future={'enabled':1}))
        with self.assertRaisesRegex(ValueError,'Unknown envelope field change held'):self.guard(self.root,self.stage,full=True)
        self.file(self.stage,name,old);self.guard(self.root,self.stage,full=True)
    def test_fixed_envelope_extra_held(self):
        name='_meta/store.json';old=dict(format='eveos.modular-state.v1',version=1,updatedAt='old',activeWorkspace='main',workspaces=[],future='keep')
        self.file(self.root,name,old);self.file(self.stage,name,{k:v for k,v in old.items() if k!='future'})
        with self.assertRaisesRegex(ValueError,'Unknown envelope field change held'):self.guard(self.root,self.stage,full=True)
    def test_transaction_carry_and_rollback(self):
        from server_modules.eve_state_store_transaction_facade import build_facade
        root=self.root;settings=root.parent/'settings.json'
        def write_io(state, *, store_root, meta_dir, tabs_dir, **kwargs):
            self.file(store_root,'_meta/config.json',state);tabs_dir.mkdir();return {'ok':True}
        def read_io(*,store_root,**kwargs):return json.loads((store_root/'_meta'/'config.json').read_text(encoding='utf8'))
        self.file(root,'_meta/config.json',payload('initial'));(root/'tabs').mkdir()
        self.file(root,'opaque.bin',b'keep')
        facade=build_facade(root,settings,lambda p:(p,p,{'layer':'store','requestedPath':str(p)}),lambda:(root,False),read_io,write_io,lambda *a:None,lambda p:{'path':str(p)},1,threading.RLock())
        token=facade.load()[1]['generation'];self.assertTrue(facade.save(payload('new'),expected=token)['ok'])
        self.assertEqual((root/'opaque.bin').read_bytes(),b'keep')
        self.file(root,'tabs/W/opaque.bin',b'hold');before=scan(root);token=facade.load()[1]['generation']
        with self.assertRaisesRegex(ValueError,'Opaque file change held'):facade.save(payload('bad'),expected=token)
        self.assertEqual(scan(root),before);self.assertFalse(Transaction(root).control.exists())
        self.assertEqual(facade.load()[0]['bookmarks']['config']['marker'],'new')


def actual_case(source,case):
    assert Path.cwd().resolve()==case and source not in case.parents
    install_scope(source);os.environ['EVEOS_STORAGE_TRANSACTION_GATE']='1';os.environ['EVEOS_STORAGE_SCOPED_GATE']='1'
    from server_modules import eve_state_store_transaction as core, eve_state_store_io_write as wr, eve_state_store_runtime as rt
    root=case/'data'/'modular-state'; root.parent.mkdir();backup=case/'backup';meta=root/'_meta';tabs=root/'tabs'
    initial=payload('initial')
    assert wr.write_modular_state_full(initial,store_root=root,meta_dir=meta,tabs_dir=tabs,format_version=1,
            ensure_clean_store=lambda:rt.ensure_clean_store(root,meta,tabs),collect_status=lambda:rt.collect_status(root))['ok']
    (root/'opaque.bin').write_bytes(b'opaque\x00bytes')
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
        def expect(code,path,body=None,token=None,duplicate=False):
            got,value=request_json(server.server_port,path,body,token,duplicate);assert got==code,(path,got,value);return value
        try:
            loaded=expect(200,'load');token=loaded['status']['generation'];before=core.scan(root)
            export={'mode':'exact-snapshot-v1','layer':'store','destinationPath':str(backup),'overwrite':False}
            expect(409,'backup-layer',{});expect(428,'backup-layer',export);expect(400,'backup-layer',export,token,True)
            result=expect(200,'backup-layer',export,token);fp=result['sourceFingerprint'];assert core.scan(backup)==before==core.scan(root)
            expect(400,'backup-layer',export,token); assert core.scan(backup)==before
            # Existing full-store save is permitted to replace the logical state.
            changed=copy.deepcopy(loaded['state']);changed['bookmarks']['links'][0]['title']='changed'
            current=expect(200,'save',changed,token)['status']['generation']
            assert (root/'opaque.bin').read_bytes()==b'opaque\x00bytes'
            # An unmodeled envelope field must not be discarded by a logical save.
            meta_file=root/'_meta'/'store.json'; original=meta_file.read_bytes()
            extended=json.loads(original); extended['futureField']={'keep':True}
            meta_file.write_text(json.dumps(extended),encoding='utf8'); held=expect(200,'load')
            held_before=core.scan(root); code,rejection=request_json(server.server_port,'save',held['state'],held['status']['generation'])
            assert 'Unknown envelope field change held' in rejection.get('error','')
            assert code!=200 and core.scan(root)==held_before and not core.Transaction(root).control.exists()
            meta_file.write_bytes(original); current=expect(200,'load')['status']['generation']
            assert (root/'opaque.bin').read_bytes()==b'opaque\x00bytes'
            print('ACTUAL_RAW_GUARD_PASS full-carry-and-extended-hold',flush=True)
            imp={'mode':'exact-snapshot-v1','layer':'store','sourcePath':str(backup),'sourceFingerprint':fp,'replaceExisting':True}
            expect(409,'import-layer',imp,token);expect(428,'import-layer',imp);expect(400,'import-layer',dict(imp,replaceExisting=False),current)
            saved=expect(200,'import-layer',imp,current);new=saved['status']['generation'];assert new not in (token,current)
            assert core.scan(backup)==before and (root/'opaque.bin').read_bytes()==b'opaque\x00bytes'
            observed=expect(200,'load');assert observed['status']['generation']==new
            assert observed['state']['bookmarks']==loaded['state']['bookmarks'] and observed['state']['audioflix']==loaded['state']['audioflix'] and observed['state']['knowledge']==loaded['state']['knowledge']
            card=next(p.parent for p in root.rglob('card.json') if json.loads(p.read_text(encoding='utf8')).get('categoryName')=='Fixture')
            expect(200,'path',{'path':str(card)},new);scoped=expect(200,'load')['status']['generation']
            expect(400,'import-layer',imp,scoped);assert core.scan(backup)==before
            assert not core.Transaction(root).control.exists() and not core.Transaction(backup).control.exists()
        finally:server.shutdown();thread.join(5)
    print('ACTUAL_SNAPSHOT_PASS http',flush=True)


class ActualContracts(unittest.TestCase):
    def test_http_snapshot(self):
        with tempfile.TemporaryDirectory(prefix='eve-snapshot-') as d:
            parent=Path(d).resolve();source=parent/'source';case=parent/'case';case.mkdir();(source/'server_modules').mkdir(parents=True)
            for path in sorted((ROOT/'server_modules').glob('eve_state_store*.py')):
                assert path.is_file() and not path.is_symlink() and not getattr(path.lstat(),'st_file_attributes',0)&0x400
                shutil.copyfile(path,source/'server_modules'/path.name)
            env={k:v for k,v in os.environ.items() if k.upper() in {'PATH','PATHEXT','SYSTEMROOT','WINDIR','COMSPEC','TEMP','TMP','USERPROFILE','LOCALAPPDATA','APPDATA','HOME','SYSTEMDRIVE','LANG','LC_ALL'}}
            bootstrap='import runpy,sys;sys.path.insert(0,sys.argv[1]);sys.argv=sys.argv[2:];runpy.run_path(sys.argv[0],run_name="__main__")'
            result=subprocess.run([sys.executable,'-I','-B','-c',bootstrap,str(Path(__file__).resolve().parent),str(Path(__file__).resolve()),'--case',str(source),str(case)],cwd=case,env=env,capture_output=True,text=True,encoding='utf8',errors='replace',timeout=150)
            self.assertEqual(result.returncode,0,result.stdout+'\n'+result.stderr);self.assertIn('ACTUAL_SNAPSHOT_PASS http',result.stdout);print(result.stdout.strip(),flush=True)

if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='--case':actual_case(Path(sys.argv[2]).resolve(),Path(sys.argv[3]).resolve())
    elif '--helper-only' in sys.argv:unittest.main(argv=[sys.argv[0],'HelperContracts','RawGuardContracts'],verbosity=2)
    else:unittest.main(verbosity=2)
