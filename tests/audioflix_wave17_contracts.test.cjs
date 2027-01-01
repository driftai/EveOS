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

function folder(name, files = {}) {
    const entries = new Map(Object.entries(files));
    const get = (item, kind) => {
        const handle = entries.get(item);
        if (handle?.kind !== kind) throw Error('missing entry');
        return handle;
    };
    return {
        name, kind: 'directory', permission: 'granted', files: entries,
        entries: () => entries.entries(),
        getDirectoryHandle: key => get(key, 'directory'),
        getFileHandle: key => get(key, 'file'),
    };
}

const file = id => ({ kind: 'file', getFile: async () => ({ id }) });

function portsRig(handle, extra = []) {
    const created = [], revoked = [], actions = [], requests = [];
    const records = [{ id: 'main', nickname: 'Main', handle, purpose: 'music' }, ...extra];
    const registry = {
        ready: true, supported: () => true, allRecords: async () => records,
        permissionOf: async entry => entry.permission,
        addFolder: async options => { actions.push(['add', options]); return records[0]; },
        removeFolder: async id => actions.push(['remove', id]),
        reconcile: async () => actions.push(['sync']),
        reconnectAll: async () => { handle.permission = 'granted'; return 1; },
        folderStates: async () => records.map(r => ({ id: r.id, permission: r.handle.permission })),
    };
    const ctx = vm.createContext({
        window: { EveAudioflixFsPortsRegistry: registry },
        URL: class extends URL {
            static createObjectURL(item) { created.push(item.id); return 'blob:fixture-' + created.length; }
            static revokeObjectURL(url) { revoked.push(url); }
        },
        fetch: async url => {
            requests.push(url);
            return { json: async () => ({ ok: !url.endsWith('missing'), files: [{ name: 'cue.mp3', path: 'cue path' }] }) };
        },
    });
    loadFile(ctx, AF + '/audioflix.paths.js');
    loadFile(ctx, AF + '/audioflix.fsports.js');
    return { api: ctx.window.EveAudioflixFsPorts, created, revoked, actions, requests };
}

test('playback and duration probes share one pending file and one releasable URL', async () => {
    const { api, created, revoked } = portsRig(folder('Music', { 'track.wav': file('track') }));
    const [a, b] = await Promise.all([api.fileUrlForPath('D:/Music/track.wav'), api.fileUrlForPath('D:/Music/track.wav')]);
    assert.equal(a, 'blob:fixture-1');
    assert.equal(a, b);
    assert.deepEqual(created, ['track']);
    assert.deepEqual(revoked, []);
    assert.equal(api.releaseFileUrl(a), true);
    assert.equal(api.releaseFileUrl(b), false);
    api.clearPathCache();
    assert.deepEqual(revoked, [a]);
});

test('clearing a grant during a read cannot resurrect or overwrite its replacement', async () => {
    let finish;
    const oldFile = { kind: 'file', getFile: () => new Promise(resolve => { finish = resolve; }) };
    const root = folder('Songs', { 'loop.ogg': oldFile });
    const { api, created, revoked } = portsRig(root);
    const path = 'fsport://main/loop.ogg';
    const old = api.fileUrlForPath(path);
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(typeof finish, 'function');
    api.clearPathCache();
    root.files.set('loop.ogg', file('new'));
    const replacement = await api.fileUrlForPath(path);
    finish({ id: 'old' });
    assert.equal(await old, '');
    assert.equal(await api.fileUrlForPath(path), replacement);
    assert.deepEqual(created, ['new']);
    assert.deepEqual(revoked, []);
});

test('browser music scans preserve identity, nested names and grant boundaries across verification', async () => {
    const child = folder('A & B', { 'track #1.MP3': file('track'), 'note.txt': file('note') });
    const root = folder('Music', { 'A & B': child, 'z.wav': file('z') });
    const { api, actions, created } = portsRig(root);
    const scan = await api.scanMusicFolder();
    assert.equal(actions[0][1].purpose, 'music');
    assert.equal(scan.browserFolderId, 'main');
    assert.equal(scan.truncated, false);
    assert.deepEqual(Array.from(scan.files, f => f.relativePath), ['A & B/track #1.MP3', 'z.wav']);
    const path = scan.files[0].path;
    assert.equal(path, 'fsport://main/A%20%26%20B/track%20%231.MP3');
    assert.equal((await api.verifyPath(path)).present, true);
    assert.equal(await api.fileUrlForPath(path), 'blob:fixture-1');
    child.files.clear();
    const missing = await api.verifyPath(path);
    assert.equal(missing.verified, true);
    assert.equal(missing.present, false);
    root.permission = 'prompt';
    assert.equal((await api.verifyPath(path)).reason, 'needs-reconnect');
    assert.equal((await api.scanMusicFolderById('main')).ok, false);
    root.requestPermission = ({ mode }) => { assert.equal(mode, 'read'); return 'granted'; };
    assert.equal((await api.scanMusicFolderById('main')).files.length, 1);
    assert.deepEqual(created, ['track']);
});

test('path repair rejects ambiguous filenames and cache eviction respects recent reuse', async () => {
    const root = folder('Library', {
        one: folder('one', { 'lost.wav': file('a') }), two: folder('two', { 'lost.wav': file('b') }),
    });
    const { api, created, revoked } = portsRig(root);
    assert.equal(await api.fileUrlForPath('D:/Old/lost.wav'), '');
    root.files.delete('one');
    assert.equal(await api.fileUrlForPath('D:/Old/lost.wav'), 'blob:fixture-1');
    assert.deepEqual(created, ['b']);
    assert.equal((await api.verifyPath('D:/Library/two/lost.wav')).present, true);
    assert.equal((await api.verifyPath('D:/Library/missing.wav')).verified, true);
    assert.equal((await api.verifyPath('D:/Old/lost.wav')).verified, false);
    for (let i = 0; i < 8; i++) {
        root.files.set(i + '.wav', file(i));
        if (i === 7) assert.equal(await api.fileUrlForPath('D:/Old/lost.wav'), 'blob:fixture-1');
        await api.fileUrlForPath('D:/Library/' + i + '.wav');
    }
    assert.deepEqual(revoked, ['blob:fixture-2']);
    api.clearPathCache();
    assert.equal(revoked.length, 9);
    assert.equal(new Set(revoked).size, 9);
});

test('granted soundboard ports override server mirrors while preserving per-item controls and music playback', async () => {
    const sounds = folder('FX', { 'hit.wav': file('hit'), more: folder('more'), 'info.txt': file('text') });
    const { api, requests, revoked } = portsRig(folder('Music', { 'song.wav': file('song') }),
        [{ handle: sounds, id: 'fx', nickname: 'Effects' }]);
    const music = await api.fileUrlForPath('fsport://main/song.wav');
    const dead = new Set(), id = 'ported_fx_hit.wav';
    const state = {
        ports: [{ id: 'fx', path: 'mirror' }, { id: 'b', path: 'server' }, { id: 'c', path: 'missing' }],
        portVolumes: { [id]: 0 }, exposedPortedSounds: { [id]: true }, portHotkeys: { [id]: 'F9' },
    };
    const { fetched } = await api.loadPortedSounds(state, 'http://fixture.invalid', dead);
    assert.equal(requests.length, 2);
    assert.deepEqual([...dead], ['c']);
    assert.deepEqual(Array.from(fetched, f => f.id), ['ported_b_cue.mp3', id]);
    assert.match(fetched[0].url, /cue%20path$/);
    const item = fetched[1];
    assert.deepEqual([item.title, item.volume, item.exposed, item.hotkey], ['hit', 0, true, 'F9']);
    await api.listSounds();
    assert.deepEqual(revoked, [item.url]);
    assert.equal(await api.fileUrlForPath('fsport://main/song.wav'), music);
});
