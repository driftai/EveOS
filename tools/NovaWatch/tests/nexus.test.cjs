'use strict';
const test = require('node:test'), assert = require('node:assert/strict');
const {Monitor} = require('../nexus.cjs');
const NOVA = 'https://chatgpt.com/dots/fixture-dot~fixture-room';
function setup(legacy=true) {
  let now = 100000, receive; const sent = [];
  const factory = opts => { receive=opts.onMessage; return {
    connect(){}, stop(){}, snapshot(){return {phase:'connected'};},
    send(m){sent.push(m);return true;}
  }; };
  const monitor=new Monitor({clientFactory:factory,clock:()=>now,steadyClock:()=>now,allowLegacyTranscriptCapture:legacy,targetUrl:NOVA});
  monitor.start('web');
  const t={url:NOVA,id:42,providerId:'chatgpt',health:{state:'ready'}};
  receive({type:'bridge_status',connected:true,authorityReady:true});
  function tabs(arr=[t], target=t){receive({type:'tabs_update',tabs:arr,target});}
  function capture(overrides={}){receive({type:'capture_result',requestId:sent.at(-1)?.requestId,
    tabId:42,providerId:'chatgpt',observedAt:now,isGenerating:false,generationState:'idle',...overrides});}
  return {monitor,receive:m=>receive(m),sent,t,tabs,capture,advance:ms=>{now+=ms;}};
}
function scenario(title, run) {
  test(title,()=>{const x=setup();try{run(x);}finally{x.monitor.stop();}});
}
scenario('quiet matched tab cannot prime, even past the configured threshold',x=>{
  x.monitor.configure({inactivitySeconds:1});
  x.tabs();x.capture();x.advance(5000);x.tabs();x.capture();
  assert.equal(x.monitor.status().quietMs,5000);
  assert.equal(x.monitor.status().state,'unknown');
  assert.equal(x.monitor.status().primed,false);
  assert.equal(x.monitor.status().manualSendEligible,false);
});
scenario('a current bound busy capture ends the quiet interval',x=>{
  x.tabs();x.capture();x.advance(5000);x.tabs();
  x.capture({isGenerating:true,generationState:'active'});
  assert.equal(x.monitor.status().state,'responding');
  assert.equal(x.monitor.status().quietObserved,false);
});
scenario('wrong tab, duplicate target and drift never record quiet evidence',x=>{
  x.tabs();x.capture({tabId:99});assert.equal(x.monitor.status().quietObserved,false);
  x.tabs([x.t,{...x.t,id:98}]);assert.equal(x.monitor.status().exactTargetSelected,false);
  x.tabs([x.t],{...x.t,url:NOVA+'?different'});assert.equal(x.monitor.status().exactTargetSelected,false);
});
scenario('stale correlated results and provider blocks remain ineligible',x=>{
  x.tabs();x.capture({observedAt:0});assert.equal(x.monitor.status().quietObserved,false);
  x.tabs();x.capture();x.advance(16000);assert.equal(x.monitor.status().quietObserved,false);
  x.receive({type:'provider_health_update',providerId:'chatgpt',tabId:42,health:{state:'rate_limited'}});
  assert.equal(x.monitor.status().state,'usage-limit');
  assert.ok(x.sent.every(m=>['capture_latest','request_tabs'].includes(m.type)));
});
scenario('desktop discovery does not bind to a generic app window or enable sending',x=>{
  x.monitor.start('app');x.receive({type:'app_targets_update',targets:[{id:'app-chatgpt-windows'}]});
  assert.equal(x.monitor.status().appDetected,true);
  assert.equal(x.monitor.status().target.identity,null);
  assert.equal(x.monitor.status().sendEnabled,false);
});

scenario('exact Nexus acceptance and return are visible but never prove a Dots turn ended',x=>{
  x.tabs();x.capture();
  const e={requestId:'user-send-1',tabId:42,providerId:'chatgpt',observedAt:100000};
  x.receive({...e,type:'prompt_accepted',tabId:99});
  assert.equal(x.monitor.status().state,'unknown');
  x.receive({...e,type:'prompt_accepted'});
  assert.equal(x.monitor.status().state,'waiting');
  x.advance(1000);x.tabs();x.capture();
  assert.equal(x.monitor.status().state,'waiting');
  x.receive({...e,type:'response_final',observedAt:101000,requestId:'other'});
  assert.equal(x.monitor.status().state,'waiting');
  x.receive({...e,type:'response_final',observedAt:101000,text:'DO NOT STORE'});
  const state=x.monitor.status();
  assert.equal(state.state,'unknown');
  assert.match(state.reason,/matching response/);
  assert.equal(state.primed,false);
  assert.equal(state.sendEnabled,false);
  assert.doesNotMatch(JSON.stringify(x.monitor.transport),/DO NOT STORE/);
  x.tabs([x.t],{...x.t,url:NOVA+'different'});
  assert.equal(x.monitor.transport,null);
});
scenario('optional exact-document read is negotiated and never elevates unknown to sendable',x=>{
  x.tabs();assert.ok(x.sent.every(m=>m.type!=='novawatch_exact_inspect'));
  x.receive({type:'server_session',novawatchExactInspect:true});
  x.tabs();
  const p=x.sent.find(m=>m.type==='novawatch_exact_inspect');
  assert.equal(p.url,NOVA);
  x.receive({type:'novawatch_exact_observation',requestId:p.requestId,tabId:42,url:NOVA,documentId:'doc-fixture',
    result:{verified:true,state:'unknown',hasText:true}});
  assert.deepEqual(x.monitor.status().exactObservation,{busy:false,hasText:true});
  assert.equal(x.monitor.status().sendEnabled,false);
  x.advance(16000);assert.equal(x.monitor.status().exactObservation,null);
});
scenario('monitor locks one tab and will not follow replacement with identical URL',x=>{
  x.tabs();assert.equal(x.monitor.status().targetLocked,true);
  const replacement={...x.t,id:78};
  x.tabs([replacement],replacement);
  assert.equal(x.monitor.status().exactTargetSelected,false);
  assert.equal(x.monitor.status().targetLocked,false);
  assert.match(x.monitor.status().reason,/locked target/);
  x.tabs();assert.equal(x.monitor.status().exactTargetSelected,false);
});

test('default monitor does not flood the shared transcript or force recurring tab refresh',()=>{
  const x=setup(false);
  try{
    x.tabs();x.monitor.poll();x.monitor.poll();
    assert.deepEqual(x.sent,[]);
    assert.equal(x.monitor.status().exactTargetSelected,true);
    assert.match(x.monitor.status().reason,/Transcript polling is off/);
    assert.equal(x.monitor.status().sendEnabled,false);
    x.receive({type:'server_session',novawatchExactInspect:true});x.monitor.poll();
    assert.deepEqual(x.sent.map(m=>m.type),['novawatch_exact_inspect']);
  }finally{x.monitor.stop();}
});

test('exact Dots typing is visible activity and never becomes verified idle',()=>{
  const x=setup(false);
  try {
    x.receive({type:'server_session',id:'bridge-live-fixture',novawatchExactInspect:true}); x.tabs();
    const probe=x.sent.at(-1);
    const result={type:'novawatch_exact_observation',requestId:probe.requestId,tabId:42,url:NOVA,documentId:'exact-dot'};
    x.receive({...result,tabId:43,result:{verified:true,state:'responding',typing:true}});
    assert.equal(x.monitor.status().state,'unknown');
    x.advance(10000); x.monitor.poll();
    x.receive({...result,requestId:x.sent.at(-1).requestId,result:{verified:true,state:'responding',typing:true}});
    assert.equal(x.monitor.status().state,'responding');
    assert.match(x.monitor.status().reason,/Nova is typing/);
    assert.equal(x.monitor.status().sendEnabled,false);
    x.advance(15001);
    assert.equal(x.monitor.status().state,'unknown');
    assert.equal(x.monitor.status().primed,false);
  } finally { x.monitor.stop(); }
});

test('website cue is advisory and expires independently of desktop activity',()=>{
 const x=setup(false);
 try{
  x.receive({type:'server_session',id:'web-witness-fixture',novawatchExactInspect:true}); x.tabs();
  const probe=x.sent.at(-1);
  x.receive({type:'novawatch_exact_observation',requestId:probe.requestId,tabId:42,url:NOVA,documentId:'exact-dot',
   result:{verified:true,state:'unknown',typing:false,browserTool:'present'}});
  assert.deepEqual(x.monitor.status().webBrowserCue,{state:'present',ageMs:0,observedForMs:0});
  assert.equal(x.monitor.status().state,'unknown');
  assert.equal(x.monitor.status().sendEnabled,false);
  x.advance(15001);
  assert.deepEqual(x.monitor.status().webBrowserCue,{state:'unavailable',ageMs:null,observedForMs:null});
 } finally{x.monitor.stop();}
});
test('website cue is cleared on Nexus session change and ignores a stale prior reply',()=>{
 const x=setup(false);
 try {
  x.receive({type:'server_session',id:'old',novawatchExactInspect:true}); x.tabs();
  const probe=x.sent.at(-1);
  const sample={type:'novawatch_exact_observation',requestId:probe.requestId,tabId:42,url:NOVA,documentId:'exact-dot',result:{verified:true,state:'unknown',browserTool:'present'}};
  x.receive(sample);
  assert.equal(x.monitor.status().webBrowserCue.state,'present');
  x.receive({type:'server_session',id:'new',novawatchExactInspect:true});
  x.receive(sample);
  assert.deepEqual(x.monitor.status().webBrowserCue,{state:'unavailable',ageMs:null,observedForMs:null});
  assert.equal(x.monitor.status().targetLocked,false);
 } finally { x.monitor.stop(); }
});

scenario('a replacement document in the same tab cannot inherit monitoring',x=>{
  x.receive({type:'server_session',id:'pinned',novawatchExactInspect:true});
  x.tabs();
  const reply=documentId=>{
    const request=x.sent.filter(m=>m.type==='novawatch_exact_inspect').at(-1);
    x.receive({type:'novawatch_exact_observation',requestId:request.requestId,tabId:42,url:NOVA,documentId,
      result:{verified:true,state:'unknown',browserTool:'present'}});
    return request.requestId;
  };
  const first=reply('first');
  assert.equal(x.monitor.status().webBrowserCue.state,'present');
  x.advance(10000);x.monitor.probeDocument();
  assert.notEqual(reply('replacement'),first);
  assert.equal(x.monitor.status().targetLocked,false);
  assert.equal(x.monitor.status().exactObservation,null);
  x.tabs();
  assert.equal(x.monitor.status().exactTargetSelected,false);
});

scenario('exact web samples use request cadence, not the delayed reply cadence',x=>{
  x.receive({type:'server_session',id:'probe-cadence',novawatchExactInspect:true}); x.tabs();
  const probes=()=>x.sent.filter(m=>m.type==='novawatch_exact_inspect');
  const current=probes().at(-1);
  x.advance(400); x.receive({type:'novawatch_exact_observation',requestId:current.requestId,tabId:42,url:NOVA,documentId:'probe-doc',result:{verified:true,state:'unknown',browserTool:'not-observed'}});
  x.advance(4600);x.monitor.probeDocument();assert.equal(probes().length,1);
  x.advance(5000);x.monitor.probeDocument();assert.equal(probes().length,2,'ordinary 10 s poll is not skipped after a 400 ms reply delay');
  x.advance(10000);x.monitor.probeDocument();assert.equal(probes().length,2,'do not overlap a pending exact read');
});
