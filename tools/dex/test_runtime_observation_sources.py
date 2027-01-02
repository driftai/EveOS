"""Native observation fidelity: exact browser sources and independent V8 captures."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import execution_observations as eo


@unittest.skipUnless(shutil.which('node'), 'Node required')
class RuntimeObservationSources(unittest.TestCase):
    def test_node_vm_rejects_changed_source_at_matching_filename(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root/'real.js').write_text('globalThis.value=1;')
            (root/'forged.js').write_text('globalThis.value=2;')
            (root/'module.cjs').write_text('module.exports=7;')
            (root/'module.mjs').write_text('export const value=8;')
            (root/'worker.cjs').write_text("require('node:worker_threads').parentPort.postMessage(9);")
            (root/'forged-script.js').write_text('globalThis.value=4;')
            (root/'probe.cjs').write_text(r"""
const vm=require('node:vm'),fs=require('node:fs'),path=require('node:path');
const assert=require('node:assert/strict');
for (const [name,source] of [['real.js',fs.readFileSync('real.js','utf8')],['forged.js','globalThis.value=3;']]) {
 const context={};
 vm.runInNewContext(source,context,{filename:path.resolve(name)});
 assert.equal(context.value,name==='real.js'?1:3);
}
assert.equal(require('./module.cjs'),7);
new vm.Script('globalThis.value=5;',{filename:path.resolve('forged-script.js')}).runInNewContext({});
(async()=>{
 assert.equal((await import('./module.mjs')).value,8);
 const {Worker}=require('node:worker_threads');
 const worker=new Worker(path.resolve('worker.cjs'));
 assert.equal(await new Promise((resolve,reject)=>{worker.once('message',resolve);worker.once('error',reject)}),9);
})().catch(error=>{console.error(error);process.exitCode=1});
""")
            code, _, ranges = eo.run(str(root), ['node','probe.cjs'])
            self.assertEqual(code, 0)
            self.assertTrue(eo.executed(ranges.get('real.js', []),0))
            self.assertTrue(eo.executed(ranges.get('module.cjs', []),0))
            self.assertNotIn('forged.js', ranges)
            self.assertNotIn('forged-script.js', ranges)
            self.assertTrue(eo.executed(ranges.get('module.mjs', []),7))
            self.assertTrue(eo.executed(ranges.get('worker.cjs', []),0))
    def test_extension_package_and_source_must_both_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            package = root/'data/runtime/smoke-results/extension-browser/official-fixture/package'
            module = root/'node_modules/playwright'
            module.mkdir(parents=True)
            for folder in (root/'extension', root/'tools/nexus', package/'modules/nexus'):
                folder.mkdir(parents=True)
            (root/'extension/modules.json').write_text(json.dumps({
                'modules': [{'id':'nexus', 'source':'tools/nexus'}]}))
            for rel in ('good.js', 'mutated.js', 'wrong-worker.js', 'wrong-basis.js'):
                (root/'tools/nexus'/rel).write_text('work();')
                (package/'modules/nexus'/rel).write_text('bad();' if rel=='mutated.js' else 'work();')
            (module/'index.js').write_text(r"""
const { EventEmitter } = require('events');
const host = 'a'.repeat(32), absent = 'b'.repeat(32);
const row = (id, name) => ({url: 'chrome-extension://' + id + '/modules/nexus/' + name,
  source: 'work();', functions: [{ranges: [{startOffset: 0,endOffset: 7,count: 1}]}]});
exports.chromium = {
  async launchPersistentContext() {
    const ctx = new EventEmitter();
    const page = Object.assign(new EventEmitter(), { context: () => ctx, close: async () => {},
      coverage: {startJSCoverage: async () => {}, stopJSCoverage: async () => [
        row(host,'good.js'),row(host,'mutated.js'),row(absent,'wrong-worker.js'),
        row(host,'unregistered/wrong-basis.js')] }});
    return Object.assign(ctx,{pages: () => [page],close: async () => {},
      serviceWorkers: () => [{url: () => 'chrome-extension://'+host+'/worker.js'}]});
  }, async launch() {} };
""")
            (root/'probe.cjs').write_text(r"""
(async () => {
 const {chromium} = require('playwright'), dir = require('path').resolve(process.argv[2]);
 const ctx = await chromium.launchPersistentContext('profile', {args: [
   '--load-extension='+dir,'--disable-extensions-except='+dir]});
 ctx.__dexExtensionSource = process.argv[3] || 'extension';
 await ctx.close();
})()
""")
            rc, _, js = eo.run(str(root), ['node', 'probe.cjs', str(package)])
            self.assertEqual(rc, 0)
            self.assertEqual(js.get('tools/nexus/good.js'), [(0, 7, 1)])
            self.assertNotIn('tools/nexus/mutated.js', js)
            self.assertNotIn('tools/nexus/wrong-worker.js', js)
            self.assertNotIn('tools/nexus/wrong-basis.js', js)
            outside = root/'unowned/package'
            shutil.copytree(package, outside)
            rc, _, js = eo.run(str(root), ['node', 'probe.cjs', str(outside)])
            self.assertEqual(rc, 0)
            self.assertNotIn('tools/nexus/good.js', js)

            rc, _, js = eo.run(str(root), ['node', 'probe.cjs', str(package), 'tools/unregistered'])
            self.assertEqual(rc, 0)
            self.assertNotIn('tools/nexus/good.js', js)


    def test_owned_real_chromium_popup_is_attributed(self):
        # Use the existing checked-in Playwright installation, not the owner's browser.
        repo = Path(__file__).resolve().parents[2]
        modules = Path(__import__('os').environ.get('DEX_EXTENSION_TEST_REPO', str(repo))) / 'node_modules'
        check = subprocess.run(['node','-e',
            "console.log(require('playwright').chromium.executablePath())"],
            cwd=modules.parent,capture_output=True,text=True)
        if check.returncode or not Path(check.stdout.strip()).is_file():
            self.skipTest('Installed Playwright Chromium required')
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            package=root/'data/runtime/smoke-results/extension-browser/official-fixture/package'
            package.mkdir(parents=True)
            source=root/'extension'
            source.mkdir()
            (source/'modules.json').write_text('{"modules":[]}')
            js='function used(){ return 5; }\nfunction unused(){ return 9; }\nwindow.value=used();'
            (source/'popup.js').write_text(js)
            (package/'popup.js').write_text(js)
            (package/'popup.html').write_text('<script src="popup.js"></script>')
            worker_js = 'function usedWorker(){return 7;}\nfunction unusedWorker(){return 11;}\nself.compute=usedWorker;'
            (source/'worker.js').write_text(worker_js)
            (package/'worker.js').write_text(worker_js)
            (package/'manifest.json').write_text(json.dumps({'manifest_version':3,'name':'DEX fixture',
                'version':'1.0.0','background':{'service_worker':'worker.js'},'action':{'default_popup':'popup.html'}}))
            (root/'probe.cjs').write_text(r"""
const {chromium}=require('node:module').createRequire(process.argv[2])('playwright');
(async()=>{
const dir=require('path').resolve(process.argv[3]);
const ctx=await chromium.launchPersistentContext('profile',{channel:'chromium',headless:true,
 args:['--load-extension='+dir,'--disable-extensions-except='+dir]});
try{
 ctx.__dexExtensionSource='extension';
 const worker=ctx.serviceWorkers()[0]||await ctx.waitForEvent('serviceworker',{timeout:15000});
 if(await worker.evaluate(()=>self.compute())!==7)throw Error('Worker did not run');
 const page=await ctx.newPage();
 await page.goto('chrome-extension://'+new URL(worker.url()).host+'/popup.html');
 if(await page.evaluate(()=>window.value)!==5)throw Error('Fixture did not run');
 await page.close();
}finally{await ctx.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
""")
            code, _, ranges=eo.run(str(root),['node','probe.cjs',str(modules.parent/'package.json'),str(package)])
            self.assertEqual(code,0)
            observed=ranges.get('extension/popup.js',[])
            self.assertTrue(eo.executed(observed,js.index('return 5')))
            self.assertFalse(eo.executed(observed,js.index('return 9')))
            background=ranges.get('extension/worker.js',[])
            self.assertTrue(eo.executed(background,worker_js.index('return 7')))
            self.assertFalse(eo.executed(background,worker_js.index('return 11')))
    def test_esm_playwright_entry_records_exact_injected_source(self):
        repo = Path(__file__).resolve().parents[2]
        modules = Path(__import__('os').environ.get('DEX_EXTENSION_TEST_REPO', str(repo))) / 'node_modules'
        entry=modules/'playwright/index.mjs'
        check=subprocess.run(['node','-e',"console.log(require('playwright').chromium.executablePath())"],
                             cwd=modules.parent,capture_output=True,text=True)
        if check.returncode or not Path(check.stdout.strip()).is_file() or not entry.is_file():
            self.skipTest('Installed Playwright Chromium required')
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            js='function used(){return 5;}\nfunction unused(){return 9;}\nwindow.value=used();'
            (root/'app.js').write_text(js)
            (root/'probe.mjs').write_text(r"""
import {pathToFileURL} from 'node:url';
const {chromium}=await import(pathToFileURL(process.argv[2]).href);
const browser=await chromium.launch({headless:true});
try{
 const page=await browser.newPage(); await page.setContent('<main></main>');
 await page.addScriptTag({path:process.argv[3]});
 if(await page.evaluate(()=>window.value)!==5)throw Error('Fixture did not run');
}finally{await browser.close();}
""")
            code, _, ranges=eo.run(str(root),['node','probe.mjs',str(entry),str(root/'app.js')])
            self.assertEqual(code,0)
            observed=ranges.get('app.js',[])
            self.assertTrue(eo.executed(observed,js.index('return 5')))
            self.assertFalse(eo.executed(observed,js.index('return 9')))

    def test_inline_browser_callbacks_require_verified_caller_and_executed_body(self):
        repo = Path(__file__).resolve().parents[2]
        modules = Path(__import__('os').environ.get('DEX_EXTENSION_TEST_REPO', str(repo))) / 'node_modules'
        check = subprocess.run(['node', '-e', "console.log(require('playwright').chromium.executablePath())"],
                               cwd=modules.parent, capture_output=True, text=True)
        if check.returncode or not Path(check.stdout.strip()).is_file():
            self.skipTest('Installed Playwright Chromium required')
        with tempfile.TemporaryDirectory(prefix='callback test ') as tmp:
            root = Path(tmp).resolve()
            (root/'tools').mkdir()
            src = r"""
import {pathToFileURL} from 'node:url';
import fs from 'node:fs';
const {chromium} = await import(pathToFileURL(process.argv[2]).href);
const browser = await chromium.launch();
try {
  const page = await browser.newPage();
  await page.setContent('<main>Test</main>');
  const n = await page.evaluate(async value => {
    if (value === 8) return 'untaken';
    window.marker = 'ready';
    return value + 1;
  }, 3);
  if (n !== 4) throw Error('Argument or return changed');
  await page.waitForFunction(() => window.marker === 'ready');
  await page.evaluate(function named() { return 'wrapped'; });
  await page.evaluate(() => { return 'ambiguous'; });
  if (false) await page.evaluate(() => { return 'ambiguous'; });
  await page.evaluate(eval("() => { return 'generated'; }"));
  const other = await browser.newPage();
  await import('./changed.mjs').then(m => m.run(other));
  fs.appendFileSync(new URL('./changed.mjs', import.meta.url), '\n// changed');
} finally { await browser.close(); }
"""
            (root/'tools/check.mjs').write_text(src, encoding='utf8')
            changed = "export const run = p => p.evaluate(() => { return 'changed'; });"
            (root/'tools/changed.mjs').write_text(changed)
            code, _, ranges = eo.run(str(root), ['node', 'tools/check.mjs', str(modules/'playwright/index.mjs')])
            self.assertEqual(code, 0)
            observed = ranges.get('tools/check.mjs', [])
            raw = (root/'tools/check.mjs').read_bytes().decode()
            for token in ("return value", "window.marker ===", "return 'wrapped'"):
                self.assertTrue(eo.executed(observed, raw.index(token)), token)
            for token in ("return 'untaken'", "return 'ambiguous'"):
                self.assertFalse(eo.executed(observed, raw.index(token)), token)
            self.assertFalse(eo.executed(ranges.get('tools/changed.mjs', []), changed.index("return 'changed'")))

    def test_independent_v8_runs_union_opposite_branches(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            source = ('function inner(x){if(x>0){const a=1;return a;}else{const b=2;return b;}}\n'
                      'inner(Number(process.argv[2]));\n')
            (root/'branches.js').write_text(source)
            command = 'import subprocess; [subprocess.run(["node","branches.js",str(n)],check=True) for n in (1,-1)]'
            code, _, js = eo.run(str(root), [sys.executable, '-c', command])
            self.assertEqual(code, 0)
            for marker in ('const a', 'const b'):
                self.assertTrue(eo.executed(js.get('branches.js', []), source.index(marker)), marker)

    def test_dedicated_worker_observes_only_exact_served_source(self):
        repo = Path(__file__).resolve().parents[2]
        modules = Path(__import__('os').environ.get('DEX_EXTENSION_TEST_REPO', str(repo))) / 'node_modules'
        check = subprocess.run(['node', '-e', "console.log(require('playwright').chromium.executablePath())"],
                               cwd=modules.parent, capture_output=True, text=True)
        if check.returncode or not Path(check.stdout.strip()).is_file():
            self.skipTest('Installed Playwright Chromium required')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            source = 'function used(){return 5;}\nfunction unused(){return 9;}\nself.onmessage=()=>postMessage(used());\npostMessage("ready");'
            (root/'worker.js').write_text(source)
            (root/'changed.js').write_text(source)
            (root/'page-good.js').write_text('window.good=5;')
            (root/'page-changed.js').write_text('window.changed=5;')
            (root/'probe.cjs').write_text(r"""
const {chromium}=require('node:module').createRequire(process.argv[2])('playwright');
const fs=require('node:fs'), http=require('node:http');
const source=fs.readFileSync('worker.js','utf8');
const server=http.createServer((req,res)=>{
 if(req.url==='/worker.js'||req.url==='/changed.js'){
 res.writeHead(200,{'content-type':'text/javascript'});
 res.end(req.url==='/changed.js'?source.replace('return 5','return 6'):source);
 } else if(req.url==='/page-good.js'||req.url==='/page-changed.js'){
 res.writeHead(200,{'content-type':'text/javascript'});
 res.end(req.url==='/page-good.js'?'window.good=5;':'window.changed=6;');
 } else if(req.url==='/main') res.end('<script src="/page-good.js"></script><script src="/page-changed.js"></script>');
 else res.end('<main></main>');
});
(async()=>{
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
 const browser=await chromium.launch();
 try{
  for(const [url,expected] of [['worker.js',5],['changed.js',6]]){
   const page=await browser.newPage();
   await page.goto('http://127.0.0.1:'+server.address().port);
   const ready=await page.evaluate(url=>new Promise(resolve=>{
    const worker=new Worker(url);window.activeWorker=worker;worker.onmessage=e=>resolve(e.data);
   }),url);
   if(ready!=='ready')throw Error('worker not ready');
   for(let i=0;i<30;i++){
    const value=await page.evaluate(()=>new Promise(resolve=>{
     window.activeWorker.onmessage=e=>resolve(e.data);window.activeWorker.postMessage(1);
    }));
    if(value!==expected)throw Error('worker did not run');
   }
   await page.close();
  }
  const main=await browser.newPage();
  await main.goto('http://127.0.0.1:'+server.address().port+'/main');
  if(await main.evaluate(()=>window.good+window.changed)!==11)throw Error('main fixture did not run');
  await main.close();
 }finally{await browser.close();await new Promise(resolve=>server.close(resolve))}
})().catch(error=>{console.error(error);process.exitCode=1});
""")
            code, _, ranges = eo.run(str(root), ['node', 'probe.cjs', str(modules.parent/'package.json')])
            self.assertEqual(code, 0)
            observed = ranges.get('worker.js', [])
            self.assertTrue(eo.executed(observed, source.index('return 5')))
            self.assertFalse(eo.executed(observed, source.index('return 9')))
            self.assertNotIn('changed.js', ranges)
            self.assertTrue(eo.executed(ranges.get('page-good.js', []), 0))
            self.assertNotIn('page-changed.js', ranges)


class ObservationStoreConcurrency(unittest.TestCase):
    def test_imports_cannot_overwrite_each_others_observations(self):
        import threading
        from concurrent.futures import ThreadPoolExecutor
        from types import SimpleNamespace
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            snap=SimpleNamespace(by_path={f'{name}.js':SimpleNamespace(oid=name*40) for name in ('a','b')})
            sources=[]
            for name in ('a','b'):
                path=root/f'{name}.json'
                path.write_text(json.dumps(dict(schema=eo.SCHEMA,blobs={
                    name*40:dict(path=f'{name}.js',hits=[1],commands=[name])})),encoding='utf-8')
                sources.append(path)
            original=eo.load
            # Force the old unlocked imports to read the same initial store.
            barrier=threading.Barrier(2,timeout=.5)
            def read_store(path):
                state=original(path)
                try:
                    barrier.wait()
                except threading.BrokenBarrierError:
                    pass
                return state
            with patch.object(eo,'load',side_effect=read_store), ThreadPoolExecutor(2) as pool:
                results=list(pool.map(lambda path:eo.import_store(root,path,snap),sources))
            self.assertEqual(sum(row['newlyObserved'] for row in results),2)
            self.assertEqual(set(eo.load(root)['blobs']),{'a'*40,'b'*40})

    def test_unknown_or_malformed_existing_store_is_not_replaced_by_import(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            snap = SimpleNamespace(by_path={'a.js': SimpleNamespace(oid='a'*40)})
            source = root/'incoming.json'
            source.write_text(json.dumps(dict(schema=eo.SCHEMA, blobs={
                'a'*40: dict(path='a.js', hits=[1], commands=['test'])})), encoding='utf-8')
            target = root/eo.STORE
            target.parent.mkdir(parents=True)
            self.assertEqual(eo.load(root)['blobs'], {})
            for invalid in ({'schema': 'future-schema', 'blobs': {'preserve': [1]}},
                            {'schema': eo.SCHEMA, 'blobs': []}, ['invalid']):
                with self.subTest(invalid=invalid):
                    raw = json.dumps(invalid).encode()
                    target.write_bytes(raw)
                    with self.assertRaisesRegex(ValueError, 'observation store'):
                        eo.import_store(root, source, snap)
                    self.assertEqual(target.read_bytes(), raw)
                    with self.assertRaisesRegex(ValueError, 'observation store'):
                        eo.hits_for(root, snap)
            target.write_text(json.dumps(dict(schema=eo.SCHEMA, blobs={})), encoding='utf-8')
            self.assertEqual(eo.import_store(root, source, snap)['newlyObserved'], 1)
            self.assertEqual(eo.hits_for(root, snap)['a.js'], {1})
            retained = target.read_bytes()
            source.write_text('[]', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'observation store'):
                eo.import_store(root, source, snap)
            self.assertEqual(target.read_bytes(), retained)

    def test_malformed_import_row_does_not_discard_valid_peer_or_split_command_string(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            snap = SimpleNamespace(by_path={f'{k}.js': SimpleNamespace(oid=k*40) for k in 'abc'})
            incoming = root/'incoming.json'
            incoming.write_text(json.dumps(dict(schema=eo.SCHEMA, blobs={
                'a'*40: dict(path='a.js', hits=[1], commands=None),
                'b'*40: dict(path='b.js', hits=[1], commands='not-a-command-list'),
                'c'*40: dict(path='c.js', hits=[2], commands=['valid']),
            })), encoding='utf-8')
            result = eo.import_store(root, incoming, snap)
            self.assertEqual((result['files'],result['newlyObserved'],result['skipped']), (1,1,2))
            self.assertEqual(eo.hits_for(root,snap), {'c.js': {2}})

    def test_utf8_bom_vm_and_crlf_source_align_with_statement_offsets(self):
        from observation_ranges import source_matches_observation
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for cmd in (('init', '-q'), ('config', 'user.name', 'F'), ('config', 'user.email', 'f@e.inv'),
                        ('config', 'core.autocrlf', 'false')):
                subprocess.run(['git', *cmd], cwd=root, check=True, capture_output=True)
            lf = 'const top = 1;\nfunction used() {\n  return 41;\n}\nfunction unused() {\n  return 99;\n}\nused();\n'
            (root/'bom.js').write_bytes(b'\xef\xbb\xbf' + lf.encode('utf-8'))
            subprocess.run(['git', 'add', 'bom.js'], cwd=root, check=True, capture_output=True)
            subprocess.run(['git', 'commit', '-qm', 'bom'], cwd=root, check=True, capture_output=True)
            (root/'bom.js').write_bytes(b'\xef\xbb\xbf' + lf.replace('\n', '\r\n').encode('utf-8'))
            (root/'probe.cjs').write_text(
                "const fs=require('fs'),vm=require('vm'),path=require('path');\n"
                "vm.runInNewContext(fs.readFileSync('bom.js','utf8'),{},{filename:path.resolve('bom.js')});\n")
            code, _, js = eo.run(str(root), ['node', 'probe.cjs'])
            self.assertEqual(code, 0)
            snap = eo._light_snapshot(str(root), 'HEAD')
            self.assertTrue(source_matches_observation(str(root), snap, 'bom.js', js))
            spans = js['bom.js']
            self.assertTrue(eo.executed(spans, 0))
            self.assertTrue(eo.executed(spans, lf.index('return 41')))
            self.assertFalse(eo.executed(spans, lf.index('return 99')))

    def test_browser_bom_removal_and_loopback_public_scripts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root/'js').mkdir()
            (root/'js/bom.js').write_bytes(b'\xef\xbb\xbfconst a = 1;\n')
            for rel, body in (('tools/Nexus-Browser/public/detached-state.js', 'nexus();'),
                              ('tools/NovaWatch/panel.js', 'panel();'),
                              ('tools/WatchFusion/public/live-peer.js', 'peer();'),
                              ('tools/Nexus-Browser/public/dup.js', 'same();'),
                              ('tools/WatchFusion/public/dup.js', 'same();')):
                p = root/rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text(body)
            mod = root/'node_modules/playwright'; mod.mkdir(parents=True)
            (mod/'index.js').write_text(r"""
const entry=(url,source,end,count)=>({url,source,functions:[{ranges:[{startOffset:0,endOffset:end,count}]}]});
const page={context:()=>ctx,on(){},off(){},close:async()=>{},coverage:{startJSCoverage:async()=>{},stopJSCoverage:async()=>[
  entry('http://127.0.0.1:8000/js/bom.js','const a = 1;\n',13,1),
  entry('http://127.0.0.1:9001/detached-state.js','nexus();',8,2),
  entry('http://127.0.0.1:9091/panel.js','panel();',8,3),
  entry('http://127.0.0.1:9002/live-peer.js','peer();',7,4),
  entry('http://127.0.0.1:9001/dup.js','same();',7,5),
]}};
const ctx={pages:()=>[page],on(){},close:async()=>page.close()};
exports.chromium={launch:async()=>({contexts:()=>[ctx],newPage:async()=>page,newContext:async()=>ctx,close:async()=>ctx.close()}),launchPersistentContext:async()=>ctx};
""")
            (root/'probe.cjs').write_text('(async()=>{const b=await require("playwright").chromium.launch();await b.close();})();\n')
            code, _, js = eo.run(str(root), ['node', 'probe.cjs'])
            self.assertEqual(code, 0)
            self.assertEqual(js.get('js/bom.js'), [(0, 13, 1)])
            self.assertEqual(js.get('tools/Nexus-Browser/public/detached-state.js'), [(0, 8, 2)])
            self.assertEqual(js.get('tools/NovaWatch/panel.js'), [(0, 8, 3)])
            self.assertEqual(js.get('tools/WatchFusion/public/live-peer.js'), [(0, 7, 4)])
            self.assertFalse(any(k.endswith('dup.js') for k in js))
