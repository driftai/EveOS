'use strict';
const path = require('node:path');
const fs = require('node:fs');
const activity = require('./activity.cjs');
const {createDispatch}=require('./dispatch.cjs');
const {randomUUID} = require('node:crypto');
const {NEXUS_ROOT, DATA_DIR} = require('./paths.cjs');
const {createClient} = require(path.join(NEXUS_ROOT,'public','ui-socket.js'));
const DOTS_URL = /^https:\/\/chatgpt\.com\/dots\/[A-Za-z0-9_-]+~[A-Za-z0-9_-]+$/;
const UNCONFIGURED_IDENTITY = 'https://chatgpt.com/dots/unconfigured~local';
function resolveTargetUrl(dataDir = DATA_DIR) {
  const fromEnv = String(process.env.NOVAWATCH_TARGET_URL || '').trim();
  if (DOTS_URL.test(fromEnv)) return fromEnv;
  for (const name of ['target.json', 'manual-qualification.json']) {
    try {
      const g = JSON.parse(fs.readFileSync(path.join(dataDir, name), 'utf8'));
      if (typeof g?.url === 'string' && DOTS_URL.test(g.url)) return g.url;
    } catch {}
  }
  return '';
}
const app = t => t?.id === 'app-chatgpt-windows';
const IDLE_GAP_MS = 15_000;
const WEB_PROBE_MIN_MS=9000; // 5 s poll: target ~10 s without a third poll due to response latency.
class Monitor {
  constructor({clock = Date.now, steadyClock = () => performance.now(), clientFactory = createClient, allowLegacyTranscriptCapture = false, dataDir = DATA_DIR, targetUrl} = {}) {
    this.dataDir = dataDir;
    this.targetUrl = typeof targetUrl === 'string' && DOTS_URL.test(targetUrl) ? targetUrl : resolveTargetUrl(dataDir);
    const identity = this.targetUrl || UNCONFIGURED_IDENTITY;
    this.allowLegacyTranscriptCapture = allowLegacyTranscriptCapture;
    this.clock = clock; this.steadyClock=steadyClock; this.reviewEpoch=0; this.clientFactory = clientFactory; this.route = 'web';
    this.model = activity.create({origin:'web',type:'chatgpt-web',identity});
    this.armed = false; this.reason = 'Monitoring is off.'; this.appDetected = false;
    this.manualEnvironmentToken=/^[a-f0-9]{64}$/.test(process.env.NOVAWATCH_MANUAL_TOKEN||'')?process.env.NOVAWATCH_MANUAL_TOKEN:null;
    this.manualRPC=null; this.manualContract=false; this.qualificationUsed=false;
    this.manualDispatch=createDispatch({target:{origin:'web',identity},now:clock,owner:{
      supportsExactDocumentTransaction:true,
      observeExact:()=>this.requestManual('preflight'),commitExact:p=>this.requestManual('submit',p)
    }});
  }
  matches(t) { return !!this.targetUrl && t?.providerId === 'chatgpt' && t.url === this.targetUrl && Number.isSafeInteger(t.id); }
  signal(observed, reason, at = this.clock()) {
    this.reason = reason;
    this.model = activity.observe(this.model, {at,target:this.model.target,
      verified:true,state:observed,ready:false,hasDraft:true,pendingSend:true}, this.clock());
  }
  reset(reason, state = 'unknown') {
    this.reviewEpoch++;
    this.reviewResetReason=reason;
    this.lastExactProbeAt=null;
    this.exactProbe = null; this.exactObservation = null;
    this.pending = null; this.quiet = null; this.lastQuiet = null;
    this.signal(state, reason);
  }
  start(route) {
    if (!['web','app'].includes(route)) throw Error('Unknown target');
    this.stop();
    this.route = route; this.armed = true; this.targetPin = null; this.documentPin = null; this.targetPinLost = false; this.bridgeSession = null;
    this.reset('Waiting for Nexus Base Mode.');
    const client = this.clientFactory({
      url:'ws://127.0.0.1:9088/ws',hello:{type:'hello',role:'ui',clientKind:'browser'},
      onPhase: ({phase}) => {
        if (this.client !== client || phase === 'connected') return;
        if (this.targetPin !== null) this.targetPinLost = true;
        this.authority = false; this.exactSupported = false; this.tabs = []; this.selected = null; this.transport = null; this.appDetected = false;
        this.reset('Nexus connection '+phase+'.', 'disconnected');
      },
      onMessage: m => { if (this.client === client) this.message(m); }
    });
    this.client = client; client.connect(); this.poller = setInterval(() => this.poll(), 5000);
  }
  stop() {
    clearInterval(this.poller); const client = this.client;
    this.client = null; this.armed = false; client?.stop();
    this.authority = false; this.exactSupported = false; this.tabs = []; this.selected = null; this.transport = null; this.appDetected = false;
    this.reset('Monitoring is off.', 'disconnected');
  }
  message(m) {
    switch (m.type) {
      case 'server_session':
        this.verifiedReceiptV2=false;
        if (this.targetPin !== null && this.bridgeSession !== null && this.bridgeSession !== m.id) this.targetPinLost = true;
        this.bridgeSession = m.id ?? null;
        this.exactSupported = m.novawatchExactInspect === true;
        this.manualContract=m.novawatchManualQualification===true;
        this.automaticContract=m.novawatchAutomaticQualification===true;this.recurringContract=m.novawatchRecurring===true;
        this.exactObservation = null; this.exactProbe = null; this.lastExactProbeAt=null;
        this.reviewEpoch++; this.reviewResetReason='Nexus session changed.';
        break;
      case 'novawatch_manual_result': {
        const p=this.manualRPC;
        if(p&&m.requestId===p.id){
          this.manualRPC=null; clearTimeout(p.timer);
          if(m.sessionId!==p.sessionId||m.sessionId!==this.bridgeSession) p.resolve(null);
          else p.resolve(m.result??null);
        }
        break;
      }
      case 'novawatch_exact_observation': {
        const p = this.exactProbe, t = this.selection();
        if (!p || m.requestId !== p.id) break;
        this.exactProbe = null;
        if (this.clock()-p.at>15000 || t?.id !== p.tab || m.tabId !== p.tab || !this.targetUrl || m.url !== this.targetUrl || typeof m.documentId !== 'string'
            || typeof m.result?.verified !== 'boolean' || m.result.verified !== true) {this.reviewEpoch++; this.reviewResetReason="Exact web sample was rejected or late."; break;}
        if (this.documentPin !== null && this.documentPin !== m.documentId) {
          this.targetPinLost=true; this.reset('The locked browser document changed. Stop and restart monitoring to rebind.'); break;
        }
        this.documentPin=m.documentId;
        const result = m.result;
        const at=this.clock(), old=this.exactObservation, continuous=old&&at>=old.at&&at-old.at<=15000;
        const browserTool=['present','not-observed'].includes(result.browserTool)?result.browserTool:'unavailable';
        const busy=result.state==='responding', typing=result.typing===true;
        this.exactObservation = {at,reviewAt:p.reviewAt,reviewEpoch:this.reviewEpoch,busy,typing,hasText:result.hasText===true,browserTool,manualCode:result.manualCode??null,
          toolSince:continuous&&old.browserTool===browserTool?old.toolSince:at,
          typingSince:continuous&&old.typing===typing?old.typingSince:at};
        if (this.exactObservation.busy) this.quiet = this.lastQuiet = null;
        break;
      }
      case 'bridge_status':
        this.verifiedReceiptV2=m.connected===true&&m.authorityReady===true&&m.novawatchReceiptV2===true;
        this.authority = m.connected === true && m.authorityReady === true;
        if (!this.authority && this.route === 'web') {
          if (this.targetPin !== null) this.targetPinLost = true;
          this.tabs = []; this.selected = null; this.transport = null; this.reset('No authoritative browser extension.', 'disconnected');
        }
        break;
      case 'app_targets_update':
        this.appDetected = Array.isArray(m.targets) && m.targets.some(app);
        if (this.route === 'app') this.reset(this.appDetected
          ? 'ChatGPT App discovered; Nexus cannot verify the exact Dots conversation.'
          : 'ChatGPT App not discovered.');
        break;
      case 'tabs_update': {
        if (!this.authority || this.route !== 'web') break;
        const old = this.selection();
        this.tabs = (Array.isArray(m.tabs) ? m.tabs : []).filter((t) => this.matches(t));
        this.selected = this.matches(m.target) ? m.target.id : null;
        if (this.targetPin === null && this.tabs.length === 1 && this.tabs[0].id === this.selected) this.targetPin = this.selected;
        if (this.targetPin !== null && !this.tabs.some(t=>t.id===this.targetPin)) this.targetPinLost = true;
        if (this.selection()?.id !== old?.id) { this.transport = null; this.reset('Nexus target changed. Waiting for fresh evidence.'); }
        if (!this.pending) this.capture();
        if (this.exactSupported && this.selection()?.health?.state === 'ready') this.probeDocument();
        break;
      }
      case 'target_selected': case 'target_lost':
        if (this.route !== 'web') break;
        this.transport = null;
        if (m.type === 'target_lost' && this.selected === this.targetPin && this.targetPin !== null) this.targetPinLost = true;
        this.selected = this.matches(m.target) ? m.target.id : null;
        this.reset('Nexus selection changed. Waiting for a fresh target inventory.');
        this.tabs = [];
        this.client.send({type:'request_tabs'});
        break;
      case 'provider_health_update': {
        const t = this.selection();
        if (!t || m.providerId !== 'chatgpt' || m.tabId !== t.id) break;
        t.health = m.health;
        if (m.health?.state !== 'ready') this.capture();
        break;
      }
      case 'prompt_accepted': case 'response_final':
        this.observeTransport(m);
        break;
      case 'response_activity':
        if (m.tabId === this.selection()?.id && m.providerId === 'chatgpt' && m.isGenerating === true) {
          this.reset('Nexus reported an active response.', 'responding');
        }
        break;
      case 'capture_result': this.result(m); break;
      case 'error':
        if (this.pending && m.requestId === this.pending.id) this.reset('Nexus declined the current observation.');
        break;
    }
  }
  observeTransport(m) {
    const target=this.selection(), now=this.clock(), at=m.observedAt;
    if (!target || target.health?.state !== 'ready' || m.tabId !== target.id || m.providerId !== 'chatgpt'
        || typeof m.requestId !== 'string' || !m.requestId || m.requestId.length>256
        || !Number.isFinite(at) || at>now || now-at>IDLE_GAP_MS) return;
    if (m.type === 'prompt_accepted') {
      if (this.transport && (this.transport.id===m.requestId || this.transport.at>=at)) return;
      this.transport={id:m.requestId,tab:target.id,at,phase:'waiting'};
      this.reset('Nexus accepted a prompt. Waiting for a matching response; Dots execution status is not verified.','waiting');
    } else if (this.transport?.id === m.requestId && this.transport.tab === target.id
        && this.transport.phase === 'waiting' && this.transport.at <= at) {
      this.transport={...this.transport,at,phase:'returned'};
      this.reset('Nexus returned the matching response. This does not prove the Dots turn ended.');
    }
  }
  probeDocument() {
    const now=this.clock(), steady=this.steadyClock(), target=this.selection();
    if (!target || (this.exactProbe && steady-this.exactProbe.reviewAt<12000)
        || (Number.isFinite(this.lastExactProbeAt) && steady-this.lastExactProbeAt<WEB_PROBE_MIN_MS)) return;
    const id='novawatch-exact-'+randomUUID();
    this.lastExactProbeAt=steady;
    this.exactProbe={id,at:now,reviewAt:steady,tab:target.id};
    if (!this.targetUrl || !this.client.send({type:'novawatch_exact_inspect',requestId:id,tabId:target.id,url:this.targetUrl,manualStatus:true})) this.exactProbe=null;
  }
  localManualGrant() {
    if(this.manualEnvironmentToken)return {token:this.manualEnvironmentToken};
    try{const g=JSON.parse(fs.readFileSync(path.join(this.dataDir,'manual-qualification.json'),'utf8')),now=this.clock();
      if(this.targetUrl&&g.url===this.targetUrl&&/^[a-f0-9]{64}$/.test(g.token||'')&&(g.mode==='manual'||g.expires>now&&g.expires-now<=600000))return g;
    }catch{}
    return null;
  }
  requestManual(action,p=null) {
    const target=this.selection(), sessionId=this.bridgeSession, documentId=this.documentPin,grant=this.localManualGrant(),token=grant?.token;
    if(!this.targetUrl||!token||!this.manualContract||this.route!=='web'||!this.armed||target?.health?.state!=='ready'
        ||!documentId||!sessionId||this.manualRPC||(grant.mode!=='manual'&&this.qualificationUsed)
        ||(action!=='reviewed'&&grant.pending)) return Promise.resolve(null);
    if(action==='submit'&&(!p||p.exact?.url!==this.targetUrl||p.exact?.tabId!==target.id
        ||p.exact?.sessionId!==sessionId||p.exact?.documentId!==documentId))return Promise.resolve(null);
    const id=p?.requestId??randomUUID();
    if(action==='submit'&&grant.mode!=='manual')this.qualificationUsed=true; // A lost socket cannot re-arm this attempt.
    return new Promise(resolve=>{
      const pending={id,sessionId,resolve,timer:setTimeout(()=>{if(this.manualRPC===pending)this.manualRPC=null;resolve(null);},12000)};
      this.manualRPC=pending;
      if(!this.client.send({type:'novawatch_manual_'+action,requestId:id,token,
        tabId:target.id,url:this.targetUrl,documentId,sessionId,...(action==='submit'?{turnId:p.exact.turnId,text:p.message}:action==='reviewed'?{reviewedId:p.reviewedId}:{})})){
        clearTimeout(pending.timer);this.manualRPC=null;resolve(null);
      }
    });
  }
  automaticBinding(){
    const t=this.selection();
    return this.automaticContract&&this.armed&&t&&this.documentPin&&this.bridgeSession
      ? {url:t.url,tabId:t.id,documentId:this.documentPin,sessionId:this.bridgeSession}:null;
  }
  automaticRequest(action,g,p={}){
    const x=this.automaticBinding(),manual=this.localManualGrant();
    if(!x||g.recurring&&!this.recurringContract||!manual||manual.pending||this.manualRPC||!['preflight','submit'].includes(action)||
      ['url','tabId','documentId','sessionId'].some(k=>x[k]!==g[k]))return Promise.resolve(null);
    const id=p.requestId??randomUUID();
    return new Promise(resolve=>{
      const pending={id,sessionId:x.sessionId,resolve,automatic:true,timer:setTimeout(()=>{if(this.manualRPC===pending)this.manualRPC=null;resolve(null);},g.recurring&&action==='submit'?60000:12000)};
      this.manualRPC=pending;
      if(!this.client.send({type:'novawatch_auto_'+action,requestId:id,...x,authorizationId:g.id,autoToken:g.token,...(g.recurring?{recurring:true}:{}),
        ...(action==='submit'?{turnId:p.turnId,text:g.text}:{})})){
        clearTimeout(pending.timer);this.manualRPC=null;resolve(null);
      }
    });
  }
  recurringReady(){return this.recurringContract===true&&!!this.automaticBinding();}
  automaticRequestId(){return this.manualRPC?.automatic?this.manualRPC.id:null;}
  automaticDelivery(){return this.localManualGrant()?.pending??null;}
  automaticCancel(g,{requestId=randomUUID()}={}){
    const x=this.automaticBinding();
    if(x&&['url','tabId','documentId','sessionId'].every(k=>x[k]===g[k]))
      this.client.send({type:'novawatch_auto_cancel',requestId,...x,authorizationId:g.id,autoToken:g.token,...(g.recurring?{recurring:true}:{})});
  }
  async reviewManual() {
    const grant=this.localManualGrant(), local=this.manualDispatch.uncertain(), unresolved=grant?.pending??local;
    if(grant?.mode!=='manual'||!unresolved||this.clock()-unresolved.at<15000||!this.selection()||this.manualRPC)return false;
    const r=grant.pending?await this.requestManual('reviewed',{reviewedId:unresolved.id}):{reviewed:true};
    if(r?.reviewed!==true)return false;
    this.manualDispatch.reviewed(local?.id??unresolved.id);return true;
  }
  selection() { return this.authority && !this.targetPinLost && this.tabs?.length === 1 && this.tabs[0].id === this.selected && this.selected === this.targetPin ? this.tabs[0] : null; }
  poll() {
    if (!this.armed || this.route !== 'web' || !this.authority) return;
    if (!this.allowLegacyTranscriptCapture) {
      if (this.exactSupported && this.selection()?.health?.state === 'ready') this.probeDocument();
      return;
    }
    if (this.pending) {
      if (this.clock() - this.pending.at < 4500) return;
      this.reset('Nexus activity sample timed out.');
    }
    this.client.send({type:'request_tabs'});
  }
  capture() {
    if (this.route !== 'web') return;
    const t = this.selection();
    if (!t) {
      this.reset(this.targetPinLost ? 'The locked target or its bridge session was lost. Stop and restart monitoring to bind again.'
        : this.targetPin !== null && this.targetPin !== this.selected ? 'Nexus selected another tab. The locked target was not changed.'
        : this.tabs?.length > 1 ? 'More than one matching Nova tab.'
        : this.tabs?.length ? 'Nova is open. Select it in Nexus Base Mode to observe without switching tabs here.'
          : 'Open the exact Nova web conversation in the connected browser.');
      return;
    }
    const health = t.health?.state;
    if (health !== 'ready') {
      this.reset(health ? 'Provider health: '+health+'.' : 'Provider health is unavailable.',
        ['rate_limited','conversation_limit'].includes(health) ? 'usage-limit' : 'unknown');
      return;
    }
    if (!this.allowLegacyTranscriptCapture) {
      if (!this.exactSupported && !this.transport) this.signal('unknown','Nexus matches the tab but has no reliable Dots activity feed. Transcript polling is off.');
      return;
    }
    if (this.pending) return;
    const id = 'novawatch-'+randomUUID();
    this.pending = {id,tab:t.id,at:this.clock()};
    if (!this.client.send({type:'capture_latest',requestId:id})) this.reset('Nexus sample was not dispatched.');
  }
  result(m) {
    const p = this.pending;
    if (!p || m.requestId !== p.id) return;
    this.pending = null;
    const now = this.clock(), selected = this.selection(), at = m.observedAt;
    if (!selected || p.tab !== selected.id || m.tabId !== p.tab || m.providerId !== 'chatgpt'
      || selected.health?.state !== 'ready' || !Number.isFinite(at) || at < p.at || at > now || now-at > IDLE_GAP_MS) {
      this.reset('Activity sample could not be tied to the fresh Nexus target.'); return;
    }
    if (m.isGenerating === true && m.generationState === 'active') {
      this.reset('Nexus saw a generation control or busy response.', 'responding'); return;
    }
    if (m.isGenerating !== false || m.generationState !== 'idle') {
      this.reset('The adapter did not return a usable generation signal.'); return;
    }
    if (this.transport?.tab === selected.id && this.transport.at <= at) {
      const elapsed=at-this.transport.at;
      if (this.transport.phase === 'waiting' && elapsed<=120000) {
        this.signal('waiting','Nexus accepted a prompt. Waiting for a matching response; Dots execution status is not verified.',at);
        return;
      }
      if (this.transport.phase === 'returned' && elapsed<=IDLE_GAP_MS) {
        this.signal('unknown','Nexus returned the matching response. This does not prove the Dots turn ended.',at);
        return;
      }
      this.transport=null;
    }
    if (this.lastQuiet === null || at < this.lastQuiet || at-this.lastQuiet > IDLE_GAP_MS) this.quiet = at;
    this.lastQuiet = at;
    this.signal('unknown', 'No generation indicator. Nexus cannot establish Dots inactivity, approval state, or an empty draft.', at);
  }
  configure(input) { this.model = activity.configure(this.model,input); }
  status() {
    const now = this.clock(), s = activity.status(this.model, now);
    const recent = Number.isFinite(this.lastQuiet) && now-this.lastQuiet <= IDLE_GAP_MS;
    const exact=this.selection()?.health?.state==='ready' && this.exactObservation
      && now>=this.exactObservation.at && now-this.exactObservation.at<=15000 ? this.exactObservation : null;
    const busy=exact?.busy===true, manualGrant=this.localManualGrant(), manualPending=manualGrant?.pending??this.manualDispatch.uncertain();
    return {...s, state:busy?'responding':s.state, target:this.route === 'web' ? s.target : {origin:'app',type:'chatgpt-app',identity:null},
      monitoring:this.armed, bridgeConnected:this.client?.snapshot().phase === 'connected',
      targetLocked: this.armed && this.route === 'web' && this.targetPin !== null && !this.targetPinLost,
      exactTargetSelected:!!this.selection(), appDetected:this.appDetected,
      reason:busy?(exact.typing?'Dots shows Nova is typing in the locked conversation.':'Nexus detected activity in the locked conversation.')
        :exact?'Connected to the locked chat. No visible activity in the latest check; the turn may still be running.'
        :this.exactSupported && this.selection()?.health?.state==='ready'?'Waiting for a fresh activity check from the locked chat.':this.reason,
      quietMs:recent ? Math.max(0,now-this.quiet) : 0, quietObserved:recent,
      observationAgeMs:this.model.lastObservation ? now-this.model.lastObservation.at : null,
      exactObservationAt:exact?.reviewEpoch===this.reviewEpoch?exact.reviewAt:null,
      exactObservationEpoch:this.reviewEpoch,
      exactObservationResetReason:this.reviewResetReason??null,
      exactObservationAgeMs:this.exactObservation?this.steadyClock()-this.exactObservation.reviewAt:null,
      exactObservation:exact ? {busy:exact.busy,hasText:exact.hasText} : null,
      manualPreflight:exact?.manualCode??null,
      manualDeliveryPending:!!(manualPending||this.manualRPC),
      qualificationManualRPC:!!this.manualRPC&&!this.manualRPC?.automatic,
      qualificationAutoRPC:!!this.manualRPC?.automatic,
      webBrowserCue:{state:exact?.browserTool??'unavailable',ageMs:exact?now-exact.at:null,
        observedForMs:exact?exact.at-exact.toolSince:null}, 
      webTypingCue:{state:exact?(exact.typing?'present':'not-observed'):'unavailable',ageMs:exact?now-exact.at:null,
        observedForMs:exact?exact.at-exact.typingSince:null},
      sendEnabled:!!(manualGrant&&this.manualContract&&this.armed&&this.selection()?.health?.state==='ready'
        &&this.documentPin&&this.bridgeSession&&exact?.manualCode==='preflight-ready'
        &&(manualGrant.mode==='manual'||!this.qualificationUsed)&&!manualPending&&!this.manualRPC),
      manualReviewRequired:!!(manualPending&&Number.isFinite(manualPending.at)&&now-manualPending.at>=15000&&!this.manualRPC&&this.selection()),
      sendHold:manualPending?'Check the locked chat for the previous message before sending again.'
        :!manualGrant?'Manual sending is not enabled.':exact?.manualCode==='draft-present'?'The locked chat already has a draft.':
          'Waiting for a fresh, clear check of the locked composer.'};
  }
}
module.exports = {Monitor,DOTS_URL,resolveTargetUrl,WEB_PROBE_MIN_MS};






