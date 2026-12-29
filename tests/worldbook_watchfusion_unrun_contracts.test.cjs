'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function loadScript(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

test('World-Book narration runtime loads passages, routes cached/streamed Gemini and browser fallback, seeks, pauses, and regenerates', async () => {
    const events = [];
    const winListeners = Object.create(null);
    const cacheMap = new Map();
    let audioState = 'running';
    let nativeAvail = false;
    let browserUtterance = false;
    let synthShouldFail = false;
    let marked = [];
    let currentClips = [];
    const externalCalls = [];
    const browserCalls = [];
    const stopCalls = [];

    const win = {
        speechSynthesis: {},
        SpeechSynthesisUtterance: function Utterance(t) { this.text = t; },
        EveWorldBookNarrationClips: {
            defaults: { enabled: true, engine: 'gemini', volume: 0.9, routeToAudioflix: false, preferNativeOutput: true },
            load: (src) => {
                const texts = String(src?.text || '').split('|').map((s) => s.trim()).filter(Boolean);
                currentClips = texts.map((text, i) => ({ text, hash: `h${i}`, dirty: false, engine: 'gemini' }));
                return currentClips;
            },
            preview: (text) => [{ text, hash: 'p0', dirty: true, engine: 'browser' }],
            reload: () => currentClips,
            source: () => ({ id: 'doc-1', title: 'Atlas', locator: 'Ch 1', kind: 'doc', revision: 'rev-1' }),
            state: () => currentClips,
            get: (i) => currentClips[i],
            config: (i, base) => ({ ...base, engine: currentClips[i]?.engine || base.engine }),
            markRendered: (i, cfg) => marked.push({ i, engine: cfg.engine }),
            choose: (i, patch) => { if (currentClips[i]) Object.assign(currentClips[i], patch); },
            syncDefaults() {},
            setProvider() {},
        },
        EveWorldBookNarrationCache: {
            hash: (s) => `hash:${s.length}`,
            get: async (_s, p) => cacheMap.get(p) || null,
            put: async (_s, p, _i, _n, _c, res) => { const r = { pcm: new Uint8Array(4800), sampleRate: 24000, durationSec: res.durationSec || 1 }; cacheMap.set(p, r); return r; },
            remove: async (_s, p) => { cacheMap.delete(p); },
        },
        EveWorldBookNarrationAudio: {
            prime: async () => ({ ok: audioState === 'running', state: audioState }),
            getState: () => audioState,
            playRecord: async (_rec, opts) => { opts.onProgress?.(0.5); },
            beginStream: (opts) => ({ start: () => opts.onStart?.(), progress: () => opts.onProgress?.({ started: true, scheduledSeconds: 2, timing: { ratio: 0.6 } }) }),
            timing: () => ({ ratio: 0.6 }),
            waitForIdle: async (cb) => { cb?.(0.9); },
            pause: async () => {},
            resume: async () => ({ ok: audioState === 'running' }),
            setVolume() {},
            close: async () => {},
        },
        EveWorldBookNarrationGemini: {
            synthesize: async (_passage, _cfg, opts) => {
                if (synthShouldFail) throw new Error('gemini offline');
                opts.stream?.start?.();
                opts.stream?.progress?.();
                return { durationSec: 2, streamed: true, duplicateChunks: 1 };
            },
            close() {},
        },
        EveWorldBookNarrationNative: {
            available: async () => nativeAvail,
            stop: async () => {},
        },
        EveWorldBookNarrationOutputs: {
            browser: async (text, opts) => {
                browserCalls.push(text);
                opts.onStart?.();
                opts.onProgress?.(0.75);
                return true;
            },
            audioflix: async (_rec, opts) => { externalCalls.push('audioflix'); opts.onProgress?.(0.5); return true; },
            nativeDefault: async (_rec, opts) => { externalCalls.push('nativeDefault'); opts.onProgress?.(0.5); return true; },
            stopAll: async (reason) => { stopCalls.push(reason); },
            pauseBrowser() {},
            resumeBrowser() {},
            hasBrowserUtterance: () => browserUtterance,
        },
        dispatchEvent: (ev) => events.push(ev),
        addEventListener: (t, fn) => { (winListeners[t] = winListeners[t] || []).push(fn); },
    };
    const ctx = vm.createContext({
        window: win,
        CustomEvent: function FakeCE(type, init) { this.type = type; this.detail = init?.detail; },
        localStorage: { getItem: () => '{}' },
        console: { log() {}, warn() {}, error() {} },
    });

    loadScript(ctx, 'js/modules/features/world-book/world-book.narration.runtime.js');
    const rt = win.EveWorldBookNarrationRuntime;
    assert.equal(rt.ready, true);
    assert.throws(() => rt.load({ text: '' }), /does not contain speakable text/);
    assert.throws(() => rt.play(), /Choose something to read first/);

    // 1. Load 2 passages and play streamed Gemini path to completion
    const loaded = rt.load({ text: 'First passage | Second passage' });
    assert.equal(loaded.status, 'ready');
    assert.equal(loaded.passageCount, 2);
    assert.equal(rt.ownsSource(), true);
    rt.command('play');
    await new Promise((r) => setTimeout(r, 15));
    assert.equal(rt.getState().status, 'complete');
    assert.equal(marked.length, 2);

    // 2. Cached playback routed to nativeDefault + pause/resume
    nativeAvail = true;
    rt.command('seek-progress', { value: 250, autoplay: false });
    assert.equal(rt.getState().index, 0);
    rt.command('play');
    await new Promise((r) => setTimeout(r, 15));
    assert.ok(externalCalls.includes('nativeDefault'));

    // 3. Gemini failure falls back to browser speech; blocked audio reports blocked
    nativeAvail = false;
    synthShouldFail = true;
    cacheMap.clear();
    await rt.regenerateClip(0);
    assert.ok(browserCalls.includes('First passage'));

    synthShouldFail = false;
    audioState = 'suspended';
    await rt.regenerateClip(1);
    assert.equal(rt.getState().status, 'blocked');

    // 4. Commands: set-clip-engine, set-clip-voice, seek to end, preview/reload, stop, beforeunload
    audioState = 'running';
    rt.command('set-clip-engine', { index: 0, engine: 'browser' });
    rt.command('set-clip-voice', { index: 0, voice: 'VoiceA' });
    rt.command('seek-progress', { value: 1000, autoplay: false });
    assert.equal(rt.getState().status, 'complete');
    rt.previewSource('Preview text');
    assert.equal(rt.getState().passageCount, 1);
    rt.command('reload-source');
    rt.command('stop');
    winListeners['eve:world-book-narration-settings']?.[0]?.({ detail: { volume: 0.5 } });
    winListeners.beforeunload?.[0]?.();
    assert.ok(stopCalls.length > 0);
});

test('WatchFusion presentation-sync builds timing reports, exchanges telemetry, applies/clears proposals, and handles device changes', async () => {
    const nodes = Object.create(null);
    const makeControl = (id) => {
        const listeners = Object.create(null);
        const n = {
            id, open: true, hidden: false, disabled: false, value: '', textContent: '',
            dataset: Object.create(null), children: [],
            replaceChildren(...xs) { this.children = xs; },
            addEventListener(t, fn) { (listeners[t] = listeners[t] || []).push(fn); },
            emit(t) { for (const fn of listeners[t] || []) fn(); },
        };
        nodes[id] = n;
        return n;
    };
    for (const id of [
        'presentationPanel', 'presentationStatus', 'presentationPeers', 'presentationCapture',
        'presentationReference', 'presentationReceiver', 'presentationRecordReference',
        'presentationRecordReceiver', 'presentationCancel', 'presentationSend',
        'presentationChoice', 'presentationApply', 'presentationClear',
    ]) makeControl(id);

    const fetchBodies = [];
    const docListeners = Object.create(null);
    const deviceListeners = Object.create(null);
    const syncCalls = [];
    let isHostFlag = false;
    let followsFlag = true;
    let serverNow = 200000;
    let idSeq = 0;

    const win = {
        isSecureContext: true,
        AudioContext: function FakeAC() { this.state = 'running'; this.sampleRate = 48000; this.currentTime = 1; this.resume = async () => {}; this.close = async () => { this.state = 'closed'; }; },
        AudioWorkletNode: function FakeAWN() {},
        watchPartyClock: { rttMs: () => 14, offsetMs: () => 2, precise: () => true, witnessReady: () => true, fineAllowanceMs: () => 12, update() {}, offsetBound: () => 10 },
        watchFusionSyncCenter: { renderPeers() {} },
        watchFusionPlayout: { status: () => ({ reference: 'peer-cohort', uncertaintyMs: 8 }), bufferedUntil: () => 60000, sourceErrorMs: 5 },
        watchFusionLinkedTab: {
            publishing: () => true,
            metadata: () => ({ sampledAt: Date.now() - 50, rate: 1, currentTime: 25, paused: false, ended: false, volume: 0.8, buffering: false, pageUrl: 'https://www.youtube.com/watch?v=abc12345678' }),
        },
        parseYoutubeInput: () => 'abc12345678',
        WatchFusionPrecisionPolicy: { peerCandidate: (args) => ({ chosen: args.peers.length }) },
        mediaPlayback: { target: () => 25, sync: (opts) => syncCalls.push(opts) },
        watchFusionRoomSyncLog: { wantsSample: () => false },
    };
    let rvfcFired = false;
    const mediaVideo = {
        currentTime: 25, playbackRate: 1, duration: 120, volume: 0.8, muted: false, paused: false, ended: false, seeking: false, readyState: 4,
        requestVideoFrameCallback: (cb) => { if (!rvfcFired) { rvfcFired = true; cb(100, { mediaTime: 24.98, expectedDisplayTime: 116 }); } return 1; },
        cancelVideoFrameCallback() {},
    };
    const ctx = vm.createContext({
        window: win,
        document: { hidden: false, addEventListener: (t, fn) => { (docListeners[t] = docListeners[t] || []).push(fn); } },
        navigator: { mediaDevices: { getUserMedia: async () => ({}), addEventListener: (t, fn) => { (deviceListeners[t] = deviceListeners[t] || []).push(fn); } } },
        location: { origin: 'http://127.0.0.1:9999' },
        Option: function FakeOption(text, value) { this.text = text; this.value = value; },
        URL,
        AbortController,
        performance: { now: () => 100 },
        Date,
        setTimeout: () => 1,
        clearTimeout() {},
        setInterval: () => 1,
        clearInterval() {},
        $: (id) => nodes[id] || null,
        makeClientId: () => `cid-${++idSeq}`,
        apiUrl: (u) => `http://127.0.0.1:9999${u}`,
        fetch: async (_url, init) => {
            const parsed = JSON.parse(init.body);
            fetchBodies.push(parsed);
            return {
                ok: true,
                status: 200,
                json: async () => ({
                    serverTime: serverNow,
                    serverReceivedAt: serverNow - 5,
                    serverBuild: 'wf-06jid',
                    coordination: { mode: 'cohort' },
                    peers: [
                        { member: 'host-1', ready: true, follows: false },
                        { member: 'viewer-1', ready: true, follows: true },
                    ],
                    proposal: { id: 'prop-1', outputSession: 'cid-1', adjustmentMs: -45, uncertaintyMs: 6, observedMs: -45, expiresAt: serverNow + 60000 },
                }),
            };
        },
        roomId: 'ROOM-P1',
        session: { memberId: 'viewer-1', publicId: 'viewer-1' },
        state: {
            hostId: 'host-1',
            presentationEpoch: 2,
            playoutSegment: 3,
            linkedSourceActive: true,
            serverTime: serverNow,
            members: [{ id: 'host-1', name: 'Host' }, { id: 'viewer-1', name: 'Viewer' }],
            source: { kind: 'media', url: 'https://cdn.example.com/v.mp4' },
            playback: { position: 25, paused: false, ended: false, rate: 1, projectedAt: serverNow },
        },
        mediaVideo,
        mediaLoadedUrl: 'https://cdn.example.com/v.mp4',
        mediaPlayerReady: true,
        mediaSyncSeeks: 1,
        mediaSyncAction: 'steady',
        ytPlayer: null,
        ytPlayerReady: false,
        playerInitializing: false,
        primingPlayer: false,
        autoplayWasBlocked: false,
        estimatedServerNow: () => serverNow,
        isHost: () => isHostFlag,
        followsRoomPlayback: () => followsFlag,
        authoritativeRoomAudio: () => ({ volume: 80, muted: false }),
        syncPlayer: (opts) => syncCalls.push(opts),
    });

    loadScript(ctx, 'tools/WatchFusion/public/client/presentation-sync.js');
    const pres = win.watchFusionPresentation;
    assert.ok(pres);

    // 1. Exchange room timing telemetry, receive serverBuild + proposal, check diagnostics
    const timingCallbacks = [];
    await pres.exchange((coord) => timingCallbacks.push(coord), 'k1');
    assert.equal(pres.serverBuild(), 'wf-06jid');
    assert.equal(timingCallbacks.length, 1);
    assert.equal(fetchBodies[0].report.mode, 'direct');
    const diag = pres.diagnostics();
    assert.equal(diag.mode, 'direct');
    assert.ok(diag.local && diag.attachedSource);

    // 2. Viewer applies received proposal, active adjustment becomes -45ms, then clears it
    nodes.presentationApply.emit('click');
    assert.equal(pres.adjustmentMs(), -45);
    assert.ok(nodes.presentationStatus.textContent.includes('45 ms earlier'));
    pres.useManualTiming();
    assert.equal(pres.adjustmentMs(), null);

    // Re-apply via proposal + Clear + devicechange invalidation
    await pres.exchange();
    nodes.presentationClear.emit('click');
    await new Promise((r) => setImmediate(r));
    assert.ok(nodes.presentationStatus.textContent.includes('Previous device timing restored'));
    deviceListeners.devicechange[0]();
    assert.ok(nodes.presentationStatus.textContent.includes('Audio output changed'));

    // 3. Host peerCandidate + panel toggle close
    isHostFlag = true;
    followsFlag = false;
    await pres.exchange();
    assert.equal(pres.peerCandidate().chosen, 2);
    nodes.presentationPanel.open = false;
    nodes.presentationPanel.emit('toggle');
    assert.equal(pres.open(), false);
});
