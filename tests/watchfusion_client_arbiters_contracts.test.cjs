const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const WF_CLIENT = 'tools/WatchFusion/public/client';

function loadFile(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

test('WatchFusion tv-decoder-rescue handles transport pause/resume, recovery journal, linked acquisition, and transitions', () => {
    const ss = new Map();
    const notes = [];
    const timers = [];
    let nowWall = 100000;
    let perfNow = 1000;
    let ensured = null;
    const ytPlayer = {
        getVideoData: () => ({ video_id: 'dQw4w9WgXcQ' }),
        getPlayerState: () => 1,
        getCurrentTime: () => 12.5,
        playVideo() {},
        pauseVideo() {},
        seekTo() {},
        destroy() {},
    };
    const windowObj = {
        parseYoutubeInput: (u) => String(u || '').match(/v=([A-Za-z0-9_-]{11})/)?.[1] || '',
        watchFusionRoomSyncLog: { note: (k, d) => notes.push({ k, d }) },
        watchFusionLinkedTab: {
            active: () => true,
            metadata: () => ({ pageUrl: 'https://www.youtube.com/watch?v=dQw4w9WgXcQ', currentTime: 12.5, sampledAt: nowWall - 50, paused: false, rate: 1 }),
            soloEvidence: () => ({ scope: 's1', connected: true, matches: true }),
            suppressPlaybackEcho() {},
        },
        WatchFusionLinkedPlaybackSync: { projectedPosition: (m) => m.currentTime },
    };
    const ctx = vm.createContext({
        window: windowObj,
        globalThis: {},
        document: { hidden: false },
        sessionStorage: {
            getItem: (k) => (ss.has(k) ? ss.get(k) : null),
            setItem: (k, v) => ss.set(k, String(v)),
        },
        performance: { now: () => perfNow },
        Date: { now: () => nowWall },
        setTimeout: (fn) => { timers.push(fn); return timers.length; },
        clearTimeout: () => {},
        roomId: 'ROOM1',
        state: { source: { videoId: 'dQw4w9WgXcQ' }, presentationEpoch: 1, playoutSegment: 1 },
        isHost: () => true,
        followsRoomPlayback: () => false,
        pendingVideoId: 'dQw4w9WgXcQ',
        ytPlayer,
        ytPlayerReady: true,
        playerPrimed: true,
        playerInitializing: false,
        ensurePlayer: (id, start) => { ensured = { id, start }; },
        setStatus() {},
    });
    ctx.globalThis = ctx;
    loadFile(ctx, `${WF_CLIENT}/tv-decoder-rescue.js`);

    // WatchFusionDecoderRescue transport pause/resume & diagnostics
    const dr = ctx.window.WatchFusionDecoderRescue;
    assert.match(dr.version, /^adaptive-room-/);
    assert.equal(dr.observeTransport({ scope: 'ROOM1:dQw4w9WgXcQ:1:1', nowMs: 1000, paused: true }), false);
    const checkpoint = JSON.parse(ss.get('wf.decoder-recovery.v1'));
    assert.equal(checkpoint.scope, 'ROOM1:dQw4w9WgXcQ:1');
    assert.equal(checkpoint.at, nowWall);
    assert.equal(checkpoint.steps, 0);
    assert.equal(checkpoint.spent, false);
    assert.equal(dr.diagnostics().pauseObserved, true);
    assert.equal(dr.observeTransport({ scope: 'ROOM1:dQw4w9WgXcQ:1:1', nowMs: 25000, paused: false }), false);
    assert.equal(dr.isSettling('ROOM1:dQw4w9WgXcQ:1:1', 26000), false);
    assert.equal(dr.settling({ scope: 'ROOM1:dQw4w9WgXcQ:1:1', nowMs: 26000, ready: true, playing: true, position: 10 }), false);
    assert.equal(dr.motionVerified('ROOM1:dQw4w9WgXcQ:1:1', 26000), false);
    assert.deepEqual([...dr.recoveryEvents('ROOM1')], []);
    dr.acknowledgeRecovery('ROOM1', ['id-1']);

    let reloads = 0;
    const scope = 'ROOM1:dQw4w9WgXcQ:1:1';
    assert.equal(dr.consider({ scope, nowMs: 27000, trusted: true, playing: true, exhausted: true,
        qualifiedStall: true, stalledMs: 30000, position: 12.5, drift: 4, reload() { reloads++; } }), true);
    assert.equal(reloads, 1);
    const newPage = vm.createContext({ window: {}, document: { hidden: false }, sessionStorage: ctx.sessionStorage,
        performance: { now: () => 500 }, Date: { now: () => nowWall + 500 } });
    loadFile(newPage, `${WF_CLIENT}/tv-decoder-rescue.js`);
    const resumed = newPage.window.WatchFusionDecoderRescue;
    resumed.observeTransport({ scope, nowMs: 500, paused: false });
    assert.equal(resumed.diagnostics().steps, 1);
    assert.equal(resumed.diagnostics().outcome, 'recovery-budget-restored');
    resumed.observeTransport({ scope: 'OTHER:dQw4w9WgXcQ:1:1', nowMs: 800, paused: false });
    assert.equal(resumed.diagnostics().steps, 0);

    // rebuildPlayer clears old player & calls ensurePlayer
    dr.rebuildPlayer('dQw4w9WgXcQ', 42);
    assert.deepEqual(ensured, { id: 'dQw4w9WgXcQ', start: 42 });

    // WatchFusionLinkedAcquisition connection status, observe, holding, terminal, reset
    const acq = ctx.window.WatchFusionLinkedAcquisition;
    acq.connection(false, 0, false);
    acq.connection(true, 100, true);
    assert.equal(acq.holding(), true);
    assert.equal(acq.observe({ pageUrl: 'https://www.youtube.com/watch?v=dQw4w9WgXcQ', currentTime: 12.5, sampledAt: nowWall - 50, paused: false, rate: 1 }), true);
    acq.terminal('autoplay-blocked');
    acq.reset();

    // WatchFusionLinkedTransition accepts coherent new-track transition and coalesces mirror timers
    const tr = ctx.window.WatchFusionLinkedTransition;
    const prev = { pageUrl: 'https://www.youtube.com/watch?v=aaaaaaaaaaa', title: 'Old', currentTime: 10, sampledAt: 1000, paused: false, rate: 1 };
    const next1 = { pageUrl: 'https://www.youtube.com/watch?v=bbbbbbbbbbb', title: 'New', currentTime: 1.0, sampledAt: 1200, paused: false, rate: 1 };
    const next2 = { pageUrl: 'https://www.youtube.com/watch?v=bbbbbbbbbbb', title: 'New', currentTime: 1.4, sampledAt: 1600, paused: false, rate: 1 };
    assert.equal(tr.accept(prev, next1, 1200, 1250), false); // first sample arms candidate
    assert.equal(tr.accept(prev, next2, 1600, 1650), true); // coherent progression >= 350ms accepted
    assert.equal(tr.queueMirror(() => {}), false);
    assert.equal(tr.queueMirror(() => {}), true); // coalesced second call
    tr.reset();
});

test('WatchFusion viewer-sync-arbiter tracks drift samples, executes rejoin/rate/stall kicks, and persists model', () => {
    const storeMap = new Map();
    const timers = [];
    const applied = [];
    const ctx = vm.createContext({
        globalThis: {},
        setTimeout: (fn, ms) => { timers.push({ fn, ms }); return timers.length; },
        clearTimeout: () => {},
        WatchFusionTimelineMath: {
            observePosition: (nowMs, value, held) => ({ value, since: held.value === value ? held.since : nowMs }),
            projectedPosition: (_nowMs, value) => value,
            chooseRate: (_io, err) => (err > 0 ? 1.05 : 0.95),
        },
    });
    ctx.globalThis = ctx;
    loadFile(ctx, `${WF_CLIENT}/viewer-sync-arbiter.js`);

    const arb = ctx.WatchFusionViewerSyncArbiter.createViewerSyncArbiter({
        store: { get: (k) => storeMap.get(k) || null, set: (k, v) => storeMap.set(k, v) },
        timers: { setTimeout: (fn, ms) => { timers.push({ fn, ms }); return timers.length; }, clearTimeout: () => {} },
    });

    let curPos = 10;
    let curRate = 1;
    let paused = false;
    const io = {
        baseRate: 1,
        follower: true,
        hostLinked: false,
        valid: () => true,
        state: () => (paused ? 2 : 1),
        now: () => 5000,
        current: () => curPos,
        target: () => 10.5,
        rate: (r) => { curRate = r; applied.push(['rate', r]); },
        pause: () => { paused = true; applied.push(['pause']); },
        play: () => { paused = false; applied.push(['play']); },
        seek: (s) => { curPos = s; applied.push(['seek', s]); },
        referenceTrusted: () => true,
        linkedSourceActive: () => true,
    };

    arb.reset('ROOM1:vid1:1:1', 'init', io);
    assert.equal(arb.owns(), false);
    assert.equal(arb.snapshot().reason, 'init');

    // Manual rejoin with 0.5s drift chooses fine rate burst.
    assert.equal(arb.rejoinNow(1000, io, 'manual'), true);
    assert.equal(arb.owns(), true);
    assert.equal(curRate, 1.05);
    arb.intent('seek', io);
    assert.equal(arb.owns(), false);
    assert.equal(curRate, 1);

    // Already aligned returns false without acting.
    curPos = 10.49;
    assert.equal(arb.rejoinNow(2000, io, 'manual'), false);
    assert.equal(arb.snapshot().reason, 'already-aligned');

    // Transport hop <= 2.5s defers to observe.
    curPos = 9.0;
    assert.equal(arb.rejoinNow(2500, io, 'transport'), false);
    assert.equal(arb.snapshot().reason, 'transport-hop-observe');

    // Stall recovery issues kick (pause) after STALL_MS dwell.
    assert.equal(arb.recoverStall(9000, io, 7000), true);
    assert.equal(arb.snapshot().stallSteps, 1);
    assert.equal(arb.snapshot().reason, 'stall-kick');
    arb.reset('ROOM1:vid1:1:2', 'done', io);
});

test('WatchFusion zero-converge enforces blocked guards, visibility/display transitions, and exposes diagnostics', () => {
    const docListeners = {};
    const intervals = [];
    const notes = [];
    let perfNow = 5000;
    const doc = {
        hidden: false,
        fullscreenElement: null,
        addEventListener: (t, fn) => { docListeners[t] = fn; },
    };
    const windowObj = {
        watchFusionRoomSyncLog: { note: (k, d) => notes.push({ k, d }) },
        watchFusionPlayout: {
            status: () => ({ reference: 'linked-tab', source: 'live', uncertaintyMs: 15, anchorPositionMs: 10000, anchorAt: 5000, rate: 1, phaseMs: 0, sourcePhaseMs: 0 }),
            sourceBuffering: () => false,
            hasSourceReference: () => true,
        },
        watchFusionYouTubeTarget: () => 10.0,
        watchFusionViewerArbiter: { owns: () => false, snapshot: () => ({ timelineObservedAtMs: perfNow - 50, timelineErrorMs: 0 }) },
    };
    const ctx = vm.createContext({
        window: windowObj,
        document: doc,
        performance: { now: () => perfNow },
        setInterval: (fn) => { intervals.push(fn); return intervals.length; },
        setTimeout: () => 1,
        clearTimeout: () => {},
        roomId: 'ROOM1',
        state: {
            linkedSourceActive: true,
            source: { videoId: 'dQw4w9WgXcQ' },
            presentationEpoch: 1,
            playoutSegment: 1,
            playback: { paused: false, ended: false, rate: 1 },
        },
        isHost: () => true,
        estimatedServerNow: () => 5000,
        ytPlayer: {
            getPlayerState: () => 1,
            getVideoData: () => ({ video_id: 'dQw4w9WgXcQ' }),
            getCurrentTime: () => 10.0,
            getDuration: () => 120,
            getPlaybackRate: () => 1,
            getAvailablePlaybackRates: () => [0.5, 0.75, 1, 1.25, 1.5],
            setPlaybackRate() {},
        },
        ytPlayerReady: true,
        playerInitializing: false,
        primingPlayer: false,
    });
    loadFile(ctx, `${WF_CLIENT}/zero-converge.js`);

    const zc = ctx.window.WatchFusionZeroConverge;
    assert.match(zc.version, /^adaptive-actuator-/);
    assert.equal(zc.isApplying(), false);
    intervals[0]();
    assert.ok(zc.diagnostics().reason);

    // Visibility hide releases actuator and marks page-hidden; resume enters foreground-requalifying.
    doc.hidden = true;
    docListeners.visibilitychange();
    assert.equal(zc.diagnostics().reason, 'page-hidden');
    zc.sourceWake();
    doc.hidden = false;
    docListeners.visibilitychange();
    assert.equal(zc.diagnostics().reason, 'foreground-requalifying');

    // Fullscreen change triggers display-transition quiet period.
    doc.fullscreenElement = {};
    docListeners.fullscreenchange({ type: 'fullscreenchange' });
    assert.equal(zc.diagnostics().reason, 'display-requalifying');
    assert.ok(notes.some((n) => n.k === 'runtime-resume'));
});
