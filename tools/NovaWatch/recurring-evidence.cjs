'use strict';

// Adapt current exact observations for send safety, not to drive the timer.
const {decision}=require('./inactivity-decision.cjs');

function createRecurringEvidence({readStatus,readBinding,readDelivery=()=>null,readRequest=()=>null,steady=()=>performance.now()}){
  return function read({requestId=null,finalGesture=false}={}){
    const s=readStatus(), binding=readBinding(), delivery=readDelivery(), mono=steady();
    const scoped=s.monitoring===true&&s.bridgeConnected===true&&s.targetLocked===true&&s.exactTargetSelected===true&&
      s.target?.origin==='web'&&s.target.identity===binding?.url&&binding?.documentId&&binding.sessionId;
    const exact=scoped&&
      Number.isSafeInteger(s.exactObservationEpoch)&&Number.isFinite(s.exactObservationAt)&&
      s.exactObservationAt<=mono&&mono-s.exactObservationAt<=15000;
    const browser=s.webBrowserCue,typing=s.webTypingCue;
    const fresh=c=>Number.isFinite(c?.ageMs)&&c.ageMs>=0&&c.ageMs<=15000;
    const own=!!requestId&&s.qualificationAutoRPC===true&&s.qualificationManualRPC!==true&&
      (delivery?.origin==='automatic'&&delivery.id===requestId||!delivery&&readRequest()===requestId);
    const pending=s.manualDeliveryPending===true&&!own;
    // Only the in-flight automatic reservation may defer composer verification to the browser's exact-text recheck.
    const staged=finalGesture===true&&own&&delivery?.origin==='automatic'&&delivery.id===requestId&&readRequest()===requestId&&
      exact&&s.exactObservation?.hasText===true&&['context-unavailable','draft-present'].includes(s.manualPreflight);
    const source=decision({...s,manualDeliveryPending:pending,quietObserved:false},s.activityEvidence);
    const clear=exact&&s.manualPreflight==='preflight-ready';
    const providerHold=source.code==='provider-hold'||
      ['provider-health-hold','provider-modal-hold','provider-action-hold','attachments-or-pending'].includes(s.manualPreflight);
    const positive=source.code==='positive-activity';
    const browserState=exact&&fresh(browser)&&['present','not-observed'].includes(browser.state)?browser.state:null;
    const available=Boolean(exact&&browserState==='not-observed'&&fresh(typing)&&typing.state==='not-observed'&&
      s.exactObservation?.busy===false&&Number.isFinite(s.exactObservationAgeMs)&&s.exactObservationAgeMs>=0&&s.exactObservationAgeMs<=15000);
    return {binding:scoped?binding:null,exactEpoch:s.exactObservationEpoch,exactScopeFresh:Boolean(exact),monitoring:s.monitoring===true,
      providerClear:Boolean(scoped&&!providerHold),approvalPending:providerHold,
      usageLimited:s.state==='usage-limit',ownerMissionHold:s.missionHold!=='none',
      pendingDelivery:pending,manualActivity:s.qualificationManualRPC===true,
      draftClear:Boolean(staged||clear&&s.exactObservation?.hasText===false),
      draftPresent:Boolean(exact&&s.manualPreflight==='draft-present'&&s.exactObservation?.hasText===true),
      positive,quietSample:{available}};
  };
}
module.exports={createRecurringEvidence};
