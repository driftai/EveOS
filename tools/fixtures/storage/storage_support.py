"""Shared synthetic storage seed and isolated facade bootstrap."""
import json,os,sys,threading,types
from pathlib import Path

def need(ok, msg):
    if not ok: raise AssertionError(msg)


def dump(path, value):
    with path.open('w', encoding='utf8') as fp:
        json.dump(value,fp,sort_keys=True);fp.flush();os.fsync(fp.fileno())


def fixture(label):
    return {'metadata': {'version':'fixture'}, 'bookmarks': {'links': [
        {'id':'a','title':label,'url':'https://example.invalid/a','workspace':'main','category':'Fixture'},
        {'id':'b','title':'other','url':'https://example.invalid/b','workspace':'other','category':'Other'}],
        'config':{'activeWorkspace':'main','workspaces':[{'id':'main','name':'Main','icon':'home','subTabs':[]},
                  {'id':'other','name':'Other','icon':'folder','subTabs':[]}], 'marker':label},'folders':{},'pins':[]},
        'library':{'categories':{},'connections':[]},'knowledge':{'scopedStorage':{'test':label}},
        'audioflix':{'music':[],'soundboard':[]}}


def install(source):
    pkg=types.ModuleType('server_modules');pkg.__path__=[str(source/'server_modules')];pkg.__package__='server_modules';sys.modules[pkg.__name__]=pkg
    for name in ('agent_management_api','tlo_chat'):
        mod=types.ModuleType('server_modules.'+name);mod.handle_get_request=mod.handle_post_request=lambda *a:False;sys.modules[mod.__name__]=mod


def facade(case, synthetic):
    root=case/'data'/'modular-state';root.parent.mkdir(exist_ok=True)
    os.environ['EVEOS_STORAGE_TRANSACTION_GATE']='1';os.environ['EVEOS_STORAGE_SCOPED_GATE']='1'
    if not synthetic:
        from server_modules import eve_state_store as api
        return api._TRANSACTION_FACADE
    from server_modules.eve_state_store_transaction_facade import FullStoreFacade
    def read(root):return json.loads((root/'_meta'/'config.json').read_text(encoding='utf8'))
    def write(root,state,progress):
        (root/'_meta').mkdir(parents=True);(root/'tabs').mkdir()
        (root/'_meta'/'store.json').write_text(json.dumps({'format':'eveos.modular-state.v1','version':1}),encoding='utf8')
        (root/'_meta'/'config.json').write_text(json.dumps(state),encoding='utf8');return {'ok':True}
    f=FullStoreFacade(default=root,settings=case/'data'/'settings.json',resolve_target=lambda p:(p,p,{'layer':'store','requestedPath':str(p)}),load_settings=lambda:(root,False),read=read,write=write,status=lambda p:{'path':str(p)},lock=threading.RLock());f.startup();return f


