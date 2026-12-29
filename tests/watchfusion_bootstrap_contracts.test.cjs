'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function makeEl(id = '', tag = 'div') {
    const listeners = Object.create(null);
    const classes = new Set();
    const attrs = new Map();
    return {
        id, tagName: tag.toUpperCase(), value: '', hidden: false, disabled: false, textContent: '', title: '',
        files: [], form: null,
        classList: {
            toggle(c, f) { const n = f === undefined ? !classes.has(c) : !!f; n ? classes.add(c) : classes.delete(c); return n; },
            contains: (c) => classes.has(c),
        },
        setAttribute(k, v) { attrs.set(k, String(v)); },
        getAttribute(k) { return attrs.get(k) ?? null; },
        addEventListener(t, fn) { (listeners[t] = listeners[t] || []).push(fn); },
        emit(t, ev = {}) { for (const fn of listeners[t] || []) fn({ currentTarget: this, preventDefault() {}, ...ev }); },
        click() { this._clicked = (this._clicked || 0) + 1; this.onclick?.(); this.emit('click'); },
        focus() { this._focused = true; },
        querySelector: () => ({ disabled: false, replaceChildren() {} }),
    };
}

test('WatchFusion bootstrap runs room commands, solo/promote/unload flows, chat/image sends, header state, and beforeunload beacon', async () => {
    const els = Object.create(null);
    for (const id of [
        'mediaStage', 'partyDetails', 'partyPanel', 'syncBtn', 'copyBtn', 'leaveRoomBtn', 'deleteRoomBtn',
        'createBtn', 'joinBtn', 'nameInput', 'roomInput', 'loadBtn', 'sourceInput', 'roomReconnectDeviceBtn',
        'roomReconnectResult', 'findMediaPanel', 'soloEmptyState', 'resolveTabBtn', 'sourceModeLabel',
        'shortcutNuvioBtn', 'shortcutVoxelVisionBtn', 'livePairHelp', 'closeFindMediaBtn', 'unloadMediaBtn',
        'roomPill', 'copyLanBtn', 'chatInput', 'chatForm', 'chatImageBtn', 'chatImageInput',
        'headerActions', 'headerToggleBtn', 'startPartyBtn', 'openRoomBtn', 'closeLobbyBtn', 'lobby',
    ]) els[id] = makeEl(id);

    const ls = new Map();
    const statuses = [];
    const alerts = [];
    const fetches = [];
    const beacons = [];
    const renders = [];
    const joined = [];
    const left = [];
    const winListeners = Object.create(null);
    let nuvioOpened = 0;
    let voxelOpened = 0;
    let mediaCleared = 0;
    let synced = 0;
    let resolverCalls = [];

    const win = {
        watchPartyClock: { serverAt: (t) => t + 10 },
        watchFusionLinkedTab: { active: () => false, stop: async () => {}, promoteToRoom: async () => {} },
        watchFusionMediaResolver: { resolve: async (args) => resolverCalls.push(args) },
        watchPartyProviders: { unload: async () => {} },
        mediaPlayback: { clear: () => { mediaCleared += 1; }, sync: () => { synced += 1; } },
        watchFusionYoutubeLayout: { deactivate() {}, captureReload() {} },
        watchFusionYoutubeStability: { reset() {} },
        watchFusionRoomImages: { remember() {} },
        watchFusionLive: { share: async () => {} },
        WatchFusionRoomUpdate: { shouldSuppressLeave: () => false },
        watchFusionEveContinuity: { shouldSuppressLeave: () => false },
        addEventListener: (t, fn) => { (winListeners[t] = winListeners[t] || []).push(fn); },
    };

    const ctx = vm.createContext({
        window: win,
        document: {
            visibilityState: 'visible',
            body: { classList: { toggle() {} } },
            createTextNode: (t) => ({ textContent: t }),
            querySelectorAll: () => [els.resolveTabBtn],
        },
        navigator: { sendBeacon: (url, blob) => beacons.push({ url, blob }) },
        Blob: function FakeBlob(parts) { this.parts = parts; },
        localStorage: { getItem: (k) => ls.get(k) ?? null, setItem: (k, v) => ls.set(k, String(v)) },
        $: (id) => els[id] || null,
        lobby: els.lobby,
        roomId: 'ROOM1',
        session: { memberId: 'mem-1', publicId: 'pub-1' },
        accountId: 'acc-1',
        state: { source: { kind: 'media', url: 'https://cdn/a.mp4' }, playback: { paused: false, position: 10 }, members: [], messages: [] },
        mediaVideo: { currentTime: 42 },
        ytPlayer: { getCurrentTime: () => 5, stopVideo() {} },
        pendingVideoId: null,
        playerInitializing: false,
        sourceInputDirty: false,
        networkInfoReady: Promise.resolve(true),
        eventSource: { close() {} },
        remotePollTimer: 0,
        pingTimer: 0,
        Date,
        setTimeout: () => 1,
        clearTimeout() {},
        clearInterval() {},
        apiUrl: (u) => `http://127.0.0.1:9087${u}`,
        setStatus: (m) => statuses.push(m),
        alert: (m) => alerts.push(m),
        confirm: () => true,
        isHost: () => true,
        makeRoomId: () => 'NEWROOM',
        currentName: () => 'Drift',
        setName() {},
        roomFromUrl: () => '',
        loadNetworkInfo: async () => true,
        updateServerClock() {},
        playbackAuthorityKey: () => 'auth-1',
        applyIncomingRoomState: () => true,
        syncPlaybackForAuthorityChange() {},
        render: () => renders.push(1),
        join: async (id, name) => { joined.push({ id, name }); ctx.roomId = id; },
        leaveRoom: (msg) => left.push(msg),
        resumeRoomSession: async () => true,
        openNuvioBrowserMode: () => { nuvioOpened += 1; },
        openVoxelVisionMode: () => { voxelOpened += 1; },
        syncPlayer: () => { synced += 1; },
        shareRoomLink: () => 'http://127.0.0.1:9087/?room=ROOM1',
        lanRoomLink: () => 'http://192.168.1.5:9087/?room=ROOM1',
        copyText: async () => true,
        setCopyButtonFeedback() {},
        copyJoinCode() {},
        updateLanCopyVisibility() {},
        savePlayerAudioPrefs() {},
        fetch: async (url, init) => {
            fetches.push({ url, body: init?.body });
            if (url.includes('/create')) return { ok: true, status: 200, json: async () => ({ roomId: 'ROOM9', roomCode: '999' }) };
            return { ok: true, status: 200, json: async () => ({ state: { ...ctx.state, serverTime: Date.now(), messages: [{ attachment: 'att-1' }] } }) };
        },
    });

    const abs = path.join(ROOT, 'tools/WatchFusion/public/client/bootstrap.js');
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });

    // 1. currentPosition, parseYoutubeInput, command(), promoteCurrentSourceToRoom()
    assert.equal(ctx.currentPosition(), 42);
    assert.equal(win.parseYoutubeInput('https://youtu.be/dQw4w9WgXcQ'), 'dQw4w9WgXcQ');
    const receipt = {};
    assert.equal(await ctx.command('play', { position: 10 }, receipt), true);
    assert.equal(receipt.status, 200);
    assert.equal(await ctx.promoteCurrentSourceToRoom(), true);
    assert.ok(fetches.some((f) => f.url.includes('/media-source')));

    // 2. Load button routes nuvio:// to Nuvio mode and standard URLs to media resolver
    els.sourceInput.value = 'nuvio://addon/1';
    await els.loadBtn.onclick();
    assert.equal(nuvioOpened, 1);
    els.sourceInput.value = 'https://www.youtube.com/watch?v=dQw4w9WgXcQ';
    await els.loadBtn.onclick();
    assert.equal(resolverCalls.length, 1);

    // 3. Unload media clears player and resets to ready state
    assert.equal(await win.unloadWatchFusionMedia(), true);
    assert.equal(mediaCleared, 1);

    // 4. Chat text, image upload validation/send, local image path paste, reconnect, copy, header toggle
    els.chatInput.value = 'hello room';
    await ctx.sendChatMessage();
    assert.equal(els.chatInput.value, '');
    await ctx.sendChatImage({ name: 'pic.png', type: 'image/png', size: 1024 });
    assert.ok(fetches.some((f) => f.url.includes('/attachments')));
    await ctx.sendChatImage({ name: 'bad.txt', type: 'text/plain', size: 10 });
    assert.ok(statuses.some((s) => s.includes('JPEG, PNG')));
    assert.equal(ctx.pastedImagePath('  "C:\\Users\\a\\shot.png"  '), 'C:\\Users\\a\\shot.png');
    await ctx.sendChatImagePath('C:\\Users\\a\\shot.png');
    assert.ok(fetches.some((f) => f.url.includes('/attachments/path')));

    await els.copyBtn.onclick();
    await els.copyLanBtn.onclick();
    els.headerToggleBtn.onclick();
    assert.equal(ls.get('watchfusion.headerExpanded'), '1');

    // 5. Create room, join room, beforeunload leave beacon, and deleteRoom
    els.nameInput.value = 'Drift';
    els.roomInput.value = 'ROOM9';
    await els.createBtn.onclick();
    assert.equal(joined.at(-1).id, 'ROOM9');
    winListeners.beforeunload[0]();
    assert.ok(beacons.some((b) => b.url.includes('/leave?defer=1')));
    await els.deleteRoomBtn.onclick();
    assert.ok(left.includes('Room deleted.'));
});
