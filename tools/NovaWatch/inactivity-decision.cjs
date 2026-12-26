'use strict';
const ACTIVE=new Set(['thinking','computer-use','tool-use','responding','waiting']);
const BLOCKED=new Set(['approval','usage-limit','paused','complete','disconnected','error']);

// Advice only. Positive visual evidence vetoes quiet-based review, but
// disappearance never supplies a turn, completion, or inactivity witness.
function decision(s,evidence) {
  if(!s?.monitoring)return {code:'monitor-off',review:false};
  if(s.target?.origin!=='web'||s.bridgeConnected!==true||s.targetLocked!==true||s.exactTargetSelected!==true)
    return {code:'target-unverified',review:false};
  if(BLOCKED.has(s.state))return {code:'provider-hold',review:false};
  if(ACTIVE.has(s.state)||s.exactObservation?.busy===true||evidence?.positives?.length)
    return {code:'positive-activity',review:false};
  if(s.exactObservation?.hasText===true||s.manualPreflight==='draft-present')return {code:'draft-present',review:false};
  if(['provider-health-hold','provider-modal-hold','provider-action-hold','attachments-or-pending'].includes(s.manualPreflight))
    return {code:'provider-hold',review:false};
  if(s.manualDeliveryPending===true)return {code:'delivery-hold',review:false};
  if(['paused','blocked','complete'].includes(s.missionHold))return {code:'mission-'+s.missionHold,review:false};
  if(s.quietObserved===true&&Number.isFinite(s.quietMs)&&Number.isFinite(s.inactivitySeconds)
      &&s.inactivitySeconds>0&&s.quietMs>=s.inactivitySeconds*1000)
    return {code:'quiet-review-only',review:true};
  return {code:'activity-unverified',review:false};
}
// Count distinct, fresh samples of the exact web document, not elapsed wall
// time, dashboard refreshes or absence of desktop pixels.
function createQuietReview({clock=()=>performance.now(),maxGapMs=15000}={}){
  let span=null, after=-Infinity, last=null;
  function clear(code,detail=null){last={code,detail,at:Date.now(),quietMs:span?span.last-span.since:null};span=null;}
  function reset(code='settings-changed'){clear(code);after=clock();}
  function read(s,evidence,mode){
    const veto=decision({...s,quietObserved:false},evidence), now=clock();
    const unknown=(code='activity-unverified',reason=code,detail=null)=>{
      if(span)clear(reason,detail);
      return {code,review:false,quietMs:null};
    };
    if(veto.code!=='activity-unverified')return unknown(veto.code,veto.code,
      veto.code==='positive-activity'?(evidence?.positives?.join(', ')||s.state):
      ['target-unverified','provider-hold'].includes(veto.code)?s.reason??null:null);
    if(mode!=='review')return unknown('review-off');
    const {websiteBrowser:browser,websiteTyping:typing}=evidence?.sensors??{};
    const at=s.exactObservationAt, epoch=s.exactObservationEpoch;
    if(span&&span.epoch!==epoch)clear('web-observation-epoch-changed',s.exactObservationResetReason);
    if(!Number.isSafeInteger(epoch))return unknown('activity-unverified','web-observation-unavailable');
    if(s.manualPreflight==='context-unavailable')return unknown('activity-unverified','web-context-unavailable');
    if((Number.isFinite(at)&&now-at>maxGapMs)||s.exactObservationAgeMs>maxGapMs)
      return unknown('activity-unverified','web-sample-expired');
    if(!Number.isFinite(at)||at>now||at<=after||browser?.state!=='not-observed'||typing?.state!=='not-observed'
      ||s.exactObservation?.busy!==false)return unknown('activity-unverified','web-observation-unavailable');
    if(span&&at<span.last){reset('web-sample-out-of-order');return unknown();}
    if(span&&at-span.last>maxGapMs)clear('web-sampling-gap',Math.round(at-span.last)+' ms between exact samples');
    if(!span)span={since:at,last:at,epoch};
    span.last=at;
    const quietMs=at-span.since;
    return {...decision({...s,quietObserved:true,quietMs},evidence),quietMs};
  }
  return {read,reset,lastReset:()=>last};
}
module.exports={decision,createQuietReview};
