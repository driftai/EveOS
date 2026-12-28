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

test('audioflix picker, links scope inference, soundlab starter, transport empty url, and spotify playlist search', async () => {
    const clicked = [];
    const createdAudio = [];
    const bodyChildren = [];
    const win = {
        config: { activeWorkspace: 'ws1', activeManhwaFolders: { 'ws1::Manga': 'f-7' } },
        EveAudioflixSoundLabState: { ensure: () => ({ config: { bpm: 120 } }) },
    };
    const ctx = vm.createContext({
        window: win,
        focusCategory: 'Manga',
        document: {
            body: { appendChild: (el) => bodyChildren.push(el) },
            createElement: (tag) => ({
                tag,
                style: {},
                listeners: {},
                addEventListener(t, fn) { this.listeners[t] = fn; },
                click() { clicked.push(this); },
            }),
        },
        Audio: function FakeAudio() { createdAudio.push(this); },
        Date,
        Map,
        Set,
        setTimeout,
        clearTimeout,
        console: { log() {}, warn() {}, error() {} },
    });

    loadFile(ctx, `${AF}/audioflix.ui.picker.js`);
    loadFile(ctx, `${AF}/audioflix.links.js`);
    loadFile(ctx, `${AF}/audioflix.soundlab.reference-scenes.js`);
    loadFile(ctx, `${AF}/audioflix.transport.js`);
    loadFile(ctx, `${AF}/audioflix.playlists.spotify.ui.js`);

    // Picker ready + opens hidden body input
    assert.equal(win.EveAudioflixUiPicker.ready, true);
    const picker = win.EveAudioflixUiPicker.create({ rerender() {}, view: { importFormValues: {} } });
    picker.open();
    assert.equal(clicked.length, 1);
    assert.equal(bodyChildren.length, 1);

    // Links inferCurrentScope: folder when activeManhwaFolders matches, card otherwise
    const folderScope = win.EveAudioflixLinks.inferCurrentScope();
    assert.equal(folderScope.scopeType, 'folder');
    assert.equal(folderScope.folderId, 'f-7');
    delete win.config.activeManhwaFolders['ws1::Manga'];
    const cardScope = win.EveAudioflixLinks.inferCurrentScope();
    assert.equal(cardScope.scopeType, 'card');

    // SoundLab reference scenes starter
    assert.equal(win.EveAudioflixSoundLabReferenceScenes.ready, true);
    const starter = win.EveAudioflixSoundLabReferenceScenes.promptDjStarter();
    assert.equal(starter.prompts.length, 4);
    assert.equal(starter.prompts[0].locked, true);

    // Transport probeItem with empty url calls readMetadataDuration('') and resolves 0 without constructing Audio
    assert.equal(await win.EveAudioflixTransport.probeItem({ id: 't1', url: '' }, 'music'), 0);
    assert.equal(createdAudio.length, 0);

    // Spotify UI setSearch filters rendered rows
    win.EveAudioflixSpotifyUi.setSearch('Mix', 'cyber');
    const html = win.EveAudioflixSpotifyUi.renderLinkForm(
        'Mix',
        { id: 'pl1', title: 'Mix', url: 'https://open.spotify.com/playlist/1', scrapeSource: 'embed' },
        {
            esc: (s) => String(s || ''),
            state: () => ({
                music: [
                    { playlistId: 'pl1', playlistPosition: 1, title: 'Cyber Track', artist: 'A', album: 'X' },
                    { playlistId: 'pl1', playlistPosition: 2, title: 'Quiet Ballad', artist: 'B', album: 'Y' },
                ],
            }),
        }
    );
    assert.match(html, /Cyber Track/);
    assert.match(html, /class="audioflix-spotify-row" hidden[^>]*>[\s\S]*Quiet Ballad/);
});

test('audioflix library index threshold, audio preload, output sink notice reset, mutations gesture guard, nexus empty search, render metrics', async () => {
    const metrics = [];
    const dispatches = [];
    const audioInstances = [];
    let sinkShouldMatch = false;

    const win = {
        performance: { now: () => 10 },
        EveAudioflixDiagnostics: {
            increment: (n) => metrics.push(['inc', n]),
            gauge: (n, v) => metrics.push(['gauge', n, v]),
            span: () => () => {},
        },
        EveAudioflixNative: {
            activeOutputDevice: () => ({ deviceId: 'nat-1', label: 'Studio DAC' }),
        },
        EveAudioflixAudioNative: {
            createController: () => ({
                nativeProgress() {},
                finishNative() {},
                startNativeBuffer() {},
                stopNativePlayback() {},
            }),
        },
        EveAudioflixAudioLayers: {
            createController: () => ({
                updateVolume() {},
                stopAll() {},
                stop() {},
            }),
        },
        EveAudioflixPlaybackPolicy: { policyOf: () => ({ outputMode: 'default' }) },
        EveAudioflixFrontendFilters: { get: () => '' },
        addEventListener() {},
        dispatchEvent(ev) { dispatches.push(ev); },
    };
    const ctx = vm.createContext({
        window: win,
        document: {
            getElementById: () => null,
            createElement: () => ({ style: {}, classList: { toggle() {}, add() {}, remove() {} }, setAttribute() {}, querySelectorAll: () => [] }),
        },
        navigator: {
            mediaDevices: {
                enumerateDevices: async () => (sinkShouldMatch
                    ? [{ kind: 'audiooutput', deviceId: 'br-1', label: 'Studio DAC' }]
                    : [{ kind: 'audiooutput', deviceId: 'br-2', label: 'Speakers' }]),
            },
        },
        CustomEvent: function FakeEvent(type, init) { this.type = type; this.detail = init?.detail; },
        Audio: function FakeAudio() {
            this.listeners = {};
            this.addEventListener = (t, fn) => { this.listeners[t] = fn; };
            this.pause = () => {};
            this.setSinkId = async (id) => { this.sinkId = id; };
            audioInstances.push(this);
        },
        Date,
        Map,
        Set,
        WeakMap,
        setTimeout,
        clearTimeout,
        console: { log() {}, warn() {}, error() {} },
    });

    loadFile(ctx, `${AF}/audioflix.library.index.js`);
    loadFile(ctx, `${AF}/audioflix.state.mutations.js`);
    loadFile(ctx, `${AF}/audioflix.nexus.js`);
    loadFile(ctx, `${AF}/audioflix.audio.output.js`);
    loadFile(ctx, `${AF}/audioflix.audio.js`);
    loadFile(ctx, `${AF}/audioflix.ui.render.js`);

    // Library index reconcile refuses partial reuse below 75% overlap (forces full repair -> no 'index:reconciles' metric)
    const itemsA = Array.from({ length: 4 }, (_, i) => ({ id: `m${i}`, title: `T${i}`, folder: 'F' }));
    const snap = { music: itemsA, musicGroups: [] };
    win.EveAudioflixLibraryIndex.get(snap, 'music');
    // Replace 2 of 4 items (50% < 75%) -> reconcile returns false (0 reconciles), repair rebuilds cleanly
    snap.music = [itemsA[0], itemsA[1], { id: 'm9', title: 'New1', folder: 'F' }, { id: 'm10', title: 'New2', folder: 'F' }];
    const idxAfterLowOverlap = win.EveAudioflixLibraryIndex.get(snap, 'music');
    assert.equal(metrics.filter(([m, n]) => m === 'inc' && n === 'index:reconciles').length, 0);
    assert.equal(idxAfterLowOverlap.getById('m9').title, 'New1');
    // Swap array with 75% overlap (3 of 4 retained) -> reconcile succeeds (1 reconcile)
    snap.music = [snap.music[0], snap.music[1], snap.music[2], { id: 'm11', title: 'New3', folder: 'F' }];
    win.EveAudioflixLibraryIndex.get(snap, 'music');
    assert.equal(metrics.filter(([m, n]) => m === 'inc' && n === 'index:reconciles').length, 1);

    // State mutations commit rejects non-object primitive gesture
    const mut = win.EveAudioflixStateMutations.create({
        ensure: () => ({ music: [{ id: 'm0', volume: 0.5 }], soundboard: [], portVolumes: {} }),
        boundedItems: (x) => x,
        syncRootOrFallback() {},
        scheduleSave() {},
        text: (x) => String(x || ''),
        soundboardLimit: 50,
        storageKey: 'k',
        recovery: {},
        normalizeVolume: (v, d = 1) => (Number.isFinite(Number(v)) ? Number(v) : d),
    });
    assert.equal(mut.commitItemVolume('music', 'm0', 0.8, 'bad-primitive-gesture'), false);

    // Nexus search with empty query returns exact list reference
    const listRef = [{ id: '1', title: 'Alpha' }];
    assert.equal(win.EveAudioflixNexus.search('   ', 'music', listRef), listRef);

    // Audio ensureAudio sets preload='metadata' via setPlaybackRate()
    win.EveAudioflixAudio.setPlaybackRate(1.25);
    assert.equal(audioInstances.length, 1);
    assert.equal(audioInstances[0].preload, 'metadata');
    assert.equal(audioInstances[0].crossOrigin, 'anonymous');

    // Output controller resets nativeSinkNoticeShown after a successful sink route
    const outEvents = [];
    const outState = { nativeBridgeEnabled: true, nativeOutputId: 'nat-1', nativeOutputLabel: 'Studio DAC', preferredSinkId: '', preferredSinkLabel: '' };
    const fakePlayer = { sinkId: '', setSinkId: async (id) => { fakePlayer.sinkId = id; } };
    const outCtrl = win.EveAudioflixAudioOutput.createController({
        ensureAudio: () => fakePlayer,
        getAudioContext: () => null,
        state: () => outState,
        dispatch: (type, detail) => outEvents.push({ type, detail }),
        runtime: { lastStatus: '' },
    });
    assert.equal(await outCtrl.routeBrowserStream({ id: '1' }), '');
    assert.equal(outEvents.length, 1);
    // Repeated unmatched route is suppressed while noticeShown is true
    assert.equal(await outCtrl.routeBrowserStream({ id: '1' }), '');
    assert.equal(outEvents.length, 1);
    // Matched route resets nativeSinkNoticeShown = false; subsequent unmatched route emits again
    outState.preferredSinkId = 'br-1';
    outState.preferredSinkLabel = 'Studio DAC';
    const matched = await outCtrl.routeBrowserStream({ id: '1' });
    assert.equal(matched, 'Studio DAC');
    outState.preferredSinkId = '';
    outState.nativeOutputLabel = 'Other DAC';
    assert.equal(await outCtrl.routeBrowserStream({ id: '2' }), '');
    assert.equal(outEvents.length, 2);

    // UI render timed wrapper increments renderGeneration + records ui:render-generations metric
    const renderer = win.EveAudioflixUiRender.create({
        esc: (s) => String(s || ''),
        state: () => ({ music: [], soundboard: [], collapsedGroups: {} }),
        isItemExposed: () => true,
        groupKey: () => 'Ungrouped',
        getPorted: () => [],
    });
    renderer.renderItems([], 'music');
    assert.ok(metrics.some(([m, n]) => m === 'inc' && n === 'ui:render-generations'));
    assert.ok(metrics.some(([m, n, v]) => m === 'gauge' && n === 'ui:render-generation' && v === 1));
});

test('audioflix piano frontend v3 cards, piano frontend exports, spotify volume mount, engine-surface install, and completion worker fallback', async () => {
    let removed = false;
    let workerAttempts = 0;
    const workers = [];
    const win = {
        location: { origin: 'http://127.0.0.1:8765' },
        localStorage: { getItem: (k) => (k === 'evePianoFrontendSmartScopeV1' ? 'top' : null), setItem() {} },
        addEventListener() {},
        EveAudioflixAudio: { ready: true, openInternalView: async () => 'orig', hideInternalView() {} },
        EveAudioflixSpotifyManaged: { ready: true, snapshot: () => ({ active: false }) },
        EveAudioflixPianoFrontendPorts: {
            ready: true,
            snapshot: () => ({}),
            matches: () => true,
            decorateSongs() {},
            subscribe() {},
        },
        Blob: function FakeBlob(parts) { this.parts = parts; },
        URL: {
            createObjectURL: () => 'blob:fake-worker',
            revokeObjectURL() {},
        },
        Worker: function FakeWorker(url) {
            workerAttempts += 1;
            if (url.startsWith('blob:')) throw new Error('blob worker blocked');
            this.url = url;
            this.posted = [];
            this.postMessage = (m) => this.posted.push(m);
            this.terminate = () => { this.terminated = true; };
            workers.push(this);
        },
    };
    const ctx = vm.createContext({
        window: win,
        document: {
            createElement: () => ({
                dataset: {},
                style: {},
                setAttribute() {},
                append() {},
                addEventListener() {},
                classList: { toggle() {} },
                querySelector: () => null,
                querySelectorAll: () => [],
            }),
            querySelector: () => null,
        },
        localStorage: win.localStorage,
        CSS: { escape: (s) => String(s) },
        Date,
        Map,
        Set,
        setTimeout,
        clearTimeout,
        console: { log() {}, warn() {}, error() {} },
    });

    loadFile(ctx, `${AF}/audioflix.piano.frontend.js`);
    loadFile(ctx, `${AF}/audioflix.piano.frontend.v3.cards.js`);
    loadFile(ctx, `${AF}/audioflix.spotify.volume.js`);
    loadFile(ctx, `${AF}/audioflix.spotify.engine-surface.js`);
    loadFile(ctx, `${AF}/audioflix.spotify.completion.js`);

    // Piano frontend exposes ready & public API
    assert.equal(win.EveAudioflixPianoFrontend.ready, true);
    assert.equal(typeof win.EveAudioflixPianoFrontend.mount, 'function');
    assert.equal(typeof win.EveAudioflixPianoFrontend.togglePause, 'function');

    // Piano V3 cards wraps ports.matches with smartMatches('top' -> rating >= 4)
    assert.equal(win.EveAudioflixPianoFrontendV3Cards.ready, true);
    assert.equal(win.EveAudioflixPianoFrontendPorts.matches({ identifiers: { personal_rating: 5 } }, ''), true);
    assert.equal(win.EveAudioflixPianoFrontendPorts.matches({ identifiers: { personal_rating: 2 } }, ''), false);

    // Spotify volume mount removes stale element cleanly
    const host = {
        querySelector: (sel) => (sel === ':scope > .af-spotify-volume' ? { remove: () => { removed = true; } } : null),
    };
    assert.equal(win.EveAudioflixSpotifyVolume.mount(host), null);
    assert.equal(removed, true);

    // Engine surface install() installs once and prevents double-install
    assert.equal(win.EveAudioflixSpotifyEngineSurface.install(), false); // already installed on load or installs once
    assert.equal(win.EveAudioflixSpotifyEngineSurface.ready, true);

    // Spotify completion scheduler skips throwing blob worker factory and activates data-URL worker fallback
    const fired = [];
    const timer = win.EveAudioflixSpotifyCompletion.createScheduler((token) => fired.push(token));
    timer.arm(50, 7);
    assert.equal(workerAttempts, 2);
    assert.equal(workers.length, 1);
    assert.equal(workers[0].posted[0].token, 7);
    workers[0].onmessage({ data: { type: 'deadline', token: 7 } });
    assert.deepEqual(fired, [7]);
    timer.destroy();
});
