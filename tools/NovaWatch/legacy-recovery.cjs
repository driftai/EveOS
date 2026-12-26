'use strict';
const fs=require('node:fs'),path=require('node:path');
const {createHash,randomBytes,timingSafeEqual}=require('node:crypto');
const sha=v=>createHash('sha256').update(v).digest('hex');
const norm=s=>s.replace(/\s+/gu,' ').trim();
const span=s=>Math.floor(s/3600)+'h '+Math.floor(s%3600/60)+'m '+s%60+'s';
function createLegacyRecovery({directory,nexusRoot,clock=Date.now,fetcher=fetch}){
  const evidencePath=path.join(directory,'legacy-recovery-evidence.json');
  const checkpointPath=path.join(directory,'legacy-recovery-checkpoint.json');
  const auditPath=path.join(directory,'continuation-control-audit.jsonl');
  const grantPath=path.join(directory,'manual-qualification.json');
  let c,e,ledgerPath,port,verifiedExpired=false,recurringRecovery=false;
  try{
    const expiredPath=path.join(directory,'expired-recovery-evidence.json');
    const recurringPath=path.join(directory,'recurring-recovery-evidence.json');
    if(fs.existsSync(recurringPath)){
      const bytes=fs.readFileSync(recurringPath);
      if(bytes.length>131072)return null;
      const input=JSON.parse(bytes);
      if(input.schema!=='novawatch-recurring-recovery-v2')return null;
      c=input.checkpoint;e=input.evidence;recurringRecovery=true;
    }else if(fs.existsSync(expiredPath)){
      const bytes=fs.readFileSync(expiredPath);
      if(bytes.length>65536)return null;
      const input=JSON.parse(bytes);
      if(input.schema!=='novawatch-expired-recovery-v1')return null;
      c=input.checkpoint;e=input.evidence;verifiedExpired=true;
    }else{
      const bytes=fs.readFileSync(checkpointPath);
      c=JSON.parse(bytes);e=JSON.parse(fs.readFileSync(evidencePath,'utf8'));
      if(c.schema!=='novawatch-legacy-recovery-checkpoint-v1'||e.checkpointHash!==sha(bytes)||c.attemptsUsed!==1)return null;
    }
    const rt=require(path.join(nexusRoot,'runtime-config'));
    ledgerPath=path.join(rt.dataDir(),'dex-turn-ledger.jsonl');port=rt.servicePort();
    if(c.ownerPaused!==false||c.missionState!=='unfinished'||
       (verifiedExpired&&!(Number.isSafeInteger(c.expires)&&c.expires<=clock()&&c.attemptsUsed>1&&c.remainingAttempts===c.allocatedAttempts-c.attemptsUsed))||
       e.message.length!==c.configuredMessageLength||sha(norm(e.message))!==c.configuredMessageNormalizedSha256||
       e.row.id!==c.chatHistoryWitness.userRow.id||e.row.at!==Date.parse(c.chatHistoryWitness.userRow.sent)||
       e.row.roomId!==c.chatHistoryWitness.roomId||e.row.text.length>16000) return null;
  }catch{return null;}
  const claim=c.durableClaim, a=c.approvalAudit, w=c.chatHistoryWitness, at=Date.parse(claim.at);
  const expectedText=e.message.trimEnd()+' [NovaWatch mission status] unfinished; automatic continuation attempt. Authorization remaining: '+span(Math.floor((c.expires-at)/1000))+'. Expires: '+new Date(c.expires).toISOString()+' (UTC). Continuation attempts remaining after this send: '+c.remainingAttempts+' / '+c.allocatedAttempts+'. Mission elapsed: '+span(Math.floor((at-Date.parse(a.at))/1000))+'. Continue useful authorized work without stopping at intermediate milestones. Exhaustion does not mean completion.';
  const recoveryHorizon=recurringRecovery?60000:15000;
  if(recurringRecovery&&(!Number.isSafeInteger(c.expires)||!Number.isSafeInteger(c.attemptsUsed)||
    c.attemptsUsed<1||c.remainingAttempts!==c.allocatedAttempts-c.attemptsUsed||w.complete!==true))return null;
  let recoveryRows;
  if(verifiedExpired||recurringRecovery){
    // Rebuild the exact delivered text from the preceding authenticated receipt,
    // original allocation, timestamps and the current transport reference.
    try{recoveryRows=fs.readFileSync(ledgerPath,'utf8').trim().split(/\r?\n/).map(JSON.parse);}catch{return null;}
    const prior=e.prior, rows=recoveryRows;
    const previous=rows.findLast(x=>x.requestId===prior?.requestId), current=rows.findLast(x=>x.requestId===claim.requestId);
    const start=Date.parse(a.at), priorAt=Date.parse(prior?.claimAt);
    const oldPrefix=/^NovaWatch delivery reference: [0-9a-f-]{36} \| /;
    const tag='NovaWatch delivery reference: '+c.transportHold.id+' | ';
    const exactlyPlanned=recurringRecovery&&current?.recurring?.payloadDigest===sha(norm(e.row.text));
    if((!exactlyPlanned&&(!previous?.recurring||previous.state!=='accepted'||previous.recurringReceipt!==sha(prior.id)))||
       !current?.recurring||!['dispatching','accepted'].includes(current.state)||
       (current.state==='dispatching'&&current.at!==claim.at)||(current.state==='accepted'&&current.recurringReceipt!==sha(e.row.id))||
       (exactlyPlanned?[current]:[previous,current]).some(r=>r.targetId!==claim.targetId||r.recurring.targetKey!==sha(c.lockedUrl)||
         r.recurring.grantId!==a.armId||r.recurring.expires!==c.expires||r.recurring.limit!==c.authorizedMaxAttempts)||
       current.recurring.ordinal!==c.attemptsUsed||
       (!exactlyPlanned&&(previous.recurring.ordinal!==c.attemptsUsed-1||
        !rows.some(r=>r.requestId===prior.requestId&&r.state==='dispatching'&&r.at===prior.claimAt)||
        !oldPrefix.test(prior.text)||prior.role!=='user'||!Number.isFinite(priorAt)||priorAt<start||priorAt>=at))||
       !e.row.text.startsWith(tag)||e.row.role!=='user'||at>=c.expires||
       e.row.at<at||e.row.at>=Math.min(at+recoveryHorizon,c.expires))return null;
    if(!exactlyPlanned){
      // Old reservations have no payload digest. Require the previous durable
      // receipt and an exact reconstruction; never substitute text heuristics.
      if(recurringRecovery&&current.recurring.payloadDigest)return null;
      let projected=prior.text.replace(oldPrefix,tag);
      for(const [before,after] of [
      ['Authorization remaining: '+span(Math.floor((c.expires-priorAt)/1000)),'Authorization remaining: '+span(Math.floor((c.expires-at)/1000))],
      ['Mission elapsed: '+span(Math.floor((priorAt-start)/1000)),'Mission elapsed: '+span(Math.floor((at-start)/1000))],
      ['Continuation attempts remaining after this send: '+(c.remainingAttempts+1)+' / '+c.allocatedAttempts,
       'Continuation attempts remaining after this send: '+c.remainingAttempts+' / '+c.allocatedAttempts]]){
      if(projected.split(before).length!==2)return null;projected=projected.replace(before,after);
    }
      if(projected!==e.row.text)return null;
    }
  }else if(expectedText.length!==c.deliveredLength||norm(expectedText)!==norm(e.row.text))return null;
  const exact={requestId:claim.requestId,armId:a.armId,ordinal:c.attemptsUsed,expiry:c.expires,originalClaimAt:claim.at,
    ...(recurringRecovery?{receiptKind:'recurring-v2'}:{}),
    expectedText:verifiedExpired||recurringRecovery?e.row.text:expectedText,transportHold:c.transportHold,transcript:{complete:w.complete,url:c.lockedUrl,
      from:Date.parse(w.before.sent),to:Date.parse(w.after.sent),rows:[e.row]}};
  if(recurringRecovery){
    // The website URL suffix identifies the Dot conversation, not the
    // messaging room. Bind the room through the prior accepted Nexus receipt.
    const room=w.roomId, id=e.row.id, prior=e.prior;
    const anchor=recoveryRows.findLast(x=>x.requestId===prior?.requestId);
    if(anchor?.state!=='accepted'||anchor.recurring?.targetKey!==sha(c.lockedUrl)||
      typeof prior?.id!=='string'||prior.roomId!==room||
      !prior.id.startsWith(room+'~'+room+'~CalpicoMessage~')||
      !/^Sentinel_[a-f0-9]{32}$/.test(prior.id.split('~').at(-1))||
      anchor.recurringReceipt!==sha(prior.id)||Date.parse(anchor.at)>=at)return null;
    exact.transcript.anchor={roomId:room,messageId:prior.id,requestId:prior.requestId};
    if(!/^[A-Za-z0-9_-]{16,100}$/.test(room)||room!==e.row.roomId||
      typeof id!=='string'||!id.startsWith(room+'~'+room+'~CalpicoMessage~')||
      !/^Sentinel_[a-f0-9]{32}$/.test(id.split('~').at(-1))||
      !Number.isSafeInteger(exact.transcript.from)||exact.transcript.from>at||
      !Number.isSafeInteger(exact.transcript.to)||exact.transcript.to<Math.min(at+recoveryHorizon,c.expires)||
      exact.transcript.to>clock())return null;
  }
  const originalAudit=()=>{
    try{
      const bytes=fs.readFileSync(auditPath);
      if(sha(bytes)!==e.auditHash)return false;
      if(!recurringRecovery)return true;
      // A case cannot substitute a different or superseded Windows-approved arm.
      const last=bytes.toString('utf8').trim().split(/\r?\n/).map(JSON.parse)
        .filter(x=>x.actor==='Drift'&&x.action==='start-mission').at(-1);
      return last?.armId===a.armId&&last.at===a.at&&last.expires===c.expires&&
        last.initial===c.allocatedAttempts&&last.maximum===c.authorizedMaxAttempts&&
        last.nextMission===c.mission;
    }catch{return false;}
  };
  const pinned=b=>b?.url===c.lockedUrl&&b.tabId===claim.targetId&&!!b.documentId&&!!b.sessionId;
  const holdPresent=()=>{try{
    const g=JSON.parse(fs.readFileSync(grantPath,'utf8')),h=g.pending;
    return g.url===c.lockedUrl&&h?.id===c.transportHold.id&&h.at===c.transportHold.at&&h.origin==='automatic';
  }catch{return false;}};
  const shape=b=>pinned(b)&&(!(verifiedExpired||recurringRecovery)||holdPresent())?{armId:a.armId,binding:b,settings:{...c.settings,message:e.message},mission:c.mission,
    armedAt:Date.parse(a.at),expires:c.expires,attemptsUsed:c.attemptsUsed,allocatedAttempts:c.allocatedAttempts,
    authorizedMaxAttempts:c.authorizedMaxAttempts,ownerPaused:false,missionState:'unfinished',requestId:claim.requestId}:null;
  const verifyRecovery=r=>originalAudit()&&JSON.stringify(r)===JSON.stringify(shape(r?.binding));
  function verifySettledRecovery({requestId,armId,ordinal,expiry,binding}={}){
    if(!originalAudit()||!pinned(binding)||requestId!==claim.requestId||armId!==a.armId||ordinal!==c.attemptsUsed||expiry!==c.expires)return null;
    try{
      const grant=JSON.parse(fs.readFileSync(grantPath,'utf8'));
      if(grant.url!==c.lockedUrl||grant.pending)return null;
      const rows=fs.readFileSync(ledgerPath,'utf8').trim().split(/\r?\n/).map(JSON.parse)
        .filter(z=>z.recurring?.grantId===a.armId);
      const last=rows.at(-1);
      const settled=verifiedExpired||recurringRecovery?rows.findLast(z=>z.requestId===requestId):last;
      if((!verifiedExpired&&!recurringRecovery&&rows.some(z=>z.requestId!==requestId))||settled?.state!=='accepted'||settled.recurringReceipt!==sha(e.row.id))return null;
      return {requestId,messageId:e.row.id};
    }catch{return null;}
  }
  const preview=({binding,mission})=>{
    if(!originalAudit()||!pinned(binding)||((verifiedExpired||recurringRecovery)&&!holdPresent())||mission.ownerPaused||mission.mission!==c.mission||
       mission.expires!==c.expires||mission.attemptsUsed!==c.attemptsUsed||mission.remainingAttempts!==c.remainingAttempts||
       verifySettledRecovery({...exact,binding}))return null;
    return {attempt:c.attemptsUsed,remaining:c.remainingAttempts,messageLength:c.deliveredLength,expires:c.expires,
      evidenceDigest:sha(JSON.stringify(exact)),holdId:c.transportHold.id};
  };
  let active=null,inFlight=false;
  async function settle({approved,binding,mission,approvalDeadline}){
    if(inFlight||clock()>=approvalDeadline||JSON.stringify(preview({binding,mission}))!==JSON.stringify(approved))return null;
    const token=randomBytes(32).toString('hex');
    inFlight=true;active={token,binding,expires:approvalDeadline};
    try{
      const r=await fetcher('http://127.0.0.1:'+port+'/novawatch/legacy-recovery',{method:'POST',
        headers:{Authorization:'Bearer '+token},redirect:'error',signal:AbortSignal.timeout(7000)});
      return r.ok?await r.json():null;
    }finally{active=null;inFlight=false;}
  }
  function authorize(token){
    if(!active||typeof token!=='string'||!/^[a-f0-9]{64}$/.test(token)||clock()>=active.expires||!originalAudit()||
      !timingSafeEqual(Buffer.from(active.token),Buffer.from(token)))return null;
    const g=active;active=null;
    return {...exact,binding:g.binding,deadline:g.expires};
  }
  return {shape,verifyRecovery,verifySettledRecovery,settledFor:binding=>verifySettledRecovery({...exact,binding}),preview,settle,authorize};
}
// Reload only the bounded machine-local evidence. Reading it cannot
// authorize a settlement or send. Never cache an invalid proof permanently.
function createRecoveryReader(options){
  const names=['recurring-recovery-evidence.json','expired-recovery-evidence.json','legacy-recovery-evidence.json','legacy-recovery-checkpoint.json'];
  let cache=null,key=null,recheck=0;
  return function readRecovery(){
    try{
      const identity=names.map(name=>{
        const st=fs.statSync(path.join(options.directory,name),{throwIfNoEntry:false});
        return st?[name,st.dev,st.ino,st.size,st.mtimeMs,st.ctimeMs,st.isFile()]:[name];
      });
      if(identity.every(row=>row.length===1)){cache=null;key=null;return null;}
      if(identity.some(row=>row.length>1&&(row[6]!==true||row[3]>131072))){cache=null;key=null;return null;}
      const next=JSON.stringify(identity);
      if(next!==key||!cache&&Date.now()>=recheck){
        key=next;cache=null;recheck=Date.now()+5000;
        cache=createLegacyRecovery(options);
      }
      return cache;
    }catch{cache=null;key=null;return null;}
  };
}
module.exports={createLegacyRecovery,createRecoveryReader};
