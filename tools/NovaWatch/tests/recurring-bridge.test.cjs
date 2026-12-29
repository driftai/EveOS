'use strict';
const {test}=require('node:test'),a=require('node:assert/strict');
const {createRecurring,hash}=require('../recurring-mode.cjs');
const {createRecurringBridge}=require('../recurring-bridge.cjs');
const {createRecurringEvidence}=require('../recurring-evidence.cjs');
const key='1'.repeat(64);
const binding={url:'https://chatgpt.com/dots/nova~fixture',tabId:1,documentId:'doc',sessionId:'nexus'};

function fixture({reserve,defaults,maintain=true,readWork}={}){
 let now=1000,invent=0; const audit=[],calls=[];
 const s={binding,exactEpoch:7,monitoring:true,positive:false,ownerMissionHold:false,providerClear:true,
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

test('a stopped ticket can cancel its pending request without authorizing another gesture',async()=>{
 let current=true,cancelled=0,samples=0,delivery;
 const monitor={automaticBinding:()=>binding,automaticDelivery:()=>delivery,
   automaticCancel(grant,{requestId}){
     const cancel=id=>bridge.authorize(new URLSearchParams({phase:'cancel',request:id,id:grant.id}),grant.token);
     a.equal(cancel(delivery.id),null);
     a.equal(cancel(requestId),grant);
     cancelled++;
   },
   async automaticRequest(action,grant,{requestId}){
     if(action==='preflight')return {ready:true,...binding,turnId:'before'};
     delivery={id:requestId};
     const gesture=()=>bridge.authorize(new URLSearchParams({phase:'gesture',request:requestId,id:grant.id}),grant.token);
     a.equal(gesture(),grant);
     a.equal(gesture(),null);
     a.equal(samples,1);
     current=false;
     bridge.cancel();
     return null;
   }};
 const bridge=createRecurringBridge({monitor,current:()=>current,clock:()=>1000,enabled:true,evidence:()=>{
   samples++;
   return {binding,monitoring:true,providerClear:true,approvalPending:false,usageLimited:false,
     ownerMissionHold:false,draftClear:true,pendingDelivery:false,positive:false,quietSample:{available:true}};
 }});
 a.equal(await bridge.reserveExact({key:'fixture',binding,expires:60000,message:'test'},()=>true),null);
 bridge.cancel();
 a.equal(cancelled,1);
});

test('final automatic text samples resources after preflight, before exact submission',async()=>{
 let now=1000,delivery;
 const s={binding,monitoring:true,providerClear:true,approvalPending:false,usageLimited:false,
   ownerMissionHold:false,draftClear:true,pendingDelivery:false,positive:false,quietSample:{available:true}};
 const monitor={automaticBinding:()=>binding,automaticDelivery:()=>delivery,
   async automaticRequest(action,grant,r){
     if(action==='preflight'){now+=2200;return {ready:true,...binding,turnId:'prior'};}
     a.equal(grant.text,'Continue cells / live after preflight at 3200');
     delivery={id:r.requestId};
     const approved=bridge.authorize(new URLSearchParams({phase:'gesture',request:r.requestId,id:grant.id}),grant.token);
     a.equal(approved.text,grant.text);
     return {requestId:r.requestId,recurringSettled:true,committed:true,authorRole:'user',messageId:'new-user',exact:binding};
   }};
 const bridge=createRecurringBridge({monitor,evidence:()=>s,current:()=>true,clock:()=>now,enabled:true});
 const result=await bridge.reserveExact({key:'first',binding,expires:60000,message:'Continue cells',
   renderMessage:()=> 'Continue cells / live after preflight at '+now},()=>true);
 a.equal(result.outcome,'accepted');
});

test('only the exact final automatic gesture can defer its staged draft to the browser recheck',async()=>{
 let now=10000,delivery,active,gestures=0;
 const live={monitoring:true,bridgeConnected:true,targetLocked:true,exactTargetSelected:true,
   target:{origin:'web',identity:binding.url},state:'unknown',missionHold:'none',exactObservationEpoch:1,
   exactObservationAgeMs:0,exactObservationAt:10000,activityEvidence:{positives:[]},
   webBrowserCue:{state:'not-observed',ageMs:0},webTypingCue:{state:'not-observed',ageMs:0},
   exactObservation:{busy:false,hasText:false},manualPreflight:'preflight-ready',
   manualDeliveryPending:true,qualificationAutoRPC:true,qualificationManualRPC:false};
 const read=createRecurringEvidence({readStatus:()=>live,readBinding:()=>binding,readDelivery:()=>delivery,
   readRequest:()=>active,clock:()=>now,steady:()=>now});
 const monitor={automaticBinding:()=>binding,automaticDelivery:()=>delivery,
   async automaticRequest(action,grant,{requestId}){
     active=requestId;
     const auth=(phase,id=requestId)=>bridge.authorize(new URLSearchParams({phase,id:grant.id,request:id}),grant.token);
     if(action==='preflight'){
       a.ok(auth('identify'));return {ready:true,...binding,turnId:'prior'};
     }
     delivery={id:requestId,origin:'automatic'};
     a.ok(auth('reserve'));
     live.exactObservation.hasText=true;live.manualPreflight='context-unavailable';
     a.equal(read().draftClear,false);
     a.equal(auth('reserve'),null);
     a.equal(auth('gesture','wrong-request'),null);
     delivery.origin='manual';a.equal(auth('gesture'),null);delivery.origin='automatic';
     active='wrong-rpc';a.equal(auth('gesture'),null);active=requestId;
     live.activityEvidence.positives=['websiteTyping'];a.equal(auth('gesture'),null);live.activityEvidence.positives=[];
     live.manualPreflight='provider-modal-hold';a.equal(auth('gesture'),null);
     live.manualPreflight='context-unavailable';
     now+=15001;a.equal(auth('gesture'),null);now-=15001;
     a.equal(auth('gesture').text,grant.text);
     a.equal(auth('gesture'),null);
     return {requestId,gestureAttempted:false,exact:binding};
   }};
 const bridge=createRecurringBridge({monitor,evidence:read,current:()=>true,clock:()=>now,enabled:true});
 const result=await bridge.reserveExact({key:'one',binding,expires:60000,message:'Continue cells'},s=>{
   a.equal(s.draftClear,true);gestures++;return true;
 });
 a.equal(gestures,1);a.equal(result.outcome,'not-submitted');a.equal(result.gestureAttempted,false);
});

test('maximum held checkpoint restores history, never sending authority',()=>{
 const make=()=>createRecurring({clock:()=>4000,verifyRecovery:()=>true});
 const record={
   armId:'464a9694-846f-4914-bea9-58c21a7af34c',binding,mission:'fixture overnight',
   armedAt:1000,expires:1000+1440*60000,attemptsUsed:499,allocatedAttempts:500,
   authorizedMaxAttempts:500,ownerPaused:false,missionState:'unfinished',requestId:'nova-recur-'+'a'.repeat(64),
   settings:{durationMinutes:1440,attemptLimit:500,attemptCeiling:500}
 };
 const m=make();
 a.equal(m.restoreHeld(record),true);
 const restored=m.snapshot();
 a.equal(restored.phase,'uncertain');
 a.equal(restored.deliveryDisposition,'unresolved');
 a.equal(restored.productionSending,false);
 a.equal(restored.remainingAttempts,1);
 a.equal(make().restoreHeld({...record,expires:record.expires+60000,settings:{...record.settings,durationMinutes:1441}}),false);
 a.equal(make().restoreHeld({...record,allocatedAttempts:501,authorizedMaxAttempts:501,
   settings:{...record.settings,attemptLimit:501,attemptCeiling:501}}),false);
});

test('expired clean mission releases the start fence even before another observation',async()=>{
 const f=fixture({defaults:{durationMinutes:3}});f.select();const old=f.enable();
 await f.sample(179999,{draftClear:false});
 f.advance(1);const closed=f.mode.snapshot();
 a.equal(closed.phase,'expired');a.equal(closed.resources.remainingSeconds,0);
 a.equal(closed.resources.extensionOpen,false);a.equal(closed.missionState,'unfinished');
 a.equal(f.calls.length,0);
 const fresh=f.cmd('start-mission',{mission:'fresh owner start',settings:{},confirmSilentWorkRisk:true},key,{...f.s,draftClear:true,transportReady:true});
 a.equal(fresh.phase,'counting');a.equal(fresh.attemptsUsed,0);a.ok(fresh.expires>old.expires);a.equal(f.calls.length,0);
});

test('expired uncertain mission retains both the spent attempt and no-retry fence',async()=>{
 const f=fixture({defaults:{durationMinutes:3,thresholdSeconds:30},reserve:async(_ticket,gate)=>{gate(f.s);return null;}});
 f.select();f.enable();a.equal((await f.quiet(4)).phase,'uncertain');
 const expired=await f.sample(140000);
 a.equal(expired.phase,'expired');a.equal(expired.deliveryDisposition,'unresolved');a.equal(expired.attemptsUsed,1);
 a.equal(expired.missionState,'unfinished');a.equal(expired.resources.extensionOpen,false);
 a.throws(()=>f.cmd('start-mission',{mission:'new',settings:{},confirmSilentWorkRisk:true},key,{...f.s,transportReady:true}),/reconcile/);
});

test('expiry during the last attempt takes precedence over retry and unresolved receipt handling',async()=>{
 for(const unclicked of [true,false]){
   const f=fixture({defaults:{durationMinutes:3,thresholdSeconds:30,attemptLimit:1},reserve:async(ticket,gate)=>{
     if(!unclicked)a.equal(gate(f.s),true);
     f.advance(180000);
     return unclicked?{key:ticket.key,outcome:'not-submitted',gestureAttempted:false,code:'staged-send-not-clicked'}:null;
   }});
   f.select();f.enable();await f.quiet(2);
   const before=f.mode.snapshot();
   const expired=await f.sample();
   a.equal(expired.phase,'expired');
   a.equal(expired.scopeVersion,before.scopeVersion+1);
   a.equal(expired.deliveryDisposition,unclicked?'not-submitted':'unresolved');
   a.equal(expired.attemptsUsed,1);
   a.equal(expired.deliveryInFlight,false);
 }
});

test('expiry during a reservation blocks new starts until its original exact receipt returns',async()=>{
 let resolve,claim;
 const f=fixture({defaults:{durationMinutes:3,thresholdSeconds:30},reserve:(ticket,gate)=>{
  claim=ticket;a.equal(gate(f.s),true);return new Promise(r=>{resolve=r;});
 }});
 f.select();f.enable();await f.quiet(2);
 const pending=f.sample();
 a.equal(f.mode.snapshot().phase,'attempting');
 const expired=await f.sample(150000);
 a.equal(expired.phase,'expired');a.equal(expired.deliveryInFlight,true);
 a.throws(()=>f.cmd('start-mission',{mission:'new',settings:{},confirmSilentWorkRisk:true},key,{...f.s,transportReady:true}),/settle/);
 resolve({key:claim.key,outcome:'accepted',binding,authorRole:'user',messageId:'late exact receipt',observedAt:f.now()});
 const settled=await pending;
 a.equal(settled.phase,'expired');a.equal(settled.deliveryInFlight,false);a.equal(settled.deliveryDisposition,'confirmed');a.equal(settled.attemptsUsed,1);
 a.equal(f.cmd('start-mission',{mission:'new',settings:{},confirmSilentWorkRisk:true},key,{...f.s,transportReady:true}).phase,'counting');
});

test('a verified late settlement clears only the expired delivery fence and never re-arms',async()=>{
 const f=fixture({defaults:{durationMinutes:3,thresholdSeconds:30},reserve:async(_ticket,gate)=>{gate(f.s);return null;}});
 f.select();f.enable();await f.quiet(4);
 const state=await f.sample(140000);
 a.equal(f.mode.finishExpiredSettlement(state.scopeVersion-1),false);
 a.equal(f.mode.snapshot().deliveryDisposition,'unresolved');
 a.equal(f.mode.finishExpiredSettlement(state.scopeVersion),true);
 const after=f.mode.snapshot();
 a.equal(after.phase,'expired');a.equal(after.productionSending,false);a.equal(after.deliveryDisposition,'confirmed');
 a.equal(after.expires,state.expires);a.equal(after.attemptsUsed,state.attemptsUsed);
 a.equal(f.mode.finishExpiredSettlement(after.scopeVersion),false);
 a.equal(f.cmd('start-mission',{mission:'new',settings:{},confirmSilentWorkRisk:true},key,{...f.s,transportReady:true}).phase,'counting');
});

test('the next interval starts at receipt settlement, not at reservation',async()=>{
 const calls=[];let finish;
 const f=fixture({reserve:(ticket,gate)=>{
  calls.push(ticket);a.equal(gate(f.s),true);
  if(calls.length>1)return {key:ticket.key,outcome:'accepted',binding,authorRole:'user',messageId:'second',observedAt:f.now()};
  return new Promise(resolve=>{finish=()=>resolve({key:ticket.key,outcome:'accepted',binding,
   authorRole:'user',messageId:'first',observedAt:f.now()});});
 }});
 f.select();f.enable();const p=f.sample(120000);
 a.equal(f.mode.snapshot().phase,'attempting');
 await f.sample(120000);a.equal(calls.length,1);
 finish();a.equal((await p).quietRemainingSeconds,120);
 a.equal((await f.sample(119999)).attemptsUsed,1);
 a.equal((await f.sample(1)).phase,'budget-spent');
 a.deepEqual(calls.map(x=>x.ordinal),[1,2]);
});

test('a busy exact composer or stale probe never satisfies the current send check',()=>{
 let now=1000;
 const state={monitoring:true,bridgeConnected:true,targetLocked:true,exactTargetSelected:true,
  target:{origin:'web',identity:binding.url},state:'unknown',missionHold:'none',exactObservationEpoch:7,
  exactObservationAgeMs:0,exactObservationAt:now,activityEvidence:{positives:[]},
  webBrowserCue:{state:'not-observed',ageMs:0},webTypingCue:{state:'not-observed',ageMs:0},
  exactObservation:{busy:false,hasText:false},manualPreflight:'preflight-ready'};
 const read=createRecurringEvidence({readStatus:()=>state,readBinding:()=>binding,steady:()=>now});
 a.equal(read().quietSample.available,true);
 state.exactObservation.busy=true;
 a.equal(read().positive,true);a.equal(read().quietSample.available,false);
 state.exactObservation.busy=false;now+=15001;
 a.equal(read().quietSample.available,false);a.equal(read().draftClear,false);
});

test('a confirmed pre-click cleanup permits exactly one new gated attempt',async()=>{
 for(const kind of ['confirm','fail-again','unknown','budget','owner-draft']){
  let f;const tickets=[];
  f=fixture({defaults:kind==='budget'?{attemptLimit:1}:undefined,reserve:async(t,gate)=>{
   tickets.push(t);
   if(tickets.length===1||kind==='fail-again')
    return {key:t.key,outcome:'not-submitted',gestureAttempted:false,code:'staged-send-not-clicked'};
   if(kind==='unknown')return null;
   a.equal(gate(f.s),true);
   return {key:t.key,outcome:'accepted',binding,authorRole:'user',messageId:'safe-retry-result',observedAt:f.now()};
  }});
  f.select();f.enable();const first=await f.sample(120000);
  a.equal(first.phase,kind==='budget'?'budget-spent':'counting');
  await f.sample(1499);a.equal(tickets.length,1);
  if(kind==='owner-draft'){await f.sample(1,{draftClear:false,draftPresent:true});a.equal(tickets.length,1);}
  const next=await f.sample(1,{draftClear:true,draftPresent:false});
  a.equal(tickets.length,kind==='budget'?1:2);
  a.equal(next.phase,({budget:'budget-spent',unknown:'uncertain','fail-again':'stopped'})[kind]??'budget-spent');
  if(tickets.length===2)a.notEqual(tickets[0].key,tickets[1].key);
 }
});

test('qualification waiting preserves budget; result still requires a clear composer and exact receipt',async()=>{
 let work={state:'waiting'}, acknowledges=0;
 const f=fixture({readWork:()=>work}); f.select();f.enable();
 a.match((await f.sample(150000)).reason,/Waiting locally/);
 a.equal(f.mode.snapshot().attemptsUsed,0);
 work={state:'ready',reason:'qualification result ready: PASS',acknowledge(){acknowledges++;work=null;}};
 a.equal((await f.sample(1000,{draftClear:false,draftPresent:true})).attemptsUsed,0);
 a.equal(acknowledges,0);
 await f.sample(1000,{draftClear:true,draftPresent:false});
 a.equal(f.calls.length,1);a.equal(acknowledges,1);
 a.match(f.calls[0].renderMessage(),/qualification result ready: PASS/);
 await f.sample(1000);
 a.equal(f.calls.length,1);
});

test('local qualification waiting does not extend grant or override owner stop',async()=>{
 const expired=fixture({defaults:{durationMinutes:3},readWork:()=>({state:'waiting'})});
 expired.select();expired.enable();a.equal((await expired.sample(180000)).phase,'expired');
 const held=fixture({readWork:()=>({state:'waiting'})});
 held.select();held.enable();held.cmd('pause');await held.sample(150000);
 a.equal(held.mode.snapshot().phase,'owner-paused');a.equal(held.calls.length,0);
});

test('legacy recovery rereads changed evidence and binds a settlement to the original arm and exact receipt',async()=>{
 const path=require('node:path'),fs=require('node:fs'),vm=require('node:vm');
 const filename=require.resolve('../legacy-recovery.cjs');
 const files=new Map(),reads=[],module={exports:{}};
 let revision=0;
 const write=(name,value)=>{files.set(name,Buffer.from(typeof value==='string'?value:JSON.stringify(value)));revision++;};
 const stat=name=>files.get(path.basename(name));
 const disk={
  existsSync:name=>!!stat(name),
  statSync(name){
   const bytes=stat(name);
   return bytes&&{size:bytes.length,mtimeMs:revision,isFile:()=>true};
  },
  readFileSync(name,encoding){
   reads.push(path.basename(name));
   const bytes=stat(name);
   if(!bytes)throw Error('no such fixture');
   return encoding?bytes.toString(encoding):bytes;
  }
 };
 vm.runInNewContext(fs.readFileSync(filename,'utf8'),{
  module,Buffer,AbortSignal,require(name){
   if(name==='node:fs')return disk;
   if(name===path.join('offline','runtime-config'))return {dataDir:()=>'offline',servicePort:()=>32123};
   if(['node:path','node:crypto'].includes(name))return require(name);
   throw Error('unexpected dependency '+name);
  }
 },{filename});
 const sha=value=>require('node:crypto').createHash('sha256').update(value).digest('hex');
 const start=Date.parse('2026-01-01T00:00:00Z'),at=start+10000,expires=start+3600000;
 const iso=ms=>new Date(ms).toISOString();
 const message='Continue fixture';
 const text=message+' [NovaWatch mission status] unfinished; automatic continuation attempt. '+
  'Authorization remaining: 0h 59m 50s. Expires: '+iso(expires)+' (UTC). Continuation attempts remaining after this send: 2 / 3. '+
  'Mission elapsed: 0h 0m 10s. Continue useful authorized work without stopping at intermediate milestones. Exhaustion does not mean completion.';
 const armId='offline-arm',requestId='offline-request',id='user-row',roomId='offline-room';
 const checkpoint={schema:'novawatch-legacy-recovery-checkpoint-v1',ownerPaused:false,missionState:'unfinished',
  lockedUrl:binding.url,mission:'fixture',expires,allocatedAttempts:3,attemptsUsed:1,remainingAttempts:2,
  configuredMessageLength:message.length,configuredMessageNormalizedSha256:sha(message),deliveredLength:text.length,
  approvalAudit:{at:iso(start),armId},durableClaim:{at:iso(at),requestId,targetId:binding.tabId},
  transportHold:{id:'pending'},chatHistoryWitness:{roomId,complete:true,userRow:{id,sent:iso(at+1)},
   before:{sent:iso(start)},after:{sent:iso(at+30000)}}};
 const audit='continuation-control-audit.jsonl',proof='legacy-recovery-evidence.json';
 const evidence={checkpointHash:sha(JSON.stringify(checkpoint)),message,auditHash:sha('audit'),
  row:{id,roomId,text,at:at+1,role:'user'}};
 const read=module.exports.createRecoveryReader({directory:'offline',nexusRoot:'offline',clock:()=>at+40000,
  fetcher:async()=>{throw Error('read-only fixture must not dispatch');}});
 a.equal(read(),null);
 a.equal(reads.length,0);
 write('legacy-recovery-checkpoint.json',checkpoint);
 write(proof,'x'.repeat(131073));
 a.equal(read(),null);a.equal(reads.length,0);
 write(audit,'audit');
 write(proof,{...evidence,row:{...evidence.row,text:text+' edited'}});
 a.equal(read(),null);
 write(proof,evidence);
 const recovery=read(),mission={...checkpoint};
 a.ok(recovery);a.equal(read(),recovery);
 a.equal(recovery.shape({...binding,tabId:99}),null);
 const restored=recovery.shape(binding);
 a.equal(restored.settings.message,message);
 a.equal(recovery.verifyRecovery(restored),true);
 a.equal(recovery.verifyRecovery({...restored,allocatedAttempts:30}),false);
 const preview=recovery.preview({binding,mission});
 a.equal(preview.holdId,'pending');a.equal(preview.remaining,2);
 a.equal(recovery.preview({binding,mission:{...mission,ownerPaused:true}}),null);
 a.equal(await recovery.settle({binding,mission,approved:preview,approvalDeadline:at+40000}),null);
 const grant='manual-qualification.json',ledger='dex-turn-ledger.jsonl';
 const accepted={recurring:{grantId:armId},requestId,state:'accepted',recurringReceipt:sha(id)};
 write(grant,{url:binding.url,pending:{id:'pending'}});write(ledger,accepted);
 a.equal(recovery.settledFor(binding),null);
 write(grant,{url:binding.url});write(ledger,{...accepted,recurringReceipt:sha('another-row')});
 a.equal(recovery.settledFor(binding),null);
 write(ledger,accepted);
 const settled=recovery.settledFor(binding);
 a.deepEqual([settled.requestId,settled.messageId],[requestId,id]);
 a.equal(recovery.preview({binding,mission}),null);
 write(audit,'replaced');
 a.equal(recovery.verifyRecovery(restored),false);
 a.equal(recovery.settledFor(binding),null);
 write(proof,{...evidence,checkpointHash:'stale'});
 a.equal(read(),null);
 files.clear();reads.length=0;
 a.equal(read(),null);a.equal(reads.length,0);
});
