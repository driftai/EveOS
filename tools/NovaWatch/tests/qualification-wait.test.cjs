'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const {randomUUID}=require('node:crypto');
const {createQualificationWait}=require('../qualification-wait.cjs');
const {ensureDataDir}=require('../paths.cjs');
const {createAutoMode}=require('../novawatch-auto-mode.cjs');

test('revoking a staged qualification records cancellation before notifying the monitor',t=>{
 const root=fs.mkdtempSync(path.join(os.tmpdir(),'novawatch-qualification-'));
 t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
 const directory=ensureDataDir(path.join(root,'fixture'));
 assert.equal(directory,path.join(root,'fixture'));
 const binding={url:'https://example.invalid/fixture',tabId:5,documentId:'document',sessionId:'session'};
 const id=randomUUID(),revoked=[];
 const permit={...binding,id,token:'1'.repeat(64),ownerApproved:true,unfinished:true,revision:1,
   mission:'fixture',text:'fixture',expires:500000,thresholdSeconds:150};
 fs.writeFileSync(path.join(directory,'automatic-qualification-permit.json'),JSON.stringify(permit));
 const mode=createAutoMode({directory,clock:()=>1000,resetQuiet(){},
   status:()=>({continuationMessage:'fixture',settingsRevision:1,inactivitySeconds:150,
     missionHold:'none',sendEnabled:true,manualDeliveryPending:false,continuationMode:'review'}),
   monitor:{automaticBinding:()=>binding,automaticCancel(grant){
     const marker=path.join(directory,'automatic-qualification.json.cancelled.'+grant.id);
     assert.equal(fs.readFileSync(marker,'utf8'),'cancelled');
     assert.equal(mode.active(),null);
     revoked.push(grant.id);
   }}});
 assert.equal(mode.start({confirmRisk:true}).phase,'armed');
 assert.equal(mode.revoke().phase,'off');
 mode.revoke();
 assert.deepEqual(revoked,[id]);
});
function fixture(t){
 let now=10000,alive=true;
 const root=fs.mkdtempSync(path.join(os.tmpdir(),'novawatch-owned-'));
 t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
 const directory=path.join(root,'NovaWatch');
 const f='isolated/data/runtime/smoke-results/timed-qualification/affected-20261219T201022873498Z/report.json';
 const report=path.join(root,f);
 fs.mkdirSync(directory);fs.mkdirSync(path.dirname(report),{recursive:true});
 const r={id:randomUUID(),pid:12345,report:f,registeredAt:now,deadline:now+100000};
 const make=()=>createQualificationWait({directory,clock:()=>now,processAlive:()=>alive});
 const write=(o={})=>fs.writeFileSync(path.join(directory,'qualification-wait.json'),JSON.stringify({...r,...o}));
 write();return {read:make(),make,write,report,dead:()=>alive=false,advance:ms=>now+=ms};
}
test('only a complete terminal report resolves a held run and the acknowledged result survives restart',t=>{
 const f=fixture(t);
 assert.equal(f.read().state,'waiting');
 fs.writeFileSync(f.report,'{"schema":');
 assert.equal(f.read().state,'waiting');
 fs.writeFileSync(f.report,JSON.stringify({schema:'eveos.timed-qualification.v3',status:'PASS'}));
 assert.equal(f.read().reason,'qualification result ready: PASS');
 f.read().acknowledge();
 assert.equal(f.make()(),null);
});
test('process disappearance has a grace window; timeouts cannot make an unbounded wait',t=>{
 const f=fixture(t);f.dead();
 assert.equal(f.read().state,'waiting');
 f.advance(5000);
 assert.match(f.read().reason,/exited without/);
 f.write({deadline:10001});assert.match(f.read().reason,/timed out/);
 f.write({deadline:10**12});assert.equal(f.read(),null);
});
test('out-of-scope report paths and stale registrations do not hold the timer',t=>{
 const f=fixture(t);f.write({report:'../private/report.json'});
 assert.equal(f.read(),null);
 f.write();f.advance(3000000);assert.equal(f.read(),null);
});
test('a redirected report directory outside the owned root cannot resolve a wait',t=>{
 const f=fixture(t);
 fs.writeFileSync(f.report,JSON.stringify({schema:'eveos.timed-qualification.v3',status:'PASS'}));
 const resolve=fs.realpathSync;
 const parent=path.dirname(f.report);
 t.mock.method(fs,'realpathSync',name=>name===parent?path.join(os.tmpdir(),'another-root'):resolve(name));
 assert.equal(f.read(),null);
});

function registered(t){
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'novawatch-linked-'));
 t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));
 const directory=path.join(dir,'private'),worktree=path.join(dir,'diagnostics','checkout');
 const report='data/runtime/smoke-results/timed-qualification/affected-20261230T122000123456Z/report.json';
 const target=path.join(worktree,report);
 fs.mkdirSync(directory);fs.mkdirSync(path.dirname(target),{recursive:true});
 let now=Date.now();
 const state={version:2,id:randomUUID(),worktree,pid:12345,head:'a'.repeat(40),tree:'b'.repeat(40),
   registeredAt:now,deadline:now+7200000,report,state:'running'};
 const write=(extra={})=>fs.writeFileSync(path.join(directory,'qualification-wait.json'),JSON.stringify({...state,...extra}));
 const make=()=>createQualificationWait({directory,clock:()=>now,processAlive:()=>true,
   approved:r=>r.worktree===worktree&&r.head===state.head&&r.tree===state.tree});
 const finish=(extra={})=>{
   const raw=JSON.stringify({schema:'eveos.timed-qualification.v3',profile:'affected',status:'HELD',
     inputSourceMaterial:{head:state.head,tree:state.tree},...extra});
   fs.writeFileSync(target,raw);
   write({state:'exited',reportSha256:require('node:crypto').createHash('sha256').update(raw).digest('hex')});
 };
 write();return {read:make(),make,write,finish,target,advance:ms=>now+=ms,start:now};
}
test('linked qualification fences foreign roots, stale PID and wrong source or bytes',t=>{
 const f=registered(t);
 assert.equal(f.read().state,'waiting');
 f.write({worktree:path.dirname(f.target)});assert.equal(f.read(),null);
 f.write({report:'../report.json'});assert.equal(f.read(),null);
 f.write();f.advance(100000);assert.match(f.read().reason,/heartbeat/);
 f.finish({inputSourceMaterial:{head:'c'.repeat(40)}});assert.match(f.read().reason,/mismatch/);
 f.finish();fs.appendFileSync(f.target,' ');assert.match(f.read().reason,/mismatch/);
 f.finish();const held=f.read();assert.match(held.reason,/HELD/);
 held.acknowledge();assert.equal(f.make()().state,'settled');
 assert.equal(f.make()(f.start+1),null);
});
