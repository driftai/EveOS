/* WatchFusion 8x-r5: bounded release/decoder proof and source-stall hold eligibility.
 * Observation only. The existing viewer arbiter remains the sole actuator.
 * No speaker phase is inferred from YouTube's currentTime().
 */
(() => {
  'use strict';
  const LATE_RELEASE_RETRY_WINDOW_MS = 22000;
  const bounded = (n, min, max) => Number.isFinite(n) && n >= min && n <= max;
  const stableReference = io => io.referenceTrusted?.()===true && io.sourceBuffering?.()!==true && io.mirrorContradicted?.()!==true;
  const rateReference = io => io.sourceReferenceQualified?.(100)===true && stableReference(io);
  function createReleaseEvidence() {
    let postRelease = null;
    function reset() { postRelease = null; }
    function start(at) {
      postRelease = {at, previous:null, sampleAt:0, firstAt:null,
        lastAdvanceAt:null, invalid:false, sourceFault:false, interrupted:false};
    }
    function observe(nowMs, io) {
      const p = postRelease;
      if (!p || nowMs-p.at > LATE_RELEASE_RETRY_WINDOW_MS || p.invalid || p.sourceFault) return;
      const state = io.state();
      // Decoder startup can buffer before the first advance. A later interruption changes the measured lag.
      if (state === 3 && p.firstAt !== null) p.interrupted = true;
      if (nowMs-p.at > 12000) return;
      if (io.sourceBuffering?.() || io.referenceTrusted?.() !== true || (io.hostLinked && io.hostFineHoldTrusted?.() !== true)) {
        p.sourceFault = true;
        return;
      }
      if (state !== 1) return;
      const current = io.current();
      if (!Number.isFinite(current)) { p.invalid = true; return; }
      if (p.previous === null) { p.previous = current; p.sampleAt = nowMs; return; }
      const dt = nowMs-p.sampleAt, delta = current-p.previous;
      if (dt <= 0) return;
      if (delta < -.05 || delta > dt/1000*io.baseRate*1.8+.3) {
        p.invalid = true;
        return;
      }
      // Accumulate sub-frame polls. Rebaselining on every short tick can
      // prevent a genuinely advancing decoder from ever proving 120 ms.
      if (delta < .12 && dt < 1000) return;
      if (p.lastAdvanceAt !== null && nowMs-p.lastAdvanceAt > 1000) p.invalid = true;
      if (delta >= .12 && dt <= 1000) {
        if (p.firstAt === null) p.firstAt = nowMs;
        p.lastAdvanceAt = nowMs;
      }
      p.previous = current;
      p.sampleAt = nowMs;
    }
    function qualified(c, nowMs) {
      const p = postRelease;
      return !!(p && c.releaseVerified && c.releasedAt === p.at && nowMs-p.at <= 12000 && !p.invalid && !p.sourceFault && !p.interrupted
        && p.firstAt !== null && p.lastAdvanceAt !== null && p.firstAt-p.at >= 0
        && p.firstAt-p.at <= 1200 && nowMs-p.firstAt >= 1600
        && nowMs-p.lastAdvanceAt <= 550);
    }
    function snapshot(c, nowMs) {
      const p = postRelease;
      return p ? {firstProgressDelayMs:p.firstAt === null ? null : Math.round(p.firstAt-p.at),
        invalid:p.invalid, sourceFault:p.sourceFault, qualified:qualified(c,nowMs)} : null;
    }
    function canRetry(c) {
      const p = postRelease;
      return !!(p && c?.releasedAt === p.at && p.firstAt !== null && !p.interrupted && !p.invalid && !p.sourceFault);
    }
    return {reset, start, observe, qualified, snapshot, canRetry};
  }
  function sourceRecoveryHoldEligible({error,recovery,trust,uncertainty,rates,buffering}) {
    return error <= -.20 && error >= -.44 && trust === true && buffering !== true
      && bounded(uncertainty, 0, 70) && Array.isArray(rates) && rates.length === 1 && Math.abs(rates[0]-1) < .01
      && recovery && Number.isInteger(recovery.sequence) && recovery.sequence > 0
      && bounded(recovery.ageMs, 900, 15000)
      && recovery.source === 'live' && recovery.reference === 'linked-tab'
      && !recovery.authorityBuffering && Number.isFinite(recovery.uncertaintyMs)
      && recovery.uncertaintyMs <= 70;
  }
  function createSourceRecoveryGate() {
    const consumed = new Set();
    let candidate = null;
    function cancelCandidate() { candidate = null; }
    function consider({error,io,scope,nowMs}) {
      const recovery = io.recentSourceRecovery?.();
      const key = recovery ? scope.split(':').slice(0,-1).join(':')+':'+recovery.sequence : '';
      const qualified = sourceRecoveryHoldEligible({error,recovery,
        trust:io.referenceTrusted?.(), uncertainty:io.referenceUncertaintyMs?.(),
        rates:io.availableRates(), buffering:io.sourceBuffering?.()});
      if (!qualified || consumed.has(key) || !Number.isFinite(nowMs)) { candidate = null; return false; }
      if (!candidate || candidate.key !== key || Math.abs(candidate.error-error) > .08) candidate = {key,error,at:nowMs};
      if (nowMs-candidate.at < 1500) return false;
      consumed.add(key);
      candidate = null;
      return true;
    }
    return {consider, cancelCandidate, count:() => consumed.size};
  }
  // One safe per-video decision after a long, genuine, progressing, stable lead.
  // A 1x TV cannot be fine-rate nudged; never turn 150ms into a blind keyframe seek.
  // Only hold if predicted pause duration is >=80ms *after* known release latency.
  // Otherwise adjust the NEXT release model <=40ms with no current playback action.
  function createFixedRateFineGate() {
    const spent=new Set();let candidate=null,reason='idle',decisions=0;
    function cancelCandidate(){candidate=null;}
    function snapshot(){return {reason,decisions,watching:!!candidate};}
    function consider({scope,nowMs,error,io,verifiedFixed=false,releaseLatencyMs,quietStallMs}) {
      const key=scope.split(':').slice(0,3).join(':');
      const precision=io.referenceUncertaintyMs?.(); const rates=io.availableRates?.();
      // Mirror isolation permits model learning only, never a live hold or seek.
      const c=globalThis.watchFusionPlayout?.status?.(), mirrored=io.mirrorContradicted?.()===true;
      const modelOnly=Number.isFinite(error)&&error>=.11&&error<=.24;
      const isolated=mirrored&&modelOnly&&c?.source==='live'&&c.reference==='linked-tab'
        &&c.authorityBuffering!==true&&Number.isFinite(c.sourcePhaseMs)&&Math.abs(c.sourcePhaseMs)<=15
        &&Number.isFinite(c.uncertaintyMs)&&c.uncertaintyMs>=0&&c.uncertaintyMs<=20
        &&Number.isFinite(quietStallMs)&&quietStallMs>=30000;
      const fixed=Array.isArray(rates) && ((rates.length===1&&Math.abs(rates[0]-io.baseRate)<.01)
        ||(modelOnly&&verifiedFixed===true&&rates.some(x=>Number.isFinite(x)&&Math.abs(x-io.baseRate)<.01)));
      const good=io.hostLinked!==true && io.state?.()===1 && io.referenceTrusted?.()===true
        && io.sourceBuffering?.()!==true && (!mirrored||isolated)
        && fixed && bounded(precision, 0, 45)
        && Number.isFinite(error) && ((error<=-.125 && error>=-.28)||(error>=.11 && error<=.24))
        && bounded(releaseLatencyMs, 0, 2000) && Number.isFinite(quietStallMs) && quietStallMs>=15000;
      if(spent.has(key)){reason='already-consumed-for-video';candidate=null;return null;}
      if(!good){reason='capability-or-evidence-unverified';candidate=null;return null;}
      if(!candidate || candidate.key!==key || Math.abs(candidate.error-error)>.035 || nowMs-candidate.lastAt>1000) {
        candidate={key,error,at:nowMs,lastAt:nowMs,samples:1};reason='dwell';return null;
      }
      candidate.samples++;candidate.lastAt=nowMs;
      if(nowMs-candidate.at<12000 || candidate.samples<8){reason='dwell';return null;}
      spent.add(key);candidate=null;decisions++;
      if(error>0){reason=isolated?'next-release-mirror-isolated-model-only':'next-release-lag-bias-only';return {action:'learn',reason};}
      // Never attempt a zero-duration hold: TV pause/play may introduce a new decoder stall.
      if(-error*1000-releaseLatencyMs>=80 && -error*1000-releaseLatencyMs<=280) {
        reason='one-qualified-hold';return {action:'hold'};
      }
      reason='model-only-learning';return {action:'learn'};
    }
    function refine(input, model, lastStallAt, save, noteChange) {
      const {error, nowMs} = input;
      const decision = consider({...input, releaseLatencyMs:model.releaseLatencySec*1000,quietStallMs:Math.min(1e9,nowMs-lastStallAt)});
      if (decision?.action === 'learn') {
        const priorMs = Math.round(model.releaseLatencySec*1000);
        const bias = Math.min(.04, Math.max(-.04, error*.25));
        model.releaseLatencySec = Math.min(2, Math.max(0, model.releaseLatencySec+bias));
        save();
        noteChange({beforeMs:priorMs,
          afterMs:Math.round(model.releaseLatencySec*1000),errorMs:Math.round(error*1000),reason:decision.reason});
      }
      return decision?.action;
    }
    return {consider,refine,cancelCandidate,snapshot};
  }
  // A hard-budgeted rejoin for a *verified fixed-rate* TV after a stable
  // post-resume phase plateau. Reuses the existing paused/keyframe-aware arbiter
  // actuator; it does not seek itself, synthesize clock confidence or infer sound.
  function createFixedRatePlateauRecoveryGate() {
    const videos = new Map();
    let candidate=null,reason='idle',total=0;
    function cancelCandidate(){candidate=null;}
    function snapshot(){return {reason,attempts:total,watching:!!candidate};}
    function consider({scope,nowMs,error,io,quietStallMs,quietRejoinMs,leadSec,verifiedFixed=false}) {
      if(typeof scope!=='string' || scope.split(':').length<4 || !Number.isFinite(nowMs)){
        reason='invalid-scope-or-clock';candidate=null;return null;
      }
      const videoKey=scope.split(':').slice(0,3).join(':');
      const history=videos.get(videoKey);
      if(history && (history.count>=2 || history.segments.has(scope) || nowMs-history.lastAt<45000)){
        reason='per-video-segment-or-cooldown-budget';candidate=null;return null;
      }
      const precision=io.referenceUncertaintyMs?.(), rates=io.availableRates?.();
      const validPhase=Number.isFinite(error) && ((error>=.24 && error<=.43) || (error<=-.27 && error>=-.43));
      const fixed=Number.isFinite(io.baseRate) && Math.abs(io.baseRate-1)<.01 &&
        ((Array.isArray(rates) && rates.length===1 && Number.isFinite(rates[0]) &&
          Math.abs(rates[0]-io.baseRate)<.01) || verifiedFixed===true);
      const safe=validPhase && fixed && io.hostLinked!==true && io.state?.()===1 && stableReference(io) &&
        bounded(precision, 0, 40) && Math.abs(error)*1000-precision>=180 &&
        Number.isFinite(quietStallMs) && quietStallMs>=20000 &&
        Number.isFinite(quietRejoinMs) && quietRejoinMs>=30000 && bounded(leadSec, .35, 10);
      if(!safe){reason='precision-capability-or-healthy-playback-unverified';candidate=null;return null;}
      // Landing-aware rejoin is safe only if the paused seek can land without
      // a new network fetch. No blind keyframe hop, reload or pause/play pulse.
      const target=Number(io.target?.(nowMs));
      const needed=target+leadSec+1.5;
      if(!Number.isFinite(target)||!Number.isFinite(needed)||needed<0 ||
         io.buffered?.(needed)!==true){reason='unbuffered-landing-risk';candidate=null;return null;}
      if(!candidate||candidate.scope!==scope||Math.sign(candidate.error)!==Math.sign(error)||
         Math.abs(candidate.error-error)>.045||nowMs-candidate.lastAt>1000||nowMs<candidate.lastAt){
        candidate={scope,error,since:nowMs,lastAt:nowMs,samples:1};reason='stable-plateau-dwell';return null;
      }
      candidate.samples++;candidate.lastAt=nowMs;
      if(nowMs-candidate.since<12000||candidate.samples<8){reason='stable-plateau-dwell';return null;}
      const rec=history||{count:0,lastAt:-Infinity,segments:new Set()};
      rec.count++;rec.lastAt=nowMs;rec.segments.add(scope);videos.set(videoKey,rec);
      // Bound in-memory history without affecting recent per-video budgets.
      if(videos.size>32)videos.delete(videos.keys().next().value);
      candidate=null;total++;reason='bounded-rejoin-qualified';
      return {action:'rejoin'};
    }
    return {consider,cancelCandidate,snapshot};
  }
  // R14x: a follower's post-release callback and its decoder cannot both own recovery.
  // This policy observes the iframe media timeline only; it never controls the player.
  function createTvRecoveryOwner() {
    let identity='', releasedAt=-Infinity, last='idle', blocks=0, held={since:-1,lastAt:-1,reads:0};
    let retryCandidate=null, retriedThisVideo=false;
    const mediaKey = value => String(value||'').split(':').slice(0,3).join(':');
    function scope(value) {
      const key=mediaKey(value);
      if (key!==identity) {identity=key;releasedAt=-Infinity;held={since:-1,lastAt:-1,reads:0};retryCandidate=null;retriedThisVideo=false;last='new-video';}
    }
    function release(value,at) {scope(value);if(Number.isFinite(at)&&at>releasedAt){releasedAt=at;retryCandidate=null;last='release-observed';}}
    function block(value,at,error,why,io) {
      scope(value);
      if (!io?.follower || io?.linkedSourceActive?.()!==true || io.hostLinked || why==='manual') return false;
      const age=at-releasedAt;
      if (!(Number.isFinite(age)&&age>=0&&age<25000&&Number.isFinite(error))) return false;
      if (why==='stall' || (Math.abs(error)>4 && io.referenceTrusted?.()===true)) return false; if(why==='rejoin'&&globalThis.WatchFusionDecoderRescue?.canOwnPostRelease?.(io,at,error)===true){retryCandidate=null;last='decoder-guard-owned';return false;}
      // One buffered retry per video, after proven motion and stable large lag.
      // Stalled/buffering/untrusted players retain decoder-first ownership.
      const target=io.target?.(at), current=io.current?.();
      const uncertainty=io.referenceUncertaintyMs?.();
      // Gather valid motion during the existing cooldown, without releasing before 4.5s.
      const candidateOk=!retriedThisVideo && age>=2300 && age<20000 && io.valid?.()!==false &&
        error>=2.5 && error<=4 && io.state?.()===1 && rateReference(io) &&
        bounded(uncertainty, 0, 35) &&
        Number.isFinite(target) && Number.isFinite(current) && Math.abs(target-current-error)<=.14 &&
        io.buffered?.(target+4)===true;
      if(candidateOk) {
        const c=retryCandidate;
        const stable=!!c && at>=c.lastAt && at-c.lastAt<=1500 &&
          Math.abs(c.error-error)<=.14 && current>=c.current;
        if(!stable)retryCandidate={since:at,lastAt:at,error,current,reads:1,progress:0};
        else {
          const dt=(at-c.lastAt)/1000,dp=current-c.current;
          // Duplicate callbacks do not advance or erase measured motion.
          if(dt===0 && Math.abs(dp)<=.001 && Math.abs(c.error-error)<=.001) {last='post-release-duplicate-blocked';blocks++;return true;}
          if(dt>0 && dp>=dt*.5 && dp<=dt*1.5) {
            c.lastAt=at;c.current=current;c.error=error;c.reads++;c.progress+=dp;
            if(age>=4500 && at-c.since>=2200 && c.reads>=4 && c.progress>=1.2) {
              retriedThisVideo=true;retryCandidate=null;
              last='one-buffered-post-release-retry';return false;
            }
          } else retryCandidate=null;
        }
      } else retryCandidate=null;
      last='post-release-duplicate-blocked';blocks++;return true;
    }
    function motion({value,at,playing,buffering,ready,hidden,state,rate,stalledMs,sourceLive}) {
      scope(value);
      const clear=()=>{held={since:-1,lastAt:-1,reads:0};};
      if(!identity || !Number.isFinite(at)||hidden||!playing||buffering||ready!==false||sourceLive!==true){clear();return 'not-eligible';}
      if(state==='advancing'&&Number.isFinite(rate)&&rate>=70&&rate<=135){clear();last='decoder-advancing';return 'advancing';}
      if(state!=='held'||!Number.isFinite(rate)||rate<0||rate>15){clear();last='motion-unverified';return 'observe';}
      if(held.since<0||at<held.lastAt||at-held.lastAt>1500)held={since:at,lastAt:at,reads:1};
      else if(at>held.lastAt) {held.lastAt=at;held.reads++;}
      const duration=at-held.since;
      if(held.reads>=4&&duration>=1200&&Math.max(Number(stalledMs)||0,duration)>=6500){last='decoder-first-qualified';return 'decoder';}
      last='held-witness-building';return 'observe';
    }
    function heldMs(at){return held.since>=0&&Number.isFinite(at)?Math.max(0,at-held.since):0;}
    function snapshot(){return {owner:last,blocks,heldReads:held.reads};}
    return {scope,release,block,motion,heldMs,snapshot};
  }
  // The stable lag plus the lead at play() estimates the decoder's start delay.
  // Reuse it for one buffered retry without changing the stored latency model.
  function createLateReleaseRetryGate() {
    const attempts = new Set();
    let candidate = null;
    function consider({scope, nowMs, error, io, correction}) {
      const c = correction;
      const ageMs = nowMs - c?.releasedAt;
      const precisionMs = io.referenceUncertaintyMs?.();
      const target = io.target(nowMs);
      const latency = (c?.releaseLeadSec + error) / io.baseRate;
      const eligible = c?.automaticRelease && io.follower === true && !io.hostLinked &&
        io.state() === 1 && io.referenceTrusted?.() === true &&
        io.sourceReferenceQualified?.() === true && Number.isFinite(c.releaseLeadSec) &&
        !io.sourceBuffering?.() && !io.mirrorContradicted?.() &&
        bounded(precisionMs, 0, 35) &&
        error >= .65 && error <= 2.5 && ageMs >= 4000 && ageMs <= LATE_RELEASE_RETRY_WINDOW_MS &&
        Math.abs(target - c.releaseTarget - ageMs / 1000 * io.baseRate) <= .08 &&
        latency >= .35 && latency <= 2;
      if (!eligible || attempts.has(scope)) { candidate = null; return null; }
      if (candidate?.scope !== scope || candidate.correction !== c || nowMs - candidate.lastAt > 1000 ||
          Math.abs(candidate.error - error) > .06) {
        candidate = {scope, correction: c, since: nowMs, lastAt: nowMs, error};
        return null;
      }
      candidate.lastAt = nowMs;
      return nowMs - candidate.since >= 2500 ? latency : null;
    }
    function spend(scope) {
      if (attempts.size >= 32) attempts.delete(attempts.values().next().value);
      attempts.add(scope);
      candidate = null;
    }
    return {consider, spend};
  }

  // Bounded source-qualified rate trials for TVs with unproven speed control.
  function createTvRateRecheckGate() {
    const spent=new Map(), plateauUsed=new Set();let candidate=null,reason='idle',attempts=0,lock=null;
    const videoKey=scope=>String(scope||'').split(':').slice(0,3).join(':');
    function settle(scope, verdict, job, io) {
      const trial=spent.get(videoKey(scope));
      if(trial?.scope!==scope)return;
      trial.verdict=verdict;
      trial.settled=job?.valid?.()===true&&io?.valid?.()===true&&io?.state?.()===1&&io?.referenceTrusted?.()===true&&io?.sourceReferenceQualified?.(100)===true&&!io?.sourceBuffering?.()&&!io?.mirrorContradicted?.();
      const elapsed=(io?.now?.()-job?.probe?.nowMs)/1000;
      const extra=(io?.current?.()-job?.probe?.current)-elapsed*io?.baseRate;
      const expected=(job?.rate-io?.baseRate)*elapsed;
      trial.motion=Number.isFinite(elapsed)&&elapsed>=.5&&elapsed<=12&&Math.sign(extra)===Math.sign(expected)&&
        Math.abs(extra)>=.12&&Math.abs(extra-expected)<=.07;
      if(!trial.finish && !verdict && (trial.error>=.45 || (trial.error>=.25 && trial.motion)))trial.mayFinish=true;
      trial.tailEligible=!trial.finish&&verdict!=='rejected'&&trial.motion&&Math.sign(expected)===Math.sign(trial.error)&&Number.isFinite(trial.startTarget)&&Number.isFinite(trial.startPos)&&Math.abs(trial.startTarget-trial.startPos-trial.error)<=.035&&Math.abs(job.probe.current-trial.startPos)<=.035&&Math.abs(io?.target?.(io.now())-trial.startTarget-elapsed*io.baseRate)<=.08&&io?.valid?.()===true&&job?.valid?.()!==false&&io?.state?.()===1&&io?.referenceTrusted?.()===true&&io?.sourceReferenceQualified?.(100)===true&&!io?.sourceBuffering?.()&&!io?.mirrorContradicted?.();trial.tailResidual=trial.tailEligible?io.target(io.now())-io.current():null;
      // An inconclusive source-witness loss can earn a bounded continuation, not a rejected command.
      const veto=!verdict&&io?.state?.()===1&&io?.sourceReferenceQualified?.(100)===false&&io?.sourceBuffering?.()!==true&&io?.mirrorContradicted?.()!==true&&Number.isFinite(elapsed)&&elapsed>=0;
      trial.resume=veto&&(trial.expedited===true
        ? trial.retries<2&&job?.valid?.()!==false&&io?.valid?.()!==false&&elapsed<=12&&(trial.motion||(elapsed<.55&&trial.retries===0&&Number.isFinite(extra)&&Math.abs(extra)<=Math.abs(expected)+.07))
        : !trial.expedited&&!trial.finish&&!trial.earlyVetoRetried&&job?.valid?.()===true&&io?.valid?.()===true&&elapsed<.55&&Number.isFinite(extra)&&Math.abs(extra)<=.055&&Number.isFinite(expected)&&Math.abs(expected)<.15);
    }
    // A new disturbance after a genuinely healthy lock is not the same failed
    // episode. Never rearm an ineffective or rejected actuator from a lock flag.
    function observeLock(scope,nowMs,error,io){
      if(candidate&&(candidate.raw||candidate.grossAt!=null)&&(candidate.scope!==scope||(candidate.raw&&(!Number.isFinite(io.referenceUncertaintyMs?.())||io.referenceUncertaintyMs()<0||io.referenceUncertaintyMs()>35))||io.state?.()!==1||io.valid?.()===false||io.sourceBuffering?.()===true||io.mirrorContradicted?.()===true||io.sourceReferenceQualified?.(100)!==true||io.referenceTrusted?.()!==true)){if(candidate.raw)candidate=null;else {candidate.grossAt=null;candidate.grossReads=0;}}
      const key=videoKey(scope),prior=spent.get(key);
      if(!prior||prior.scope!==scope||prior.verdict==='rejected'||(!(prior.motion||prior.verdict==='honored')&&(io.valid?.()!==true||io.follower!==true||io.hostLinked===true))||
        !Number.isFinite(error)||Math.abs(error)>.05||io.state?.()!==1||io.sourceReferenceQualified?.(100)!==true||
        io.referenceTrusted?.()!==true||io.sourceBuffering?.()||io.mirrorContradicted?.()||
        !Number.isFinite(io.referenceUncertaintyMs?.())||io.referenceUncertaintyMs()<0||io.referenceUncertaintyMs()>35){lock=null;return;}
      const pos=io.current?.(),target=io.target?.(nowMs);
      if(!Number.isFinite(pos)||!Number.isFinite(target)||Math.abs(target-pos)>.05){lock=null;return;}
      if(!lock||lock.scope!==scope||nowMs-lock.last>1000||nowMs<lock.last||
        Math.abs(pos-lock.pos-(nowMs-lock.last)*io.baseRate/1000)>.06)lock={scope,at:nowMs,last:nowMs,pos};
      lock.last=nowMs;lock.pos=pos;
      if(nowMs-lock.at>=15000){if(prior.motion||prior.verdict==='honored'){spent.delete(key);candidate=null;lock=null;reason='healthy-lock-rearmed';}else prior.lockProven=true;}
    }
    function consider({scope,nowMs,error,io,rateHonored,quietStallMs,quietRejoinMs}) {
      const key=videoKey(scope),rates=io.availableRates?.();
      const alternate=Array.isArray(rates) ? rates.filter(r=>Number.isFinite(r)&&r>0&&
        (error<0 ? r>=io.baseRate*.74&&r<=io.baseRate*.96 : r>=io.baseRate*1.04&&r<=io.baseRate*1.26) &&
        (error<=.85 || (r-io.baseRate)*10>=error))
        .sort((a,b)=>Math.abs(a-io.baseRate)-Math.abs(b-io.baseRate))[0] : null;
      const prior=spent.get(key);
      if(prior?.plateauFinal===true&&prior.scope===scope){reason='per-video-trial-spent';candidate=null;return null;}
      // One additional raw-qualified trial after an independently witnessed healthy lock; residual reduction alone cannot rearm.
      const forward=prior&&/^\d+$/.test(scope.split(':').at(-1))&&/^\d+$/.test(prior.scope.split(':').at(-1))&&Number(scope.split(':').at(-1))>Number(prior.scope.split(':').at(-1));
      const endurance=!!prior&&!prior.enduranceRetried&&prior.verdict!=='rejected'&&Math.abs(error)>=.115&&Math.abs(error)<=.43&&nowMs-prior.spentAt>=30000&&quietStallMs>=15000&&quietRejoinMs>=15000&&io.valid?.()===true&&prior.lockProven===true&&(forward||prior.scope===scope);
      const improvement=prior ? Math.abs(prior.error)-Math.abs(error) : 0; const recoveredTrial=!!prior&&!prior.recoveryRetried&&Math.abs(error)>.1005&&Math.abs(error)<=.25&&quietStallMs>=15000&&quietRejoinMs>=15000&&globalThis.WatchFusionDecoderRescue?.postRecoveryRateReady?.(io,nowMs,scope)===true; const interruptedSegment=!!prior&&!prior.requalified&&prior.verdict==null&&(prior.resume===true||prior.tailEligible===true)&&/^\d+$/.test(String(scope).split(':').at(-1))&&/^\d+$/.test(String(prior.scope).split(':').at(-1))&&Number(scope.split(':').at(-1))>Number(prior.scope.split(':').at(-1))&&nowMs-prior.spentAt>=20000&&quietStallMs>=(prior.tailEligible===true?8000:15000)&&quietRejoinMs>=(prior.tailEligible===true?8000:15000)&&Math.abs(error)>=.25&&Math.abs(error)<=.85&&io.valid?.()===true; const requalifying=interruptedSegment||!!prior&&!prior.requalified&&prior.verdict==='honored'&&prior.scope!==scope&&/^\d+$/.test(String(scope).split(':').at(-1))&&nowMs-prior.spentAt>=20000&&quietStallMs>=15000&&quietRejoinMs>=15000&&Math.abs(error)>.1005;
      const earlyRetry=prior?.resume===true&&!prior.expedited&&!prior.earlyVetoRetried&&prior.scope===scope&&Math.sign(error)===Math.sign(prior.error)&&Math.abs(error)>.1005&&Math.abs(error)<=.85&&Math.abs(Math.abs(error)-Math.abs(prior.error))<=.06&&quietStallMs>=15000&&quietRejoinMs>=15000;
      const tail=prior?.tailEligible===true&&!prior.finish&&prior.scope===scope&&Math.sign(error)===Math.sign(prior.error)&&Math.abs(error-prior.tailResidual)<=.06&&Math.abs(error)>.1005&&Math.abs(error)<=.20&&Math.abs(prior.error)-Math.abs(error)>=.12&&Math.abs(error)<=Math.abs(prior.error)*.65;
      const nearFinish=!!prior&&!prior.finish&&prior.scope===scope&&prior.verdict!=='rejected'&&prior.tailEligible===true&&Math.abs(error)<=Math.abs(prior.tailResidual)+.035&&Math.sign(error)===Math.sign(prior.error)&&Math.abs(error)>.1005&&Math.abs(error)<.115&&improvement>=.20&&improvement>=Math.abs(prior.error)*.35&&io.valid?.()===true; const finishing=tail||nearFinish||prior?.mayFinish===true && !prior.finish && prior.scope===scope &&
        ((error>=.115 && error<=.43 && improvement>=.20 && improvement>=prior.error*.35) ||
        (error<=-.115 && error>=-.43 && (improvement>=.25 ||
          (Math.abs(prior.error)>=.25 && Math.abs(prior.error)<.45 && prior.motion && improvement>=.12 && improvement>=Math.abs(prior.error)*.35))));
      // One independent finishing lane after a gross finish or a measured moderate acquisition trial.
      const acquisitionFinish=!!prior&&!finishing&&!prior.finish&&!prior.expedited&&prior.motion===true&&Math.abs(prior.error)>=.25&&Math.abs(prior.error)<=.45&&Math.sign(prior.error)===Math.sign(error)&&improvement>=.10;
      const transportFinish=!!prior&&forward&&prior.motion===true&&prior.settled===true&&!prior.finish&&bounded(Math.abs(error),Math.abs(prior.error)>=.45?.115:.20,.85), wideFinish=!!prior&&!finishing&&prior.scope===scope&&prior.motion===true&&prior.settled===true&&!prior.finish&&Math.abs(prior.error)>=.45&&Math.sign(prior.error)===Math.sign(error)&&improvement>=.075&&bounded(Math.abs(error),.20,.85);
      const plateau=!!prior&&(transportFinish||wideFinish||prior.scope===scope&&(prior.grossFinish===true||acquisitionFinish))&&prior.settled===true&&prior.verdict!=='rejected'&&
        !plateauUsed.has(key)&&plateauUsed.size<128&&nowMs-prior.spentAt>=(wideFinish?3000:acquisitionFinish?15000:30000)&&quietStallMs>=(wideFinish?6000:acquisitionFinish?15000:30000)&&quietRejoinMs>=(wideFinish?6000:acquisitionFinish?15000:30000)&&
        Math.abs(error)>.1005&&Math.abs(error)<=((transportFinish||wideFinish)?.85:.20)&&io.valid?.()===true&&Math.abs(io.baseRate-1)<.01;
      const resuming=prior?.resume===true && prior.expedited===true && prior.scope===scope && error>=.45 && error<=prior.error+.035 && (prior.motion?improvement>=.06:Math.abs(improvement)<=.07);
      if (prior && !finishing && !resuming && !requalifying && !recoveredTrial && !earlyRetry && !endurance && !plateau){reason=prior.expedited&&prior.scope===scope&&error>=.45&&error<=2.5&&(io.sourceReferenceQualified?.(100)!==true||io.referenceTrusted?.()!==true||io.sourceBuffering?.()||io.mirrorContradicted?.())?'rate-trial-awaiting-qualified-reference':'per-video-trial-spent';candidate=null;return null;}
      const precision=io.referenceUncertaintyMs?.();
      const largeLag = error >= .35;
      // Moderate residuals after a release can qualify sooner, but only with raw
      // continuous media progress, not the extrapolated arbiter phase alone.
      const pos=io.current?.(), target=io.target?.(nowMs), early=!finishing&&error>=.25&&error<.35&&
        Number.isFinite(pos)&&Number.isFinite(target)&&Math.abs(target-pos-error)<=.045&&quietStallMs>=5000&&quietRejoinMs>=6000;
      const dt=(nowMs-candidate?.lastAt)/1000, advancing=!!candidate&&dt>0&&dt<=1&&Math.abs(pos-candidate.pos-dt*io.baseRate)<=.06&&Math.abs(target-candidate.target-dt*io.baseRate)<=.035;
      const acquiring=!prior&&error>=.45&&error<=.65&&io.valid?.()===true, aheadPlateau=!prior&&error>=-.45&&error<=-.38&&quietStallMs>=20000&&quietRejoinMs>=25000&&io.valid?.()===true; const rawLane=io.valid?.()===true&&(aheadPlateau||acquiring||interruptedSegment||nearFinish||((!prior||requalifying)&&Math.abs(error)>.1005&&Math.abs(error)<.35)||recoveredTrial||earlyRetry||endurance||plateau||tail||(finishing&&prior?.tailEligible===true&&Math.abs(error-prior.tailResidual)<=.06)), rawAgreement=Number.isFinite(pos)&&Number.isFinite(target)&&Math.abs(target-pos-error)<=.035&&Math.abs(error)*1000-precision>50&&(Math.abs(error)>=.115||(Math.sign(target-pos)===Math.sign(error)&&Math.abs(target-pos)>.1005));
      const fast=rawLane||early&&(!candidate||candidate.fast&&advancing);
      const gross=!finishing&&(resuming||error>=1)&&Number.isFinite(pos)&&Number.isFinite(target)&&Math.abs(target-pos-error)<=.045&&io.valid?.()!==false;
      const eligible=key.split(':').length===3 && rateHonored===false && !!alternate &&
        io.follower===true && io.hostLinked!==true && io.linkedSourceActive?.()===true &&
        rateReference(io) && io.state?.()===1 && bounded(precision, 0, 35) &&
        Number.isFinite(error)&&(error>=-.43||aheadPlateau)&&error<=2.5&&(Math.abs(error)>=.115||rawLane&&Math.abs(error)>.1005||tail||requalifying&&Math.abs(error)>.1005)&&io.valid?.()!==false&&(!(tail||nearFinish||interruptedSegment)||rawLane)&&(!rawLane||rawAgreement)&&
        Number.isFinite(nowMs)&&quietStallMs>=((largeLag||fast)?5000:20000)&&quietRejoinMs>=((largeLag||fast)?6000:25000);
      if(!eligible){
        // An advancing, rate-advertising TV must not fall through to a seek just
        // because fresh source evidence or post-release quiet time is missing.
        const waiting=error>=.45 && error<=2.5 && rateHonored===false && !!alternate &&
          io.follower===true && !io.hostLinked && io.linkedSourceActive?.()===true && io.state?.()===1;
        const timing=io.sourceReferenceQualified?.(100)===true&&io.referenceTrusted?.()===true&&!io.sourceBuffering?.()&&!io.mirrorContradicted?.();
        reason=waiting?'rate-trial-awaiting-qualified-reference':!alternate?'no-advertised-rate-actuator':rateHonored===false&&io.follower===true&&!io.hostLinked&&io.linkedSourceActive?.()===true&&!timing?'rate-trial-awaiting-qualified-reference':rawLane&&(!Number.isFinite(precision)||precision<0||precision>35||Math.abs(error)*1000-precision<=50)?'rate-trial-precision':rawLane&&!rawAgreement?'rate-trial-motion':rateHonored===false&&io.follower===true&&!io.hostLinked&&io.linkedSourceActive?.()===true&&(quietStallMs<((largeLag||fast)?5000:20000)||quietRejoinMs<((largeLag||fast)?6000:25000))?'rate-trial-quiet-time':'source-motion-or-quiet-time-not-qualified';candidate=null;return null;
      }
      if(rawLane&&candidate?.raw&&candidate.scope===scope&&candidate.plateau===plateau&&nowMs===candidate.lastAt)return null;
      if(!candidate || candidate.scope!==scope || candidate.rate!==alternate || candidate.fast!==fast || candidate.raw!==rawLane || candidate.plateau!==plateau || (rawLane&&(!advancing||pos-candidate.pos<dt*io.baseRate*.5||target-candidate.target<dt*io.baseRate*.5)) || Math.sign(candidate.error)!==Math.sign(error) ||
          Math.abs(candidate.error-error)>.035 || nowMs-candidate.lastAt>1000 || nowMs<candidate.lastAt){
        candidate={scope,rate:alternate,error,at:nowMs,lastAt:nowMs,samples:1,fast,raw:rawLane,plateau,pos,target,startPos:pos,startTarget:target,grossAt:gross?nowMs:null,grossReads:gross?1:0};reason='stable-rate-trial-dwell';return null;
      }
      if(!gross||!advancing||candidate.grossAt===null){candidate.grossAt=gross?nowMs:null;candidate.grossReads=gross?1:0;}else candidate.grossReads++;
      const expedited=gross&&candidate.grossAt!==null&&nowMs-candidate.grossAt>=750&&candidate.grossReads>=4;
      candidate.samples++;candidate.lastAt=nowMs;candidate.pos=pos;candidate.target=target;
      const dwellMs=plateau?12000:acquiring?1250:rawLane?2500:finishing ? 4000 : (largeLag||fast) ? 2500 : 10000;
      if(!expedited&&(resuming||nowMs-candidate.at<dwellMs || candidate.samples<(acquiring?6:8)||(rawLane&&pos-candidate.startPos<(nowMs-candidate.at)/1000*io.baseRate*.7))){reason='stable-rate-trial-dwell';return null;}
      if(plateau)plateauUsed.add(key);
      spent.set(key,{scope,error,plateauFinal:plateau,grossFinish:!plateau&&finishing&&Math.abs(prior?.error)>=.85,spentAt:nowMs,enduranceRetried:!!prior?.enduranceRetried||endurance,requalified:!!prior?.requalified||requalifying,recoveryRetried:!!prior?.recoveryRetried||recoveredTrial,earlyVetoRetried:!!prior?.earlyVetoRetried||earlyRetry,finish:finishing||recoveredTrial||plateau,expedited:expedited||resuming,retries:resuming?prior.retries+1:0,startPos:pos,startTarget:target});
      candidate=null;attempts++;reason=plateau?(transportFinish?'qualified-transport-plateau-once':wideFinish?'qualified-wide-plateau-once':acquisitionFinish?'qualified-acquisition-plateau-once':'qualified-post-gross-plateau-once'):endurance?'qualified-endurance-rate-retry':interruptedSegment?'single-interrupted-segment-requalify':acquiring?'qualified-acquisition-rate-trial':earlyRetry?'single-early-reference-retry':finishing?'single-advertised-rate-finish':'single-advertised-rate-trial';
      return {rate:alternate};
    }
    return {consider,settle,observeLock,snapshot:()=>({reason,attempts,watching:!!candidate||reason==='rate-trial-awaiting-qualified-reference'})};
  }

  // The duration estimate is a ceiling, not a reason to keep moving past the target.
  // A raw reading can stop a burst early; only settled evidence may prove success.
  function viewerRateBrake(job,io,nowMs) {
    if(job.recheck!==true || io.follower!==true || io.hostLinked===true || io.linkedSourceActive?.()!==true ||
       Math.abs(job.before)<.10 || !rateReference(io)) return false;
    const error=io.target(nowMs)-io.current(), precision=io.referenceUncertaintyMs?.();
    return Number.isFinite(error)&&bounded(precision, 0, 35)&&
      Math.sign(job.before)*error<=.025;
  }

  // Classify actual raw IFrame timeline movement, not an API rate-setting ack.
  // Short subsecond bursts otherwise end before the old 1600ms probe begins.
  function classifyRateProbe(job,io,nowMs) {
    const elapsed=(nowMs-job?.probe?.nowMs)/1000;
    if(!bounded(elapsed, .55, 15)||io.state?.()!==1||!stableReference(io)) return 'unverified';
    const current=io.current?.(),start=job.probe.current,base=io.baseRate,trial=job.rate;
    if(![current,start,base,trial].every(Number.isFinite))return 'unverified';
    const actual=current-start-base*elapsed,expected=(trial-base)*elapsed;
    if(Math.abs(expected)<.11 || current-start<elapsed*.4 || current-start>elapsed*1.6)return 'unverified';
    if(Math.abs(actual-expected)<=Math.min(.07,Math.abs(expected)*.38))return 'honored';
    if(Math.abs(actual)<=Math.min(.055,Math.abs(expected)*.32))return 'rejected';
    return 'unverified';
  }

  // A delayed callback may restore ordinary playback, but cannot certify an on-time
  // release or teach a device's latency. Identity is checked even without a tick.
  function timedCompletion(expected, active, io) {
    if (!expected || expected !== active || expected.valid?.() === false || io.valid?.() === false) return 'stale';
    const lateness = io.now()-expected.dueAt;
    return !Number.isFinite(lateness) || lateness > 150 ? 'late' : 'on-time';
  }
  globalThis.WatchFusionReleaseEvidence = Object.freeze({timedCompletion,
    createReleaseEvidence, sourceRecoveryHoldEligible, createSourceRecoveryGate,
    createFixedRateFineGate, createFixedRatePlateauRecoveryGate, createLateReleaseRetryGate,
    createTvRateRecheckGate, classifyRateProbe, viewerRateBrake, tvRecoveryOwner:createTvRecoveryOwner()
  });
})();
