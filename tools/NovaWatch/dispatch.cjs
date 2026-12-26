'use strict';
// Offline contract for a future Nexus-owned exact transaction; no live route uses this.
const {randomUUID}=require('node:crypto');
function checkExactObservation(target,s,at) {
  if(!s||s.url!==target?.identity||!Number.isSafeInteger(s.tabId)||s.tabId<0
      ||['documentId','sessionId','turnId'].some(key=>typeof s[key]!=='string'||!s[key].trim()))return 'identity-unverified';
  if(!Number.isFinite(s.at)||!Number.isFinite(at)||at<s.at||at-s.at>5000)return 'observation-stale';
  if(s.approvalPending!==false||s.blocked!==false||s.paused!==false)return 'provider-clearance-unverified';
  if(s.hasDraft!==false)return 'empty-draft-unverified';
  if(s.pendingSend!==false)return 'pending-send-unverified';
  // Manual operator intent does not require a completed prior turn. The provider
  // must positively authorize this kind of submission for this exact document.
  if(!['accepts-manual-now','accepts-manual-while-working'].includes(s.manualSubmission))return 'manual-submission-unverified';
  if(s.ready!==true)return 'composer-not-ready';
  return null;
}
function createDispatch({target,owner,now=Date.now,id=randomUUID}={}) {
  let outstanding=null;
  const acceptedTurns=new Set(), acceptedMessages=new Set();
  function finish(outcome,reason) {
    outstanding=null;
    return reason?{outcome,reason}:{outcome};
  }
  async function send({mode,explicit=false,message}={}) {
    if (outstanding) return {outcome:outstanding.state};
    if (mode!=='manual' || explicit!==true) return {outcome:'blocked',reason:'explicit manual intent required'};
    if (!target || target.origin!=='web' || typeof owner?.observeExact!=='function'
        || typeof owner?.commitExact!=='function' || !owner.supportsExactDocumentTransaction) {
      return {outcome:'blocked',reason:'Nexus exact-document transaction not established'};
    }
    if (typeof message!=='string'||!message.trim()||message.length>16000) return {outcome:'blocked',reason:'invalid message'};
    const requestId=id();
    outstanding={requestId,state:'in-flight'};
    let s;
    try {s=await owner.observeExact(target);} catch {return finish('not-submitted','observation-failed');}
    const problem=checkExactObservation(target,s,now());
    if(problem)return finish('not-submitted',problem);
    const exact=Object.freeze({url:s.url,tabId:s.tabId,documentId:s.documentId,sessionId:s.sessionId,turnId:s.turnId});
    if(acceptedTurns.has(s.turnId))return finish('already-accepted');
    try {
      // Owner MUST enforce these pins and recheck manual submission, draft, pending and provider clearance at the gesture.
      const r=await owner.commitExact({requestId,exact,message});
      if (r?.requestId===requestId && Object.keys(exact).every(k=>r.exact?.[k]===exact[k])) {
        // The receipt owner must identify a NEW user message in the pinned
        // conversation; a composer clearing or a historical text match is not it.
        if (r.committed===true && r.observedInConversation===true && r.authorRole==='user'
            && typeof r.messageId==='string' && r.messageId.trim()===r.messageId && r.messageId
            && !acceptedMessages.has(r.messageId)) {
          acceptedTurns.add(exact.turnId); acceptedMessages.add(r.messageId);
          if(acceptedTurns.size>1024)acceptedTurns.delete(acceptedTurns.values().next().value);
          if(acceptedMessages.size>1024)acceptedMessages.delete(acceptedMessages.values().next().value);
          outstanding=null;
          return {outcome:'accepted',messageId:r.messageId};
        }
        if (r.committed===false && r.gestureAttempted===false) return finish('not-submitted');
      }
    } catch {}
    outstanding={requestId,state:'uncertain',at:now()};
    return {outcome:'uncertain',requestId};
  }
  function reviewed(requestId){
    if(outstanding?.state==='uncertain'&&outstanding.requestId===requestId)outstanding=null;
  }
  return {send,reviewed,uncertain:()=>outstanding?.state==='uncertain'?{id:outstanding.requestId,at:outstanding.at}:null};
}
async function manualSendNow(body,status,dispatch) {
  if (!body || Object.keys(body).length!==1 || body.manual!==true)
    return {outcome:'blocked',reason:'Explicit button request required; no message or target overrides.'};
  if (status?.sendEnabled!==true||status.monitoring!==true||status.targetLocked!==true
      ||status.exactTargetSelected!==true||status.target?.origin!=='web'||typeof dispatch?.send!=='function')
    return {outcome:'blocked',reason:'Exact Nexus manual delivery is not qualified.'};
  return dispatch.send({mode:'manual',explicit:true,message:status.continuationMessage});
}
module.exports={createDispatch,checkExactObservation,manualSendNow};

