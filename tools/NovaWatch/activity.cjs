'use strict';
// Pure observation policy. No browser, bridge, network, or send implementation.
const ACTIVE = new Set(['thinking','computer-use','tool-use','responding','waiting']);
const BLOCKED = new Set(['approval','usage-limit','paused','complete','disconnected','error','unknown']);
const TARGET_TYPES = {web:'chatgpt-web',app:'chatgpt-app'};
const DEFAULTS = Object.freeze({inactivitySeconds:120, freshnessSeconds:15,
  continuationMessage:'Continue', automaticSend:false});
function settings(input={}) {
  const next={...DEFAULTS,...input};
  if (!Number.isSafeInteger(next.inactivitySeconds)||next.inactivitySeconds<1||next.inactivitySeconds>86400)
    throw new Error('Invalid inactivity threshold');
  if (!Number.isSafeInteger(next.freshnessSeconds)||next.freshnessSeconds<1||next.freshnessSeconds>300)
    throw new Error('Invalid observation freshness');
  if (typeof next.continuationMessage!=='string'||!next.continuationMessage.trim()||next.continuationMessage.length>16000)
    throw new Error('Invalid continuation message');
  if (next.automaticSend!==false) throw new Error('Automatic sending not enabled in this increment');
  return Object.freeze({inactivitySeconds:next.inactivitySeconds,freshnessSeconds:next.freshnessSeconds,
    continuationMessage:next.continuationMessage,automaticSend:false});
}
function bind(target) {
  if (!target||!Object.hasOwn(TARGET_TYPES,target.origin)||target.type!==TARGET_TYPES[target.origin]||
      typeof target.identity!=='string'||!target.identity.trim()) throw new Error('Invalid exact target');
  if (target.origin==='web') {
    const u=new URL(target.identity);
    if (u.origin!=='https://chatgpt.com'||!u.pathname.startsWith('/dots/')||u.search||u.hash||u.username||u.password)
      throw new Error('Expected exact ChatGPT Dots URL');
  }
  return Object.freeze({origin:target.origin,type:target.type,identity:target.identity});
}
function create(target,config={}) {
  return {target:bind(target),config:settings(config),state:'unknown',idleSince:null,lastObservation:null};
}
function configure(model,patch) {return {...model,config:settings({...model.config,...patch})};}
function sameTarget(a,b) {return !!b&&a.origin===b.origin&&a.type===b.type&&a.identity===b.identity;}
function observe(model,observation,now) {
  const validTime=Number.isFinite(now)&&now>=0&&Number.isFinite(observation?.at)&&observation.at>=0&&observation.at<=now;
  const recent=validTime&&now-observation.at<=model.config.freshnessSeconds*1000;
  const ordered=!model.lastObservation||observation?.at>=model.lastObservation.at;
  if (!recent||!ordered||!sameTarget(model.target,observation?.target)||observation?.verified!==true)
    return {...model,state:'unknown',idleSince:null,lastObservation:null};
  let state=observation.state;
  if (state!=='idle'&&!ACTIVE.has(state)&&!BLOCKED.has(state)) state='unknown';
  // Continuous positive idle evidence only; gaps or explicit activity reset the timer.
  const continuous=model.state==='idle'&&model.lastObservation&&
    observation.at-model.lastObservation.at<=model.config.freshnessSeconds*1000;
  const idleSince=state==='idle'?(continuous?model.idleSince:observation.at):null;
  return {...model,state,idleSince,lastObservation:{at:observation.at,
    ready:observation.ready===true,hasDraft:observation.hasDraft!==false,
    pendingSend:observation.pendingSend!==false}};
}
function status(model,now) {
  const observation=model.lastObservation;
  const fresh=!!observation&&Number.isFinite(now)&&now>=observation.at&&
    now-observation.at<=model.config.freshnessSeconds*1000;
  const state=fresh?model.state:'unknown';
  const idleMs=state==='idle'&&model.idleSince!==null?Math.max(0,now-model.idleSince):0;
  const manualSendEligible=state==='idle'&&observation.ready&&!observation.hasDraft&&!observation.pendingSend;
  return {target:model.target,state,idleMs,inactivitySeconds:model.config.inactivitySeconds,
    thresholdIsMalleable:true,continuationMessageIsMalleable:true,
    continuationMessage:model.config.continuationMessage,automaticSend:false,
    primed:manualSendEligible&&idleMs>=model.config.inactivitySeconds*1000,
    manualSendEligible,observationFresh:fresh};
}
// A one-shot intent, not a send or an authorization to bypass provider restrictions.
// Host MUST re-observe the exact target immediately before invoking Nexus, and handle
// busy checks, deduplication, delivery receipts, and disabling while in flight.
function manualIntent(model,now) {
  const s=status(model,now);
  if (!s.manualSendEligible) throw new Error('Target is not confirmed idle and ready');
  return {target:s.target,message:s.continuationMessage,reason:'operator-send-now'};
}
module.exports={DEFAULTS,create,configure,observe,status,manualIntent};
