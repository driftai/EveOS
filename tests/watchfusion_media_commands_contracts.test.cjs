'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const WF = 'tools/WatchFusion/public/client';

function makeDomNode(tag = 'div', id = '') {
    const attrs = new Map();
    const listeners = Object.create(null);
    const node = {
        tagName: tag.toUpperCase(), id, src: '', controls: false, playsInline: false, preload: '',
        readyState: 4, currentTime: 0, duration: 120, playbackRate: 1, volume: 1, muted: false,
        paused: true, ended: false, seeking: false, hidden: false, style: {}, dataset: Object.create(null),
        children: [], parentElement: null,
        setAttribute(k, v) { attrs.set(String(k), String(v)); },
        getAttribute(k) { return attrs.has(String(k)) ? attrs.get(String(k)) : null; },
        removeAttribute(k) { attrs.delete(String(k)); if (k === 'src') this.src = ''; },
        addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
        removeEventListener(type, fn) { if (listeners[type]) listeners[type] = listeners[type].filter((x) => x !== fn); },
        emit(type, ev = {}) { for (const fn of [...(listeners[type] || [])]) fn(ev); },
        appendChild(c) { c.parentElement = this; this.children.push(c); return c; },
        prepend(c) { c.parentElement = this; this.children.unshift(c); return c; },
        remove() { this._removed = true; if (this.parentElement) this.parentElement.children = this.parentElement.children.filter((x) => x !== this); },
        contains(n) { return n === this || this.children.some((c) => c === n || c.contains?.(n)); },
        querySelectorAll(sel) {
            if (sel === 'track[data-watchparty]') return this.children.filter((c) => c.tagName === 'TRACK' && c.dataset.watchparty);
            return [];
        },
        canPlayType(mime) { return this._canPlay?.(mime) || ''; },
        play() { this.paused = false; this._playCalls = (this._playCalls || 0) + 1; return Promise.resolve(); },
        pause() { this.paused = true; this._pauseCalls = (this._pauseCalls || 0) + 1; },
        load() { this._loadCalls = (this._loadCalls || 0) + 1; },
    };
    return node;
}

function loadScript(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

test('WatchFusion media-player loads HLS/direct streams, recovers fatal HLS errors, syncs drift, and forwards host controls', async () => {
    const host = makeDomNode('div', 'playerHost');
    const head = makeDomNode('head', 'head');
    const statuses = [];
    const commands = [];
    const linkedControls = [];
    const audioPublished = [];
    const stored = new Map();
    const intervals = [];
    const docListeners = Object.create(null);
    let perfNow = 5000;
    let serverNow = 100000;
    let hlsInstances = [];
    let isHostFlag = false;
    let followsFlag = true;
    let linkedActive = false;

    class FakeHls {
        constructor(cfg) {
            this.cfg = cfg;
            this.handlers = Object.create(null);
            this.loadedUrl = '';
            this.startLoads = 0;
            this.mediaRecoveries = 0;
            this.destroyed = false;
            hlsInstances.push(this);
        }
        static isSupported() { return true; }
        on(ev, fn) { (this.handlers[ev] = this.handlers[ev] || []).push(fn); }
        loadSource(url) { this.loadedUrl = url; }
        attachMedia(v) { this.video = v; }
        startLoad() { this.startLoads += 1; }
        recoverMediaError() { this.mediaRecoveries += 1; }
        destroy() { this.destroyed = true; }
    }
    FakeHls.Events = { ERROR: 'hlsError', MANIFEST_PARSED: 'manifestParsed' };
    FakeHls.ErrorTypes = { NETWORK_ERROR: 'networkError', MEDIA_ERROR: 'mediaError' };

    const win = {
        location: { host: '127.0.0.1:9999', origin: 'http://127.0.0.1:9999' },
        Hls: FakeHls,
        watchFusionYoutubeLayout: { deactivate() {} },
        watchFusionPresentation: { adjustmentMs: () => 50 },
        watchFusionPlayout: { position: (p) => p, sourceBuffering: () => false, precision: () => 0.05 },
        watchFusionLinkedTab: {
            active: () => linkedActive,
            applying: () => false,
            suppressPlaybackEcho() {},
            control: (action, value) => linkedControls.push({ action, value }),
        },
        WatchFusionLinkedPlaybackSync: {
            createMediaConvergence: () => ({
                reset() {},
                rate: (base, drift) => base + (drift > 0.1 ? 0.05 : drift < -0.1 ? -0.05 : 0),
            }),
            mediaPlan: (meta, current) => ({
                target: meta.currentTime ?? current,
                seek: Math.abs((meta.currentTime ?? current) - current) > 1,
                rate: meta.rate || 1,
                paused: !!meta.paused,
            }),
        },
    };
    const doc = {
        head,
        visibilityState: 'visible',
        contains: (n) => host.contains(n),
        createElement: (tag) => makeDomNode(tag),
        querySelector: (sel) => (sel === '.player.panel' ? host : null),
        addEventListener(type, fn) { (docListeners[type] = docListeners[type] || []).push(fn); },
    };
    const ctx = vm.createContext({
        window: win,
        document: doc,
        performance: { now: () => perfNow },
        setInterval: (fn) => { intervals.push(fn); return intervals.length; },
        clearInterval() {},
        setTimeout: (fn) => { fn(); return 1; },
        clearTimeout() {},
        $: (id) => (id === 'playerHost' ? host : null),
        roomId: 'ROOM-M1',
        state: {
            source: { kind: 'media', url: 'https://cdn.example.com/stream.m3u8', title: 'Episode 1', provider: 'youtube-direct', subtitles: [{ file: 'https://cdn.example.com/en.vtt', label: 'EN' }, { file: 'javascript:bad' }] },
            playback: { position: 20, paused: false, ended: false, rate: 1, updatedAt: 1, projectedAt: 100000 },
            serverTime: 100000,
        },
        speakerTiming: null,
        playerAudioPrefs: { volume: 80, muted: false },
        PLAYER_AUDIO_PREFS_KEY: 'wf_audio',
        roomAudioGuardUntil: 0,
        storage: { set: (k, v) => stored.set(k, v) },
        estimatedServerNow: () => serverNow,
        apiUrl: (u) => `http://127.0.0.1:9999${u}`,
        setStatus: (msg) => statuses.push(msg),
        isHost: () => isHostFlag,
        followsRoomPlayback: () => followsFlag,
        authoritativeRoomAudio: () => ({ volume: 65, muted: false }),
        publishRoomAudioState: (v, m) => audioPublished.push({ v, m }),
        command: (type, payload) => commands.push({ type, payload }),
        ytPlayer: { destroy() {} },
        ytPlayerReady: true,
    });
    loadScript(ctx, `${WF}/media-player.js`);

    assert.equal(ctx.isMediaSource(), true);
    assert.equal(ctx.isMediaSource({ kind: 'youtube', url: 'x' }), false);

    // Proxy URL fallback to miruro when referer is missing or blocked host
    const proxied = ctx.resolvePlayableStreamUrl({ url: 'https://cdn.example.com/v.m3u8', referer: 'https://x.watami.win/embed' });
    assert.ok(proxied.includes('/api/media/stream?url=') && proxied.includes(encodeURIComponent('https://www.miruro.ru/')));
    assert.equal(ctx.resolvePlayableStreamUrl({ url: '/local/video.mp4' }), '/local/video.mp4');

    // Deduplicated ensureMediaSource loads HLS, installs only https tracks, and applies room audio
    const [ok1, ok2] = await Promise.all([
        win.mediaPlayback.ensureSource(ctx.state.source),
        win.mediaPlayback.ensureSource(ctx.state.source),
    ]);
    assert.equal(ok1, true);
    assert.equal(ok2, true);
    assert.equal(hlsInstances.length, 1);
    assert.equal(hlsInstances[0].cfg.maxBufferLength, 60);
    assert.equal(host.children[0].querySelectorAll('track[data-watchparty]').length, 1);

    // Fatal HLS network/media recovery respects retry cap of 2
    const errFn = hlsInstances[0].handlers[FakeHls.Events.ERROR][0];
    errFn(null, { fatal: true, type: FakeHls.ErrorTypes.NETWORK_ERROR });
    errFn(null, { fatal: true, type: FakeHls.ErrorTypes.NETWORK_ERROR });
    errFn(null, { fatal: true, type: FakeHls.ErrorTypes.NETWORK_ERROR });
    errFn(null, { fatal: true, type: FakeHls.ErrorTypes.MEDIA_ERROR });
    assert.equal(hlsInstances[0].startLoads, 2);
    assert.equal(hlsInstances[0].mediaRecoveries, 1);
    assert.ok(statuses.some((s) => s.includes('HLS error:')));

    // Manifest parsed resets counters; viewer sync seeks on large drift, clears mediaSeek when aligned, rate-corrects on small drift, pauses on room pause
    hlsInstances[0].handlers[FakeHls.Events.MANIFEST_PARSED][0]();
    const video = host.children[0];
    video.currentTime = 5;
    serverNow = 105000; // target ~24.95s -> large drift seek
    win.mediaPlayback.sync();
    assert.ok(video.currentTime > 24);
    win.mediaPlayback.sync(); // drift < 0.25 clears pending mediaSeek
    video.currentTime = 24.6;
    win.mediaPlayback.sync();
    assert.ok(video.playbackRate > 1);
    ctx.state.playback.paused = true;
    win.mediaPlayback.sync({ force: true });
    assert.equal(video.paused, true);

    // Viewer terminal replay when room is still playing
    ctx.state.playback = { position: 30, paused: false, ended: false, rate: 1, updatedAt: 2, projectedAt: 105000 };
    video.ended = true;
    video.paused = true;
    win.mediaPlayback.sync();
    assert.equal(video.paused, false);

    // Restore playback and followAttachedMedia
    assert.equal(await win.mediaPlayback.restore({ position: 12, paused: true }), true);
    assert.equal(video.currentTime, 12);
    assert.equal(win.mediaPlayback.followAttached({ currentTime: 40, rate: 1.25, volume: 0.5, paused: false }), true);
    assert.equal(video.currentTime, 40);
    assert.equal(video.playbackRate, 1.25);

    // Host media events emit room commands; attached linked-tab routes to linkedControls
    isHostFlag = true;
    followsFlag = false;
    perfNow += 2000;
    video.ended = false;
    video.paused = false;
    video.emit('play');
    video.emit('pause');
    video.emit('seeked');
    video.emit('ratechange');
    video.emit('volumechange');
    video.emit('ended');
    assert.deepEqual(commands.map((c) => c.type), ['play', 'pause', 'seek', 'rate', 'pause']);
    assert.equal(commands[4].payload.ended, true);
    assert.equal(audioPublished.length, 1);

    linkedActive = true;
    perfNow += 1000;
    video.emit('play');
    video.emit('volumechange');
    assert.ok(linkedControls.some((c) => c.action === 'play'));
    assert.ok(linkedControls.some((c) => c.action === 'volume'));

    // Direct mp4 load & clear
    await win.mediaPlayback.ensureSource({ kind: 'media', url: 'http://127.0.0.1:9999/clip.mp4', title: 'MP4' });
    assert.equal(hlsInstances[0].destroyed, true);
    win.mediaPlayback.clear();
    assert.equal(win.mediaPlayback.position(), 0);
});

test('WatchFusion commands handles YT player creation, errors, host/linked transitions, viewer playback, and followAttachedYouTube', async () => {
    const statuses = [];
    const commands = [];
    const linkedControls = [];
    const syncCalls = [];
    const logs = [];
    const terminals = [];
    const originFailures = [];
    let stabilizeCalls = 0;
    let perfNow = 1000;
    let isHostFlag = true;
    let followsFlag = false;
    let linkedActive = false;
    let lastYtCfg = null;
    let lastPlayer = null;
    const timeouts = [];

    class FakeYTPlayer {
        constructor(_el, cfg) {
            lastYtCfg = cfg;
            lastPlayer = this;
            this.videoId = cfg.videoId; this.playerState = 1; this.time = 10; this.duration = 200;
            this.rate = 1; this.volume = 80; this.muted = false; this.seeks = []; this.plays = 0; this.pauses = 0;
        }
        getIframe() { return { style: {}, hidden: true, setAttribute() {} }; }
        getVideoData() { return { video_id: this.videoId }; }
        getPlayerState() { return this.playerState; }
        getCurrentTime() { return this.time; }
        getDuration() { return this.duration; }
        getPlaybackRate() { return this.rate; }
        setPlaybackRate(r) { this.rate = r; }
        getVolume() { return this.volume; }
        setVolume(v) { this.volume = v; }
        isMuted() { return this.muted; }
        mute() { this.muted = true; }
        cueVideoById(id) { this.videoId = id; }
        loadVideoById(id) { this.videoId = id; }
        seekTo(t) { this.seeks.push(t); this.time = t; }
        playVideo() { this.plays += 1; this.playerState = 1; }
        pauseVideo() { this.pauses += 1; this.playerState = 2; }
    }

    const YT = { Player: FakeYTPlayer, PlayerState: { ENDED: 0, PLAYING: 1, PAUSED: 2, BUFFERING: 3 } };
    const win = {
        YT,
        location: { origin: 'http://127.0.0.1:8765', hostname: '127.0.0.1' },
        watchFusionYoutubeLayout: { refresh() {} },
        watchFusionRoomSyncLog: { note: (k, d) => logs.push({ k, d }) },
        WatchFusionRoomAudioUnlock: { autoplayBlocked() {} },
        WatchFusionLinkedAcquisition: { terminal: (k) => terminals.push(k), holding: () => false, observe: () => false },
        watchFusionEveBridge: { originFailure: (c) => originFailures.push(c) },
        watchFusionYoutubeStability: { stabilize: () => { stabilizeCalls += 1; }, observe: () => false },
        watchFusionLinkedTab: {
            active: () => linkedActive,
            applying: () => false,
            setApplying() {},
            suppressPlaybackEcho() {},
            pendingControl: () => false,
            metadata: () => ({ paused: true, currentTime: 10 }),
            control: (a, v) => linkedControls.push({ a, v }),
        },
        WatchFusionLinkedPlaybackSync: {
            positionJumped: (p, prev) => !!prev && Math.abs(p - prev.position) > 2,
            youtubePlan: (meta, st, cur) => ({ seek: Math.abs(meta.currentTime - cur) > 1, target: meta.currentTime, pause: !!meta.paused, play: !meta.paused && st !== 1 }),
        },
        WatchFusionPlaylistContinuity: { guardPreviewEvent: () => false },
        applyAdaptiveViewerSync: (...args) => syncCalls.push(args),
    };
    const ctx = vm.createContext({
        window: win,
        location: win.location,
        document: { hidden: false },
        YT,
        performance: { now: () => perfNow },
        Date,
        setTimeout: (fn) => { timeouts.push(fn); return timeouts.length; },
        clearTimeout() {},
        setInterval: () => 1,
        clearInterval() {},
        roomId: 'ROOM-YT',
        state: {
            source: { videoId: 'abc12345678' },
            playback: { position: 15, paused: false, ended: false, rate: 1 },
            presentationEpoch: 1,
            playoutSegment: 1,
            linkedSourceActive: false,
            roomAudioPinned: false,
        },
        pendingVideoId: '',
        ytPlayer: null,
        ytPlayerReady: false,
        playerPrimed: false,
        playerInitializing: false,
        primingPlayer: false,
        applyingRemote: false,
        autoplayWasBlocked: false,
        userGesturePrimeUsed: false,
        suppressAudioPersistence: false,
        showYouTubePlayer() {},
        continueLinkedViewerTrack: () => false,
        loadYouTubeApi: () => Promise.resolve(),
        installUserGesturePrime() {},
        applyRoomAudioState: () => true,
        restorePlayerAudioPrefs() {},
        observeYouTubeAudio() {},
        estimatedServerNow: () => 10000,
        isHost: () => isHostFlag,
        followsRoomPlayback: () => followsFlag,
        setStatus: (s) => statuses.push(s),
        command: (type, payload) => commands.push({ type, payload }),
    });
    loadScript(ctx, `${WF}/commands.js`);

    // 1. ensurePlayer creates YT.Player and triggers onReady + autoplayBlocked + error handling
    ctx.ensurePlayer('abc12345678');
    await new Promise((r) => setImmediate(r));
    assert.ok(lastPlayer && lastYtCfg);
    lastPlayer.playerState = YT.PlayerState.PAUSED;
    lastYtCfg.events.onAutoplayBlocked({ target: lastPlayer });
    assert.equal(ctx.autoplayWasBlocked, true);
    assert.ok(terminals.includes('autoplay-blocked'));

    // Error codes 2, 5, 100, 101 (unlinked stabilize), 153 (linked fallback origin)
    ctx.onYouTubeError({ target: lastPlayer, data: 2 });
    ctx.onYouTubeError({ target: lastPlayer, data: 5 });
    ctx.onYouTubeError({ target: lastPlayer, data: 100 });
    ctx.onYouTubeError({ target: lastPlayer, data: 101 });
    assert.equal(stabilizeCalls, 1);
    linkedActive = true;
    ctx.onYouTubeError({ target: lastPlayer, data: 153 });
    assert.deepEqual(originFailures, [153]);
    linkedActive = false;

    // 2. Host state/rate/volume transitions emit commands and replay from ENDED resets to 0
    ctx.ytPlayerReady = true;
    ctx.playerInitializing = false;
    ctx.primingPlayer = false;
    ctx.applyingRemote = false;
    ctx.onYouTubeStateChange({ target: lastPlayer, data: YT.PlayerState.PAUSED });
    ctx.state.playback.ended = true;
    ctx.onYouTubeStateChange({ target: lastPlayer, data: YT.PlayerState.PLAYING });
    ctx.state.playback.ended = false;
    ctx.onYouTubeStateChange({ target: lastPlayer, data: YT.PlayerState.ENDED });
    ctx.onYouTubeRateChange({ target: lastPlayer });
    assert.deepEqual(commands.map((c) => c.type), ['pause', 'play', 'pause', 'rate']);
    assert.equal(commands[1].payload.position, 0);
    assert.equal(commands[2].payload.ended, true);

    // 3. hostPlaybackEventAllowed accepts contradictory transitions during applyingRemote, ignores echoes
    ctx.applyingRemote = true;
    ctx.state.playback.paused = true;
    assert.equal(ctx.hostPlaybackEventAllowed(YT.PlayerState.PLAYING), true);
    assert.equal(ctx.hostPlaybackEventAllowed(YT.PlayerState.PAUSED), false);
    ctx.applyingRemote = false;

    // 4. Linked-tab forwarding (state, rate, volume with roomAudioPinned protection)
    linkedActive = true;
    ctx.onYouTubeStateChange({ target: lastPlayer, data: YT.PlayerState.PLAYING });
    ctx.onYouTubeRateChange({ target: lastPlayer });
    ctx.onYouTubeVolumeChange({ target: lastPlayer });
    assert.ok(linkedControls.some((c) => c.a === 'play'));
    assert.ok(linkedControls.some((c) => c.a === 'rate'));
    assert.ok(linkedControls.some((c) => c.a === 'volume'));
    ctx.state.roomAudioPinned = true;
    const prevLen = linkedControls.length;
    ctx.onYouTubeVolumeChange({ target: lastPlayer });
    assert.equal(linkedControls.length, prevLen);
    linkedActive = false;

    // 5. Viewer syncHydratedPlayer, requestViewerPlayback muted retry, and followAttachedYouTube
    isHostFlag = false;
    followsFlag = true;
    ctx.state.playback.paused = false;
    ctx.state.playback.ended = false;
    lastPlayer.playerState = YT.PlayerState.PAUSED;
    ctx.requestViewerPlayback();
    assert.ok(timeouts.length > 0);
    timeouts.pop()();
    assert.equal(ctx.syncHydratedPlayer('abc12345678'), true);
    assert.ok(syncCalls.length >= 1);

    assert.equal(win.watchFusionYoutubeFollow({ currentTime: 55, rate: 1.5, volume: 0.4, paused: false, sampledAt: Date.now() }, { force: true }), true);
    assert.equal(lastPlayer.seeks.at(-1), 55);
    assert.equal(lastPlayer.rate, 1.5);
    assert.equal(lastPlayer.volume, 40);
});
