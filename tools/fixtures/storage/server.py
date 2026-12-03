"""Disposable real storage HTTP fixture, with explicit browser script allowlist."""
import json, os, sys, threading
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
# Isolated Python disables the script directory on sys.path.
sys.path.insert(0,str(Path(__file__).resolve().parent))
from eveos_storage_fixture_inputs import browser_scripts, read_inventory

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
store_assets=read_inventory(source)
scripts=browser_scripts(store_assets,lane)
files={route:source/path for route,path in scripts.items()}
def tags(routes):
    return ''.join(f'<script src="{key}"></script>' for key in routes)
routes=store_assets['browserRoutes']
idb_html=tags(routes['idb'])
module_tags=tags(route for route in routes['modules'] if route!='/module/api.store.js')
intro='<!doctype html><meta charset="utf-8"><script>window.fixture='+json.dumps(payload('initial'))+';window.fixtureLane='+json.dumps(lane)+';</script>'
if lane in ('backup','restore','settings','selection','selection-store'):
    intro+='<script>window.snapshotPaths='+json.dumps({k:str(case/('snapshot-'+k)) for k in ('good','dirty','stale','rollback','bad','lost','bad-fingerprint')})+';</script>'
if lane in ('core-persist','selection-store'):
    core_html=idb_html+tags(routes['core'])+tags(routes['library'])
    if lane=='selection-store': intro+=core_html
if lane in ('store','store-apply','selection-store'):
    intro+=tags(key for key in files if key=='/store-seed.js' or key.startswith(('/audio-','/store/')))
settings=''
if lane=='settings':
    intro+='<input id="modularStorePathInput"><input id="modularStoreCreateIfMissing" type="checkbox"><input id="modularLayerPathInput"><select id="modularLayerScope"><option value="store">Store</option><option value="card">Card</option></select>'
    for name,value in [('Workspace','main'),('Category','Fixture'),('Folder',''),('Bookmark','')]:
        intro+=f'<select id="modularLayer{name}Select"><option value="{value}">{value}</option></select>'
    settings='<script>Object.assign(window.EveDataStore._modularSync,window.EveDataStore._modularSync.contextSyncApi,{apiReady:true,init:()=>{}});</script><script src="/module/core.js"></script>'
    settings+=tags(route for route in routes['settings'] if route!='/module/core.js')
html=(intro+('' if lane=='selection-store' else idb_html)+module_tags+'<script>window.EveDataStore._modularSync.engineReady=true;</script><script src="/module/api.store.js"></script>'+settings+'<script src="/probe.js"></script>').encode()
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
