'use strict';
if (process.env.EVEOS_VISIBLE_TEST_CONSOLE === '1') require('../../smoke/helpers/nexus_visible_console.cjs');
const {test}=require('node:test'),a=require('node:assert/strict');
const http=require('node:http'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const {createRequire}=require('node:module'),{randomBytes}=require('node:crypto');
const {hash}=require('../recurring-mode.cjs');

test('Start Mission refreshes an expired dashboard without overwriting the operator form',async()=>{
 const elements=new Map(),el=id=>{
   if(!elements.has(id))elements.set(id,{value:'',addEventListener(){}});
   return elements.get(id);
 };
 const start={dataset:{recurring:'start-mission'}},stop={dataset:{recurring:'emergency-stop'}},resolveHold={dataset:{recurring:'resolve'}};
 const calls=[],form={'recurring-mission':'Cell Continuation Mission','recurring-threshold':'120',
   'recurring-duration':'180','recurring-budget':'20','recurring-ceiling':'20','recurring-message':'Continue cells'};
 for(const [id,value] of Object.entries(form))el(id).value=value;
 el('recurring-risk').checked=true;
 let refresh=null,post;
 vm.runInNewContext(fs.readFileSync(path.join(__dirname,'..','panel.js'),'utf8'),{
   document:{getElementById:el,querySelectorAll:()=>[start,stop,resolveHold]},AbortController,setTimeout,clearTimeout,
   setInterval(){},addEventListener(){},fetch(url,opts){
     calls.push([url,opts.cache]);
     if(url==='/api/status'&&opts.cache!=='no-store')return new Promise(()=>{});
     if(url==='/api/status')return new Promise(resolve=>{refresh=()=>resolve({ok:true,json:async()=>({
       recurring:{scopeVersion:42,ownerConfigured:true,liveAvailable:true,phase:'expired',pendingOwner:false,
         settings:{durationMinutes:30,message:'Old server message'}}})});});
     const body=JSON.parse(opts.body);
     if(body.action==='open-owner-dialog')return Promise.resolve({ok:true,json:async()=>({pendingOwner:true})});
     post=body;
     return Promise.resolve({ok:true,json:async()=>({pendingOwner:true})});
   }
 });
 const clicking=start.onclick({isTrusted:true});
 a.deepEqual(calls.slice(1),[['/api/status','no-store']]);
 refresh();await clicking;
 a.deepEqual(post,{action:'request-start',expectedVersion:42,mission:form['recurring-mission'],confirmSilentWorkRisk:true,
   settings:{thresholdSeconds:120,durationMinutes:180,attemptLimit:20,attemptCeiling:20,message:'Continue cells'}});
 a.equal(el('recurring-duration').value,'180');
 a.match(el('recurring-feedback').textContent,/No automatic sending until approved/);
 a.equal(calls.at(-1)[0],'/api/recurring/control');
 post=null;
 const editing=start.onclick({isTrusted:true});
 el('recurring-message').value='Changed during refresh';
 refresh();await editing;
 a.equal(post,null);
 a.match(el('recurring-feedback').textContent,/form changed/);
 const stopping=start.onclick({isTrusted:true});
 await stop.onclick({isTrusted:true});
 refresh();await stopping;
 a.deepEqual(post,{action:'emergency-stop'});
 const n=calls.length;
 el('recurring-risk').checked=false;
 await start.onclick({isTrusted:true});
 a.equal(calls.length,n);
 a.match(el('recurring-feedback').textContent,/Check the box/);
 const resolving=resolveHold.onclick({isTrusted:true});refresh();await resolving;
 a.equal(post.action,'request-resolve');a.equal(post.expectedVersion,42);
 a.match(el('recurring-feedback').textContent,/Windows confirmation/);
});

test('staged dashboard serves recurring controls and authenticates audited owner/delegate requests',async t=>{
 const fixture=fs.mkdtempSync(path.join(require('node:os').tmpdir(),'recurring-http-fixture-'));
 t.after(()=>fs.rmSync(fixture,{recursive:true,force:true}));
 const secret=randomBytes(32).toString('hex');
 fs.writeFileSync(path.join(fixture,'recurring-owner-authorization.json'),JSON.stringify({ownerDigest:hash(secret),productionAdmitted:true}));
 let launched=[],dialogCallback,closed=0,clockOffset=0,draft=false,hidden=false,providerHold=false;
 class FixtureDate extends Date{static now(){return Date.now()+clockOffset;}}
 const childFixture={execFile(exe,args,opts,callback){launched.push({exe,args,opts});dialogCallback=callback;return {kill(){closed++;}};}};
 const binding={url:'https://chatgpt.com/dots/test~room',tabId:9,documentId:'doc',sessionId:'bridge'};
 class Stub{
   stop(){}
   automaticBinding(){return binding;} recurringReady(){return true;} automaticRequestId(){return null;}
   automaticDelivery(){return null;}
   status(){return {target:{origin:'web',identity:binding.url},monitoring:true,bridgeConnected:true,targetLocked:true,state:providerHold?'approval':'unknown',
     manualPreflight:providerHold?'provider-action-hold':hidden?'context-unavailable':draft?'draft-present':'preflight-ready',exactObservation:{hasText:draft,busy:false},
     exactObservationAt:performance.now(),exactObservationAgeMs:0,exactObservationEpoch:2,exactTargetSelected:true,sendEnabled:!hidden&&!draft&&!providerHold,automaticSend:false,
     inactivitySeconds:150,continuationMessage:'independent manual message',manualDeliveryPending:false,
     webBrowserCue:{state:'unavailable'},webTypingCue:{state:'unavailable'}};}
 }
 const serverPath=path.join(__dirname,'..','server.cjs'), requireFrom=createRequire(serverPath);
 let server;
 const httpFixture={createServer(handler){server=http.createServer(handler);
   return {on:(...args)=>server.on(...args),listen:(_port,_host,ready)=>server.listen(0,'127.0.0.1',ready)};}};
 vm.runInNewContext(fs.readFileSync(serverPath,'utf8'),{
   ...globalThis,Buffer,URLSearchParams,Date:FixtureDate,process:{env:{NOVAWATCH_DATA_DIR:fixture,SystemRoot:'C:/Windows',PSModulePath:'C:/PowerShell7/modules',PsMoDuLePaTh:'C:/Other/modules',LOCALAPPDATA:'C:/Users/owner/AppData/Local'}},__dirname:path.join(__dirname,'..'),setInterval:()=>({unref(){return this;}}),clearInterval:()=>{},require:k=>k==='node:child_process'?childFixture:k==='node:http'?httpFixture:k==='./nexus.cjs'?{Monitor:Stub,WEB_PROBE_MIN_MS:9000}:requireFrom(k)
 },{filename:serverPath});
 t.after(()=>new Promise(resolve=>server.close(resolve)));
 if(!server.listening)await new Promise((res,rej)=>server.once('listening',res).once('error',rej));
 async function request(route,body,token=secret,origin='http://127.0.0.1:9091'){
   return new Promise((resolve,reject)=>{
     const req=http.request({host:'127.0.0.1',port:server.address().port,path:route,method:body?'POST':'GET',headers:{Host:'127.0.0.1:9091',
       ...(body?{'Content-Type':'application/json','Sec-Fetch-Site':'same-origin',Origin:origin}:{}),...(token?{Authorization:'Bearer '+token}:{})}},res=>{
        let raw='';res.on('data',b=>raw+=b);res.on('end',()=>resolve({code:res.statusCode,headers:res.headers,value:route==='/'?raw:JSON.parse(raw)}));
     });req.setTimeout(1000,()=>req.destroy(Error(route+' timed out')));req.on('error',reject);req.end(body?JSON.stringify(body):undefined);
   });
 }
 const html=(await request('/')).value;
 a.match(html,/id="recurring-controls"/);a.doesNotMatch(html,/id="auto-arm"/);a.match(html,/id="send-now"/);
 a.match(html,/id="recurring-duration"[^>]*max="1440"[^>]*value="30"/);
 a.match(html,/id="recurring-extra-minutes"[^>]*max="1437"/);
 a.match(html,/id="recurring-allocate"[^>]*max="499"/);
 a.match(html,/id="recurring-budget"[^>]*max="500"[^>]*value="2"/);
 a.match(html,/id="recurring-ceiling"[^>]*max="500"[^>]*value="2"/);
 a.match(html,/id="recurring-extra-attempts"[^>]*max="499"/);
 const url='/api/recurring/control';
 const get=async()=> (await request('/api/status')).value;
 const instance=(await request('/api/status')).headers['x-novawatch-instance'];
 const restart=(extra={})=>new Promise((resolve,reject)=>{
   const req=http.request({host:'127.0.0.1',port:server.address().port,path:'/internal/restart',method:'POST',
     headers:{Host:'127.0.0.1:9091','X-NovaWatch-Restart':instance,...extra}},res=>{res.resume();res.once('end',()=>resolve({status:res.statusCode}));});
   req.setTimeout(1000,()=>req.destroy(Error('restart timed out')));req.once('error',reject);req.end();
 });
 a.equal((await restart({Origin:'http://127.0.0.1:9091'})).status,403);
 a.equal((await restart({'X-NovaWatch-Restart':'wrong'})).status,403);
 const original=await get();a.equal(original.recurring.settings.thresholdSeconds,120);
 a.equal(original.dashboardVersion,'operational-6.5-qualification-wait');a.equal(original.recurring.ownerConfigured,true);a.equal(original.recurring.conversationControlAvailable,false);a.equal(original.recurring.productionSending,false);a.equal(original.continuationMessage,'independent manual message');
 const cmd=async(action,x={},token=secret,origin)=>request(url,{action,reason:'Fixture control',expectedVersion:(await get()).recurring.scopeVersion,...x},token,origin);
 a.equal((await cmd('select-mission',{mission:'not authorized'},'f'.repeat(64))).code,403);
 a.equal((await cmd('select-mission',{mission:'not same origin'},secret,'https://example.org')).code,403);
 a.equal((await cmd('select-mission',{mission:'fixture mission'})).code,200);
 const granted=await cmd('delegate',{delegate:'Eve',minutes:10,permissions:['adjust','pause','report']});
 a.equal(granted.code,200); const eve=granted.value.delegationToken; a.equal(eve.length,64);
 a.equal((await cmd('set',{settings:{message:'offline benign'}},eve)).code,200);
 a.equal((await cmd('enable',{confirmSilentWorkRisk:false})).code,409);
 a.equal((await cmd('set',{settings:{attemptLimit:6}},eve)).code,409);
 const requested={action:'request-start',expectedVersion:(await get()).recurring.scopeVersion,mission:'fixture mission',
   settings:{thresholdSeconds:90,message:'Continue',attemptLimit:500,attemptCeiling:500,durationMinutes:180},confirmSilentWorkRisk:true};
 for(const k of ['attemptLimit','attemptCeiling']){
   const tooHigh=await request(url,{...requested,settings:{...requested.settings,[k]:501}},null);
   a.equal(tooHigh.code,400);a.match(tooHigh.value.error,/expected 1 to 500/);
 }
 a.equal((await request(url,{...requested,settings:{...requested.settings,attemptCeiling:499}},null)).code,400);
 a.equal((await request(url,{...requested,settings:{...requested.settings,thresholdSeconds:29}},null)).code,400);
 a.equal((await request(url,{...requested,settings:{...requested.settings,durationMinutes:1441}},null)).code,400);
 a.equal((await request(url,{action:'open-owner-dialog'},null)).code,409);
 a.equal((await request(url,requested,null)).code,202);
 a.equal((await restart()).status,409);
 a.equal((await request(url,{action:'open-owner-dialog',requestId:'forged'},null)).code,403);
 a.equal((await request(url,{action:'open-owner-dialog'},null,'https://example.org')).code,403);
 a.equal((await request(url,{action:'open-owner-dialog'},null)).code,202);
 a.equal((await request(url,{action:'open-owner-dialog'},null)).code,409);
 a.equal(launched.length,1);
 a.equal(launched[0].opts.windowsHide,false);
 a.equal(Object.keys(launched[0].opts.env).some(k=>k.toLowerCase()==='psmodulepath'),false);
 a.equal(launched[0].opts.env.LOCALAPPDATA,'C:/Users/owner/AppData/Local');
 a.deepEqual(Array.from(launched[0].args.slice(2,4)),['-WindowStyle','Hidden']);
 a.equal((await get()).recurring.productionSending,false);
 a.equal((await request(url,{action:'emergency-stop'},null)).code,200);
 a.equal(closed,1);
 dialogCallback();
 a.equal((await request(url,{action:'open-owner-dialog'},null)).code,409);
 a.equal((await request(url,requested,null)).code,202);
 a.equal((await request(url,{action:'open-owner-dialog'},null)).code,202);
 const cancelled=(await request('/api/recurring/pending',null)).value;
 dialogCallback();
 a.equal((await get()).recurring.pendingOwner,false);
 a.equal((await request(url,{action:'approve-start',requestId:cancelled.id})).code,409);
 a.equal((await request(url,requested,null)).code,202);
 const expiring=(await request('/api/recurring/pending',null)).value;
 a.equal((await request(url,{action:'open-owner-dialog'},null)).code,202);
 const expiredDialogClosed=dialogCallback;
 clockOffset=120001;
 a.equal((await get()).recurring.pendingOwner,false);
 a.equal(closed,2);
 // A clock correction cannot make a request that already expired actionable again.
 clockOffset=0;
 a.equal((await request('/api/recurring/pending',null)).code,404);
 a.equal((await get()).recurring.pendingOwner,false);
 clockOffset=120001;
 draft=true;
 a.equal((await request(url,{action:'open-owner-dialog'},null)).code,409);
 a.equal((await request(url,{action:'approve-start',requestId:expiring.id})).code,409);
 a.equal((await get()).recurring.productionSending,false);
 a.equal((await request(url,requested,null)).code,202);
 a.equal((await request(url,{action:'open-owner-dialog'},null)).code,202);
 // Windows may report the old process exit after the next confirmation has opened.
 expiredDialogClosed();
 a.equal((await get()).recurring.pendingOwner,true);
 a.equal((await request(url,{action:'open-owner-dialog'},null)).code,409);
 a.equal(closed,2);
 a.equal((await get()).recurring.productionSending,false);
 a.equal((await request('/api/recurring/pending',null,eve)).code,403);
 const pending=(await request('/api/recurring/pending',null)).value;
 a.equal(launched.at(-1).args.at(-1),pending.id);
 a.equal(pending.target,binding.url);
 a.ok(!JSON.stringify(launched).includes(secret));
 a.equal(pending.settings.attemptCeiling,500);a.equal(pending.settings.thresholdSeconds,90);
 a.equal((await request(url,{action:'approve-start',requestId:pending.id},eve)).code,403);
 const started=await request(url,{action:'approve-start',requestId:pending.id});
 dialogCallback();
 a.equal(started.code,200);a.equal(started.value.allocatedAttempts,500);
 a.match(started.value.reason,/Draft protected/);
 a.equal(started.value.attemptsUsed,0);
 a.equal((await get()).exactObservation.hasText,true);
 draft=false;
 a.equal((await restart()).status,409);
 a.equal(started.value.authorizedMaxAttempts,500);a.equal(started.value.settings.durationMinutes,180);a.equal(started.value.settings.thresholdSeconds,90);
 a.equal((await request(url,{action:'approve-start',requestId:pending.id})).code,409);
 const extensionBody={action:'request-extension',expectedVersion:started.value.scopeVersion,additionalMinutes:1260,additionalAttempts:0};
 a.equal((await cmd('extend-mission',{additionalMinutes:1260,additionalAttempts:0})).code,403);
 a.equal((await request(url,{...extensionBody,additionalMinutes:1261},null)).code,400);
 a.equal((await request(url,extensionBody,null)).code,202);
 const ext=(await request('/api/recurring/pending',null)).value;
 a.equal(ext.extension.expires,started.value.expires+1260*60000);
 a.equal((await get()).recurring.expires,started.value.expires);
 a.equal((await request(url,{action:'approve-start',requestId:ext.id},eve)).code,403);
 const extended=await request(url,{action:'approve-start',requestId:ext.id});
 a.equal(extended.code,200);a.equal(extended.value.expires,ext.extension.expires);
 a.equal(extended.value.attemptsUsed,started.value.attemptsUsed);
 a.equal((await request(url,{action:'approve-start',requestId:ext.id})).code,409);
 a.equal((await cmd('pause')).value.phase,'owner-paused');
 a.equal((await cmd('hold',{state:'complete'},eve)).value.phase,'owner-paused');
 a.equal((await cmd('revoke',{delegate:'Eve'})).value.phase,'owner-paused');
 a.equal((await cmd('pause',{},eve)).code,403);
 const audit=fs.readFileSync(path.join(fixture,'continuation-control-audit.jsonl'),'utf8').trim().split(/\r?\n/).map(JSON.parse);
 a.ok(audit.every(r=>r.at&&r.reason&&['Drift','Eve'].includes(r.actor)));
 a.ok(audit.some(r=>r.actor==='Eve'&&r.action==='set'));
 a.equal(JSON.stringify(audit).includes(eve),false);a.equal(JSON.stringify(audit).includes(secret),false);
 a.equal(JSON.stringify(await get()).includes(eve),false);
 a.equal((await restart()).status,409);
 a.equal((await cmd('select-mission',{mission:'Fresh background mission'})).code,200);
 hidden=true;
 const start2={...requested,mission:'Fresh background mission',expectedVersion:(await get()).recurring.scopeVersion};
 a.equal((await request(url,start2,null)).code,202);
 const p2=(await request('/api/recurring/pending',null)).value;
 a.equal((await request(url,{action:'approve-start',requestId:p2.id},eve)).code,403);
 const approved=await request(url,{action:'approve-start',requestId:p2.id});
 a.equal(approved.code,200);a.match(approved.value.reason,/waiting for a fresh, clear composer/);
 a.equal(approved.value.attemptsUsed,0);a.equal((await get()).manualPreflight,'context-unavailable');
 a.equal((await cmd('pause')).value.phase,'owner-paused');
 const resolve=async()=>request(url,{action:'request-resolve',expectedVersion:(await get()).recurring.scopeVersion},null);
 providerHold=true;a.equal((await resolve()).code,409);providerHold=false;
 a.equal((await resolve()).code,202);
 const ownerHold=(await request('/api/recurring/pending',null)).value;
 a.equal(ownerHold.resolveHold.phase,'owner-paused');
 a.equal((await request(url,{action:'approve-start',requestId:ownerHold.id})).code,409);
 a.equal((await request(url,{action:'approve-resolve',requestId:ownerHold.id},eve)).code,403);
 a.equal((await request(url,{action:'open-owner-dialog'},null)).code,202);
 const resolved=await request(url,{action:'approve-resolve',requestId:ownerHold.id});dialogCallback();
 a.equal(resolved.code,200);a.equal(resolved.value.phase,'off');a.equal(resolved.value.ownerPaused,false);
 a.equal(resolved.value.productionSending,false);a.equal(resolved.value.attemptsUsed,0);
 a.equal((await resolve()).value.noHold,true);
 a.equal((await request(url,{action:'approve-resolve',requestId:ownerHold.id})).code,409);
});

test('the same dashboard render clears active status on stop and rejects an older poll',()=>{
 const elements=new Map(),el=id=>{if(!elements.has(id))elements.set(id,{value:'',addEventListener(){}});return elements.get(id);};
 const ctx={document:{getElementById:el,querySelectorAll:()=>[],querySelector:()=>({})},
   fetch:()=>new Promise(()=>{}),setInterval(){},addEventListener(){}};
 vm.runInNewContext(fs.readFileSync(path.join(__dirname,'..','panel.js'),'utf8'),ctx);
 const active={phase:'counting',scopeVersion:4,settings:{},productionSending:true,missionState:'unfinished'};
 ctx.showRecurring(active);a.match(el('auto-setting').textContent,/active/);
 const stopped={...active,phase:'stopped',productionSending:false,scopeVersion:5};
 vm.runInNewContext('++controlRevision',ctx);
 ctx.showRecurring(stopped);ctx.showRecurring(active,0);
 a.match(el('auto-setting').textContent,/off.*unfinished/i);
 a.match(el('recurring-state').textContent,/^stopped/);
 ctx.showRecurring({...stopped,deliveryDisposition:'unresolved'});
 a.match(el('auto-setting').textContent,/unresolved/i);
});

