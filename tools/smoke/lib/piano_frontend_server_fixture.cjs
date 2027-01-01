'use strict';
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const net = require('node:net');
const http = require('node:http');
const { spawn } = require('node:child_process');
function freePort() {
 return new Promise((resolve,reject)=>{const s=net.createServer();s.unref();s.on('error',reject);s.listen(0,'127.0.0.1',()=>{const p=s.address().port;s.close(()=>resolve(p));});});
}
function waitHttp(url, timeout=10000) {
 const start=Date.now();
 return new Promise((resolve,reject)=>{const tick=()=>{const req=http.get(url,res=>{res.resume();if(res.statusCode===200)return resolve();setTimeout(tick,80);});req.on('error',()=>{if(Date.now()-start>timeout)return reject(new Error(`Timed out waiting for ${url}`));setTimeout(tick,80);});};tick();});
}

async function withPianoServer(repo, exercise) {
 const temp=fs.mkdtempSync(path.join(os.tmpdir(),'eveos-piano-front-'));
 const portNumber=await freePort();
 const songFile=path.join(temp,'songs.json');
 const launcher=path.join(temp,'server.py');
 const tool=path.join(repo,'tools','Piano-Auto-Player');
 fs.writeFileSync(launcher, `import sys, pathlib, threading, _thread\nsys.path.insert(0, ${JSON.stringify(tool)})
from unittest.mock import patch
from app.library import SongLibrary
from app.audio_transcriber import YouTubePianoTranscriber
from app.source_discovery import AlternateSourceFinder
# Keep the real HTTP routes and library, but never probe installed models or read saved sessions.
root = pathlib.Path(__file__).parent
with patch('app.audio_transcriber.YouTubePianoTranscriber', return_value=YouTubePianoTranscriber(root)), \\
     patch('app.source_discovery.AlternateSourceFinder', return_value=AlternateSourceFinder(root)), \\
     patch('app.window_focus.list_windows', return_value=[]), \\
     patch('app.library.SongLibrary', return_value=SongLibrary(pathlib.Path(${JSON.stringify(songFile)}))):
    from app import server
server.YOUTUBE_PIANO._js_runtime = lambda: None
server.YOUTUBE_PIANO._runtime_issue = lambda: 'No runtime in isolated fixture'
server.LIBRARY.save({'id':'opaque-one','title':'Opaque One','sheet':'a b c','identifiers':{'genre':['Classical'],'tags':['warm'],'author':'Piano Author','personal_rating':4.5}})\nserver.LIBRARY.save({'id':'opaque-two','title':'Opaque Two','sheet':'d e f'})
# Let server.run unwind its normal KeyboardInterrupt cleanup and flush pending reports.
def stop_on_eof():
    sys.stdin.read()
    _thread.interrupt_main()
threading.Thread(target=stop_on_eof, daemon=True).start()
server.run('127.0.0.1', ${portNumber})
`);
 const parentFile=path.join(temp,'parent.html');
 fs.writeFileSync(parentFile,'<!doctype html><html><head></head><body style="margin:0;background:#090f12"><main id="test-root"></main></body></html>');
 const python=process.env.PYTHON || 'python';
 const child=spawn(python,[launcher],{cwd:repo,stdio:['pipe','pipe','pipe']});
 const closed = new Promise(resolve => child.once('close', resolve));
 let launchError, failed = false;
 child.on('error', error => { launchError = error; });
 if (process.env.EVEOS_VISIBLE_TEST_CONSOLE === '1') {
  console.log(`Piano library fixture pid=${child.pid} port=${portNumber}`);
  child.stdout.pipe(process.stdout,{end:false}); child.stderr.pipe(process.stderr,{end:false});
 }
 let stderr=''; child.stderr.on('data',chunk=>{stderr+=String(chunk);});
 try {
  await waitHttp(`http://127.0.0.1:${portNumber}/api/status`);
  await exercise(portNumber, parentFile);
 } catch (error) {
  failed = true;
  throw new Error(`${launchError?.message || error.message}\nPiano server stderr:\n${stderr}`);
 } finally {
  const timer = setTimeout(() => child.kill(), 5000);
  child.stdin.end();
  const code = await closed;
  clearTimeout(timer);
  fs.rmSync(temp,{recursive:true,force:true});
  if (code !== 0 && !failed) throw new Error(`Piano server exit ${code}: ${stderr}`);
 }
}
module.exports = { withPianoServer };
