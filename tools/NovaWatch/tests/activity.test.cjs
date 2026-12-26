'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const {create,configure,observe,status,manualIntent}=require('../activity.cjs');
const target={origin:'web',type:'chatgpt-web',identity:'https://chatgpt.com/dots/test-dot~test-chat'};
function seen(model,at,state='idle',extra={}) {
  return observe(model,{target,at,state,verified:true,ready:true,hasDraft:false,pendingSend:false,...extra},at);
}
function until(model,end) {for(let t=0;t<=end;t+=5000) model=seen(model,t);return model;}
test('120 seconds continuous observed idle primes, never sends',()=>{
  let m=until(create(target),115000);assert.equal(status(m,115000).primed,false);
  m=seen(m,120000);assert.equal(status(m,120000).primed,true);assert.equal(status(m,120000).automaticSend,false);
});
test('manual send now before threshold produces intent only',()=>{
  const m=seen(create(target),0);assert.equal(status(m,0).primed,false);
  assert.deepEqual(manualIntent(m,0),{target,message:'Continue',reason:'operator-send-now'});
});
test('activity and waiting reset idle',()=>{
  for(const state of ['thinking','computer-use','tool-use','responding','waiting']) {
    let m=until(create(target),145000);m=seen(m,150000,state);assert.equal(status(m,150000).manualSendEligible,false);
    m=seen(m,155000);assert.equal(status(m,155000).idleMs,0);
  }
});
test('explicit blocked states cannot be sent to',()=>{
  for(const state of ['approval','usage-limit','paused','complete','disconnected','error','unknown']) {
    const m=seen(create(target),0,state);assert.throws(()=>manualIntent(m,0));
  }
});
test('stale observation and gap cannot prime',()=>{
  let m=seen(create(target),0);assert.equal(status(m,150000).state,'unknown');
  m=seen(m,150000);assert.equal(status(m,150000).idleMs,0);
});
test('wrong or unverified target fails closed',()=>{
  for(const extra of [{target:{...target,identity:target.identity+'-other'}},{verified:false}]) {
    const m=seen(create(target),0,'idle',extra);assert.equal(status(m,0).state,'unknown');
  }
});
test('draft or pending send or unknown readiness blocks even manual',()=>{
  for(const extra of [{hasDraft:true},{hasDraft:undefined},{pendingSend:true},{pendingSend:undefined},{ready:false}]) {
    const m=seen(create(target),0,'idle',extra);assert.throws(()=>manualIntent(m,0));
  }
});
test('malleable threshold and message apply without source edits',()=>{
  let m=until(create(target),30000);m=configure(m,{inactivitySeconds:30,continuationMessage:'Resume exact checkpoint'});
  assert.equal(status(m,30000).primed,true);assert.equal(manualIntent(m,30000).message,'Resume exact checkpoint');
  assert.throws(()=>configure(m,{inactivitySeconds:0}));assert.throws(()=>configure(m,{automaticSend:true}));
});
test('unsupported target or non-Dots web URL refused',()=>{
  assert.throws(()=>create({...target,identity:'https://chatgpt.com/c/other'}));
  assert.throws(()=>create({...target,type:'deepseek'}));
});
test('out-of-order observations reset instead of extending timer',()=>{
  const m=seen(seen(create(target),10000),5000);assert.equal(status(m,5000).state,'unknown');
});
