"""Held full-store facade regression; actual storage runs only in disposable children."""
from http.client import HTTPConnection
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
PREFIX = '/api/eve-state/modular/'


def install_scope(source):
    # Only unrelated dispatch and package bootstrap are stubbed. The staged
    # storage facade, its handlers, writer, reader and resolver are real.
    pkg = types.ModuleType('server_modules'); pkg.__path__ = [str(source/'server_modules')]
    pkg.__package__ = 'server_modules'; sys.modules['server_modules'] = pkg
    for name in ('agent_management_api','tlo_chat'):
        mod = types.ModuleType('server_modules.'+name)
        mod.handle_get_request = mod.handle_post_request = lambda *a: False
        sys.modules[mod.__name__] = mod


def payload(label):
    return {'metadata': {'version':1}, 'bookmarks': {'links': [
        {'id':label+'-a','title':label,'url':'https://example.invalid/'+label,'workspace':'main','category':'Fixture'},
        {'id':label+'-b','title':label+' other','url':'https://example.invalid/'+label+'/other','workspace':'other','category':'Other'}],
        'config':{'activeWorkspace':'main','workspaces':[{'id':'main','name':'Main','icon':'home','subTabs':[]},
                    {'id':'other','name':'Other','icon':'folder','subTabs':[]}], 'marker':label},'folders':{},'pins':[]},
        'library':{'categories':{},'connections':[]},'knowledge':{'scopedStorage':{'test':label}},
        'audioflix':{'music':[],'soundboard':[]}}


def label(state): return state['bookmarks']['config']['marker']


def workspace_metadata_payload(name):
    state = payload(name)
    config = state['bookmarks']['config']
    config['workspaces'][1].update(name=name,groupId='fixture-group')
    config['sidebarGroups'] = [{'id':'fixture-group','name':name + ' group'}]
    config['sidebarManualOrder'] = {'root':['other','main'],'parents':{}}
    config['categoryOrderByWorkspace'] = {'other':['Other']}
    return state


def check_workspace_metadata(actual, expected):
    keys = ('workspaces','sidebarGroups','sidebarManualOrder','categoryOrderByWorkspace','marker')
    source = expected['bookmarks']['config']
    received = actual['bookmarks']['config']
    assert {key:received[key] for key in keys} == {key:source[key] for key in keys}
    assert actual['bookmarks']['links'] == expected['bookmarks']['links']


def request_json(port,path,body=None,token=None,duplicate=False,*,representation=None):
    """Shared real loopback transport; HTTP module cannot be shadowed by server."""
    con=HTTPConnection('127.0.0.1',port,timeout=30)
    try:
        if body is None:
            headers={} if representation is None else {'X-Eve-Store-Representation':representation}
            con.request('GET',PREFIX+path,headers=headers)
        else:
            data=json.dumps(body).encode();con.putrequest('POST',PREFIX+path)
            con.putheader('Content-Type','application/json');con.putheader('Content-Length',str(len(data)))
            if token is not None:con.putheader('X-Eve-Expected-Generation',token)
            if duplicate:con.putheader('X-Eve-Expected-Generation',token)
            con.endheaders(data)
        response=con.getresponse();return response.status,json.loads(response.read())
    finally:con.close()


class HelperContracts(unittest.TestCase):
    def setUp(self):
        from server_modules.eve_state_store_transaction_facade import FullStoreFacade
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve(); self.default = self.base/'store'; self.settings = self.base/'settings.json'
        def resolve(root):
            if root.name == 'scope': return root, root.parent, {'layer':'tab','workspaceId':'main'}
            return root, root, {'layer':'store','requestedPath':str(root)}
        def read(root):
            data = json.loads((root/'_meta'/'state.json').read_text(encoding='utf8'))
            (root/'_meta'/'normalized.txt').write_text('read mutation', encoding='utf8')
            return data
        def write(root, state, progress):
            (root/'_meta').mkdir(parents=True); (root/'_meta'/'state.json').write_text(json.dumps(state), encoding='utf8')
            return {'ok':True}
        self.facade = FullStoreFacade(default=self.default, settings=self.settings,
            resolve_target=resolve, load_settings=lambda:(self.default,False), read=read, write=write,
            status=lambda root:{'path':str(root)}, lock=threading.RLock())
        self.facade.startup()
    def save(self, text):
        token = self.facade.load()[1]['generation']
        return self.facade.save(payload(text),expected=token)['status']['generation']
    def test_actual_loopback_transport_preserves_headers_and_body(self):
        class Echo(BaseHTTPRequestHandler):
            def log_message(self,*args): pass
            def respond(self,code,body):
                data=json.dumps(body).encode();self.send_response(code)
                self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)))
                self.end_headers();self.wfile.write(data)
            def do_GET(self): self.respond(200,{'path':self.path})
            def do_POST(self):
                headers=self.headers.get_all('X-Eve-Expected-Generation') or []
                body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                self.respond(400 if len(headers)>1 else 200,{'path':self.path,'tokens':headers,'body':body})
        with ThreadingHTTPServer(('127.0.0.1',0),Echo) as server:
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                self.assertEqual(request_json(server.server_port,'load'),(200,{'path':PREFIX+'load'}))
                body={'bookmarks':{'links':[]}}; token='v3:fixture:absent'
                for t,duplicate,code,headers in [(None,False,200,[]),(token,False,200,[token]),(token,True,400,[token,token])]:
                    self.assertEqual(request_json(server.server_port,'save',body,t,duplicate),
                                     (code,{'path':PREFIX+'save','tokens':headers,'body':body}))
            finally:server.shutdown();thread.join(5)
        self.assertFalse(thread.is_alive())
    def test_absent_load_and_poll_authority_separated(self):
        state,status=self.facade.load(); self.assertIsNone(state); self.assertTrue(status['generation'].endswith(':absent'))
        self.assertNotIn('generation',self.facade.poll()); self.assertFalse(self.facade.poll()['savePrecondition'])
    def test_read_normalization_is_disposable(self):
        from server_modules.eve_state_store_transaction import scan
        token=self.save('old'); before=scan(self.default)
        # Remove the marker written during stage validation, then acquire a
        # fresh baseline; actual read normalization may add it on the copy only.
        (self.default/'_meta'/'normalized.txt').unlink(); before=scan(self.default)
        state,status=self.facade.load(); self.assertEqual(label(state),'old'); self.assertEqual(scan(self.default),before)
        self.assertFalse((self.default/'_meta'/'normalized.txt').exists()); self.assertNotEqual(status['generation'],token)
    def test_load_scan_budget(self):
        from server_modules import eve_state_store_transaction as core
        token = self.save('old')
        with patch.object(core, 'scan', wraps=core.scan) as scans:
            state, status = self.facade.load()
        self.assertEqual(scans.call_count, 3)
        self.assertEqual(status['generation'], token)
        self.assertEqual(label(state), 'old')

    def test_copy_mismatch_rejected_before_reader(self):
        self.save('old'); original = shutil.copytree
        def corrupt(source, target, *args, **kwargs):
            value = original(source, target, *args, **kwargs)
            if Path(source) == self.default:
                (Path(target)/'_meta'/'state.json').write_text('{}', encoding='utf8')
            return value
        with patch('server_modules.eve_state_store_transaction_facade.shutil.copytree', side_effect=corrupt), patch.object(self.facade, 'read_raw') as reader:
            self.assertRaisesRegex(ValueError, 'Read snapshot changed', self.facade.load)
            reader.assert_not_called()

    def test_live_mutation_during_disposable_read_rejected(self):
        self.save('old'); original = self.facade.read_raw
        def mutate(copy):
            value = original(copy)
            (self.default/'external.txt').write_text('external mutation', encoding='utf8')
            return value
        with patch.object(self.facade, 'read_raw', side_effect=mutate):
            self.assertRaisesRegex(ValueError, 'Generation changed during load', self.facade.load)
        self.assertEqual((self.default/'external.txt').read_text(), 'external mutation')

    def test_stale_and_advisory_rejected(self):
        from server_modules.eve_state_store_transaction import StaleGeneration
        old=self.save('old'); new=self.save('new')
        with self.assertRaises(StaleGeneration): self.facade.save(payload('stale'),expected=old)
        with self.assertRaises(ValueError): self.facade.save(payload('stale'),expected=self.facade.poll()['changeHint'])
        self.assertEqual(self.facade.load()[1]['generation'],new)
    def test_switch_epoch_and_cross_root(self):
        from server_modules.eve_state_store_transaction import StaleGeneration
        a=self.save('a'); other=self.base/'other';other.mkdir();self.facade.switch(other)
        with self.assertRaises(StaleGeneration): self.facade.save(payload('unsafe'),expected=a)
        # Empty existing directories are recognized, but load is absent only
        # if root itself is absent; seed through an authoritative empty token.
        self.facade.switch(self.default)
        with self.assertRaises(StaleGeneration): self.facade.save(payload('unsafe'),expected=a)
        self.assertEqual(label(self.facade.load()[0]),'a')
    def test_failed_persistence_does_not_publish(self):
        self.save('a'); other=self.base/'other';other.mkdir();before=self.facade.load()[1]['generation']
        with patch('server_modules.eve_state_store_transaction_facade.os.replace', side_effect=OSError('injected')):
            with self.assertRaises(OSError): self.facade.switch(other)
        self.assertEqual(self.facade.root(),self.default);self.assertEqual(self.facade.load()[1]['generation'],before)
        self.assertFalse(self.settings.exists());self.assertEqual(list(self.base.glob('.eve-settings-*')),[])
    def test_scope_and_overlap_held_without_nested_lock(self):
        self.save('a'); scope=self.default/'scope';scope.mkdir()
        with self.assertRaises(ValueError): self.facade.switch(scope)
        self.assertFalse((self.default/'.scope.dex-lock').exists());self.assertEqual(self.facade.root(),self.default)
    def test_corrupt_startup_holds_no_fallback(self):
        self.facade.load_settings=lambda: (_ for _ in ()).throw(ValueError('bad settings'))
        self.facade.startup(); self.assertIsNotNone(self.facade.hold)
        with self.assertRaises(ValueError): self.facade.load()
        with self.assertRaises(ValueError): self.facade.save(payload('unsafe'),expected='absent')
        self.assertFalse(self.default.exists())
    def test_validation_loss_rolls_back(self):
        from server_modules.eve_state_store_transaction import scan
        old=self.save('a'); before=scan(self.default); writer=self.facade.write_raw
        def loss(root,state,progress):
            state=json.loads(json.dumps(state));state['knowledge']['scopedStorage'].clear();return writer(root,state,progress)
        self.facade.ready().write_raw=loss
        with self.assertRaises(ValueError): self.facade.save(payload('b'),expected=old)
        self.assertEqual(scan(self.default),before);self.assertEqual(label(self.facade.load()[0]),'a')
    def test_partial_or_scoped_payload_held(self):
        token=self.facade.load()[1]['generation'];p=payload('a');del p['audioflix']
        with self.assertRaises(ValueError): self.facade.save(p,expected=token)
        p=payload('a');p['metadata']['type']='card'
        with self.assertRaises(ValueError): self.facade.save(p,expected=token)
        self.assertFalse(self.default.exists())
    def test_competing_same_token_one_accepted(self):
        from server_modules.eve_state_store_transaction import StaleGeneration
        token=self.save('a');barrier=threading.Barrier(2)
        def go(name):
            barrier.wait(timeout=5)
            try: self.facade.save(payload(name),expected=token);return 'accepted',name
            except StaleGeneration: return 'conflict',name
        with ThreadPoolExecutor(max_workers=2) as pool: outcomes=list(pool.map(go,('b','c')))
        self.assertEqual(sorted(x[0] for x in outcomes),['accepted','conflict'])
        self.assertEqual(label(self.facade.load()[0]),next(x[1] for x in outcomes if x[0]=='accepted'))


def actual_case(source, case, mode):
    assert Path.cwd().resolve()==case and source!=case and source not in case.parents
    install_scope(source)
    os.environ['EVEOS_STORAGE_TRANSACTION_GATE']='0' if mode.startswith('legacy') else '1'
    from server_modules import eve_state_store_transaction as core, eve_state_store_io_write as wr, eve_state_store_runtime as rt
    from server_modules.eve_state_store_session import save_store_settings
    default=case/'data'/'modular-state';settings=case/'data'/'modular-store-settings.json';default.parent.mkdir()
    def write(root,name):
        meta,tabs=root/'_meta',root/'tabs'
        result=wr.write_modular_state_full(payload(name),store_root=root,meta_dir=meta,tabs_dir=tabs,format_version=1,
            ensure_clean_store=lambda:rt.ensure_clean_store(root,meta,tabs),collect_status=lambda:rt.collect_status(root))
        assert result['ok'] is True
    active=case/'configured'; other=case/'other-store'
    if mode in ('old-moved','new-promoted','scoped','ambiguous'):
        write(active,'old');write(default,'fallback');tx=core.Transaction(active)
        requested=next((active/'tabs').iterdir()) if mode=='scoped' else active
        save_store_settings(settings.parent,settings,1,active,requested_path=requested)
        if mode=='ambiguous':
            tx.control.mkdir();(tx.control/'unknown').write_text('preserve')
        elif mode!='scoped':
            tx.control.mkdir();write(tx.stage,'new');tx.write_plan(tx.snapshot(active),tx.snapshot(tx.stage));active.rename(tx.backup)
            if mode=='new-promoted':tx.stage.rename(active)
    elif mode=='corrupt':
        write(default,'fallback');settings.write_text('{',encoding='utf8')
    if mode=='legacy-owned':
        # First run the production transactional writer, then reconstruct the
        # production module with the compatibility setting over the same root.
        import importlib
        write(active,'initial')
        save_store_settings(settings.parent,settings,1,active)
        os.environ['EVEOS_STORAGE_TRANSACTION_GATE']='1'
        from server_modules import eve_state_store as writer
        token=writer._TRANSACTION_FACADE.load()[1]['generation']
        committed=writer._TRANSACTION_FACADE.save(payload('committed'),expected=token)
        assert committed['status']['generation']!=token
        owned_before=core.scan(active)
        os.environ['EVEOS_STORAGE_TRANSACTION_GATE']='0'
        importlib.reload(writer)
    elif mode=='legacy-interrupted':
        write(default,'unrelated')
        write(active,'original')
        save_store_settings(settings.parent,settings,1,active,requested_path=default)
        interrupted=core.Transaction(active)
        interrupted.control.mkdir()
        write(interrupted.stage,'successor')
        interrupted.write_plan(interrupted.snapshot(active),interrupted.snapshot(interrupted.stage))
        active.rename(interrupted.backup)
        owned_before=core.scan(interrupted.control)
    elif mode=='legacy-backup':
        from server_modules.eve_state_store_transaction_service import write_revision_marker
        write(default,'source')
        write(active,'protected target')
        write_revision_marker(active)
        owned_before=core.scan(active)
    elif mode=='api':
        write(other,'other')
    before_settings=settings.read_bytes() if settings.exists() else None
    fallback=core.scan(default) if default.exists() else None
    from server_modules import eve_state_store as facade
    assert Path(facade.__file__).resolve()==source/'server_modules'/'eve_state_store.py'
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def do_GET(self):
            if not facade.handle_get_request(self,self.path,{}):self.send_error(404)
        def do_POST(self):
            if not facade.handle_post_request(self,self.path):self.send_error(404)
    with ThreadingHTTPServer(('127.0.0.1',0),Handler) as server:
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        def req(path,body=None,token=None,duplicate=False):
            return request_json(server.server_port,path,body,token,duplicate)
        def expect(code,path,body=None,token=None,duplicate=False):
            got,result=req(path,body,token,duplicate);assert got==code,(path,got,result);return result
        try:
            if mode in ('old-moved','new-promoted'):
                loaded=expect(200,'load');assert label(loaded['state'])==('old' if mode=='old-moved' else 'new')
                assert loaded['status']['generation'].startswith('v3:') and not tx.control.exists()
                assert core.scan(default)==fallback and settings.read_bytes()==before_settings
            elif mode in ('corrupt','scoped','ambiguous'):
                expect(503,'load');expect(503,'status');expect(503,'save',payload('unsafe'),'absent')
                expect(200,'progress');assert settings.read_bytes()==before_settings and core.scan(default)==fallback
                if mode=='ambiguous':assert (tx.control/'unknown').read_text()=='preserve'
                if mode=='scoped':assert not any(active.rglob('*.dex-lock'))
            elif mode in ('legacy-owned','legacy-interrupted'):
                assert facade.get_active_store_root()==active
                for path,body in (
                    ('load',None),('status',None),('path',{'path':str(default)}),
                    ('save',payload('legacy')),('normalize-filenames',{}),('import-layer',{}),
                ):
                    assert expect(409,path,body)['code']=='TRANSACTION_REQUIRED'
                expect(200,'progress')
                assert settings.read_bytes()==before_settings
                if mode=='legacy-interrupted':
                    assert not active.exists() and core.scan(interrupted.control)==owned_before
                    assert core.scan(default)==fallback
                else:
                    assert core.scan(active)==owned_before
            elif mode=='legacy-backup':
                for overwrite in (True,False):
                    expect(400,'backup-layer',{'layer':'store','destinationPath':str(active),'overwrite':overwrite})
                assert core.scan(active)==owned_before and core.scan(default)==fallback
                # The legacy process was started on a different, unowned root.
                # It must not claim a managed destination or recreate a missing
                # root while the guarded writer owns its interrupted promotion.
                expect(400,'path',{'path':str(active)})
                write(other,'interrupted original')
                pending=core.Transaction(other)
                pending.control.mkdir()
                write(pending.stage,'interrupted successor')
                pending.write_plan(pending.snapshot(other),pending.snapshot(pending.stage))
                other.rename(pending.backup)
                recovery=core.scan(pending.control)
                expect(400,'path',{'path':str(other),'createIfMissing':True})
                assert not other.exists() and core.scan(pending.control)==recovery
                assert facade.get_active_store_root()==default and settings.exists()==(before_settings is not None)
                if before_settings is not None:assert settings.read_bytes()==before_settings
                assert core.scan(active)==owned_before and core.scan(default)==fallback
                assert label(expect(200,'load')['state'])=='source'
            elif mode in ('legacy','original'):
                expect(200,'save',payload('legacy'));loaded=expect(200,'load');assert label(loaded['state'])=='legacy'
                assert 'generation' not in loaded['status']
            elif mode in ('legacy-metadata-reload','api-metadata-reload'):
                import importlib
                guarded = mode.startswith('api')
                initial = workspace_metadata_payload('workspace-initial')
                precondition = expect(200,'load')['status'].get('generation')
                assert bool(precondition) == guarded
                acknowledged = expect(200,'save',initial,precondition)['status'].get('generation')
                before = core.scan(default)
                importlib.reload(facade)
                reloaded = expect(200,'load')
                check_workspace_metadata(reloaded['state'],initial)
                assert core.scan(default) == before
                fresh = reloaded['status'].get('generation')
                assert (bool(fresh) and fresh!=acknowledged) if guarded else fresh is None
                successor = workspace_metadata_payload('workspace-successor')
                if guarded:
                    expect(409,'save',successor,acknowledged)
                    assert core.scan(default) == before
                expect(200,'save',successor,fresh)
                importlib.reload(facade)
                check_workspace_metadata(expect(200,'load')['state'],successor)
            elif mode=='api':
                start=expect(200,'load');assert start['state'] is None
                token=start['status']['generation'];assert token.startswith('v3:') and token.endswith(':absent')
                expect(428,'save',payload('a'));expect(400,'save',payload('a'),'malformed');expect(400,'save',payload('a'),token,True)
                saved=expect(200,'save',payload('a'),token);new=saved['status']['generation'];assert new!=token
                before=core.scan(default);loaded=expect(200,'load');assert label(loaded['state'])=='a' and loaded['status']['generation']==new and core.scan(default)==before
                assert len(loaded['state']['bookmarks']['links'])==2
                advisory=expect(200,'status');assert advisory['savePrecondition'] is False and 'generation' not in advisory
                expect(409,'save',payload('stale'),token);expect(400,'save',payload('stale'),advisory['changeHint'])
                for path in ('normalize-filenames','backup-layer','import-layer','pick-folder'):expect(409,path,{})
                for fn,args in ((facade.write_modular_state,(payload('unsafe'),)),(facade._write_modular_state_full,(payload('unsafe'),)),(facade.normalize_modular_bookmark_filenames,()),(facade._write_state_to_root,(payload('unsafe'),other))):
                    try:fn(*args)
                    except RuntimeError:pass
                    else:raise AssertionError('Unconditional mutation bypass')
                assert core.scan(default)==before
                scope=next((default/'tabs').iterdir());expect(400,'path',{'path':str(scope)},new)
                assert not any(default.rglob('*.dex-lock')) and core.scan(default)==before
                # Progress remains readable during another thread's operation boundary.
                with facade._STATE_LOCK:expect(200,'progress')
                with ThreadPoolExecutor(max_workers=2) as pool:
                    results=list(pool.map(lambda n:req('save',payload(n),new),('b','c')))
                assert sorted(r[0] for r in results)==[200,409],results
                winning=expect(200,'load');assert label(winning['state']) in ('b','c');winning_token=winning['status']['generation']
                with patch('server_modules.eve_state_store_transaction_facade.os.replace',side_effect=OSError('injected')):
                    expect(400,'path',{'path':str(other)},winning_token)
                assert facade.get_active_store_root()==default and expect(200,'load')['status']['generation']==winning_token
                switched=expect(200,'path',{'path':str(other)},winning_token);assert switched['rootPath']==str(other)
                expect(409,'save',payload('cross-root'),winning_token);assert label(expect(200,'load')['state'])=='other'
                expect(200,'path',{'path':str(default)},expect(200,'load')['status']['generation']);expect(409,'save',payload('old-epoch'),winning_token)
                assert label(expect(200,'load')['state'])==label(winning['state'])
            else:raise ValueError(mode)
        finally:server.shutdown();thread.join(5)
    print(f'ACTUAL_FACADE_CASE_PASS {mode} pid={os.getpid()} port={server.server_port}',flush=True)


class ActualFacadeContracts(unittest.TestCase):
    def run_case(self, mode):
        with tempfile.TemporaryDirectory(prefix='eve-facade-') as d:
            parent=Path(d).resolve();source=parent/'source';case=parent/'case';case.mkdir();(source/'server_modules').mkdir(parents=True)
            for path in sorted((ROOT/'server_modules').glob('eve_state_store*.py')):
                assert path.is_file() and not path.is_symlink() and not getattr(path.lstat(),'st_file_attributes',0)&0x400
                shutil.copyfile(path,source/'server_modules'/path.name)
            env={k:v for k,v in os.environ.items() if k.upper() in {'PATH','PATHEXT','SYSTEMROOT','WINDIR','COMSPEC','TEMP','TMP','USERPROFILE','LOCALAPPDATA','APPDATA','HOME','SYSTEMDRIVE','LANG','LC_ALL'}}
            result=subprocess.run([sys.executable,'-I','-B',str(Path(__file__).resolve()),'--case',str(source),str(case),mode],
                cwd=case,env=env,capture_output=True,text=True,encoding='utf8',errors='replace',timeout=150)
            self.assertEqual(result.returncode,0,result.stdout+'\n'+result.stderr)
            self.assertIn('ACTUAL_FACADE_CASE_PASS '+mode,result.stdout)
            print(result.stdout.strip(),flush=True)
    def test_actual_http_and_selection(self):self.run_case('api')
    def test_actual_old_moved_startup(self):self.run_case('old-moved')
    def test_actual_new_promoted_startup(self):self.run_case('new-promoted')
    def test_actual_ambiguous_startup(self):self.run_case('ambiguous')
    def test_actual_scoped_startup_hold(self):self.run_case('scoped')
    def test_actual_corrupt_settings_hold(self):self.run_case('corrupt')
    def test_actual_legacy_disabled(self):self.run_case('legacy')
    def test_legacy_workspace_metadata_reloads(self):self.run_case('legacy-metadata-reload')
    def test_managed_workspace_metadata_survives_succession(self):self.run_case('api-metadata-reload')
    def test_legacy_holds_transaction_owned_store(self):self.run_case('legacy-owned')
    def test_legacy_preserves_interrupted_promotion(self):self.run_case('legacy-interrupted')
    def test_legacy_cannot_overwrite_transaction_owned_backup(self):self.run_case('legacy-backup')

if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='--case':actual_case(Path(sys.argv[2]).resolve(),Path(sys.argv[3]).resolve(),sys.argv[4])
    else:
        install_scope(ROOT)
        if '--helper-only' in sys.argv:unittest.main(argv=[sys.argv[0],'HelperContracts'],verbosity=2)
        else:unittest.main(verbosity=2)
