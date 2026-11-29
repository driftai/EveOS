/* Room timing telemetry and one-microphone, two-speaker calibration. */
(() => {
  const panel = $('presentationPanel');
  if (!panel) return;
  const $p = id => $('presentation' + id);
  const acoustics = window.WatchFusionAcoustics;
  const Audio = window.AudioContext || window.webkitAudioContext;
  const canRecord = window.isSecureContext && !!navigator.mediaDevices?.getUserMedia && !!Audio && !!window.AudioWorkletNode;
  let key = '', peers = [], proposal = null, applied = null, capture = null, result = null;
  let peerBatch = [], peerBatchAt = 0, peerCoordination = null, observedServerBuild = null;
  let reference = null, receiver = null, requestPending = false, clockProbeNext = false, outputSession = makeClientId(), consumedProposal = null;
  let videoFrame = null, frameOwner = null, frameCallback = null, statusMessage = '';
  let panelReady = false;
  const sourceSpeaker = 'linked-source';
  function mode() {
    if (state?.source?.kind === 'media' && state.source.url) return 'direct';
    return state?.source?.videoId ? 'youtube' : null;
  }
  function identity() {
    if (!roomId || !session || !mode()) return '';
    const source = state.source;
    return JSON.stringify([roomId, session.memberId, state.hostId, state.presentationEpoch, mode(), source.url || source.videoId, !!state.linkedSourceActive]);
  }
  function invalidate() {
    capture?.abort();
    stopTrackingFrames();
    capture = reference = receiver = result = proposal = applied = null;
    peers = []; peerBatch = []; peerBatchAt = 0; peerCoordination = null; clockProbeNext = false; observedServerBuild = null;
    panelReady = false;
    consumedProposal = null;
    statusMessage = '';
  }
  function setStatus(text) {
    statusMessage = text;
    $p('Status').textContent = text;
  }
  function timing() {
    const modeName = mode(), playback = state?.playback;
    if (!playback || !modeName) return null;
    const at = estimatedServerNow(), media = modeName === 'direct' ? mediaVideo : ytPlayer;
    const direct = modeName === 'direct', ytState = direct ? null : media?.getPlayerState?.();
    const position = direct ? media?.currentTime : media?.getCurrentTime?.();
    if (!media || !Number.isFinite(position) || (direct && mediaLoadedUrl !== state.source.url) || (!direct && media.getVideoData?.()?.video_id !== state.source.videoId)) return null;
    const rate = direct ? media.playbackRate : media.getPlaybackRate?.();
    const anchor = Number(playback.projectedAt ?? state.serverTime);
    const base = Number(playback.position);
    if (!Number.isFinite(anchor) || !Number.isFinite(base) || !Number.isFinite(rate) || rate <= 0) return null;
    const running = !playback.paused && !playback.ended;
    const positionMs = position * 1000;
    const roomPositionMs = base * 1000 + (running ? Math.max(0, at - anchor) * (Number(playback.rate) || 1) : 0);
    const diagnostics = direct ? {correctiveSeeks:mediaSyncSeeks, action:mediaSyncAction} : window.watchFusionSyncDiagnostics?.();
    const hostServo = !direct && isHost() ? window.watchFusionHostZeroCenter?.diagnostics?.() : null;const z=!direct?window.WatchFusionZeroConverge?.diagnostics?.():null,trial=!direct?diagnostics?.arbiter?.tvRateRecheck:null;
    const syncReference = window.watchFusionPlayout?.status?.();
    const following = followsRoomPlayback();
    const target = !(following || isHost()) ? null : direct ? window.mediaPlayback?.target?.(at, media.duration) : window.watchFusionYouTubeTarget?.(at, media.getDuration?.());
    const adjustmentMs = running && following ? window.watchFusionPresentation?.adjustmentMs?.() ?? diagnostics?.deviceDelayMs ?? 0 : 0;
    const sourceAgeMs = sourceSampleAge();
    const volume = direct ? media.volume : (media.getVolume?.() ?? 100) / 100;
    return {
      clientBuild:'wf-06jid', mode: modeName, sampledAt: at, positionMs, roomPositionMs, rate, ...(isHost() && window.WatchFusionMirrorConvergenceGate?.contradicted?.() ? {mirrorContradicted:true} : {}),
      targetPositionMs: Number.isFinite(target) ? target * 1000 : null,
      bufferedUntilMs: direct ? window.watchFusionPlayout?.bufferedUntil(media, position) : null,
      playing: running && (direct ? !media.paused && !media.ended : ytState === 1),
      buffering: direct ? media.seeking || media.readyState < 3 : ytState === 3,
      ready: direct ? !!mediaPlayerReady : !!ytPlayerReady && !playerInitializing && !primingPlayer,
      audible: volume > .01 && (direct ? !media.muted : media.isMuted?.() === false),
      outputSession, follows: !isHost() && following, adjustmentMs, correcting: (!direct && (window.watchFusionViewerArbiter?.correcting?.() === true || z?.active===true || z?.restoring===true)) || hostServo?.active === true,
      videoFrameOffsetMs: direct && videoFrame && performance.now() - videoFrame.at < 500 ? videoFrame.offset : null,
      rttMs: window.watchPartyClock.rttMs(), offsetMs: window.watchPartyClock.offsetMs(),
      clockWitness: window.watchPartyClock.witnessReady?.() === true, ...(!direct&&isHost()?{precisionAllowanceMs:window.watchPartyClock.fineAllowanceMs?.()??null}:{}), ...(z?{memberPrecision:{reason:z.reason,medianMs:z.medianMs,madMs:z.madMs,pulses:z.pulses,active:z.active,restoring:z.restoring,verdict:z.actuator?.verdict,verification:z.actuator?.verificationReason,rateTrial:trial?.reason,rateAttempts:trial?.attempts,clockAllowanceMs:window.watchPartyClock.fineAllowanceMs?.()}}:{}),
      corrections: isHost() ? Math.max(diagnostics?.arbiter?.corrections??0,diagnostics?.correctiveSeeks??0)+(hostServo?.attempts??0) : diagnostics?.correctiveSeeks ?? null, recentCorrection: hostServo?.active ? 'rate-correction' : diagnostics?.action ?? null, sourceAgeMs,
      timingReference: syncReference?.reference === 'peer-cohort' && Number.isFinite(syncReference.uncertaintyMs) ? 'Shared cohort ±'+Math.round(syncReference.uncertaintyMs)+' ms' : syncReference?.reference === 'linked-tab' ? 'Linked tab (estimated clock)' : 'Room clock (limited)',
      hostCorrection: window.WatchFusionHostPeerRecovery?.diagnostics?.()?.outcome === 'host-peer-rejoin' ? 'Peers corroborated · host rejoin' : hostServo?.outcome ?? null, hostRecovery: isHost() ? {...(window.WatchFusionHostPeerRecovery?.diagnostics?.()??{}),linkedSource:window.WatchFusionHostSourceConverge?.diagnostics?.()??null} : null, sensor: window.WatchFusionSensorProvenance?.describe?.({direct, media, now:performance.now(), clock:window.watchPartyClock.offsetBound?.(), source:isHost()&&window.watchFusionLinkedTab?.publishing?.()?window.watchFusionLinkedTab.metadata?.():null}) ?? null,
      startupWaitMs: !direct && Number.isFinite(diagnostics?.startup?.startDelayMs) ? diagnostics.startup.startDelayMs : null, startupPhase:direct?'direct-ready':diagnostics?.arbiter?.locked&&diagnostics?.startup?.transitionPhase==='decoder-confirmed'?'fine-locked':diagnostics?.startup?.transitionPhase||'source-awaiting',
      filteredDriftMs: Number.isFinite(diagnostics?.filteredDriftSec) ? Math.round(diagnostics.filteredDriftSec * 1000) : null, audioReadiness:(()=>{const a=window.WatchFusionRoomAudioUnlock?.diagnostics?.();const room=typeof authoritativeRoomAudio==='function'?authoritativeRoomAudio():null;if(room&&(room.muted||room.volume<=0))return 'room-muted';if(a?.needsTap)return 'needs-gesture';if(a?.probing)return 'verifying';return volume>.01&&(direct?!media.muted:media.isMuted?.()===false)?'player-unmuted':autoplayWasBlocked?'autoplay-blocked':'unknown';})(),
      decoderRecovery: !direct ? {outcome:window.WatchFusionDecoderRescue?.diagnostics?.()?.outcome,steps:window.WatchFusionDecoderRescue?.diagnostics?.()?.steps,healthyProgressMs:window.WatchFusionDecoderRescue?.diagnostics?.()?.healthyProgressMs,stallMs:diagnostics?.startup?.stalledMs,stallSteps:diagnostics?.arbiter?.stallSteps,arbiterReason:diagnostics?.arbiter?.reason,replayLoads:diagnostics?.replayLoads,events:window.WatchFusionDecoderRescue?.recoveryEvents?.(roomId)} : null,
      seekHealth: diagnostics?.seekGuard ? {reason:diagnostics.seekGuard.reason, attempts:diagnostics.seekGuard.attempts,
        failures:diagnostics.seekGuard.failures, overshoots:diagnostics.seekGuard.overshoots,
        cooldownRemainingMs:diagnostics.seekGuard.cooldownRemainingMs,
        recoveryAttempts:diagnostics.seekGuard.recoveryAttempts,
        lastRecoveryBiasMs:diagnostics.seekGuard.lastRecoveryBiasMs} : null
    };
  }
  function peerCandidate(observeOnly = false) {
    if (!isHost() || !state?.linkedSourceActive || Date.now() - peerBatchAt > 1600) return null;
    return window.WatchFusionPrecisionPolicy?.peerCandidate({peers:peerBatch, coordination:peerCoordination,
      member:session?.publicId, segment:state.playoutSegment, sourceAgeMs:sourceSampleAge(),
      now:estimatedServerNow(), sourceErrorMs:window.watchFusionPlayout?.sourceErrorMs, observeOnly});
  }
  function sourceSampleAge() {
    if (!window.watchFusionLinkedTab?.publishing?.()) return null;
    const at = window.watchFusionLinkedTab.metadata()?.sampledAt;
    return Number.isFinite(at) ? Math.max(0, Date.now() - at) : null;
  }
  function linkedTiming() {
    const local = timing(), metadata = window.watchFusionLinkedTab?.metadata?.();
    const age = sourceSampleAge(), rate = Number(metadata?.rate);
    if (!local || !metadata || age === null || age > 900 || !Number.isFinite(rate) || !Number.isFinite(metadata.currentTime) ||
        (local.mode === 'youtube' && window.parseYoutubeInput?.(metadata.pageUrl) !== state.source.videoId)) return null;
    // The paired browser supplies player timestamps, never evidence its speaker is audible.
    const lag = age * rate;
    return { ...local, sampledAt:local.sampledAt - age, roomPositionMs:local.roomPositionMs - lag,
      positionMs:metadata.currentTime * 1000, targetPositionMs:null, adjustmentMs:0, rate, playing:!metadata.paused && !metadata.ended,
      ready:metadata.currentTime > 0, audible:Number(metadata.volume) > .01, buffering:metadata.buffering === true, sourceAgeMs:age, follows:false };
  }

  function stopTrackingFrames() {
    if (frameCallback !== null) frameOwner?.cancelVideoFrameCallback?.(frameCallback);
    frameOwner = videoFrame = frameCallback = null;
  }

  function trackVideoFrames() {
    const video = mode() === 'direct' ? mediaVideo : null;
    if (frameOwner === video) return;
    stopTrackingFrames();
    frameOwner = video;
    if (!video?.requestVideoFrameCallback) return;
    const frame = (at, data) => {
      if (frameOwner !== video || document.hidden) { if (frameOwner === video) frameOwner = null; return; }
      // DOM presentation estimates are deliberately separate from speaker measurements.
      const offset = (video.currentTime - data.mediaTime) * 1000 / video.playbackRate + data.expectedDisplayTime - at;
      if (Number.isFinite(offset)) videoFrame = { at, offset };
      frameCallback = video.requestVideoFrameCallback(frame);
    };
    frameCallback = video.requestVideoFrameCallback(frame);
  }

  async function exchange(body, signal, onReceived) {
    const active = identity();
    if (!active || state.presentationEpoch == null) throw new Error('Restart WatchFusion to load timing diagnostics.');
    const payload={epoch:state.presentationEpoch, segment:state.playoutSegment, diagnostics:panel.open, ...body}, queued=payload.report?.decoderRecovery?.events; if(Array.isArray(queued)){const fit=queued.slice();payload.report={...payload.report,decoderRecovery:{...payload.report.decoderRecovery,events:fit}};while(fit.length&&JSON.stringify(payload).replace(/[^\x00-\x7f]/g,'xxx').length>2560)fit.pop();if(!fit.length)delete payload.report.decoderRecovery.events;} if(payload.report?.memberPrecision&&JSON.stringify(payload).replace(/[^\x00-\x7f]/g,'xxx').length>2560){payload.report={...payload.report};delete payload.report.memberPrecision;} if(payload.report?.precisionAllowanceMs!=null&&JSON.stringify(payload).replace(/[^\x00-\x7f]/g,'xxx').length>2560){payload.report={...payload.report};delete payload.report.precisionAllowanceMs;} if(typeof window!=='undefined')window.WatchFusionFullscreenObservation?.attach?.(payload,payload.report?.mode==='direct'?mediaVideo:null); const response = await fetch(apiUrl('/api/rooms/' + encodeURIComponent(roomId) + '/presentation'), {
      method: 'POST', cache: 'no-store', signal, headers: {'Content-Type':'application/json','x-member-id':session.memberId},
      body: JSON.stringify(payload)
    });
    onReceived?.(Date.now()); // timestamp response headers before JSON decoding adds local jitter
    const data = await response.json().catch(() => ({}));
    if (identity() !== active) throw new Error('Room or playback source changed.');
    if (!response.ok) throw new Error(response.status === 404 || response.status === 405
      ? 'Restart WatchFusion to load timing diagnostics.' : data.error || 'Could not exchange room timing.');
    return data;
  }

  function adjustment(value) { return value ? Math.abs(Math.round(value)) + ' ms ' + (value < 0 ? 'earlier' : 'later') : '0 ms'; }
  function signed(value) { return (value > 0 ? '+' : '') + Math.round(value) + ' ms'; }
  function refreshOptions(select, candidates, preferred) {
    const selected = select.value || preferred;
    const items = candidates.map(peer => [peer.member, peer.member === sourceSpeaker ? 'Attached source tab (if audible)' : state.members?.find(member => member.id === peer.member)?.name || 'Viewer']);
    const serial = JSON.stringify(items);
    if (select.dataset.members === serial) return;
    select.dataset.members = serial;
    select.replaceChildren(...items.map(([value, name]) => new Option(name, value)));
    if (items.some(([value]) => value === selected)) select.value = selected;
  }

  function updatePanel() {
    const current = identity();
    if (key !== current) { key = current; invalidate(); }
    if(!current && window.WatchFusionSoloDiagnostics?.active?.())return; panel.hidden = !current;
    if (!current || !panel.open) return;
    if (proposal?.expiresAt <= estimatedServerNow()) proposal = null;
    if (reference && !capture && Date.now() - reference.recordedAt > 120000) reference = receiver = result = null;
    window.watchFusionSyncCenter?.renderPeers($p('Peers'), peers, state.members || []);
    const host = isHost(), busy = !!capture;
    const candidates = peers.filter(peer => peer.ready);
    const following = candidates.filter(peer => peer.follows);
    const linked = host && linkedTiming();
    $p('Capture').hidden = !(host && canRecord && panelReady);
    if (host && canRecord && !busy) {
      const references = linked ? [...candidates, {member:sourceSpeaker}] : candidates;
      refreshOptions($p('Reference'), references, state.hostId);
      refreshOptions($p('Receiver'), following, following[0]?.member);
    }
    for (const name of ['Reference','Receiver','RecordReference','RecordReceiver']) $p(name).disabled = busy || !following.length || !candidates.length;
    $p('RecordReceiver').disabled ||= !reference;
    $p('Cancel').hidden = !busy;
    $p('Send').disabled = busy || !result;
    $p('Choice').hidden = !proposal && !applied;
    $p('Apply').hidden = !proposal;
    $p('Clear').hidden = !applied;
    if (proposal && !statusMessage) $p('Status').textContent = 'Measured adjustment ' + adjustment(proposal.adjustmentMs) + ' (±' + proposal.uncertaintyMs + ' ms). Keep the same speaker output.';
    else if (applied && !statusMessage) $p('Status').textContent = 'Measured adjustment active · ' + adjustment(applied.adjustmentMs) + '.';
    else if (!statusMessage) $p('Status').textContent = host && !following.length
      ? 'Waiting for a timing report from another device.'
      : 'The latest player timing appears below.';
  }

  async function report(onTiming, roomKey) {
    updatePanel();
    const backgroundHost = document.hidden && !!onTiming && isHost() && state?.linkedSourceActive === true && mode()==='youtube' && !state.playback.paused && !state.playback.ended;
    if (!key || requestPending || (document.hidden && !backgroundHost) || (!onTiming && !panel.open)) return;
    if (!document.hidden && (panel.open || onTiming)) trackVideoFrames();
    const report = clockProbeNext ? null : timing(), trace = window.watchFusionRoomSyncLog?.wantsSample();
    const active = key, segment = state.playoutSegment, output = outputSession, controller = new AbortController(), began = performance.now();
    const current = () => identity() === active && state?.playoutSegment === segment && outputSession === output;
    const deadline = onTiming && !state.playback.paused && !state.playback.ended ? 1100 : 1800;
    requestPending = true;
    const timeout = setTimeout(() => controller.abort(), deadline);
    try {
      const sentAt = Date.now(); let receivedAt;
      const data = await exchange({...(report?.rttMs != null && window.watchPartyClock.precise() ? {report} : {}), trace}, controller.signal, at => {receivedAt = at;});
      if (!current() || controller.signal.aborted || performance.now()-began >= deadline) return;
      window.watchPartyClock.update(data.serverTime, sentAt, receivedAt, data.serverReceivedAt); clockProbeNext = false;
      observedServerBuild=data.serverBuild==='wf-06jid'?'wf-06jid':null;
      onTiming?.(data.coordination, roomKey, sentAt);
      if (report&&data.recoveryAck) window.WatchFusionDecoderRescue?.acknowledgeRecovery?.(roomId,data.recoveryAck); if (trace && data.peers) window.watchFusionRoomSyncLog?.observe(data.peers, data.coordination, data.roster,data.recoveryHistory);
      if (data.peers) { peerBatch = data.peers; peerBatchAt = Date.now(); peerCoordination = data.coordination; if (statusMessage === 'Timing reports briefly unavailable.') statusMessage = ''; }
      if (!panel.open || !data.peers) return;
      panelReady = true;
      if (result && !capture && !data.peers.some(item => item.member === receiver?.member)) result = null;
      const next = data.proposal?.id !== consumedProposal && data.proposal?.outputSession === outputSession ? data.proposal : null;
      if (next && next.id !== proposal?.id) statusMessage = '';
      proposal = next;
      peers = data.peers;
      updatePanel();
    } catch (error) {
      if (current() && !controller.signal.aborted && error?.message === 'Stale or invalid playback timing.' && report) clockProbeNext = true;
      if (current() && panel.open && !capture && !controller.signal.aborted && error?.name !== 'AbortError') setStatus(/Restart WatchFusion/.test(error?.message || '') ? error.message : 'Timing reports briefly unavailable.');
    } finally {
      clearTimeout(timeout);
      requestPending = false;
    }
  }

  function chooseTiming(samples, frames) {
    const usable = samples.filter(sample => sample.playing && sample.ready && sample.audible && !sample.buffering
      && Number.isFinite(sample.rttMs) && sample.rttMs <= 45);
    if (usable.length < 4 || samples.length !== usable.length || usable.at(-1).sampledAt - usable[0].sampledAt < 2500 ||
        Math.abs(usable[0].sampledAt - frames) > 1500 || usable.at(-1).sampledAt - frames > 6200) return null;
    const rate = usable[0].rate, roomRate = Number(state.playback.rate) || 1;
    if (usable.some(sample => Math.abs(sample.rate - rate) > .001 || sample.outputSession !== usable[0].outputSession) || Math.abs(rate - roomRate) > .001) return null;
    const projected = usable.map(sample => sample.positionMs + (frames - sample.sampledAt) * rate).sort((a,b) => a-b);
    const phases = usable.map(sample => sample.positionMs - sample.roomPositionMs).sort((a,b) => a-b);
    const jitterMs = (projected.at(-1) - projected[0]) / 2;
    if (jitterMs > 18 || phases.at(-1) - phases[0] > 40) return null;
    const middle = usable[Math.floor(usable.length / 2)];
    return {
      rate, outputSession: usable[0].outputSession, positionMs: projected[Math.floor(projected.length / 2)],
      roomPositionMs: middle.roomPositionMs + (frames - middle.sampledAt) * roomRate,
      rttMs: Math.max(...usable.map(sample => sample.rttMs)), jitterMs: Math.ceil(jitterMs)
    };
  }

  async function peerSample(member, signal) {
    if (member === sourceSpeaker) return linkedTiming();
    if (member === session.publicId) return timing();
    const data = await exchange({diagnostics:true}, signal);
    return data.peers.find(peer => peer.member === member);
  }

  async function record(which) {
    if (capture || !canRecord || !isHost() || !panel.open) return;
    const member = $p(which === 'reference' ? 'Reference' : 'Receiver').value;
    if (!member || (which === 'receiver' && (!reference || member === reference.member))) {
      setStatus('Choose two different speakers.'); return;
    }
    const active = key, generation = outputSession;
    const controller = new AbortController(), { signal } = controller;
    capture = controller;
    result = null;
    receiver = null;
    if (which === 'reference') reference = null;
    updatePanel();
    setStatus('Preparing microphone…');
    let stream, context, node, timer, deadline;
    try {
      context = new Audio();
      const started = context.resume().catch(() => {});
      signal.addEventListener('abort', () => {
        stream?.getTracks().forEach(item => item.stop());
        if (context.state !== 'closed') void context.close().catch(() => {});
      }, {once:true});
      stream = await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:false,noiseSuppression:false,autoGainControl:false,channelCount:1}});
      if (signal.aborted || key !== active) return;
      const track = stream.getAudioTracks()[0], settings = track?.getSettings?.() || {};
      if (!track || settings.echoCancellation || settings.noiseSuppression || settings.autoGainControl) throw new Error('Turn off microphone processing to measure speaker timing.');
      const profile = JSON.stringify([settings.deviceId, settings.sampleRate, context.sampleRate]);
      if (which === 'receiver' && reference?.profile !== profile) throw new Error('The microphone changed. Record the reference again.');
      track.addEventListener('ended', () => { setStatus('Microphone disconnected.'); controller.abort(); }, {once:true});
      await started;
      await context.audioWorklet.addModule(new URL('/client/acoustic-microphone.worklet.js', location.origin));
      if (signal.aborted) return;
      node = new AudioWorkletNode(context, 'watchfusion-microphone');
      const silent = context.createGain();
      silent.gain.value = 0;
      context.createMediaStreamSource(stream).connect(node).connect(silent).connect(context.destination);
      const samples = [];
      let sampling = false;
      const take = async () => {
        if (sampling || signal.aborted) return;
        sampling = true;
        try {
          const sample = await peerSample(member, signal);
          const now = estimatedServerNow();
          if (sample && now - sample.sampledAt < 1400 && sample.sampledAt > (samples.at(-1)?.sampledAt ?? -Infinity)) {
            // Each untrusted report is validated again before it can influence a measurement.
            samples.push(sample);
          }
        } catch { /* Missing samples make this run inconclusive. */ }
        finally { sampling = false; }
      };
      timer = setInterval(() => void take(), 350);
      void take();
      setStatus('Recording for five seconds. Keep only the selected speaker audible.');
      const clockBefore = estimatedServerNow() - context.currentTime * 1000;
      const recording = await new Promise((resolve, reject) => {
        const fail = () => reject(new Error('Recording ended before a complete sample was available.'));
        signal.addEventListener('abort', fail, {once:true});
        deadline = setTimeout(fail, 7000);
        node.port.onmessage = ({data}) => resolve(data);
        node.port.postMessage('record');
      });
      if (generation !== outputSession || active !== key || signal.aborted) return;
      const clockAfter = estimatedServerNow() - context.currentTime * 1000;
      const clockJitter = Math.abs(clockAfter - clockBefore) / 2;
      if (clockJitter > 12) throw new Error('Microphone timing was unstable. Replay the section while this page stays visible.');
      const startedAt = recording.time * 1000 + (clockBefore + clockAfter) / 2;
      const frameTiming = chooseTiming(samples, startedAt);
      if (!frameTiming) throw new Error('Player timing was unstable or unavailable. Replay a steady section and record again.');
      frameTiming.jitterMs += Math.ceil(clockJitter);
      const captured = { member, timing: frameTiming, envelope: recording.envelope, profile, generation, recordedAt: Date.now() };
      if (which === 'reference') {
        reference = captured;
        setStatus('Reference captured. Replay the same section with only the second speaker audible.');
      } else {
        if (!reference || reference.generation !== generation || Date.now() - reference.recordedAt > 120000) throw new Error('Record the reference again.');
        receiver = captured;
        const expected = (reference.timing.positionMs - receiver.timing.positionMs) / reference.timing.rate;
        const detection = acoustics.estimate(reference.envelope, receiver.envelope, expected);
        result = acoustics.measure(reference.timing, receiver.timing, detection);
        receiver.envelope = null;
        if (!result) { receiver = null; throw new Error('Could not confidently match these recordings. Replay the reference section and reduce background sound.'); }
        setStatus('Estimated speaker-path gap ' + signed(result.observedMs) + ' (±' + result.uncertaintyMs + ' ms). Estimated current gap ' + signed(result.residualMs) + '. Suggested adjustment ' + adjustment(result.adjustmentMs) + '.');
      }
    } catch (error) {
      if (!signal.aborted && identity() === active) setStatus(error.message || 'Microphone capture failed.');
    } finally {
      clearInterval(timer); clearTimeout(deadline);
      controller.abort();
      if (capture === controller) capture = null;
      for (const track of stream?.getTracks() || []) track.stop();
      node?.disconnect();
      if (context && context.state !== 'closed') void context.close().catch(() => {});
      updatePanel();
    }
  }

  async function send() {
    if (!result || !receiver || !isHost()) return;
    const candidate = result, active = key, generation = outputSession, target = receiver.member, targetOutput = receiver.timing.outputSession;
    result = null;
    updatePanel();
    const controller = new AbortController(), timeout = setTimeout(() => controller.abort(), 1800);
    try {
      await exchange({proposal:{target, outputSession:targetOutput, id:makeClientId(), ...candidate}}, controller.signal);
      if (key === active && generation === outputSession) setStatus('Measured adjustment sent. Apply it on that viewer, then select the next speaker or close this panel.');
    } catch (error) {
      if (key === active && generation === outputSession) { result = candidate; setStatus(error.message); }
    } finally { clearTimeout(timeout); }
    updatePanel();
  }

  function resync(previous) {
    const current = timing();
    if (!current?.playing || current.buffering || !current.ready) return;
    const change = Math.abs(current.adjustmentMs - previous);
    if (mode() === 'direct') window.mediaPlayback?.sync?.({force:change > 400});
    else if (change >= 150) syncPlayer({force:true});
    else if (change > 0) window.applyAdaptiveViewerSync?.(true, true);
  }

  function apply() {
    if (!proposal || isHost() || !key || proposal.outputSession !== outputSession || proposal.expiresAt <= estimatedServerNow()) return;
    const current = timing();
    if (!current?.playing || current.buffering || !current.ready) { setStatus('Wait for playback to settle before applying.'); return; }
    const item = proposal;
    applied = { ...item, key, generation: outputSession };
    proposal = null;
    consumedProposal = item.id;
    void exchange({dismiss:item.id}).catch(() => {});
    setStatus('Measured adjustment active · ' + adjustment(item.adjustmentMs) + '.');
    resync(current.adjustmentMs);
    updatePanel();
  }

  function clear() {
    const previous = applied?.adjustmentMs;
    applied = null;
    void report();
    setStatus('Previous device timing restored.');
    updatePanel();
    resync(previous);
  }

  panel.addEventListener('toggle', () => {
    if (panel.open) { statusMessage = ''; void report(); }
    else {
      stopTrackingFrames();
      capture?.abort();
      reference = receiver = result = null;
    }
  });
  $p('Reference').addEventListener('change', () => { reference = receiver = result = null; updatePanel(); });
  $p('Receiver').addEventListener('change', () => { receiver = result = null; updatePanel(); });
  $p('RecordReference').addEventListener('click', () => void record('reference'));
  $p('RecordReceiver').addEventListener('click', () => void record('receiver'));
  $p('Cancel').addEventListener('click', () => { setStatus('Recording canceled.'); capture?.abort(); });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) stopTrackingFrames();
    if (document.hidden && capture) { setStatus('Recording canceled because this page was hidden.'); capture.abort(); }
  });
  $p('Send').addEventListener('click', () => void send());
  $p('Apply').addEventListener('click', apply);
  $p('Clear').addEventListener('click', clear);
  navigator.mediaDevices?.addEventListener?.('devicechange', () => {
    const previous = applied?.adjustmentMs;
    outputSession = makeClientId();
    invalidate();
    setStatus('Audio output changed. Waiting for current device timing.');
    resync(previous);
    updatePanel();
  });
  function activeAdjustment() {
    return applied?.key === identity() && applied.generation === outputSession ? applied : null;
  }

  window.watchFusionPresentation = {
    build:'wf-06jid', serverBuild:()=>observedServerBuild,
    render: updatePanel,
    exchange: report, peerCandidate,
    open: () => panel.open,
    useManualTiming: () => { if (applied) { applied = null; setStatus('Advanced device timing active.'); updatePanel(); } },
    active: activeAdjustment,
    adjustmentMs: () => activeAdjustment()?.adjustmentMs ?? null,
    diagnostics: () => ({ mode: mode(), linked: !!state?.linkedSourceActive, local: timing(), attachedSource: linkedTiming(), peers, speakerMeasurement: activeAdjustment() && {
      adjustmentMs: applied.adjustmentMs, observedMs: applied.observedMs, uncertaintyMs: applied.uncertaintyMs
    } })
  };
  updatePanel();

})();
