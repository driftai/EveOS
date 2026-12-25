'use strict';
// Candidate only. Missing grant or unavailable local evidence is a hard denial.
const fs=require('node:fs'),{createHash,timingSafeEqual,randomUUID}=require('node:crypto');
const BIND=['url','tabId','documentId','sessionId'];
const match=(a,b)=>!!a&&!!b&&BIND.every(k=>a[k]===b[k]);
const uuid=/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;
const token=/^[0-9a-f]{64}$/;
const sameToken=(a,b)=>token.test(a||'')&&token.test(b||'')&&timingSafeEqual(Buffer.from(a),Buffer.from(b));

function createAutomaticAuthorization({file,readEvidence,clock=Date.now}){
  function read(){
    try{return JSON.parse(fs.readFileSync(file,'utf8'));}catch{return null;}
  }
  function validate(msg){
    const g=read(),now=clock();
    if(!g||g.ownerAuthorized!==true||g.riskAccepted!==true||g.unfinished!==true||g.paused!==false||
      !uuid.test(g.id||'')||g.id!==msg.authorizationId||!sameToken(g.token,msg.autoToken)||!match(g,msg)||
      typeof g.mission!=='string'||!g.mission.trim()||g.mission.length>512||
      !Number.isSafeInteger(g.revision)||!Number.isSafeInteger(g.epoch)||
      !Number.isSafeInteger(g.thresholdSeconds)||g.thresholdSeconds<1||g.thresholdSeconds>1800||
      !Number.isFinite(g.armedAt)||!Number.isFinite(g.expires)||g.armedAt>now||g.expires<=now||
      g.expires-g.armedAt>1800000||typeof g.text!=='string'||!g.text.trim()||g.text.length>16000)
      return null;
    return g;
  }
  function sameScope(a,b){
    return match(a,b)&&a.id===b.id&&a.mission===b.mission&&a.text===b.text&&a.revision===b.revision&&
      a.epoch===b.epoch&&a.thresholdSeconds===b.thresholdSeconds&&a.armedAt===b.armedAt&&a.expires===b.expires;
  }
  function claim(msg,expected){
    const g=validate(msg);
    if(!g||g.consumed!==undefined||!sameScope(g,expected))return false;
    // Single synchronous Nexus writer; filesystem grant is a provisioning
    // artifact, not a second concurrent writer. Cancellation is a separate
    // persistent marker so a claim cannot erase it.
    if(cancelled(g.id))return false;
    const tmp=file+'.'+randomUUID()+'.tmp';
    try{fs.writeFileSync(tmp,JSON.stringify({...g,consumed:msg.requestId}),{flag:'wx'});fs.renameSync(tmp,file);return true;}
    finally{try{fs.unlinkSync(tmp);}catch{}}
  }
  function cancelled(id){
    try{fs.accessSync(file+'.cancelled.'+id);return true;}catch(e){return e.code!=='ENOENT';}
  }
  function cancel(msg){
    const g=validate(msg);if(!g)return false;
    try{fs.writeFileSync(file+'.cancelled.'+g.id,'cancelled',{flag:'wx'});return true;}
    catch(e){return e.code==='EEXIST';}
  }
  async function eligible(msg,expected,phase){
    const prior=validate(msg);
    if(!prior||!sameScope(prior,expected)||cancelled(prior.id)||
        (phase==='gesture'?prior.consumed!==msg.requestId:prior.consumed!==undefined))return false;
    let s;try{s=await readEvidence(prior.token);}catch{return false;}
    const g=validate(msg),now=clock();
    if(!g||!sameScope(g,prior)||cancelled(g.id)||
        (phase==='gesture'?g.consumed!==msg.requestId:g.consumed!==undefined))return false;
    const q=s?.inactivityDecision;
    return s?.monitoring===true&&s.targetLocked===true&&s.exactTargetSelected===true&&s.bridgeConnected===true&&
      match(s.qualificationBinding,g)&&s.qualificationArmId===g.id&&s.settingsRevision===g.revision&&s.exactObservationEpoch===g.epoch&&
      s.continuationMessage===g.text&&s.inactivitySeconds===g.thresholdSeconds&&s.missionHold==='none'&&
      s.continuationMode==='review'&&Number.isFinite(s.qualificationReadAt)&&s.qualificationReadAt<=now&&
      now-s.qualificationReadAt<=2000&&s.exactObservationAgeMs>=0&&s.exactObservationAgeMs<=15000&&
      q?.code==='quiet-review-only'&&q.review===true&&q.quietMs>=1000*g.thresholdSeconds&&
      s.qualificationReadAt-s.exactObservationAgeMs-q.quietMs>=g.armedAt&&
      (phase==='gesture'?s.qualificationDeliveryId===msg.requestId:
        s.sendEnabled===true&&s.manualDeliveryPending===false&&s.manualReviewRequired===false);
  }
  const replayKey=g=>'nova-auto-'+createHash('sha256').update(JSON.stringify([g.url,g.id])).digest('hex');
  return {validate,claim,cancel,eligible,replayKey};
}
module.exports={createAutomaticAuthorization};

