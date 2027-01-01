import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

function makeFakeAudioContext(opts = {}) {
  const created = { sources: [], oscs: [], gains: [], sinkCalls: [] };
  const makeParam = (initial = 0) => ({
    value: initial,
    cancelScheduledValues() {},
    setTargetAtTime(v) { this.value = v; },
    setValueAtTime(v) { this.value = v; },
    exponentialRampToValueAtTime(v) { this.value = v; },
  });
  return {
    created,
    ctx: {
      state: opts.state || 'suspended',
      currentTime: 1.0,
      sampleRate: 48000,
      audioWorklet: { addModule: async () => {} },
      resume: async function () { if (!opts.staySuspended) this.state = 'running'; },
      setSinkId: opts.noSink ? undefined : async (id) => {
        created.sinkCalls.push(id);
        if (opts.sinkError) throw new Error(opts.sinkError);
      },
      createDynamicsCompressor: () => ({ threshold: { value: 0 }, knee: { value: 0 }, ratio: { value: 0 }, attack: { value: 0 }, release: { value: 0 }, connect: (dest) => dest }),
      createGain: () => {
        const g = { gain: makeParam(1), connect: (dest) => dest };
        created.gains.push(g);
        return g;
      },
      createBiquadFilter: () => ({ type: '', frequency: { value: 0 }, connect: (dest) => dest }),
      createBuffer: (ch, len, rate) => {
        const data = new Float32Array(len);
        return { numberOfChannels: ch, length: len, sampleRate: rate, getChannelData: () => data };
      },
      decodeAudioData: async () => ({ decoded: true, length: 16, sampleRate: 44100 }),
      createBufferSource: () => {
        const listeners = {};
        const src = {
          buffer: null, loop: false, loopStart: 0, loopEnd: 0, playbackRate: { value: 1 },
          connect: (dest) => dest,
          start(t) { this.startedAt = t; },
          stop(t) { this.stoppedAt = t; listeners.ended?.(); },
          addEventListener(ev, fn) { listeners[ev] = fn; },
        };
        created.sources.push(src);
        return src;
      },
      createOscillator: () => {
        const listeners = {};
        const osc = {
          type: '', frequency: { value: 0 },
          connect: (dest) => dest,
          start(t) { this.startedAt = t; },
          stop(t) { this.stoppedAt = t; listeners.ended?.(); },
          addEventListener(ev, fn) { listeners[ev] = fn; },
        };
        created.oscs.push(osc);
        return osc;
      },
      destination: { kind: 'dest' },
    },
  };
}

test('PianoSoundEngine routes audio outputs, decodes sampled zones, plays/schedules/releases voices, and falls back to synth', async (t) => {
  const prevWin = globalThis.window;
  const prevDoc = globalThis.document;
  const prevNav = globalThis.navigator;
  const prevCustomEvent = globalThis.CustomEvent;
  const prevWorkletNode = globalThis.AudioWorkletNode;
  const events = [];
  const fakeAudio = makeFakeAudioContext();
  globalThis.AudioWorkletNode = class AudioWorkletNode {
    constructor() { this.port = { onmessage: null, postMessage() {} }; }
    connect(dest) { return dest; }
  };
  globalThis.CustomEvent = class CustomEvent { constructor(type, init = {}) { this.type = type; this.detail = init.detail; } };
  globalThis.window = {
    AudioContext: function () { return fakeAudio.ctx; },
    dispatchEvent: (ev) => events.push(ev),
    _tone_0000_GeneralUserGS_sf2_file: {
      zones: [
        { keyRangeLow: 48, keyRangeHigh: 72, originalPitch: 6000, sampleRate: 44100, loopStart: 4, loopEnd: 12, sample: Buffer.from(new Int16Array([0, 10000, -10000, 5000]).buffer).toString('base64') },
        { keyRangeLow: 73, keyRangeHigh: 96, originalPitch: 8000, sampleRate: 44100, file: Buffer.from('FAKEAUDIO').toString('base64') },
      ],
    },
    _tone_0010_GeneralUserGS_sf2_file: { zones: [{ keyRangeLow: 0, keyRangeHigh: 127 }] },
  };
  globalThis.document = { head: { append() {} }, createElement: () => ({}) };
  Object.defineProperty(globalThis, 'navigator', {
    configurable: true,
    value: {
      mediaDevices: {
        enumerateDevices: async () => [
          { kind: 'audiooutput', deviceId: 'dev-hd', label: 'Headphones (WASAPI)' },
          { kind: 'audioinput', deviceId: 'mic-1', label: 'Mic' },
        ],
      },
    },
  });
  t.after(() => {
    globalThis.window = prevWin;
    globalThis.document = prevDoc;
    Object.defineProperty(globalThis, 'navigator', { configurable: true, value: prevNav });
    globalThis.CustomEvent = prevCustomEvent;
    globalThis.AudioWorkletNode = prevWorkletNode;
  });

  const mod = await import('../tools/Piano-Auto-Player/web/piano_sound.js');
  assert.ok(mod.pianoSoundCatalog().length >= 7);
  assert.equal(mod.setPianoMasterVolume(150), 100);
  assert.equal(mod.setPianoMasterVolume(40), 40);
  assert.equal(mod.pianoMasterVolume(), 40);
  assert.equal(mod.setPianoMasterVolume('bad'), 100);

  // Audio output route resolution by label, unresolved fallback, and sinkId application.
  const matched = await mod.setPianoOutputRoute({ requestedLabel: 'Headphones' });
  assert.equal(matched.applied, true);
  assert.equal(matched.sinkId, 'dev-hd');
  assert.equal(mod.pianoOutputRoute().sinkId, 'dev-hd');

  const unresolved = await mod.setPianoOutputRoute({ requestedLabel: 'Missing Speaker' });
  assert.equal(unresolved.applied, false);
  assert.equal(unresolved.unresolved, true);

  // Sound engine lifecycle: unlock, synth fallback before prepare, prepare sampled zones, play/schedule/release.
  const engine = new mod.PianoSoundEngine('acoustic_grand');
  assert.equal(engine.isSampled(), true);
  assert.match(engine.label(), /Acoustic Grand/);
  assert.ok(Object.keys(mod.PianoSoundEngine.catalog()).includes('legacy_synth'));
  await engine.unlock();
  assert.equal(fakeAudio.ctx.state, 'running');

  await engine.prepare();
  assert.equal(engine.downMidi(60, 'n60'), true);
  assert.equal(engine.downMidi(60, 'n60'), false); // duplicate active id guard
  assert.equal(fakeAudio.created.sources.at(-1).loop, true);
  assert.equal(engine.scheduleMidi(80, 'n80', 1.2, 0.25), true);
  assert.equal(fakeAudio.created.sources.length, 2);
  engine.upMidi('n60');
  assert.equal(engine.active.has('n60'), false);

  // Missing zone falls back to synthVoice; legacy_synth uses synthVoice directly.
  engine.setSound('legacy_synth');
  assert.equal(engine.isSampled(), false);
  assert.equal(await engine.prepare(), true);
  assert.equal(engine.scheduleMidi(69, 's69', 1.0, 0.15), true);
  assert.ok(fakeAudio.created.oscs.length >= 2);
  engine.allOff();
  assert.equal(engine.active.size, 0);

  // Broken zone without audio data rejects cleanly.
  engine.setSound('bright_acoustic');
  await assert.rejects(() => engine.prepare(), /did not contain audio data/);
  assert.ok(events.some((e) => e.type === 'piano:audio-route'));
});

test('WatchFusion playlist-continuity guards manual pauses, retry caps, linked navigation, and source delivery', () => {
  let fakeNow = 100_000;
  let fakePerf = 5_000;
  const notes = [];
  const timers = [];
  const sandbox = {
    globalThis: {},
    Date: { now: () => fakeNow },
    performance: { now: () => fakePerf },
    URL, Math, Number, String, Boolean, Object, Array, RegExp,
    setTimeout: (fn) => { timers.push(fn); return timers.length; },
  };
  sandbox.globalThis = sandbox;
  sandbox.watchFusionRoomSyncLog = { note: (k, d) => notes.push([k, d]) };
  const full = path.join(ROOT, 'tools/WatchFusion/public/client/playlist-continuity.js');
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(full, 'utf8'), sandbox, { filename: full });

  // 1. WatchFusionPlaylistContinuity
  const pc = sandbox.WatchFusionPlaylistContinuity;
  pc.reset();
  pc.observe({ pageUrl: 'https://yt/watch?v=1', paused: false, ended: false }, { now: fakeNow });
  fakeNow += 500;
  assert.equal(pc.onTransition({ pageUrl: 'https://yt/watch?v=1', paused: false }, { pageUrl: 'https://yt/watch?v=2' }, { eligible: true, now: fakeNow }), true);
  assert.equal(pc.diagnostics().active, true);
  // Preview echo defers non-explicit pause during transition; explicit pause wins.
  assert.equal(pc.guardPreviewEvent(2, { paused: false }, 'p1', 'src1', fakeNow), true);
  assert.equal(pc.manualPause(fakeNow + 100, false), false);
  assert.equal(pc.diagnostics().outcome, 'pause-deferred');

  // After grace period, sends up to MAX_ATTEMPTS=2, then blocks.
  let sent = 0;
  fakeNow += 1200;
  assert.equal(pc.observe({ pageUrl: 'https://yt/watch?v=2', paused: true, ended: false }, { eligible: true, connected: true, send: () => { sent += 1; return true; }, now: fakeNow }), true);
  fakeNow += 2700;
  assert.equal(pc.observe({ pageUrl: 'https://yt/watch?v=2', paused: true, ended: false }, { eligible: true, connected: true, send: () => { sent += 1; return true; }, now: fakeNow }), true);
  fakeNow += 2700;
  assert.equal(pc.observe({ pageUrl: 'https://yt/watch?v=2', paused: true, ended: false }, { eligible: true, connected: true, send: () => true, now: fakeNow }), false);
  assert.equal(sent, 2);
  assert.equal(pc.diagnostics().outcome, 'resume-blocked');

  // Playing long enough confirms resume; user pause after playing is preserved.
  pc.observe({ pageUrl: 'https://yt/watch?v=2', paused: false, ended: false }, { now: fakeNow });
  pc.onTransition({ pageUrl: 'https://yt/watch?v=2', paused: false }, { pageUrl: 'https://yt/watch?v=3' }, { eligible: true, now: fakeNow + 100 });
  pc.observe({ pageUrl: 'https://yt/watch?v=3', paused: false, ended: false }, { now: fakeNow + 200 });
  pc.observe({ pageUrl: 'https://yt/watch?v=3', paused: true, ended: false }, { now: fakeNow + 300 });
  assert.equal(pc.diagnostics().outcome, 'source-pause-preserved');
  assert.equal(pc.manualPause(fakeNow + 400, true), true);

  // 2. WatchFusionLinkedNavigation
  let notice = null;
  let currentPage = 'https://www.youtube.com/watch?v=AAAAAAAAAAA&list=PL1&index=1';
  const navLogs = [];
  const navStatuses = [];
  const delivered = [];
  const nav = sandbox.WatchFusionLinkedNavigation.create({
    getNotice: () => notice,
    setNotice: (n) => { notice = n; },
    owner: () => 'host-1',
    page: () => currentPage,
    deliver: (action, id) => { delivered.push([action, id]); return true; },
    log: (reason, detail) => navLogs.push([reason, detail]),
    status: (s) => navStatuses.push(s),
    ready: () => true,
    videoId: (u) => new URL(u).searchParams.get('v'),
  });
  assert.equal(nav.begin('invalid'), false);
  assert.equal(nav.begin('next'), true);
  assert.equal(nav.begin('prev'), true); // queued
  const firstId = delivered[0][1];
  assert.equal(nav.receive('not-a-nav-msg'), false);
  assert.equal(nav.receive(`wf-navigation-result|${firstId}|next|accepted|playlist-row|BBBBBBBBBBB|2`), true);
  nav.observe({ pageUrl: 'https://www.youtube.com/watch?v=BBBBBBBBBBB&list=PL1&index=2', sampledAt: fakeNow - 10, ended: false }, true);
  assert.equal(notice, null);
  assert.ok(navLogs.some(([r]) => r === 'navigation-confirmed'));
  while (timers.length) timers.shift()();
  assert.equal(delivered.length, 2); // queued 'prev' ran
  const secondId = delivered[1][1];
  assert.equal(nav.receive(`wf-navigation-result|${secondId}|prev|rejected|at-start||0`), true);
  assert.ok(navLogs.some(([r]) => r === 'navigation-rejected'));
  nav.begin('next');
  nav.cancel();
  assert.equal(notice, null);

  // 3. WatchFusionSourceDelivery
  const sd = sandbox.WatchFusionSourceDelivery;
  sd.reset();
  assert.equal(sd.admit({ deliverySeq: 0 }, fakeNow, 's1', null), true);
  assert.equal(sd.admit({ deliverySeq: 1, sampledAt: fakeNow - 50, publisherSentAt: fakeNow - 100, relayReceivedAt: fakeNow - 20, relayLagMs: 10 }, fakeNow, 's1', null), false); // sent < sample
  const norm = { sampledAt: fakeNow, sampleClock: 'local' };
  assert.equal(sd.admit({ deliverySeq: 2, sampledAt: fakeNow - 40, publisherSentAt: fakeNow - 30, relayReceivedAt: fakeNow - 20, relayLagMs: 10 }, fakeNow, 's1', norm), true);
  assert.equal(sd.admit({ deliverySeq: 3, sampledAt: fakeNow - 40, publisherSentAt: fakeNow - 30, relayReceivedAt: fakeNow - 20, relayLagMs: 10 }, fakeNow + 5, 's1', null), false); // non-monotonic sample

  const baseSample = { pageUrl: 'https://yt/1', paused: false, ended: false, buffering: false, rate: 1, volume: 80, sampledAt: fakeNow };
  assert.equal(sd.holdSteady(baseSample, { ...baseSample, sampledAt: fakeNow + 10 }, fakeNow, 1200, false), true);
  assert.equal(sd.holdSteady(baseSample, { ...baseSample, sampledAt: fakeNow + 20 }, fakeNow + 200, 100, false), false);

  const sdLogs = [];
  sd.observe({
    sampledAt: 1000, publisherReceivedAt: 1010, publisherSentAt: 1020, relayReceivedAt: 1030,
    probeRefreshes: 1, probeRefreshSkipped: 0, muteAudits: 0, publisherSkipped: 0, publisherRejected: 0,
    publisherAckRttMs: 100, publisherBufferBytes: 0, relayLagMs: 10, relayLoopDelayMs: 5,
    relayLoopSequence: 1, relayLoopKind: 'timer', relayLoopCallbackMs: 10, relayLoopProcessCpuMs: 5,
    relayNetworkProbeSequence: 1, relayNetworkProbeMs: 10, relayNetworkProbeAgeMs: 5,
    relaySyncNetworkProbeSequence: 1, relaySyncNetworkProbeMs: 10, relaySyncNetworkProbeAgeMs: 5,
  }, 1000, 'roomA', (r, d) => sdLogs.push([r, d]));
  sd.observe({
    sampledAt: 3500, publisherReceivedAt: 3510, publisherSentAt: 3550, relayReceivedAt: 3600,
    probeRefreshes: 2, probeRefreshSkipped: 1, muteAudits: 1, publisherSkipped: 1, publisherRejected: 1,
    publisherAckRttMs: 950, publisherBufferBytes: 8192, relayLagMs: 400, relayLoopDelayMs: 150,
    relayLoopSequence: 2, relayLoopKind: 'http', relayLoopCallbackMs: 120, relayLoopProcessCpuMs: 30,
    relayNetworkProbeSequence: 2, relayNetworkProbeMs: 150, relayNetworkProbeAgeMs: 20,
    relaySyncNetworkProbeSequence: 2, relaySyncNetworkProbeMs: 140, relaySyncNetworkProbeAgeMs: 15,
  }, 3500, 'roomA', (r, d) => sdLogs.push([r, d]));
  const reasons = new Set(sdLogs.map(([r]) => r));
  for (const expected of ['source-probe-refresh', 'source-receipt-rtt', 'source-relay-lag', 'source-loop-callback-witness', 'source-server-network-probe', 'source-gap-worker-hold']) {
    assert.ok(reasons.has(expected), `missing ${expected}`);
  }
});
