'use strict';
const {test}=require('node:test'),a=require('node:assert/strict'),crypto=require('node:crypto'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const uid=()=>crypto.randomUUID(),secret=()=>crypto.randomBytes(24).toString('hex');
// Terminal maintenance deliberately rejects Fetch Metadata headers, including those
// added by Node's browser-compatible fetch implementation. Use direct loopback HTTP.
function terminalPost(endpoint,body,key,extra={}){
 const bytes=Buffer.from(JSON.stringify(body));return new Promise((resolve,reject)=>{
  const req=require('node:http').request(endpoint,{method:'POST',agent:false,headers:{'Content-Type':'application/json','Content-Length':bytes.length,'x-wf-maintenance-key':key,...extra}},res=>{
   let size=0;const chunks=[];res.on('data',b=>{size+=b.length;if(size>16384){req.destroy(Error('maintenance response too large'));return;}chunks.push(b);});
   res.on('error',reject);res.on('end',()=>resolve({status:res.statusCode,json:async()=>JSON.parse(Buffer.concat(chunks).toString('utf8'))}));
  });req.setTimeout(3000,()=>req.destroy(Error('maintenance request timeout')));req.on('error',reject);req.end(bytes);
 });
}
test('direct terminal transport authenticates while fetch metadata, browser origin and wrong key remain denied',async()=>{
 const {createUnlinkControl}=await import('../../src/server/maintenance-unlink.js'),http=require('node:http'),key=crypto.randomBytes(32).toString('hex'),instance=crypto.randomBytes(32).toString('hex');let control,dispatches=0;
 const server=http.createServer((req,res)=>{const chunks=[];req.on('data',b=>chunks.push(b));req.on('end',()=>{const result=control.execute(req,JSON.parse(Buffer.concat(chunks).toString('utf8')));res.writeHead(result.status,{'Content-Type':'application/json'});res.end(JSON.stringify(result.body));});});
 await new Promise((resolve,reject)=>{server.once('error',reject);server.listen(0,'127.0.0.1',resolve);});
 try{const port=server.address().port,endpoint=`http://127.0.0.1:${port}/api/live/maintenance-unlink`,body={action:'continuity-status',instance};control=createUnlinkControl({secret:key,instance,port,streams:new Map(),eligible:()=>false,dispose:()=>a.fail('must not dispose'),continuity:()=>{dispatches++;return {ok:true,held:false};}});
  const blocked=await fetch(endpoint,{method:'POST',headers:{'Content-Type':'application/json','x-wf-maintenance-key':key},body:JSON.stringify(body),signal:AbortSignal.timeout(3000)});a.equal(blocked.status,403);await blocked.text();
  a.equal((await terminalPost(endpoint,body,key,{origin:'http://127.0.0.1'})).status,403);a.equal((await terminalPost(endpoint,body,key,{'sec-fetch-mode':'cors'})).status,403);a.equal((await terminalPost(endpoint,body,'0'.repeat(64))).status,403);a.equal(dispatches,0);
  const result=await terminalPost(endpoint,body,key);a.equal(result.status,200);const data=await result.json();a.equal(data.ok,true);a.equal(data.held,false);a.equal(data.instance,instance);a.equal(dispatches,1);
 }finally{server.closeAllConnections?.();await new Promise(resolve=>server.close(resolve));}
});

async function fixture(){const {createMaintenanceCapture}=await import('../../src/server/room-maintenance-capture.js'),gate=createMaintenanceCapture(),events=[],cp={generation:uid(),rooms:[{private:'never export'}]},pairs=[{publisherToken:secret()}];const socket={readyState:1,close(code,reason){events.push(['close',code,reason]);this.readyState=2;}};const opts={captureRooms:()=>{events.push('rooms');return cp;},captureSources:v=>{a.equal(v,cp);events.push('sources');return pairs;},persist:(v,p)=>{a.equal(v,cp);a.equal(p,pairs);events.push('disk');return {ready:true,generation:v.generation,rooms:1};},sockets:()=>[socket,socket]};return {gate,events,cp,pairs,socket,opts};}
test('capture fixture writes before nonterminal close and latches gate',async()=>{const f=await fixture(),done=f.gate.enterHttp(),result=f.gate.suspend(f.opts);done();a.deepEqual(f.events,['rooms','sources','disk',['close',1012,'Maintenance reconnect']]);a.equal(f.gate.held(),true);a.equal(result.readyToStop,false);a.equal(result.links,1);a.equal(result.rooms,1);a.equal(result.generation,f.cp.generation);});
test('capture fixture does not authorize shutdown until all sockets close',async()=>{const f=await fixture();f.gate.enterHttp();const other={readyState:1,close(){this.readyState=2;}};f.opts.sockets=()=>[f.socket,other];f.gate.suspend(f.opts);f.socket.readyState=3;a.equal(f.gate.status().readyToStop,false);other.readyState=3;a.equal(f.gate.status().readyToStop,true);});
test('capture fixture rejects competing HTTP requests and leaves playback alone',async()=>{const f=await fixture(),one=f.gate.enterHttp(),two=f.gate.enterHttp();a.equal(f.gate.suspend(f.opts).code,'ROOM_MAINTENANCE_HTTP_BUSY');a.deepEqual(f.events,[]);two();two();a.equal(f.gate.suspend(f.opts).ok,true);one();});
test('capture fixture requires a tracked maintenance HTTP request',async()=>{const f=await fixture();a.equal(f.gate.suspend(f.opts).code,'ROOM_MAINTENANCE_HTTP_BUSY');a.deepEqual(f.events,[]);});
test('capture fixture refuses bad room snapshot without hold',async()=>{const f=await fixture();f.gate.enterHttp();f.opts.captureRooms=()=>{throw Error('private');};a.equal(f.gate.suspend(f.opts).code,'ROOM_MAINTENANCE_CAPTURE_BLOCKED');a.equal(f.gate.held(),false);a.equal(f.socket.readyState,1);});
test('capture fixture refuses unverified publisher before persistence',async()=>{const f=await fixture();f.gate.enterHttp();f.opts.captureSources=()=>{throw Error('private');};a.equal(f.gate.suspend(f.opts).ok,false);a.deepEqual(f.events,['rooms']);a.equal(f.gate.held(),false);});
test('capture fixture fails closed on disk error without closing any socket',async()=>{const f=await fixture();f.gate.enterHttp();f.opts.persist=()=>{throw Error('secret filesystem path');};const out=f.gate.suspend(f.opts);a.equal(out.code,'ROOM_MAINTENANCE_CAPTURE_BLOCKED');a.equal(JSON.stringify(out).includes('secret'),false);a.equal(f.socket.readyState,1);a.equal(f.gate.held(),false);});
test('capture fixture refuses false disk witness and malformed sockets',async()=>{const f=await fixture();f.gate.enterHttp();f.opts.persist=()=>({ready:true,generation:uid(),rooms:1});a.equal(f.gate.suspend(f.opts).code,'ROOM_MAINTENANCE_DISK_UNVERIFIED');f.opts.sockets=()=>[{}];a.equal(f.gate.suspend(f.opts).code,'ROOM_MAINTENANCE_SOCKET_INVALID');a.equal(f.gate.held(),false);});
test('capture fixture leaves hold latched on close failure and forbids duplicate dispatch',async()=>{const f=await fixture();f.gate.enterHttp();f.socket.close=()=>{throw Error('private');};a.equal(f.gate.suspend(f.opts).code,'ROOM_MAINTENANCE_CLOSE_UNVERIFIED');f.socket.readyState=3;a.equal(f.gate.status().readyToStop,false);a.equal(f.gate.suspend(f.opts).code,'ROOM_MAINTENANCE_ALREADY_HELD');});
test('capture fixture returns only count and generation evidence',async()=>{const f=await fixture();f.gate.enterHttp();const out=f.gate.suspend(f.opts);a.deepEqual(Object.keys(out).sort(),['disconnected','generation','held','links','ok','readyToStop','rooms']);a.equal(JSON.stringify(out).includes(f.pairs[0].publisherToken),false);a.equal(JSON.stringify(out).includes('private'),false);});
test('capture fixture supports no active source and no socket',async()=>{const f=await fixture();f.gate.enterHttp();f.opts.captureSources=()=>[];f.opts.sockets=()=>[];f.opts.persist=(v,p)=>({ready:true,generation:v.generation,rooms:v.rooms.length});const result=f.gate.suspend(f.opts);a.equal(result.readyToStop,true);a.equal(result.links,0);});
function coldFixture(){const at=Date.now(),ext='a'.repeat(32),id=uid(),link=uid(),cp={schema:1,generation:uid(),at,rooms:[{id:'RCSRC',alias:'991130',hostId:id,ownerAccountId:'fixture-account',ownerMemberId:id,temporaryHost:false,revision:4,createdAt:at-1000,lastActivity:at,source:{type:'youtube',videoId:'abcdefghijk',originalUrl:null},playback:{paused:false,ended:false,position:42,rate:1,volume:60,muted:false,updatedAt:at},members:[{id,publicId:uid(),accountId:'fixture-account',name:'Host',joinedAt:at-1000,lastSeen:at}],messages:[],attachments:[],expectedLink:link}]};const r={id:link,roomId:'RCSRC',memberId:id,publisherToken:secret(),viewerToken:secret(),extensionId:ext};const stream={...r,linkedMemberId:id,maintenancePublisherOrigin:ext,publisher:{readyState:1},metadata:{deliverySeq:7,relayReceivedAt:at,tabMuted:true,private:'never serialize'}};return {cp,r,stream,streams:new Map([[link,stream]]),room:{id:'RCSRC',hostId:id,members:new Map([[id,{}]])},key:crypto.randomBytes(32)};}
test('native maintenance capture holds original room and pairing through restart',async()=>{
 const f=coldFixture(),disk=await import('../../src/server/room-checkpoint-disk.js'),identity=await import('../../src/server/extension-identity.js'),{WebSocket}=await import('ws'),cp=require('node:child_process'),net=require('node:net'),root=path.resolve(__dirname,'../..'),base=fs.mkdtempSync(path.join(os.tmpdir(),'wf-src-cold-'));
 const expected=identity.trustedExtensionIds()[0];a.match(expected,/^[a-p]{32}$/);f.r.extensionId=expected;
 let child,exit;const sockets=[];try{
  const probe=net.createServer();await new Promise((resolve,reject)=>{probe.once('error',reject);probe.listen(0,'127.0.0.1',resolve);});const port=probe.address().port;await new Promise(resolve=>probe.close(resolve));
  const o={root,base,port,generation:f.cp.generation,checkpoint:f.cp,pairings:[f.r],now:f.cp.at};disk.persistRoomCheckpoint(o);
  const env={...process.env,PORT:String(port),HOST:'127.0.0.1',LOCALAPPDATA:base,WATCHFUSION_ROOM_RESTORE_GENERATION:o.generation};delete env.NODE_TEST_CONTEXT;
  let output='',errors='';
  function spawnFixture(){
    output='';errors='';
    child=cp.spawn(process.execPath,['server.js'],{cwd:root,env,windowsHide:true,stdio:['ignore','pipe','pipe']});
    child.stdout.on('data',b=>{output=(output+b).slice(-65536);});child.stderr.on('data',b=>{errors=(errors+b).slice(-8192);});
    exit=new Promise(resolve=>child.once('close',resolve));
  }
  async function waitRoomState(label){
    const deadline=Date.now()+20000;let lastHttp=null,lastError=null,hasState=false;
    while(Date.now()<deadline&&child.exitCode===null&&child.signalCode===null){
      try{const r=await fetch(`http://127.0.0.1:${port}/api/rooms/RCSRC/state`,{headers:{'x-member-id':f.r.memberId},redirect:'error',signal:AbortSignal.timeout(1000)});lastHttp=r.status;
        if(r.ok){const data=await r.json();hasState=!!data?.state;if(hasState&&output.includes('WF_ROOM_STARTUP_RESTORE ')&&output.includes(`WatchFusion listening on port ${port}`))return data.state;}else await r.text();
      }catch(e){lastError=e.cause?.code||e.name;}
      await new Promise(r=>setTimeout(r,100));
    }
    // Only synthetic fixture credentials are used; redact them from stderr anyway.
    const scrub=value=>[f.r.publisherToken,f.r.viewerToken,f.r.memberId].reduce((v,token)=>v.split(token).join('[redacted]'),String(value));
    const startupEvidence={label,exitCode:child.exitCode,signal:child.signalCode,lastHttp,lastError,hasState,restoreWitness:output.includes('WF_ROOM_STARTUP_RESTORE '),listenWitness:output.includes(`WatchFusion listening on port ${port}`),stderr:scrub(errors)};
    a.fail('ISOLATED_STARTUP_UNVERIFIED '+JSON.stringify(startupEvidence));
  }
  spawnFixture();const state=await waitRoomState('initial');
  a.equal(state?.linkedSourceActive,true);a.equal(state.playback.paused,true);a.equal(state.playback.position,42);a.equal(state.maintenanceUpdate,undefined);a.equal(JSON.stringify(state).includes(f.r.publisherToken),false);a.equal(output.includes(f.r.publisherToken),false);
  const connect=(origin,token)=>new Promise((resolve,reject)=>{const ws=new WebSocket(`ws://127.0.0.1:${port}/live-ws`,{origin,handshakeTimeout:3000});sockets.push(ws);const timeout=setTimeout(()=>{ws.terminate();reject(Error('publisher handshake timeout'));},5000);const done=v=>{clearTimeout(timeout);resolve(v);};ws.on('open',()=>ws.send(JSON.stringify({type:'join',role:'publisher',id:f.r.id,token})));ws.on('message',raw=>{if(JSON.parse(String(raw)).type==='ready')done('ready');});ws.on('close',code=>done(code));ws.on('error',()=>{clearTimeout(timeout);reject(Error('publisher socket failure'));});});
  a.equal(await connect('chrome-extension://'+('a'.repeat(32)===expected?'b':'a').repeat(32),f.r.publisherToken),1008);
  a.equal(await connect('chrome-extension://'+expected,secret()),1008);
  a.equal(await connect('chrome-extension://'+expected,f.r.publisherToken),'ready');
  const publisher=sockets.at(-1),stamp=Date.now();
  const received=new Promise((resolve,reject)=>{const timer=setTimeout(()=>reject(Error('metadata receipt timeout')),3000);publisher.on('message',raw=>{const m=JSON.parse(String(raw));if(m.type==='status'&&m.status==='wf-source-receipt|1|accepted'){clearTimeout(timer);resolve();}});});
  publisher.send(JSON.stringify({type:'metadata',metadata:{deliverySeq:1,publisherSentAt:stamp,sampledAt:stamp,tabMuted:true,paused:true,currentTime:42,pageUrl:'https://www.youtube.com/watch?v=abcdefghijk',rate:1,volume:.6}}));await received;
  const {credentialPath}=await import('../../src/server/maintenance-unlink.js');const credential=JSON.parse(fs.readFileSync(credentialPath(root,port,base),'utf8'));
  const endpoint=`http://127.0.0.1:${port}/api/live/maintenance-unlink`;
  const action=(action,key=credential.secret,extra={})=>terminalPost(endpoint,{action,instance:credential.instance},key,extra);
  a.equal((await action('continuity-status','0'.repeat(64))).status,403);a.equal((await action('continuity-status',credential.secret,{origin:'http://127.0.0.1'})).status,403);
  const admitted=await action('continuity-status');a.equal(admitted.status,200);a.equal((await admitted.json()).held,false);
  // Refresh the publisher witness immediately before the capture request.
  const originalApp=await fetch(`http://127.0.0.1:${port}/app.js`,{signal:AbortSignal.timeout(10000)});a.equal(originalApp.status,200);const originalBundle=await originalApp.text();
  const now=Date.now();const got=new Promise((resolve,reject)=>{const t=setTimeout(()=>reject(Error('metadata refresh timeout')),3000);publisher.on('message',raw=>{const m=JSON.parse(String(raw));if(m.type==='status'&&m.status==='wf-source-receipt|2|accepted'){clearTimeout(t);resolve();}});});
  publisher.send(JSON.stringify({type:'metadata',metadata:{deliverySeq:2,publisherSentAt:now,sampledAt:now,tabMuted:true,paused:true,currentTime:42,pageUrl:'https://www.youtube.com/watch?v=abcdefghijk',rate:1,volume:.6}}));await got;
  const closed=new Promise(resolve=>{const t=setTimeout(()=>resolve(['timeout','']),5000);publisher.once('close',(code,reason)=>{clearTimeout(t);resolve([code,String(reason)]);});});
  const response=await action('checkpoint-suspend');a.equal(response.status,200);const captured=await response.json();a.equal(captured.held,true);a.equal(captured.links,1);a.equal(captured.rooms,1);a.equal(JSON.stringify(captured).includes(f.r.publisherToken),false);
  a.deepEqual(await closed,[1012,'Maintenance reconnect']);
  let status;for(let i=0;i<40;i++){status=await (await action('continuity-status')).json();if(status.readyToStop)break;await new Promise(r=>setTimeout(r,50));}a.equal(status?.readyToStop,true);a.equal(status.generation,captured.generation);
  a.equal((await action('checkpoint-suspend')).status,409);
  a.equal((await fetch(`http://127.0.0.1:${port}/api/rooms/RCSRC/state`,{headers:{'x-member-id':f.r.memberId}})).status,503);
  const holdPage=await fetch(`http://127.0.0.1:${port}/?eveos=1`);a.equal(holdPage.status,503);a.match(holdPage.headers.get('content-type'),/text\/html/);a.match(await holdPage.text(),/WatchFusion maintenance/);
  const holdStatus=await fetch(`http://127.0.0.1:${port}/api/maintenance-status`);a.deepEqual(await holdStatus.json(),{app:'WatchFusion',held:true});
  const blockedAsset=await fetch(`http://127.0.0.1:${port}/app.js`);a.equal(blockedAsset.status,503);a.match(blockedAsset.headers.get('content-type'),/application\/json/);await blockedAsset.text();
  child.kill();await exit;child=null;
  env.WATCHFUSION_ROOM_RESTORE_GENERATION=captured.generation;
  spawnFixture();const restored=await waitRoomState('restart');
  const replacementApp=await fetch(`http://127.0.0.1:${port}/app.js`,{signal:AbortSignal.timeout(10000)});a.equal(replacementApp.status,200);a.equal(await replacementApp.text(),originalBundle);console.log('FS18C5D_NATIVE_SAME_DOCUMENT_BUILD_PASS');
  a.equal(restored?.roomId,'RCSRC');a.equal(restored.linkedSourceActive,true);a.equal(restored.playback.paused,true);a.equal(restored.playback.position,42);
  const normalStatus=await fetch(`http://127.0.0.1:${port}/api/maintenance-status`);a.deepEqual(await normalStatus.json(),{app:'WatchFusion',held:false});
  const normalPage=await fetch(`http://127.0.0.1:${port}/?eveos=1`);a.equal(normalPage.status,200);a.match(normalPage.headers.get('content-type'),/text\/html/);await normalPage.text();
  a.equal(await connect('chrome-extension://'+expected,f.r.publisherToken),'ready');

 }finally{for(const ws of sockets)ws.terminate();if(child){child.kill();await exit;}fs.rmSync(base,{recursive:true,force:true});}
});
