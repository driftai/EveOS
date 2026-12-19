import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import { world, fakePlayer, roomGlobals } from './v13107-falsifiers.js';

const source = fs.readFileSync(new URL('../../../public/client/sync-room-log.js', import.meta.url), 'utf8');

function loadRoomLog() {
  const element = () => ({value:'', textContent:'', addEventListener() {}, focus() {}, select() {}});
  const nodes = {syncRoomLog:element(), syncRoomLogText:element(), syncRoomLogCopy:element(),
    syncRoomLogClear:element(), syncRoomLogCount:element()};
  let serverNow = 1000;
  const context = {document:{getElementById:id => nodes[id] || null}, navigator:{}, performance:{now:() => serverNow},
    roomId:'room-1', session:{memberId:'tv'}, state:{presentationEpoch:1, members:[{id:'tv', name:'TV'}]},
    estimatedServerNow:() => serverNow, setTimeout, console};
  context.window = context;
  vm.runInNewContext(source, context, {filename:'sync-room-log.js'});
  return {ctx:context,log:context.window.watchFusionRoomSyncLog, advance:ms => {serverNow += ms;}};
}

export async function runRoomLogChecks(check) {
  await check('ROOMLOG-01:source-trust transitions are recorded immediately, not on the 4.5 s cadence', () => {
    const {log, advance} = loadRoomLog();
    const peer = {member:'tv', positionMs:5000, roomPositionMs:5000};
    const snapshots = () => JSON.parse(log.export()).snapshots.map(row => row.source);
    log.observe([peer], {reference:'room-clock', source:'off-phase'});
    advance(500);
    log.observe([peer], {reference:'room-clock', source:'off-phase'});
    assert.deepEqual(snapshots(), ['off-phase'], 'an unchanged state still waits for the periodic cadence');
    advance(500);
    log.observe([peer], {reference:'room-clock', source:'live'});
    advance(400);
    log.observe([peer], {reference:'room-clock', source:'frozen'});
    assert.deepEqual(snapshots(), ['off-phase','live','frozen'], 'each src change lands in the trace at once');
  });
  await run06jPrecisionChecks(check);
  await runActivityChecks(check);
  await runCopyIsolationChecks(check);
  await run06jhChecks(check);
  await run06jiChecks(check);
  await run06jicChecks(check);
  await run06jidChecks(check);
}

// 06j: identical media samples against different private target leases are not a room comparison.
function precisionFixture({rate=1, anchorShift=0}={}) {
  const node=()=>({value:'',open:false,textContent:'',children:[],append(...items){this.children.push(...items);},replaceChildren(...items){this.children=items;},addEventListener(){},setAttribute(){},focus(){},select(){}});
  const nodes=new Map(),get=id=>{if(!nodes.has(id))nodes.set(id,node());return nodes.get(id);};
  let now=200000;
  const ctx={document:{getElementById:get,createElement:node,activeElement:null},$:get,navigator:{},roomId:'r',session:{memberId:'h',publicId:'h'},state:{presentationEpoch:1,playoutSegment:4,hostId:'h',source:{videoId:'song'},linkedSourceActive:true,playback:{rate,paused:false,position:200+anchorShift/1000,projectedAt:now},members:[{id:'h',name:'Host'},{id:'v',name:'TV'}]},performance:{now:()=>now},estimatedServerNow:()=>now,console};ctx.window=ctx;ctx.isHost=()=>true;
  const read=name=>fs.readFileSync(new URL('../../../public/client/'+name+'.js',import.meta.url),'utf8');
  for(const name of ['precision-policy','sensor-provenance','sync-room-log','sync-center'])vm.runInNewContext(read(name),ctx);
  const peer=(member,{age=10,offset=0,target=0,localAnchor=0,speed=rate,extra={}}={})=>({member,playoutSegment:4,ready:true,playing:true,buffering:false,sampledAt:now-age,positionMs:200000+(now-200000)*rate-age*speed+offset,roomPositionMs:200000+(now-200000-age)*rate+localAnchor,targetPositionMs:200000+(now-200000-age)*rate+target,rate:speed,startupPhase:'fine-locked',recentCorrection:'locked',sensor:{clockState:'bounded',clockBoundMs:8,timelineState:'advancing',heldMs:1,audibleOutput:'player'},...extra});
  const rows=(a,b)=>[peer('h',a),peer('v',b)];
  ctx.watchFusionPlayout={sourceErrorMs:(p,c,t)=>c?.source==='live'&&p.playoutSegment===4&&p.ready&&p.playing&&!p.buffering&&!p.correcting&&t-p.sampledAt<=1500?p.testSourceError??null:null};
  const observe=(a,b,options={},rosterSize=2)=>{const reports=rows(a,b).filter(p=>!p.omit);ctx.watchFusionRoomSyncLog.observe(reports,{segment:4,reference:'linked-tab',source:'live',sourceReferenceAt:now-80,uncertaintyMs:10,phaseMs:35,...options},{members:rosterSize,reporting:reports.length});return JSON.parse(ctx.watchFusionRoomSyncLog.export()).snapshots.at(-1);};
  const list=node();const ui=(a,b)=>{ctx.watchFusionSyncCenter.renderPeers(list,rows(a,b),ctx.state.members);return Object.fromEntries(list.children[0].children[1].children.map(m=>[m.children[0].textContent,m.children[1].textContent]));};
  return {ctx,observe,ui,advance:ms=>{now+=ms;}};
}
export async function run06jPrecisionChecks(check){
  await check('WF06JE-05:fresh sample clock provenance is exported without source identifiers',()=>{
    for(const [age,clock,gap] of [[100,'server-qualified',1000],[100,'relay-bounded',null],[3000,null,null]]){
      const l=precisionFixture();l.ctx.watchFusionLinkedTab={active:()=>true,metadata:()=>({sampledAt:Date.now()-age,sampleClock:clock||'server-qualified',relayAgeGapMs:1000,pageUrl:'private-source'})};
      const e=l.observe({},{}).linkedSourceEvidence;assert.equal(e.sampleClock,clock);assert.equal(e.relayAgeGapMs,gap);assert.ok(!JSON.stringify(e).includes('private-source'));
    }
  });
  await check('WF06J-01:mixed target leases do not inflate 13ms into 48ms',()=>{
    const s=precisionFixture().observe({age:8,offset:27},{age:610,offset:14,target:35});
    assert.equal(s.timelineSpreadMs,13);assert.equal(s.groupSpreadMs,13);assert.equal(s.peers[1].relativeToHostMs,-13);
    assert.equal(s.peers[0].targetErrorMs,27);assert.equal(s.peers[1].targetErrorMs,-21);assert.equal(s.speakerPhase,'not-measured');
  });
  await check('WF06J-02:separate targets cannot hide real 130ms separation',()=>{
    const s=precisionFixture().observe({offset:0},{age:610,offset:130,target:130});assert.equal(s.timelineSpreadMs,130);assert.equal(s.groupPhase,'players-disagree');
  });
  await check('WF06J-03:republished room anchors cannot change player separation',()=>{
    const s=precisionFixture({anchorShift:100}).observe({age:8,offset:27},{age:610,offset:14,target:35,localAnchor:100});
    assert.equal(s.timelineSpreadMs,13);assert.equal(s.comparisonReference,'common-room-clock');assert.equal(s.commonModeMs,-73);
  });
  await check('WF06J-04:stale future replaced and recovering reports are not comparison witnesses',()=>{
    for(const b of [{age:1501},{age:-1},{extra:{playoutSegment:3}},{extra:{playoutSegment:null}},{extra:{correcting:true}},{extra:{startupPhase:'decoder-stalled'}},{extra:{positionMs:null}}]){
      const s=precisionFixture().observe({},b);assert.equal(s.timelineSpreadMs,null,JSON.stringify(b));assert.equal(s.timelinePlayerCount,1);
    }
  });
  await check('WF06J-05:project observations at their actual rates not the room rate',()=>{
    const s=precisionFixture({rate:1.25}).observe({age:100,speed:1.25,offset:12},{age:800,speed:1,offset:2});
    assert.equal(s.timelineSpreadMs,10);assert.equal(s.peers[1].relativeToHostMs,-10);
  });
  await check('WF06J-06:Sync Center uses a common instant rather than per-player room anchors',()=>{
    const l=precisionFixture(),a={age:8,offset:27},b={age:610,offset:14,localAnchor:100};let metrics;
    for(let i=0;i<5;i++){metrics=l.ui(a,b);l.advance(700);}
    assert.match(metrics['Player-to-player timeline spread'],/^13 ms \(/);assert.match(metrics['Clock-only spread upper estimate'],/^30 ms /);
  });
  await check('WF06J-07:small point estimate is not proof of ultra precision',()=>{
    const s=precisionFixture().observe({offset:1},{offset:6});assert.equal(s.timelineSpreadMs,5);assert.ok(s.clockOnlySpreadUpperMs>=21);assert.equal(s.speakerPhase,'not-measured');
    const uncertain=precisionFixture().observe({offset:0,extra:{sensor:{clockState:'bounded',clockBoundMs:80,audibleOutput:'player',timelineState:'advancing'}}},{offset:90});assert.equal(uncertain.groupPhase,'players-disagree');
    const t=JSON.parse(precisionFixture().ctx.watchFusionRoomSyncLog.export());assert.equal(t.traceVersion,'adaptive-room-06je-trace');
    const l=precisionFixture();l.observe({offset:0},{offset:4});l.advance(5000);l.observe({offset:0},{offset:8});
    const summary=JSON.parse(l.ctx.watchFusionRoomSyncLog.export()).trackSummaries[0];assert.equal(summary.within5,1);assert.equal(summary.within10,2);
  });
  await check('WF06J-08:held slow and jumped positions cannot certify a timeline comparison',()=>{
    for(const timelineState of ['held','slow','jumped']){const s=precisionFixture().observe({}, {extra:{sensor:{clockState:'bounded',clockBoundMs:8,timelineState,heldMs:1,audibleOutput:'player'}}});assert.equal(s.timelineSpreadMs,null,timelineState);}
  });
}

async function runActivityChecks(check){
  const missing={extra:{omit:true}}, valid=error=>({offset:error,extra:{testSourceError:error}});
  await check('WF06JA-01:hidden absent host does not invalidate qualified TV source following or become a full room pass',()=>{
    const l=precisionFixture();l.ctx.document.hidden=true;const s=l.observe(missing,valid(8));
    assert.equal(s.activity.localParticipation,'background-inactive');assert.equal(s.activity.sourceContinuity,'viewer-source-within-50');
    assert.equal(s.timelineSpreadMs,null);assert.equal(s.activity.measuredViewers,1);assert.equal(s.activity.maxViewerSourceErrorMs,8);
    const t=JSON.parse(l.ctx.watchFusionRoomSyncLog.export()).trackSummaries[0];assert.equal(t.backgroundInactive,1);assert.equal(t.unmeasured,1);assert.equal(t.qualifiedWithin50,0);assert.equal(t.sourceViewerWithin50,1);
  });
  await check('WF06JA-02:hidden advancing host remains active and genuine viewer drift is not excused',()=>{
    const l=precisionFixture();l.ctx.document.hidden=true;let s=l.observe(valid(0),valid(160));
    assert.equal(s.activity.localParticipation,'background-active');assert.equal(s.activity.sourceContinuity,'viewer-source-outside-100');assert.equal(s.timelineSpreadMs,160);
    l.advance(100);s=l.observe(missing,valid(96));assert.equal(s.activity.sourceContinuity,'viewer-source-monitoring');
    l.advance(100);s=l.observe(missing,valid(160));assert.equal(s.activity.sourceContinuity,'viewer-source-outside-100');assert.equal(s.timelineSpreadMs,null);
  });
  await check('WF06JA-03:foreground reacquisition persists until qualified local and room alignment',()=>{
    const l=precisionFixture();l.ctx.document.hidden=true;l.observe(missing,valid(4));l.advance(60000);l.ctx.document.hidden=false;
    let s=l.observe(missing,valid(4));assert.equal(s.activity.localParticipation,'foreground-reacquiring');assert.equal(s.activity.coverageGapMs,60000);
    l.advance(100);s=l.observe(valid(1900),valid(4));assert.equal(s.activity.localParticipation,'foreground-reacquiring');assert.equal(s.timelineSpreadMs,1896);
    l.advance(100);s=l.observe(valid(0),valid(4));assert.equal(s.activity.localParticipation,'foreground-active');assert.equal(s.timelineSpreadMs,4);
  });
  await check('WF06JA-04:missing stale held or unqualified source evidence never certifies continuity',()=>{
    for(const [tv,c] of [[missing,{}],[{age:1600,extra:{testSourceError:0}},{}],[{extra:{testSourceError:0,sensor:{timelineState:'held',clockState:'bounded',audibleOutput:'player'}}},{}],[valid(0),{sourceReferenceAt:1}],[valid(0),{source:'frozen'}]]){
      const l=precisionFixture();l.ctx.document.hidden=true;const s=l.observe(missing,tv,c);
      assert.ok(['viewer-source-unmeasured','source-unverified'].includes(s.activity.sourceContinuity));assert.equal(s.activity.measuredViewers,0);assert.equal(s.timelineSpreadMs,null);
    }
  });
  await check('WF06JA-05:ordinary visible outage and deliberate pause have different labels; room scope resets',()=>{
    const l=precisionFixture();l.ctx.document.hidden=false;let s=l.observe(missing,valid(3));assert.equal(s.activity.localParticipation,'foreground-unavailable');
    l.ctx.document.hidden=true;l.advance(100);l.observe(missing,valid(3));l.ctx.roomId='another';l.ctx.document.hidden=false;l.advance(100);s=l.observe(missing,valid(3));assert.equal(s.activity.localParticipation,'foreground-unavailable');assert.equal(s.activity.coverageGapMs,null);
    l.ctx.state.playback.paused=true;l.advance(100);s=l.observe(missing,valid(3));assert.equal(s.activity.localParticipation,'room-paused');assert.equal(s.activity.sourceContinuity,'room-paused');
  });
}

// Exercise actual copy handlers, not a static text or presence check.
function copyFixture(){
  const doc={activeElement:null,body:{appendChild(){}},execCommand:()=>false};
  const nodes=new Map(); const element=()=>({value:'',open:true,textContent:'',disabled:false,style:{},events:{},selectionStart:0,selectionEnd:0,
    addEventListener(k,fn){this.events[k]=fn;},setAttribute(){},remove(){},focus(){doc.activeElement=this;},select(){this.selectionStart=0;this.selectionEnd=this.value.length;}});
  doc.getElementById=id=>{if(!nodes.has(id))nodes.set(id,element());return nodes.get(id);};doc.createElement=element;
  let now=1000;const ctx={document:doc,navigator:{clipboard:{writeText:async()=>{throw Error('denied');}}},performance:{now:()=>now},estimatedServerNow:()=>now,
    roomId:'room',session:{memberId:'host'},state:{presentationEpoch:1,source:{title:'Synthetic song'},members:[{id:'host',name:'Host'},{id:'tv',name:'TV'},{id:'phone',name:'Phone'}]},setTimeout,console};ctx.window=ctx;
  vm.runInNewContext(source,ctx);const log=ctx.watchFusionRoomSyncLog;
  const area=doc.getElementById('syncRoomLogText'),copy=doc.getElementById('syncRoomLogCopy'),panel=doc.getElementById('syncRoomLog'),clear=doc.getElementById('syncRoomLogClear');
  function sample(extra={}){now+=5000;log.observe([{member:'host',positionMs:1000,roomPositionMs:1000,corrections:36,...extra}],{reference:'room-clock',source:'live'},{members:3,reporting:1});}
  async function click(){await copy.events.click();await new Promise(r=>setTimeout(r,25));}
  return {ctx,doc,area,copy,panel,clear,log,sample,click};
}
const clientSource=name=>fs.readFileSync(new URL('../../../public/client/'+name+'.js',import.meta.url),'utf8');
async function runCopyIsolationChecks(check){
  await check('WF06JC-06:partial room comparison cannot certify complete room acquisition',()=>{
    const h=precisionFixture();h.ctx.state.members.push({id:'phone',name:'Phone'});h.observe({offset:2},{offset:4},{},2);
    let t=JSON.parse(h.ctx.watchFusionRoomSyncLog.export()).trackSummaries[0];assert.equal(t.within50,1);assert.equal(t.fullRoomWithin50,0);assert.equal(t.fullRoomUnmeasured,1);assert.equal(t.firstAllWithin50At,null);
    h.advance(100);h.ctx.state.members.pop();h.observe({offset:2},{offset:4},{},2);t=JSON.parse(h.ctx.watchFusionRoomSyncLog.export()).trackSummaries[0];assert.equal(t.fullRoomComparable,1);assert.equal(t.fullRoomWithin50,1);assert.ok(t.firstAllWithin50At);assert.equal(t.firstQualifiedWithin50At,t.firstAllWithin50At);
  });
  await check('WF06JC-05:recovery stage and refresh evidence remain visible in copyable diagnostics',()=>{
    const h=copyFixture();h.sample({decoderRecovery:{outcome:'recovery-budget-restored',steps:1,stallMs:6500}});
    h.log.note('tv-decoder-resumed',{step:1,reason:'recovery-budget-restored'});
    assert.match(h.area.value,/recovery recovery-budget-restored \(1\/2\)/);
    const t=JSON.parse(h.log.export());assert.equal(t.snapshots[0].peers[0].decoderRecovery.steps,1);
    assert.ok(t.events.some(e=>e.kind==='tv-decoder-resumed'&&e.step===1));
  });
  await check('WF06JBR1-01:manual JSON selection survives new snapshots and repeated Select to copy',async()=>{
    const h=copyFixture();h.sample();await h.click();const captured=h.area.value;assert.equal(JSON.parse(captured).snapshots.length,1);
    for(let i=0;i<5;i++)h.sample();assert.equal(h.area.value,captured);assert.equal(h.area.selectionEnd,captured.length);
    h.doc.activeElement=h.copy;await h.click();assert.equal(h.area.value,captured);assert.equal(h.area.selectionEnd,captured.length);assert.equal(JSON.parse(h.log.export()).snapshots.length,6);
    h.panel.open=false;h.panel.events.toggle();h.doc.activeElement=null;h.panel.open=true;h.panel.events.toggle();assert.ok(!h.area.value.startsWith('{'));assert.match(h.area.value,/measured 0\/3/);assert.match(h.area.value,/36 corrections/);
  });
  await check('WF06JBR1-02:manual preview selection is not replaced while focused',()=>{
    const h=copyFixture();h.sample();h.area.focus();h.area.select();const before=h.area.value;h.sample();assert.equal(h.area.value,before);
    h.doc.activeElement=null;h.area.events.blur();assert.notEqual(h.area.value,before);
  });
  await check('WF06JBR1-03:scope or Clear invalidates an in-flight export',async()=>{
    for(const action of ['clear','room']){
      const h=copyFixture();h.sample();let finish;const started=new Promise(resolve=>{h.ctx.navigator.clipboard.writeText=()=>new Promise((_,reject)=>{finish=()=>reject(Error('denied'));resolve();});});
      const pending=h.click();await started;if(action==='clear')h.clear.events.click();else {h.ctx.roomId='other';h.sample();}
      finish();await pending;assert.equal(h.copy.disabled,false);assert.ok(!h.area.value.startsWith('{'));assert.equal(h.copy.textContent,'Copy log');
    }
  });
  await check('WF06JBR1-04:healthy room refocus does not rejoin but stale disconnected or visible-return rooms do',async()=>{
    let now=1000,requests=0,connected=true;const callbacks={};
    const ctx={roomId:'room',session:{memberId:'member'},state:{roomId:'room',revision:1},eventSource:null,remotePollTimer:null,
      performance:{now:()=>now},document:{visibilityState:'visible',addEventListener:(k,fn)=>callbacks[k]=fn},addEventListener:(k,fn)=>callbacks[k]=fn,
      watchPartyRealtime:{connected:()=>connected},setStatus(){},apiUrl:s=>s,currentName:()=> 'Host',accountId:'account',roomCode:'code',
      AbortController,setTimeout,clearTimeout,fetch:async()=>{requests++;throw Error('offline fixture');},console};ctx.window=ctx;
    vm.runInNewContext(clientSource('room-connection'),ctx);ctx.applyIncomingRoomState({roomId:'room',revision:2,serverTime:1000});
    for(let i=0;i<3;i++)await callbacks.focus();assert.equal(requests,0);
    now+=16000;await callbacks.focus();assert.equal(requests,1);ctx.applyIncomingRoomState({roomId:'room',revision:3,serverTime:17000});
    connected=false;await callbacks.focus();assert.equal(requests,2);connected=true;await callbacks.visibilitychange();await new Promise(r=>setTimeout(r,0));assert.equal(requests,3);
    ctx.roomId='other';await callbacks.focus();assert.equal(requests,4);
  });
  await check('WF06JBR1-05:log gestures cannot prime or unmute players, ordinary audio gestures still work',async()=>{
    const ctx=world(),p=fakePlayer(ctx,{state:1,muted:true});roomGlobals(ctx,p,{targetOffsetSec:0});
    let applications=0;Object.assign(ctx,{autoplayWasBlocked:true,userGesturePrimeUsed:false,userGesturePrimeInstalled:false,pendingVideoId:'video',suppressAudioPersistence:false,
      YT:{PlayerState:{PLAYING:1}},authoritativeRoomAudio:()=>({volume:57,muted:false}),applyRoomAudioState:()=>{applications++;p.unMute();return true;},setStatus(){}});
    vm.runInContext(clientSource('youtube-player'),ctx);ctx.installUserGesturePrime();vm.runInContext(clientSource('room-audio-unlock'),ctx);ctx.advance(500);
    for(const kind of ['pointerdown','touchstart','keydown','click'])for(const fn of ctx.windowListeners.get(kind)||[])await fn({isTrusted:true,target:{closest:s=>s==='#syncRoomLog'?{}:null}});
    assert.equal(applications,0);assert.equal(p.calls.length,0);
    for(const fn of ctx.windowListeners.get('pointerdown')||[])await fn({isTrusted:true,target:{closest:()=>null}});
    assert.ok(applications>0);assert.equal(p.muted,false);
  });
  await check('WF06JBR1-06:local linked-host hydration cannot echo a seek or pause to the source',()=>{
    let now=1000,position=30,playerState=1;const controls=[];
    const ctx={roomId:'room',state:{linkedSourceActive:true},isHost:()=>true,followsRoomPlayback:()=>true,applyingRemote:false,playerInitializing:false,primingPlayer:false,ytPlayerReady:true,
      ytPlayer:{getCurrentTime:()=>position,getPlaybackRate:()=>1,getPlayerState:()=>playerState},YT:{PlayerState:{PLAYING:1,PAUSED:2,BUFFERING:3}},performance:{now:()=>now},setInterval(){},
      watchFusionLinkedTab:{active:()=>true,applying:()=>false,metadata:()=>({paused:false}),control:(...args)=>controls.push(args)},console};ctx.window=ctx;
    vm.runInNewContext(clientSource('linked-playback-sync'),ctx);vm.runInNewContext(clientSource('commands'),ctx);
    ctx.sampleLinkedYoutubePosition();ctx.applyingRemote=true;now+=250;position=40;playerState=3;ctx.onYouTubeStateChange({data:3});ctx.sampleLinkedYoutubePosition();
    playerState=2;ctx.onYouTubeStateChange({data:2});assert.equal(controls.length,0);
    ctx.applyingRemote=false;playerState=1;ctx.sampleLinkedYoutubePosition();assert.equal(controls.length,0);
    now+=250;position=50;ctx.sampleLinkedYoutubePosition();assert.deepEqual(controls,[['seek',50]]);
  });
}

// 06jh: display lifecycle, 26ms excitation gap, repeat retention, and diagnostic load.
async function run06jhChecks(check){
  const episode=(offset=.026,mode='clean',host=true)=>{
    const ctx=world(),p=fakePlayer(ctx,{position:30-offset}),events=[],listeners={};let starts=0,witness=null;
    roomGlobals(ctx,p,{targetOffsetSec:0,host,uncertaintyMs:11});
    ctx.document.addEventListener=(k,fn)=>{(listeners[k]??=[]).push(fn);};
    ctx.watchFusionPlayout.status=()=>({source:'live',reference:'linked-tab',uncertaintyMs:11,sourcePhaseMs:0,anchorPositionMs:30000,anchorAt:1.7e12,rate:1,phaseMs:0});
    ctx.watchFusionPlayout.hasSourceReference=()=>true;
    ctx.watchPartyClock={precise:()=>mode!=='thin',rttMs:()=>mode==='thin'?60:5};
    ctx.WatchFusionHostSeekPolicy={sourceBlocker:()=>mode==='disputed'?'host-source-disagrees':null};
    ctx.watchFusionViewerArbiter.snapshot=()=>ctx.ytPlayer.rate!==1&&witness?witness:({timelineErrorMs:(ctx.watchFusionYouTubeTarget()-ctx.ytPlayer.position)*1000,timelineObservedAtMs:ctx.clock()});
    ctx.watchFusionRoomSyncLog={note:(kind,detail)=>events.push({kind,...detail})};
    p.setPlaybackRate=r=>{p.calls.push(['rate',r]);if(r!==1){starts++;witness=ctx.watchFusionViewerArbiter.snapshot();}p.rate=r;};
    if(mode==='jump'||mode==='ignored')ctx.tick=at=>{p.position=30-offset+at/1000;};
    if(mode==='jump')p.getCurrentTime=()=>p.position+(p.rate!==1?.073:0);
    vm.runInContext(clientSource('zero-converge'),ctx);
    return {ctx,p,events,starts:()=>starts,error:()=>Math.abs(ctx.watchFusionYouTubeTarget()-p.position)*1000,display:(on,type='fullscreenchange')=>{ctx.document.fullscreenElement=on?{}:null;for(const fn of listeners[type]||[])fn({type});}};
  };
  await check('WF06JH-01:precise 26ms host residual is trimmed without inventing actuator motion',()=>{
    for(const offset of [.026,.037]){const h=episode(offset);h.ctx.advance(18000);assert.ok(h.error()<=16,`residual ${h.error()}`);assert.equal(h.p.rate,1);
    assert.ok(h.events.some(e=>e.kind==='zero-actuator-verified'&&e.reason==='verified'));assert.ok(h.p.calls.every(([k])=>k==='rate'));}
  });
  await check('WF06JH-02:fullscreen interrupts an active trim and preserves spent budget',()=>{
    const h=episode(.018);h.ctx.advance(2250);assert.equal(h.p.rate,1.25);h.display(true);h.display(true,'webkitfullscreenchange');
    assert.equal(h.p.rate,1);assert.equal(h.ctx.WatchFusionZeroConverge.diagnostics().actuator.verificationReason,'display-transition');
    h.ctx.advance(8000);assert.equal(h.starts(),1);assert.ok(!h.events.some(e=>e.kind==='zero-actuator-verified'&&e.reason==='verified'));
    assert.equal(h.events.filter(e=>e.reason==='fullscreen-enter').length,1);h.display(false);assert.ok(h.events.some(e=>e.reason==='fullscreen-exit'));
  });
  await check('WF06JH-03:repeated verified micro locks do not exhaust after three lifetime rearms',()=>{
    const h=episode(.018);for(let i=0;i<6;i++){h.p.position=h.ctx.watchFusionYouTubeTarget()-.018;h.ctx.advance(24000);assert.ok(h.error()<=10,`episode ${i} residual ${h.error()}`);assert.equal(h.p.rate,1);}
    assert.equal(h.starts(),6);assert.equal(h.events.filter(e=>e.kind==='zero-actuator-verified'&&e.reason==='verified').length,6);
  });
  await check('WF06JH-04:precision step rejects a 73ms cached jump and respects clock vetoes',()=>{
    for(const mode of ['thin','disputed','jump','ignored']){const h=episode(.026,mode);h.ctx.advance(150000);assert.equal(h.p.rate,1);assert.ok(!h.events.some(e=>e.kind==='zero-actuator-verified'&&e.reason==='verified'),mode);assert.ok(h.starts()<=6,mode);if(mode==='thin'||mode==='disputed')assert.equal(h.starts(),0,mode);else {assert.ok(h.starts()>0,mode);if(mode==='jump')assert.ok(h.events.some(e=>e.reason==='implausible-phase-sample'),mode);}}
  });
  await check('WF06JH-05:same-segment viewer player replacement discards old capability evidence',()=>{
    const h=episode(.079,'ignored',false);h.ctx.advance(9000);assert.equal(h.starts(),1);
    const newPlayer=fakePlayer(h.ctx,{position:h.ctx.watchFusionYouTubeTarget()-.079});newPlayer.last=h.ctx.clock();h.ctx.ytPlayer=newPlayer;
    h.ctx.advance(250);assert.equal(h.ctx.WatchFusionZeroConverge.diagnostics().capabilities.length,0);
    h.ctx.advance(9000);assert.ok(Math.abs(h.ctx.watchFusionYouTubeTarget()-newPlayer.position)*1000<50);assert.equal(newPlayer.rate,1);assert.equal(h.p.rate,1);
  });
  await check('WF06JH-06:large-room trace retains bounded history across 40 tracks and member churn',()=>{
    const h=loadRoomLog(),c=h.ctx;c.state.hostId='tv';c.state.playoutSegment=4;c.state.playback={position:1,projectedAt:1000,rate:1,paused:false};c.state.source={videoId:'song0'};let rosterScans=0;
    c.WatchFusionPrecisionPolicy={comparisonPosition:(p,at)=>p.positionMs+(at-p.sampledAt)*p.rate};
    for(let i=0;i<1300;i++){h.advance(5000);c.state.source.videoId='song'+Math.floor(i/32);const now=c.estimatedServerNow();
      c.state.members=Array.from({length:16},(_,j)=>({id:j===0?'tv':j===15?'churn-'+i:'p'+j,name:'Device '+j}));
      c.state.members.find=function(...args){rosterScans++;return Array.prototype.find.apply(this,args);};
      const peers=c.state.members.map((m,j)=>({member:m.id,playoutSegment:4,ready:true,playing:true,buffering:false,sampledAt:now,positionMs:now+j,roomPositionMs:now,targetPositionMs:now,rate:1,startupPhase:'fine-locked',audible:true,sensor:{clockState:'bounded',clockBoundMs:5,timelineState:'advancing',audibleOutput:'player'}}));
      h.log.observe(peers,{reference:'room-clock',source:'live',segment:4},{members:16,reporting:16});h.log.note('runtime-resume',{reason:'fullscreen-enter'});
    }
    for(let i=0;i<600;i++)h.log.note('runtime-resume',{reason:'fullscreen-exit'});
    const r=JSON.parse(h.log.export());assert.equal(r.snapshots.length,1200);assert.equal(r.events.length,1800);assert.equal(r.trackSummaries.length,32);
    assert.equal(r.retention.droppedSnapshots,100);assert.ok(r.retention.droppedEvents>=100);assert.equal(r.snapshots.at(-1).timelinePlayerCount,16);assert.equal(r.snapshots.at(-1).timelineSpreadMs,15);assert.equal(rosterScans,0);
  });
  await check('WF06JH-07:duplicate display names do not invent repeated peer-state transitions',()=>{
    const h=loadRoomLog(),c=h.ctx;c.state.hostId='tv';c.state.playoutSegment=4;c.state.playback={position:1,projectedAt:1000,rate:1,paused:false};c.state.source={videoId:'song'};c.state.members=[{id:'tv',name:'TV'},{id:'phone',name:'TV'}];
    c.WatchFusionPrecisionPolicy={comparisonPosition:p=>p.positionMs};
    const sample=(changed=false)=>{const now=c.estimatedServerNow(),peers=c.state.members.map((m,i)=>({member:m.id,playoutSegment:4,ready:true,playing:true,buffering:false,sampledAt:now,positionMs:now+i,roomPositionMs:now,targetPositionMs:now,rate:1,startupPhase:i&&!changed?'decoder-confirmed':'fine-locked',audible:true,sensor:{clockState:'bounded',clockBoundMs:5,timelineState:'advancing',audibleOutput:'player'}}));h.log.observe(peers,{reference:'room-clock',source:'live',segment:4},{members:2,reporting:2});};
    sample();h.advance(500);sample();assert.equal(JSON.parse(h.log.export()).snapshots.length,1);h.advance(500);sample(true);assert.equal(JSON.parse(h.log.export()).snapshots.length,2);
  });
  await check('WF06JH-08:40 new video scopes each qualify independently without inherited correction state',()=>{
    const h=episode(.018);for(let i=0;i<40;i++){const video='video'+i;h.ctx.state.source.videoId=h.p.videoId=video;h.ctx.state.playoutSegment++;h.p.position=h.ctx.watchFusionYouTubeTarget()-.018;h.ctx.advance(9000);assert.ok(h.error()<=10,`video ${i}`);assert.equal(h.p.rate,1);assert.equal(h.ctx.WatchFusionZeroConverge.diagnostics().pulses,1);}
    assert.equal(h.starts(),40);assert.ok(h.p.calls.every(([k])=>k==='rate'));
  });
  await check('WF06JH-09:measurement retry budget renews only after verified improvement',()=>{
    const h=episode(.079,'clean',false),original=h.p.setPlaybackRate;let startsAt=0;
    h.p.setPlaybackRate=r=>{if(r===1&&h.p.rate!==1&&h.starts()-startsAt<=3)h.p.position=h.ctx.watchFusionYouTubeTarget()-.079;original(r);};
    for(let i=0;i<2;i++){startsAt=h.starts();h.p.position=h.ctx.watchFusionYouTubeTarget()-.079;h.ctx.advance(125000);assert.ok(h.error()<=50,`episode ${i} residual ${h.error()}`);assert.ok(h.starts()-startsAt>=4&&h.starts()-startsAt<=6);assert.equal(h.p.rate,1);}
    assert.equal(h.events.filter(e=>e.reason==='fresh-stable-evidence').length,2);
  });
}

// Clock intersection uses the actual core block, not a simulated replacement estimator.
async function run06jiChecks(check){
  function clockFixture(){
    const c=world({roomId:'A',session:{memberId:'m'},transportBaseUrl:''}),core=clientSource('core');
    vm.runInContext(core.slice(core.indexOf('let serverClockOffsetMs'),core.indexOf('const isTryCloudflare'))+
      core.slice(core.indexOf('function medianNumber'),core.indexOf('function playbackAuthorityKey')),c);
    const api=c.watchPartyClock;
    const sample=(lo,hi)=>{c.advance(1000);const t3=c.Date.now(),t0=t3-(hi-lo);api.update(t3+lo,t0,t3,t3+lo);};
    return {c,api,sample};
  }
  await check('WF06JI-01:asymmetric exchanges intersect without claiming RTT itself improved',()=>{
    const {api,sample}=clockFixture();sample(80,120);sample(50,102);sample(98,158);
    const b=api.offsetBound();assert.equal(b.intervalCoherent,true);assert.equal(b.samples,3);assert.ok(b.boundMs<5);
    assert.ok(Math.abs(api.offsetMs()-100)<1);assert.equal(api.rttMs(),40);assert.equal(api.witnessReady(),true);assert.ok(api.fineAllowanceMs()<=6);
    const c=world();vm.runInContext(clientSource('sensor-provenance'),c);
    assert.equal(c.WatchFusionSensorProvenance.clockBound(b).clockState,'bounded');
  });
  await check('WF06JI-02:unchanging path asymmetry remains uncertain',()=>{
    const {api,sample}=clockFixture();for(let i=0;i<8;i++)sample(80,126);
    const b=api.offsetBound();assert.ok(b.boundMs>=23);assert.ok(b.boundMs>=Math.abs(api.offsetMs()-80));assert.equal(api.rttMs(),46);assert.ok(api.fineAllowanceMs()>=23);
  });
  await check('WF06JI-03:contradictory intervals never certify precision',()=>{
    const {api,sample}=clockFixture();sample(80,100);sample(81,101);sample(140,160);
    const b=api.offsetBound();assert.equal(b.intervalCoherent,false);assert.equal(api.witnessReady(),false);assert.equal(api.precise(),false);assert.equal(api.fineAllowanceMs(),null);
    const c=world();vm.runInContext(clientSource('sensor-provenance'),c);assert.equal(c.WatchFusionSensorProvenance.clockBound(b).clockState,'unstable');
  });
  await check('WF06JI-04:duplicate stale and cross-room clock evidence cannot qualify a new scope',()=>{
    const {c,api,sample}=clockFixture();sample(80,100);const t=c.Date.now();for(let i=0;i<5;i++)api.update(t+80,t-20,t,t+80);
    assert.equal(api.sampleCount(),1);sample(82,102);sample(85,105);assert.equal(api.witnessReady(),true);
    c.advance(16000);assert.equal(api.witnessReady(),false);assert.equal(api.fineAllowanceMs(),null);c.roomId='B';assert.equal(api.offsetBound(),null);assert.equal(api.serverAt(c.Date.now()),null);
    sample(400,420);assert.equal(api.sampleCount(),1);assert.equal(api.witnessReady(),false);
  });
  await check('WF06JI-10:wall clock step revokes precision but preserves coarse monotonic playback time',()=>{
    const {c,api,sample}=clockFixture();sample(80,120);sample(50,102);sample(98,158);const before=api.now();
    const previousDate=c.Date.now;c.Date.now=()=>previousDate()+20;
    assert.equal(api.serverAt(c.Date.now()),null);assert.equal(api.offsetBound(),null);assert.equal(api.precise(),false);assert.equal(api.fineAllowanceMs(),null);
    sample(60,100);assert.ok(Math.abs(api.now()-before-1000)<.001);assert.equal(api.witnessReady(),false);
    sample(30,82);sample(78,138);sample(60,100);assert.equal(api.witnessReady(),true);assert.ok(Math.abs(api.offsetMs()-80)<2);
  });
  const viewer=(offset,mode='good')=>{
    const c=world(),p=fakePlayer(c,{position:30-offset}),events=[];let witness=null, bound=3, trusted=true;
    const sourceBound=mode==='tight'?2:4;if(mode==='tight')bound=1;
    roomGlobals(c,p,{targetOffsetSec:0,host:false,uncertaintyMs:4});
    c.watchFusionPlayout.status=()=>({source:'live',reference:'linked-tab',uncertaintyMs:sourceBound,sourcePhaseMs:0,anchorPositionMs:30000,anchorAt:1.7e12,rate:1,phaseMs:0});
    c.watchFusionPlayout.hasSourceReference=()=>trusted;
    c.watchPartyClock={precise:()=>true,rttMs:()=>30,witnessReady:()=>trusted,offsetBound:()=>({intervalCoherent:true,precise:true,samples:5,boundMs:bound,ageMs:30})};
    if(mode==='legacy')c.watchPartyClock.offsetBound=()=>({boundMs:15,spreadMs:2,ageMs:50,samples:4,precise:true});else c.watchPartyClock.fineAllowanceMs=()=>trusted?Math.ceil(bound+30*5e-4+1):null;
    c.watchFusionViewerArbiter.snapshot=()=>p.rate!==1&&witness?witness:{timelineErrorMs:(c.watchFusionYouTubeTarget()-p.position)*1000,timelineObservedAtMs:c.clock()};
    c.watchFusionRoomSyncLog={note:(kind,detail)=>events.push({kind,...detail})};
    p.setPlaybackRate=r=>{p.calls.push(['rate',r]);if(r!==1)witness=c.watchFusionViewerArbiter.snapshot();p.rate=r;};
    if(mode==='ignored')c.tick=at=>{p.position=30-offset+at/1000;};
    if(mode==='wide')bound=28;
    vm.runInContext(clientSource('zero-converge'),c);
    return {c,p,events,widen:()=>{bound=28;},veto:()=>{trusted=false;},error:()=>Math.abs(c.watchFusionYouTubeTarget()-p.position)*1000};
  };
  await check('WF06JI-05:qualified 30ms viewer plateau is reduced in either direction',()=>{
    for(const e of [.030,-.030]){const x=viewer(e);x.c.advance(18000);assert.ok(x.error()<=18,`residual ${x.error()}`);assert.equal(x.p.rate,1);
      assert.ok(x.events.some(v=>v.reason==='viewer-precision-step-complete'));assert.ok(x.events.some(v=>v.kind==='zero-actuator-verified'&&v.reason==='verified'));assert.ok(x.p.calls.every(([k])=>k==='rate'));}
  });
  await check('WF06JI-09:stronger evidence permits two measured steps into the near-zero band',()=>{
    const x=viewer(.030,'tight');x.c.advance(18000);assert.ok(x.error()<=6,`residual ${x.error()}`);assert.equal(x.p.rate,1);
    assert.equal(x.events.filter(v=>v.kind==='zero-actuator-verified'&&v.reason==='verified').length,2);
  });
  await check('WF06JI-06:uncertainty larger than correction margin does not authorize the new precision lane',()=>{
    const x=viewer(.030,'wide'),legacy=viewer(.030,'legacy');x.c.advance(20000);legacy.c.advance(20000);
    assert.deepEqual(x.p.calls,legacy.p.calls);assert.ok(!x.events.some(v=>v.reason==='viewer-precision-step-complete'));
    assert.ok(Math.abs(x.error()-legacy.error())<.001);
  });
  await check('WF06JI-07:viewer precision trim cannot credit ignored rate or repeatedly exhaust playback',()=>{
    const x=viewer(.030,'ignored');x.c.advance(180000);assert.equal(x.p.rate,1);assert.ok(x.p.calls.length>0&&x.p.calls.length<=6);
    assert.ok(!x.events.some(v=>v.kind==='zero-actuator-verified'&&v.reason==='verified'));
  });
  await check('WF06JI-08:reference loss during small viewer pulse releases rate without proof',()=>{
    const x=viewer(.030);x.c.advance(2250);assert.equal(x.p.rate,1.25);x.veto();x.c.advance(50);assert.equal(x.p.rate,1);
    x.c.advance(9000);assert.ok(!x.events.some(v=>v.kind==='zero-actuator-verified'&&v.reason==='verified'));
  });
  await check('WF06JIA-01:legacy clock interface retains reverse correction and does not require precision authority',()=>{
    const x=viewer(-.038,'legacy');x.c.advance(20000);assert.ok(x.error()<=25,`reverse residual ${x.error()}`);
    assert.ok(x.p.calls.some(([kind,rate])=>kind==='rate'&&rate===.75));assert.equal(x.p.rate,1);
    assert.ok(x.p.calls.every(([kind])=>kind==='rate'));assert.ok(!x.events.some(v=>v.reason==='viewer-precision-step-complete'));
  });
  await check('WF06JIA-02:clock interval widening during a small precision pulse releases without credit',()=>{
    const x=viewer(.030);x.c.advance(2250);assert.equal(x.p.rate,1.25);x.widen();x.c.advance(50);assert.equal(x.p.rate,1);
    assert.ok(x.events.some(v=>v.reason==='micro-reference-or-timer-unverified'));
    assert.ok(!x.events.some(v=>v.kind==='zero-actuator-verified'&&v.reason==='verified'));
  });
  await check('WF06JIB-01:clock rejects invalid receive timestamps and accepts the same valid coarse median fixture',()=>{
    const {c,api}=clockFixture();api.update(2050,1000,1100);const now=c.Date.now();api.update(now,now-10,now+10);
    assert.equal(api.sampleCount(),0);assert.equal(api.rttMs(),null);assert.equal(api.fineAllowanceMs(),null);
    const anchor=now-4010;api.update(anchor+2050,anchor+1000,anchor+1100);api.update(anchor+2015,anchor+2000,anchor+2010);
    api.update(anchor+3018,anchor+3000,anchor+3012);api.update(anchor+4017,anchor+4000,anchor+4010);
    assert.ok(api.sampleCount()>=4);assert.ok(api.rttMs()<=12);assert.ok(Math.abs(api.offsetMs()-12)<5);assert.equal(api.fineAllowanceMs(),null);
  });
  await check('WF06JIB-02:completed 20ms coarse exchange retains latency without precision authority',()=>{
    const {c,api}=clockFixture();const midpoint=c.Date.now()-10;api.update(midpoint,midpoint-10,midpoint+10);
    assert.equal(api.rttMs(),20);assert.ok(Math.abs(api.offsetMs())<=1);assert.equal(api.fineAllowanceMs(),null);
  });
}

// Exercise the production exchange/connection functions with a virtual clock, not a replacement controller.
async function run06jicChecks(check){
  const flush=async()=>{for(let i=0;i<24;i++)await Promise.resolve();};
  const ok=data=>({ok:true,status:200,json:async()=>data}), bad=(status,error)=>({ok:false,status,json:async()=>({error})});
  const hang=signal=>new Promise((resolve,reject)=>signal?.addEventListener('abort',()=>reject(new Error('aborted')),{once:true}));
  function reportLab(){const calls=[],updates=[],leases=[],c=world({AbortController,key:'room-key',outputSession:'out-1',roomId:'room',session:{memberId:'tv'},state:{presentationEpoch:1,playoutSegment:1,playback:{paused:false,ended:false}},panel:{open:false},requestPending:false,clockProbeNext:false,statusMessage:'',isHost:()=>false,identity:()=>c.key,apiUrl:x=>x,updatePanel(){},trackVideoFrames(){},timing:()=>({rttMs:40}),watchPartyClock:{precise:()=>true,update:(...a)=>updates.push(a)},watchFusionRoomSyncLog:{wantsSample:()=>false}});
    const src=clientSource('presentation-sync');vm.runInContext(src.slice(src.indexOf('  async function exchange('),src.indexOf('  function adjustment('))+src.slice(src.indexOf('  async function report('),src.indexOf('  function chooseTiming(')),c);
    const reply=()=>ok({serverTime:c.Date.now(),serverReceivedAt:c.Date.now(),coordination:{segment:c.state.playoutSegment}});let respond=()=>reply();c.fetch=async(url,init)=>{calls.push(JSON.parse(init.body));return respond(init.signal);};return {c,calls,updates,leases,reply,respond:fn=>{respond=fn;},report:()=>c.report(value=>leases.push(value),'room-key')};}
  await check('WF06JIC-01:stalled ordinary timing exchange frees its single flight by the next normal tick',async()=>{const x=reportLab();x.respond(hang);const first=x.report();x.c.advance(700);await x.report();assert.equal(x.calls.length,1);x.c.advance(400);await flush();assert.equal(x.c.requestPending,false);await first;x.respond(x.reply);x.c.advance(300);await x.report();assert.equal(x.calls.length,2);assert.equal(x.updates.length,1);assert.equal(x.leases.length,1);});
  await check('WF06JIC-02:clock receive timestamp excludes delayed JSON parsing',async()=>{const x=reportLab(),at=x.c.Date.now();let finish;x.respond(()=>({ok:true,status:200,json:()=>new Promise(r=>{finish=r;})}));const p=x.report();await flush();x.c.advance(250);finish({serverTime:at,serverReceivedAt:at,coordination:{segment:1}});await p;assert.equal(x.updates[0][2],at);assert.equal(x.leases.length,1);});
  await check('WF06JIC-03:late replies cannot renew another playback segment or output session',async()=>{for(const change of [c=>c.state.playoutSegment++,c=>{c.outputSession='new-output';}]){const x=reportLab();let finish;x.respond(()=>new Promise(r=>{finish=r;}));const p=x.report();change(x.c);finish(x.reply());await p;assert.equal(x.updates.length,0);assert.equal(x.leases.length,0);x.respond(x.reply);await x.report();assert.equal(x.leases.length,1);}});
  await check('WF06JIC-04:rejected report gets one clock-only exchange before normal publication resumes',async()=>{const x=reportLab();x.respond(()=>bad(400,'Stale or invalid playback timing.'));await x.report();x.respond(x.reply);await x.report();await x.report();assert.ok(x.calls[0].report);assert.equal(x.calls[1].report,undefined);assert.ok(x.calls[2].report);assert.equal(x.updates.length,2);});
  function connectionLab(){const calls=[],updates=[],syncs=[],c=world({AbortController,roomId:'room',session:{memberId:'tv'},state:{revision:1,source:{}},roomCode:'111',joinCode:'111',accountId:'account',remotePollTimer:null,remotePollBusy:false,eventSource:null,currentName:()=> 'TV',apiUrl:x=>x,saveRoomSession(){},setStatus(){},render(){},updateServerClock:(...a)=>updates.push(a),playbackAuthorityKey:()=>'',syncPlaybackForAuthorityChange:()=>syncs.push('state'),syncPlayer:()=>syncs.push('resume'),leaveRoom(){throw Error('unexpected leave');}});
    vm.runInContext(clientSource('room-connection'),c);c.connectEvents=()=>{};c.hydrateRoomUi=()=>{};let respond=()=>ok({serverTime:c.Date.now(),serverReceivedAt:c.Date.now(),state:{revision:2,source:{},serverTime:c.Date.now()}});c.fetch=async(url,init)=>{calls.push(url);return respond(url,init.signal);};return {c,calls,updates,syncs,respond:fn=>{respond=fn;}};}
  await check('WF06JIC-05:stalled state response body releases polling and later revision is accepted',async()=>{const x=connectionLab();x.respond((url,signal)=>x.calls.length===1?{ok:true,status:200,json:()=>hang(signal)}:ok({state:{revision:2,source:{},serverTime:x.c.Date.now()}}));x.c.startStatePolling();await flush();x.c.advance(3500);await flush();assert.equal(x.c.remotePollBusy,false);assert.equal(x.calls.length,1);x.c.advance(500);await flush();assert.equal(x.calls.length,2);assert.equal(x.c.state.revision,2);assert.equal(x.syncs.length,1);});
  await check('WF06JIC-06:heartbeat single flight survives timeout and ignores departed member response',async()=>{const x=connectionLab();x.respond((u,s)=>hang(s));x.c.pingServerClock();x.c.pingServerClock();assert.equal(x.calls.length,1);x.c.advance(3500);await flush();assert.equal(x.syncs.length,0);let finish;x.respond(()=>new Promise(r=>{finish=r;}));const p=x.c.pingServerClock();x.c.session={memberId:'new'};finish(ok({serverTime:x.c.Date.now(),serverReceivedAt:x.c.Date.now()}));await p;assert.equal(x.updates.length,0);assert.equal(x.calls.length,2);});
  await check('WF06JIC-07:only confirmed membership rejection uses existing single rejoin and polling owns its own recovery',async()=>{const x=connectionLab();x.respond(()=>bad(500,'temporary'));await x.c.pingServerClock();assert.equal(x.calls.length,1);x.respond(u=>u.endsWith('/ping')?bad(401,'member not joined'):ok({session:{memberId:'tv'},state:{revision:2,source:{},serverTime:x.c.Date.now()}}));await x.c.pingServerClock(true);await flush();assert.equal(x.calls.filter(u=>u.endsWith('/join')).length,1);assert.ok(x.syncs.includes('resume'));await x.c.pingServerClock(true);await flush();assert.equal(x.calls.filter(u=>u.endsWith('/join')).length,1);x.c.advance(30000);x.c.remotePollTimer=99;await x.c.pingServerClock(true);await flush();assert.equal(x.calls.filter(u=>u.endsWith('/join')).length,1);x.c.remotePollTimer=null;await x.c.pingServerClock(true);await flush();assert.equal(x.calls.filter(u=>u.endsWith('/join')).length,2);});
  function socketLab(){const sockets=[],statuses=[],syncs=[];let fallback=0;class Socket{static OPEN=1;constructor(){this.readyState=0;this.sent=[];sockets.push(this);}send(x){this.sent.push(x);}close(){this.readyState=3;this.onclose?.();}open(){this.readyState=1;this.onopen?.();}message(state){this.onmessage?.({data:JSON.stringify({type:'state',state})});}}
    const c=world({WebSocket:Socket,URL,transportBaseUrl:'',location:{origin:'http://localhost'},roomId:'room',session:{memberId:'tv'},state:{revision:1},isTryCloudflare:false,setStatus:s=>statuses.push(s),applyIncomingRoomState:s=>{if(s.revision<c.state.revision)return false;c.state=s;return true;},playbackAuthorityKey:()=>'',render(){},syncPlaybackForAuthorityChange:()=>syncs.push('state')});vm.runInContext(clientSource('realtime'),c);return {c,sockets,syncs,start:()=>c.watchPartyRealtime.start(()=>fallback++),fallback:()=>fallback};}
  await check('WF06JIC-08:unjoined websocket falls back once and old callbacks cannot mutate a new connection',()=>{const x=socketLab();x.start();const old=x.sockets[0];old.open();x.c.advance(4000);assert.equal(x.fallback(),1);x.start();const next=x.sockets[1];next.open();old.message({revision:99});old.onopen();assert.equal(x.c.state.revision,1);assert.equal(old.sent.length,1);next.message({revision:2});assert.equal(x.c.watchPartyRealtime.connected(),true);x.c.advance(9000);assert.equal(x.fallback(),1);assert.equal(x.syncs.length,1);});
  await check('WF06JIC-09:opening without accepted room state cannot reset bounded websocket retry budget',()=>{const x=socketLab();x.start();x.sockets[0].open();x.sockets[0].close();x.c.advance(500);x.sockets[1].open();x.sockets[1].close();x.c.advance(5000);assert.equal(x.fallback(),1);assert.equal(x.sockets.length,2);});
}

// 06jid: activation and status evidence are separate from playback authority.
const loadJidServer=()=>import(new URL('../../../src/server/presentation-routes.js',import.meta.url));
const readJidIndex=()=>fs.readFileSync(new URL('../../../public/index.html',import.meta.url),'utf8');
async function run06jidChecks(check){
  const flush=async()=>{for(let i=0;i<24;i++)await Promise.resolve();};
  function noticeLab(delivered=true){const label={textContent:''},calls=[],link={id:'a'},c=world({link,peer:{},transportNotice:null,pendingControls:new Map(),lastMetadata:{pageUrl:'media-a'},canControl:()=>true,roomProof:()=>null,pinnedVolume:()=>null,$:()=>label,status:s=>{label.textContent=s;},renderControls(){},deliver:(...a)=>{calls.push(a[0]);return delivered;}});
    const src=clientSource('linked-tab'),a=src.indexOf('  function noticeLabel(n)'),b=src.indexOf('  function queueVolume(',a);assert.ok(a>=0&&b>a);vm.runInContext(src.slice(a,b),c);return {c,label,calls,sample:(patch={})=>({pageUrl:'media-a',sampledAt:c.Date.now(),paused:false,ended:false,buffering:false,...patch})};}
  await check('WF06JID-01:fresh source state clears a transport notice even after pending control expiry',()=>{const x=noticeLab();x.c.control('play',30);assert.match(x.label.textContent,/Waiting for linked source play/);x.c.advance(3000);x.c.pendingControls.clear();x.label.textContent='Source play unconfirmed · use Reconnect.';x.c.confirmTransportNotice(x.sample(),x.c.Date.now());assert.equal(x.label.textContent,'Linked source playing · confirmed');assert.deepEqual(x.calls,['play']);x.c.control('pause',33);x.c.advance(30);x.c.confirmTransportNotice(x.sample({paused:true}),x.c.Date.now());assert.equal(x.label.textContent,'Linked source paused · confirmed');assert.deepEqual(x.calls,['play','pause']);});
  await check('WF06JID-02:queued status and stale wrong-source or warning evidence remain truthful',()=>{const x=noticeLab(false);x.c.control('play',30);const queued=x.label.textContent;assert.match(queued,/queued, not yet delivered/);x.c.advance(2000);for(const patch of [{sampledAt:x.c.Date.now()-2000},{pageUrl:'media-b'},{paused:true},{ended:true},{buffering:true},{sampledAt:x.c.Date.now()+1}]){x.c.confirmTransportNotice(x.sample(patch),x.c.Date.now());assert.equal(x.label.textContent,queued);}x.label.textContent='Linked tab is still playing sound';x.c.confirmTransportNotice(x.sample(),x.c.Date.now());assert.equal(x.label.textContent,'Linked tab is still playing sound');assert.deepEqual(x.calls,['play']);});
  await check('WF06JID-03:network discovery single flight times out and recovers without applying stale replies',async()=>{let calls=0,finish;const node={textContent:''},c=world({AbortController,apiUrl:x=>x,location:{hostname:'192.168.1.2',origin:'http://192.168.1.2'},isTryCloudflare:false,eveosShareMode:'lan',eveosShareBaseUrl:null,runtimeExposureMode:null,runtimeShareBaseUrl:null,lanBaseUrl:null,serverLanMode:false,lanNetworkInfo:null,transportBaseUrl:'',setStatus(){},updateLanCopyVisibility(){},$:()=>node});const src=clientSource('core'),a=src.indexOf('let networkInfoPending=null;'),b=src.indexOf('function shareRoomToken(',a);assert.ok(a>=0&&b>a);const conn=clientSource('room-connection');vm.runInContext(conn.slice(conn.indexOf('async function roomRequest('),conn.indexOf('function startStatePolling('))+src.slice(a,b),c);c.fetch=async(u,init)=>{calls++;return {ok:true,json:()=>new Promise((r,j)=>init.signal.addEventListener('abort',()=>j(Error('aborted')),{once:true}))};};const p=c.loadNetworkInfo();assert.equal(c.loadNetworkInfo(),p);await flush();c.advance(2500);assert.equal(await p,false);assert.equal(calls,1);assert.equal(c.lanNetworkInfo,null);c.fetch=async()=>{calls++;return {ok:true,json:()=>new Promise(r=>{finish=r;})};};const old=c.loadNetworkInfo();await flush();c.advance(2500);finish({requestIsVirtual:true,transportBridge:'stale'});await old;assert.equal(c.transportBaseUrl,'');c.fetch=async()=>{calls++;return {ok:true,json:async()=>({exposureMode:'lan',preferredLanHost:'http://192.168.1.2'})};};assert.equal(await c.loadNetworkInfo(),true);assert.equal(calls,3);assert.equal(c.runtimeExposureMode,'lan');assert.ok(c.lanNetworkInfo);});
  await check('WF06JID-04:initial play and resume acquire promptly while live seeks invalidate leases without immediate exchanges',async()=>{let calls=0,reply,hold=false;const health={textContent:''},c=world({$:()=>health,roomId:'r',session:{memberId:'v'},state:{presentationEpoch:1,playoutSegment:1,source:{videoId:'a'},playback:{paused:false,ended:false,position:30,rate:1}},isHost:()=>false,watchFusionPresentation:{open:()=>false,exchange:async(cb,key)=>{calls++;const value={segment:c.state.playoutSegment,reference:'room-clock',source:'none'};const send=()=>cb(value,key,c.clock());if(hold){reply=send;return;}send();}}});vm.runInContext(clientSource('room-playout'),c);c.watchFusionPlayout.render();c.watchFusionPlayout.render();c.advance(0);await flush();assert.equal(calls,1);assert.equal(c.watchFusionPlayout.status().segment,1);c.advance(700);await flush();assert.equal(calls,2);c.state.playoutSegment++;c.watchFusionPlayout.render();assert.equal(c.watchFusionPlayout.status(),null);c.advance(0);await flush();assert.equal(calls,2,'live seek must not schedule an immediate exchange');assert.equal(c.watchFusionPlayout.status(),null);c.advance(700);await flush();assert.equal(calls,3);assert.equal(c.watchFusionPlayout.status().segment,2);hold=true;c.advance(700);await flush();assert.equal(calls,4);c.state.playoutSegment++;c.watchFusionPlayout.render();reply();c.advance(0);await flush();assert.equal(calls,4);assert.equal(c.watchFusionPlayout.status(),null,'late prior segment reply must not restore authority');hold=false;c.state.playback.paused=true;c.watchFusionPlayout.render();c.state.playoutSegment++;c.state.playback.paused=false;c.watchFusionPlayout.render();c.advance(0);await flush();assert.equal(calls,5);c.state.playback.paused=true;c.watchFusionPlayout.render();c.state.playback.paused=false;c.state.playoutSegment++;c.watchFusionPlayout.render();c.document.hidden=true;c.advance(0);await flush();assert.equal(calls,5);c.document.hidden=false;c.state.playback.paused=true;c.watchFusionPlayout.render();c.state.playback.paused=false;c.state.playoutSegment++;c.watchFusionPlayout.render();c.session=null;c.watchFusionPlayout.render();c.advance(0);await flush();assert.equal(calls,5);c.session={memberId:'new'};c.watchFusionPlayout.render();c.advance(0);await flush();assert.equal(calls,6);});
  await check('WF06JID-05:server roundtrip exposes only the fixed build marker and retains legacy reports',async()=>{const {handlePresentation,presentationScope}=await loadJidServer();const at=Date.now(),members=new Map(['h','v','legacy','invalid'].map(id=>[id,{id,publicId:id,lastSeen:at}])),room={source:{videoId:'a'},hostId:'h',members,playback:{paused:false,ended:false,rate:1,position:30,updatedAt:at-10}};const scope=presentationScope(room),segment=scope.playout.transport(room.playback);async function send(id,clientBuild){const report={mode:'youtube',sampledAt:at,outputSession:'output-123',rate:1,positionMs:30000,roomPositionMs:30000,ready:true,playing:true,buffering:false,rttMs:40,clientBuild};const body={epoch:scope.epoch,segment,diagnostics:true,report};const req={method:'POST',async *[Symbol.asyncIterator](){yield Buffer.from(JSON.stringify(body));}};let code,data;const res={writeHead(c){code=c;},end(s){data=JSON.parse(s);}};await handlePresentation(req,res,room,members.get(id),at);assert.equal(code,200);return data;};await send('h','wf-06jid');await send('v','wf-06jid');await send('legacy',undefined);const data=await send('invalid','secret-value');assert.equal(data.serverBuild,'wf-06jid');assert.equal(data.peers.length,4);assert.equal(data.peers.find(p=>p.member==='h').clientBuild,'wf-06jid');assert.equal(data.peers.find(p=>p.member==='v').clientBuild,'wf-06jid');assert.equal(data.peers.find(p=>p.member==='legacy').clientBuild,undefined);assert.equal(data.peers.find(p=>p.member==='invalid').clientBuild,undefined);assert.ok(!JSON.stringify(data).includes('secret-value'));});
  await check('WF06JID-06:export distinguishes local server and per-device builds without arbitrary text',()=>{const {ctx,log}=loadRoomLog();ctx.watchFusionPresentation={build:'wf-06jid',serverBuild:()=>null};const peer={member:'tv',positionMs:5000,roomPositionMs:5000,clientBuild:'wf-06jid'};log.observe([peer,{...peer,member:'other',clientBuild:'private-value'}],{reference:'room-clock',source:'live'});let data=JSON.parse(log.export());assert.equal(data.clientBuild,'wf-06jid');assert.equal(data.serverBuild,null);assert.equal(data.snapshots.at(-1).peers[0].clientBuild,'wf-06jid');assert.equal(data.snapshots.at(-1).peers[1].clientBuild,null);assert.ok(!JSON.stringify(data).includes('private-value'));ctx.watchFusionPresentation.serverBuild=()=> 'wf-06jid';data=JSON.parse(log.export());assert.equal(data.serverBuild,'wf-06jid');});
  await check('WF06JID-07:only a current completed timing exchange confirms the server build',async()=>{let response,finish;const c=world({AbortController,key:'room-key',outputSession:'out-1',roomId:'r',session:{memberId:'v'},state:{presentationEpoch:1,playoutSegment:1,playback:{paused:false,ended:false}},panel:{open:false},requestPending:false,clockProbeNext:false,observedServerBuild:null,statusMessage:'',isHost:()=>false,identity:()=>c.key,apiUrl:x=>x,updatePanel(){},trackVideoFrames(){},timing:()=>({rttMs:40}),watchPartyClock:{precise:()=>true,update(){}},watchFusionRoomSyncLog:{wantsSample:()=>false}});const src=clientSource('presentation-sync');vm.runInContext(src.slice(src.indexOf('  async function exchange('),src.indexOf('  function adjustment('))+src.slice(src.indexOf('  async function report('),src.indexOf('  function chooseTiming(')),c);const reply=build=>({ok:true,json:async()=>({serverTime:c.Date.now(),serverReceivedAt:c.Date.now(),serverBuild:build})});c.fetch=async()=>reply('wf-06jid');await c.report(()=>{},'room-key');assert.equal(c.observedServerBuild,'wf-06jid');c.fetch=async()=>reply(undefined);await c.report(()=>{},'room-key');assert.equal(c.observedServerBuild,null);c.fetch=()=>new Promise(r=>{finish=r;});const p=c.report(()=>{},'room-key');c.state.playoutSegment++;finish(reply('wf-06jid'));await p;assert.equal(c.observedServerBuild,null);assert.ok(src.includes("clientBuild:'wf-06jid', mode: modeName"));});
  await check('WF-FS23:passive network diagnostics back off on failure and recover without caching', async()=>{
    let calls=0, available=false;
    const c=world({loadNetworkInfo:async()=>{calls++;return available;}});
    c.document.visibilityState='visible'; const src=clientSource('bootstrap'), start=src.indexOf('function scheduleNetworkInfoPoll(');
    const boot=src.slice(src.indexOf('networkInfoReady=loadNetworkInfo();'),src.indexOf('const initialRoom=roomFromUrl();'));
    vm.runInContext((start<0?'':src.slice(start,src.indexOf('networkInfoReady=loadNetworkInfo();',start)))+boot,c);
    c.advance(2500); await flush(); assert.equal(calls,2);
    c.advance(4999); await flush(); assert.equal(calls,2,'failed passive poll must not retry at the success cadence');
    available=true; c.advance(1); await flush(); assert.equal(calls,3);
    c.advance(2500); await flush(); assert.equal(calls,4,'successful reads return to fresh 2500ms checks');
    c.document.visibilityState='hidden'; c.advance(2500); await flush(); assert.equal(calls,4,'no hidden-page read');
  });
  await check('WF06JID-08:initial room entry uses bounded retry options and a versioned bundle URL',async()=>{const src=clientSource('bootstrap'),a=src.indexOf('if(initialRoom)networkInfoReady.then('),b=src.indexOf(';',a);assert.ok(a>=0&&b>a);let args;const c=world({initialRoom:'111',networkInfoReady:Promise.resolve(),currentName:()=> 'TV',join:(...v)=>{args=v;}});vm.runInContext(src.slice(a,b+1),c);await flush();assert.equal(args[0],'111');assert.equal(args[1],'TV');assert.equal(args[2],null);assert.equal(args[3].attempts,3);assert.equal(args[3].retryDelayMs,450);assert.equal(args[3].timeoutMs,3500);assert.ok(readJidIndex().includes('<script src="/app.js?v=06jid"></script>'));});
}
