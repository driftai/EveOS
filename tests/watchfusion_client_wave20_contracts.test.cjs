'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { makeMiniEl } = require('./helpers/mini_dom_harness.cjs');

const WF_DIR = path.resolve(__dirname, '../tools/WatchFusion/public/client');

function makeStorage(seed = {}) {
    const map = new Map(Object.entries(seed));
    return {
        get length() { return map.size; },
        key(i) { return [...map.keys()][i] ?? null; },
        getItem(k) { return map.has(k) ? map.get(k) : null; },
        setItem(k, v) { map.set(String(k), String(v)); },
        removeItem(k) { map.delete(k); },
    };
}

function makeDoc(ids = {}) {
    const byId = new Map();
    const root = makeMiniEl('html');
    const head = makeMiniEl('head');
    const body = makeMiniEl('body');
    root.append(head, body);
    const register = (id, tag = 'div', extra = {}) => {
        const node = makeMiniEl(tag, id, extra);
        byId.set(id, node);
        body.appendChild(node);
        return node;
    };
    for (const [id, spec] of Object.entries(ids)) {
        if (typeof spec === 'string') register(id, spec);
        else register(id, spec.tag || 'div', spec.extra || {});
    }
    const doc = {
        documentElement: root, head, body,
        getElementById: (id) => byId.get(id) || head.querySelector('#' + id) || body.querySelector('#' + id),
        querySelector: (sel) => body.querySelector(sel),
        querySelectorAll: (sel) => body.querySelectorAll(sel),
        createElement: (tag) => makeMiniEl(tag),
        createRange: () => ({ selectNode(n) { this.node = n; } }),
        execCommand: () => true,
        addEventListener: (t, fn) => body.addEventListener(t, fn),
        register,
    };
    return doc;
}

function loadClient(files, overrides = {}) {
    const doc = overrides.document || makeDoc();
    const statuses = [];
    const ctx = {
        console: { log() {}, warn() {}, error() {} },
        URL, Blob, Map, Set, Date, Math, JSON, Number, String, Array, Object, Promise, Error,
        performance: { now: () => Date.now() },
        location: { origin: 'http://127.0.0.1:4100', href: 'http://127.0.0.1:4100/' },
        localStorage: makeStorage({ a: '1' }),
        sessionStorage: makeStorage({ s: '2' }),
        document: doc,
        navigator: { userAgent: 'Mozilla/5.0 Desktop', maxTouchPoints: 0, clipboard: {} },
        matchMedia: () => ({ matches: false }),
        getSelection: () => ({ rangeCount: 0, removeAllRanges() {}, addRange() {} }),
        setTimeout: (fn) => { fn(); return 1; },
        clearTimeout() {},
        setInterval: () => 1,
        clearInterval() {},
        $: (id) => doc.getElementById(id),
        escapeHtml: (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])),
        apiUrl: (p) => `http://127.0.0.1:4100${p}`,
        setStatus: (msg) => statuses.push(msg),
        displayRoomLabel: () => 'Room Alpha',
        isHost: () => true,
        isNuvioViewClosed: () => false,
        updateLanCopyVisibility() {},
        updateSourceInputButton() {},
        ensurePlayer() {},
        applySoloSource(src) { ctx.state = { source: src, playback: null, members: [], messages: [] }; },
        command: async () => true,
        copyText: async () => true,
        setCopyButtonFeedback() {},
        render() { ctx._rendered = (ctx._rendered || 0) + 1; },
        saveSession() {},
        loadPlayerAudioPrefs: () => ({ volume: 80, muted: false }),
        storage: { set() {} },
        alert(msg) { ctx._alerts = (ctx._alerts || []).concat(msg); },
        state: { source: { kind: 'ready' }, playback: null, members: [], messages: [] },
        roomId: null, roomCode: null, joinCode: null, session: null, accountId: null,
        sourceInputDirty: false, ytPlayer: null, ytPlayerReady: false, pendingVideoId: null,
        mediaEventGuard: 0, primingPlayer: false, applyingRemote: false,
        mediaVideo: null, eventSource: null, remotePollTimer: null, pingTimer: null,
        isTryCloudflare: false, playerAudioPrefs: { volume: 70, muted: false },
        YT: { PlayerState: { PLAYING: 1, ENDED: 0 } },
        ...overrides,
    };
    ctx.window = ctx;
    ctx.globalThis = ctx;
    vm.createContext(ctx);
    for (const file of files) {
        const filename = path.join(WF_DIR, file);
        vm.runInContext(fs.readFileSync(filename, 'utf8'), ctx, { filename });
    }
    return { ctx, doc, statuses };
}

test('eveos-continuity-state captures, parks, and restores room/youtube/nuvio/voxel/media snapshots', async () => {
    const voxelVideo = {
        currentSrc: 'blob:http://127.0.0.1:4100/v1', currentTime: 12.5, duration: 100,
        paused: false, ended: false, playbackRate: 1.25, volume: 0.7, muted: false, readyState: 2,
        pause() { this.paused = true; }, play() { this.paused = false; return Promise.resolve(); },
        addEventListener() {},
    };
    const nuvioVideo = {
        currentSrc: 'http://127.0.0.1:4100/nuvio.mp4', currentTime: 4, duration: 50,
        paused: false, ended: false, playbackRate: 1, volume: 0.9, muted: false, readyState: 2,
        pause() { this.paused = true; }, play() { this.paused = false; return Promise.resolve(); },
        addEventListener() {},
    };
    const voxelDoc = makeDoc({
        clipTitle: { tag: 'span', extra: { textContent: 'DemoClip' } },
        heightSlider: { tag: 'input', extra: { value: '42' } },
        gapSlider: { tag: 'input', extra: { value: '5' } },
    });
    const fakeBlob = new Blob(['vox'], { type: 'video/mp4' });
    const loadedLive = [];
    const doc = makeDoc({
        findMediaPanel: { tag: 'div', extra: { hidden: false } },
        sourceInput: { tag: 'input', extra: { value: 'https://youtu.be/abc12345678' } },
        headerActions: { tag: 'div', extra: { hidden: false } },
        nuvioFrame: {
            tag: 'iframe',
            extra: {
                src: 'http://127.0.0.1:4100/nuvio/dist/index.html',
                contentWindow: { location: { href: 'http://127.0.0.1:4100/nuvio/dist/index.html#/watch/1', hash: '' } },
                contentDocument: { querySelectorAll: () => [nuvioVideo] },
            },
        },
        voxelVisionFrame: {
            tag: 'iframe',
            extra: {
                contentDocument: voxelDoc,
                contentWindow: {
                    URL: { createObjectURL: () => 'blob:http://127.0.0.1:4100/new-obj' },
                    app: {
                        video: voxelVideo, depthMode: 'live', sourceBlob: fakeBlob,
                        currentGridCols: 64, brightness: 1.1, contrast: 1.2,
                        lastSourceMediaInfo: { fps: 30 },
                        loadLiveMedia: async (u, t, opts) => loadedLive.push({ u, t, opts }),
                    },
                },
            },
        },
    });
    const ytCalls = [];
    const ytPlayer = {
        getPlayerState: () => 1, getVideoData: () => ({ video_id: 'abc12345678' }),
        getCurrentTime: () => 33, getPlaybackRate: () => 1.5, getVolume: () => 65, isMuted: () => false,
        setPlaybackRate: (r) => ytCalls.push(['rate', r]), setVolume: (v) => ytCalls.push(['vol', v]),
        unMute: () => ytCalls.push(['unmute']), mute: () => ytCalls.push(['mute']),
        seekTo: (t) => ytCalls.push(['seek', t]), playVideo: () => ytCalls.push(['play']),
        pauseVideo: () => ytCalls.push(['pause']),
    };
    let closedSse = false;
    const { ctx, statuses } = loadClient(['eveos-continuity-state.js'], {
        document: doc, roomId: 'r1', roomCode: 'ABCD', joinCode: 'ABCD', accountId: 'acc1',
        session: { memberId: 'm1' }, currentName: () => 'Drift',
        state: { source: { kind: 'youtube', videoId: 'abc12345678' }, playback: { position: 33 } },
        ytPlayer, ytPlayerReady: true,
        eventSource: { close() { closedSse = true; } },
        mediaVideo: { ...nuvioVideo, pause() { this.paused = true; } },
        join: async () => true,
        ensurePlayer(id) { ytCalls.push(['ensure', id]); },
    });

    const api = ctx.watchFusionContinuityState;
    const snap = await api.captureSnapshot({ includeBlob: true });
    assert.equal(snap.protocol, 1);
    assert.equal(snap.room.id, 'r1');
    assert.equal(snap.youtube.videoId, 'abc12345678');
    assert.equal(snap.nuvio.media.currentTime, 4);
    assert.equal(snap.voxel.title, 'DemoClip');
    assert.equal(snap.voxel.blob, fakeBlob);

    const emergency = api.captureEmergencySnapshot();
    assert.equal(emergency.voxel, null);
    assert.equal(emergency.room.name, 'Drift');

    api.parkCurrentOwner();
    assert.equal(closedSse, true);
    assert.equal(doc.documentElement.classList.contains('watchfusion-continuity-parked'), true);
    assert.equal(ctx.mediaVideo.paused, true);

    await assert.rejects(() => api.applySnapshot({ protocol: 99 }), /Unsupported/);
    await api.applySnapshot(snap, 'detached');
    assert.ok(ytCalls.some(([k, v]) => k === 'seek' && v === 33));
    assert.ok(statuses.some((s) => s.includes('Detached from EveOS')));

    // Also cover solo media, nuvio hash navigation, and voxelvision blob transfer.
    await api.applySnapshot({ ...snap, room: null, source: { kind: 'media', url: 'http://127.0.0.1:4100/m.mp4' } }, 'embedded');
    await api.applySnapshot({ ...snap, room: null, source: { kind: 'nuvio' }, nuvio: { href: 'http://127.0.0.1:4100/nuvio/dist/index.html#/new', media: { currentTime: 2, paused: true, playbackRate: 1, volume: 0.5, muted: true } } });
    assert.equal(doc.getElementById('nuvioFrame').contentWindow.location.hash, '#/new');
    voxelVideo.currentSrc = 'http://other/old.mp4';
    await api.applySnapshot({ ...snap, room: null, source: { kind: 'voxelvision' } });
    assert.equal(loadedLive.length, 1);
    assert.equal(loadedLive[0].t, 'DemoClip');
});

test('render.js reconciles media, members, chat append/copy, image preview eviction, and room modes', async () => {
    const doc = makeDoc({
        playerHost: 'div', nuvioToolbar: 'div', nuvioFrame: 'iframe',
        voxelVisionToolbar: 'div', voxelVisionFrame: 'iframe',
        partyPanel: 'div', findMediaPanel: { tag: 'div', extra: { hidden: true } },
        roomSplitter: 'div', partyDetails: 'div', startPartyBtn: 'button', openRoomBtn: 'button',
        roomPill: 'button', hostBadge: 'span', leaveRoomBtn: 'button', deleteRoomBtn: 'button',
        syncBtn: 'button', copyBtn: 'button', soloEmptyState: 'div', mediaStage: 'div',
        unloadMediaBtn: 'button', roomIdleOptions: 'details', roomReconnectSettings: 'details',
        roomReconnectResult: 'div', roomReconnectRequirements: 'div', player: 'div',
        sourceInput: 'input', sourceModeLabel: 'span', mediaMeta: 'span',
        members: 'div', chat: {
            tag: 'div',
            extra: {
                scrollHeight: 200, scrollTop: 180, clientHeight: 40,
                insertAdjacentHTML(_pos, html) { this.innerHTML += html; },
            },
        },
    });
    const shell = makeMiniEl('div', '', { className: 'watch-shell' });
    const statusRow = makeMiniEl('div', '', { className: 'media-status-row' });
    const tabNuvio = makeMiniEl('button', 'shortcutNuvioBtn', { className: 'source-tab' });
    const tabResolve = makeMiniEl('button', 'resolveTabBtn', { className: 'source-tab' });
    doc.body.append(shell, statusRow, tabNuvio, tabResolve);

    const revoked = [];
    const providerLoads = [];
    const transfers = [];
    const clipboardWrites = [];
    const { ctx, statuses } = loadClient(['render.js'], {
        document: doc,
        URL: { createObjectURL: (f) => `blob://img/${f.name}`, revokeObjectURL: (u) => revoked.push(u) },
        ClipboardItem: class { constructor(data) { this.data = data; } },
        navigator: {
            userAgent: 'Mozilla/5.0 Desktop', maxTouchPoints: 0,
            clipboard: { write: async (items) => clipboardWrites.push(items) },
        },
        fetch: async (url) => ({ ok: true, blob: async () => ({ type: 'image/png', url }) }),
        roomId: 'room-1', joinCode: 'JOIN1', session: { memberId: 'm1' },
        command: async (cmd, payload) => { transfers.push([cmd, payload]); return true; },
        watchPartyProviders: {
            find: (src) => ({ load: async (s) => { providerLoads.push(s.kind); } }),
        },
        state: {
            hostId: 'm1', linkedSourceActive: true,
            source: { kind: 'media', url: 'http://127.0.0.1:4100/v.mp4', title: 'Clip', server: 'Local', audio: 'en', type: 'mp4' },
            members: [{ id: 'm1', name: 'Host', isOwner: true }, { id: 'm2', name: 'Guest', isOwner: false }],
            messages: [{ id: 'msg1', name: 'Host', text: 'hello', attachment: { id: 'att1', url: '/api/img/1', name: 'shot.png' } }],
        },
    });

    // Room media render + member transfer click + chat copy actions
    ctx.render();
    assert.equal(doc.getElementById('roomPill').textContent, 'Room Alpha');
    assert.equal(doc.getElementById('sourceModeLabel').textContent, 'External media');
    assert.equal(providerLoads[0], 'media');
    assert.match(doc.getElementById('roomReconnectRequirements').textContent, /Linked room/);

    const transferBtn = doc.getElementById('members').querySelector('[data-transfer-host]');
    assert.ok(transferBtn);
    transferBtn.click();
    assert.deepEqual(JSON.parse(JSON.stringify(transfers)), [['transfer-host', { targetMemberId: 'm2' }]]);

    // Image preview ring buffer evicts oldest beyond 6 entries
    for (let i = 1; i <= 7; i += 1) {
        assert.equal(ctx.watchFusionRoomImages.remember({ id: `img${i}` }, { name: `f${i}` }), true);
    }
    assert.deepEqual(revoked, ['blob://img/f1']);
    assert.equal(ctx.roomImageUrl({ id: 'img7', url: '/x' }), 'blob://img/f7');
    assert.match(ctx.roomImageUrl({ id: 'none', url: '/api/img' }), /memberId=m1/);

    // Copy text & image via chat click delegation
    const copyMsgBtn = doc.getElementById('chat').querySelector('[data-copy-message]');
    copyMsgBtn.click();
    await new Promise((r) => setTimeout(r, 10));
    assert.ok(statuses.includes('Message copied'));

    const copyImgBtn = doc.getElementById('chat').querySelector('[data-copy-image]');
    copyImgBtn.click();
    await new Promise((r) => setTimeout(r, 10));
    assert.equal(clipboardWrites.length, 1);

    // Append message path + Nuvio + VoxelVision + Audioflix live modes
    ctx.state.messages.push({ id: 'msg2', name: 'Guest', text: 'second' });
    ctx.state.source = { kind: 'nuvio', title: 'Nuvio Show' };
    ctx.render();
    assert.equal(doc.getElementById('sourceModeLabel').textContent, 'Nuvio');
    assert.equal(tabNuvio.classList.contains('active'), true);

    ctx.state.source = { kind: 'live', mode: 'audioflix' };
    ctx.render();
    assert.equal(shell.classList.contains('audio-only-live'), true);
});

test('nuvio-adapter registers provider, manages frame bridges, toolbar actions, and host/solo mode switch', async () => {
    const innerDoc = makeDoc();
    const innerEvents = [];
    innerDoc.body.addEventListener('keydown', (e) => innerEvents.push('down:' + e.key));
    innerDoc.body.addEventListener('keyup', (e) => innerEvents.push('up:' + e.key));
    let reloaded = 0;
    const innerWin = {
        KeyboardEvent: class { constructor(type, opts) { Object.assign(this, { type }, opts); } },
        location: { reload() { reloaded += 1; } },
        focus() {},
    };
    const doc = makeDoc({
        playerHost: 'div', nuvioToolbar: 'div', voxelVisionFrame: 'iframe', voxelVisionToolbar: 'div',
        findMediaPanel: { tag: 'div', extra: { hidden: false } },
        sourceModeLabel: 'span', sourceInput: { tag: 'input', extra: { value: 'nuvio://home' } },
        player: 'div', nuvioBackBtn: 'button', nuvioHomeBtn: 'button',
        nuvioReloadBtn: 'button', nuvioFullBtn: 'button', nuvioCloseBtn: 'button',
    });
    const tabNuvio = makeMiniEl('button', 'shortcutNuvioBtn', { className: 'source-tab' });
    doc.body.appendChild(tabNuvio);

    const registered = [];
    const fetchCalls = [];
    const { ctx, statuses } = loadClient(['nuvio-adapter.js'], {
        document: doc,
        watchPartyProviders: { register: (p) => registered.push(p) },
        fetch: async (url, init) => {
            fetchCalls.push({ url, init });
            return { ok: true, json: async () => ({ state: { source: { kind: 'nuvio', url: 'nuvio://home' } } }) };
        },
        applyIncomingRoomState: (next) => { ctx.state = next; return true; },
    });

    assert.equal(registered.length, 1);
    assert.equal(registered[0].supports({ kind: 'nuvio' }), true);
    assert.equal(registered[0].supports({ kind: 'youtube' }), false);

    // Load Nuvio frame and trigger onload bridges
    await registered[0].load({ kind: 'nuvio', entryUrl: '/nuvio/dist/index.html', url: 'nuvio://home' });
    const frame = doc.getElementById('nuvioFrame');
    assert.ok(frame);
    frame.contentDocument = innerDoc;
    frame.contentWindow = innerWin;
    frame.onload();
    assert.equal(frame.dataset.watchFusionNuvioReady, '1');
    assert.ok(innerDoc.getElementById('__watchfusion_nuvio_compat'));
    assert.equal(innerDoc.documentElement.classList.contains('watchfusion-nuvio'), true);

    // Toolbar Back (fallback Escape keydown/keyup), Home, Reload, Close
    doc.getElementById('nuvioBackBtn').click();
    assert.deepEqual(innerEvents, ['down:Escape', 'up:Escape']);
    doc.getElementById('nuvioHomeBtn').click();
    assert.match(frame.src, /\/nuvio\/dist\/index\.html$/);
    doc.getElementById('nuvioReloadBtn').click();
    assert.equal(reloaded, 1);
    doc.getElementById('nuvioCloseBtn').click();
    assert.equal(frame.hidden, true);
    assert.ok(statuses.some((s) => s.includes('Nuvio closed')));

    // openNuvioBrowserMode in solo mode, room non-host guard, and room host POST
    ctx.openNuvioBrowserMode();
    assert.equal(ctx.state.source.kind, 'nuvio');

    ctx.roomId = 'r9';
    ctx.session = { memberId: 'm9' };
    ctx.isHost = () => false;
    ctx.openNuvioBrowserMode();
    assert.match(ctx._alerts[0], /Only the host/);

    ctx.isHost = () => true;
    await ctx.openNuvioBrowserMode();
    assert.equal(fetchCalls.length, 1);
    assert.match(fetchCalls[0].url, /\/api\/rooms\/r9\/media-source$/);
});
