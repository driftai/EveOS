'use strict';
const {randomUUID,randomBytes,timingSafeEqual}=require('node:crypto');
const fields=['url','tabId','documentId','sessionId'];
const match=(a,b)=>!!a&&!!b&&fields.every(k=>a[k]===b[k]);
const hex=/^[a-f0-9]{64}$/;
const equal=(a,b)=>hex.test(a||'')&&hex.test(b||'')&&timingSafeEqual(Buffer.from(a),Buffer.from(b));

// This adapter opens no browser connection of its own. Nexus uses the existing
// exact-tab preflight, shared hold, content gesture gate and user receipt.
function createRecurringBridge({monitor,evidence,current,clock=Date.now,enabled=false}){
  let active=null;
  function authorize(query,token){
    const a=active;
    if(!enabled||!a||!equal(token,a.grant.token)||query.get('id')!==a.grant.id||
      a.ticket.expires<=clock()||!match(a.grant,monitor.automaticBinding()))return null;
    const phase=query.get('phase'),requestId=query.get('request');
    if(phase==='cancel'&&requestId===a.cancelId)return a.grant;
    if(!current(a.ticket))return null;
    const pre=phase==='identify'&&requestId===a.preflightId;
    if(!pre&&(!a.submitId||requestId!==a.submitId))return null;
    const finalGesture=phase==='gesture'&&!a.checked&&monitor.automaticDelivery()?.id===a.submitId;
    if(phase==='gesture'&&!finalGesture)return null;
    const s=evidence({requestId,finalGesture});
    if(!match(s.binding,a.grant)||!s.monitoring||!s.providerClear||s.approvalPending!==false||
      s.usageLimited!==false||s.ownerMissionHold!==false||s.draftClear!==true||
      s.pendingDelivery!==false||s.positive!==false||!s.quietSample?.available)return null;
    if(phase==='identify'||phase==='reserve')return a.grant;
    if(!finalGesture||monitor.automaticDelivery()?.id!==a.submitId)return null;
    a.checked=true;
    return a.gate(s)===true?a.grant:null;
  }
  async function reserveExact(ticket,gate){
    const refused={key:ticket.key,outcome:'not-submitted',gestureAttempted:false};
    if(!enabled||active||!current(ticket)||!match(ticket.binding,monitor.automaticBinding()))return refused;
    const grant={...ticket.binding,id:randomUUID(),token:randomBytes(32).toString('hex'),armId:ticket.armId,
      ordinal:ticket.ordinal,limit:ticket.limit,expires:ticket.expires,initialExpires:ticket.initialExpires,armedAt:ticket.armedAt,firstExtensionAt:ticket.firstExtensionAt,text:ticket.message,recurring:true};
    const a={ticket,grant,gate,preflightId:randomUUID(),submitId:null,cancelId:randomUUID(),checked:false};
    active=a;
    try{
      const pre=await monitor.automaticRequest('preflight',grant,{requestId:a.preflightId});
      if(!pre?.ready||!match(pre,grant)||!pre.turnId||!current(ticket))return refused;
      if(typeof ticket.renderMessage==='function')grant.text=ticket.renderMessage();
      if(typeof grant.text!=='string'||grant.text.length>16000)return refused;
      a.submitId=randomUUID();
      const r=await monitor.automaticRequest('submit',grant,{requestId:a.submitId,turnId:pre.turnId});
      if(r?.requestId===a.submitId&&r.gestureAttempted===false&&match(r.exact,grant))
        return ['recurring-message-too-long','prior-recurring-delivery-unsettled','staged-send-not-clicked'].includes(r.code)?{...refused,code:r.code}:refused;
      if(r?.requestId!==a.submitId||r.recurringSettled!==true||r.committed!==true||
        r.authorRole!=='user'||!r.messageId||!match(r.exact,grant)||!a.checked)return null;
      return {key:ticket.key,outcome:'accepted',binding:ticket.binding,authorRole:'user',messageId:r.messageId,observedAt:clock()};
    }finally{active=null;}
  }
  function cancel(){
    if(active?.submitId)monitor.automaticCancel(active.grant,{requestId:active.cancelId});
  }
  return {authorize,reserveExact,cancel,live:enabled===true};
}
module.exports={createRecurringBridge};
