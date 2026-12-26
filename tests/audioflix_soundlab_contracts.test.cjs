const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const AF_DIR = 'js/modules/features/audioflix';

function loadFile(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

test('audioflix.soundlab.concealment and session-cache conceal dry tails, align handoffs, and track metrics', () => {
    const sampleRate = 48000;
    const len = sampleRate; // 1.0s periodic sine
    const samples = new Float32Array(len);
    for (let i = 0; i < len; i += 1) samples[i] = Math.sin((2 * Math.PI * 220 * i) / sampleRate);
    const makeBuf = (duration = 1.0) => ({
        duration,
        sampleRate,
        length: Math.round(duration * sampleRate),
        numberOfChannels: 1,
        getChannelData: () => samples,
    });

    const ctx = vm.createContext({ window: {}, Float32Array });
    loadFile(ctx, `${AF_DIR}/audioflix.soundlab.concealment.js`);
    loadFile(ctx, `${AF_DIR}/audioflix.soundlab.session-cache.js`);
    const conc = ctx.window.EveAudioflixSoundLabConcealment;
    const cacheNs = ctx.window.EveAudioflixSoundLabSessionCache;

    // Concealment primitives: matchedFade curve + fallback, similarityOffset periodic rotation, shapeGrain.
    const curveCalls = [];
    conc.matchedFade({ setValueCurveAtTime: (...a) => curveCalls.push(a) }, 1.0, 1.02, true);
    assert.equal(curveCalls.length, 1);
    const rampCalls = [];
    conc.matchedFade({ linearRampToValueAtTime: (...a) => rampCalls.push(a) }, 1.0, 1.02, false);
    assert.deepEqual(rampCalls, [[0.0001, 1.02]]);

    const buf = makeBuf(1.0);
    const off0 = conc.similarityOffset(buf, 0, 0.18, 0.8, 0.012);
    const off2 = conc.similarityOffset(buf, 2, 0.18, 0.8, 0.012);
    const offFallback = conc.similarityOffset({ duration: 1.0 }, 2, 0.18, 0.8, 0.012);
    assert.ok(off0 >= 0 && off0 <= 0.85);
    assert.ok(off2 >= 0 && off2 <= 0.85);
    assert.ok(offFallback >= 0 && offFallback <= 0.85);

    const shapeLog = [];
    conc.shapeGrain({
        cancelScheduledValues: (t) => shapeLog.push(['cancel', t]),
        setValueAtTime: (v, t) => shapeLog.push(['set', v, t]),
        linearRampToValueAtTime: (v, t) => shapeLog.push(['ramp', v, t]),
    }, 1, 1.09, 1.18);
    assert.equal(shapeLog.length, 4);

    // Session cache lifecycle: remember + trim, arm, bridging handoff with incoming alignment, metrics, clear.
    let now = 1.0;
    const started = [];
    const stopped = [];
    const bridged = [];
    const fakeParam = () => ({
        value: 1,
        cancelScheduledValues() {},
        cancelAndHoldAtTime() {},
        setValueAtTime() {},
        setValueCurveAtTime() {},
        linearRampToValueAtTime() {},
    });
    const audioCtx = {
        get currentTime() { return now; },
        createGain: () => ({ gain: fakeParam(), connect() {}, disconnect() {} }),
        createBufferSource: () => ({
            buffer: null,
            connect() {},
            disconnect() {},
            start: (...a) => started.push(a),
            stop: (t) => stopped.push(t),
        }),
    };
    const cache = cacheNs.create({
        context: () => audioCtx,
        output: () => ({}),
        onBridge: (sec, gen) => bridged.push({ sec, gen }),
    });
    assert.equal(cache.remember(makeBuf(5.0)), false);
    assert.equal(cache.remember(makeBuf(0.9)), true);
    assert.equal(cache.remember(makeBuf(0.9)), true);
    assert.equal(cache.remember(makeBuf(0.9)), true); // trims oldest chunk
    assert.ok(cache.metrics().tailSeconds <= 1.85);

    assert.equal(cache.arm(2.0, 1, fakeParam()), true);
    assert.equal(cache.arm(2.0, 1, fakeParam()), true); // idempotent re-arm
    assert.equal(cache.isCovering(), true);
    assert.ok(started.length >= 5);

    // Advance into active concealment bridge and perform handoff.
    now = 2.25;
    assert.equal(cache.isBridging(), true);
    const handoff = cache.prepareHandoff(2.25, fakeParam(), makeBuf(0.5));
    assert.equal(handoff.covered, true);
    assert.ok(handoff.bridgedSeconds > 0.2);
    assert.equal(bridged.length, 1);
    assert.ok(stopped.length > 0);
    assert.equal(cache.metrics().bridges, 1);

    // Early handoff & exhausted handoff branches.
    now = 3.0;
    assert.equal(cache.arm(4.0, 2, fakeParam()), true);
    const early = cache.prepareHandoff(3.9, fakeParam(), makeBuf(0.5));
    assert.equal(early.covered, false);
    assert.equal(early.exhausted, false);

    assert.equal(cache.arm(4.0, 3, fakeParam()), true);
    now = 9.0;
    const exhausted = cache.prepareHandoff(9.0, fakeParam(), makeBuf(0.5));
    assert.equal(exhausted.exhausted, true);

    cache.clear();
    assert.equal(cache.metrics().tailSeconds, 0);
});

test('audioflix.transport.resilience proxies provider commands, resumes transports, and recovers queue advance', async () => {
    const posted = [];
    const docListeners = {};
    const winListeners = {};
    const queuedTimers = [];
    const actions = [];
    const volumeUpdates = [];
    const stateVols = [];
    let localPlayed = 0;

    const playback = { item: { id: 'tr1', type: 'music', volume: 0.8 }, paused: true, browserOnly: true };
    const queueSnap = {
        isPlaying: true,
        currentIndex: 0,
        playbackRunId: 42,
        repeatOne: false,
        entries: [{ id: 'tr1' }, { id: 'tr2' }],
    };
    const frame = {
        src: 'http://127.0.0.1:8765/server/audioflix-provider-host.html?token=secret-tok',
        contentWindow: { postMessage: (msg, origin) => posted.push({ msg, origin }) },
    };
    const windowObj = {
        EveAudioflixAudio: {
            getPlaybackState: () => playback,
            getWaveformController: () => ({ getActivePlayer: () => ({ play: async () => { localPlayed += 1; } }) }),
            playItem: async () => true,
            pause: async () => { playback.paused = true; },
            seek: async (s) => s,
            setPlaybackRate: (r) => r,
            updateItemVolume: (id, v) => volumeUpdates.push([id, v]),
        },
        EveAudioflix: {
            queueConnection: {
                snapshot: () => queueSnap,
                step: (n) => actions.push(['step', n]),
                action: (a) => actions.push(['action', a]),
            },
        },
        EveAudioflixState: { setItemVolume: (t, id, v) => stateVols.push([t, id, v]) },
        EveAudioflixOutputPort: { effective: (v) => v * 0.5 },
        EveAudioflixQueueCompletion: { isStaleDelivery: (d) => d?.stale === true },
        addEventListener: (t, fn) => { (winListeners[t] = winListeners[t] || []).push(fn); },
    };
    const doc = {
        querySelectorAll: () => [frame],
        addEventListener: (t, fn) => { (docListeners[t] = docListeners[t] || []).push(fn); },
    };
    const ctx = vm.createContext({
        window: windowObj,
        document: doc,
        location: { href: 'http://127.0.0.1:8765/EveOS.html' },
        URL,
        Promise,
        setTimeout: (fn) => { queuedTimers.push(fn); return queuedTimers.length; },
        console: { info() {} },
    });
    loadFile(ctx, `${AF_DIR}/audioflix.transport.resilience.js`);
    const res = ctx.window.EveAudioflixTransportResilience;

    assert.equal(res.providerFrameInfo().token, 'secret-tok');
    assert.equal(await res.transport.resume(), true);
    assert.equal(posted[0].msg.action, 'play');

    // Local HTMLMediaElement resume branch when not browserOnly.
    playback.browserOnly = false;
    assert.equal(await res.transport.resume(), true);
    assert.equal(localPlayed, 1);

    playback.browserOnly = true;
    assert.equal(await res.transport.pause(), true);
    assert.equal(await res.transport.seek(-10), true);
    assert.equal(res.transport.setRate(1.5), 1.5);
    assert.equal(res.transport.setVolume(0.8), true);
    assert.deepEqual(stateVols, [['music', 'tr1', 0.8]]);
    assert.deepEqual(volumeUpdates, [['tr1', 0.8]]);
    assert.equal(posted.at(-1).msg.action, 'volume');
    assert.equal(posted.at(-1).msg.value, 40); // 0.8 * effective 0.5 -> 40

    // Stale delivery ignored; fresh delivery schedules once & dedupes duplicate.
    assert.equal(res.scheduleQueueAdvance('tr1', 'test', null, { stale: true }), false);
    assert.equal(res.scheduleQueueAdvance('tr1', 'test', Promise.resolve()), true);
    assert.equal(res.scheduleQueueAdvance('tr1', 'test', Promise.resolve()), false);
    await Promise.resolve();
    await Promise.resolve();
    queuedTimers.shift()();
    assert.deepEqual(actions, [['step', 1]]);

    // Repeat-one playback event triggers restart.
    queueSnap.repeatOne = true;
    winListeners['eve:audioflix-playback'][0]({ detail: { status: 'Ended', item: { id: 'tr1' } } });
    await Promise.resolve();
    await Promise.resolve();
    queuedTimers.shift()();
    assert.deepEqual(actions.at(-1), ['action', 'restart']);

    // Output-volume event pushes updated provider volume.
    winListeners['eve:audioflix-output-volume'][0]();
    assert.equal(posted.at(-1).msg.action, 'volume');
});

test('audioflix.state.groups and audioflix.bulk manage groups, folder renames, and atomic library updates', () => {
    const saves = [];
    const state = {
        soundboard: [{ id: 's1', title: 'Ping', url: 'https://a.test/p.mp3', volume: 1 }],
        music: [
            { id: 'm1', title: 'Track 1', url: 'https://a.test/1.mp3', folder: 'OST', card: 'OST', classifiers: ['Boss'], localizations: [{ source: 'group:Focus', path: '/a.mp3' }] },
            { id: 'm2', title: 'Track 2', url: 'https://a.test/2.mp3', folder: 'Ambient', card: 'Ambient', classifiers: [] },
        ],
        soundboardGroups: [],
        soundGroupParents: {},
        soundGroupMap: {},
        musicGroups: [],
        musicGroupParents: {},
        musicGroupMap: {},
        musicFolders: ['OST', 'Ambient'],
        musicClassifiers: ['Boss'],
        localizeScopeDirs: { 'group:Focus': '/music/focus' },
        activeFrontendGroup: 'Alerts',
        activeFrontendMusicGroup: 'Focus',
    };
    const windowObj = {
        EveAudioflixState: {
            ensure: () => state,
            update: (patch, reason) => { Object.assign(state, patch); saves.push(reason); },
        },
    };
    const ctx = vm.createContext({ window: windowObj, Date });
    loadFile(ctx, `${AF_DIR}/audioflix.state.schema.js`);
    loadFile(ctx, `${AF_DIR}/audioflix.state.groups.js`);
    loadFile(ctx, `${AF_DIR}/audioflix.bulk.js`);

    const groups = ctx.window.EveAudioflixStateGroups.create({
        ensure: () => state,
        text: (v, fb = '') => String(v ?? fb),
        scheduleSave: (r) => saves.push(r),
    });

    groups.addSoundboardGroup('Alerts');
    groups.toggleSoundGroup('s1', 'Alerts', true);
    assert.deepEqual([...state.soundGroupMap.s1], ['Alerts']);
    groups.removeSoundboardGroup('Alerts');
    assert.equal(state.soundGroupMap.s1, undefined);
    assert.equal(state.activeFrontendGroup, '');

    groups.addMusicGroup('Focus');
    groups.toggleMusicGroup('m1', 'Focus', true);
    groups.removeMusicGroup('Focus');
    assert.equal(state.music[0].localizations[0].source, 'manual:m1');
    assert.equal(state.localizeScopeDirs['song:m1'], '/music/focus');

    groups.updateItem('music', 'm2', { title: 'Track Two' });
    assert.equal(state.music[1].title, 'Track Two');
    groups.renameMusicFolder('OST', 'Soundtracks');
    assert.equal(state.music[0].folder, 'Soundtracks');

    const bulk = ctx.window.EveAudioflixBulk;
    assert.equal(bulk.applyMusicChanges([], {}).ok, false);
    assert.equal(bulk.applyMusicChanges(['m1'], { folderAction: 'set', folder: '' }).ok, false);
    const res = bulk.applyMusicChanges(['m1', 'm2'], {
        addGroups: ['Study'],
        addClassifiers: ['Calm'],
        removeClassifiers: ['Boss'],
        folderAction: 'set',
        folder: 'Mixed',
    });
    assert.equal(res.ok, true);
    assert.equal(res.changed, 2);
    assert.deepEqual([...bulk.musicFolders()], ['Mixed']);

    const replaced = bulk.replaceMusic([
        { id: 'm1', title: 'Kept', url: 'https://a.test/1.mp3' },
        { id: 'drop', title: 'NoUrl' },
    ]);
    assert.equal(replaced.ok, true);
    assert.equal(replaced.music.length, 1);
    assert.equal(state.musicGroupMap.m2, undefined);
});

test('audioflix.audio.url.widgets and audioflix.audio.bridge handle SoundCloud, Vimeo, PCM encoding, and timelines', async () => {
    const events = [];
    const progress = [];
    const statuses = [];
    const scHandlers = {};
    const vimeoHandlers = {};
    let scVol = null;
    let vimeoVol = null;
    let clock = 1000;
    const intervals = [];

    const windowObj = {
        performance: { now: () => clock },
        setInterval: (fn) => { intervals.push(fn); return intervals.length; },
        clearInterval: () => {},
        setTimeout: (fn) => { intervals.push(fn); return intervals.length; },
        clearTimeout: () => {},
        SC: {
            Widget: Object.assign(
                () => ({
                    bind: (ev, fn) => { scHandlers[ev] = fn; },
                    setVolume: (v) => { scVol = v; },
                    getDuration: (cb) => cb(120000),
                    play: () => {},
                }),
                { Events: { READY: 'ready', PLAY: 'play', PAUSE: 'pause', FINISH: 'finish', PLAY_PROGRESS: 'prog' } }
            ),
        },
        Vimeo: {
            Player: function VimeoPlayer() {
                this.on = (ev, fn) => { vimeoHandlers[ev] = fn; };
                this.ready = async () => {};
                this.setVolume = async (v) => { vimeoVol = v; };
                this.play = async () => {};
            },
        },
    };
    const ctx = vm.createContext({
        window: windowObj,
        document: { createElement: () => ({}) },
        btoa: (s) => Buffer.from(s, 'binary').toString('base64'),
        Int16Array,
        Uint8Array,
        setTimeout,
        clearTimeout,
    });
    loadFile(ctx, `${AF_DIR}/audioflix.audio.url.widgets.js`);
    loadFile(ctx, `${AF_DIR}/audioflix.audio.bridge.js`);

    const view = { active: null, playback: { paused: true, currentTime: 0, duration: 0 } };
    const widgets = ctx.window.EveAudioflixUrlWidgets.create({
        view,
        ensureStage: () => ({ appendChild() {} }),
        setStageStatus: (s) => statuses.push(s),
        emitPlayback: (m) => events.push(m),
        emitProgress: () => progress.push(view.playback.currentTime),
        loadScript: async () => {},
        SCRIPT_TIMEOUT_MS: 500,
    });

    const scPromise = widgets.playSoundCloud({ title: 'SC Track', url: 'https://soundcloud.com/a/b', volume: 0.6 });
    await new Promise((r) => setImmediate(r));
    scHandlers.ready();
    await scPromise;
    scHandlers.play();
    scHandlers.prog({ currentPosition: 30000 });
    scHandlers.pause();
    scHandlers.finish();
    assert.equal(scVol, 60);
    assert.equal(view.playback.duration, 120);
    assert.equal(view.playback.currentTime, 120);
    assert.ok(events.includes('Ended'));

    await widgets.playVimeo({ title: 'VM Track', url: 'https://vimeo.com/123', volume: 0.4 });
    vimeoHandlers.play();
    vimeoHandlers.timeupdate({ seconds: 15, duration: 60 });
    vimeoHandlers.ended();
    assert.equal(vimeoVol, 0.4);
    assert.equal(view.playback.currentTime, 60);
    assert.equal(statuses.length, 2);

    const bridge = ctx.window.EveAudioflixAudioBridge;
    const b64 = bridge.encodePcm(new Float32Array([0, 1.5, -1.5, 0.5]), 0, 4, 1);
    const decoded = Buffer.from(b64, 'base64');
    assert.equal(decoded.readInt16LE(0), 0);
    assert.equal(decoded.readInt16LE(2), 0x7fff);
    assert.equal(decoded.readInt16LE(4), -0x8000);

    const chunks = [];
    const streamBuf = { sampleRate: 1000, getChannelData: () => new Float32Array(10000).fill(0.5) };
    const stream = bridge.createStream({
        buffer: streamBuf,
        volume: 2,
        sendChunk: async (c) => { chunks.push(c); return true; },
        stopRemote: async () => {},
        onProgress() {},
    });
    assert.equal(await stream.ready, true);
    stream.setVolume(0.5);
    assert.ok(chunks.length >= 1);
    await stream.stop();

    let ended = false;
    const tl = bridge.createTimeline({ duration: 2, startAt: 0, onProgress() {}, onEnded: () => { ended = true; } });
    clock = 2000;
    assert.equal(tl.currentTime(), 1);
    clock = 3500;
    intervals.at(-1)();
    assert.equal(ended, true);
    tl.stop();
});
