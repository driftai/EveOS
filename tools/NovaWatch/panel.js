'use strict';
const el = id => document.getElementById(id);
let busy = false, first = true, sendState = null, dirty = false, editRevision;
function showManualSend(){
  const saved=sendState?.continuationMessage, changed=typeof saved==='string'&&el('message').value!==saved;
  el('send-now').disabled=sendState?.sendEnabled!==true||changed;
  el('send-reviewed').hidden=sendState?.manualReviewRequired!==true;
  el('send').textContent=sendState?.sendEnabled===true
    ?changed?'Save the edited message before sending.':'Send Now sends the saved message to the locked chat. It does not wait for inactivity.'
    :'Send Now is unavailable. '+(sendState?.sendHold??'No manual send is armed.');
}
function show(s,revision) {
  if (first) {
    el('route').value = s.target.origin; first = false;
  }
  if(!dirty){
    el('threshold').value=s.inactivitySeconds; el('message').value=s.continuationMessage;
    el('continuation-mode').value=s.continuationMode;
    el('mission-hold').value=s.missionHold;
    editRevision=s.settingsRevision;
  }
  el('connection').textContent = s.bridgeConnected ? 'Nexus connected' + (s.exactTargetSelected ? ' · exact tab matched' : '') : 'Nexus not connected';
  const observation=s.monitoring&&s.exactTargetSelected?s.exactObservation:null;
  const cue=s.webBrowserCue;
  const evidence=s.activityEvidence;
  const names={desktopPen:'desktop pen',desktopThinking:'desktop Thinking',websiteBrowser:'Using browser',websiteTyping:'website typing'};
  const positive=evidence?.positives.map(key=>names[key]).filter(Boolean)??[];
  const describe=c=>c?(c.state==='not-observed'?'not seen':c.state==='present'?'seen':'unavailable')
    +(Number.isFinite(c.ageMs)?' / '+Math.floor(c.ageMs/1000)+'s ago':'')
    +(c.observedForMs>0?' / span '+Math.floor(c.observedForMs/1000)+'s':''):'unavailable';
  const showEvidence=s.monitoring&&s.target.origin==='web';
  el('evidence-summary').textContent=showEvidence
    ? (positive.length?'Seen: '+positive.join(' + '):'No positive cue. Activity unknown.'):'';
  el('web-browser-cue').textContent=showEvidence
    ? 'Website: browser '+describe(cue)+' · typing '+describe(s.webTypingCue):'';
  const thinking=evidence?.sensors.desktopThinking, thinkingHeadline=s.state==='unknown'&&thinking?.state==='present';
  const webHeadline=s.state==='unknown'&&cue?.state==='present';
  const overlay=s.desktopOverlay?.state, overlayHeadline=overlay==='visible'&&s.state==='unknown';
  const indicators=s.desktopOverlay?.indicators, pen=indicators?.pen;
  const part=key=>indicators?.[key]?.state==='present'?'detected':'unavailable';
  el('state').textContent = !s.monitoring?'Monitoring off':observation?.busy?'Responding':pen?.state==='present'&&s.state==='unknown'?'Pen icon detected':thinkingHeadline?'Thinking label visible':webHeadline?'Browser cue visible':overlayHeadline?'Computer Use overlay visible'
    :s.state==='unknown'&&observation?'No visible activity':s.state.replaceAll('-', ' ');
  el('reason').textContent = observation?.busy?'The locked chat shows visible response activity.'
    :pen?.state==='present'&&s.state==='unknown'?'The Nova pen was visible in the latest desktop check.'
    :thinkingHeadline?'The desktop overlay displays Thinking; that label is not verified runtime state.'
    :webHeadline?'The locked chat displays Using browser. That label does not verify execution or completion.'
    :overlayHeadline?'Windows detected a ChatGPT Computer Use overlay. It does not identify a Nova turn.'
    :observation&&s.state==='unknown'?'The latest check saw no visible web activity; the turn may still be running.':s.reason;
  el('desktop-sensor').textContent = !overlay ? '' : overlay==='visible' ? 'Desktop sensor: overlay observed.'
    : overlay==='not-observed' ? 'Desktop sensor: overlay not seen. This does not mean the turn ended.' : 'Desktop sensor: no fresh window observation.';
  el('desktop-indicators').textContent = !overlay ? '' : 'Ghost: '+part('ghost')+' · Nova nameplate: '+part('nameplate')+' · Pen: '+part('pen')
    + (Number.isFinite(s.desktopOverlay.ageMs)?' · checked '+Math.floor(s.desktopOverlay.ageMs/1000)+'s ago':'')
    + (thinking?' · Thinking '+describe(thinking):'')
    + (pen&&Number.isFinite(pen.observedForMs)?' · pen state '+Math.floor(pen.observedForMs/1000)+'s':'');
  const quiet=s.inactivityDecision?.quietMs;
  el('timer').textContent=Number.isFinite(quiet)
    ? 'Observed web quiet: '+Math.floor(quiet/1000)+' s (not confirmed idle).'
    : 'No continuous quiet observation.';
  const reset=s.lastQuietReset;
  const resetLabels={'positive-activity':'activity detected','web-sample-expired':'exact web sample expired',
    'web-sampling-gap':'gap between exact web samples','web-observation-unavailable':'exact web observation unavailable',
    'web-observation-epoch-changed':'web observation restarted','web-context-unavailable':'web context unavailable'};
  el('quiet-reset').textContent=reset?'Last countdown reset: '+(resetLabels[reset.code]||reset.code.replaceAll('-',' '))
    +(reset.detail?' ('+reset.detail+')':'')+' at '+new Date(reset.at).toLocaleTimeString():'No countdown reset recorded yet.';
  el('verified-idle').textContent='Verified inactivity: not established';
  el('primed').textContent=(s.inactivityDecision?.review?'Review primed':'Review not primed')+' / '+s.inactivitySeconds+' s of observed quiet';
  const armed=['armed','attempting'].includes(s.automaticQualification?.phase);
  el('heuristic-eligibility').textContent=s.inactivityDecision?.review
    ? (armed?'Review threshold met. The separate recurring timer and send safeguards still apply.':'Quiet threshold met for review only; no attempt is armed.')
    : 'Quiet threshold not met. Verified inactivity remains unestablished.';
  showRecurring(s.recurring,revision);
  sendState=s;showManualSend();
  const adjudication=s.inactivityDecision;
  const inspect=s.monitoring&&s.target.origin==='web'&&adjudication?.code!=='monitor-off'&&!!adjudication;
  el('inspection').hidden=!inspect;
  if(inspect){
    const notices={
      'quiet-review-only':'Review suggested: quiet reached the threshold, but inactivity is not verified.',
      'positive-activity':'Hold: at least one activity cue is present.',
      'provider-hold':'Hold: the provider or turn is blocked, paused, complete, or disconnected.',
      'draft-present':'Hold: an existing draft may be present. Preserve it.',
      'target-unverified':'Hold: the exact web target is not verified.',
      'review-off':'Quiet review off. Send Now remains independent.',
      'delivery-hold':'Hold: a message delivery is pending or uncertain.',
      'mission-paused':'Hold: mission paused in settings.',
      'mission-blocked':'Hold: mission marked blocked in settings.',
      'mission-complete':'Hold: mission marked complete in settings.',
      'activity-unverified':'Hold: the current turn status is not verified.'};
    const notice=notices[adjudication.code]||'Hold: activity unknown.';
    if(el('inspection-status').textContent!==notice)el('inspection-status').textContent=notice;
  }
  el('start').disabled = s.monitoring; el('stop').disabled = !s.monitoring; el('route').disabled = s.monitoring;
}
async function update(path, body) {
  if (busy) return;
  busy = true;
  const revision=controlRevision;
  try {
    const response = await fetch(path, body ? {method:'POST', headers:{'Content-Type':'application/json'},body:JSON.stringify(body)} : {});
    const result = await response.json();
    if (!response.ok) throw Error(result.error);
    if(path==='/api/settings')dirty=false;
    show(result,revision);
    if (body) el('feedback').textContent = 'Applied.';
  } catch (error) { el('feedback').textContent = error.message; }
  finally { busy = false; }
}
for(const id of ['message','threshold','continuation-mode','mission-hold'])el(id).addEventListener('input',()=>{dirty=true;showManualSend();});
el('send-reviewed').onclick=event=>{if(event.isTrusted)update('/api/send-now/reviewed',{reviewed:true});};
el('send-now').onclick=async event=>{
  if(!event.isTrusted||busy||el('send-now').disabled)return;
  busy=true; el('send-now').disabled=true;
  try{
    const response=await fetch('/api/send-now',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({manual:true})});
    const result=await response.json();
    el('feedback').textContent=result.outcome==='accepted'?'Message delivery confirmed.'
      : result.outcome==='uncertain'?'Delivery unknown. Check the locked chat; do not retry.'
      : result.reason??'Message not submitted.';
  }catch{el('feedback').textContent='Delivery unknown. Check the locked chat; do not retry.';}
  finally{busy=false;}
};
let recurringDirty=new Set(),rBusy=false,rVersion,startRefresh,awaitingOwner=null;
const rInputs={thresholdSeconds:'recurring-threshold',durationMinutes:'recurring-duration',attemptLimit:'recurring-budget',attemptCeiling:'recurring-ceiling',message:'recurring-message'};
const hasTechnicalDeliveryHold=r=>r?.deliveryDisposition==='unresolved'||r?.phase==='uncertain';
const technicalDeliveryNotice='Technical delivery hold: reconcile the previous send without retrying it. Windows approval cannot clear this hold.';
let controlRevision=0;
function showRecurring(r,revision=controlRevision){
  if(!r||revision!==controlRevision)return;
  el('auto-setting').textContent=hasTechnicalDeliveryHold(r)
    ?'Automatic sending is off. Delivery unresolved. No retry.'
    :r.productionSending?'Recurring authorization active. Quiet is not verified inactivity.'
    :'Recurring automatic sending is off.'+(r.missionState==='unfinished'?' Mission unfinished.':'');
  if(awaitingOwner){
    if(r.pendingOwner)awaitingOwner.seenPending=true;
    else if(awaitingOwner.seenPending||r.scopeVersion!==awaitingOwner.version){
      const start=awaitingOwner.action==='start-mission';
      const approved=start?r.productionSending===true:r.phase==='off'&&r.ownerHold===false;
      if(approved&&start&&JSON.stringify(missionDraft())===awaitingOwner.draft)recurringDirty.clear();
      el('recurring-feedback').textContent=approved?(start?'Mission authorized. Sending waits for a fresh, clear composer check.':'Owner hold resolved. Automatic sending remains off.'):'Owner request closed. Check the current mission state before retrying.';
      awaitingOwner=null;
    }
  }
  if(!recurringDirty.size)rVersion=r.scopeVersion;
  el('recurring-state').textContent=r.phase+': '+r.reason+' · '+r.allocatedAttempts+' allocated · '+r.attemptsUsed+' consumed · '+r.remainingAttempts+' remaining · '+r.authorizedMaxAttempts+' authorized maximum'
    +(r.deliveryDisposition==='unresolved'&&r.phase!=='uncertain'?' | Technical delivery hold; no retry':'')+(r.mission?' · '+r.mission:'')+(r.expires?' · expires '+new Date(r.expires).toLocaleTimeString():'');
  for(const [key,id] of Object.entries(rInputs))if(!recurringDirty.has(key))el(id).value=r.settings[key];
  if(Number.isFinite(r.quietRemainingSeconds))el('recurring-state').textContent+=' · '+r.quietRemainingSeconds+' s until next attempt';
  el('allocation-history').textContent=(r.recentBudgetChanges||[]).map(item=>new Date(item.at).toLocaleTimeString()+' '+item.actor+' '+item.action+(item.to?' '+item.from+' → '+item.to:'')+' ('+item.reason+')').join(' | ')||'No budget changes in this runtime.';
  const deliveryHeld=hasTechnicalDeliveryHold(r);
  document.querySelector('[data-recurring="open-owner-dialog"]').hidden=!r.pendingOwner||(deliveryHeld&&!r.pendingRecovery);
  for(const [action,ready] of [['request-recovery',r.legacyRecoveryReady],['request-recovery-resume',r.legacyResumeReady]]){
    const button=document.querySelector('[data-recurring="'+action+'"]');
    if(button)button.hidden=!ready||r.pendingOwner;
  }
  if(r.resources?.remainingSeconds!==null&&r.resources){
    const rsc=r.resources;
    const brief=s=>Math.floor(s/60)+'m '+s%60+'s';
    el('recurring-resources').textContent='Remaining: '+brief(rsc.remainingSeconds)+' | elapsed: '+brief(rsc.elapsedSeconds)+
      (r.approachingLimit?' | Approaching an authorization or allocation limit. Extend only if work remains.':'');
  }else el('recurring-resources').textContent='';
  if(r.pendingOwner&&!deliveryHeld)el('recurring-state').textContent+=' · awaiting local Windows approval';
  if(typeof r.ownerConfigured==='boolean'){
    for(const button of document.querySelectorAll('[data-recurring]'))button.disabled=button.dataset.recurring==='emergency-stop'? !(r.productionSending||r.allocationOpen||r.pendingOwner) : !r.ownerConfigured||(button.dataset.recurring==='allocate'&&!r.allocationOpen)||(button.dataset.recurring==='request-extension'&&(!r.resources?.extensionOpen||r.pendingOwner))||(button.dataset.recurring==='start-mission'&&(deliveryHeld||!r.liveAvailable||r.productionSending||r.allocationOpen||r.deliveryInFlight||r.pendingOwner));
    el('recurring-control-note').textContent=deliveryHeld
      ?(r.phase==='expired'?'Authorization ended. The previous delivery must still be verified before a new mission can start. No retry.':r.legacyResumeReady?'Original delivery settled. Resume requires a separate Windows approval and a full timer interval.':technicalDeliveryNotice)+(r.ownerPaused?' Drift’s pause also remains in effect.':'')
      :r.ownerConfigured
      ?(r.liveAvailable?(r.phase==='expired'?'Authorization ended. Start Mission requests fresh Windows approval.':'Local owner controls active. Eve advises through chat; Drift approves mission starts.'):'Local owner controls available. Recurring delivery is not admitted.')
      :'Recurring settings are shown for preview. Saving and delegation await owner authentication; automatic delivery is locked.';
  }
}
for(const [key,id] of Object.entries(rInputs))el(id).addEventListener('input',()=>recurringDirty.add(key));
function missionDraft(){
  return {mission:el('recurring-mission').value.trim(),confirmSilentWorkRisk:el('recurring-risk').checked,
    settings:Object.fromEntries(Object.entries(rInputs).map(([k,id])=>[k,k==='message'?el(id).value:Number(el(id).value)]))};
}
for(const button of document.querySelectorAll('[data-recurring]'))button.onclick=async e=>{
  if(!e.isTrusted||rBusy)return;
  const action=button.dataset.recurring,reason=el('recurring-reason').value, key=el('recurring-key').value.trim();
  const body=action==='emergency-stop'?{action}:{action,reason,expectedVersion:rVersion}; el('recurring-issued-key').textContent='';
  if(action==='start-mission'){
    if(startRefresh)return;
    const draft=missionDraft(),feedback=el('recurring-feedback');
    if(!draft.mission||draft.mission.length>120){feedback.textContent='Enter a mission name (up to 120 characters).';return;}
    if(!draft.confirmSilentWorkRisk){feedback.textContent='Check the box acknowledging that quiet does not prove Nova has stopped.';return;}
    const refresh=new AbortController();
    startRefresh=refresh;
    const timeout=setTimeout(()=>refresh.abort(),3500);
    try{
      feedback.textContent='Refreshing mission settings…';
      const response=await fetch('/api/status',{cache:'no-store',signal:refresh.signal});
      const fresh=(await response.json()).recurring;
      if(startRefresh!==refresh)return;
      if(!response.ok||!Number.isSafeInteger(fresh?.scopeVersion))throw Error('Could not refresh mission settings. No request was sent.');
      if(hasTechnicalDeliveryHold(fresh))throw Error(technicalDeliveryNotice);
      if(fresh.productionSending||fresh.allocationOpen||fresh.pendingOwner)
        throw Error('Stop the current automatic mission or pending approval before starting another.');
      if(!fresh.liveAvailable||!fresh.ownerConfigured)throw Error('NovaWatch is not ready to request a mission start.');
      if(JSON.stringify(missionDraft())!==JSON.stringify(draft)||key!==el('recurring-key').value.trim())
        throw Error('The form changed while refreshing. Click Start Mission again to use your latest edits.');
      Object.assign(body,draft,{action:'request-start',expectedVersion:fresh.scopeVersion});
    }catch(error){
      if(startRefresh===refresh)feedback.textContent=error.name==='AbortError'
        ?'Settings refresh timed out. No request was sent.':error.message;
      return;
    }finally{clearTimeout(timeout);if(startRefresh===refresh)startRefresh=null;}
    delete body.reason;
  }else if(startRefresh){
    startRefresh.abort();
    startRefresh=null;
  }
  rBusy=true;
  if(action==='open-owner-dialog'){delete body.expectedVersion;delete body.reason;}
  if(action==='resolve'){
    try{const response=await fetch('/api/status',{cache:'no-store'});const fresh=(await response.json()).recurring;
      if(!response.ok||!Number.isSafeInteger(fresh?.scopeVersion))throw Error('Could not refresh owner hold. No request was sent.');
      body.expectedVersion=fresh.scopeVersion;
      if(!key)body.action='request-resolve';
    }catch(error){el('recurring-feedback').textContent=error.message;rBusy=false;return;}
  }
  if(action==='request-recovery'||action==='request-recovery-resume'){delete body.reason;}
  if(action==='allocate')body.attempts=Number(el('recurring-allocate').value);
  if(action==='request-extension'){
    delete body.reason;
    body.additionalMinutes=Number(el('recurring-extra-minutes').value);
    body.additionalAttempts=Number(el('recurring-extra-attempts').value);
  }
  if(action==='select-mission')body.mission=el('recurring-mission').value;
  if(action==='set')body.settings=Object.fromEntries([...recurringDirty].map(k=>[k,k==='message'?el(rInputs[k]).value:Number(el(rInputs[k]).value)]));
  if(action==='enable'){body.confirmSilentWorkRisk=el('recurring-risk').checked;el('recurring-risk').checked=false;}
  if(['blocked','complete'].includes(action)){body.action='hold';body.state=action;}
  if(['delegate','revoke'].includes(action)){body.delegate=el('recurring-delegate').value;
    if(action==='delegate'){body.minutes=Number(el('recurring-delegate-minutes').value);body.permissions=['adjust','pause','disable','report','allocate'];}}
  try{
    const response=await fetch('/api/recurring/control',{method:'POST',headers:{'Content-Type':'application/json',...(key&&body.action!=='request-start'?{Authorization:'Bearer '+key}:{})},body:JSON.stringify(body)});
    const r=await response.json();if(!response.ok)throw Error(r.error);
    if(r.noHold){el('recurring-feedback').textContent='No owner hold to resolve. Start Mission can wait safely for the locked composer.';return;}
    if(r.pendingOwner&&!r.settings){
      if(action==='start-mission'||body.action==='request-resolve'){
        const open=await fetch('/api/recurring/control',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:'open-owner-dialog'})});
        if(!open.ok){const detail=await open.json();throw Error((detail.error||'Windows confirmation unavailable')+'. Use Approve on this PC or the owner helper.');}
        awaitingOwner={action:action==='start-mission'?'start-mission':'resolve',version:body.expectedVersion,draft:JSON.stringify(missionDraft()),seenPending:false};
        el('recurring-feedback').textContent='Review the Windows confirmation and click Approve. No automatic sending until approved.';return;
      }
      el('recurring-feedback').textContent=action==='open-owner-dialog'
        ?'Review the Windows confirmation and click Approve. If no window opens, check the taskbar.'
        :action==='request-extension'?'Extension requested. Click Approve on this PC before the request or mission expires. The current limits are unchanged.':'Request saved. Click Approve on this PC within two minutes. Automatic sending is still off.';
      return;
    }
    if(action==='set')recurringDirty.clear();
    showRecurring(r,++controlRevision); el('recurring-feedback').textContent=action==='start-mission'?'Mission started.':'Applied to recurring settings.';
    if(r.delegationToken)el('recurring-issued-key').textContent='Give this key only to '+body.delegate+': '+r.delegationToken;
  }catch(error){el('recurring-feedback').textContent=error.message;}finally{rBusy=false;}
};
el('start').onclick=()=>update('/api/monitor',{armed:true,route:el('route').value});
el('stop').onclick=()=>update('/api/monitor',{armed:false});
el('settings').onsubmit=e=>{ e.preventDefault(); update('/api/settings',{inactivitySeconds:Number(el('threshold').value),continuationMessage:el('message').value,continuationMode:el('continuation-mode').value,missionHold:el('mission-hold').value,settingsRevision:editRevision}); };
el('copy').onclick=async()=>{try {await navigator.clipboard.writeText(el('message').value); el('feedback').textContent='Copied.';} catch {el('feedback').textContent='Select the message to copy it.';}};
update('/api/status'); setInterval(()=>update('/api/status'),2000);

let preview=null,previewBusy=false,previewUrls=[];
function previewRequest(action,token,keepalive=false){
  return fetch('/api/preview',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify(token?{action,token}:{action}),keepalive,cache:'no-store'}).then(async r=>{
      const body=await r.json();if(!r.ok)throw Error(body.error||'Preview unavailable.');return body;
    });
}
function clearPreviewFrames(){
  for(const url of previewUrls) URL.revokeObjectURL(url);
  previewUrls=[];
  el('preview-frames').replaceChildren();
}
function endPreview(requestStop=false,description='Preview ended. No image was saved.'){
  const prior=preview;
  preview=null;
  clearPreviewFrames();el('preview-panel').hidden=true;el('preview-toggle').setAttribute('aria-expanded','false');
  el('preview-status').textContent=description;
  el('preview-toggle').textContent='Pen preview';
  if(requestStop&&prior)previewRequest('disable',prior.token,true).catch(()=>{});
}
function showPreview(data){
  clearPreviewFrames();
  if(!data)return;
  for(const [name,sample] of Object.entries(data)){
    const head=document.createElement('h3');head.textContent=name==='app'?'ChatGPT app region':'Cursor overlay';
    const details=document.createElement('p');details.className='capture-details';
    const val=x=>x==null?'—':Array.isArray(x)?x.join(', '):typeof x==='object'?Object.entries(x).map(([k,v])=>k+' '+(v??'—')).join(', '):String(x);
    details.textContent=Object.entries({Method:sample.method,'Sampled bounds':sample.actual,'Expected bounds':sample.expected,
      'Window bounds':sample.windowBounds,Scale:sample.scale,Dimensions:sample.dimensions,Observed:sample.timestamp,
      Scores:sample.scores,MatchRegions:sample.matches,Thresholds:sample.thresholds,Result:sample.reason}).map(([k,v])=>k+': '+val(v)).join('\n');
    el('preview-frames').append(head,details);
    if(typeof sample.image==='string'&&sample.image.length<=175000&&/^[A-Za-z0-9+/=]+$/.test(sample.image)){
      const url=URL.createObjectURL(new Blob([Uint8Array.from(atob(sample.image),x=>x.charCodeAt(0))],{type:'image/jpeg'}));
      previewUrls.push(url);const img=document.createElement('img');img.src=url;img.alt=name+' actual matcher crop';
      el('preview-frames').append(img);
    }
  }
}
async function readPreview(){
  if(!preview||previewBusy)return;
  if(Date.now()>=preview.until){endPreview();return;}
  const token=preview.token; previewBusy=true;
  try{
    const r=await previewRequest('read',token);
    if(preview?.token!==token)return;
    el('preview-status').textContent='Local only · '+Math.max(0,Math.ceil((r.until-Date.now())/1000))+'s left'+(r.data?'':' · waiting for a fresh crop');
    showPreview(r.data);
  }catch(e){if(preview?.token===token)endPreview(false,e.message);}
  finally{previewBusy=false;}
}
el('preview-toggle').onclick=async()=>{
  if(preview){endPreview(true);return;}
  el('preview-toggle').disabled=true;
  try{
    preview=await previewRequest('enable');el('preview-toggle').textContent='Stop preview';
    el('preview-panel').hidden=false;el('preview-toggle').setAttribute('aria-expanded','true');await readPreview();
  }catch(e){el('preview-status').textContent=e.message;}
  finally{el('preview-toggle').disabled=false;}
};
addEventListener('pagehide',()=>{if(preview)endPreview(true);});
setInterval(readPreview,1500);

