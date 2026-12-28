'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const {decision}=require('../inactivity-decision.cjs');
const base={monitoring:true,target:{origin:'web'},bridgeConnected:true,targetLocked:true,exactTargetSelected:true,
 state:'unknown',quietObserved:true,quietMs:150000,inactivitySeconds:150,exactObservation:{busy:false}};
test('quiet at threshold can suggest inspection and nothing else',()=>{
 assert.deepEqual(decision(base,{positives:[]}),{code:'quiet-review-only',review:true});
 assert.equal(decision({...base,quietObserved:false},{}).code,'activity-unverified');
 assert.equal(decision({...base,quietMs:149999},{}).code,'activity-unverified');
 // A locally inferred idle label is not an authority to send.
 assert.deepEqual(decision({...base,state:'idle',primed:true},{}),{code:'quiet-review-only',review:true});
});
test('activity, missing binding, drafts and policy holds veto review',()=>{
 for(const key of ['desktopPen','desktopThinking','websiteBrowser','websiteTyping'])
   assert.equal(decision(base,{positives:[key]}).code,'positive-activity');
 for(const state of ['waiting','responding','thinking'])assert.equal(decision({...base,state},{}).code,'positive-activity');
 for(const state of ['approval','usage-limit','paused','complete','error'])assert.equal(decision({...base,state},{}).code,'provider-hold');
 assert.equal(decision({...base,targetLocked:false},{}).code,'target-unverified');
 assert.equal(decision({...base,exactObservation:{hasText:true}},{}).code,'draft-present');
});

const {createQuietReview}=require('../inactivity-decision.cjs');
test('review clock advances only on fresh exact web observations',()=>{
 let now=1000, at=now;
 const policy=createQuietReview({clock:()=>now});
 const evidence={positives:[],sensors:{websiteBrowser:{state:'not-observed'},websiteTyping:{state:'not-observed'}}};
 let epoch=1;
 const sample=(patch={},e=evidence,mode='review')=>policy.read({...base,
   inactivitySeconds:150,exactObservationAt:at,exactObservationEpoch:epoch,exactObservation:{busy:false},...patch},e,mode);
 for(const invalid of [undefined,null,1.5,Number.MAX_SAFE_INTEGER+1]){
   const rejected=sample({exactObservationEpoch:invalid});
   assert.equal(rejected.review,false);
   assert.equal(rejected.quietMs,null);
 }
 assert.equal(sample().quietMs,0);
 now+=14000;
 assert.equal(sample().quietMs,0,'a repeated sample is not fresh progress');
 now+=1000;
 at=now;
 for(let i=1;i<=9;i++){
   assert.equal(sample().review,false);
   now+=15000;at=now;
 }
 const primed=sample();
 assert.equal(primed.quietMs,150000);
 assert.equal(primed.review,true);
 assert.equal(Object.hasOwn(primed,'eligible'),false);
 const holds=[
   [()=>sample({}, {...evidence,positives:['desktopThinking']}),'positive-activity'],
   [()=>sample({state:'paused'}),'provider-hold'],
   [()=>sample({state:'complete'}),'provider-hold'],
   [()=>sample({state:'usage-limit'}),'provider-hold'],
   [()=>sample({manualPreflight:'provider-action-hold'}),'provider-hold'],
   [()=>sample({manualPreflight:'context-unavailable'}),'activity-unverified'],
   [()=>sample({missionHold:'paused'}),'mission-paused'],
   [()=>sample({missionHold:'blocked'}),'mission-blocked'],
   [()=>sample({missionHold:'complete'}),'mission-complete'],
   [()=>sample({manualDeliveryPending:true}),'delivery-hold'],
   [()=>sample({targetLocked:false}),'target-unverified'],
   [()=>sample({exactObservation:{at,busy:false,hasText:true}}),'draft-present'],
   [()=>sample({exactObservation:null}),'activity-unverified'],
   [()=>sample({}, {...evidence,sensors:{...evidence.sensors,websiteBrowser:{state:'unavailable'}}}),'activity-unverified'],
   [()=>sample({},evidence,'off'),'review-off'],
 ];
 for(const [check,code] of holds){
   assert.deepEqual(check(),{code,review:false,quietMs:null});
   assert.equal(sample().quietMs,0);
 }
 now+=15001; at=now;
 assert.equal(sample().quietMs,0,'fresh post-gap check starts from zero');
 now+=10000;
 assert.equal(sample().quietMs,0,'wall time still does not add to quiet');
 policy.reset();
 assert.equal(sample().quietMs,null,'old samples cannot prime after config change');
 at=now+=1;
 assert.equal(sample().quietMs,0);
 now+=15001;
 assert.equal(sample().quietMs,null,'expired check is unavailable');
 at=now;
 sample();
 at=now+=1000;
 assert.equal(sample().quietMs,1000);
 epoch++; at=now+=1000;
 assert.equal(sample().quietMs,0,'a rapid reconnect cannot reuse the previous observation span');
});


test('quiet review retains the last actual reset across recovery and classifies the cause',()=>{
 let now=1000, at=now, epoch=1;
 const policy=createQuietReview({clock:()=>now}), e={positives:[],sensors:{websiteBrowser:{state:'not-observed'},websiteTyping:{state:'not-observed'}}};
 const poll=(patch={},evidence=e)=>policy.read({...base,exactObservationAt:at,exactObservationEpoch:epoch,exactObservation:{busy:false},...patch},evidence,'review');
 poll();now=11000;at=now;poll();
 poll({}, {...e,positives:['desktopThinking']});
 assert.equal(policy.lastReset().code,'positive-activity');assert.equal(policy.lastReset().quietMs,10000);
 at=now=12000;poll();now=27001;
 poll({exactObservationAt:null,exactObservationAgeMs:15001});
 assert.equal(policy.lastReset().code,'web-sample-expired');
 at=now;poll();at=now+=15001;poll();
 assert.equal(policy.lastReset().code,'web-sampling-gap');
 epoch++;at=now+=1000;poll({exactObservationResetReason:'Nexus session changed.'});
 assert.equal(policy.lastReset().code,'web-observation-epoch-changed');
 assert.equal(policy.lastReset().detail,'Nexus session changed.');
 policy.reset('settings-changed');
 assert.equal(policy.lastReset().code,'settings-changed');
});
