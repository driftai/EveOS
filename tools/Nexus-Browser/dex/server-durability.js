const { createTurnLedger } = require('./turn-ledger');
const { createIncidentStore } = require('./incident-store');
const { providerForUrl } = require('../extension/providers');
const failurePolicy = require('../public/dex-failure-policy');

function createServerDurability({
  ledger = createTurnLedger(),
  incidents = createIncidentStore()
} = {}) {
  const pendingDispatches = new Map();

  async function beforeDispatch(msg, meta = {}) {
    const requestId = String(msg?.requestId || '').trim();
    if (!requestId || msg?.type !== 'send_prompt') return { ok: true, tracked: false };
    const existing = ledger.entry(requestId) || pendingDispatches.get(requestId);
    if (existing && failurePolicy.dispatchMayHaveOccurred(existing.state)) {
      incidents.record({
        code: 'DUPLICATE_DISPATCH_BLOCKED', requestId,
        source: meta.targetClassId || 'provider',
        evidence: { state: existing.state, providerId: existing.providerId || meta.providerId || null, targetId: existing.targetId ?? meta.targetId ?? null }
      });
      return { ok: false, duplicate: true, entry: existing };
    }
    // Reserve before awaiting disk I/O; parallel callers must not all pass an empty ledger.
    pendingDispatches.set(requestId, { ...meta, requestId, state: 'dispatching' });
    try {
      const entry = await ledger.record(requestId, 'dispatching', meta);
      return { ok: true, tracked: true, entry };
    } finally {
      pendingDispatches.delete(requestId);
    }
  }

  // Called only by the exact owner with an authenticated active arm.
  const busyRecurring=new Set();
  // Match the NovaWatch owner bounds; legacy unbounded claims keep their smaller limits.
  const maxRecurringAttempts=500, maxRecurringDurationMs=1440*60*1000;
  const hash=x=>require('node:crypto').createHash('sha256').update(x).digest('hex');
  const recurringProviderId=url=>providerForUrl(url)?.id||'';
  const dotsProviderId=recurringProviderId('https://chatgpt.com/dots/');
  async function claimRecurring({grantId,ordinal,limit,url,expires,armedAt,initialExpires,firstExtensionAt,tabId,payload}={},ownerCheck){
    const now=Date.now();
    const bounded=Number.isSafeInteger(armedAt)&&armedAt<=now&&Number.isSafeInteger(initialExpires)&&
      initialExpires>armedAt&&initialExpires<=expires&&expires-armedAt<=maxRecurringDurationMs;
    const extended=bounded&&Number.isSafeInteger(firstExtensionAt)&&firstExtensionAt>=armedAt&&
      firstExtensionAt<initialExpires&&firstExtensionAt<=now&&expires>initialExpires;
    if((armedAt!==undefined||initialExpires!==undefined||firstExtensionAt!=null)&&!bounded)return {ok:false};
    if(typeof ownerCheck!=='function'||!(/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/).test(grantId||'')||
      !(/^https:\/\/chatgpt\.com\/dots\/[A-Za-z0-9_-]+~[A-Za-z0-9_-]+$/).test(url||'')||
      !Number.isSafeInteger(ordinal)||!Number.isSafeInteger(limit)||ordinal<1||limit>(bounded?maxRecurringAttempts:20)||ordinal>limit||
      !Number.isSafeInteger(tabId)||tabId<0||!Number.isSafeInteger(expires)||expires<=now||expires-now>(bounded?maxRecurringDurationMs:10800000))return {ok:false};
    const targetKey=hash(url),requestId='nova-recur-'+hash(JSON.stringify([targetKey,grantId,ordinal]));
    if(busyRecurring.has(targetKey))return {ok:false};
    busyRecurring.add(targetKey);
    try{
      const state=ledger.status(requestId),rows=ledger.recurringFor(targetKey);
      if(!state.reliable||state.entry)return {ok:false};
      if(rows.some(e=>!e.recurringReceipt&&!e.recurringClosed))return {ok:false,code:'prior-recurring-delivery-unsettled'};
      const prior=rows.filter(e=>e.recurring.grantId===grantId);
      const retryable=e=>e.recurringClosed===true&&e.code==='staged-send-not-clicked';
      // The next budgeted ordinal may follow one positive before-click closure.
      // Generic failures and two consecutive pre-click failures cannot continue.
      const last=prior.find(e=>e.recurring.ordinal===ordinal-1), before=prior.find(e=>e.recurring.ordinal===ordinal-2);
      if(retryable(last??{})&&retryable(before??{}))return {ok:false};
      if(prior.length!==ordinal-1||prior.some(e=>e.recurring.limit!==limit||(e.recurring.expires!==expires&&
        !(extended&&e.recurring.expires>=initialExpires&&e.recurring.expires<expires))||
        (!e.recurringReceipt&&!retryable(e))||e.recurring.ordinal>=ordinal)||ownerCheck()!==true||expires<=Date.now())return {ok:false};
      const providerId=recurringProviderId(url);
      if(!providerId||providerId!==dotsProviderId)return {ok:false};
      const entry=await ledger.record(requestId,'dispatching',{targetClassId:'online-origin',targetId:tabId,
        providerId,recurring:{targetKey,grantId,ordinal,limit,expires,
          ...(typeof payload==='string'&&payload.length<=16000&&payload.trim()?{payloadDigest:hash(payload.replace(/\s+/gu,' ').trim())}:{})}});
      return {ok:entry?.recurring?.ordinal===ordinal,requestId};
    }catch{return {ok:false};}finally{busyRecurring.delete(targetKey);}
  }

  async function confirmRecurring(requestId,userMessageId,receiptCheck){
    const prior=ledger.status(requestId);
    if(!prior.reliable||!prior.entry?.recurring||prior.entry.recurringReceipt||prior.entry.recurringClosed||typeof receiptCheck!=='function'||
      typeof userMessageId!=='string'||!userMessageId.trim()||userMessageId.length>300)return false;
    const digest=hash(userMessageId);
    try{
      if(receiptCheck()!==true||ledger.recurringFor(prior.entry.recurring.targetKey).some(e=>e.recurringReceipt===digest))return false;
      const entry=await ledger.record(requestId,'accepted',{recurringReceipt:digest});
      return entry?.recurringReceipt===digest;
    }catch{return false;}
  }

  // Legacy lookup is deliberately separate from the live gesture receipt. Only a
  // trusted, complete conversation read and an authenticated owner check may
  // call settlement; never expose the callback as a browser-supplied verdict.
  function previewArchivedRecurring({requestId, originalClaimAt, priorRequestId, priorMessageId, priorFooter, priorInstruction, transcript,
      transportJournal, currentArm, binding}={}) {
    const old=ledger.status(requestId), previous=ledger.status(priorRequestId);
    const claim=old.entry, prior=previous.entry, arm=claim?.recurring;
    const armKey=String(currentArm||'');
    const id=/^nova-recur-[a-f0-9]{64}$/;
    const uuid=/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/;
    if(!old.reliable||!previous.reliable||!id.test(requestId||'')||!id.test(priorRequestId||'')||
       !uuid.test(armKey)||!arm||claim.dispatchAttempts!==1||claim.recurringClosed||
       !['dispatching','accepted'].includes(claim.state)||!dotsProviderId||claim.providerId!==dotsProviderId||
       !prior?.recurring||prior.dispatchAttempts!==1||prior.state!=='accepted'||
       prior.recurring.grantId!==arm.grantId||prior.recurring.targetKey!==arm.targetKey||
       prior.recurring.ordinal!==arm.ordinal-1||prior.recurring.expires!==arm.expires||
       prior.recurring.limit!==arm.limit||armKey===arm.grantId||
       typeof binding?.url!=='string'||!/^https:\/\/chatgpt\.com\/dots\/[A-Za-z0-9_-]+~[A-Za-z0-9_-]+$/.test(binding.url)||
       hash(binding.url)!==arm.targetKey||!Number.isSafeInteger(binding.tabId)||!binding.documentId||!binding.sessionId||
       !transportJournal||transportJournal.pending!==null||transportJournal.url!==binding.url||
       !uuid.test(transportJournal.reviewedReference||'')||!Number.isFinite(transportJournal.originalHoldAt)||
       transcript?.complete!==true||transcript.url!==binding.url||!Array.isArray(transcript.rows)||transcript.rows.length<1||
       transcript.rows.length>8||typeof priorInstruction!=='string'||!priorInstruction.trim()||priorInstruction.length>16000||
       typeof priorFooter!=='string'||priorFooter.length>800)return null;
    const room=transcript.roomId; if(!/^[A-Za-z0-9_-]{16,100}$/.test(room||''))return null; const belongs=m=>typeof m==='string'&&m.startsWith(room+'~'+room+'~CalpicoMessage~')
       &&/^Sentinel_[a-f0-9]{32}$/.test(m.split('~').at(-1));
    if(!belongs(priorMessageId)||hash(priorMessageId)!==prior.recurringReceipt)return null;
    const from=Date.parse(originalClaimAt),to=from+15000,priorAt=Date.parse(transcript.priorClaimAt);
    if(!Number.isFinite(from)||!Number.isFinite(priorAt)||priorAt>=from||from>=arm.expires||
       (claim.state==='dispatching'&&claim.at!==originalClaimAt)||
       !Number.isFinite(transcript.from)||!Number.isFinite(transcript.to)||transcript.from>from||transcript.to<to||
       Math.abs(from-transportJournal.originalHoldAt)>1000||
       ledger.recurringFor(arm.targetKey).some(e=>e.recurring.grantId===armKey))return null;
    const fmt=ms=>{const s=Math.floor(ms/1000);return Math.floor(s/3600)+'h '+Math.floor(s%3600/60)+'m '+s%60+'s';};
    const started=arm.expires-(transcript.originalDurationMs??0);
    if(!Number.isSafeInteger(transcript.originalDurationMs)||transcript.originalDurationMs<60000||
       transcript.originalDurationMs>86400000||priorAt<started||
       Date.parse(transcript.originalArmAt)!==started)return null;
    const tag='NovaWatch delivery reference: '+transportJournal.reviewedReference+' | ';
    const exactTokens=[
      ['Authorization remaining: '+fmt(arm.expires-priorAt),'Authorization remaining: '+fmt(arm.expires-from)],
      ['Continuation attempts remaining after this send: '+(arm.limit-prior.recurring.ordinal)+' / '+arm.limit,
       'Continuation attempts remaining after this send: '+(arm.limit-arm.ordinal)+' / '+arm.limit],
      ['Mission elapsed: '+fmt(priorAt-started),'Mission elapsed: '+fmt(from-started)]
    ];
    let footer=priorFooter;
    for(const [before,after] of exactTokens){if(footer.split(before).length!==2)return null;footer=footer.replace(before,after);}
    if(!footer.startsWith('[NovaWatch mission status] unfinished;')||
       !footer.includes('Expires: '+new Date(arm.expires).toISOString()+' (UTC).'))return null;
    const norm=s=>s.replace(/\s+/gu,' ').trim(), marker=r=>typeof r?.text==='string'&&r.text.startsWith(tag);
    if(transcript.rows.some(r=>!belongs(r?.id)||typeof r.text!=='string'||r.text.length>16000||
       !Number.isFinite(r.at)||r.at<from||r.at>to)||new Set(transcript.rows.map(r=>r.id)).size!==transcript.rows.length)return null;
    const matches=transcript.rows.filter(marker);
    if(matches.length!==1||matches[0].id===priorMessageId||
       norm(matches[0].text)!==norm(tag+priorInstruction+' '+footer))return null;
    if(claim.state==='accepted'&&claim.recurringReceipt!==hash(matches[0].id))return null;
    return {requestId,messageId:matches[0].id,payloadDigest:hash(norm(matches[0].text)),targetKey:arm.targetKey,
            armId:arm.grantId,ordinal:arm.ordinal,expiry:arm.expires,currentArm:armKey};
  }

  async function settleArchivedRecurring(input,checkExactOwnerProof){
    if(typeof checkExactOwnerProof!=='function')return false;
    const proof=previewArchivedRecurring(input);
    if(!proof||checkExactOwnerProof(proof)!==true)return false;
    if(ledger.status(proof.requestId).entry?.recurringReceipt===hash(proof.messageId))return true;
    return confirmRecurring(proof.requestId,proof.messageId,()=>{
      const current=previewArchivedRecurring(input);
      return !!current&&current.payloadDigest===proof.payloadDigest&&current.messageId===proof.messageId
         &&checkExactOwnerProof(current)===true;
    });
  }

  function previewLegacyRecurring({requestId,binding,armId,ordinal,expiry,expectedText,transcript,transportHold,originalClaimAt,receiptKind}={}){
    const {entry,reliable}=ledger.status(requestId);
    const already=entry?.state==='accepted'&&typeof transcript?.rows?.[0]?.id==='string'&&entry.recurringReceipt===hash(transcript.rows[0].id);
    if(!reliable||(!already&&entry?.state!=='dispatching')||!dotsProviderId||entry.providerId!==dotsProviderId||entry.dispatchAttempts!==1||
      !entry.recurring||(!already&&entry.recurringReceipt)||entry.recurringClosed||
      typeof binding?.url!=='string'||!/^https:\/\/chatgpt\.com\/dots\/[A-Za-z0-9_-]+~[A-Za-z0-9_-]+$/.test(binding.url)||
      !Number.isSafeInteger(binding.tabId)||binding.tabId!==entry.targetId||hash(binding.url)!==entry.recurring.targetKey||
      armId!==entry.recurring.grantId||ordinal!==entry.recurring.ordinal||expiry!==entry.recurring.expires||
      transcript?.complete!==true||transcript.url!==binding.url||!Array.isArray(transcript.rows)||transcript.rows.length!==1||
      typeof expectedText!=='string'||expectedText.length<1||expectedText.length>16000)return null;
    const recurringV2=receiptKind==='recurring-v2';
    if(receiptKind!==undefined&&!recurringV2)return null;
    const reservedAt=Date.parse(already?originalClaimAt:entry.at), horizon=Math.min(reservedAt+(recurringV2?60000:15000),expiry);
    if(!Number.isFinite(reservedAt)||transportHold?.origin!=='automatic'||
       !/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(transportHold.id||'')||
       !Number.isSafeInteger(transportHold.at)||transportHold.at>reservedAt||reservedAt-transportHold.at>250||
       transcript.from>reservedAt||transcript.to<horizon||
       !Number.isSafeInteger(transcript.from)||!Number.isSafeInteger(transcript.to)||transcript.to>Date.now())return null;
    const row=transcript.rows[0], normalize=s=>s.replace(/\s+/gu,' ').trim();
    if(row?.role!=='user'||typeof row.id!=='string'||!row.id.trim()||row.id.length>300||
      !Number.isSafeInteger(row.at)||row.at<reservedAt||row.at>=horizon||
      typeof row.text!=='string'||row.text.length>16000||normalize(row.text)!==normalize(expectedText))return null;
    if(recurringV2){
      const anchor=transcript.anchor, room=anchor?.roomId;
      const prior=ledger.status(anchor?.requestId);
      if(!/^[A-Za-z0-9_-]{16,100}$/.test(room)||room!==row.roomId||
        !prior.reliable||prior.entry?.state!=='accepted'||prior.entry.recurring?.targetKey!==entry.recurring.targetKey||
        typeof anchor.messageId!=='string'||!anchor.messageId.startsWith(room+'~'+room+'~CalpicoMessage~')||
        !/^Sentinel_[a-f0-9]{32}$/.test(anchor.messageId.split('~').at(-1))||
        prior.entry.recurringReceipt!==hash(anchor.messageId)||Date.parse(prior.entry.at)>=reservedAt||
        !row.id.startsWith(room+'~'+room+'~CalpicoMessage~')||
        !/^Sentinel_[a-f0-9]{32}$/.test(row.id.split('~').at(-1))||
        !row.text.startsWith('NovaWatch delivery reference: '+transportHold.id+' | ')||
        (entry.recurring.payloadDigest&&entry.recurring.payloadDigest!==hash(normalize(expectedText))))return null;
    }
    return Object.freeze({requestId,messageId:row.id,targetKey:entry.recurring.targetKey,armId,ordinal,expiry,
      holdId:transportHold.id,holdAt:transportHold.at,reservedAt,observedAt:row.at,payloadDigest:hash(normalize(expectedText))});
  }

  async function settleLegacyRecurring(input,checkExactOwnerProof){
    if(typeof checkExactOwnerProof!=='function')return false;
    const proof=previewLegacyRecurring(input);
    return !!proof&&confirmRecurring(proof.requestId,proof.messageId,()=>checkExactOwnerProof(proof)===true);
  }


  async function releaseLegacyTransport(proof,{checkExactOwnerProof,compareAndRelease}={}){
    if(typeof checkExactOwnerProof!=='function'||typeof compareAndRelease!=='function'||
       !proof||typeof proof.messageId!=='string'||typeof proof.holdId!=='string')return false;
    const original=ledger.status(proof.requestId);
    const e=original.entry;
    if(!original.reliable||e?.state!=='accepted'||!dotsProviderId||e.providerId!==dotsProviderId||!e.recurring||
       e.dispatchAttempts!==1||e.recurringClosed||e.recurringReceipt!==hash(proof.messageId)||
       e.recurring.targetKey!==proof.targetKey||e.recurring.grantId!==proof.armId||
       e.recurring.ordinal!==proof.ordinal||e.recurring.expires!==proof.expiry||
       checkExactOwnerProof(proof)!==true)return false;
    // Only the existing transport owner may compare-and-release the captured
    // automatic hold. The original durable receipt is never undone on failure.
    return (await compareAndRelease({id:proof.holdId,at:proof.holdAt,origin:'automatic'}))===true;
  }


  async function closeRecurringWithoutGesture(requestId,checkedByOwner,code){
    const prior=ledger.status(requestId);
    if(!prior.reliable||!prior.entry?.recurring||prior.entry.recurringReceipt||prior.entry.recurringClosed||
      checkedByOwner!==true)return false;
    try{return (await ledger.record(requestId,'failed',{recurringClosed:true,...(code==='staged-send-not-clicked'?{code}:{})}))?.recurringClosed===true;}
    catch{return false;}
  }

  async function observe(payload = {}, meta = {}) {
    const requestId = String(payload.requestId || '').trim();
    if (!requestId) return null;
    if (payload.type === 'prompt_accepted' || payload.type === 'prompt_dispatched') {
      return ledger.record(requestId, 'accepted', meta);
    }
    if (payload.type === 'response_partial') {
      return ledger.record(requestId, 'responding', meta);
    }
    if (payload.type === 'response_final') {
      return ledger.record(requestId, 'completed', meta);
    }
    if (payload.type === 'error' && ledger.entry(requestId)) {
      const code = payload.code || 'ERROR';
      const recorded = await ledger.record(requestId, 'failed', { ...meta, code });
      if (failurePolicy.policyFor(code).action === 'incident') {
        incidents.record({
          code, message: payload.message || '', requestId,
          source: meta.targetClassId || 'provider',
          evidence: { ledgerState: recorded?.state || 'failed', providerId: meta.providerId || null, targetId: meta.targetId || null }
        });
      }
      return recorded;
    }
    return null;
  }

  async function markFailed(requestId, code = 'ERROR', meta = {}) {
    const id = String(requestId || '').trim();
    if (!id || !ledger.entry(id)) return null;
    return ledger.record(id, 'failed', { ...meta, code });
  }

  function query(requestId) {
    return ledger.status(requestId);
  }

  function recordIncident(input) {
    return incidents.record(input);
  }

  function diagnostics() {
    return { turnLedger: ledger.stats(), incidents: incidents.stats() };
  }

  return { beforeDispatch, observe, markFailed, query, recordIncident, diagnostics, claimRecurring, confirmRecurring, previewArchivedRecurring, settleArchivedRecurring, previewLegacyRecurring, settleLegacyRecurring, releaseLegacyTransport, closeRecurringWithoutGesture };
}

module.exports = { createServerDurability };
