"""Guarded merge tests: synthetic adversarial controls and actual layer/writer qualification."""
import copy
import sys
import tempfile
import unittest
from pathlib import Path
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
    def test_actual_card(self):self.check_scope('card')
    def test_actual_tab(self):self.check_scope('tab')

if __name__=='__main__':
    if '--guard-only' in sys.argv:unittest.main(argv=[sys.argv[0],'GuardContracts'],verbosity=2)
    else:unittest.main(verbosity=2)
