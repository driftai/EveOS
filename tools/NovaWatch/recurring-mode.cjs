'use strict';
const {createHash,randomBytes,timingSafeEqual,randomUUID}=require('node:crypto');

const DEFAULTS=Object.freeze({thresholdSeconds:120,message:'Read the local NovaWatch Current-Mission.txt and latest shared mission cursor. Recover actual progress and continue the next actionable task autonomously under v4.0. Reuse settled evidence, preserve protected holds and consult Eve only when genuinely necessary.',durationMinutes:30,attemptLimit:2,attemptCeiling:2});
const MAX_ATTEMPTS=500, MAX_DURATION_MINUTES=1440;
const LIMITS=Object.freeze({thresholdSeconds:[30,1800],durationMinutes:[3,MAX_DURATION_MINUTES],attemptLimit:[1,MAX_ATTEMPTS],attemptCeiling:[1,MAX_ATTEMPTS]});
const bindingKeys=['url','tabId','documentId','sessionId'];
const same=(a,b)=>!!a&&!!b&&bindingKeys.every(k=>a[k]===b[k]);
const safeText=(s,n)=>typeof s==='string'&&Boolean(s.trim())&&s.length<=n&&!/[\u0000-\u0008\u000b-\u001f]/.test(s);
const validBinding=x=>!!x&&/^https:\/\/chatgpt\.com\/dots\/[A-Za-z0-9_-]+~[A-Za-z0-9_-]+$/.test(x.url)
  &&Number.isSafeInteger(x.tabId)&&x.tabId>=0&&safeText(x.documentId,200)&&safeText(x.sessionId,200);
const isToken=x=>typeof x==='string'&&/^[a-f0-9]{64}$/.test(x);
const hash=x=>createHash('sha256').update(x).digest('hex');
const matches=(token,digest)=>isToken(token)&&isToken(digest)&&timingSafeEqual(Buffer.from(hash(token),'hex'),Buffer.from(digest,'hex'));
const exactArgs=(x,keys)=>Object.keys(x).every(k=>keys.includes(k));
const requiredReason=reason=>{if(!safeText(reason,200)||/[\r\n]/.test(reason))throw Error('A short reason is required');return reason.trim();};
const verbs=['adjust','pause','disable','report','allocate'];
const terminal=new Set(['owner-paused','paused','blocked','complete','expired','budget-spent','uncertain','stopped','provider-hold','binding-lost']);

function configPatch(before,change={}){
  if(!change||typeof change!=='object'||Array.isArray(change)||!exactArgs(change,Object.keys(DEFAULTS)))throw Error('Unknown recurring setting');
  const next={...before,...change};
  for(const [k,[min,max]] of Object.entries(LIMITS))if(!Number.isSafeInteger(next[k])||next[k]<min||next[k]>max)
    throw Error('Invalid '+k+'; expected '+min+' to '+max);
  if(next.attemptLimit>next.attemptCeiling)throw Error('Initial allocation exceeds Drift authorization ceiling'); if(!safeText(next.message,15400))throw Error('Continuation message must be 1 to 15,400 characters; the remainder is reserved for mission context.');
  return Object.freeze(next);
}

// Default has no transport and rejects arming. Qualification fixtures can
// inject the existing exact reservation owner; this never grants live access.
function createRecurring({loadOwnerDigest=()=>null,audit=()=>{},clock=Date.now,
  owner=null,settings=DEFAULTS,readWork=()=>null,verifyConversationPrincipal=()=>null,verifyRecovery=()=>false,verifySettledRecovery=()=>null}={}){
  let cfg=configPatch(DEFAULTS,settings), phase='off', reason='Not armed', mission=null, bind=null;
  let armId=null, expires=null, armedAt=null, initialExpires=null, firstExtensionAt=null, scopeVersion=0, receipt=null, used=0,allocated=0,ceiling=0,missionState='unselected';
  let timerStartedAt=null, epoch=null, ownerPaused=false,pending=null,retryAt=null;
  const grants=new Map(),allocationHistory=[];
  let deliveryDisposition=null,recoveryRequest=null,draftDelayed=false,lastWait='none';
  const canTest=owner?.isolatedFixture===true&&typeof owner.reserveExact==='function';
  const canLive=owner?.live===true&&typeof owner.reserveExact==='function';
  const allocationOpen=()=>!!armId&&clock()<expires&&!ownerPaused&&missionState==='unfinished'&&
    ['counting','budget-spent'].includes(phase)&&allocated<ceiling;
  const extensionOpen=()=>!!armId&&clock()<expires&&!pending&&!ownerPaused&&missionState==='unfinished'&&
    ['counting','budget-spent'].includes(phase)&&
    (expires-armedAt<LIMITS.durationMinutes[1]*60000||allocated<ceiling);
  const resources=(at=clock())=>({
    elapsedSeconds:armedAt===null||expires===null?null:Math.max(0,Math.floor((Math.min(at,expires)-armedAt)/1000)),
    remainingSeconds:expires===null?null:Math.max(0,Math.floor((expires-at)/1000)),
    expires,allocatedAttempts:allocated,remainingAttempts:Math.max(0,allocated-used),missionState,
    phase,extensionOpen:extensionOpen(),additionalMinutesAvailable:expires===null?0:Math.max(0,LIMITS.durationMinutes[1]-(expires-armedAt)/60000)
  });
  const formatDuration=s=>Math.floor(s/3600)+'h '+Math.floor(s%3600/60)+'m '+s%60+'s';
  const near=r=>r.remainingSeconds!==null&&r.remainingSeconds>0&&(r.remainingSeconds<=1800||r.remainingAttempts<=3);
  const autoMessage=(base,{threshold,elapsedSeconds,priorDelivery,wait,hadDraft})=>{
    const r=resources(), status=near(r)?' Near limit: checkpoint and ask Drift before extending.':'';
    // Keep generated context inline: Chromium inserts paragraph elements
    // for newlines, and their rendered text can differ at the exact-send gate.
    return base.trim().replace(/\s+/gu,' ')+' [NovaWatch mission status] '+r.missionState+'; continuation attempt. '+
      'Composer clear; '+(hadDraft?'draft delayed this send, left untouched. ':'no draft delay. ')+
      'Quiet timer: '+elapsedSeconds+'/'+threshold+'s (not verified idle). Last wait: '+wait+'. Prior delivery: '+priorDelivery+'. '+
      'Authorization remaining: '+formatDuration(r.remainingSeconds)+'. Expires: '+new Date(r.expires).toISOString()+' (UTC). '+
      'Continuation attempts remaining after this send: '+r.remainingAttempts+' / '+r.allocatedAttempts+'. Mission elapsed: '+formatDuration(r.elapsedSeconds)+'. '+
      'Exhaustion does not mean completion.'+status;
  };
  const hasOwnerHold=()=>ownerPaused||missionState==='blocked'||['owner-paused','paused','blocked','provider-hold','binding-lost'].includes(phase);
  const snapshot=()=>{closeExpired();return ({phase,reason,ownerHold:hasOwnerHold(),resources:resources(),approachingLimit:near(resources()),settings:cfg,mission,expires,attemptsUsed:used,allocatedAttempts:allocated,remainingAttempts:Math.max(0,allocated-used),authorizedMaxAttempts:ceiling||cfg.attemptCeiling,allocationOpen:allocationOpen(),recentBudgetChanges:allocationHistory.slice(-8).map(x=>({...x})),quietRemainingSeconds:phase==='counting'?Math.max(0,cfg.thresholdSeconds-Math.floor((clock()-timerStartedAt)/1000)):null,ownerPaused,missionState,
    deliveryDisposition,deliveryInFlight:!!pending,productionSending:canLive&&['counting','attempting'].includes(phase),liveAvailable:canLive,fixtureAvailable:canTest,verifiedInactivity:false,scopeVersion,
    delegates:['Eve','Nova'].map(label=>{
      const g=grants.get(label);return {label,active:!!g&&g.expires>clock()&&g.mission===mission,expires:g?.expires??null};
    })});};
  function actor(token,verb){
    if(matches(token,loadOwnerDigest()))return 'Drift';
    for(const [label,g] of grants)if(matches(token,g.digest)&&g.expires>clock()&&g.mission===mission&&g.permissions.has(verb))return label;
    throw Error('Authorized owner or scoped delegate required');
  }
  function note(who,action,why,details={}){
    const record={actor:who,at:new Date(clock()).toISOString(),action,reason:requiredReason(why),mission,...details};
    // Synchronous audit boundary for accepted configuration changes. The
    // record omits bearer credentials and message bodies.
    try{audit(record);if(["allocate","start-mission","enable","extend-mission"].includes(action)){allocationHistory.push(record);if(allocationHistory.length>8)allocationHistory.shift();}}
    catch(e){bump();if(!terminal.has(phase))phase='stopped';reason='Audit unavailable; recurring disarmed';throw e;}
  }
  function bump(){scopeVersion++;}
  function stop(state,why){
    bump();phase=state;reason=why;timerStartedAt=null;
    // A callback already crossing the delivery boundary must still be
    // reconciled. Stopping authority never clears an unresolved attempt.
    return snapshot();
  }
  function closeExpired(){
    if(!armId||clock()<expires||!['counting','attempting','budget-spent','uncertain'].includes(phase))return;
    // End the time grant independently of transport. A reservation already in
    // flight stays tied to its original ticket until its callback settles.
    grants.clear();
    bump();phase='expired';reason='Authorization expired';timerStartedAt=null;
  }
  // The host must supply a restart checkpoint authenticated against the
  // original owner audit and Nexus claim. This only ever restores a hold.
  function restoreHeld(record){
    if(armId||phase!=='off'||!record||verifyRecovery(record)!==true)return false;
    const {armId:id,binding,settings,mission:name,armedAt:started,expires:until,
      attemptsUsed:consumed,allocatedAttempts:budget,authorizedMaxAttempts:max,
      ownerPaused:paused,missionState:state,requestId}=record;
    if(!/^[0-9a-f-]{36}$/.test(id||'')||!validBinding(binding)||!safeText(name,120)||
       !/^nova-recur-[0-9a-f]{64}$/.test(requestId||'')||
       !Number.isSafeInteger(started)||started>clock()||!Number.isSafeInteger(until)||
       until<=started||until-started>MAX_DURATION_MINUTES*60000||paused!==false||state!=='unfinished'||
       !Number.isSafeInteger(consumed)||!Number.isSafeInteger(budget)||!Number.isSafeInteger(max)||
       consumed<1||consumed>budget||budget>max||max>MAX_ATTEMPTS)return false;
    let candidate;try{candidate=configPatch(DEFAULTS,settings);}catch{return false;}
    // This bounded migration supports original, nonextended arms only.
    // An extended arm needs its original extension witnesses, not guesses.
    if(candidate.attemptCeiling!==max||candidate.attemptLimit!==budget||
       until-started!==candidate.durationMinutes*60000)return false;
    cfg=candidate;armId=id;bind=Object.freeze({...binding});mission=name;armedAt=started;initialExpires=expires=until;
    used=consumed;allocated=budget;ceiling=max;missionState=state;recoveryRequest=requestId;
    deliveryDisposition='unresolved';stop(clock()>=expires?'expired':'uncertain','Recovered mission history; delivery must be reconciled before resuming');
    return true;
  }


  function command(token,body={},context={}){
    closeExpired();
    return applyCommand(actor(token,verbFor(body.action)),body,context);
  }
  const verbFor=action=>action==='set'?'adjust':action==='hold'?'report':action;
  function conversationCommand(proof,body={},context={}){
    closeExpired();
    const verb=verbFor(body.action);
    if(!verbs.includes(verb))throw Error('Conversation command is not delegated');
    const verified=verifyConversationPrincipal(proof,{verb,mission,binding:bind});
    if(!verified||!['Eve','Nova'].includes(verified.role)||verified.mission!==mission)
      throw Error('Authorized conversation grant required');
    return applyCommand(verified.role,body,context);
  }
  function applyCommand(role,body,context){
    const {action,reason:why}=body;
    if(['set','enable','select-mission','delegate','resolve','allocate','start-mission','extend-mission','resume-recovered'].includes(action)&&body.expectedVersion!==scopeVersion)
      throw Error('Configuration changed; refresh before trying again');

    const isOwner=role==='Drift';
    const requireOwner=()=>{if(!isOwner)throw Error('Drift authorization required');};
    const check=(...keys)=>{if(!exactArgs(body,['action','reason','expectedVersion',...keys]))throw Error('Unexpected control field');};
    const exactScope=()=>isOwner||(!context.binding?false:same(context.binding,bind));
    if(!exactScope())throw Error('Delegated mission target is not bound');
    if(action==='resume-recovered'){
      check('requestId','confirmSilentWorkRisk');requireOwner();
      const live=context.binding;
      if(!recoveryRequest||body.requestId!==recoveryRequest||body.confirmSilentWorkRisk!==true||
         !(canTest||canLive)||context.transportReady!==true||phase!=='uncertain'||clock()>=expires||ownerPaused||
         missionState!=='unfinished'||!validBinding(live)||live.url!==bind.url||live.tabId!==bind.tabId||
         context.monitoring!==true||context.ownerMissionHold!==false||context.providerClear!==true||
         context.approvalPending!==false||context.usageLimited!==false||context.draftClear!==true||
         context.pendingDelivery!==false||!Number.isSafeInteger(context.exactEpoch))
        throw Error('Recovered mission is not clear to resume');
      const r=verifySettledRecovery({requestId:recoveryRequest,armId,ordinal:used,expiry:expires,binding:live});
      if(!r||r.requestId!==recoveryRequest||!safeText(r.messageId,300))
        throw Error('Original receipt is not durably settled');
      note(role,action,why,{armId,requestId:recoveryRequest,consumed:used,allocated,expires});
      bind=Object.freeze({...live});epoch=context.exactEpoch;recoveryRequest=null;
      receipt=r.messageId;deliveryDisposition='confirmed';bump();timerStartedAt=clock();
      phase=used>=allocated?'budget-spent':'counting';
      reason=used>=allocated?'Original budget reached':'Recovered receipt confirmed; timer restarted';
      return snapshot();
    }

    if(action==='start-mission'){
      check('mission','settings','confirmSilentWorkRisk');requireOwner();
      if(!(canTest||canLive)||context.transportReady!==true)throw Error('Start monitoring the exact Nexus chat and wait for the bridge.');
      if(deliveryDisposition==='unresolved')throw Error('Technical delivery hold; reconcile the existing attempt before arming');
      if(ownerPaused||context.ownerMissionHold!==false||['owner-paused','paused','blocked','complete','uncertain','provider-hold'].includes(phase))
        throw Error('Resolve the existing mission hold first. A new start cannot clear it.');
      if(pending||context.pendingDelivery!==false||context.manualActivity===true||
        ['counting','attempting'].includes(phase)||allocationOpen())
        throw Error('Stop the current arm or settle the pending delivery before starting.');
      // Authorization can precede a transiently unavailable composer. Keep the
      // bounded arm waiting; assess() and the browser still require fresh send evidence.
      const composerWait=context.composerWait===true&&context.exactScopeFresh===true&&
        context.providerClear===true&&context.approvalPending===false&&context.draftClear===false;
      if(context.usageLimited!==false||(!composerWait&&context.draftWait!==true&&
        (context.providerClear!==true||context.approvalPending!==false||context.draftClear!==true)))
        throw Error('Wait for a fresh check or resolve the provider hold before starting.');
      if(!validBinding(context.binding)||!Number.isSafeInteger(context.exactEpoch)||context.monitoring!==true)
        throw Error('Wait for a fresh observation of the locked chat.');
      if(body.confirmSilentWorkRisk!==true||!safeText(body.mission,120))
        throw Error('Enter a mission name and acknowledge the observed-quiet limitation.');
      const next=configPatch(cfg,body.settings);
      if(next.durationMinutes*60000<=next.thresholdSeconds*1000)throw Error('Authorization must outlast the quiet threshold.');
      const nextArmId=randomUUID(),start=clock(),until=start+next.durationMinutes*60000;
      note(role,action,why,{armId:nextArmId,nextMission:body.mission,initial:next.attemptLimit,maximum:next.attemptCeiling,expires:until});
      if(mission!==body.mission.trim()||!same(bind,context.binding))grants.clear();
      cfg=next;mission=body.mission.trim();bind=Object.freeze({...context.binding});missionState='unfinished';
      bump();armId=nextArmId;armedAt=start;initialExpires=expires=until;firstExtensionAt=null;epoch=context.exactEpoch;
      used=0;allocated=cfg.attemptLimit;ceiling=cfg.attemptCeiling;receipt=null;timerStartedAt=start;
      deliveryDisposition=null;retryAt=null;draftDelayed=context.draftWait===true;lastWait=draftDelayed?'draft':composerWait?'composer check':'none';phase='counting';reason=draftDelayed?'Draft protected; waiting for an empty composer':composerWait?'Authorized; waiting for a fresh, clear composer check':'Counting down to next continuation';return snapshot();
    }
    if(action==='select-mission'){
      check('mission');requireOwner();
      if(!safeText(body.mission,120)||!validBinding(context.binding)||pending||deliveryDisposition==='unresolved'||phase==='uncertain')throw Error('Cannot select scope while delivery is unresolved');
      if(mission===body.mission&&same(bind,context.binding))throw Error('Mission already selected; hold unchanged');
      note(role,action,why,{nextMission:body.mission});stop('off','New owner mission; not armed');
      mission=body.mission.trim();bind=Object.freeze({...context.binding});grants.clear();ownerPaused=false;missionState='unfinished';used=0;allocated=0;ceiling=0;armId=null;expires=null;return snapshot();
    }
    if(action==='set'){
      check('settings');
      const pendingSettings=body.settings??{};const next=configPatch(cfg,pendingSettings);
      if(!isOwner&&!exactArgs(pendingSettings,['thresholdSeconds','message']))throw Error('Delegates cannot change expiry or budget');
      if(pending)throw Error('Wait for the existing attempt to settle');
      if(armId&&clock()<expires&&['counting','budget-spent'].includes(phase)&&
        ['attemptLimit','attemptCeiling','durationMinutes'].some(k=>pendingSettings[k]!==undefined))
        throw Error('Drift must close the current arm before changing authorization bounds; use allocation for this arm');
      note(role,action,why,{settingsChanged:Object.keys(pendingSettings)});cfg=next;bump();
      // A setting change never expands an armed permission or clears a hold.
      if(!terminal.has(phase))return stop('off','Settings changed; owner must re-arm');
      return snapshot();
    }
    if(action==='extend-mission'){
      check('additionalMinutes','additionalAttempts');requireOwner();
      const {additionalMinutes:m,additionalAttempts:n}=body;
      if(!extensionOpen()||!same(bind,context.binding)||context.exactEpoch!==epoch||context.monitoring!==true||
        context.providerClear!==true||context.approvalPending!==false||context.usageLimited!==false||
        context.ownerMissionHold!==false||context.draftClear!==true||context.pendingDelivery!==false||context.manualActivity===true)
        throw Error('Only an unexpired mission with the exact target and no delivery or owner hold can be extended.');
      if(!Number.isSafeInteger(m)||!Number.isSafeInteger(n)||m<0||n<0||(!m&&!n)||
        m>(LIMITS.durationMinutes[1]*60000-(expires-armedAt))/60000||n>ceiling-allocated)
        throw Error('Extension exceeds the 24-hour mission cap or the approved attempt ceiling.');
      const priorExpires=expires, priorAllocated=allocated, resume=phase;
      note(role,action,why,{armId,priorExpires,expires:expires+m*60000,from:allocated,to:allocated+n,consumed:used,maximum:ceiling});
      if(m&&firstExtensionAt===null)firstExtensionAt=clock();expires+=m*60000;allocated+=n;bump();timerStartedAt=clock();
      if(resume==='budget-spent'&&allocated>used)phase='counting';
      reason=phase==='budget-spent'?'Extended time; attempt allocation is still exhausted':'Extended; quiet timer restarted';
      return snapshot();
    }
    if(action==='allocate'){
      check('attempts');
      if(!allocationOpen()||pending||!Number.isSafeInteger(body.attempts)||body.attempts<1||allocated+body.attempts>ceiling||
        !same(bind,context.binding)||context.exactEpoch!==epoch||context.monitoring!==true||
        context.providerClear!==true||context.approvalPending!==false||context.usageLimited!==false||
        context.ownerMissionHold!==false||context.draftClear!==true||context.pendingDelivery!==false||context.manualActivity===true)
        throw Error('Allocation exceeds authority or the active mission has a hold');
      const from=allocated,to=allocated+body.attempts;
      note(role,action,why,{armId,from,to,consumed:used,maximum:ceiling,expires});
      allocated=to;scopeVersion++;
      if(phase==='budget-spent'){
        phase='counting';timerStartedAt=clock();
        reason='Allocation increased; quiet timer restarted';
      }
      return snapshot();
    }
    if(action==='delegate'){
      check('delegate','minutes','permissions');requireOwner();
      if(!mission||!same(context.binding,bind)||!['Eve','Nova'].includes(body.delegate)||!Number.isSafeInteger(body.minutes)||body.minutes<1||body.minutes>120||
        !Array.isArray(body.permissions)||!body.permissions.length||!body.permissions.every(v=>verbs.includes(v)))throw Error('Invalid mission delegation');
      const value=randomBytes(32).toString('hex');
      note(role,action,why,{delegate:body.delegate,permissions:[...new Set(body.permissions)]});grants.set(body.delegate,{
        digest:hash(value),expires:clock()+body.minutes*60000,mission,permissions:new Set(body.permissions)});
      return {...snapshot(),delegationToken:value};
    }
    if(action==='revoke'){
      check('delegate');requireOwner();
      if(!['Eve','Nova'].includes(body.delegate))throw Error('Unknown delegate');
      note(role,action,why,{delegate:body.delegate});grants.delete(body.delegate);
      return stop(terminal.has(phase)?phase:ownerPaused?'owner-paused':'stopped','Delegation revoked; recurring disarmed');
    }
    if(action==='pause'||action==='disable'||action==='hold'){
      check(...(action==='hold'?['state']:[]));
      if(action==='hold'&&!['blocked','complete'].includes(body.state))throw Error('Unknown mission hold');
      note(role,action,why,action==='hold'?{state:body.state}:{});
      if(action==='pause'&&isOwner)ownerPaused=true;
      if(action==='hold'&&missionState!=='complete')missionState=body.state;
      const next=phase==='uncertain'?'uncertain':ownerPaused?'owner-paused':
        missionState==='complete'||missionState==='blocked'?missionState:phase==='provider-hold'?phase:action==='pause'?'paused':'stopped';
      return stop(next,role+': '+why.trim());
    }
    if(action==='resolve'){
      check();requireOwner();
      if(pending||deliveryDisposition==='unresolved'||phase==='uncertain'||missionState==='complete'||context.pendingDelivery!==false||
        context.manualActivity===true||context.monitoring!==true||context.exactScopeFresh!==true||!validBinding(context.binding)||
        (bind&&!same(bind,context.binding))||context.providerClear!==true||context.approvalPending!==false||context.usageLimited!==false)
        throw Error('Resolve the real hold first');
      if(!hasOwnerHold()&&context.ownerMissionHold!==true)return snapshot();
      note(role,action,why);ownerPaused=false;if(missionState!=='unselected')missionState='unfinished';
      return stop('off','Hold resolved by Drift; not armed');
    }
    if(action==='enable'){
      check('confirmSilentWorkRisk');requireOwner();
      if(!(canTest||canLive)||body.confirmSilentWorkRisk!==true||!mission||missionState!=='unfinished'||!same(bind,context.binding)||ownerPaused||pending||
        phase!=='off'||deliveryDisposition==='unresolved'||context.providerClear!==true||context.draftClear!==true||context.approvalPending!==false||
        context.usageLimited!==false||context.pendingDelivery!==false)throw Error('Not cleared to arm; recurring live sending is disabled');
      if(!Number.isSafeInteger(context.exactEpoch))throw Error('Exact observation scope unavailable');
      const nextArmId=randomUUID(); note(role,action,why,{armId:nextArmId,mode:canLive?'live bounded recurring':'offline qualification',initial:cfg.attemptLimit,maximum:cfg.attemptCeiling,durationMinutes:cfg.durationMinutes});bump();armedAt=clock();initialExpires=expires=armedAt+cfg.durationMinutes*60000;firstExtensionAt=null;
      if(expires-armedAt<=cfg.thresholdSeconds*1000){stop('off','Expiry must exceed quiet threshold');throw Error(reason);}
      armId=nextArmId;phase='counting';reason='Counting down to next continuation';used=0;allocated=cfg.attemptLimit;ceiling=cfg.attemptCeiling;receipt=null;
      timerStartedAt=armedAt;retryAt=null;epoch=context.exactEpoch;return snapshot();
    }
    throw Error('Unknown recurring control');
  }
  function assess(s,work){
    if(!['counting','attempting','budget-spent'].includes(phase))return false;
    closeExpired();
    if(phase==='expired')return false; if(phase==='budget-spent'&&allocated===ceiling)return false;
    if(!same(s.binding,bind)||s.exactEpoch!==epoch||s.monitoring!==true){
      stop('binding-lost','Exact session or monitoring changed');return false;}
    if(s.providerClear!==true||s.approvalPending!==false||s.usageLimited!==false||s.ownerMissionHold!==false){
      stop('provider-hold','Provider or mission hold; owner resolution required');return false;}
    if(s.manualActivity===true){stop('stopped','Manual Send Now took priority');return false;}
    if(phase==='budget-spent')return false;
    if(s.positive===true){timerStartedAt=clock();lastWait='activity';reason='Activity detected; quiet timer restarted';return false;}
    if(s.draftClear!==true||s.pendingDelivery!==false){if(s.draftPresent===true)draftDelayed=true;
      lastWait=s.pendingDelivery!==false?'delivery reconciliation':s.draftPresent===true?'draft':'composer check';
      reason=s.pendingDelivery!==false?'Waiting for delivery reconciliation':s.draftPresent===true?'Draft protected; waiting for an empty composer':'Waiting for a fresh, clear composer check';return false;}
    if(work?.state==='settled'){lastWait='settled qualification';reason='Qualification already delivered. Waiting for new work.';return false;}
    if(work?.state==='waiting'){lastWait='owned qualification';reason='Waiting locally for qualification; no continuation attempt consumed';return false;}
    if(work?.state==='ready')lastWait=work.reason;
    if(clock()-timerStartedAt<cfg.thresholdSeconds*1000){reason='Counting down to next continuation';return false;}
    // A fresh safe snapshot is a send guard, not the source of the timer.
    if(s.positive!==false||s.quietSample?.available!==true){lastWait='final chat check';reason='Timer elapsed; waiting for a fresh safe chat check';return false;}
    return true;
  }
  async function tick(s){
    closeExpired();
    if(pending||phase!=='counting'&&phase!=='budget-spent')return snapshot();
    const readyWork=readWork(armedAt);
    if(!assess(s,readyWork)||retryAt!==null&&clock()<retryAt)return snapshot();
    if(used>=allocated)return stop('budget-spent','Attempt budget reached');
    const expectedVersion=scopeVersion, ordinal=++used, oldArm=armId, expected=bind;
    const base=receipt&&cfg.message.length>DEFAULTS.message.length
      ?'Resume the same approved mission from Current-Mission.txt and its latest checkpoint. Reconcile any qualifier first. Keep all original instructions and holds.'
      :cfg.message;
    const observed={threshold:cfg.thresholdSeconds,elapsedSeconds:Math.floor((clock()-timerStartedAt)/1000),priorDelivery:deliveryDisposition==='confirmed'?'confirmed':'none',wait:lastWait,hadDraft:draftDelayed};
    const ticket={key:oldArm+':'+ordinal,ordinal,armId:oldArm,limit:ceiling,binding:expected,mission,message:cfg.message,renderMessage:()=>autoMessage(base,observed),expires,initialExpires,armedAt,firstExtensionAt,reservedAt:clock()};
    pending=ticket;phase='attempting';reason='Checking final reservation';deliveryDisposition='reserving';
    pending.version=expectedVersion;
    let gateUsed=false,result;
    try{result=await owner.reserveExact(ticket,latest=>{
      const currentWork=readWork(armedAt);
      if(gateUsed||scopeVersion!==expectedVersion||!same(latest?.binding,expected)||!assess(latest,currentWork)||
        currentWork?.id!==readyWork?.id||currentWork?.reason!==readyWork?.reason)return false;
      gateUsed=true;deliveryDisposition='checking-receipt';reason='Checking for the exact delivery receipt (read-only; no retry)';return true;
    });}catch{}
    if(pending!==ticket)return snapshot();
    pending=null;
    const hold=why=>{
      closeExpired();
      deliveryDisposition='unresolved';
      return scopeVersion!==expectedVersion?snapshot():stop('uncertain',why);
    };
    if(result?.key!==ticket.key||(result.outcome!=='accepted'&&!(result.outcome==='not-submitted'&&result.gestureAttempted===false)))
      return hold('Technical delivery hold: exact receipt not found; no retry');
    if(result.outcome==='not-submitted'){
      deliveryDisposition='not-submitted';
      if(scopeVersion===expectedVersion&&result.code==='staged-send-not-clicked'&&retryAt===null){
        closeExpired();
        if(phase==='expired')return snapshot();
        if(used>=allocated)return stop('budget-spent','No attempt remains for a safe retry');
        retryAt=clock()+1500;
        phase='counting';lastWait='pre-send retry';
        reason='Send was not clicked; retrying once after a fresh chat check';
        return snapshot();
      }
      if(scopeVersion===expectedVersion)return stop('stopped',result.code==='recurring-message-too-long'
        ?'Continuation message with its receipt reference exceeds the transport limit; no send attempted'
        :result.code==='prior-recurring-delivery-unsettled'?'Nexus is holding an earlier delivery record; this attempt was not sent':
          'Attempt closed before gesture; no retry');
      return snapshot();
    }
    if(!gateUsed||!same(result.binding,expected)||result.authorRole!=='user'||!safeText(result.messageId,300)||
      result.messageId===receipt||!Number.isFinite(result.observedAt)||result.observedAt<ticket.reservedAt||result.observedAt>clock())
      return hold('Technical delivery hold: receipt did not match this attempt; no retry');
    closeExpired();
    deliveryDisposition='confirmed';retryAt=null;draftDelayed=false;lastWait='none';receipt=result.messageId;
    if(scopeVersion!==expectedVersion)return snapshot();
    if(clock()>=expires)return stop('expired','Authorization expired after receipt');
    if(readyWork?.acknowledge?.()===false)return stop('stopped','Delivery confirmed but local settlement failed. Reconcile before resuming.');
    if(used>=allocated)return stop('budget-spent','Attempt budget reached');
    // Start the next interval only after an exact confirmed receipt, never from a send attempt.
    timerStartedAt=clock();phase='counting';reason='Delivery confirmed; quiet timer restarted';
    return snapshot();
  }
  // Called only by the server after the existing exact Nexus settlement
  // route recorded the receipt and compare-released the matching transport hold.
  function finishDeliverySettlement(version){
    if(scopeVersion!==version||!['uncertain','expired'].includes(phase)||pending||deliveryDisposition!=='unresolved')return false;
    closeExpired();
    deliveryDisposition='confirmed';recoveryRequest=null;
    stop(phase==='expired'?'expired':'stopped','Verified delivery recorded; automatic sends remain off');
    return true;
  }
  function finishExpiredSettlement(version){
    return phase==='expired'&&finishDeliverySettlement(version);
  }
  function interlock(why){if(['counting','attempting','budget-spent'].includes(phase))stop('stopped',why);}
  return {snapshot,command,conversationCommand,tick,interlock,restoreHeld,finishDeliverySettlement,finishExpiredSettlement,current:ticket=>pending===ticket&&phase==='attempting'&&ticket.version===scopeVersion&&clock()<expires};
}
module.exports={DEFAULTS,LIMITS,configPatch,createRecurring,hash};

