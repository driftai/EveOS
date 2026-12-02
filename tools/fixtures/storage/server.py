"""Disposable real storage HTTP fixture, with explicit browser script allowlist."""
import json, os, sys, threading
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
source=Path(sys.argv[1]).resolve(); case=Path(sys.argv[2]).resolve(); ready=Path(sys.argv[3]).resolve(); lane=sys.argv[4] if len(sys.argv)>4 else 'synthetic'
assert lane in ('synthetic','store','store-apply','backup','restore','settings','selection','selection-store','core-persist')
assert Path.cwd().resolve()==case and source!=case and case not in source.parents and source not in case.parents
sys.path.insert(0,str(source/'tools/smoke'))
from modular_storage_facade_smoke import install_scope,payload
install_scope(source)
os.environ['EVEOS_STORAGE_TRANSACTION_GATE']='1';os.environ['EVEOS_STORAGE_SCOPED_GATE']='1'
from server_modules import eve_state_store as facade
assert Path(facade.__file__).resolve()==source/'server_modules/eve_state_store.py'
assert facade.get_active_store_root()==case/'data/modular-state'
base=source/'js/modules/features/modular-state-sync'
store_assets=json.loads(Path(__file__).with_name('store-scripts.json').read_bytes())
names=['capture.codec','capture.full','capture.cache','shared','engine.sync','selection-owners','api.context.sync']
files={f'/module/{x}.js':base/f'modular-state-sync.{x}.js' for x in names}
files['/module/api.context.sync.js']=source/store_assets['selectionShared']['contextSync']
files['/module/api.store.js']=base/'modular-state-sync.api.store.js'
files['/idb.js']=source/store_assets['selectionShared']['idb']
files['/idb-promotion.js']=source/store_assets['selectionShared']['idbPromotion']
files['/module/selection-owners.js']=source/store_assets['selectionShared']['selectionOwners']
idb_html='<script src="/idb-promotion.js"></script><script src="/idb.js"></script>'
files['/probe.js']=Path(__file__).with_name('restore-probe.js' if lane=='restore' else ('backup-probe.js' if lane=='backup' else ('probe.js' if lane=='synthetic' else 'store-probe.js')))
if lane=='selection-store': files['/probe.js']=Path(__file__).with_name('selection-store-probe.js')
if lane=='selection': files['/probe.js']=Path(__file__).with_name('selection-browser-probe.js')
if lane=='settings': files['/probe.js']=Path(__file__).with_name('settings-probe.js')
intro='<!doctype html><meta charset="utf-8"><script>window.fixture='+json.dumps(payload('initial'))+';window.fixtureLane='+json.dumps(lane)+';</script>'
if lane in ('backup','restore','settings','selection','selection-store'):
    intro+='<script>window.snapshotPaths='+json.dumps({k:str(case/('snapshot-'+k)) for k in ('good','dirty','stale','rollback','bad','lost','bad-fingerprint')})+';</script>'
if lane in ('core-persist','selection-store'):
    core_html=idb_html
    for name in ('storage.runtime.shared','storage.runtime.backend','storage.runtime.io','storage.delta','storage','storage.load'):
        key=f'/core/{name}.js';files[key]=source/'js/modules/core'/f'{name}.js';core_html+=f'<script src="{key}"></script>'
    for name in ('library-state.js','library-storage.js','library-connections-components/lc-state.js'):
        key='/library/'+name;files[key]=source/'js/modules/features/library'/name;core_html+=f'<script src="{key}"></script>'
    if lane=='selection-store': intro+=core_html
if lane in ('store','store-apply','selection-store'):
    files['/store-seed.js']=Path(__file__).with_name('store-seed.js')
    files['/audio-recovery.js']=source/'js/modules/features/audioflix/audioflix.state.recovery.js'
    intro+='<script src="/store-seed.js"></script><script src="/audio-recovery.js"></script>'
    if lane=='selection-store':
        files['/audio-mirror.js']=source/'js/modules/features/audioflix/audioflix.state.mirror.js'
        intro+='<script src="/audio-mirror.js"></script>'
    store_paths=store_assets['storePaths']
    for i,name in enumerate(store_paths):
        key=f'/store/{i}.js';files[key]=source/name;intro+=f'<script src="{key}"></script>'
if lane=='core-persist':
    files['/probe.js']=Path(__file__).with_name('core-persist-probe.js')
settings=''
if lane=='settings':
    intro+='<input id="modularStorePathInput"><input id="modularStoreCreateIfMissing" type="checkbox"><input id="modularLayerPathInput"><select id="modularLayerScope"><option value="store">Store</option><option value="card">Card</option></select>'
    for name,value in [('Workspace','main'),('Category','Fixture'),('Folder',''),('Bookmark','')]:
        intro+=f'<select id="modularLayer{name}Select"><option value="{value}">{value}</option></select>'
    for name in ('store.path','ui','store.actions'):
        key=f'/settings/{name}.js';files[key]=source/'js/modules/modals'/f'modal-settings.modular.{name}.js';settings+=f'<script src="{key}"></script>'
    files['/module/core.js']=base/'modular-state-sync.core.js'
    settings='<script>Object.assign(window.EveDataStore._modularSync,window.EveDataStore._modularSync.contextSyncApi,{apiReady:true,init:()=>{}});</script><script src="/module/core.js"></script>'+settings
html=(intro+('' if lane=='selection-store' else idb_html)+''.join(f'<script src="/module/{x}.js"></script>' for x in names)+'<script>window.EveDataStore._modularSync.engineReady=true;</script><script src="/module/api.store.js"></script>'+settings+'<script src="/probe.js"></script>').encode()
if lane=='core-persist': html=('<!doctype html><meta charset="utf-8">'+core_html+'<script src="/probe.js"></script>').encode()
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def reply(self,content,kind):
        self.send_response(200);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(content)));self.end_headers();self.wfile.write(content)
    def do_GET(self):
        if self.path=='/':return self.reply(html,'text/html; charset=utf-8')
        if self.path in files:return self.reply(files[self.path].read_bytes(),'text/javascript; charset=utf-8')
        url=urlsplit(self.path)
        if url.path.startswith('/api/eve-state/modular/') and facade.handle_get_request(self,url.path,parse_qs(url.query)):return
        self.send_error(404)
    def do_POST(self):
        if self.path.startswith('/api/eve-state/modular/') and facade.handle_post_request(self,self.path):return
        self.send_error(404)
with ThreadingHTTPServer(('127.0.0.1',0),Handler) as server:
    ready.with_suffix('.tmp').write_text(json.dumps({'port':server.server_port}),encoding='utf8');ready.with_suffix('.tmp').replace(ready)
    server.serve_forever()
