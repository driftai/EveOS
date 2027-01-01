'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function runExact(rel, globals = {}) {
    const abs = path.join(ROOT, rel);
    const ctx = vm.createContext({
        console, URL, Blob, Date, Math, Set, Map, WeakSet, Promise, Error, Object, Array, Number, String, RegExp, JSON,
        TextEncoder, Uint8Array, Float32Array,
        CustomEvent: class { constructor(type, init = {}) { this.type = type; this.detail = init.detail; } },
        ...globals
    });
    ctx.globalThis = ctx;
    if (!ctx.window) ctx.window = ctx;
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
    return ctx;
}

test('constellation fx base.effect & canvas.ambient effects lifecycle contracts', () => {
    const drawOps = [];
    const makeCanvasCtx = () => ({
        setTransform() {},
        clearRect() { drawOps.push('clear'); },
        fillRect() { drawOps.push('fillRect'); },
        beginPath() {},
        moveTo() {},
        lineTo() {},
        stroke() { drawOps.push('stroke'); },
        fillText() { drawOps.push('text'); },
        measureText: () => ({ width: 8, actualBoundingBoxAscent: 7, actualBoundingBoxDescent: 2 }),
        createRadialGradient: () => ({ addColorStop() {} }),
        createLinearGradient: () => ({ addColorStop() {} })
    });
    const listeners = new Map();
    const container = { children: [], prepend(c) { c.parentElement = this; this.children.unshift(c); }, removeChild(c) { this.children = this.children.filter((x) => x !== c); } };
    const win = {
        innerWidth: 240, innerHeight: 160, devicePixelRatio: 1,
        addEventListener: (t, fn) => { if (!listeners.has(t)) listeners.set(t, []); listeners.get(t).push(fn); },
        removeEventListener: (t, fn) => { listeners.set(t, (listeners.get(t) || []).filter((x) => x !== fn)); },
        EveConstellationMap: {
            _shared: {
                getFxTuningValue: () => 0.6,
                getResolvedMapThemeColorValue: () => '#38bdf8',
                ensureFxControls: () => ({ parallaxEnabled: true })
            }
        }
    };
    let rafCount = 0;
    const ctx = runExact('js/modules/features/constellation-map/constellation-map.fx.base.effect.js', {
        window: win,
        document: {
            createElement: (t) => ({
                tagName: t.toUpperCase(), style: {}, width: 0, height: 0, className: '',
                getContext: () => makeCanvasCtx()
            })
        },
        performance: { now: () => 1200 },
        requestAnimationFrame: () => ++rafCount,
        cancelAnimationFrame: () => {}
    });
    win.EveConstellationMap._fxBase = win.EveConstellationMap._fxBaseEffect;
    const ambPath = path.join(ROOT, 'js/modules/features/constellation-map/constellation-map.fx.effects.canvas.ambient.js');
    vm.runInContext(fs.readFileSync(ambPath, 'utf8'), ctx, { filename: ambPath });

    const { MementoEffect, ArtEffect, AsciiEffect } = win.EveConstellationMap._fxCanvasAmbient;
    for (const Cls of [MementoEffect, ArtEffect, AsciiEffect]) {
        const eff = new Cls();
        eff.init(container);
        eff.drawFrame(1.5);
        eff.resizeCanvas();
        for (const fn of listeners.get('pointermove') || []) fn({ clientX: 60, clientY: 40 });
        eff.drawFrame(2.0);
        for (const fn of listeners.get('pointerleave') || []) fn({});
        eff.dispose();
    }
    const { ThreeSceneEffect } = win.EveConstellationMap._fxBaseEffect;
    const tEff = new ThreeSceneEffect();
    const disposed = [];
    const FakeTHREE = {
        WebGLRenderer: class { constructor() { this.domElement = { style: {}, className: '' }; } setPixelRatio() {} setSize() {} setClearColor() {} dispose() { disposed.push('r'); } },
        Scene: class { traverse(fn) { fn({ geometry: { dispose: () => disposed.push('g') }, material: { dispose: () => disposed.push('m') } }); } },
        PerspectiveCamera: class { constructor() { this.position = { set() {} }; } updateProjectionMatrix() {} },
        Clock: class { getElapsedTime() { return 1.0; } }
    };
    tEff.running = true;
    tEff.setupThreeRenderer(container, FakeTHREE, { toneMapping: 1, exposure: 1.2 });
    tEff.composer = { setSize() {}, render() {}, passes: [{ dispose: () => disposed.push('p') }], dispose: () => disposed.push('c') };
    tEff.bloomPass = { resolution: { set() {} } };
    tEff.updateFrame = () => {};
    tEff.startThreeLoop();
    tEff.dispose();
    assert.ok(drawOps.length > 10);
    assert.deepEqual(disposed.sort(), ['c', 'g', 'm', 'p', 'r']);
});

test('nexusServiceChatBridge: WS registration, TLO + Local MoE routing, history control & reconnect', async () => {
    const sockets = [];
    class FakeWS {
        constructor(url) { this.url = url; this.readyState = 1; this.sent = []; this.evs = new Map(); sockets.push(this); }
        addEventListener(t, fn) { this.evs.set(t, fn); }
        send(s) { this.sent.push(JSON.parse(s)); }
        close() { this.readyState = 3; this.evs.get('close')?.(); }
        emit(t, ev) { this.evs.get(t)?.(ev); }
    }
    FakeWS.OPEN = 1; FakeWS.CONNECTING = 0;
    const winEvs = new Map();
    const moePosted = [];
    const moeFrame = { getAttribute: () => 'http://127.0.0.1:8770/chat', contentWindow: { postMessage: (m, o) => moePosted.push([m, o]) } };
    const sessMap = new Map();
    const win = {
        location: { href: 'http://127.0.0.1:8765/EveOS.html' },
        sessionStorage: { getItem: (k) => sessMap.get(k) || null, setItem: (k, v) => sessMap.set(k, v) },
        crypto: { randomUUID: () => '12345678-1234-1234-1234-1234567890ab' },
        EveOSPortRegistry: { url: () => 'http://127.0.0.1:8768' },
        EveOSNexusBrowser: { runtimeSnapshot: () => ({ running: true, url: 'http://127.0.0.1:8768' }) },
        EveOSTloChat: {
            sendWorkspaceMessage: async (_txt, opts) => { opts.onPartial('part'); opts.onContext({ scope: 'ok' }); return 'final-tlo'; },
            exportWorkspaceHistory: async () => ({ messages: [] }),
            hydrateWorkspaceHistory: async () => ({ ok: true })
        },
        addEventListener: (t, fn) => winEvs.set(t, fn),
        setTimeout: (fn) => { fn(); return 1; },
        clearTimeout: () => {},
        setInterval: () => 2,
        clearInterval: () => {}
    };
    runExact('js/modules/gemini/search_monitor/nexusServiceChatBridge.js', {
        window: win, WebSocket: FakeWS,
        document: {
            documentElement: {},
            querySelector: (s) => s === '[data-local-moe-frame]' ? moeFrame : null
        },
        MutationObserver: class { observe() {} }
    });
    const ws = sockets[0];
    const wsId = win.EveOSServiceChatBridge.workspaceId;
    ws.emit('open');
    ws.emit('message', { data: JSON.stringify({ type: 'qualification_hello' }) });
    ws.emit('message', { data: JSON.stringify({ type: 'service_workspace_host_ready' }) });
    assert.equal(win.EveOSServiceChatBridge.isRegistered(), true);
    ws.emit('message', { data: JSON.stringify({ type: 'service_workspace_request', workspaceId: wsId, targetId: 'local:tlo-chat:default', requestId: 'r1', text: 'Hi' }) });
    ws.emit('message', { data: JSON.stringify({ type: 'service_workspace_request', workspaceId: wsId, targetId: 'local:local-moe-chat:default', requestId: 'r2', text: 'Yo' }) });
    ws.emit('message', { data: JSON.stringify({ type: 'service_workspace_request', workspaceId: wsId, targetId: 'local:other', requestId: 'r3', text: 'Bad' }) });
    ws.emit('message', { data: JSON.stringify({ type: 'service_workspace_request', workspaceId: wsId, targetId: 'local:tlo-chat:default', requestId: '', text: '' }) });
    ws.emit('message', { data: JSON.stringify({ type: 'service_workspace_tlo_history_export', workspaceId: wsId, requestId: 'h1', challenge: 'x'.repeat(28) }) });
    await new Promise((r) => setImmediate(r));
    winEvs.get('message')({ source: moeFrame.contentWindow, origin: 'http://127.0.0.1:8770', data: { type: 'eveos:local-moe-workspace-event', requestId: 'r2', event: 'partial', text: 'p' } });
    winEvs.get('message')({ source: moeFrame.contentWindow, origin: 'http://127.0.0.1:8770', data: { type: 'eveos:local-moe-workspace-event', requestId: 'r2', event: 'final', text: 'done' } });
    assert.ok(ws.sent.some((m) => m.type === 'service_workspace_final' && m.text === 'final-tlo'));
    assert.ok(ws.sent.some((m) => m.type === 'service_workspace_final' && m.text === 'done'));
    assert.ok(ws.sent.some((m) => m.type === 'service_workspace_tlo_history_result' && m.ok));
    win.EveOSServiceChatBridge.disconnect();
    assert.equal(win.EveOSServiceChatBridge.isEnabled(), false);
});

test('audioflix.spotify.fallback & audioflix.spotify.edge.queue contracts', async () => {
    // 1. audioflix.spotify.fallback.js
    const tracks = [
        { id: 't1', title: 'Song A', url: 'https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT', sourceProvider: 'spotify', folder: 'Favs', localizations: [] }
    ];
    let failFirst = true;
    const winFb = {
        showToast() {},
        EveAudioflixState: {
            ensure: () => ({ music: tracks }),
            updateItem: (_t, id, patch) => { Object.assign(tracks.find((x) => x.id === id), patch); },
            flush: () => {}
        },
        EveAudioflixNative: {
            localizeTrack: async (_t, _d, opts) => {
                if (opts.method === 'standard' && failFirst) { failFirst = false; return { ok: false, error: 'drm' }; }
                return { ok: true, filePath: 'C:\\Music\\SongA.mp3', resolver: 'yt', matchedUrl: 'https://yt.test/1' };
            }
        },
        EveAudioflixLocalize: {
            recalibrateScopePath: async () => {},
            collectScope: () => tracks,
            localizeCandidates: () => tracks,
            effectiveLocalPath: (t) => t.localizations?.[0]?.path || '',
            localizeScope: async () => {
                await winFb.EveAudioflixNative.localizeTrack(tracks[0], 'C:\\Music', {});
                return { ok: false, done: 0, failed: 1, total: 1, targetDir: 'C:\\Music', lastError: 'drm' };
            }
        },
        EveAudioflixUiForms: { create: () => () => {} },
        EveAudioflixUiActionsLocalize: { create: () => async () => false },
        EveAudioflixUiLocalize: {
            create: () => ({
                renderLocalizeForm: () => '<form></form>',
                renderSongLocalizations: () => '<div>loc</div>'
            })
        }
    };
    runExact('js/modules/features/audioflix/audioflix.spotify.fallback.js', {
        window: winFb,
        FormData: class { constructor(f) { this._d = f._data; } get(k) { return this._d[k]; } }
    });
    const uiCtx = { playbackStatus: '', localizeFormOpen: { open: true, scope: 'library', key: '' }, rerender() {} };
    const handleForm = winFb.EveAudioflixUiForms.create(uiCtx);
    handleForm({ dataset: { afForm: 'localize-form', afScope: 'library', afKey: '' }, _data: { targetDir: 'C:\\Music', mode: 'link', mediaFormat: 'audio' } });
    await new Promise((r) => setImmediate(r));
    assert.equal(winFb.EveAudioflixLocalize.getSpotifyRecovery().failures.length, 1);

    const ui = winFb.EveAudioflixUiLocalize.create({ esc: (s) => String(s), getLocalizeFormOpen: () => ({ scope: 'library', key: '' }) });
    assert.match(ui.renderLocalizeForm(), /Spotify recovery available/);
    const act = winFb.EveAudioflixUiActionsLocalize.create(uiCtx);
    await act({ closest: () => null }, 'retry-spotify-fallback');
    assert.equal(winFb.EveAudioflixLocalize.getSpotifyRecovery(), null);
    assert.match(ui.renderSongLocalizations(tracks[0]), /Independent-source localization retained/);
    await act({ closest: () => ({ dataset: { afScope: 'library', afKey: '' }, _data: { targetDir: 'C:\\Music', mode: 'link', mediaFormat: 'audio' } }) }, 'localize-spotify-fallback-scope');
    await act({}, 'dismiss-spotify-recovery');

    // 2. audioflix.spotify.edge.queue.js
    const eqEvs = new Map();
    const sess = new Map();
    const requests = [];
    const beacons = [];
    const qTracks = [
        { id: '1', volume: 0.8, url: 'https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT' },
        { id: '2', volume: 0.8, url: 'https://open.spotify.com/track/2takcwOaAZWiXQijPHIx7B' }
    ];
    let qSnap = { isPlaying: true, currentIndex: 0, playbackRunId: 5, loop: false, shuffle: false, repeatOne: false, entries: [{ id: '1' }, { id: '2' }] };
    const eqWin = {
        addEventListener: (t, fn) => eqEvs.set(t, fn),
        EveAudioflix: { queueConnection: { snapshot: () => qSnap, adoptManagedSpotify: () => true } },
        EveAudioflixNative: {
            request: async (url, opts) => {
                requests.push([url, opts?.body]);
                if (url.endsWith('/status')) return { running: true, identity: 'spotify:track:4cOdK2wGLETKBW3PvgPWqT', mediaRevision: 3 };
                return { ok: true, bridgeReached: true, queueLease: { leaseId: 'L1', runId: 5, state: 'active' } };
            }
        },
        EveAudioflixSpotifyEdge: { snapshot: () => ({ active: true }), adoptQueueReceipt() {} },
        EveAudioflixSpotifyMedia: { fromItem: (t) => ({ spotifyUri: 'spotify:track:' + t.url.split('/').pop() }) },
        EveAudioflixPlaybackPolicy: { resolve: () => ({ spotifyMethod: 'embed' }) },
        EveAudioflixSpotifyVolume: { effectiveGain: (v) => v },
        EveAudioflixState: { ensure: () => ({ music: qTracks, nativeBridgeBase: 'http://127.0.0.1:8765' }), updateItem() {} },
        EveAudioflixLibraryNext: { setHealth() {} }
    };
    sess.set('eveos.audioflix.spotify.edge.page-ticket.v1', JSON.stringify({ token: 'a'.repeat(32), base: 'http://127.0.0.1:8765', at: Date.now() - 1000 }));
    runExact('js/modules/features/audioflix/audioflix.spotify.edge.queue.js', {
        window: eqWin,
        document: { visibilityState: 'visible' },
        sessionStorage: { getItem: (k) => sess.get(k) ?? null, setItem: (k, v) => sess.set(k, v), removeItem: (k) => sess.delete(k) },
        crypto: { getRandomValues: (a) => { a.fill(0xab); return a; } },
        navigator: { sendBeacon: (u, b) => beacons.push([u, b]) },
        fetch: async () => ({ ok: true }),
        setInterval: () => 1,
        queueMicrotask
    });
    const eq = eqWin.EveAudioflixSpotifyEdgeQueue;
    await new Promise((r) => setImmediate(r));
    assert.equal(await eq.claimPageOwner({ running: true, mediaRevision: 3, identity: 'spotify:track:4cOdK2wGLETKBW3PvgPWqT' }), true);
    assert.equal(await eq.arm(), true);
    assert.equal(eq.isDelegated(), true);
    assert.equal(eq.reconcile({
        edgeQueue: {
            leaseId: 'L1', runId: 5, state: 'active', index: 1, itemId: '2',
            failures: [{ itemId: '1', revision: 1, kind: 'provider-track-unavailable', reason: 'unavailable' }]
        }
    }), true);
    eqEvs.get('pagehide')();
    assert.equal(beacons.length, 1);
    eq.invalidate();
});
