'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function makeEl(id = '') {
  const listeners = new Map();
  return {
    id,
    open: true,
    hidden: false,
    disabled: false,
    textContent: '',
    value: '',
    dataset: {},
    children: [],
    replaceChildren(...items) { this.children = items; },
    addEventListener(type, fn) { if (!listeners.has(type)) listeners.set(type, []); listeners.get(type).push(fn); },
    dispatch(type, ev = {}) { for (const fn of listeners.get(type) || []) fn(ev); },
  };
}

function loadPresentationSync(opts = {}) {
  const code = fs.readFileSync(path.join(ROOT, 'tools/WatchFusion/public/client/presentation-sync.js'), 'utf8');
  const els = new Map();
  const getEl = (id) => {
    if (!els.has(id)) els.set(id, makeEl(id));
    return els.get(id);
  };
  const docListeners = new Map();
  const mediaListeners = new Map();
  let serverNow = 100000;
  let seqId = 0;
  let hostFlag = opts.isHost ?? true;
  let followFlag = opts.follows ?? false;
  const fetchCalls = [];
  const resyncCalls = [];
  const frameCbs = [];

  let fetchHandler = opts.fetchHandler || (async () => ({
    ok: true,
    status: 200,
    json: async () => ({
      serverTime: serverNow,
      serverReceivedAt: serverNow - 1,
      serverBuild: 'wf-06jid',
      coordination: { ok: true },
      peers: [
        { member: 'host-pub', ready: true, follows: false, playing: true, audible: true, buffering: false, rttMs: 12, rate: 1, outputSession: 'out-h', sampledAt: serverNow - 50, positionMs: 10000, roomPositionMs: 10000 },
        { member: 'viewer-pub', ready: true, follows: true, playing: true, audible: true, buffering: false, rttMs: 14, rate: 1, outputSession: 'out-v', sampledAt: serverNow - 50, positionMs: 10020, roomPositionMs: 10000 },
      ],
      proposal: opts.proposal || null,
      recoveryAck: { ack: 1 },
    }),
  }));

  const state = opts.state || {
    hostId: 'host-pub',
    presentationEpoch: 3,
    playoutSegment: 1,
    serverTime: serverNow,
    linkedSourceActive: true,
    source: { kind: 'media', url: 'https://example.test/video.mp4', videoId: null },
    playback: { paused: false, ended: false, position: 10, rate: 1, projectedAt: serverNow },
    members: [{ id: 'host-pub', name: 'Host' }, { id: 'viewer-pub', name: 'Viewer' }],
  };

  let workletPort = null;
  class FakeAudioContext {
    constructor() {
      this.sampleRate = 48000;
      this.state = 'running';
      this.destination = {};
      this.audioWorklet = { addModule: async () => {} };
    }
    get currentTime() { return (serverNow - 100000) / 1000 + 1.0; }
    async resume() {}
    async close() { this.state = 'closed'; }
    createGain() { return { gain: { value: 1 }, connect: () => ({ connect: () => {} }) }; }
    createMediaStreamSource() {
      return {
        connect(n) { return { connect(g) { return { connect() {} }; } }; },
      };
    }
  }
  class FakeAudioWorkletNode {
    constructor() {
      this.port = {
        onmessage: null,
        postMessage: (msg) => {
          if (msg === 'record' && opts.onRecord) opts.onRecord(this.port);
        },
      };
      workletPort = this.port;
    }
    disconnect() {}
  }

  let micSettings = { deviceId: 'mic-1', sampleRate: 48000, echoCancellation: false, noiseSuppression: false, autoGainControl: false };
  const mediaDevices = {
    getUserMedia: async () => {
      const trackListeners = new Map();
      return {
        getAudioTracks: () => [{
          getSettings: () => micSettings,
          stop() {},
          addEventListener(t, fn) { trackListeners.set(t, fn); },
        }],
        getTracks: () => [{ stop() {} }],
      };
    },
    addEventListener(t, fn) { if (!mediaListeners.has(t)) mediaListeners.set(t, []); mediaListeners.get(t).push(fn); },
  };

  const mediaVideo = {
    currentTime: 10,
    duration: 120,
    playbackRate: 1,
    paused: false,
    ended: false,
    seeking: false,
    readyState: 4,
    volume: 0.8,
    muted: false,
    requestVideoFrameCallback(cb) { frameCbs.push(cb); return frameCbs.length; },
    cancelVideoFrameCallback() {},
  };

  const ytPlayer = {
    getPlayerState: () => 1,
    getCurrentTime: () => 10,
    getPlaybackRate: () => 1,
    getDuration: () => 120,
    getVolume: () => 80,
    isMuted: () => false,
    getVideoData: () => ({ video_id: 'abc123def45' }),
  };

  const windowObj = {
    isSecureContext: true,
    AudioContext: FakeAudioContext,
    AudioWorkletNode: FakeAudioWorkletNode,
    WatchFusionAcoustics: {
      estimate: () => ({ lagMs: 25, confidence: 0.95 }),
      measure: () => opts.measureResult !== undefined ? opts.measureResult : ({ adjustmentMs: -25, observedMs: 25, residualMs: 20, uncertaintyMs: 4 }),
    },
    watchPartyClock: {
      rttMs: () => 12,
      offsetMs: () => 1,
      witnessReady: () => true,
      precise: () => true,
      fineAllowanceMs: () => 4,
      offsetBound: () => ({ boundMs: 4 }),
      update() {},
    },
    watchFusionPlayout: {
      status: () => ({ reference: 'peer-cohort', uncertaintyMs: 6 }),
      bufferedUntil: () => 25000,
      sourceErrorMs: 3,
    },
    mediaPlayback: {
      target: () => 10,
      sync: (arg) => resyncCalls.push(['media', arg]),
    },
    watchFusionYouTubeTarget: () => 10,
    watchFusionSyncDiagnostics: () => ({
      deviceDelayMs: 0,
      correctiveSeeks: 1,
      action: 'hold',
      filteredDriftSec: 0.005,
      arbiter: { corrections: 1, locked: true, stallSteps: 0, reason: 'ok', tvRateRecheck: { reason: 'none', attempts: 0 } },
      startup: { startDelayMs: 120, transitionPhase: 'decoder-confirmed', stalledMs: 0 },
      seekGuard: { reason: 'ok', attempts: 1, failures: 0, overshoots: 0, cooldownRemainingMs: 0, recoveryAttempts: 0, lastRecoveryBiasMs: 0 },
    }),
    watchFusionLinkedTab: {
      publishing: () => true,
      metadata: () => ({ sampledAt: Date.now() - 100, rate: 1, currentTime: 10, paused: false, ended: false, volume: 1, buffering: false, pageUrl: 'https://youtu.be/abc123def45' }),
    },
    parseYoutubeInput: () => 'abc123def45',
    WatchFusionPrecisionPolicy: { peerCandidate: (arg) => ({ candidate: 'viewer-pub', count: arg.peers.length }) },
    watchFusionSyncCenter: { renderPeers() {} },
    watchFusionRoomSyncLog: { wantsSample: () => true, observe() {} },
    WatchFusionDecoderRescue: { diagnostics: () => ({ outcome: 'ok', steps: 0, healthyProgressMs: 5000 }), recoveryEvents: () => opts.recoveryEvents || [], acknowledgeRecovery() {} },
    WatchFusionZeroConverge: { diagnostics: () => opts.zeroDiag || null },
    watchFusionHostZeroCenter: { diagnostics: () => ({ active: false, attempts: 0, outcome: null }) },
    WatchFusionHostPeerRecovery: { diagnostics: () => ({ outcome: 'idle' }) },
    WatchFusionHostSourceConverge: { diagnostics: () => ({ ok: true }) },
    WatchFusionSensorProvenance: { describe: () => ({ kind: 'media' }) },
    WatchFusionRoomAudioUnlock: { diagnostics: () => ({ needsTap: false, probing: false }) },
    applyAdaptiveViewerSync: (a, b) => resyncCalls.push(['adaptive', a, b]),
  };

  let activeIntervalFn = null;
  const ctx = {
    window: windowObj,
    navigator: { mediaDevices },
    document: {
      hidden: false,
      addEventListener(t, fn) { if (!docListeners.has(t)) docListeners.set(t, []); docListeners.get(t).push(fn); },
    },
    location: { origin: 'http://127.0.0.1:8790' },
    performance: { now: () => 1000 },
    $: getEl,
    AudioWorkletNode: FakeAudioWorkletNode,
    Option: function Option(text, value) { this.text = text; this.value = value; },
    AbortController,
    URL,
    Date,
    Math,
    Number,
    String,
    JSON,
    Array,
    Error,
    RegExp,
    setTimeout: (fn, ms) => (ms >= 5000 ? 0 : setTimeout(fn, 1)),
    clearTimeout,
    setInterval: (fn) => { activeIntervalFn = fn; return 99; },
    clearInterval: () => { activeIntervalFn = null; },
    roomId: 'room-1',
    session: { memberId: 'mem-1', publicId: 'host-pub' },
    state,
    mediaVideo,
    mediaLoadedUrl: 'https://example.test/video.mp4',
    mediaPlayerReady: true,
    mediaSyncSeeks: 1,
    mediaSyncAction: 'hold',
    ytPlayer,
    ytPlayerReady: true,
    playerInitializing: false,
    primingPlayer: false,
    autoplayWasBlocked: false,
    isHost: () => hostFlag,
    followsRoomPlayback: () => followFlag,
    estimatedServerNow: () => serverNow,
    makeClientId: () => `cid-${++seqId}`,
    apiUrl: (u) => `http://127.0.0.1:8790${u}`,
    syncPlayer: (arg) => resyncCalls.push(['yt', arg]),
    fetch: async (url, init) => {
      fetchCalls.push({ url, body: JSON.parse(init.body) });
      return fetchHandler(url, init);
    },
  };
  vm.runInNewContext(code, ctx, { filename: 'tools/WatchFusion/public/client/presentation-sync.js' });
  return {
    api: windowObj.watchFusionPresentation,
    els,
    getEl,
    state,
    fetchCalls,
    resyncCalls,
    frameCbs,
    docListeners,
    mediaListeners,
    setServerNow: (v) => { serverNow = v; },
    setHost: (v) => { hostFlag = v; },
    setFollow: (v) => { followFlag = v; },
    setMicSettings: (s) => { micSettings = s; },
    setFetchHandler: (fn) => { fetchHandler = fn; },
    getWorkletPort: () => workletPort,
    tickSampler: () => { activeIntervalFn?.(); },
    ctx,
  };
}

test('watchfusion presentation-sync: direct & youtube telemetry, payload trim, report, proposal apply/clear, devicechange', async () => {
  const bigEvents = Array.from({ length: 40 }, (_, i) => ({ idx: i, detail: 'x'.repeat(80) }));
  const env = loadPresentationSync({
    isHost: true,
    recoveryEvents: bigEvents,
    zeroDiag: { reason: 'ok', medianMs: 1, madMs: 1, pulses: 3, active: false, restoring: false, actuator: { verdict: 'ok', verificationReason: 'ok' } },
  });

  // Direct mode diagnostics + video frame callback
  const diag = env.api.diagnostics();
  assert.equal(diag.mode, 'direct');
  assert.equal(diag.local.playing, true);
  assert.ok(diag.attachedSource);

  let gotTiming = null;
  await env.api.exchange((coord) => { gotTiming = coord; }, 'rk1');
  assert.deepEqual(gotTiming, { ok: true });
  assert.equal(env.api.serverBuild(), 'wf-06jid');
  assert.ok(env.api.peerCandidate());
  assert.ok(env.frameCbs.length >= 1);
  env.frameCbs[0](1000, { mediaTime: 9.99, expectedDisplayTime: 1005 });
  assert.ok(Number.isFinite(env.api.diagnostics().local.videoFrameOffsetMs));

  // Switch to YouTube mode (trims large decoderRecovery.events over 2560 bytes)
  env.state.source = { kind: 'youtube', videoId: 'abc123def45' };
  env.api.render();
  await env.api.exchange();
  const lastReport = env.fetchCalls.at(-1).body.report;
  assert.equal(lastReport.mode, 'youtube');
  assert.ok(JSON.stringify(env.fetchCalls.at(-1).body).length <= 2560);

  // Error path: 404 restart message & stale playback timing probe toggle
  env.setFetchHandler(async () => ({ ok: false, status: 404, json: async () => ({}) }));
  await env.api.exchange();
  assert.match(env.getEl('presentationStatus').textContent, /Restart WatchFusion/);
  env.setFetchHandler(async () => ({ ok: false, status: 400, json: async () => ({ error: 'Stale or invalid playback timing.' }) }));
  await env.api.exchange();
  assert.match(env.getEl('presentationStatus').textContent, /briefly unavailable/);

  // Viewer mode: receive proposal -> apply -> useManualTiming / clear -> devicechange
  const vEnv = loadPresentationSync({ isHost: false, follows: true });
  vEnv.setFetchHandler(async () => ({
    ok: true,
    status: 200,
    json: async () => ({
      serverTime: 100000,
      serverReceivedAt: 99999,
      serverBuild: 'wf-06jid',
      peers: [{ member: 'viewer-pub', ready: true, follows: true }],
      proposal: { id: 'prop-1', outputSession: vEnv.api.diagnostics().local.outputSession, adjustmentMs: -30, observedMs: 30, uncertaintyMs: 5, expiresAt: 200000 },
    }),
  }));
  await vEnv.api.exchange();
  vEnv.getEl('presentationApply').dispatch('click');
  assert.equal(vEnv.api.adjustmentMs(), -30);
  assert.ok(vEnv.api.active());
  vEnv.getEl('presentationClear').dispatch('click');
  await new Promise((r) => setTimeout(r, 15));
  assert.equal(vEnv.api.adjustmentMs(), null);

  // Re-apply and test useManualTiming + devicechange + panel toggle
  vEnv.setFetchHandler(async () => ({
    ok: true,
    status: 200,
    json: async () => ({
      serverTime: 100000,
      peers: [{ member: 'viewer-pub', ready: true, follows: true }],
      proposal: { id: 'prop-2', outputSession: vEnv.api.diagnostics().local.outputSession, adjustmentMs: 200, observedMs: -200, uncertaintyMs: 3, expiresAt: 200000 },
    }),
  }));
  await vEnv.api.exchange();
  vEnv.getEl('presentationApply').dispatch('click');
  assert.equal(vEnv.api.adjustmentMs(), 200);
  vEnv.api.useManualTiming();
  assert.equal(vEnv.api.adjustmentMs(), null);
  for (const fn of vEnv.mediaListeners.get('devicechange') || []) fn();
  assert.match(vEnv.getEl('presentationStatus').textContent, /Audio output changed/);
  vEnv.getEl('presentationPanel').open = false;
  vEnv.getEl('presentationPanel').dispatch('toggle');
});

test('watchfusion presentation-sync: acoustic reference+receiver recording, validation errors, and send', async () => {
  let step = 0;
  const baseTime = 100000;
  let activeEnv = null;
  activeEnv = loadPresentationSync({
    isHost: true,
    onRecord(port) {
      const startNow = activeEnv.ctx.estimatedServerNow();
      const startAudioTime = (startNow - 100000) / 1000 + 1.0;
      let ticks = 0;
      const stepTick = () => {
        ticks += 1;
        step += 1;
        const t = startNow + ticks * 800;
        activeEnv.setServerNow(t);
        activeEnv.ctx.mediaVideo.currentTime = 10 + ((t - baseTime) / 1000);
        activeEnv.tickSampler();
        if (ticks >= 5) {
          setTimeout(() => port.onmessage?.({ data: { time: startAudioTime, envelope: [0.1, 0.2, 0.3] } }), 10);
        } else {
          setTimeout(stepTick, 5);
        }
      };
      setTimeout(stepTick, 5);
    },
  });

  // Populate peers so Reference/Receiver dropdowns work
  await activeEnv.api.exchange();
  activeEnv.getEl('presentationReference').value = 'host-pub';
  activeEnv.getEl('presentationReceiver').value = 'viewer-pub';

  // Reject mic with echoCancellation enabled
  activeEnv.setMicSettings({ deviceId: 'mic-1', sampleRate: 48000, echoCancellation: true });
  activeEnv.getEl('presentationRecordReference').dispatch('click');
  await new Promise((r) => setTimeout(r, 25));
  assert.match(activeEnv.getEl('presentationStatus').textContent, /Turn off microphone processing/);

  // Valid reference capture
  activeEnv.setMicSettings({ deviceId: 'mic-1', sampleRate: 48000, echoCancellation: false, noiseSuppression: false, autoGainControl: false });
  activeEnv.getEl('presentationRecordReference').dispatch('click');
  for (let i = 0; i < 30 && !/Reference captured/.test(activeEnv.getEl('presentationStatus').textContent); i += 1) {
    await new Promise((r) => setTimeout(r, 15));
  }
  assert.match(activeEnv.getEl('presentationStatus').textContent, /Reference captured/);

  // Same speaker rejected
  activeEnv.getEl('presentationReceiver').value = 'host-pub';
  activeEnv.getEl('presentationRecordReceiver').dispatch('click');
  assert.match(activeEnv.getEl('presentationStatus').textContent, /Choose two different speakers/);

  // Valid receiver capture with steady remote peer samples
  let peerSampleIdx = 0;
  activeEnv.setFetchHandler(async () => {
    peerSampleIdx += 1;
    const now = activeEnv.ctx.estimatedServerNow();
    return {
      ok: true,
      status: 200,
      json: async () => ({
        serverTime: now,
        peers: [
          { member: 'viewer-pub', ready: true, follows: true, playing: true, audible: true, buffering: false, rttMs: 12, rate: 1, outputSession: 'out-v', sampledAt: now - 10, positionMs: 10000 + (now - baseTime) + 25, roomPositionMs: 10000 + (now - baseTime) },
        ],
      }),
    };
  });
  activeEnv.getEl('presentationReceiver').value = 'viewer-pub';
  activeEnv.getEl('presentationRecordReceiver').dispatch('click');
  for (let i = 0; i < 30 && !/Estimated speaker-path gap/.test(activeEnv.getEl('presentationStatus').textContent); i += 1) {
    await new Promise((r) => setTimeout(r, 15));
  }
  assert.match(activeEnv.getEl('presentationStatus').textContent, /Estimated speaker-path gap/);

  // Send proposal to server
  activeEnv.getEl('presentationSend').dispatch('click');
  await new Promise((r) => setTimeout(r, 25));
  assert.match(activeEnv.getEl('presentationStatus').textContent, /Measured adjustment sent/);
  assert.ok(activeEnv.fetchCalls.some((c) => c.body.proposal?.target === 'viewer-pub'));
});
