"""Guarded merge tests: synthetic adversarial controls and actual layer/writer qualification."""
import copy
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch
from modular_storage_facade_smoke import install_scope, payload

ROOT=Path(__file__).resolve().parents[2]
install_scope(ROOT)
from server_modules.eve_state_store_scoped_merge import merge_scoped_state


def project(state,layer,workspace_id,category_name=''):
    p=copy.deepcopy(state); p.pop('audioflix',None)
    p['metadata']={'type':'workspace' if layer=='tab' else 'card','workspaceId':workspace_id}
    if category_name:p['metadata']['categoryName']=category_name
    p['bookmarks']['links']=[r for r in p['bookmarks']['links'] if r['workspace']==workspace_id and (not category_name or r['category']==category_name)]
    return p


def merge(base,incoming,**scope):
    selected={r['id'] for r in project(base,**scope)['bookmarks']['links']}
    base['bookmarks']['links']=[r for r in base['bookmarks']['links'] if r['id'] not in selected]+incoming['bookmarks']['links']
    base.pop('audioflix');base['knowledge']={'scopedStorage':{}};base['bookmarks']['config']={}
    return base


class GuardContracts(unittest.TestCase):
    def setUp(self):
        self.base=payload('original');self.scope=dict(layer='card',workspace_id='main',category_name='Fixture')
        self.incoming=project(self.base,**self.scope)
    def call(self,fn=merge):return merge_scoped_state(self.base,self.incoming,**self.scope,extract=project,merge=fn)

    def test_invalid_record_ids_fail_before_merge(self):
        for invalid in ('', None, 42):
            with self.subTest(invalid=invalid):
                self.incoming['bookmarks']['links'][0]['id'] = invalid
                with self.assertRaisesRegex(ValueError, 'Missing record ID'):
                    self.call(lambda *args, **kwargs: self.fail('invalid row reached merge'))

    def test_restored_folder_chain_skips_blank_steps(self):
        from server_modules.eve_state_store_files_workspaces import normalize_library_folder_view
        view = normalize_library_folder_view({'root': 'folder:one', 'chain': [
            {'selection': '  '}, {'selection': ' child:two '}, {}, {'selection': 'all'}
        ]})
        self.assertEqual(view['root'], 'folder:one')
        self.assertEqual(view['chain'], [{'selection': 'child:two'}, {'selection': 'all'}])

    def test_ingested_record_follows_renamed_bookmark_file(self):
        from server_modules.eve_state_store_io_read_ingest import _read_bookmark_payload_record
        with tempfile.TemporaryDirectory() as directory:
            original = Path(directory) / 'legacy.json'
            original.write_text(json.dumps({'bookmark': {'id': 'abc', 'title': 'Current'}}), encoding='utf8')
            record = _read_bookmark_payload_record(original, 'main', 'Docs', 'main::Docs', 'nested')
            current = Path(record['source_path'])
            self.assertFalse(original.exists())
            self.assertEqual(current.parent, original.parent)
            self.assertEqual(json.loads(current.read_text(encoding='utf8'))['bookmark']['id'], 'abc')
            self.assertEqual(record['mtime_ns'], current.stat().st_mtime_ns)
            self.assertEqual(record['bookmark']['folderId'], 'nested')

    def test_scoped_knowledge_is_detached_from_live_preferences(self):
        from server_modules.eve_state_store_layers_knowledge import _normalize_knowledge_state
        prefs = {'filters': ['saved']}
        state = _normalize_knowledge_state({'scopedStorage': {'Docs': {'apiSearchPrefs': prefs}}})
        copy_prefs = state['scopedStorage']['docs']['apiSearchPrefs']
        self.assertEqual(copy_prefs, prefs)
        copy_prefs['filters'].append('new')
        self.assertEqual(prefs, {'filters': ['saved']})

    def test_scoped_export_keeps_only_connections_to_included_entries(self):
        from server_modules.eve_state_store_layers_summary import _filter_state_for_gemini_scope
        self.base['library'] = {
            'categories': {'main::Fixture': {'entries': [{'id': 'included'}]},
                           'main::Other': {'entries': [{'id': 'excluded'}]}},
            'connections': [{'id': 'one', 'libraryEntryId': 'included'},
                            {'id': 'two', 'libraryEntryId': 'excluded'}]
        }
        selected = _filter_state_for_gemini_scope(self.base, scope='card', workspace_id='main', category_name='Fixture')
        self.assertEqual([row['id'] for row in selected['library']['connections']], ['one'])

    def test_preserves_global_sections(self):
        self.incoming['bookmarks']['links'][0]['title']='changed';r=self.call()
        self.assertEqual(r['audioflix'],self.base['audioflix']);self.assertEqual(r['knowledge'],self.base['knowledge']);self.assertEqual(r['bookmarks']['config'],self.base['bookmarks']['config']);self.assertEqual(r['bookmarks']['links'][-1]['title'],'changed');self.assertEqual(self.base['bookmarks']['links'][0]['title'],'original')
    def test_foreign_payload_rejected(self):
        self.incoming['bookmarks']['links'].append(self.base['bookmarks']['links'][1]);self.assertRaises(ValueError,self.call)
    def test_duplicate_rejected(self):
        self.incoming['bookmarks']['links']*=2;self.assertRaises(ValueError,self.call)
    def test_collision_rejected(self):
        self.incoming['bookmarks']['links'][0]['id']=self.base['bookmarks']['links'][1]['id'];self.assertRaises(ValueError,self.call)
    def test_global_edit_rejected(self):
        self.incoming['knowledge']['scopedStorage']['test']='unsafe';self.assertRaises(ValueError,self.call)
    def test_nested_global_json_type_change_refused(self):
        self.base['bookmarks']['config']['futureExtension']={'enabled': True}
        self.incoming['bookmarks']['config']['futureExtension']={'enabled': 1}
        with self.assertRaisesRegex(ValueError,'Global configuration or knowledge change held'):
            self.call()
    def test_nested_unrelated_map_json_type_change_refused(self):
        self.base['library']['categories']['Other']=[{'futureExtension':{'enabled':True}}]
        def scoped(state,**scope):
            result=project(state,**scope)
            result['library']['categories']={}
            return result
        def changed(base,incoming,**scope):
            result=merge(base,incoming,**scope)
            result['library']['categories']['Other'][0]['futureExtension']['enabled']=1
            return result
        with self.assertRaisesRegex(ValueError,'Scoped merge changed unrelated data: categories'):
            merge_scoped_state(self.base,self.incoming,**self.scope,extract=scoped,merge=changed)
    def test_wrong_selection_rejected(self):
        self.incoming['metadata']['categoryName']='Other';self.assertRaises(ValueError,self.call)
    def test_unrelated_loss_rejected(self):
        def loss(b,i,**s):
            r=merge(b,i,**s);r['bookmarks']['links']=r['bookmarks']['links'][1:];return r
        self.assertRaises(ValueError,self.call,loss)
    def test_incoming_loss_rejected(self):
        def loss(b,i,**s):
            r=merge(b,i,**s);r['bookmarks']['links']=r['bookmarks']['links'][:-1];return r
        self.assertRaises(ValueError,self.call,loss)
    def test_unsupported_scope_rejected(self):
        self.scope['layer']='folder';self.assertRaises(ValueError,self.call)
    def test_missing_global_audio_rejected(self):
        del self.base['audioflix'];self.assertRaises(ValueError,self.call)


class BackupContracts(unittest.TestCase):
    def setUp(self):
        # The legacy facade resolves its settings from cwd at import time.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        self.root = Path.cwd()
        spec = importlib.util.spec_from_file_location('fixture_store', ROOT / 'server_modules/eve_state_store.py')
        self.store = importlib.util.module_from_spec(spec)
        with patch.dict(os.environ, EVEOS_STORAGE_TRANSACTION_GATE='0'):
            spec.loader.exec_module(self.store)
        self.assertEqual(self.store.DATA_ROOT, self.root / 'data')
        self.active = self.root / 'selected'
        self.store.set_active_store_root(self.active, create_if_missing=True, persist=False)
        self.assertEqual(self.store.get_active_store_root(), self.active)
        self.store.write_modular_state(payload('selected'))
        self.destination = self.root / 'backups'
        self.destination.mkdir()
        self.marker = self.destination / 'existing.txt'
        self.marker.write_text('keep', encoding='utf8')

    def backup(self, **overrides):
        from server_modules.eve_state_store_api_post import handle_post_request
        body = json.dumps({'layer': 'store', 'destinationPath': str(self.destination)}).encode()
        handler = Mock(headers={'Content-Length': str(len(body))}, rfile=BytesIO(body), wfile=BytesIO())
        deps = dict(self.store._build_api_deps(), logger=Mock(), **overrides)
        self.assertTrue(handle_post_request(handler, '/api/eve-state/modular/backup-layer', deps))
        self.assertEqual(self.store.get_active_store_root(), self.active)
        self.assertEqual(self.marker.read_text(encoding='utf8'), 'keep')
        return handler.send_response.call_args.args[0], json.loads(handler.wfile.getvalue())

    def test_backup_reads_selected_store_and_keeps_existing_destination(self):
        code, result = self.backup()
        self.assertEqual(code, 200, result)
        saved = Path(result['destinationPath'])
        self.assertEqual(saved.parent, self.destination)
        restored = self.store._read_state_from_root(saved)
        self.assertEqual({row['id'] for row in restored['bookmarks']['links']}, {'selected-a', 'selected-b'})
        self.assertEqual(self.store.get_active_store_root(), self.active)

    def test_failed_backup_removes_only_its_partial_child(self):
        def fail_write(state, target, **kwargs):
            (target / 'partial').write_text('incomplete', encoding='utf8')
            raise OSError('fixture write failed')

        code, result = self.backup(write_state_to_root=fail_write)
        self.assertEqual(code, 400)
        self.assertIn('fixture write failed', result['error'])
        self.assertEqual(list(self.destination.iterdir()), [self.marker])


class ActualContracts(unittest.TestCase):
    def check_scope(self,layer):
        from server_modules.eve_state_store_layers import extract_layer_state,merge_layer_state
        from server_modules.eve_state_store_transaction_facade import build_facade
        from server_modules.eve_state_store_io import read_modular_state_raw,write_modular_state_full
        from server_modules.eve_state_store_runtime import ensure_clean_store,collect_status
        from server_modules.eve_state_store_paths import resolve_store_target
        import threading
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()/'store';settings=root.parent/'settings.json'
            facade=build_facade(root,settings,resolve_store_target,lambda:(root,False),read_modular_state_raw,write_modular_state_full,ensure_clean_store,collect_status,1,threading.RLock())
            initial=payload('original'); initial['audioflix']['music']=[{'id':'music-fixture'}]
            facade.save(initial,expected=facade.load()[1]['generation'])
            base,status=facade.load();scope=dict(layer=layer,workspace_id='main',category_name='Fixture' if layer=='card' else '')
            incoming=extract_layer_state(base,**scope)
            self.assertEqual(len(incoming['bookmarks']['links']),1)
            incoming['bookmarks']['links'][0]['title']='changed'
            legacy=merge_layer_state(base,incoming,**scope);self.assertNotIn('audioflix',legacy)
            result=merge_scoped_state(base,incoming,**scope)
            self.assertEqual(result['audioflix'],base['audioflix']);self.assertEqual(result['knowledge'],base['knowledge']);self.assertEqual(result['bookmarks']['config'],base['bookmarks']['config'])
            facade.save(result,expected=status['generation']);observed,_=facade.load()
            self.assertEqual({r['id']:r['title'] for r in observed['bookmarks']['links']},{'original-a':'changed','original-b':'original other'})
            self.assertEqual(observed['audioflix'],base['audioflix']);self.assertEqual(observed['knowledge'],base['knowledge']);self.assertEqual(observed['bookmarks']['config'],base['bookmarks']['config'])
            print('ACTUAL_SCOPED_MERGE_PASS '+layer,flush=True)
    def test_held_reset_clears_exact_card_and_order_atomically(self):
        import json
        import threading
        from server_modules.eve_state_store_io import read_modular_state_raw, write_modular_state_full
        from server_modules.eve_state_store_paths import resolve_store_target
        from server_modules.eve_state_store_runtime import collect_status, ensure_clean_store
        from server_modules.eve_state_store_transaction import StaleGeneration, scan
        from server_modules.eve_state_store_transaction_facade import build_facade

        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()/'store'
            facade=build_facade(root,root.parent/'settings.json',resolve_store_target,lambda:(root,False),
                read_modular_state_raw,write_modular_state_full,ensure_clean_store,collect_status,1,
                threading.RLock(),scoped_enabled=True)
            initial=payload('original')
            initial['bookmarks']['links'].append(
                {'id':'same-name','title':'Same name','url':'https://example.invalid/same',
                 'workspace':'other','category':'Fixture'})
            initial['bookmarks']['config']['categoryOrderByWorkspace']={
                'main':['Fixture','Sibling'],'other':['Fixture','Other']}
            for workspace,link_id in [('main','original-a'),('other','same-name')]:
                key,entry=f'{workspace}::Fixture',f'entry-{workspace}'
                initial['bookmarks']['folders'][key]={'nodes':[
                    {'id':f'{workspace}-folder','name':'Witness','parentId':None,'order':0,
                     'createdAt':'2026-01-01T00:00:00Z','updatedAt':'2026-01-01T00:00:00Z'}]}
                initial['library']['categories'][key]={
                    'dataType':'graphicNovels','entries':[{'id':entry,'title':workspace}]}
                initial['library']['connections'].append({
                    'id':f'connection-{workspace}','linkId':link_id,'workspace':workspace,
                    'categoryName':'Fixture','libraryEntryId':entry})
            initial['bookmarks']['pins']=[
                {'id':'scope-pin','targetType':'card','targetId':'main::Fixture','scopeType':'tab','order':0},
                {'id':'foreign-pin','targetType':'card','targetId':'other::Fixture','scopeType':'tab','order':1}]
            initial['audioflix']['music']=[{'id':'preserved'}]
            facade.save(initial,expected=facade.load()[1]['generation'])
            before,status=facade.load()
            with self.assertRaisesRegex(ValueError,'exact card selection'):
                facade.reset_selected_card(expected=status['generation'])
            selected=next(card.parent for card in root.rglob('card.json')
                if json.loads(card.read_text(encoding='utf8')).get('workspaceId')=='main'
                and json.loads(card.read_text(encoding='utf8')).get('categoryName')=='Fixture')
            facade.switch(selected)
            scoped,status=facade.load()
            self.assertEqual(len(scoped['bookmarks']['folders']),1)
            self.assertEqual(len(scoped['library']['connections']),1)
            snapshot=scan(root)
            from unittest.mock import patch
            with patch.object(facade.ready(),'write_raw',side_effect=OSError('injected stage refusal')):
                with self.assertRaises(OSError):
                    facade.reset_selected_card(expected=status['generation'])
            self.assertEqual(scan(root),snapshot)
            observed,retained_status=facade.load()
            self.assertEqual(retained_status['generation'],status['generation'])
            # Scope exports have a read-time timestamp, not a persisted owner value.
            observed['metadata'].pop('date')
            scoped['metadata'].pop('date')
            self.assertEqual(observed,scoped)
            applied=facade.reset_selected_card(expected=status['generation'])
            self.assertTrue(applied['ok'])
            with self.assertRaises((StaleGeneration,FileNotFoundError)):
                facade.reset_selected_card(expected=status['generation'])
            facade.switch(root)
            after,_=facade.load()
            self.assertEqual(after['bookmarks']['links'],
                [row for row in before['bookmarks']['links'] if row['id']!='original-a'])
            self.assertEqual(after['bookmarks']['config']['categoryOrderByWorkspace'],
                {'main':['Sibling'],'other':['Fixture','Other']})
            self.assertEqual(after['bookmarks']['folders'],
                {'other::Fixture':before['bookmarks']['folders']['other::Fixture']})
            expected_pin=dict(before['bookmarks']['pins'][1],order=0)
            self.assertEqual(after['bookmarks']['pins'],[expected_pin])
            self.assertEqual(after['library']['categories'],before['library']['categories'])
            self.assertEqual(after['library']['connections'],
                [row for row in before['library']['connections'] if row['workspace']=='other'])
            self.assertEqual(after['knowledge'],before['knowledge'])
            self.assertEqual(after['audioflix'],before['audioflix'])

    def test_tab_and_card_preserve_selected_link_connections_on_export_and_import(self):
        from server_modules.eve_state_store_layers import extract_layer_state, merge_layer_state

        incoming = payload('incoming')
        incoming['library']['connections'] = [
            {'id': 'within-card', 'workspace': 'main', 'categoryName': 'Fixture', 'linkId': 'other-link'},
            {'id': 'within-tab', 'workspace': 'main', 'categoryName': 'Other', 'linkId': 'other-link'},
            {'id': 'selected-link', 'workspace': 'different', 'categoryName': 'Other', 'linkId': 'incoming-a'},
            {'id': 'unrelated', 'workspace': 'different', 'categoryName': 'Other', 'linkId': 'other-link'},
        ]
        from server_modules.eve_state_store_layers_shared import _connections_for_scope
        records = incoming['library']['connections']
        self.assertEqual([row['id'] for row in _connections_for_scope(records, 'main', {'incoming-a'})],
                         ['within-card', 'within-tab', 'selected-link'])
        self.assertEqual([row['id'] for row in _connections_for_scope(records, 'main', {'incoming-a'}, 'Fixture')],
                         ['within-card', 'selected-link'])
        for layer in ('tab', 'card'):
            with self.subTest(layer=layer):
                scope = dict(layer=layer, workspace_id='main', category_name='Fixture')
                for state in (extract_layer_state(incoming, **scope),
                              merge_layer_state(payload('base'), incoming, **scope)):
                    self.assertEqual([row['id'] for row in state['library']['connections']], ['selected-link'])

    def test_actual_card(self):self.check_scope('card')
    def test_actual_tab(self):self.check_scope('tab')

if __name__=='__main__':
    if '--guard-only' in sys.argv:unittest.main(argv=[sys.argv[0],'GuardContracts'],verbosity=2)
    else:unittest.main(verbosity=2)
