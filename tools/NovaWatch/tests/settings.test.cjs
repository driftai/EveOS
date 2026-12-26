
'use strict';
if (process.env.EVEOS_VISIBLE_TEST_CONSOLE === '1') require('../../smoke/helpers/nexus_visible_console.cjs');
const {test}=require('node:test'), assert=require('node:assert/strict');
const http=require('node:http'), fs=require('node:fs'), path=require('node:path'), vm=require('node:vm');
const {createRequire}=require('node:module');

test('real NovaWatch settings endpoints enforce review-only modes and observe revisions',async t=>{
 const serverPath=path.join(__dirname,'..','server.cjs');
 const nativeRequire=createRequire(serverPath);
 const fixture=fs.mkdtempSync(path.join(require('node:os').tmpdir(),'novawatch-settings-'));
 t.after(()=>fs.rmSync(fixture,{recursive:true,force:true}));
 let server;
 const isolatedHttp={createServer(handler){
   server=http.createServer(handler);
   return {on:(...args)=>server.on(...args),close:()=>server.close(),listen:(_port,_host,ready)=>server.listen(0,'127.0.0.1',ready)};
 }};
 const runtime={...globalThis,require:key=>key==='node:http'?isolatedHttp:nativeRequire(key),__dirname:path.join(__dirname,'..'),process:{pid:process.pid,env:{NOVAWATCH_DATA_DIR:fixture}},setInterval,clearInterval};
 vm.runInNewContext(fs.readFileSync(serverPath,'utf8'),runtime,{filename:serverPath});
 t.after(()=>new Promise(resolve=>server.close(resolve)));
 if(!server.listening) await new Promise((resolve,reject)=>server.once('listening',resolve).once('error',reject));
 const request=(route,body,allowed=true)=>new Promise((resolve,reject)=>{
   const req=http.request({host:'127.0.0.1',port:server.address().port,path:route,method:body?'POST':'GET',
    headers:{Host:'127.0.0.1:9091',...(body?{'Content-Type':'application/json',Origin:allowed?'http://127.0.0.1:9091':'https://example.com','Sec-Fetch-Site':allowed?'same-origin':'cross-site'}:{})}},res=>{
      let raw='';res.on('data',d=>raw+=d);res.on('end',()=>resolve({code:res.statusCode,body:JSON.parse(raw),headers:res.headers}));
    });
   req.on('error',reject);req.end(body?JSON.stringify(body):undefined);
 });
 assert.equal((await request('/api/qualification/arm',{confirmRisk:true},false)).code,403);
 assert.equal((await request('/api/qualification/arm',{confirmRisk:true})).code,409);
 assert.equal((await request('/api/qualification-evidence')).code,403);
 assert.equal((await request('/api/qualification/cancel',{})).body.automaticQualification.phase,'off');
 const settings='/api/settings';
 const initial=(await request(settings)).body;
 assert.equal(initial.inactivitySeconds,120);
 assert.equal(initial.automaticSend,false);
 assert.equal(initial.autoEnableAllowed,false);
 assert.equal(initial.observation.configurable,false);
 assert.equal((await request(settings,{continuationMode:'off'},false)).code,403);
 const unchanged=(await request(settings)).body;
 assert.equal(unchanged.continuationMode,'review');
 assert.equal(unchanged.settingsRevision,0);
 assert.equal((await request(settings,{automaticSend:true})).code,409);
 for(const patch of [{continuationMode:'automatic'},{inactivitySeconds:0},{continuationMessage:'   '},{pollMs:100}])
   assert.equal((await request(settings,patch)).code,400);
 const saved=await request(settings,{inactivitySeconds:220,continuationMode:'off',missionHold:'blocked',continuationMessage:'Review remaining work',automaticSend:false,settingsRevision:0});
 assert.equal(saved.code,200);
 assert.equal(saved.body.settingsRevision,1);
 assert.equal(saved.body.continuationMode,'off');
 assert.equal((await request(settings,{settingsRevision:0,continuationMode:'review'})).code,409);
 const current=(await request(settings)).body;
 assert.equal(current.continuationMessage,'Review remaining work');
 assert.equal(current.inactivitySeconds,220);
 assert.equal(current.missionHold,'blocked');
 assert.equal(current.automaticSend,false);
 const status=(await request('/api/status')).body;
 assert.equal(status.inactivityDecision.code,'monitor-off');
 assert.equal(status.sendEnabled,false);
 assert.equal(status.settingsRevision,1);
 const instance=(await request('/api/status')).headers['x-novawatch-instance'];
 const restart=()=>new Promise((resolve,reject)=>{
   const req=http.request({host:'127.0.0.1',port:server.address().port,path:'/internal/restart',method:'POST',
     headers:{Host:'127.0.0.1:9091','X-NovaWatch-Restart':instance}},res=>{res.resume();res.once('end',()=>resolve(res.statusCode));});
   req.once('error',reject);req.end();
 });
 assert.equal(await restart(),409);
 assert.equal((await request(settings,{missionHold:'none',settingsRevision:1})).code,200);
 assert.equal(await restart(),200);
 assert.equal(server.listening,false);
});

