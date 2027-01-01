'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function makeNode(tag = 'div', id = '') {
    const classes = new Set();
    const attrs = new Map();
    return {
        tagName: tag.toUpperCase(), id, textContent: '', value: '', hidden: false, open: false, disabled: false,
        dataset: {}, style: {},
        classList: {
            add: (...c) => c.forEach((x) => classes.add(x)),
            remove: (...c) => c.forEach((x) => classes.delete(x)),
            toggle: (x, f) => (f === undefined ? (classes.has(x) ? classes.delete(x) : classes.add(x)) : (f ? classes.add(x) : classes.delete(x))),
            contains: (x) => classes.has(x)
        },
        setAttribute: (k, v) => attrs.set(k, String(v)),
        getAttribute: (k) => attrs.get(k) ?? null,
        select() {},
        remove() {}
    };
}

test('watchfusion public/client/core.js: audio prefs, 4-timestamp NTP clock, authority sync, network info & leaveRoom', async () => {
    const ls = new Map();
    const els = new Map();
    for (const id of [
        'lobby', 'app', 'syncStatus', 'copyLanBtn', 'runtimeMode', 'roomIdleOptions', 'partyPanel',
        'roomSplitter', 'partyDetails', 'soloPartyHint', 'startPartyBtn', 'openRoomBtn', 'syncBtn',
        'devicePlaybackTiming', 'copyBtn', 'leaveRoomBtn', 'deleteRoomBtn', 'roomPill'
    ]) els.set(id, makeNode('div', id));

    let fakeNow = 1_700_000_000_000;
    let fakeMono = 1000;
    const timers = [];
    const commands = [];
    let syncPlayerCalls = 0, mediaSyncCalls = 0, historyReplaced = [];
    let copiedClipboard = '';
    let networkResp = { ok: true, data: { exposureMode: 'lan', localOnly: false, preferredLanHost: 'http://192.168.1.50:9087', requestIsVirtual: false } };

    const doc = {
        documentElement: makeNode('html'),
        body: { appendChild: (n) => n },
        head: { appendChild: (n) => { doc._script = n; return n; } },
        getElementById: (id) => els.get(id) || null,
        querySelector: () => null,
        createElement: (t) => makeNode(t),
        execCommand: () => true
    };
    const win = {
        isSecureContext: true,
        crypto: crypto.webcrypto,
        parent: null,
        mediaPlayback: { sync: () => { mediaSyncCalls += 1; } },
        watchPartyRealtime: { stop() {} },
        watchFusionPresentation: { render() {} },
        watchFusionPlayout: { render() {} },
        watchFusionEveBridge: { heartbeat() {} }
    };
    win.parent = win;

    const abs = path.join(ROOT, 'tools/WatchFusion/public/client/core.js');
    const ctx = vm.createContext({
        window: win, document: doc, URL, URLSearchParams,
        location: { hostname: '127.0.0.1', port: '9087', origin: 'http://127.0.0.1:9087', pathname: '/watch/ABC123', href: 'http://127.0.0.1:9087/watch/ABC123?eveosShareMode=lan', search: '?eveosShareMode=lan' },
        history: { replaceState: (_s, _t, u) => historyReplaced.push(u) },
        navigator: { clipboard: { writeText: async (v) => { copiedClipboard = v; } } },
        localStorage: { getItem: (k) => ls.get(k) ?? null, setItem: (k, v) => ls.set(k, String(v)), removeItem: (k) => ls.delete(k) },
        Date: Object.assign(function (...a) { return new Date(...a); }, { now: () => fakeNow }),
        performance: { now: () => fakeMono },
        setTimeout: (fn, ms) => { const id = timers.length + 1; timers.push({ id, fn, ms }); return id; },
        clearTimeout: () => {},
        clearInterval: () => {},
        queueMicrotask,
        command: async (name, payload) => { commands.push({ name, payload }); return { ok: true }; },
        syncPlayer: () => { syncPlayerCalls += 1; },
        ensurePlayer: () => {},
        roomRequest: async () => ({ response: { ok: networkResp.ok }, data: networkResp.data }),
        pingTimer: null,
        renderedChatSignature: ''
    });
    ctx.globalThis = ctx;
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });

    // 1. Client/room/session helpers
    assert.equal(ctx.roomFromUrl(), 'ABC123');
    assert.equal(ctx.makeRoomId().length, 6);
    ctx.setName('Drift');
    assert.equal(ctx.currentName(), 'Drift');
    ctx.saveRoomSession({ memberId: 'm1', publicId: 'p1' }, 'abc123', 'XYZ999');
    assert.equal(ctx.loadSavedSession('ABC123').memberId, 'm1');
    assert.equal(ctx.escapeHtml('<a&"b\'>'), '&lt;a&amp;&quot;b&#39;&gt;');

    // 2. Audio prefs save/restore + room audio state apply & publish
    let vol = 75, muted = false;
    const player = { getVolume: () => vol, isMuted: () => muted, setVolume: (v) => { vol = v; }, mute: () => { muted = true; }, unMute: () => { muted = false; } };
    ctx.savePlayerAudioPrefs(player);
    assert.equal(ctx.loadPlayerAudioPrefs().volume, 75);
    vol = 10;
    ctx.restorePlayerAudioPrefs(player);
    assert.equal(vol, 75);

    ctx._player = player;
    vm.runInContext(`roomId = 'ABC123'; roomCode = 'JOIN7'; session = { memberId: 'm1', publicId: 'p1' }; ytPlayer = _player; ytPlayerReady = true; state = { hostId: 'm1', source: { kind: 'youtube', videoId: 'vid1' }, playback: { volume: 60, muted: false, updatedAt: 1, rate: 1 } };`, ctx);
    assert.equal(ctx.applyRoomAudioState(player), true);
    assert.equal(vol, 60);
    fakeMono += 1000;
    vol = 40;
    ctx.observeYouTubeAudio();
    // Run the 350ms room audio publish timer
    const pubTimer = timers.find((t) => t.ms === 350);
    assert.ok(pubTimer);
    pubTimer.fn();
    assert.equal(commands[0].name, 'volume');
    assert.equal(commands[0].payload.volume, 40);

    // 3. 4-timestamp NTP server clock bracketing & witness readiness
    for (let i = 0; i < 4; i++) {
        const t0 = fakeNow - 20;
        const t1 = t0 + 105; // +100ms offset, 5ms half-RTT
        const t2 = t1 + 2;
        const t3 = fakeNow;
        win.watchPartyClock.update(t2, t0, t3, t1);
        fakeNow += 500; fakeMono += 500;
    }
    assert.equal(win.watchPartyClock.precise(), true);
    assert.equal(win.watchPartyClock.witnessReady(), true);
    assert.ok(Math.abs(win.watchPartyClock.offsetMs() - 100) <= 5);
    assert.ok(win.watchPartyClock.fineAllowanceMs() > 0);
    assert.equal(win.watchPartyClock.sampleCount(), 4);

    // 4. Playback authority key & sync dispatch (youtube vs media)
    const prevKey = win.watchFusionPlaybackAuthority.key();
    assert.equal(win.watchFusionPlaybackAuthority.syncIfChanged(prevKey), false);
    assert.equal(win.watchFusionPlaybackAuthority.syncIfChanged('different'), true);
    assert.equal(syncPlayerCalls, 1);
    vm.runInContext(`state.source.kind = 'media';`, ctx);
    assert.equal(win.watchFusionPlaybackAuthority.syncIfChanged('other', { force: true }), true);
    assert.equal(mediaSyncCalls, 1);

    // 5. Network info LAN + fallback error + share links + copy feedback + leaveRoom
    assert.equal(await ctx.loadNetworkInfo(), true);
    assert.equal(els.get('runtimeMode').textContent, 'LAN');
    assert.match(ctx.shareRoomLink(), /192\.168\.1\.50:9087\/watch\/JOIN7/);
    assert.equal(ctx.displayRoomLabel(), 'ROOM ABC123 · JOIN7');

    await ctx.copyJoinCode();
    assert.equal(copiedClipboard, 'JOIN7');
    const btn = makeNode('button');
    ctx.setCopyButtonFeedback(btn, true, 'Copy');
    assert.equal(btn.textContent, 'Copied ✓');

    networkResp = { ok: false, data: {} };
    assert.equal(await ctx.loadNetworkInfo(), false);

    ctx.leaveRoom('Exited cleanly');
    assert.equal(els.get('roomPill').textContent, 'Solo');
    assert.equal(els.get('syncStatus').textContent, 'Exited cleanly');
    assert.ok(historyReplaced.includes('/?eveosShareMode=lan'));
});
