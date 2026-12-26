'use strict';
const test=require('node:test'), assert=require('node:assert/strict'), os=require('node:os'),path=require('node:path');
const {createDispatch}=require('../dispatch.cjs');
const {NEXUS_ROOT}=require('../paths.cjs');
const target={origin:'web',identity:'https://chatgpt.com/dots/fixture'}, observed={url:target.identity,tabId:4,
  documentId:'doc-1',sessionId:'primary-1',turnId:'turn-1',at:100,state:'idle',manualSubmission:'accepts-manual-now',ready:true,hasDraft:false,
  approvalPending:false,blocked:false,paused:false,pendingSend:false};
const intent={mode:'manual',explicit:true,message:'Continue'};
function create(overrides={}) {
  const calls=[];
  const owner={supportsExactDocumentTransaction:true,observeExact:async()=>({...observed}),
    commitExact:async x=>{calls.push(x);return {requestId:x.requestId,exact:x.exact,committed:true,observedInConversation:true,authorRole:'user',messageId:'msg-'+x.exact.turnId};},...overrides};
  return {calls,dispatch:createDispatch({owner,target,now:()=>100,id:()=> 'request-1'})};
}
test('manual target/document/session/turn binding and exact acknowledged commit',async()=>{
  const x=create();assert.equal((await x.dispatch.send(intent)).outcome,'accepted');
  assert.equal((await x.dispatch.send(intent)).outcome,'already-accepted');
  assert.deepEqual(x.calls[0].exact,{url:target.identity,tabId:4,documentId:'doc-1',sessionId:'primary-1',turnId:'turn-1'});
});
test('wrong target, stale witness, existing draft, unsupported manual submission, approval and absent exact owner never dispatch',async()=>{
  for (const drift of [{url:target.identity+'other'},{at:-5001},{hasDraft:true},{state:'waiting',manualSubmission:'unknown'},
    {approvalPending:true},{sessionId:null},{paused:true},{blocked:true},{pendingSend:true}]) {
    const x=create({observeExact:async()=>({...observed,...drift})});
    assert.equal((await x.dispatch.send(intent)).outcome,'not-submitted');assert.equal(x.calls.length,0);
  }
  for(const x of [create({supportsExactDocumentTransaction:false}),create()]) {
    assert.equal((await x.dispatch.send({...intent,mode:'automatic'})).outcome,'blocked');assert.equal(x.calls.length,0);
  }
});
test('wrong receipt and concurrent clicks leave an uncertain send held without replay',async()=>{
  let release, calls=0;
  const x=create({commitExact:p=>{calls++;return new Promise(resolve=>{release=()=>resolve({requestId:p.requestId,exact:{...p.exact,documentId:'other'},committed:true});});}});
  const first=x.dispatch.send(intent);
  await Promise.resolve();
  assert.equal((await x.dispatch.send(intent)).outcome,'in-flight');release();
  assert.equal((await first).outcome,'uncertain');
  assert.equal((await x.dispatch.send(intent)).outcome,'uncertain');assert.equal(calls,1);
});
test('installed Nexus background sender pins tab number but does not fence same-tab navigation',async()=>{
  const file=path.join(NEXUS_ROOT,'extension','background-dispatch.js');
  const {sendMessage}=require(file);
  let url=target.identity, hit;
  const browser={tabs:{get:async()=>({id:4,windowId:1,active:false,url}),query:async()=>[{id:4}],
    update:async()=>{url='https://chatgpt.com/c/different-fixture';},sendMessage:async id=>{hit={id,url};}},
    windows:{get:async()=>({state:'normal'})}};
  await sendMessage(4,{type:'send_prompt'},browser,{sleepImpl:async()=>{}});
  assert.equal(hit.id,4);assert.notEqual(hit.url,target.identity);
});
test('same turn cannot send twice even after receipt',async()=>{
  const x=create(); assert.equal((await x.dispatch.send(intent)).outcome,'accepted');
  assert.equal((await x.dispatch.send(intent)).outcome,'already-accepted'); assert.equal(x.calls.length,1);
});
test('guard reports distinct missing authorities without writing',async()=>{
 for(const [changes,reason] of [
   [{turnId:' '},'identity-unverified'],[{at:101},'observation-stale'],
   [{approvalPending:undefined},'provider-clearance-unverified'],[{hasDraft:undefined},'empty-draft-unverified'],
   [{pendingSend:undefined},'pending-send-unverified'],[{manualSubmission:undefined},'manual-submission-unverified'],[{ready:undefined},'composer-not-ready']
 ]){
   const x=create({observeExact:async()=>({...observed,...changes})});
   assert.deepEqual(await x.dispatch.send(intent),{outcome:'not-submitted',reason});
   assert.equal(x.calls.length,0);
 }
});
test('an accepted turn cannot be replayed after a later turn',async()=>{
 let turnId='turn-1';const x=create({observeExact:async()=>({...observed,turnId})});
 assert.equal((await x.dispatch.send(intent)).outcome,'accepted');
 turnId='turn-2';assert.equal((await x.dispatch.send(intent)).outcome,'accepted');
 turnId='turn-1';assert.equal((await x.dispatch.send(intent)).outcome,'already-accepted');
 assert.equal(x.calls.length,2);
});

test('explicit manual send can use an owner-authorized submission while a prior turn is unresolved',async()=>{
  for(const state of ['working','unknown']){
    const x=create({observeExact:async()=>({...observed,state,manualSubmission:'accepts-manual-while-working'})});
    assert.equal((await x.dispatch.send(intent)).outcome,'accepted');
    assert.equal(x.calls.length,1);
    assert.equal((await x.dispatch.send(intent)).outcome,'already-accepted');
  }
});
test('an idle guess or a ready control alone cannot authorize a manual submit',async()=>{
  const x=create({observeExact:async()=>({...observed,manualSubmission:'unknown'})});
  assert.deepEqual(await x.dispatch.send(intent),{outcome:'not-submitted',reason:'manual-submission-unverified'});
  assert.equal(x.calls.length,0);
});
test('positive manual readiness cannot override uncertain draft or pending delivery',async()=>{
  for(const hold of [{hasDraft:undefined},{pendingSend:undefined},{approvalPending:true}]){
    const x=create({observeExact:async()=>({...observed,state:'working',manualSubmission:'accepts-manual-while-working',...hold})});
    assert.equal((await x.dispatch.send(intent)).outcome,'not-submitted');
    assert.equal(x.calls.length,0);
  }
});

test('a conversation match without a provider user message ID stays uncertain',async()=>{
  for(const receipt of [{authorRole:'user'},{messageId:'msg-1',authorRole:'assistant'}]){
    const x=create({commitExact:async p=>({...p,committed:true,observedInConversation:true,...receipt})});
    assert.equal((await x.dispatch.send(intent)).outcome,'uncertain');
    assert.equal((await x.dispatch.send(intent)).outcome,'uncertain');
  }
});
test('already used message identity cannot confirm a different turn',async()=>{
  let turnId='turn-1', calls=0;
  const x=create({observeExact:async()=>({...observed,turnId}),commitExact:async p=>{
    calls++;
    return {...p,committed:true,observedInConversation:true,authorRole:'user',messageId:'msg-1'};
  }});
  assert.deepEqual(await x.dispatch.send(intent),{outcome:'accepted',messageId:'msg-1'});
  turnId='turn-2';
  assert.equal((await x.dispatch.send(intent)).outcome,'uncertain');
  assert.equal((await x.dispatch.send(intent)).outcome,'uncertain');
  assert.equal(calls,2);
});

test('Send Now entry consumes only the saved message and requires an installed exact owner',async()=>{
  const {manualSendNow}=require('../dispatch.cjs');
  const s={sendEnabled:true,monitoring:true,targetLocked:true,exactTargetSelected:true,target,continuationMessage:'Saved continuation'};
  const calls=[], owner={send:async p=>{calls.push(p);return {outcome:'accepted'};}};
  for(const [body,status,dispatch] of [[{manual:true,message:'override'},s,owner],
    [{manual:true,target:'override'},s,owner],[{manual:true},{...s,sendEnabled:false},owner],[{manual:true},s,null]]){
    assert.equal((await manualSendNow(body,status,dispatch)).outcome,'blocked');
  }
  assert.equal(calls.length,0);
  assert.equal((await manualSendNow({manual:true},s,owner)).outcome,'accepted');
  assert.deepEqual(calls,[{mode:'manual',explicit:true,message:'Saved continuation'}]);
});
