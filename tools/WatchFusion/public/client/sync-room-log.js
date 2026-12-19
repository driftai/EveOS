/* In-memory, redacted room-timing trace. No microphone, URLs, tokens or automatic uploads. */
(() => {
  const panel = document.getElementById('syncRoomLog');
  const area = document.getElementById('syncRoomLogText');
  if (!panel || !area) return;
  const copy = document.getElementById('syncRoomLogCopy');
  const clear = document.getElementById('syncRoomLogClear');
  const count = document.getElementById('syncRoomLogCount');
  const MAX_ENTRIES = 1200, MAX_EVENTS = 1800, MAX_AGE = 1800000;
  let droppedSnapshots=0,droppedEvents=0; const eventRetention=window.WatchFusionSyncEventRetention?.create?.(), fullscreenArchive=window.WatchFusionFullscreenObservation?.createArchive?.();
  // Correction burst: 500 ms snapshots for 6 s reveal landing/rebound; local-only, normal cadence 4.5 s.
  const BURST = /^(?:host-source-(?:rejoin-accepted|landing-incomplete|backoff|settled)|host-rejoin-accepted|rejoin-landing|zero-converge-pulse)$/;
  let burstUntil = -Infinity, lastHealthKey = '', lastHealthCritical = false;
  let soloCopyScope = ''; let entries = [], events = [], roomScope = '', lastPeers = new Map(), lastRowsByMember = new Map(), lastKey = '', lastAt = 0, requestAt = -Infinity;
  let lastRendered = '', lastSegmentKey = '', segmentSequence = 0, preview=null;
  let observedSong = 0, lastSongKey = '', trackSummaries=[], previousActivity=null;
  let plateauScope = '', plateauSamples = [];
  const finite = value => typeof value === 'number' && Number.isFinite(value) ? Math.round(value) : null;
  const title = value => typeof value === 'string' ? value.replace(/(?:https?:\/\/|www\.)\S+/gi,'[link]').replace(/[\u0000-\u001f\u007f]/g,' ').trim().slice(0,110)||null : null;
  const timeMs = sec => Number.isFinite(sec) && sec>=0 && sec<43200 ? Math.round(sec*1000) : null;
  function song() {
    const m=window.watchFusionLinkedTab?.metadata?.()||{}, linked=window.watchFusionLinkedTab?.active?.()===true;
    const key=String(m.pageUrl||m.title||(!linked?state?.source?.videoId:'')||'')+'|'+(Number.isInteger(m.index)?m.index:'');
    if (key!=='|' && key!==lastSongKey) {observedSong++;lastSongKey=key;}
    const dur=timeMs(Number(m.duration)),pos=timeMs(Number(m.currentTime));
    const idx=Number.isInteger(m.index)&&m.index>=0?m.index+1:null;
    const total=Array.isArray(m.queue)?m.queue.length:Number(m.queueLength??m.totalTracks);
    return {observedSong:observedSong||null,playlistIndex:idx,playlistTotal:Number.isInteger(total)&&total>0&&total<=10000?total:null,
      title:title(m.title||state?.source?.title),durationMs:dur,elapsedMs:pos,remainingMs:dur!==null&&pos!==null?Math.max(0,dur-pos):null};
  }
  const clock = ms => Number.isFinite(ms)?Math.floor(ms/60000)+':'+String(Math.floor(ms/1000)%60).padStart(2,'0'):'?';
  const currentScope = () => roomId && session ? [roomId,session.memberId].join(':') : '';
  function recover(peer) {
    const d=peer.hostRecovery;if(!d)return null;
    const reasons=/^[a-z-]{1,42}$/;
    return {outcome:reasons.test(d.outcome)?d.outcome:null,stage:reasons.test(d.stage)?d.stage:null,
      reference:reasons.test(d.reference)?d.reference:null,attempts:finite(d.attempts),witnesses:finite(d.witnesses),peerCount:finite(d.peerCount),
      peerSpreadMs:finite(d.peerSpreadMs),hostErrorMs:finite(d.hostErrorMs),peerErrorMs:finite(d.peerErrorMs),
      gapMs:finite(d.gapMs),dwellMs:finite(d.dwellMs),verifyMs:finite(d.verifyMs),linkedSource:linked(d.linkedSource)};
  }
  function linked(d) {
    if(!d||typeof d!=='object')return null;
    const reasons=/^[a-z-]{1,42}$/;
    return {outcome:reasons.test(d.outcome)?d.outcome:null,stage:reasons.test(d.stage)?d.stage:null,attempts:finite(d.attempts),
      witnesses:finite(d.witnesses),errorMs:finite(d.errorMs),verifyMs:finite(d.verifyMs),
      beforeMs:finite(d.beforeMs),residualMs:finite(d.residualMs),progressMs:finite(d.progressMs),contradictedMs:finite(d.contradictedMs)};
  }
  function sensor(d) {
    if(!d||typeof d!=='object')return null;
    return {domain:/^[a-z-]{1,20}$/.test(d.domain)?d.domain:null,heldMs:finite(d.heldMs),cadenceMs:finite(d.cadenceMs),
      clockBoundMs:finite(d.clockBoundMs),clockState:/^[a-z]{1,10}$/.test(d.clockState)?d.clockState:'unknown',
      timelineState:/^(?:advancing|slow|held|jumped|unverified)$/.test(d.timelineState)?d.timelineState:null,
      timelineRatePct:Number.isFinite(d.timelineRatePct)&&d.timelineRatePct>=0&&d.timelineRatePct<=300?finite(d.timelineRatePct):null,audibleOutput:/^[a-z-]{1,12}$/.test(d.audibleOutput)?d.audibleOutput:'unknown'};
  }
  function decoder(v) {
    if(!v||typeof v!=='object'||Array.isArray(v))return null;
    const word=x=>typeof x==='string'&&/^[a-z][a-z-]{0,41}$/.test(x)?x:null;
    const count=x=>typeof x==='number'&&Number.isFinite(x)&&x>=0&&x<=600000?Math.round(x):null;
    return {outcome:word(v.outcome),steps:count(v.steps),healthyProgressMs:count(v.healthyProgressMs),
      stallMs:count(v.stallMs),stallSteps:count(v.stallSteps),arbiterReason:word(v.arbiterReason),replayLoads:count(v.replayLoads)};
  }
  const localRecovery = () => ({hostRecovery:{...(window.WatchFusionHostPeerRecovery?.diagnostics?.()??{}),
    linkedSource:window.WatchFusionHostSourceConverge?.diagnostics?.()??null}});
  function outputIdentity(fresh) {
    const outs=fresh.map(p=>p.sensor?.audibleOutput||'unknown');
    return !outs.length?null:outs.includes('both')?'double-audio':outs.includes('source-tab')?'source-tab-audible':
      outs.includes('unknown')?'unknown':outs.every(o=>o==='none')?'none-audible':'room-players';
  }
  function group(rows) {
    const fresh=rows.filter(p=>p.playing&&!p.buffering&&p.comparisonOffsetMs!==null&&p.reportAgeMs!==null&&p.reportAgeMs<=2700&&
      !p.signals.includes('UNTRUSTED_PLAYER_OFFSET'));
    const usable=fresh.filter(p=>['player','both'].includes(p.sensor?.audibleOutput)),outputs=outputIdentity(fresh);
    // Audio-independent timelines must never be promoted to audible groupPhase.
    const timelineErrors=fresh.map(p=>p.comparisonOffsetMs).sort((a,b)=>a-b);
    const timelineSpreadMs=timelineErrors.length>=2 ? timelineErrors.at(-1)-timelineErrors[0] : null;
    const timelinePhase=timelineSpreadMs===null?'no-peer-comparison':timelineSpreadMs<=50?'player-timelines-within-50':
      timelineSpreadMs<=75?'player-timelines-near-50':'player-timelines-differ';
    const timeline={timelinePlayerCount:fresh.length,timelineSpreadMs,timelinePhase};
    if(usable.length<2)return {playerCount:usable.length,groupSpreadMs:null,commonModeMs:null,groupUncertaintyMs:null,
      groupPhase:'unmeasured-'+(usable.length?'single-player':'no-player'),outputs,...timeline};
    const errors=usable.map(p=>p.comparisonOffsetMs).sort((a,b)=>a-b),clocks=usable.map(p=>p.sensor?.clockState==='bounded'?p.sensor.clockBoundMs:NaN);
    const spread=errors.at(-1)-errors[0],middle=errors[Math.floor(errors.length/2)];
    const uncertainty=clocks.every(Number.isFinite)?clocks.sort((a,b)=>b-a).slice(0,2).reduce((a,b)=>a+b,0):null;
    const phase=uncertainty===null?'unmeasured-clock':
      spread<=50?(Math.abs(middle)>=80?'common-mode-offset':'aligned'):
      spread<=75?'near-alignment':'players-disagree';
    return {playerCount:usable.length,groupSpreadMs:spread,commonModeMs:middle,groupUncertaintyMs:uncertainty,groupPhase:phase,clockOnlySpreadUpperMs:uncertainty===null?null:Math.ceil(spread+usable.map(p=>p.sensor.clockBoundMs*p.playerRate).sort((a,b)=>b-a).slice(0,2).reduce((a,b)=>a+b,0)+1),outputs,...timeline};
  }
  function linkedSourceEvidence(peers, coordination, now) {
    if(state?.linkedSourceActive!==true) return null;
    const sourceAgeMs=Number.isFinite(coordination?.sourceReferenceAt)?finite(now-coordination.sourceReferenceAt):null;
    const live=coordination?.source==='live'&&coordination?.reference==='linked-tab'&&
      coordination?.authorityBuffering!==true && sourceAgeMs!==null && sourceAgeMs>=0 && sourceAgeMs<=1500 &&
      Number.isFinite(coordination?.uncertaintyMs)&&coordination.uncertaintyMs<=125;
    const host=peers.find(p=>p.member===state?.hostId);
    const metadata=window.watchFusionLinkedTab?.active?.()===true ? window.watchFusionLinkedTab?.metadata?.() : null;
    const sampleAt=Number(metadata?.sampledAt);
    const muteAgeMs=Number.isFinite(sampleAt)&&sampleAt>0?finite(Date.now()-sampleAt):null;
    const tabMuted=muteAgeMs!==null&&muteAgeMs>=0&&muteAgeMs<=2000&&typeof metadata?.tabMuted==='boolean'
      ?metadata.tabMuted:null;
    const hostPlaying=host?.playing===true&&!host.buffering;
    const audioRoute=tabMuted===false&&hostPlaying?'double-audio-risk':tabMuted===false&&!hostPlaying?'source-tab-fallback':
      tabMuted===true&&hostPlaying?'room-player':tabMuted===true&&!hostPlaying?'host-player-unavailable':'unverified';
    return {mode:live?'live-linked-source':'unverified-source-reference',sourceAgeMs, sampleClock:muteAgeMs!==null&&muteAgeMs>=0&&muteAgeMs<=2000&&['server-qualified','relay-bounded'].includes(metadata?.sampleClock)?metadata.sampleClock:null, relayAgeGapMs:muteAgeMs!==null&&muteAgeMs>=0&&muteAgeMs<=2000&&metadata?.sampleClock==='server-qualified'?finite(metadata.relayAgeGapMs):null,
      uncertaintyMs:finite(coordination?.uncertaintyMs),hostPlayerPlaying:host?.playing??null,
      tabMuted,muteSampleAgeMs:muteAgeMs,audioRoute,sourcePlayerSilenced:muteAgeMs!==null&&muteAgeMs>=0&&muteAgeMs<=2000&&typeof metadata?.sourcePlayerSilenced==='boolean'?metadata.sourcePlayerSilenced:null,
      roomVolumeIntentPct:state?.roomAudioPinned===true?finite(state?.playback?.volume):null,roomVolumeIntentMuted:state?.roomAudioPinned===true?!!state?.playback?.muted:null,sourcePlayerSilenceSampleAgeMs:typeof metadata?.sourcePlayerSilenced==='boolean'?muteAgeMs:null,sourceLogicalVolumePct:muteAgeMs!==null&&muteAgeMs>=0&&muteAgeMs<=2000&&Number.isFinite(metadata?.volume)&&metadata.volume>=0&&metadata.volume<=1?finite(metadata.volume*100):null,hostPlayerAudible:typeof host?.audible==='boolean'?host.audible:null};
  }
  function plateauEvidence(rows, timeline, coordination, now) {
    const scope = [state?.presentationEpoch, state?.source?.videoId, state?.playoutSegment].join(':');
    if (scope !== plateauScope) { plateauScope = scope; plateauSamples = []; }
    const qualified = rows.filter(p=>p.playing&&!p.buffering&&p.comparisonOffsetMs!==null&&
      p.reportAgeMs!==null&&p.reportAgeMs>=0&&p.reportAgeMs<=1500&&
      ['decoder-confirmed','fine-locked'].includes(p.startupPhase)&&
      !['unstable','stale','unknown'].includes(p.sensor?.clockState)&&
      p.sensor?.timelineState==='advancing' &&
      (p.sensor?.heldMs==null || p.sensor.heldMs<=300) &&
      Number.isFinite(p.sensor?.clockBoundMs)&&p.sensor.clockBoundMs<=100);
    const sourceFresh = coordination?.source==='live' && coordination?.authorityBuffering!==true &&
      Number.isFinite(coordination?.sourceReferenceAt) &&
      now - coordination.sourceReferenceAt >= 0 && now - coordination.sourceReferenceAt <= 1500;
    if (qualified.length < 2 || !sourceFresh || timeline.timelineSpreadMs===null || timeline.timelineSpreadMs>600) {
      plateauSamples = [];
      return {state:'insufficient-evidence',targetBand:null,medianSpreadMs:null,jitterMs:null,observedMs:0,
        samples:0,speakerPhase:'not-measured'};
    }
    const spread=timeline.timelineSpreadMs;
    // A 4.5-second ordinary diagnostic cadence must not reset sustained progress.
    if (plateauSamples.length && (now <= plateauSamples.at(-1).at || now - plateauSamples.at(-1).at > 6500))
      plateauSamples=[];
    plateauSamples.push({at:now,spread});
    plateauSamples=plateauSamples.filter(sample => now-sample.at <= 30000).slice(-40);
    const sorted=plateauSamples.map(p=>p.spread).sort((a,b)=>a-b);
    const jitter=sorted.at(-1)-sorted[0],observed=now-plateauSamples[0].at;
    const stable=plateauSamples.length>=5&&observed>=20000&&jitter<=35;
    const median=sorted[Math.floor(sorted.length/2)];
    return {state:stable?'stable-timeline-offset':jitter>80?'unstable-timeline-offset':'qualifying',
      targetBand:stable?(median<=50?'within-50':'outside-50'):null,
      medianSpreadMs:stable?median:null,jitterMs:jitter,
      observedMs:Math.round(observed),samples:plateauSamples.length,speakerPhase:'not-measured'};
  }
  function recordSegment() {
    const key=state?.presentationEpoch!=null&&state?.playoutSegment!=null
      ? String(state.presentationEpoch)+':'+String(state.playoutSegment) : '';
    if(!key||key===lastSegmentKey)return;
    eventRetention?.reset();if(lastSegmentKey)events.push({at:new Date().toISOString(),kind:'playback-segment-transition',sequence:segmentSequence+1});
    lastSegmentKey=key;segmentSequence++;prune();
  }
  function decoderProgressUnverified(peer) {
    if(peer.playing&&!peer.buffering&&peer.sensor?.timelineState==='advancing'&&Number.isFinite(peer.sensor?.heldMs)&&peer.sensor.heldMs<=300&&peer.decoderRecovery?.outcome==='decoder-motion-restored')return false; return ['decoder-stalled','decoder-buffering','decoder-warming','decoder-advancing','awaiting-play','awaiting-first-frame'].includes(peer.startupPhase)
      || /^(?:viewer-stalled-while-playing|viewer-warming-after-play|stall-recovery-exhausted|auto-correction-suspended|rejoin-|stall-kick|settling|tv-decoder-settling)/.test(peer.recentCorrection || '')
      || peer.decoderRecovery?.outcome === 'terminal-recovery-spent';
  }
  function strip(peer, now, coordination, commonRoomMs, names) {
    const reasons=/^[a-z-]{1,42}$/;
    const projected = window.WatchFusionPrecisionPolicy?.comparisonPosition(peer,now,state?.playoutSegment);
    const rawPhase = finite(peer.positionMs - peer.roomPositionMs);
    const targetError = Number.isFinite(peer.targetPositionMs) ? finite(peer.positionMs - peer.targetPositionMs) : null;
    const reportAge=finite(now-peer.sampledAt),live=peer.playing&&!peer.buffering&&peer.ready&&reportAge!==null&&reportAge>=0&&reportAge<=1500;
    const unverifiedDecoder = decoderProgressUnverified(peer);
    const phase = live && !unverifiedDecoder ? targetError ?? rawPhase : null; // paused/stale residuals are not live sync error
    const last = lastPeers.get(peer.member);
    const corrections = finite(peer.corrections);
    const recoveries = peer.seekHealth?.recoveryAttempts ?? 0;
    const decoderSteps = peer.decoderRecovery?.steps ?? null;
    const signals = [];
    if (!peer.ready || (phase !== null && Math.abs(phase) > 10000)) signals.push('UNTRUSTED_PLAYER_OFFSET');
    if (now - peer.sampledAt > 2700) signals.push('STALE_PLAYER_REPORT');
    if (peer.buffering) signals.push('BUFFERING');
    if (peer.playing && unverifiedDecoder) signals.push('DECODER_PROGRESS_UNVERIFIED');
    if(peer.playing && ['held','slow','jumped'].includes(peer.sensor?.timelineState))
      signals.push('TIMELINE_MOTION_UNVERIFIED');
    if (peer.audioReadiness === 'needs-gesture') signals.push('AUDIO_GESTURE_REQUIRED');
    if (decoderSteps != null && decoderSteps > (last?.decoderSteps ?? 0)) signals.push('DECODER_RECOVERY_STEP_' + decoderSteps);
    if (peer.playing && !peer.buffering && peer.sensor?.heldMs > 300) signals.push('POSITION_HELD');
    const expectedRate = Number(state?.playback?.rate);
    if (peer.playing && expectedRate > 0 && Number(peer.rate) > 0 &&
        Math.abs(peer.rate - expectedRate) > .06) signals.push('PLAYBACK_RATE_MISMATCH');
    const attached = window.watchFusionLinkedTab?.metadata?.();
    if (peer.playing && peer.audible && peer.member === state?.hostId &&
        state?.linkedSourceActive && attached?.tabMuted === false && attached?.paused === false)
      signals.push('POSSIBLE_DOUBLE_LAPTOP_AUDIO');
    const recovery = recoveries > (last?.recoveries ?? 0);
    if (recovery) {
      const kind = peer.seekHealth.lastRecoveryBiasMs > 0 ? 'KEYFRAME_RECOVERY_' : 'RECOVERY_ATTEMPT_';
      signals.push(kind + recoveries);
    }
    if (!recovery && peer.seekHealth?.failures >= 2 && phase !== null && Math.abs(phase) >= 1500)
      signals.push('RECOVERY_BUDGET_EXHAUSTED');
    if (last && last.corrections !== null && corrections !== null && corrections > last.corrections)
      signals.push('SEEK_COUNT_INCREASED_' + (corrections - last.corrections));
    if (last && last.corrections!==null && corrections!==null && corrections<last.corrections) signals.push('CORRECTION_COUNTER_RESET');
    if (last && last.decoderSteps!=null && decoderSteps!=null && decoderSteps<last.decoderSteps) signals.push('DECODER_COUNTER_RESET');
    if (last && last.phase !== null && phase !== null && Math.abs(phase - last.phase) > 900)
      signals.push('PLAYER_PHASE_JUMP');
    lastPeers.set(peer.member, {phase, corrections, recoveries, decoderSteps});
    const hostInBand=peer.member===state?.hostId && live && !unverifiedDecoder &&
      Number.isFinite(targetError) && Math.abs(targetError)<=50;
    const recoveryMeaning=peer.hostRecovery?.outcome==='no-healthy-peer-witness'
      ? (hostInBand?'not-needed-host-in-band':'no-qualified-peer-witness') : null;
    return {device:names.get(peer.member)||'Viewer', role:peer.member===state?.hostId?'host':'viewer',
      fullscreen:window.WatchFusionFullscreenObservation?.fresh?.(peer,now,state?.playoutSegment)??null, clientBuild:peer.clientBuild==='wf-06jid'?peer.clientBuild:null,
      hostRecoveryMeaning:recoveryMeaning, playing:peer.playing, buffering:peer.buffering,
      reportAgeMs:reportAge, playerOffsetMs:live&&!unverifiedDecoder?rawPhase:null,
       rawOffsetMs:rawPhase, comparisonOffsetMs:live&&!unverifiedDecoder&&!['held','slow','jumped'].includes(peer.sensor?.timelineState)&&Number.isFinite(projected)&&Number.isFinite(commonRoomMs)?finite(projected-commonRoomMs):null, targetErrorMs:live&&!unverifiedDecoder?targetError:null, sourceErrorMs:peer.sensor?.clockState==='bounded' ? window.watchFusionPlayout?.sourceErrorMs?.(peer, coordination, now) ?? null : null, adjustmentMs:finite(peer.adjustmentMs),
       timingQuality:!peer.playing?'paused-residual':!live?'stale-or-buffering':unverifiedDecoder?'decoder-progress-unverified':peer.sensor?.clockState==='bounded'?'bounded-player-only':'thin-clock-estimate',
      playerRate:Number.isFinite(peer.rate)?Math.round(peer.rate*1000)/1000:null,
      rttMs:finite(peer.rttMs), sourceAgeMs:finite(peer.sourceAgeMs), startupWaitMs:finite(peer.startupWaitMs),
      startupPhase:/^[a-z-]{1,30}$/.test(peer.startupPhase)?peer.startupPhase:null, audioReadiness:/^[a-z-]{1,30}$/.test(peer.audioReadiness)?peer.audioReadiness:null,
      corrections, action:peer.recentCorrection || null,
      correctionOwner:/^(?:tv-decoder-(?:first|settling)|decoder-(?:recovery|manual-restart))/.test(peer.recentCorrection||'')?'bounded-decoder-rescue':
        /^(?:tv-post-release-duplicate-blocked|tv-healthy-plateau-no-speaker-proof|tv-motion-|tv-reference-)/.test(peer.recentCorrection||'')?'observe-only':
        /^(?:rejoin-|stall-kick|rate-|track-start-qualified-rejoin|late-release-retry-started)/.test(peer.recentCorrection||'')?'viewer-arbiter':null, hostRecovery:recover(peer) || (peer.member===state?.hostId && typeof isHost==='function' && isHost() ? recover(localRecovery()) : null),
      audible:typeof peer.audible==='boolean'?peer.audible:null, sensor:sensor(peer.sensor), memberPrecision:peer.memberPrecision?{reason:reasons.test(peer.memberPrecision.reason)?peer.memberPrecision.reason:null,medianMs:finite(peer.memberPrecision.medianMs),madMs:finite(peer.memberPrecision.madMs),pulses:finite(peer.memberPrecision.pulses),active:peer.memberPrecision.active===true,restoring:peer.memberPrecision.restoring===true,verdict:reasons.test(peer.memberPrecision.verdict)?peer.memberPrecision.verdict:null,verification:reasons.test(peer.memberPrecision.verification)?peer.memberPrecision.verification:null,rateTrial:reasons.test(peer.memberPrecision.rateTrial)?peer.memberPrecision.rateTrial:null,rateAttempts:finite(peer.memberPrecision.rateAttempts),clockAllowanceMs:finite(peer.memberPrecision.clockAllowanceMs)}:null,
      filteredDriftMs:finite(peer.filteredDriftMs),
      seekHealth:peer.seekHealth || null, decoderRecovery:decoder(peer.decoderRecovery),
      freeze: (peer.member === session?.publicId || (!session?.publicId && peer.member === state?.hostId && typeof isHost === 'function' && isHost()))
        ? window.WatchFusionFreezeTelemetry?.capture?.(peer, coordination) ?? null : null,
      signals};
  }
  let renderQueued=false; function renderSoon(){if(!panel.open||copyBusy||manualContent!==null||renderQueued)return;renderQueued=true;setTimeout(()=>{renderQueued=false;render();},250);}
  function render() {
    if (!panel.open || copyBusy) return;
    refreshScope(); if(manualContent!==null){const label='Snapshot held · '+(manualSelected?'Ctrl+C to copy':'Select to copy')+' · '+manualStamp;if(count&&count.textContent!==label)count.textContent=label;return;}
    if(window.WatchFusionSoloDiagnostics?.active?.()){const view=window.WatchFusionSoloDiagnostics.logView();if(manualContent===null&&document.activeElement!==area&&view.display!==lastRendered){area.value=view.display||'Gathering linked timing…';lastRendered=view.display;}if(count&&count.textContent!==view.count)count.textContent=view.count;return;} prune();
    if(!preview||preview.row!==entries.at(-1)||preview.event!==events.at(-1)||preview.n!==entries.length||preview.e!==events.length){const recent = entries.slice(-15).map(item => {
      const peers = item.peers.map(p => `${p.device}: ${p.targetErrorMs === null ? 'timing unmeasured; raw ' + (p.rawOffsetMs ?? '?') : 'target ' + p.targetErrorMs}ms · startup ${p.startupWaitMs ?? '?'}ms · ${p.corrections ?? '-'} corrections${p.decoderRecovery?.steps||p.decoderRecovery?.stallMs>=6000?' · recovery '+(p.decoderRecovery.outcome??'unknown')+' ('+(p.decoderRecovery.steps??0)+'/2)':''}${p.signals.length ? ' [' + p.signals.join(',') + ']' : ''}`).join(' / ');
      const h=item.peers.find(p=>p.freeze)?.freeze;
      return `${item.at.slice(11,19)} #${item.segmentSequence||'?'} song${item.song?.playlistIndex||item.song?.observedSong||'?'} ${item.song?.title||'title unavailable'} ${clock(item.song?.elapsedMs)}/${clock(item.song?.durationMs)} (-${clock(item.song?.remainingMs)}) ${item.ref || 'room-clock'}${item.source ? ' src:' + item.source : ''}${item.groupPhase ? ' · ' + item.groupPhase : ''} · measured ${item.timelinePlayerCount}/${item.expectedMemberCount??item.roster?.members??'?'}${item.activity?' · '+item.activity.localParticipation+' · '+item.activity.sourceContinuity:''} | ${peers}${h ? ' · host:'+h.state+(h.guard ? ' ('+h.guard+')' : '') : ''}`;
    }).join('\n');
    const transitions = events.slice(-10).map(e => `${e.at.slice(11,19)} #${e.segmentSequence||'?'} ! ${e.kind}${e.reason?' · '+e.reason:''}${e.repeatCount?' ×'+e.repeatCount:''}`).join('\n');
    preview={row:entries.at(-1),event:events.at(-1),n:entries.length,e:events.length,display:[recent,transitions].filter(Boolean).join('\n')};} const display=preview.display;
    if (manualContent===null && (document.activeElement!==area||!area.value) && display !== lastRendered) {area.value = display || 'Gathering room timing…'; lastRendered = display;}
    const label=entries.length + ' snapshots · ' + events.length + ' transitions';if(count&&count.textContent!==label)count.textContent=label;
  }
  function emit(now, peers, coordination, roster) {
    recordSegment(); const room = state?.playback, anchorAt = room?.projectedAt ?? state?.serverTime, commonRoomMs = Number.isFinite(room?.position)&&Number.isFinite(anchorAt)&&Number.isFinite(room.rate)&&room.rate>0 ? room.position*1000+(!room.paused&&!room.ended?Math.max(0,now-anchorAt)*room.rate:0) : null;
    const localId=session?.publicId??(typeof isHost==='function'&&isHost()?state?.hostId:session?.memberId);
    const names=new Map((state?.members||[]).map(m=>[m.id,m.name]));
    // Departed members cannot accumulate diagnostic state indefinitely. Retain current reporters even during roster propagation.
    const reportingIds=new Set(peers.map(p=>p.member));for(const id of lastPeers.keys())if(!names.has(id)&&!reportingIds.has(id))lastPeers.delete(id);
    const rows = peers.map(p => strip(p, now, coordination, commonRoomMs, names)), localRow=rows[peers.findIndex(p=>p.member===localId)];
    const nextRowsByMember=new Map(peers.map((p,i)=>[p.member,rows[i]]));
    rows.sort((a,b) => a.device.localeCompare(b.device));
    const relative = group(rows), linkedSource = linkedSourceEvidence(peers,coordination,now);
    const playbackPlateau = plateauEvidence(rows,relative,coordination,now);
    const activity=window.WatchFusionSensorProvenance?.activityEvidence?.({local:localRow,localKnown:localId!=null,hidden:document.hidden,
      paused:room?.paused===true||room?.ended===true,linked:linkedSource,rows,expectedViewers:Array.isArray(state?.members)?state.members.filter(m=>m.id!==state?.hostId).length:null,
      previous:previousActivity,spread:relative.timelineSpreadMs,gapMs:lastAt?now-lastAt:null});
    const host=rows.find(p=>p.role==='host' && p.comparisonOffsetMs!==null);
    for(const peer of rows) peer.relativeToHostMs=host && peer.comparisonOffsetMs!==null
      ? peer.comparisonOffsetMs-host.comparisonOffsetMs:null;
    const members = finite(roster?.members), reporting = finite(roster?.reporting);
    const rejections = roster?.rejections && typeof roster.rejections === 'object' ? Object.fromEntries(Object.entries(roster.rejections)
      .filter(([k,v]) => /^[a-z-]{1,20}$/.test(k) && Number.isFinite(v)).slice(0,8).map(([k,v]) => [k,Math.round(v)])) : null;
    const ref = coordination?.reference || window.watchFusionPlayout?.status?.()?.reference || 'room-clock';
    const phaseMs = finite(coordination?.phaseMs);
    const row = {at:new Date().toISOString(), segmentSequence, ref, referencePhaseMs:phaseMs,expectedMemberCount:Array.isArray(state?.members)?state.members.length:null,
      timingVersion:/^v[0-9a-z.-]{1,24}$/.test(coordination?.timingVersion) ? coordination.timingVersion : null,
      uncertaintyMs:finite(coordination?.uncertaintyMs), sourceBuffering:!!coordination?.authorityBuffering,
      sourceReferenceAgeMs:Number.isFinite(coordination?.sourceReferenceAt)?finite(now-coordination.sourceReferenceAt):null,
      source:coordination?.source || null, sourcePhaseMs:finite(coordination?.sourcePhaseMs),song:song(),
      mirrorClock:(()=>{const c=window.WatchFusionMirrorConvergenceGate?.diagnostics?.()?.clockEvidence;return c?{sampleClock:['server-qualified','relay-bounded'].includes(c.sampleClock)?c.sampleClock:null,relayAgeGapMs:finite(c.relayAgeGapMs),gapMs:finite(c.gapMs),sourcePhaseMs:finite(c.sourcePhaseMs),sampleAgeMs:finite(c.sampleAgeMs),classification:/^[a-z-]{1,35}$/.test(c.classification)?c.classification:null}:null;})(),
      comparisonReference:'common-room-clock', ...relative, linkedSourceEvidence:linkedSource, playbackPlateau, speakerPhase:'not-measured', roster:members===null?null:{members,reporting,rejections},
      peers:rows,activity,fullRoomPhase:relative.timelinePlayerCount<2||!Number.isFinite(relative.timelineSpreadMs)||relative.timelinePlayerCount!==rows.length||relative.timelinePlayerCount!==(state?.members?.length??-1)?'partial-or-unmeasured':relative.timelineSpreadMs<=50?'full-room-within-50':'full-room-outside-50'};
    const key = JSON.stringify([ref,phaseMs,relative.groupPhase,relative.timelinePhase,playbackPlateau.state,linkedSource?.audioRoute,members,reporting,
      rows.map(p => [p.device,p.playerOffsetMs,p.corrections,p.action,p.buffering,p.startupPhase,p.audioReadiness,p.seekHealth?.recoveryAttempts,p.signals])]);
    const acquisitionState=p=>/^(?:tv-rate-trial-|tv-decoder-|tv-post-release-|output-phase-unverified$|tv-no-advertised-fine-rate$|rate-evidence-inconclusive$|rate-burst-complete$|locked$|fine-drift-refining$|correction-cooldown$|settling$|observing$)/.test(p?.action||'')||/^tv-rate-trial-/.test(p?.decoderRecovery?.arbiterReason||''), acquisitionChanged=(p,q)=>p.role==='viewer'&&Number.isFinite(p.reportAgeMs)&&p.reportAgeMs>=0&&p.reportAgeMs<=1500&&(acquisitionState(p)||acquisitionState(q))&&(q.action!==p.action||q.decoderRecovery?.arbiterReason!==p.decoderRecovery?.arbiterReason);
    const changed = activity?.localParticipation!==previousActivity?.localParticipation || activity?.sourceContinuity!==previousActivity?.sourceContinuity || rows.some(p=>p.freeze?.transition) || key !== lastKey && rows.some(p=>p.signals.length) || ref !== (entries.at(-1)?.ref) ||
      row.source !== (entries.at(-1)?.source ?? null) || row.segmentSequence !== entries.at(-1)?.segmentSequence ||
      row.groupPhase !== entries.at(-1)?.groupPhase || row.timelinePhase !== entries.at(-1)?.timelinePhase ||
      row.linkedSourceEvidence?.audioRoute !== entries.at(-1)?.linkedSourceEvidence?.audioRoute ||
      row.linkedSourceEvidence?.mode !== entries.at(-1)?.linkedSourceEvidence?.mode || row.linkedSourceEvidence?.sourcePlayerSilenced !== entries.at(-1)?.linkedSourceEvidence?.sourcePlayerSilenced ||
      row.expectedMemberCount !== entries.at(-1)?.expectedMemberCount || row.roster?.members !== entries.at(-1)?.roster?.members || row.outputs !== entries.at(-1)?.outputs || row.roster?.reporting !== entries.at(-1)?.roster?.reporting || [...nextRowsByMember].some(([id,p])=>{const q=lastRowsByMember.get(id);return q&&(q.fullscreen?.mode!==p.fullscreen?.mode||q.fullscreen?.sequence!==p.fullscreen?.sequence||q.startupPhase!==p.startupPhase||q.audioReadiness!==p.audioReadiness||q.decoderRecovery?.outcome!==p.decoderRecovery?.outcome||q.decoderRecovery?.steps!==p.decoderRecovery?.steps||((q.action==='tv-decoder-settling')!==(p.action==='tv-decoder-settling'))||acquisitionChanged(p,q));});
    if (!changed && now - lastAt < (window.WatchFusionSyncEventRetention?.sampleInterval?.(row,room?.paused===true||room?.ended===true,performance.now()<burstUntil,lastHealthCritical)??(performance.now()<burstUntil?500:lastHealthCritical?1100:4500))) return;
    lastKey = key; lastAt = now; previousActivity=activity;lastRowsByMember=nextRowsByMember;
    fullscreenArchive?.observe(peers,nextRowsByMember,now,state?.playoutSegment,row.at,row.fullRoomPhase==='partial-or-unmeasured'?null:relative.timelineSpreadMs,memberRow=>memberRow.sensor?.clockBoundMs,state?.members?.map(m=>m.id),room?.paused===true||room?.ended===true); row.localRuntime=runtimeEvidence(); entries.push(row); const sampleReady=!(row.timelinePlayerCount<(row.roster?.members??row.peers.length)||row.peers.some(p=>!p.playing||p.buffering||p.reportAgeMs===null||p.reportAgeMs>1500||p.sensor?.timelineState!=='advancing'||p.sensor?.clockState!=='bounded'));summarizeTrack(row,sampleReady);eventRetention?.observeSample?.(row,trackSummaries.at(-1),sampleReady); prune();
    const local=rows.find(p=>p.freeze), health=local?.freeze;
    const healthKey=health ? [health.state,health.guard,health.owner].join(':') : '';
    if (healthKey && healthKey !== lastHealthKey) note('sync-health-state', {reason:health.state, guard:health.guard || 'none', owner:health.owner, playerErrorMs:health.playerErrorMs, heldMs:health.heldMs});
    lastHealthKey=healthKey; lastHealthCritical=!!health && ['buffering','arbiter-owned','reported-position-held','host-seek-blocked','source-evidence-unverified','rate-capability-unavailable'].includes(health.state);
    render();
  }
  // Keep sampled outcomes per observed video even if detailed rows expire. Unknown is never a pass.
  function summarizeTrack(row,sampleReady) {
    if (!row.song?.observedSong) return;
    let t=trackSummaries.at(-1); if(t?.observedSong!==row.song.observedSong){t={observedSong:row.song.observedSong,title:row.song.title,firstAt:row.at,lastAt:row.at,samples:0,within5:0,within10:0,within25:0,within50:0,qualifiedWithin50:0,above100:0,unmeasured:0,unready:0,maxSpreadMs:null,firstWithin50At:null,maxSampleGapMs:0};trackSummaries.push(t);if(trackSummaries.length>32)trackSummaries.shift();}
    t.maxSampleGapMs=Math.max(t.maxSampleGapMs,Date.parse(row.at)-Date.parse(t.lastAt));t.lastAt=row.at;t.samples++;if(row.activity?.localParticipation==='room-paused')t.idleSamples=(t.idleSamples||0)+1;
    if(row.activity){const a=row.activity;for(const [key,yes] of [['backgroundInactive',a.localParticipation==='background-inactive'],['foregroundReacquiring',a.localParticipation==='foreground-reacquiring'],['sourceViewerWithin50',a.sourceContinuity==='viewer-source-within-50'],['sourceViewerMonitoring',a.sourceContinuity==='viewer-source-monitoring'],['sourceViewerOutside100',a.sourceContinuity==='viewer-source-outside-100'],['sourceViewerUnmeasured',['source-unverified','viewer-source-unmeasured'].includes(a.sourceContinuity)],['coverageGapsOver10s',a.coverageGapMs>10000]])t[key]=(t[key]??0)+Number(yes);}
    const v=row.timelineSpreadMs; if(!Number.isFinite(v))t.unmeasured++;else{if(v<=5)t.within5++;if(v<=10)t.within10++;if(v<=25)t.within25++;if(v<=50){t.within50++;t.firstWithin50At??=row.at;}if(v>100)t.above100++;t.maxSpreadMs=Math.max(t.maxSpreadMs??0,v);}
    const full=Number.isFinite(row.expectedMemberCount)&&row.expectedMemberCount>=2&&row.timelinePlayerCount===row.expectedMemberCount&&Number.isFinite(v);
    window.WatchFusionSyncEventRetention?.summarizeFailure?.(t,row);window.WatchFusionSyncEventRetention?.summarizePrecision?.(t,row);t.fullRoomComparable=(t.fullRoomComparable??0)+Number(full);t.fullRoomUnmeasured=(t.fullRoomUnmeasured??0)+Number(!full);t.fullRoomWithin50=(t.fullRoomWithin50??0)+Number(full&&v<=50);t.fullRoomAbove100=(t.fullRoomAbove100??0)+Number(full&&v>100);t.firstAllWithin50At??=full&&v<=50?row.at:null;t.firstQualifiedWithin50At??=null;t.fullRoomQualifiedWithin50??=0;
    if(!sampleReady)t.unready++;else if(Number.isFinite(v)&&v<=50){t.qualifiedWithin50++;if(full){t.fullRoomQualifiedWithin50=(t.fullRoomQualifiedWithin50??0)+1;t.firstQualifiedWithin50At??=row.at;}}
  }
  function refreshScope() {
    const scope = currentScope();
    const solo=scope?'':window.WatchFusionSoloDiagnostics?.scopeToken?.()||''; if(solo!==soloCopyScope){soloCopyScope=solo;resetCopy();area.value='';} if (scope === roomScope) return;
    roomScope = scope; fullscreenArchive?.clear();
    entries = []; events = []; eventRetention?.reset(); eventRetention?.clearArchive?.(); trackSummaries=[]; previousActivity=null; droppedSnapshots=droppedEvents=0;
    lastPeers.clear();lastRowsByMember.clear();
    lastKey = lastRendered = '';preview=null;lastSegmentKey='';segmentSequence=0;lastHealthKey='';lastHealthCritical=false;observedSong=0;lastSongKey='';plateauScope='';plateauSamples=[];
    window.WatchFusionFreezeTelemetry?.reset?.();
    resetCopy(); lastAt = 0; requestAt = -Infinity; area.value = '';
  }
  function prune(full=false) {
    const at=Date.now(), n=entries.length, e=events.length;
    if(full || n&&at-Date.parse(entries[0].at)>=MAX_AGE) entries=entries.filter(row=>at-Date.parse(row.at)<MAX_AGE);
    if(full || e&&at-Date.parse(events[0].at)>=MAX_AGE) events=events.filter(row=>at-Date.parse(row.at)<MAX_AGE);
    if(entries.length>MAX_ENTRIES) entries.splice(0,entries.length-MAX_ENTRIES); if(events.length>MAX_EVENTS) events.splice(0,events.length-MAX_EVENTS);
    droppedSnapshots+=n-entries.length; droppedEvents+=e-events.length;
  }
  function note(kind, detail={}) {
    refreshScope(); if(!roomScope){try{window.WatchFusionSoloLinkSync?.transport?.(kind);window.WatchFusionSoloDiagnostics?.note?.(kind,detail);}catch{}return;}
    if(!roomScope || !/^(?:ui-intent|source-(?:play|pause|volume|track-transition|seek-confirmed|seek-unconfirmed|seek-retry|transport-unconfirmed|transport-retry|command-timeout|volume-unconfirmed)|embedded-control|mirror-(?:request|applied|expired|anchor-rebased)|room-transition|room-join-accepted|host-rejoin-(?:gated|triggered|accepted|rejected|settled|incomplete|verifying|retry-armed|budget-exhausted|drift-returned)|playlist-(?:transition|resume-attempt|resume-confirmed|resume-blocked|resume-expired|pause-preserved|pause-deferred|preview-guarded)|media-player-error|linked-acquisition|solo-sync-one-rejoin|zero-converge-pulse|zero-actuator-(?:finished|verified|verification-lost|sample-rejected|measurement-rearmed)|runtime-(?:visibility|freeze|resume|timer-gap|copy-stage)|host-zero-(?:pulse-gated|rate-recheck-verified)|host-hold-(?:started|result)|tv-next-release-model-adjusted|tv-decoder-(?:reload|rebuild|rearmed|recovered|budget-spent|manual-restart|resumed)|room-audio-(?:unlocked|reapplied|needs-tap|deferred|retry-pending)|startup-prime-result|source-stall-held|host-link-(?:lost|resumed|restore-attempt|denied|suppressed)|host-source-(?:rejoin-triggered|rejoin-accepted|rejoin-refused|settled|landing-incomplete|backoff|contradicted)|mirror-drift-observing|rejoin-landing|correction-deadline-missed|host-background-direct-rejoin|sync-health-state)$/.test(kind)) return;
    recordSegment();
    const fields={};
    for(const key of ['action','reason','playing','paused','positionMs','sampleAgeMs','sourceAgeMs','volumePct','rate','sequence','ackLatencyMs','roundTripMs','reference','hostErrorMs','peerErrorMs','gapMs','peerCount','observedPeerCount','observedPeerErrorMs','peerSpreadMs','dwellMs','attempts','status','backoffMs','muted','generation','step','errorMs','driftMs','beforeMs','residualMs','progressMs','expectedMs','leadMs','landedShortMs','releaseLeadMs','releaseErrMs','holdMs','startLatencyMs','mirrorDriftMs','sourcePhaseMs','clockGapMs','clockEvidence','sampleClock','relayAgeGapMs','durationMs','playerErrorMs','heldMs','owner','guard','hidden','phaseMs','extraMs','targetProgressMs']) {
      const v=detail[key];
      if(typeof v==='boolean' || typeof v==='number' && Number.isFinite(v) && Math.abs(v)<1e9 ||
          typeof v==='string' && /^[a-z-]{1,35}$/.test(v)) fields[key]=v;
    }
    if (BURST.test(kind)) burstUntil = performance.now() + 6000;
    const row={at:new Date().toISOString(),kind,segmentSequence,song:song(),...fields}; if(eventRetention)eventRetention.append(events,row,fields);else events.push(row);prune();renderSoon();
  }
  function wantsSample() {
    refreshScope();
    const now = performance.now();
    return !!roomScope && now - requestAt >= (performance.now() < burstUntil ? 650 : lastHealthCritical ? 1000 : 2300);
  }
  let recoverySeen=new Set(),recoveryRoom=''; function observe(peers, coordination, roster, history) {
    refreshScope();
    if (!roomScope) return;
    if(recoveryRoom!==roomScope){recoveryRoom=roomScope;recoverySeen.clear();} for(const e of Array.isArray(history)?history.slice(-180):[]){if(!e||typeof e.id!=='string'||recoverySeen.has(e.id)||!/^[-a-z]{1,36}$/.test(e.kind)||!Number.isFinite(e.at))continue; recoverySeen.add(e.id);if(recoverySeen.size>512)recoverySeen.delete(recoverySeen.values().next().value);eventRetention?.reset();const remote={at:new Date().toISOString(),kind:'remote-decoder-'+e.kind,device:title(e.device)||'Viewer',eventAt:new Date(e.at).toISOString(),remoteSegment:finite(e.segment),step:finite(e.step),errorMs:finite(e.errorMs),segmentSequence:null,song:null};events.push(remote);eventRetention?.recordRemote?.(remote);} prune(); requestAt = performance.now();
    if (peers.length || (state?.linkedSourceActive===true && (document.hidden===true || previousActivity?.localParticipation==='background-inactive' || previousActivity?.localParticipation==='foreground-reacquiring'))) emit(estimatedServerNow(), peers, coordination, roster);
    else render();
  }
  function localActuatorEvidence() {
    const num=v=>typeof v==='number'&&Number.isFinite(v)&&Math.abs(v)<=10000000?Math.round(v*1000)/1000:null;
    const word=v=>typeof v==='string'&&/^[a-z][a-z0-9-]{0,47}$/.test(v)?v:null;
    try {
      const a=window.watchFusionViewerArbiter?.snapshot?.(), z=window.WatchFusionZeroConverge?.diagnostics?.();
      const m=a?.model, d=z?.actuator, audio=window.WatchFusionRoomAudioUnlock?.diagnostics?.(), startup=window.watchFusionYouTubeStartup?.snapshot?.();
      const rates=typeof ytPlayer!=='undefined' ? ytPlayer?.getAvailablePlaybackRates?.() : null;
      return {schema:1,embedded:window.parent!==window,controllerPresent:!!z,controllerVersion:word(window.WatchFusionZeroConverge?.version),
        readinessVersion:word(window.WatchFusionRoomAudioUnlock?.version),recoveryVersion:word(window.WatchFusionDecoderRescue?.version),
        audio:{reason:word(audio?.reason),needsTap:audio?.needsTap===true,blockedEvents:num(audio?.blockedEvents),softDeferrals:num(audio?.softDeferrals),motionVerified:audio?.motionVerified===true},
        startup:{phase:word(startup?.transitionPhase),firstProgressDelayMs:num(startup?.firstProgressDelayMs),stalledMs:num(startup?.stalledMs)},
        player:{rate:typeof ytPlayer!=='undefined'?num(ytPlayer?.getPlaybackRate?.()):null,rateMilli:typeof ytPlayer!=='undefined'?finite(ytPlayer?.getPlaybackRate?.()*1000):null,
          availableRates:Array.isArray(rates)?rates.slice(0,16).filter(v=>typeof v==='number'&&Number.isFinite(v)&&v>=.1&&v<=4):[]},
        arbiter:{locked:a?.locked===true,timelineErrorMs:num(a?.timelineErrorMs),reason:word(a?.reason),
          model:{rateHonored:typeof m?.rateHonored==='boolean'?m.rateHonored:null,rateGain:num(m?.rateGain),
            releaseLatencyMs:num(m?.releaseLatencyMs),leadMs:num(m?.leadMs),landingErrorMs:num(m?.landingErrorMs),landingMs:num(m?.landingMs)}},
        zero:{reason:word(z?.reason),errorMs:num(z?.errorMs),medianMs:num(z?.medianMs),madMs:num(z?.madMs),
          pulses:num(z?.pulses),strikes:num(z?.strikes),active:z?.active===true,
          hostProbeUsed:z?.hostRateRecheck?.used===true,hostProbeProven:z?.hostRateRecheck?.measuredImprovement===true, capabilities:Array.isArray(z?.capabilities)?z.capabilities.slice(0,16).map(v=>({rate:typeof v.rate==='string'&&/^[0-9.]{1,8}:[0-9.]{1,8}$/.test(v.rate)?v.rate:null,status:word(v.status),attempts:num(v.attempts),contaminated:num(v.contaminated),retryable:num(v.retryable),rearms:num(v.rearms)})):[],
          actuator:d?{verdict:word(d.verdict),verificationReason:word(d.verificationReason),requestedRate:num(d.requestedRate),baseRate:num(d.baseRate),
            elapsedMs:num(d.elapsedMs),ackMs:num(d.ackMs),measuredPhaseMs:num(d.measuredPhaseMs),sampleRebased:d.sampleRebased===true,
            beforeMs:num(d.beforeMs),residualMs:num(d.residualMs),improvementMs:num(d.improvementMs)}:null}};
    } catch { return {schema:1,controllerPresent:false,error:'actuator-evidence-unavailable'}; }
  }
  function runtimeEvidence() {
    try {const z=window.WatchFusionZeroConverge?.diagnostics?.(), a=window.watchFusionViewerArbiter?.snapshot?.(); return {hidden:typeof document.hidden==='boolean'?document.hidden:null,zeroReason:typeof z?.reason==='string'&&/^[a-z-]{1,48}$/.test(z.reason)?z.reason:null,tickGapMs:finite(z?.tickGapMs),maxTickGapMs:finite(z?.maxTickGapMs),active:z?.active===true,restoring:z?.restoring===true,probeCount:finite(z?.pulses),medianErrorMs:finite(z?.medianMs),madMs:finite(z?.madMs),arbiterErrorMs:finite(a?.timelineErrorMs),lastVerdict:['verified','inconclusive'].includes(z?.actuator?.verdict)?z.actuator.verdict:null,verificationReason:typeof z?.actuator?.verificationReason==='string'&&/^[a-z-]{1,48}$/.test(z.actuator.verificationReason)?z.actuator.verificationReason:null,residualMs:finite(z?.actuator?.residualMs),improvementMs:finite(z?.actuator?.improvementMs),rateMilli:typeof ytPlayer!=='undefined'?finite(ytPlayer?.getPlaybackRate?.()*1000):null};} catch{return null;}
  }
  function exportPayload() {
    refreshScope(); if(window.WatchFusionSoloDiagnostics?.active?.())return window.WatchFusionSoloDiagnostics.payload();
    prune(true);
    return {format:'WatchFusion room sync trace v3',generatedAt:new Date().toISOString(),windowMs:MAX_AGE,
      disclosure:'Player timing, source-supplied song titles and durations, user control intents and redacted transitions only; no audio, URLs, tokens or microphone measurements. Titles are included only when the user copies this local log. Repetitive observations may include firstAt, repeatCount and numeric repeatRanges and sequenceTotal for counter deltas; at and scalar fields describe the latest observation. Retention counts stored rows, not underlying repetitions. Up to 32 per-video sampled summaries and compact first/last/worst failure evidence plus selected local correction outcomes and role-level precision observations survive detailed-row expiry; idle heartbeats may be spaced 30 seconds; cleared on room change or Clear. Room spread uses a common timestamp and room anchor; individual target and linked-source errors remain separate. Clock-only spread upper estimates omit decoder sampling and output latency. Activity labels distinguish local availability and sampled viewer source-following; missing intervals are not passes. Qualified samples are not a strict error bound. Fullscreen is page-observed, not OS/browser F11 detection. Mode ages are elapsed since observation; compact per-member slot summaries distinguish transition and steady samples, frame counters only for accessible media. Player timing does not measure speaker latency; clock bounds include unknown asymmetry. Endurance is sampled history since this room document or Clear, not continuous uptime. Track acquisition is first observed sample to first measured lock. Report gaps are not proven disconnects. Stall closures are observations, not inferred causes. Gate rows have a separate 128-row cap; endurance retains underlying counts and gatedRowsEvicted in addition to retention.droppedEvents. Remote decoder journal records actions, not confirmed display outcomes; local fullscreen intent is recorded locally.',
      diagnosticsVersion:'v13.10.8x-room-recovery',traceVersion:'adaptive-room-06je-trace',clientBuild:window.watchFusionPresentation?.build==='wf-06jid'?'wf-06jid':null,serverBuild:window.watchFusionPresentation?.serverBuild?.()==='wf-06jid'?'wf-06jid':null,retention:{maxSnapshots:MAX_ENTRIES,maxEvents:MAX_EVENTS,droppedSnapshots,droppedEvents},localRuntime:runtimeEvidence(),localActuator:localActuatorEvidence(),nativePresentation:window.watchFusionYoutubeLayout?.exportPresentationEvidence?.()??null,trackSummaries:trackSummaries.map(t=>({...t})),correctionHistory:eventRetention?.snapshot?.()??[],endurance:eventRetention?.lifetime?.()??null,fullscreenPerformance:fullscreenArchive?.snapshot?.()??null,snapshots:entries,events};
  }
  function exported() { return JSON.stringify(exportPayload(),null,2); } // Explicit synchronous compatibility export; UI copy yields to playback.
  async function cooperativeExport() {
    const payload=exportPayload();
    const rows=payload.snapshots.slice(), transitions=payload.events.slice(); const header=JSON.stringify({...payload,snapshots:undefined,events:undefined});
    const chunks=[header.slice(0,-1),',"snapshots":['];
    const yieldToPlayback=()=>new Promise(resolve=>setTimeout(resolve,0));
    for(let i=0;i<rows.length;i++) {
      chunks.push(i?',':'',JSON.stringify(rows[i]));
      if((i+1)%8===0) await yieldToPlayback();
    }
    chunks.push('],"events":[');
    for(let i=0;i<transitions.length;i++) {
      chunks.push(i?',':'',JSON.stringify(transitions[i]));
      if((i+1)%16===0) await yieldToPlayback();
    }
    chunks.push(']}');
    return chunks.join('');
  }
  let copyBusy=false, manualContent=null, manualSelected=false, manualStamp='', copyGeneration=0; const fresh=copy?.after?document.createElement('button'):null, live=fresh?document.createElement('button'):null; const save=panel.appendChild&&typeof URL!=='undefined'&&typeof URL.createObjectURL==='function'&&typeof Blob==='function'?document.createElement('button'):null;
  function resetCopy() { copyGeneration++; manualContent=null; manualSelected=false; manualStamp=''; lastRendered=''; if(copy)copy.textContent='Copy log';if(fresh)fresh.hidden=live.hidden=true;if(save)save.hidden=true; }
  function selectManual() {
    if (manualContent===null) return;
    if(area.value!==manualContent)area.value=manualContent; area.focus({preventScroll:true}); area.select();
    manualSelected=true;if(copy)copy.textContent='Select to copy';if(fresh)fresh.hidden=live.hidden=false;render();
  }
  function gestureCopy(content) { let handled=false;const send=e=>{if(e.isTrusted!==true||!e.clipboardData)return;try{e.preventDefault();e.clipboardData.setData('text/plain',content);handled=true;}catch{}}; document.addEventListener('copy',send,true);try{return document.execCommand('copy')===true&&handled;}catch{return false;}finally{document.removeEventListener('copy',send,true);}
  } async function copyLog(event,forceFresh=false) {
    event?.preventDefault?.(); event?.stopPropagation?.();
    refreshScope(); if(copyBusy)return;
    if(forceFresh&&manualContent!==null){resetCopy();area.value='';} if(manualContent!==null){selectManual();return;}
    copyBusy=true; const generation=copyGeneration, soloContext=soloCopyScope;
    if(copy){copy.disabled=true;copy.textContent='Copying...';}
    try {
      note('ui-intent',{action:'copy-log'});
      const current=()=>generation===copyGeneration&&currentScope()===roomScope&&(window.WatchFusionSoloDiagnostics?.scopeToken?.()||'')===soloContext;
      const gesture=!navigator.clipboard?.write&&!navigator.clipboard?.writeText&&typeof document.execCommand==='function'&&typeof document.addEventListener==='function'&&typeof document.removeEventListener==='function'&&(event?.isTrusted===true||(event?.isTrusted!==false&&navigator.userActivation?.isActive===true));
      const started=performance.now(),direct=gesture?JSON.stringify(exportPayload()):null,serialized=direct===null?null:Math.round(performance.now()-started);let clipboardAttempt=null,clipboardAt=null,gestureCopied=false;
      if(direct!==null&&current()){clipboardAt=performance.now();gestureCopied=gestureCopy(direct);}const contentPromise=direct===null?cooperativeExport():Promise.resolve(direct);
      // Reserve the user gesture before the cooperative export yields. No playback or focus change.
      if(navigator.clipboard?.write&&typeof ClipboardItem==='function'&&typeof Blob==='function')try{const blob=contentPromise.then(value=>{if(!current())throw Error('copy-scope-changed');clipboardAt=performance.now();return new Blob([value],{type:'text/plain'});});blob.catch(()=>{});clipboardAttempt=Promise.resolve(navigator.clipboard.write([new ClipboardItem({'text/plain':blob})])).then(()=>true,()=>false);}catch{}
      const content=await contentPromise;if(!current())return;note('runtime-copy-stage',{reason:'serialized',durationMs:serialized??Math.round(performance.now()-started)});
      let copied=gestureCopied||(clipboardAttempt?await clipboardAttempt:false);
      if(!copied&&!clipboardAttempt&&navigator.clipboard?.writeText)try{clipboardAt=performance.now();await navigator.clipboard.writeText(content);copied=true;}catch{}
      if(current())note('runtime-copy-stage',{reason:copied?(gestureCopied?'gesture-clipboard-complete':'clipboard-complete'):'clipboard-unavailable',durationMs:clipboardAt===null?0:Math.round(performance.now()-clipboardAt)});
      if(generation!==copyGeneration || currentScope()!==roomScope || (window.WatchFusionSoloDiagnostics?.scopeToken?.()||'')!==soloContext)return;
      if(!copied&&!gesture&&content.length<=262144) {
        const previous=document.activeElement, temporary=document.createElement('textarea');
        temporary.value=content; temporary.setAttribute('aria-hidden','true');
        Object.assign(temporary.style,{position:'fixed',top:'-10000px',left:'-10000px',width:'1px',height:'1px'});
        document.body.appendChild(temporary);
        try {temporary.focus({preventScroll:true}); temporary.select(); copied=document.execCommand?.('copy')===true;}
        catch {} finally {
          temporary.remove();
          try {previous?.focus?.({preventScroll:true});} catch {}
        }
      }
      if(copied) {
        copy.textContent='Copied';
        setTimeout(()=>{if(copy && generation===copyGeneration && !copyBusy && manualContent===null)copy.textContent='Copy log';},1500);
      } else {manualContent=content;manualStamp=content.match(/"generatedAt"\s*:\s*"([^"]+)"/)?.[1]||'time unavailable';if(content.length<=262144)selectManual();else if(copy)copy.textContent='Select to copy';if(fresh)fresh.hidden=live.hidden=false;if(save)save.hidden=content.length<=262144;}
    } catch {if(copy && generation===copyGeneration)copy.textContent='Copy failed';}
    finally {copyBusy=false; if(copy)copy.disabled=false;render();}
  }
  copy?.addEventListener('click', copyLog);if(fresh){fresh.id='syncRoomLogFresh';fresh.type='button';fresh.className=copy.className;fresh.textContent='Copy fresh log';fresh.hidden=true;fresh.addEventListener('click',e=>copyLog(e,true));copy.after(fresh);live.id='syncRoomLogLive';live.type='button';live.className=copy.className;live.textContent='Return to live';live.hidden=true;live.addEventListener('click',()=>{resetCopy();area.value='';render();});fresh.after?.(live);if(!fresh.after)copy.after(live);}
  if(save){save.id='syncRoomLogSave';save.type='button';save.className=copy?.className||'';save.textContent='Save log JSON';save.hidden=true;panel.appendChild(save);save.addEventListener('click',e=>{e.preventDefault?.();e.stopPropagation?.();refreshScope();if(copyBusy||manualContent===null||save.hidden)return;let url;try{url=URL.createObjectURL(new Blob([manualContent],{type:'application/json'}));const link=document.createElement('a');link.href=url;link.download='WatchFusion-Room-'+manualStamp.replace(/[^0-9TZ-]/g,'-')+'.json';document.body.appendChild(link);try{link.click();}finally{link.remove();}resetCopy();area.value='';render();}catch{if(count)count.textContent='Save unavailable · Select to copy';}finally{if(url)setTimeout(()=>URL.revokeObjectURL(url),60000);}});} clear?.addEventListener('click', () => {resetCopy();fullscreenArchive?.clear();if(window.WatchFusionSoloDiagnostics?.active?.()){window.WatchFusionSoloDiagnostics.clear();area.value='';render();return;}entries=[];events=[];eventRetention?.reset();eventRetention?.clearArchive?.();trackSummaries=[];previousActivity=null;lastAt=0;requestAt=-Infinity;droppedSnapshots=droppedEvents=0;lastPeers.clear();lastRowsByMember.clear();lastKey='';lastRendered='';preview=null;observedSong=0;lastSongKey='';area.value='';render();});
  panel.addEventListener('toggle',()=>{if(!panel.open){resetCopy();area.value='';}render();});
  area.addEventListener?.('blur',render); area.addEventListener?.('copy',e=>{if(!e.isTrusted||manualContent===null||!manualSelected||area.selectionStart!==0||area.selectionEnd!==manualContent.length)return;const generation=copyGeneration;setTimeout(()=>{if(!e.defaultPrevented&&generation===copyGeneration&&manualSelected){resetCopy();area.value='';render();}},0);});
  for(const [event,kind] of [['visibilitychange','visibility'],['freeze','freeze'],['resume','resume']]) document.addEventListener?.(event,()=>{requestAt=-Infinity;note('runtime-'+kind,{hidden:document.hidden===true});});
  window.watchFusionRoomSyncLog = {export:exported, wantsSample, observe, note, render};
})();
