'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function loadSyncModule() {
    let nowMs = 10000;
    let intervalFn = null;
    const timeouts = [];
    const visListeners = [];
    const notes = [];
    let currentRate = 1;
    let playerTime = 50;
    let targetTime = 50.22;
    let availableRates = [0.75, 1, 1.15, 1.25, 1.5];
    let setRateThrow = false;
    let acceptRate = true;
    let viewerCorrecting = false;
    let playoutStatus = { authorityBuffering: false, source: 'live', reference: 'linked-source', uncertaintyMs: 25 };

    const ytPlayer = {
        getPlaybackRate: () => currentRate,
        setPlaybackRate: (r) => {
            if (setRateThrow) throw new Error('rate fail');
            if (acceptRate) currentRate = r;
        },
        getPlayerState: () => 1,
        getVideoData: () => ({ video_id: 'vid-1' }),
        getCurrentTime: () => playerTime,
        getDuration: () => 300,
        getAvailablePlaybackRates: () => availableRates
    };
    const state = {
        source: { videoId: 'vid-1' },
        playback: { paused: false, ended: false, rate: 1 },
        presentationEpoch: 1,
        playoutSegment: 1
    };
    const doc = {
        hidden: false,
        addEventListener: (ev, fn) => { if (ev === 'visibilitychange') visListeners.push(fn); }
    };
    const win = {
        watchFusionPlayout: { status: () => playoutStatus },
        watchFusionYouTubeTarget: () => targetTime,
        WatchFusionPrecisionPolicy: { trustedHostReference: () => ({ precisionMs: 30 }) },
        watchFusionPresentation: { peerCandidate: () => ({ offsetMs: 10 }) },
        watchFusionViewerArbiter: { owns: () => false, correcting: () => viewerCorrecting },
        watchFusionRoomSyncLog: { note: (k, d) => notes.push([k, d]) }
    };

    const sandbox = {
        globalThis: null,
        window: win,
        document: doc,
        performance: { now: () => nowMs },
        Date: { now: () => 1700000000000 + nowMs },
        setInterval: (fn) => { intervalFn = fn; return 1; },
        setTimeout: (fn, ms) => { const t = { fn, at: nowMs + ms, cleared: false }; timeouts.push(t); return t; },
        clearTimeout: (t) => { if (t) t.cleared = true; },
        roomId: 'room-1',
        isHost: () => true,
        ytPlayerReady: true,
        playerInitializing: false,
        primingPlayer: false,
        applyingRemote: false,
        estimatedServerNow: () => nowMs,
        ytPlayer,
        state,
        Math, Number, Array, Object
    };
    sandbox.globalThis = sandbox;
    const ctx = vm.createContext(sandbox);
    const abs = path.join(ROOT, 'tools/WatchFusion/public/client/linked-playback-sync.js');
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });

    return {
        sync: sandbox.WatchFusionLinkedPlaybackSync,
        zero: win.watchFusionHostZeroCenter,
        rescue: win.WatchFusionDecoderRescue,
        recovery: win.WatchFusionHostPeerRecovery,
        notes, doc, state, visListeners,
        tick: () => intervalFn(),
        flushTimers: () => { for (const t of timeouts.splice(0)) { if (!t.cleared) t.fn(); } },
        setNow: (v) => { nowMs = v; },
        advance: (dt) => { nowMs += dt; playerTime += dt / 1000; targetTime += dt / 1000; },
        setPlayer: (p, t) => { playerTime = p; targetTime = t; },
        setRateMode: (cfg) => {
            if ('currentRate' in cfg) currentRate = cfg.currentRate;
            if ('availableRates' in cfg) availableRates = cfg.availableRates;
            if ('acceptRate' in cfg) acceptRate = cfg.acceptRate;
            if ('setRateThrow' in cfg) setRateThrow = cfg.setRateThrow;
            if ('viewerCorrecting' in cfg) viewerCorrecting = cfg.viewerCorrecting;
            if ('playoutStatus' in cfg) playoutStatus = cfg.playoutStatus;
        },
        getRate: () => currentRate
    };
}

test('linked-playback-sync: relaySample, drift/convergence, plans, mirrorPlan, and autoRoomGovernor', () => {
    const env = loadSyncModule();
    const { sync } = env;

    // relaySample: server-qualified vs relay-bounded vs invalid ages.
    const qual = sync.relaySample(
        { sampledAt: 1000, publisherSentAt: 1020, relayReceivedAt: 2050, serverSampledAt: 2010, uncertaintyMs: 20 },
        5000, 2100, 20
    );
    assert.equal(qual.sampleClock, 'server-qualified');
    assert.equal(qual.sampledAt, 5000 - 90);
    const bounded = sync.relaySample({ sampledAt: 4900, publisherSentAt: 4920, relayReceivedAt: 2000 }, 5000, 2030, null);
    assert.equal(bounded.sampleClock, 'relay-bounded');
    assert.equal(sync.relaySample({ sampledAt: 1000, publisherSentAt: 500 }, 5000, 2000), null);
    assert.equal(sync.relaySample({ sampledAt: 1000, publisherSentAt: 1020, relayReceivedAt: 3000 }, 5000, 2000), null);

    // Media convergence enters correction once stable & resets cleanly.
    const conv = sync.createMediaConvergence();
    assert.equal(conv.rate(1, 0.2, 1000), 1);
    conv.rate(1, 0.21, 1300);
    const adjusted = conv.rate(1, 0.22, 1700);
    assert.ok(adjusted > 1);
    conv.reset();

    // youtubePlan, mediaPlan, positionJumped, transportTiming.
    const yp = sync.youtubePlan({ currentTime: 10, sampledAt: 1000, paused: false, rate: 1 }, 2, 5, { now: 1500 });
    assert.equal(yp.seek, true);
    assert.equal(yp.play, true);
    const mp = sync.mediaPlan({ currentTime: 10, paused: true }, 9, { now: 1000 });
    assert.equal(mp.seek, true);
    assert.equal(sync.positionJumped(15, { position: 10, at: 1000, playing: true, rate: 1 }, 1200), true);
    assert.equal(sync.positionJumped(10.2, { position: 10, at: 1000, playing: true, rate: 1 }, 1200), false);
    const tt = sync.transportTiming({ sampledAt: 100, publisherReceivedAt: 110, publisherSentAt: 120, relayReceivedAt: 140, relaySentAt: 150, viewerReceivedAt: 170 }, 180);
    assert.equal(tt.sourceToViewerMs, 70);

    // mirrorPlan: initial -> steady -> volumeOnly -> drift -> stale.
    const m1 = sync.mirrorPlan({ currentTime: 10, sampledAt: 1000, paused: false, rate: 1, volume: 0.8 }, null, { now: 1000 });
    assert.equal(m1.reason, 'initial');
    const m2 = sync.mirrorPlan({ currentTime: 10.5, sampledAt: 1500, paused: false, rate: 1, volume: 0.8 }, m1.anchor, { now: 1500 });
    assert.equal(m2.publish, false);
    const mVol = sync.mirrorPlan({ currentTime: 11.0, sampledAt: 2000, paused: false, rate: 1, volume: 0.4 }, m1.anchor, { now: 2000 });
    assert.equal(mVol.volumeOnly, true);
    const mStale = sync.mirrorPlan({ currentTime: 11, sampledAt: 100, paused: false }, m1.anchor, { now: 5000 });
    assert.equal(mStale.reason, 'stale');

    // AutoRoomGovernor: seek -> buffering -> progress -> one-retry -> retry-budget-used -> aligned.
    const gov = sync.createAutoRoomGovernor();
    gov.reset('seg-1');
    assert.equal(gov.observe({ nowMs: 1000, current: 10, drift: 0.5, playing: true, buffering: false, stable: true }).retry, false);
    gov.onSeek(1000);
    assert.equal(gov.observe({ nowMs: 2000, current: 10, drift: 0.5, playing: false, buffering: true, stable: true }).reason, 'buffering-or-not-playing');
    for (let i = 0; i < 6; i += 1) {
        gov.observe({ nowMs: 3000 + i * 1000, current: 10 + i, drift: 0.6, playing: true, buffering: false, stable: true });
    }
    const ret = gov.observe({ nowMs: 11000, current: 16, drift: 0.6, playing: true, buffering: false, stable: true });
    assert.equal(ret.retry, true);
    gov.onSeek(11000);
    for (let i = 0; i < 3; i += 1) {
        gov.observe({ nowMs: 12000 + i * 500, current: 16 + i * 0.5, drift: 0.02, playing: true, buffering: false, stable: true });
    }
    assert.equal(gov.snapshot().reason, 'aligned');
});

test('linked-playback-sync: host zero-center servo, decoder rescue, and host peer recovery FSM', () => {
    const env = loadSyncModule();
    const { zero, rescue, recovery, doc, state, visListeners } = env;

    // Zero-center servo collects 5 stable samples over >=1000ms and launches a bounded rate pulse.
    env.setPlayer(50, 50.25);
    for (let i = 0; i < 6; i += 1) {
        env.tick();
        env.advance(250);
    }
    assert.equal(zero.diagnostics().outcome, 'host-zero-centering');
    assert.equal(zero.isApplying(), true);
    assert.equal(env.getRate(), 1.15);
    env.flushTimers();
    assert.equal(env.getRate(), 1);
    assert.equal(zero.diagnostics().outcome, 'pulse-finished');

    // Rate-not-effective check on next eligible window + visibilitychange reset.
    env.advance(6000);
    for (let i = 0; i < 6; i += 1) {
        env.tick();
        env.advance(250);
    }
    assert.equal(zero.diagnostics().outcome, 'rate-not-effective');
    doc.hidden = true;
    visListeners[0]();
    assert.equal(zero.diagnostics().outcome, 'page-hidden');
    doc.hidden = false;

    // Decoder rescue waits 6s of stable exhaustion, reloads once, then blocks repeats.
    let reloaded = 0;
    const baseRescue = { scope: 's1', exhausted: true, playing: true, buffering: false, trusted: true, sourceBuffering: false, drift: 4, reload: () => { reloaded += 1; } };
    assert.equal(rescue.consider({ ...baseRescue, nowMs: 1000 }), false);
    assert.equal(rescue.consider({ ...baseRescue, nowMs: 5000 }), false);
    assert.equal(rescue.consider({ ...baseRescue, nowMs: 7500 }), true);
    assert.equal(reloaded, 1);
    assert.equal(rescue.consider({ ...baseRescue, nowMs: 15000 }), false);
    assert.equal(rescue.diagnostics().outcome, 'one-decoder-reload');

    // HostPeerRecovery FSM: gates -> corroborate 7 samples -> actuating -> verifying -> settled -> drift-returned -> exhausted.
    assert.equal(recovery.consider({ scope: 'r1', active: false, nowMs: 1000 }), false);
    assert.equal(recovery.consider({ scope: 'r1', active: true, trusted: false, nowMs: 4000 }), false);
    let triggered = false;
    for (let i = 0; i < 8; i += 1) {
        const at = 10000 + i * 1100;
        if (recovery.consider({
            scope: 'r1', active: true, trusted: true, nowMs: at, hostOffsetMs: 300, reference: 'room-clock',
            peer: { offsetMs: 10, ageMs: 100, spreadMs: 20, count: 2, reference: 'room-clock', sampledAt: at, member: 'p1' }
        })) {
            triggered = true;
            break;
        }
    }
    assert.equal(triggered, true);
    assert.equal(recovery.suppressEcho(), true);
    recovery.accept(true);
    // Enter verifying -> dwell 3500ms close -> settled.
    const peerOk = { offsetMs: 10, ageMs: 100, spreadMs: 20, count: 2, reference: 'room-clock', sampledAt: 30000, member: 'p1' };
    recovery.consider({ scope: 'r1', active: true, trusted: true, nowMs: 20000, hostOffsetMs: 30, reference: 'room-clock', peer: peerOk });
    recovery.consider({ scope: 'r1', active: true, trusted: true, nowMs: 21000, hostOffsetMs: 25, reference: 'room-clock', peer: peerOk });
    recovery.consider({ scope: 'r1', active: true, trusted: true, nowMs: 25000, hostOffsetMs: 20, reference: 'room-clock', peer: peerOk });
    assert.equal(recovery.diagnostics().stage, 'settled');
    // Drift returns after budget used -> exhausted.
    recovery.consider({ scope: 'r1', active: true, trusted: true, nowMs: 26000, hostOffsetMs: 320, reference: 'room-clock', peer: peerOk });
    assert.equal(recovery.diagnostics().stage, 'exhausted');

    // Second scope tests accept(false) -> exhausted & viewer arbiter echo suppression.
    env.setRateMode({ viewerCorrecting: true });
    assert.equal(recovery.suppressEcho(), true);
    state.playback.paused = true;
    env.tick();
    assert.equal(zero.diagnostics().outcome, 'awaiting-trusted-reference');
});
