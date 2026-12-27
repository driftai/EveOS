'use strict';
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const {Monitor,WEB_PROBE_MIN_MS} = require('./nexus.cjs');
const {createQuietReview}=require('./inactivity-decision.cjs');
const {manualSendNow}=require('./dispatch.cjs');
const {NEXUS_ROOT,DATA_DIR,ensureDataDir}=require('./paths.cjs');
const dataDir=ensureDataDir(process.env?.NOVAWATCH_DATA_DIR?path.resolve(process.env.NOVAWATCH_DATA_DIR):DATA_DIR);
const port = 9091, host = '127.0.0.1', origin = 'http://'+host+':'+port;
const monitor = new Monitor({dataDir});
const trace = require('./console-log.cjs').consoleTrace();
const {createDesktopOverlay,inspectIcon,measureChatContent,measureThinking,INTERVAL_MS}=require('./desktop-overlay.cjs');
const {runJson}=require(path.join(NEXUS_ROOT,'app-targets','winapp-runner.js'));
const {randomUUID,timingSafeEqual}=require('node:crypto');
let preview=null;
const activeWeb=()=>{const s=monitor.status();return s.monitoring&&s.exactTargetSelected&&s.target.origin==='web';};
function leaseId(){
  if(preview&&(!activeWeb()||Date.now()>=preview.until))preview=null;
  return preview?.token||null;
}
const webSnapshot=()=>{const s=monitor.status();return {browser:s.webBrowserCue,typing:s.webTypingCue};};
const desktop=createDesktopOverlay({runJson,inspect:inspectIcon,inspectApp:inspectIcon,measureContent:measureChatContent,webSnapshot,thinkingProbe:measureThinking,
  previewLease:leaseId,previewOutput:(token,data)=>{if(leaseId()===token){preview.data=data;preview.at=Date.now();}},iconChanged:(part,state)=>trace.line('Nova overlay '+part+': '+state+' (visual observation only).'),active:activeWeb,
  loss:reason=>trace.line('Pen observation unavailable ['+reason+'].'),
  changed:state=>trace.line('Desktop Computer Use overlay: '+state+' (not a Dots turn status).')});
const quietReview=createQuietReview();
const {createRecurring}=require('./recurring-mode.cjs');
const readWork=require('./qualification-wait.cjs').createQualificationWait({directory:dataDir});
const readOwnerAuthorization=()=>{try{return JSON.parse(fs.readFileSync(path.join(dataDir,'recurring-owner-authorization.json'),'utf8'));}catch{return null;}};
const readOwnerDigest=()=>readOwnerAuthorization()?.ownerDigest??null;
const {createRecurringEvidence}=require('./recurring-evidence.cjs');
const {createRecurringBridge}=require('./recurring-bridge.cjs');
const recurringEvidence=createRecurringEvidence({readStatus:()=>statusNow(),readBinding:()=>monitor.automaticBinding(),
  readDelivery:()=>monitor.automaticDelivery(),readRequest:()=>monitor.automaticRequestId()});
const readRecovery=require('./legacy-recovery.cjs').createRecoveryReader({directory:dataDir,nexusRoot:NEXUS_ROOT});
let settlingRecovery=null;
const currentRecovery=()=>readRecovery()||recurringBridge.legacyRecovery;
const recurringBridge=createRecurringBridge({monitor,evidence:recurringEvidence,current:t=>readOwnerAuthorization()?.productionAdmitted===true&&recurring.current(t),
  enabled:readOwnerAuthorization()?.productionAdmitted===true&&/^[0-9a-f]{64}$/.test(readOwnerDigest()||'')});
const recurring=createRecurring({
  owner:recurringBridge,readWork,
  verifyRecovery:record=>readRecovery()?.verifyRecovery(record)===true,
  verifySettledRecovery:record=>readRecovery()?.verifySettledRecovery(record),
  loadOwnerDigest:readOwnerDigest,
  audit:entry=>fs.appendFileSync(path.join(dataDir,'continuation-control-audit.jsonl'),JSON.stringify(entry)+'\n',{mode:0o600,flush:true})
});
const {createAutoMode}=require('./novawatch-auto-mode.cjs');
const auto=createAutoMode({directory:dataDir,monitor,status:()=>statusNow(),resetQuiet:()=>quietReview.reset('automatic-qualification-armed')});
let continuationMode='review', missionHold='none', settingsRevision=0;
const settingsNow=s=>({inactivitySeconds:s.inactivitySeconds,continuationMessage:s.continuationMessage,
  continuationMode,missionHold,settingsRevision,automaticSend:false,autoEnableAllowed:false,
  autoHold:'Verified execution and unfinished mission evidence are unavailable.',
  observation:{bridgePollMs:5000,webMinimumResampleMs:WEB_PROBE_MIN_MS,desktopPollMs:INTERVAL_MS,configurable:false}});
const statusNow=()=>{
  expireOwnerProposal();
  const binding=monitor.automaticBinding(),legacyRecovery=currentRecovery();
  if(legacyRecovery&&binding&&recurring.snapshot().phase==='off')recurring.restoreHeld(legacyRecovery.shape(binding));
  const s=monitor.status(), desktopOverlay=desktop.status();
  const indicators=desktopOverlay?.indicators;
  const pen=indicators?.pen;
  const sensors={
    desktopPen:{state:pen?.state??'unavailable',ageMs:desktopOverlay?.ageMs??null,observedForMs:pen?.observedForMs??null},
    desktopThinking:{state:indicators?.thinking?.state??'unavailable',ageMs:desktopOverlay?.ageMs??null,observedForMs:indicators?.thinking?.observedForMs??null},
    websiteBrowser:s.webBrowserCue,websiteTyping:s.webTypingCue};
  const positives=Object.keys(sensors).filter(key=>sensors[key].state==='present');
  const activityEvidence={positives,sensors};
  const delivery=monitor.automaticDelivery();
  const own=auto.ownsDelivery(delivery);
  const inactivityDecision=quietReview.read({...s,missionHold,manualDeliveryPending:own||(!delivery&&s.qualificationAutoRPC)?false:s.manualDeliveryPending},activityEvidence,continuationMode);
  return {...s,...settingsNow(s),desktopOverlay,activityEvidence,inactivityDecision,lastQuietReset:quietReview.lastReset(),automaticQualification:auto.view(),dashboardVersion:'operational-6.5-qualification-wait',qualificationWait:readWork()?.state??null,recurring:{...recurring.snapshot(),legacyRecoveryReady:!!legacyRecovery?.preview({binding,mission:recurring.snapshot()}),legacyReceiptTransportReady:monitor.verifiedReceiptV2===true,legacyResumeReady:monitor.verifiedReceiptV2===true&&!!legacyRecovery?.settledFor(binding)&&recurring.snapshot().phase==='uncertain'&&recurring.snapshot().expires>Date.now(),pendingRecovery:!!(ownerProposal?.recoverySettlement||ownerProposal?.recoveryResume),liveAvailable:recurringBridge.live&&monitor.recurringReady?.()===true,pendingOwner:!!ownerProposal&&ownerProposal.until>Date.now(),ownerConfigured:/^[0-9a-f]{64}$/.test(readOwnerDigest()||''),conversationControlAvailable:false}};
};
let traceTimer,desktopTimer,ownerProposal=null,ownerDialog=null,retiring=false,manualRequests=0;
const instance=randomUUID();
function closeOwnerDialog(){
  if(ownerDialog){ownerDialog.kill();ownerDialog=null;}
}
function expireOwnerProposal(){
  if(ownerProposal&&ownerProposal.until<=Date.now()){ownerProposal=null;closeOwnerDialog();}
}
function openOwnerDialog(id){
  const {execFile}=require('node:child_process');
  if(!process.env.SystemRoot)throw Error('Windows owner confirmation is unavailable.');
  const exe=path.join(process.env.SystemRoot,'System32','WindowsPowerShell','v1.0','powershell.exe');
  // Windows PowerShell must discover its own modules, not inherit PowerShell 7's module paths.
  const env={...Object.fromEntries(Object.entries(process.env).filter(([name])=>name.toLowerCase()!=='psmodulepath')),NOVAWATCH_DATA_DIR:dataDir};
  const child=execFile(exe,['-NoProfile','-STA','-WindowStyle','Hidden','-File',path.join(__dirname,'OPEN-OWNER-CONTROLS.ps1'),
    '-Action','approve-start','-Dialog','-ExpectedRequestId',id],{windowsHide:false,timeout:125000,env},error=>{
    if(ownerDialog!==child)return;
    ownerDialog=null;
    if(ownerProposal?.id===id){
      ownerProposal=null;
      trace.line('Windows approval ended without arming; request cleared.');
    }else if(error)trace.line('Windows owner confirmation failed; no automatic retry.');
  });
  ownerDialog=child;
}
const routes = new Map([['/', ['index.html','text/html']], ['/panel.js',['panel.js','text/javascript']], ['/style.css',['style.css','text/css']]]);
const server = http.createServer(async (req,res) => {
  res.setHeader('Cache-Control','no-store');
  res.setHeader('X-Content-Type-Options','nosniff');
  res.setHeader('Content-Security-Policy',"default-src 'self'; img-src 'self' blob:; frame-ancestors 'self' http://127.0.0.1:9088 http://localhost:9088 http://127.0.0.1:8765 http://localhost:8765 file:; base-uri 'none'; form-action 'none'");
  res.setHeader('Cross-Origin-Resource-Policy','same-origin');
  function json(code,value) {
    res.writeHead(code,{'Content-Type':'application/json; charset=utf-8'}).end(JSON.stringify(value));
  }
  if (req.headers.host !== host+':'+port) return json(403,{error:'Loopback host required'});
  if(retiring)return json(503,{error:'NovaWatch is restarting.'});
  if(req.method==='POST'&&req.url==='/internal/restart'){
    if(req.headers.origin!==undefined||req.headers['sec-fetch-site']!==undefined||
       req.headers['x-novawatch-restart']!==instance)return json(403,{error:'Use the local NovaWatch launcher.'});
    const s=statusNow(),r=s.recurring;
    if(manualRequests||s.manualDeliveryPending||r.deliveryInFlight||monitor.automaticDelivery()||
       ownerProposal?.until>Date.now()||ownerDialog||r.ownerPaused||
       s.missionHold!=='none'||!['unselected','unfinished'].includes(r.missionState)||
       !['off','expired','stopped'].includes(r.phase)||r.deliveryDisposition==='unresolved'||
       !['off','delivered','not-submitted'].includes(s.automaticQualification.phase))
      return json(409,{error:'Restart held: finish or reconcile the active mission, owner approval, or delivery first.'});
    retiring=true;
    clearInterval(traceTimer);clearInterval(desktopTimer);
    res.setHeader('Connection','close');
    console.log('NovaWatch is yielding to a new START.bat launch.');
    json(200,{instance});
    server.close();
    server.closeIdleConnections?.();
    setTimeout(()=>server.closeAllConnections?.(),150).unref();
    return;
  }
  expireOwnerProposal();
  const route = routes.get(req.url);
  if (req.method === 'GET' && route) {
    return res.writeHead(200, {'Content-Type':route[1]+'; charset=utf-8'}).end(fs.readFileSync(path.join(__dirname,route[0])));
  }
  if(req.method==='GET'&&req.url.startsWith('/api/recurring-authorization?')){
    const token=/^Bearer ([0-9a-f]{64})$/.exec(req.headers.authorization||'')?.[1];
    const query=new URLSearchParams(req.url.slice(req.url.indexOf('?')+1));
    const grant=recurringBridge.authorize(query,token);
    if(!grant)return json(403,{error:'No authorized exact recurring attempt'});
    const {token:privateToken,...result}=grant;
    return json(200,result);
  }
  if(req.method==='GET'&&req.url==='/api/qualification-evidence'){
    const binding=monitor.automaticBinding(),g=auto.active(),proof=/^Bearer ([0-9a-f]{64})$/.exec(req.headers.authorization||'')?.[1];
    if(!g||!binding||!proof||!timingSafeEqual(Buffer.from(g.token),Buffer.from(proof)))return json(403,{error:'No authorized qualification'});
    const s=statusNow(),delivery=monitor.automaticDelivery();
    return json(200,{monitoring:s.monitoring,targetLocked:s.targetLocked,exactTargetSelected:s.exactTargetSelected,
      bridgeConnected:s.bridgeConnected,qualificationBinding:binding,qualificationArmId:g.id,settingsRevision:s.settingsRevision,
      exactObservationEpoch:s.exactObservationEpoch,continuationMessage:s.continuationMessage,inactivitySeconds:s.inactivitySeconds,
      missionHold:s.missionHold,continuationMode:s.continuationMode,qualificationReadAt:Date.now(),exactObservationAgeMs:s.exactObservationAgeMs,
      inactivityDecision:s.inactivityDecision,qualificationDeliveryId:auto.ownsDelivery(delivery)?delivery.id:null,
      sendEnabled:s.sendEnabled||(!delivery&&s.qualificationAutoRPC&&s.manualPreflight==='preflight-ready'),
      manualDeliveryPending:!!delivery||s.qualificationManualRPC,manualReviewRequired:s.manualReviewRequired});
  }
  if(req.method==='GET'&&req.url==='/api/recurring/pending'){
    const key=/^Bearer ([0-9a-f]{64})$/.exec(req.headers.authorization||'')?.[1],digest=readOwnerDigest();
    if(!key||!digest||!/^[a-f0-9]{64}$/.test(digest)||!timingSafeEqual(Buffer.from(require('./recurring-mode.cjs').hash(key)),Buffer.from(digest)))
      return json(403,{error:'Use the Windows owner helper to review the pending start.'});
    if(!ownerProposal||ownerProposal.until<=Date.now())return json(404,{error:'Click Start Mission in NovaWatch to create a fresh request.'});
    return json(200,{id:ownerProposal.id,until:ownerProposal.until,mission:ownerProposal.body.mission,target:ownerProposal.binding.url,settings:ownerProposal.body.settings,extension:ownerProposal.extension,recoverySettlement:ownerProposal.recoverySettlement,recoveryResume:ownerProposal.recoveryResume,resolveHold:ownerProposal.resolveHold,remaining:recurring.snapshot().remainingAttempts,expires:recurring.snapshot().expires});
  }
  if (req.method === 'GET' && req.url === '/api/settings') return json(200,settingsNow(monitor.status()));
  if(req.method==='GET'&&req.url==='/api/recurring-recovery-authority'){
    if(req.headers.origin)return json(403,{error:'Local owner bridge only'});
    const token=/^Bearer ([a-f0-9]{64})$/.exec(req.headers.authorization||'')?.[1];
    const proof=settlingRecovery?.authorize(token);
    const binding=monitor.automaticBinding();
    if(!proof||!binding||!['url','tabId','documentId','sessionId'].every(k=>proof.binding[k]===binding[k]))return json(403,{error:'No active exact recovery authority'});
    return json(200,proof);
  }
  if (req.method === 'GET' && req.url === '/api/status') {
    res.setHeader('X-NovaWatch-Instance',instance);
    res.setHeader('X-NovaWatch-Pid',String(process.pid));
    return json(200,statusNow());
  }
  if (req.method === 'GET' && req.url === '/api/desktop-history') {
    if(req.headers['sec-fetch-site'] && req.headers['sec-fetch-site'] !== 'same-origin') return json(403,{error:'Local inspection only'});
    return json(200,{samples:desktop.recent()});
  }
  if (req.method !== 'POST' || !['/api/monitor','/api/settings','/api/preview','/api/qualification/arm','/api/qualification/cancel','/api/recurring/control','/api/send-now','/api/send-now/reviewed'].includes(req.url)) return json(404,{error:'Not found'});
  if (req.headers.origin !== origin || req.headers['sec-fetch-site'] !== 'same-origin'
      || !/^application\/json(?:;|$)/i.test(req.headers['content-type'] || '')) return json(403,{error:'Use the local NovaWatch dashboard'});
  try {
    let raw = '';
    for await (const chunk of req) {
      raw += chunk;
      if (raw.length > 20000) return json(413,{error:'Settings too large'});
    }
    if(retiring)return json(503,{error:'NovaWatch is restarting.'});
    const body = JSON.parse(raw);
    if (!body || Array.isArray(body) || typeof body !== 'object') throw Error('Expected a settings object');
    if(req.url==='/api/send-now/reviewed'){
      if(Object.keys(body).length!==1||body.reviewed!==true)return json(400,{error:'Confirm you checked the exact chat.'});
      const done=await monitor.reviewManual();
      return done?json(200,statusNow()):json(409,{error:'Recheck the locked chat; the earlier send is still held.'});
    }
    if(req.url==='/api/recurring/control'){
      if(body.action==='emergency-stop'&&Object.keys(body).length===1){
        ownerProposal=null;closeOwnerDialog();recurring.interlock('Stopped from local dashboard');
        recurringBridge.cancel();
        trace.line('Recurring stopped from local dashboard.');
        return json(200,statusNow().recurring);
      }
      if(body.action==='open-owner-dialog'&&Object.keys(body).length===1){
        const binding=monitor.automaticBinding();
        if(!ownerProposal||ownerProposal.until<=Date.now()||!binding||
          !['url','tabId','documentId','sessionId'].every(k=>binding[k]===ownerProposal.binding[k]))
          return json(409,{error:'The request expired or the exact chat changed. Click Start Mission again.'});
        if(ownerDialog)return json(409,{error:'The Windows confirmation is already open.'});
        openOwnerDialog(ownerProposal.id);
        return json(202,{pendingOwner:true});
      }
      const token=/^Bearer ([0-9a-f]{64})$/.exec(req.headers.authorization||'')?.[1];
      if(body.action==='request-recovery'&&!token){
        const s=statusNow(),binding=monitor.automaticBinding();
        const recover=currentRecovery();
        if(settlingRecovery||!recover||!binding||!s.monitoring||!['uncertain','expired'].includes(s.recurring.phase)||s.recurring.deliveryDisposition!=='unresolved'||
           Object.keys(body).some(k=>!['action','expectedVersion'].includes(k))||
           body.expectedVersion!==s.recurring.scopeVersion||ownerProposal?.until>Date.now())
          return json(409,{error:'No exact legacy recovery request is ready.'});
        const recoverySettlement=recover.preview({binding,mission:s.recurring});
        if(!recoverySettlement)return json(409,{error:'Verified legacy receipt or exact transport hold is not available.'});
        ownerProposal={id:randomUUID(),until:Date.now()+120000,binding,recoverySettlement,recoveryOwner:recover,
          scopeVersion:s.recurring.scopeVersion,body:{mission:s.recurring.mission}};
        return json(202,{pendingOwner:true});
      }

      if(body.action==='request-recovery-resume'&&!token){
        const s=statusNow().recurring,binding=monitor.automaticBinding();
        const recover=readRecovery()?.settledFor(binding);
        if(monitor.verifiedReceiptV2!==true||!recover||s.ownerPaused||s.phase!=='uncertain'||s.expires<=Date.now()||
           Object.keys(body).some(k=>!['action','expectedVersion'].includes(k))||
           body.expectedVersion!==s.scopeVersion||ownerProposal?.until>Date.now())
          return json(409,{error:'No settled and unexpired mission is ready to resume.'});
        ownerProposal={id:randomUUID(),until:Math.min(Date.now()+120000,s.expires),binding,recoveryResume:true,
          body:{action:'resume-recovered',mission:s.mission},requestId:recover.requestId,scopeVersion:s.scopeVersion};
        return json(202,{pendingOwner:true});
      }
      if(body.action==='request-resolve'&&!token){
        const s=statusNow(),r=s.recurring,binding=monitor.automaticBinding(),e=recurringEvidence();
        if(r.deliveryDisposition==='unresolved'||r.phase==='uncertain'||r.deliveryInFlight||s.manualDeliveryPending)
          return json(409,{error:'Technical delivery hold. Reconcile the original send; owner resolution cannot clear it.'});
        if(r.missionState==='complete'||s.missionHold==='complete')return json(409,{error:'Completed mission cannot be resumed by resolving a hold.'});
        if(Object.keys(body).some(k=>!['action','reason','expectedVersion'].includes(k))||body.expectedVersion!==r.scopeVersion)
          return json(409,{error:'Refresh the mission settings before resolving a hold.'});
        if(!r.ownerHold&&s.missionHold==='none')return json(200,{noHold:true});
        if(!r.ownerConfigured||!binding||!e.exactScopeFresh||!e.providerClear||e.approvalPending||e.usageLimited||e.manualActivity||ownerProposal?.until>Date.now())
          return json(409,{error:'Wait for the exact locked chat, clear any actual provider hold, or finish the pending owner request.'});
        const reason=typeof body.reason==='string'&&body.reason.trim()?body.reason.trim():'Drift requested owner hold resolution';
        if(reason.length>200||/[\r\n]/.test(reason))return json(400,{error:'Enter a short reason for resolving the hold.'});
        ownerProposal={id:randomUUID(),until:Date.now()+120000,binding,scopeVersion:r.scopeVersion,settingsRevision,
          resolveHold:{phase:r.phase,reason:r.reason,missionHold:s.missionHold},
          body:{action:'resolve',reason,expectedVersion:r.scopeVersion,mission:r.mission}};
        return json(202,{pendingOwner:true});
      }
      if(body.action==='request-start'&&!token){
        const state=statusNow(),binding=monitor.automaticBinding();
        if(state.recurring.phase==='uncertain'||state.recurring.deliveryDisposition==='unresolved')
          return json(409,{error:'Technical delivery hold. Reconcile the existing attempt; Windows approval cannot clear it.'});
        if(!state.recurring.liveAvailable||!binding)return json(409,{error:'Start monitoring the exact Nova chat and wait for Nexus.'});
        if(state.recurring.productionSending||state.recurring.allocationOpen||state.recurring.deliveryInFlight||state.manualDeliveryPending)return json(409,{error:'Stop the current automatic mission before starting another.'});
        if(Object.keys(body).some(k=>!['action','mission','settings','confirmSilentWorkRisk','expectedVersion'].includes(k))||
          body.confirmSilentWorkRisk!==true||typeof body.mission!=='string'||!body.mission.trim()||body.mission.length>120||
          body.expectedVersion!==state.recurring.scopeVersion)return json(409,{error:'Refresh settings, enter a mission, and acknowledge observed quiet.'});
        const settings=require('./recurring-mode.cjs').configPatch(state.recurring.settings,body.settings);
        if(ownerProposal?.until>Date.now())return json(409,{error:'A start awaits local approval. Run the owner helper, or click Stop Automatic to cancel.'});
        ownerProposal={id:randomUUID(),until:Date.now()+120000,binding,
          body:{...body,action:'start-mission',reason:'Approved through the Windows owner helper',settings}};
        return json(202,{pendingOwner:true});
      }
      if(body.action==='request-extension'){
        const state=statusNow().recurring,binding=monitor.automaticBinding();
        const {additionalMinutes:m,additionalAttempts:n}=body;
        if(Object.keys(body).some(k=>!['action','additionalMinutes','additionalAttempts','expectedVersion'].includes(k))||
          body.expectedVersion!==state.scopeVersion||!state.resources?.extensionOpen||!state.liveAvailable||!binding)
          return json(409,{error:'Only an active, unexpired mission can request an extension.'});
        if(!Number.isSafeInteger(m)||!Number.isSafeInteger(n)||m<0||m>state.resources.additionalMinutesAvailable||
          n<0||n>state.authorizedMaxAttempts-state.allocatedAttempts||(!m&&!n))
          return json(400,{error:'Enter additional minutes or attempts within the approved ceiling.'});
        if(ownerProposal?.until>Date.now())return json(409,{error:'An owner request is already pending.'});
        const extension={additionalMinutes:m,additionalAttempts:n,expires:state.expires+m*60000,
          allocated:state.allocatedAttempts+n,consumed:state.attemptsUsed,ceiling:state.authorizedMaxAttempts};
        ownerProposal={id:randomUUID(),until:Math.min(Date.now()+120000,state.expires),binding,extension,
          body:{...body,action:'extend-mission',reason:'Extension approved through Windows owner helper',mission:state.mission}};
        return json(202,{pendingOwner:true});
      }
      if(body.action==='resume-recovered')return json(409,{error:'Recovered missions require the exact Windows recovery confirmation. Direct control cannot resume one.'});
      if(body.action==='extend-mission')return json(403,{error:'Use the Windows owner approval for this specific extension.'});
      if(['start-mission','enable'].includes(body.action))return json(409,{error:'Request this mission and approve it in the Windows owner confirmation.'});
      if(!token)return json(403,{error:'Use the Windows owner helper or enter an authorized key under Advanced Settings.'});
      if(body.action==='approve-recovery'){
        const digest=readOwnerDigest();
        if(!digest||!/^[0-9a-f]{64}$/.test(digest)||!timingSafeEqual(Buffer.from(require('./recurring-mode.cjs').hash(token)),Buffer.from(digest)))
          return json(403,{error:'Only the Windows owner can approve this recovery.'});
        const p=ownerProposal,binding=monitor.automaticBinding(),s=statusNow().recurring;
        if(!p?.recoverySettlement||p.id!==body.requestId||p.until<=Date.now()||
           Object.keys(body).some(k=>!['action','requestId'].includes(k))||
           !binding||!['url','tabId','documentId','sessionId'].every(k=>binding[k]===p.binding[k])||
           p.scopeVersion!==s.scopeVersion||!['uncertain','expired'].includes(s.phase)||s.deliveryDisposition!=='unresolved')
          return json(409,{error:'The exact recovery request expired or changed; no approval applied.'});
        const recover=currentRecovery();
        if(settlingRecovery||recover!==p.recoveryOwner)
          return json(409,{error:'Recovery evidence changed. Request a fresh owner approval.'});
        const current=recover?.preview({binding,mission:s});
        if(!current||JSON.stringify(current)!==JSON.stringify(p.recoverySettlement))
          return json(409,{error:'Verified receipt or technical hold changed; no approval applied.'});
        ownerProposal=null;
        let result; settlingRecovery=recover;
        try{result=await recover.settle({approved:p.recoverySettlement,binding,mission:s,approvalDeadline:p.until});}
        finally{settlingRecovery=null;}
        if(!result?.settled||!result?.holdReleased)return json(409,{error:'Recovery remains held. No new send was attempted.'});
        const latest=statusNow();
         if(latest.manualDeliveryPending!==false||!recurring.finishDeliverySettlement(p.scopeVersion))
           return json(409,{error:'Receipt recorded, but live hold did not reconcile. No send attempted.'});
         return json(200,{settled:true,holdReleased:true,automaticSending:false,remainingAttempts:s.remainingAttempts,expires:s.expires});
      }

      if(body.action==='approve-recovery-resume'){
        const p=ownerProposal,s=statusNow(),binding=monitor.automaticBinding(),e=recurringEvidence();
        if(monitor.verifiedReceiptV2!==true||!p?.recoveryResume||p.id!==body.requestId||p.until<=Date.now()||s.recurring.scopeVersion!==p.scopeVersion||
           Object.keys(body).some(k=>!['action','requestId'].includes(k))||
           !binding||!['url','tabId','documentId','sessionId'].every(k=>binding[k]===p.binding[k]))
          return json(409,{error:'Exact resume approval expired or changed.'});
        const result=recurring.command(token,{action:'resume-recovered',reason:'Approved exact recovered mission in Windows',
          requestId:p.requestId,expectedVersion:p.scopeVersion,confirmSilentWorkRisk:true},
          {...e,binding,exactEpoch:s.exactObservationEpoch,transportReady:s.recurring.liveAvailable});
        ownerProposal=null;
        return json(200,result);
      }
      let control=body;
      if(['approve-start','approve-resolve'].includes(body.action)){
        const digest=readOwnerDigest();
        if(!digest||!/^[0-9a-f]{64}$/.test(digest)||!timingSafeEqual(Buffer.from(require('./recurring-mode.cjs').hash(token)),Buffer.from(digest)))
          return json(403,{error:'Only the Windows owner can approve this start.'});
        const binding=monitor.automaticBinding();
        if(!ownerProposal||ownerProposal.recoverySettlement||ownerProposal.recoveryResume||!!ownerProposal.resolveHold!==(body.action==='approve-resolve')||ownerProposal.until<=Date.now()||ownerProposal.id!==body.requestId||
          !binding||!['url','tabId','documentId','sessionId'].every(k=>binding[k]===ownerProposal.binding[k]))
          return json(409,{error:'The request expired or the exact chat changed. Click Start Mission again.'});
        if(ownerProposal.extension&&ownerProposal.extension.consumed!==statusNow().recurring.attemptsUsed){
          ownerProposal=null;return json(409,{error:'Attempt allocation changed while approval was pending. Request the extension again.'});
        }
        if(ownerProposal.resolveHold&&(ownerProposal.scopeVersion!==statusNow().recurring.scopeVersion||ownerProposal.settingsRevision!==settingsRevision))
          return json(409,{error:'The owner hold changed. Request a fresh resolution.'});
        control={...ownerProposal.body};if(['extend-mission','resolve'].includes(control.action))delete control.mission;ownerProposal=null;
      }
      const s=statusNow(),e=recurringEvidence(),resolving=control.action==='resolve',clear=s.manualPreflight==='preflight-ready'&&s.missionHold==='none'&&
        (body.action!=='enable'||monitor.recurringReady?.()===true);
      const startWaiting=control.action==='start-mission'&&e.exactScopeFresh&&e.providerClear&&!e.approvalPending&&!e.usageLimited&&!e.pendingDelivery&&!e.manualActivity;
      const draftWait=startWaiting&&s.manualPreflight==='draft-present'&&s.exactObservation?.hasText===true;
      const composerWait=startWaiting&&s.manualPreflight==='context-unavailable';
      if(resolving&&(s.missionHold==='complete'||s.recurring.missionState==='complete'))return json(409,{error:'Completed mission cannot be resolved.'});
      try {
        const result=recurring.command(token,control,{transportReady:s.recurring.liveAvailable,binding:monitor.automaticBinding(),exactEpoch:s.exactObservationEpoch,
          providerClear:resolving||composerWait?e.providerClear:clear,draftClear:clear&&s.exactObservation?.hasText===false,
          approvalPending:resolving||composerWait?e.approvalPending:!clear,draftWait,composerWait,exactScopeFresh:e.exactScopeFresh,
          monitoring:s.monitoring===true,ownerMissionHold:s.missionHold!=='none',manualActivity:s.qualificationManualRPC===true,
          usageLimited:s.state==='usage-limit',pendingDelivery:s.manualDeliveryPending});
        if(resolving&&['paused','blocked'].includes(missionHold)){missionHold='none';settingsRevision++;quietReview.reset('owner-hold-resolved');}
        if(control.action==='start-mission')ownerProposal=null; if(['disable','pause','hold','revoke'].includes(body.action))recurringBridge.cancel(); return json(200,{...result,...statusNow().recurring});
      }catch(e){return json(e.message.startsWith('Authorized')?403:409,{error:e.message});}
    }
    if(req.url==='/api/qualification/arm')return json(409,{error:'Legacy one-attempt arming is disabled in the operational dashboard.'});
    if(req.url==='/api/qualification/cancel')return json(200,(auto.revoke(),statusNow()));
    if(req.url==='/api/send-now'){
      if(body.manual===true&&Object.keys(body).length===1){recurring.interlock('Manual Send Now chose this conversation');recurringBridge.cancel();}
      auto.revoke('Manual Send Now chosen.');
      quietReview.reset('manual-send');
      manualRequests++;
      let result;
      try{result=await manualSendNow(body,statusNow(),monitor.manualDispatch);}finally{manualRequests--;}
      quietReview.reset('manual-send');
      return json(result.outcome==='accepted'?200:409,result);
    }
    if(req.url==='/api/preview'){
      if(body.action==='enable'&&Object.keys(body).length===1){
        if(!activeWeb())return json(409,{error:'Start monitoring the locked web chat first.'});
        preview={token:randomUUID(),until:Date.now()+60000,data:null,at:null};
        desktop.probe();
        return json(200,{token:preview.token,until:preview.until});
      }
      if(!leaseId()||body.token!==preview.token)return json(403,{error:'Preview is off or expired.'});
      if(body.action==='disable'){preview=null;return json(200,{enabled:false});}
      if(body.action==='read')return json(200,{enabled:true,until:preview.until,data:Date.now()-preview.at<=8500?preview.data:null});
      return json(400,{error:'Unknown preview action'});
    }
    if (req.url === '/api/settings') {
      const {continuationMode:mode=continuationMode,missionHold:hold=missionHold,settingsRevision:expected,automaticSend=false,...patch}=body;
      if (Object.keys(patch).some(k=>!['inactivitySeconds','continuationMessage'].includes(k))) throw Error('Unknown or locked setting');
      if (automaticSend!==false) return json(409,{error:'Live automatic sending is locked off; no verified execution or mission source.'});
      if (!['off','review'].includes(mode)) throw Error('Invalid continuation mode');
      if (!['none','paused','blocked','complete'].includes(hold)) throw Error('Invalid mission hold');
      if (expected!==undefined&&expected!==settingsRevision) return json(409,{error:'Settings changed. Reload before saving.'});
      const before=monitor.status();
      monitor.configure(patch);
      if (mode!==continuationMode||hold!==missionHold||before.inactivitySeconds!==monitor.status().inactivitySeconds
        ||before.continuationMessage!==monitor.status().continuationMessage){
        auto.revoke('Settings changed.');recurring.interlock('Review or mission settings changed');recurringBridge.cancel();continuationMode=mode;missionHold=hold;settingsRevision++;quietReview.reset('settings-changed');
      }
      trace.line('Settings updated. Inactivity threshold: '+monitor.status().inactivitySeconds+'s.');
    } else if (body.armed === true) {preview=null;monitor.start(body.route);desktop.reset();quietReview.reset('monitor-started');}
    else if (body.armed === false) {auto.revoke('Monitoring stopped.');recurring.interlock('Monitoring stopped');recurringBridge.cancel();preview=null;monitor.stop();desktop.reset();quietReview.reset('monitor-off');}
    else throw Error('Expected an explicit monitoring state');
    const status = statusNow();
    trace.sample(status);
    return json(200,status);
  } catch (err) { return json(400,{error:err.message}); }
});
server.on('close',()=>{closeOwnerDialog();clearInterval(traceTimer);clearInterval(desktopTimer);monitor.stop();desktop.reset();});
server.listen(port,host,()=>{
  const hasRecovery=!!readRecovery();
  if(hasRecovery)monitor.start('web');
  trace.line('NovaWatch: '+origin+(hasRecovery?' (held recovery monitoring)':' (monitoring off)'));
  traceTimer = setInterval(()=>{trace.sample(statusNow());if(recurringBridge.live)void recurring.tick(recurringEvidence()).catch(()=>{recurring.interlock('Recurring integration stopped on error');recurringBridge.cancel();});},1000).unref();
  desktopTimer = setInterval(()=>{leaseId();desktop.probe();},INTERVAL_MS).unref();
});

