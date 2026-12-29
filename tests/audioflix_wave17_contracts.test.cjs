const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const AF = 'js/modules/features/audioflix';

function loadFile(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

test('audioflix instagram url factory, soundlab rendered api-key guard, audio playback state, engine-surface install return, and soundlab connection close reject', async () => {
    const win = {
        location: { origin: 'http://127.0.0.1:8765' },
        addEventListener() {},
        dispatchEvent() {},
        setTimeout,
        clearTimeout,
        EveAudioflixSoundLabSdk: { getApiKey: () => '' },
        EveAudioflixSoundLabState: { ensure: () => ({ render: { model: 'lyria-3-clip-preview' } }) },
        EveAudioflixAudioNative: {
            createController: () => ({
                nativeProgress() {},
                finishNative() {},
                startNativeBuffer() {},
                stopNativePlayback() {},
            }),
        },
        EveAudioflixAudioLayers: { createController: () => ({ updateVolume() {}, stopAll() {}, stop() {} }) },
        EveAudioflixSpotifyAnyBrowser: { ready: true, snapshot: () => ({ active: false }) },
    };
    const ctx = vm.createContext({
        window: win,
        document: {
            readyState: 'complete',
            addEventListener() {},
            getElementById: () => null,
            createElement: () => ({ style: {}, dataset: {}, classList: { add() {}, remove() {}, toggle() {} }, setAttribute() {}, querySelector: () => null, querySelectorAll: () => [] }),
        },
        CustomEvent: function FakeEvent(type, init) { this.type = type; this.detail = init?.detail; },
        Audio: function FakeAudio() { this.addEventListener = () => {}; this.pause = () => {}; },
        Date,
        CustomEvent: function FakeEvent(type, init) { this.type = type; this.detail = init?.detail; },
        Map,
        Set,
        setTimeout,
        clearTimeout,
        console: { log() {}, warn() {}, error() {} },
    });

    // Load engine-surface BEFORE EveAudioflixAudio is ready so we can verify explicit install() === true then false
    loadFile(ctx, `${AF}/audioflix.spotify.engine-surface.js`);
    loadFile(ctx, `${AF}/audioflix.audio.output.js`);
    loadFile(ctx, `${AF}/audioflix.audio.js`);
    loadFile(ctx, `${AF}/audioflix.audio.url.instagram.js`);
    loadFile(ctx, `${AF}/audioflix.soundlab.rendered.js`);
    loadFile(ctx, `${AF}/audioflix.soundlab.connection.js`);

    // audioflix.audio.js:62 getPlaybackState returns structured idle snapshot
    const pb = win.EveAudioflixAudio.getPlaybackState();
    assert.equal(pb.item, null);
    assert.equal(pb.paused, true);
    assert.equal(pb.native, false);

    // audioflix.spotify.engine-surface.js:321 install returns true on first successful install, false on repeat
    assert.equal(win.EveAudioflixSpotifyEngineSurface.install(), true);
    assert.equal(win.EveAudioflixSpotifyEngineSurface.install(), false);

    // audioflix.audio.url.instagram.js:445 create returns { playInstagram }
    const ig = win.EveAudioflixInstagramPlayback.create({
        onPlayback() {},
        onProgress() {},
        getHost: () => null,
        clearTimer() {},
        stopActive() {},
    });
    assert.equal(typeof ig.playInstagram, 'function');

    // audioflix.soundlab.rendered.js:113 generate throws clear error without Gemini API key
    await assert.rejects(
        () => win.EveAudioflixSoundLabRendered.generate({ prompt: 'ambient synth' }),
        /Save a Gemini API key in Search Monitor before rendering/
    );

    // audioflix.soundlab.connection.js:109 onclose before setupComplete rejects connect via transportReject
    const conn = win.EveAudioflixSoundLabConnection.create({
        model: 'lyria',
        apiVersion: 'v1alpha',
        timeoutMs: 5000,
        getApiKey: () => '',
        connectProxy: ({ callbacks }) => {
            setTimeout(() => callbacks.onclose({ code: 1006, reason: 'socket drop' }), 5);
            return new Promise(() => {}); // Never resolves on its own; only transportReject settles the race!
        },
        publish() {},
    });
    await assert.rejects(() => conn.connect(), /1006|socket drop|closed before setup/i);
});

test('audioflix transport resilience, fsports unsupported guard, queue membership snapshot, piano fast-track mount, state mutations span, ui window click, and native backoff reset', async () => {
    const spans = [];
    const docListeners = {};
    const fastTrackMounts = [];
    const oldMounts = [];
    let folderReads = 0;
    const baseSnapshot = { groupName: 'Synth', items: ['a'], isPlaying: true, entries: [{ id: 't1' }], currentIndex: -1, playbackRunId: 1 };

    const win = {
        performance: { now: () => 5 },
        EveAudioflixDiagnostics: {
            span: (name) => {
                spans.push(name);
                return () => {};
            },
            increment() {},
            gauge() {},
        },
        EveAudioflix: {
            queueConnection: {
                snapshot: () => ({ ...baseSnapshot }),
            },
        },
        EveAudioflixQueue: {
            snapshot: () => ({ isPlaying: true, entries: [{ id: 't1' }], currentIndex: -1, playbackRunId: 1 }),
        },
        EveAudioflixFsPortsRegistry: {
            ready: true,
            supported: () => false,
            allRecords: async () => { folderReads++; return []; },
            addFolder: async () => null,
            removeFolder: async () => {},
            permissionOf: async () => 'denied',
            reconcile: async () => {},
            folderStates: async () => [],
        },
        EveAudioflixPianoFrontend: {
            ready: true,
            mount: (host) => oldMounts.push(host),
            getVisibleSongs: () => [],
        },
        EveAudioflixPianoFrontendPorts: {
            ready: true,
            snapshot: () => ({ queue: { items: [] } }),
            subscribe: () => () => {},
            decorateSongs() {},
        },
        EveAudioflixPianoTaxonomy: { folders: () => [], groups: () => [] },
        addEventListener() {},
        dispatchEvent() {},
    };
    const ctx = vm.createContext({
        window: win,
        document: {
            readyState: 'complete',
            addEventListener: (t, fn) => { (docListeners[t] = docListeners[t] || []).push(fn); },
            createElement: () => ({
                dataset: {},
                style: {},
                hidden: false,
                setAttribute() {},
                append() {},
                prepend() {},
                addEventListener() {},
                querySelector: () => null,
                querySelectorAll: () => [],
            }),
        },
        Date,
        CustomEvent: function FakeEvent(type, init) { this.type = type; this.detail = init?.detail; },
        Map,
        Set,
        WeakMap,
        setTimeout: (fn) => { fn(); return 1; },
        clearTimeout() {},
        console: { log() {}, warn() {}, error() {} },
    });

    loadFile(ctx, `${AF}/audioflix.transport.resilience.js`);
    loadFile(ctx, `${AF}/audioflix.fsports.js`);
    loadFile(ctx, `${AF}/audioflix.queue.membership.js`);
    loadFile(ctx, `${AF}/audioflix.piano.frontend.fast-track.js`);
    loadFile(ctx, `${AF}/audioflix.library.index.js`);
    loadFile(ctx, `${AF}/audioflix.state.mutations.js`);
    loadFile(ctx, `${AF}/audioflix.ui.window.js`);
    loadFile(ctx, `${AF}/audioflix.native.backoff.js`);

    // transport.resilience.js:119 invalid currentIndex (-1) returns false
    assert.equal(win.EveAudioflixTransportResilience.scheduleQueueAdvance('t1', 'ended'), false);

    // fsports.js:303 listSounds returns [] when directory picker / IndexedDB unsupported
    const sounds = await win.EveAudioflixFsPorts.listSounds();
    assert.equal(Array.isArray(sounds), true);
    assert.equal(sounds.length, 0);
    assert.equal(folderReads, 0, 'unsupported clients must not open the folder registry');

    // queue.membership.js:168 wrapped snapshot returns merged metadata object
    const enriched = win.EveAudioflix.queueConnection.snapshot();
    assert.equal(enriched.groupName, 'Synth');
    assert.ok(Object.keys(enriched).length >= Object.keys(baseSnapshot).length);

    // piano.frontend.fast-track.js:163 wraps front.mount to invoke both oldMount and fast-track mount
    const fakeHost = {
        querySelector: (sel) => {
            if (sel === '[data-piano-frontend]') {
                fastTrackMounts.push('canvas-queried');
                return null;
            }
            return null;
        },
    };
    win.EveAudioflixPianoFrontend.mount(fakeHost);
    assert.deepEqual(oldMounts, [fakeHost]);
    assert.ok(fastTrackMounts.length >= 1);

    // state.mutations.js:128 persistTracked records diagnostics span('state:persist')
    const mut = win.EveAudioflixStateMutations.create({
        ensure: () => ({ music: [], soundboard: [], portVolumes: {} }),
        boundedItems: (x) => x,
        syncRootOrFallback() {},
        scheduleSave() {},
        text: (x) => String(x || ''),
        soundboardLimit: 50,
        storageKey: 'k',
        recovery: {},
        normalizeVolume: (v, d = 1) => (Number.isFinite(Number(v)) ? Number(v) : d),
    });
    await mut.persistTracked(async () => ({ written: true }));
    assert.equal(spans.includes('state:persist'), true);

    // ui.window.js:54 create registers document click listener for window pagination buttons
    const clicksBefore = (docListeners.click || []).length;
    const mountedGrids = [];
    win.EveAudioflixUiWindow.create({
        esc: (s) => String(s || ''),
        renderCard: (it) => `<div data-id="${it.id}"></div>`,
        itemsForKey: () => ({
            key: 'k1',
            type: 'music',
            items: Array.from({ length: 120 }, (_, i) => ({ id: `i${i}` })),
        }),
        afterMount: (grid) => mountedGrids.push(grid.dataset.afWindowPage),
    });
    assert.equal((docListeners.click || []).length, clicksBefore + 1);

    // native.backoff.js:43 noteRealtimeResult(true) clears failStreak, quietUntil, and outageLevel
    const bo = win.EveAudioflixNativeBackoff;
    bo.reset();
    for (let i = 0; i < bo.FAIL_TOLERANCE; i += 1) bo.noteRealtimeResult(false, 1000);
    assert.equal(bo.shouldSkipRealtime(1000), true);
    assert.ok(bo.getOutageLevel() >= 1);
    bo.noteRealtimeResult(true, 1000);
    assert.equal(bo.shouldSkipRealtime(1000), false);
    assert.equal(bo.getOutageLevel(), 0);
});
