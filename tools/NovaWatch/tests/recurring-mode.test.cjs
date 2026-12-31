'use strict';
const {test}=require('node:test'),a=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),os=require('node:os');
const {randomUUID}=require('node:crypto');
const {createRecurring,hash}=require('../recurring-mode.cjs');
const {fixtureNexusReservation}=require('./reservation-fixture.cjs');
const {NEXUS_ROOT}=require('../paths.cjs');
const key='1'.repeat(64);
const binding={url:'https://chatgpt.com/dots/nova~fixture',tabId:1,documentId:'doc',sessionId:'nexus'};
function fixture({reserve,defaults,maintain=true,readWork}={}){
 let now=1000,invent=0; const audit=[],calls=[];
 const s={binding,exactEpoch:7,exactScopeFresh:true,monitoring:true,positive:false,ownerMissionHold:false,providerClear:true,
   approvalPending:false,usageLimited:false,draftClear:true,pendingDelivery:false};
 const owner={isolatedFixture:maintain,reserveExact:reserve??(async(ticket,gate)=>{
  calls.push(ticket);
  if(!gate(s))return {key:ticket.key,outcome:'not-submitted',gestureAttempted:false};
  return {key:ticket.key,outcome:'accepted',binding,authorRole:'user',messageId:'message-'+(++invent),observedAt:now};
 })};
 const mode=createRecurring({owner,readWork,clock:()=>now,audit:e=>audit.push(e),loadOwnerDigest:()=>hash(key),settings:defaults});
 const cmd=(action,more={},token=key,ctx=s)=>mode.command(token,{action,reason:'test intent',expectedVersion:mode.snapshot().scopeVersion,...more},ctx);
 const select=()=>cmd('select-mission',{mission:'one exact mission'});
 const enable=()=>cmd('enable',{confirmSilentWorkRisk:true});
 const sample=async(ms=10000,over={})=>{now+=ms;Object.assign(s,{quietSample:{available:true,at:now}},over);return mode.tick(s);};
 const quiet=async(n=13)=>{let out;for(let i=0;i<n;i++)out=await sample();return out;};
 return {mode,cmd,select,enable,s,sample,quiet,audit,calls,advance:ms=>{now+=ms;},now:()=>now};
}
test('recurs once per timer interval without any activity cue or continuous samples',async()=>{
 const f=fixture();f.select();a.equal(f.enable().settings.thresholdSeconds,120);
 a.equal((await f.sample(119999)).attemptsUsed,0);
 a.equal((await f.sample(1)).phase,'counting');
 a.equal((await f.sample(119999,{quietSample:{available:false}})).attemptsUsed,1);
 a.equal((await f.sample(1,{quietSample:{available:false}})).quietRemainingSeconds,0);
 a.equal(f.calls.length,1);
 a.equal((await f.sample(1)).phase,'budget-spent');
 a.deepEqual(f.calls.map(x=>x.ordinal),[1,2]);
 a.match(f.calls[0].renderMessage(),/Quiet timer: 120\/120s.*Prior delivery: none/);
 a.match(f.calls[1].renderMessage(),/Prior delivery: confirmed/);
 await f.quiet(13);a.equal(f.calls.length,2);
});
test('continuation text is one readable line without changing the approved settings',async()=>{
 const original='  Continue\n\n  DEX\tfrom\u2028the   checkpoint.  ';
 const f=fixture({defaults:{thresholdSeconds:30,message:original}});f.select();f.enable();
 await f.quiet(4);
 a.match(f.calls[0].renderMessage(),/^Continue DEX from the checkpoint\. \[NovaWatch mission status\]/);
 a.doesNotMatch(f.calls[0].renderMessage(),/[\r\n\t\u2028\u2029]/u);
 a.equal(f.mode.snapshot().settings.message,original);
});
test('elapsed timer waits for an empty composer and preserves the draft',async()=>{
 const sent=[];let f;
 f=fixture({reserve:async(t,gate)=>{
  sent.push(t.renderMessage());a.equal(gate(f.s),true);
  return {key:t.key,outcome:'accepted',binding,authorRole:'user',messageId:'message-draft',observedAt:f.now()};
 }});
 const body={mission:'held by draft',confirmSilentWorkRisk:true,settings:{message:'a'.repeat(15400)}};
 const context={...f.s,transportReady:true,draftWait:true,draftClear:false,approvalPending:true,providerClear:false};
 a.throws(()=>f.cmd('start-mission',body,key,{...context,pendingDelivery:true}),/pending delivery/);
 a.match(f.cmd('start-mission',body,key,context).reason,/Draft protected/);
 await f.sample(10000,{draftClear:false,draftPresent:true});
 a.equal((await f.quiet(14)).attemptsUsed,0);
 a.equal((await f.sample(1000,{draftClear:true,draftPresent:false})).attemptsUsed,1);
 a.equal(sent.length,1);a.match(sent[0],/draft delayed this send, left untouched/);
 a.match(sent[0],/Last wait: draft\. Prior delivery: none/);
 a.ok(sent[0].length<=15900,'leave room for the transport receipt reference');
});
test('owner can authorize a fresh hidden composer, but no reservation until actual safe observation',async()=>{
 const f=fixture(),body={mission:'background wait',settings:{thresholdSeconds:30},confirmSilentWorkRisk:true};
 const waiting={...f.s,transportReady:true,composerWait:true,draftClear:false};
 for(const patch of [{exactScopeFresh:false},{approvalPending:true},{providerClear:false},{usageLimited:true},{pendingDelivery:true}])
   a.throws(()=>f.cmd('start-mission',body,key,{...waiting,...patch}));
 a.match(f.cmd('start-mission',body,key,waiting).reason,/Authorized; waiting/);
 a.equal((await f.sample(60000,{draftClear:false,quietSample:{available:false}})).attemptsUsed,0);
 a.equal(f.calls.length,0);
 a.equal((await f.sample(1000,{draftClear:true,quietSample:{available:true}})).attemptsUsed,1);
 f.cmd('pause');
 a.throws(()=>f.cmd('resolve',{},key,{...f.s,exactScopeFresh:false}));
 a.throws(()=>f.cmd('resolve',{},key,{...f.s,pendingDelivery:true}));
 a.equal(f.cmd('resolve',{},key,{...f.s,draftClear:false}).phase,'off');
 a.equal(f.mode.snapshot().attemptsUsed,1);
});

test('delegation has separate scoped credentials, expiry, audit, and no owner override',async()=>{
 const f=fixture();f.select();
 const e=f.cmd('delegate',{delegate:'Eve',minutes:10,permissions:['adjust','pause','disable','report']}).delegationToken;
 const n=f.cmd('delegate',{delegate:'Nova',minutes:1,permissions:['report']}).delegationToken;
 a.notEqual(e,n);
 a.throws(()=>f.cmd('set',{settings:{attemptLimit:6}},e));
 a.throws(()=>f.cmd('enable',{confirmSilentWorkRisk:true},e));
 a.throws(()=>f.cmd('set',{settings:{thresholdSeconds:150}},e,{...f.s,binding:{...binding,tabId:2}}));
 a.throws(()=>f.cmd('set',{settings:{thresholdSeconds:150},expectedVersion:0},e));
 a.throws(()=>f.cmd('set',{settings:{message:'next'},actor:'Drift'},e));
 const updated=f.cmd('set',{settings:{thresholdSeconds:150,message:'next bounded observation'}},e);
 a.equal(updated.settings.thresholdSeconds,150);
 a.equal(f.audit.at(-1).actor,'Eve');a.equal(f.audit.at(-1).reason,'test intent');
 a.match(f.audit.at(-1).at,/Z$/);a.equal(JSON.stringify(f.audit).includes(e),false);
 a.equal(JSON.stringify(f.audit).includes('next bounded observation'),false);
 f.cmd('pause');
 a.equal(f.cmd('disable',{},e).phase,'owner-paused');
 a.throws(()=>f.cmd('resolve',{},e));
 a.throws(()=>f.cmd('resolve',{},key,{...f.s,approvalPending:true}));
 await f.sample(61000);a.throws(()=>f.cmd('hold',{state:'complete'},n));
 f.cmd('revoke',{delegate:'Eve'});a.throws(()=>f.cmd('disable',{},e));
 f.cmd('resolve');a.equal(f.mode.snapshot().phase,'off');
});
test('provider hold is not cleared by a disappearing cue, delegate, or revoke; expiry and binding changes fail closed',async()=>{
 const f=fixture();f.select();const token=f.cmd('delegate',{delegate:'Nova',minutes:15,permissions:['disable']}).delegationToken;
 f.enable();a.equal((await f.sample(10000,{usageLimited:true})).phase,'provider-hold');
 f.s.usageLimited=false;a.equal((await f.quiet()).phase,'provider-hold');
 a.equal(f.cmd('disable',{},token).phase,'provider-hold');
 a.equal(f.cmd('revoke',{delegate:'Nova'}).phase,'provider-hold');
 f.cmd('resolve');f.enable();a.equal((await f.sample(10000,{exactEpoch:8})).phase,'binding-lost');
 const g=fixture({defaults:{durationMinutes:3}});g.select();g.enable();a.equal((await g.sample(180000)).phase,'expired');
});
test('positive activity restarts the timer; manual action stops it; no live owner, no enable',async()=>{
 const f=fixture();f.select();f.enable();
 await f.sample(119000);a.equal((await f.sample(1000,{positive:true})).attemptsUsed,0);
 a.equal((await f.sample(119999,{positive:false})).attemptsUsed,0);
 a.equal((await f.sample(1,{manualActivity:true})).phase,'stopped');
 const g=fixture({maintain:false});g.select();a.throws(g.enable,/disabled/);
});
test('cancel and provider recheck before gesture; uncertain after a possible gesture cannot rearm',async()=>{
 let f, release, point;
 f=fixture({reserve:async(ticket,gate)=>{
  await new Promise(r=>{release=r;});
  point=gate(f.s);return {key:ticket.key,outcome:'not-submitted',gestureAttempted:false};
 }});
 f.select();f.enable();await f.quiet(11);const p=f.sample();await new Promise(setImmediate);
 f.cmd('pause');release();a.equal((await p).phase,'owner-paused');a.equal(point,false);
 const u=fixture({reserve:async()=>null});u.select();u.enable();a.equal((await u.quiet()).phase,'uncertain');
 a.throws(u.enable);a.throws(()=>u.cmd('resolve'));a.throws(()=>u.cmd('select-mission',{mission:'other'}));
});
test('two synthetic attempts use the existing Nexus ledger and exact reservation fixture',async t=>{
 const root=path.join(NEXUS_ROOT,'dex');
 const {createTurnLedger}=require(path.join(root,'turn-ledger.js'));
 const {createServerDurability}=require(path.join(root,'server-durability.js'));
 const filePath=path.join(os.tmpdir(),'recurring-fixture-'+randomUUID()+'.jsonl');
 t.after(()=>fs.rmSync(filePath,{force:true}));
 const durability=createServerDurability({ledger:createTurnLedger({filePath}),incidents:{record(){},stats(){return {};}}});
 let f,n=0;
 const route=fixtureNexusReservation({durability,withExactOwner:fn=>fn(),ownerContext:()=>f.s,
   simulateExact:async tx=>{
     if(!tx.beforeGesture())return {gestureAttempted:false};
     return {requestId:tx.requestId,observedInConversation:true,authorRole:'user',binding,messageId:'fixture-owner-'+(++n)};
   }});
 f=fixture({reserve:async(ticket,gate)=>{
   const result=await route({authorization:{...ticket,id:ticket.key},preflight:null,atCommit:gate});
   return result?{...result,key:ticket.key,observedAt:f.now()}:null;
 }});
 f.select();f.enable();a.equal((await f.sample(120000)).phase,'counting');
 a.equal((await f.quiet()).phase,'budget-spent');
 const rows=fs.readFileSync(filePath,'utf8').trim().split(/\r?\n/).map(JSON.parse);
 a.deepEqual(rows.map(r=>r.state),['dispatching','accepted','dispatching','accepted']);
 a.equal(new Set(rows.map(r=>r.requestId)).size,2);a.equal(n,2);
});


test('mission completion stays sticky underneath Drift pause and cannot be cleared by resolve',()=>{
 const f=fixture();f.select();
 const e=f.cmd('delegate',{delegate:'Eve',minutes:15,permissions:['report']}).delegationToken;
 f.cmd('pause');
 const complete=f.cmd('hold',{state:'complete'},e);
 a.equal(complete.phase,'owner-paused');
 a.equal(complete.missionState,'complete');
 a.throws(()=>f.cmd('resolve'));
 a.throws(()=>f.cmd('select-mission',{mission:'one exact mission'}));
 const newMission=f.cmd('select-mission',{mission:'second exact mission'});
 a.equal(newMission.missionState,'unfinished');a.equal(newMission.phase,'off');
 a.throws(()=>f.cmd('hold',{state:'blocked'},e));
});

test('interrupted first ordinal stays reserved after Nexus reload and cannot submit again',async t=>{
 const root=path.join(NEXUS_ROOT,'dex');
 const {createTurnLedger}=require(path.join(root,'turn-ledger.js'));
 const {createServerDurability}=require(path.join(root,'server-durability.js'));
 const filePath=path.join(os.tmpdir(),'recurring-restart-fixture-'+randomUUID()+'.jsonl');
 t.after(()=>fs.rmSync(filePath,{force:true}));
 const make=()=>createServerDurability({ledger:createTurnLedger({filePath}),incidents:{record(){},stats(){return {};}}});
 const ticket={id:'fixed-fixture-arm:1',binding};
 let gestures=0;
 const route=()=>fixtureNexusReservation({durability:make(),withExactOwner:fn=>fn(),ownerContext:()=>({binding}),
   simulateExact:async tx=>{
     a.equal(tx.beforeGesture(),true);
     gestures++;
     return null; // Simulate losing the response after a possible native gesture.
   }});
 const attempt=r=>r({authorization:ticket,preflight:null,atCommit:()=>true});
 a.equal(await attempt(route()),null);
 const next=await attempt(route());
 a.equal(next.outcome,'not-submitted');a.equal(next.gestureAttempted,false);
 a.equal(gestures,1);
 const rows=fs.readFileSync(filePath,'utf8').trim().split(/\r?\n/).map(JSON.parse);
 a.deepEqual(rows.map(r=>r.state),['dispatching']);
});

test('top-up at budget exhaustion preserves expiry and restarts the quiet timer',async()=>{
 const f=fixture({defaults:{attemptCeiling:3}});f.select();f.enable();
 const nova=f.cmd('delegate',{delegate:'Nova',minutes:20,permissions:['allocate']}).delegationToken;
 await f.sample(120000);await f.sample(120000);
 a.equal(f.mode.snapshot().phase,'budget-spent');a.equal(f.mode.snapshot().missionState,'unfinished');
 const {expires}=f.mode.snapshot(),rev=f.mode.snapshot().scopeVersion;
 const top=f.cmd('allocate',{attempts:1},nova);
 a.equal(top.expires,expires);a.equal(top.attemptsUsed,2);a.equal(top.remainingAttempts,1);
 a.deepEqual([f.audit.at(-1).actor,f.audit.at(-1).from,f.audit.at(-1).to,f.audit.at(-1).consumed],['Nova',2,3,2]);
 a.throws(()=>f.cmd('allocate',{attempts:1,expectedVersion:rev},nova));
 await f.sample(119999);a.equal(f.calls.length,2);
 await f.sample(1);
 a.deepEqual(f.calls.map(t=>t.ordinal),[1,2,3]);a.equal(new Set(f.calls.map(t=>t.armId)).size,1);
});
test('allocation cannot revive uncertain, expired, paused or held missions',async()=>{
 for(const kind of ['uncertain','expired','paused','provider','draft','authority']){
   const f=fixture({defaults:{attemptCeiling:4},...(kind==='uncertain'?{reserve:async()=>null}:{})});
   f.select();f.enable();
   const eve=f.cmd('delegate',{delegate:'Eve',minutes:120,permissions:['allocate']}).delegationToken;
   if(kind==='uncertain')await f.quiet();
   if(kind==='expired')await f.sample(1800000);
   if(kind==='paused')f.cmd('pause');
   if(kind==='provider')f.s.approvalPending=true;
   if(kind==='draft')f.s.pendingDelivery=true;
   if(kind==='authority')f.cmd('revoke',{delegate:'Eve'});
   a.throws(()=>f.cmd('allocate',{attempts:1},eve),kind);
   a.equal(f.mode.snapshot().allocatedAttempts,2);
 }
});

test('two delegates cannot both spend a shared last allocation slot',()=>{
 const f=fixture({defaults:{attemptCeiling:3}});f.select();f.enable();
 const eve=f.cmd('delegate',{delegate:'Eve',minutes:20,permissions:['allocate']}).delegationToken;
 const nova=f.cmd('delegate',{delegate:'Nova',minutes:20,permissions:['allocate']}).delegationToken;
 const original=f.mode.snapshot();
 f.cmd('allocate',{attempts:1,expectedVersion:original.scopeVersion},eve);
 a.throws(()=>f.cmd('allocate',{attempts:1,expectedVersion:original.scopeVersion},nova),/Configuration changed/);
 a.throws(()=>f.cmd('allocate',{attempts:1},nova),/exceeds authority/);
 a.equal(f.mode.snapshot().authorizedMaxAttempts,3);
 a.equal(f.mode.snapshot().expires,original.expires);
});

test('24-hour cap, authenticated in-place extension, fresh quiet, and live resource summary',async()=>{
 const f=fixture({defaults:{thresholdSeconds:30,message:'Continue cells',durationMinutes:180,attemptLimit:1,attemptCeiling:3}});
 const start=f.enable.bind(f); f.select(); start();
 const v=await f.quiet(4), original=f.calls[0];
 a.equal(v.phase,'budget-spent');
 const outgoing=original.renderMessage();
 a.match(outgoing,/^Continue cells \[NovaWatch mission status\] unfinished;/);
 a.doesNotMatch(outgoing,/[\r\n]/);
 a.match(outgoing,/Authorization remaining: .* Expires: .* \(UTC\)\./);
 a.match(outgoing,/Continuation attempts remaining after this send: 0 \/ 1/);
 a.match(outgoing,/Mission elapsed: .* Exhaustion does not mean completion\./);
 a.equal(v.approachingLimit,true);
 const old=f.mode.snapshot();
 a.throws(()=>f.cmd('extend-mission',{additionalMinutes:1261,additionalAttempts:0}),/24-hour/);
 a.throws(()=>f.cmd('extend-mission',{additionalMinutes:0,additionalAttempts:3}),/ceiling/);
 const next=f.cmd('extend-mission',{additionalMinutes:1260,additionalAttempts:2});
 a.equal(next.expires,old.expires+1260*60000);a.equal(next.remainingAttempts,2);
 a.equal(next.attemptsUsed,1);a.equal(next.mission,old.mission);a.equal(next.phase,'counting');
 a.equal((await f.sample(29999)).attemptsUsed,1);
 a.equal((await f.sample(1)).attemptsUsed,2);
 a.equal(f.calls[1].armId,original.armId);a.equal(f.calls[1].ordinal,2);
 a.equal(f.calls[1].initialExpires,old.expires);a.match(f.calls[1].renderMessage(),/Expires: .*UTC/);
 a.equal(f.audit.at(-1).action,'extend-mission');
 await f.sample(1440*60000);
 a.throws(()=>f.cmd('extend-mission',{additionalMinutes:1,additionalAttempts:0}),/unexpired/);
});

test('a new owned run fences the last gesture, even after the reservation',async()=>{
 let active=false,allowed,f;
 f=fixture({readWork:()=>active?{state:'waiting'}:null,reserve:async(ticket,gate)=>{
   active=true;allowed=gate(f.s);
   return {key:ticket.key,outcome:'not-submitted',gestureAttempted:false};
 }});
 f.select();f.enable();await f.sample(120000);
 a.equal(allowed,false);
});
test('a replacement run or revised result invalidates a ready reservation without acknowledging it',async()=>{
 for(const change of [{id:'replacement'},{reason:'failed'}]){
  let f,allowed,acknowledged=0;
  let work={id:'first',state:'ready',reason:'passed',acknowledge(){acknowledged++;}};
  f=fixture({readWork:()=>work,reserve:async(ticket,gate)=>{
   work={...work,...change};
   allowed=gate(f.s);
   return {key:ticket.key,outcome:'not-submitted',gestureAttempted:false};
  }});
  f.select();f.enable();await f.sample(120000);
  a.equal(allowed,false);
  a.equal(acknowledged,0);
 }
});
test('a terminal qualifier wakes once and keeps the approved objective out of repeat messages',async()=>{
 let work=null,n=0;
 const message='Original objective at stale baseline '+ 'x'.repeat(1300);
 const f=fixture({defaults:{message,durationMinutes:90,attemptLimit:5,attemptCeiling:5},readWork:()=>work});
 f.select();f.enable();await f.sample(120000);
 a.ok(f.calls[0].renderMessage().startsWith(message));
 work={id:'run',state:'waiting'};
 a.equal((await f.sample(1800000)).attemptsUsed,1);
 work={id:'run',state:'ready',reason:'qualification result ready: HELD',acknowledge(){n++;work={id:'run',state:'settled'};}};
 await f.sample(1000);await f.sample(150000);
 a.equal(f.calls.length,2);a.equal(n,1);
 const wake=f.calls[1].renderMessage();
 a.match(wake,/Current-Mission\.txt.*HELD/);a.doesNotMatch(wake,/stale baseline/);
 a.ok(wake.length<800);a.equal(f.mode.snapshot().settings.message,message);
 f.mode.interlock('Stopped from local dashboard');work={id:'new',state:'ready'};
 a.equal((await f.sample(240000)).attemptsUsed,2);
});

