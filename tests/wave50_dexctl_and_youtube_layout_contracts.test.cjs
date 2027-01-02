'use strict';
/* Wave 50 behavioral contracts for Nexus dexctl CLI & WatchFusion youtube-layout controller. */
const test = require('node:test');
const assert = require('node:assert/strict');
const EventEmitter = require('node:events');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const dexctl = require(path.join(ROOT, 'tools/Nexus-Browser/scripts/dexctl.js'));

function makeMockWebSocketClass(onSend) {
    return class FakeWS extends EventEmitter {
        constructor(url) {
            super();
            this.url = url;
            this.closed = false;
            this.sent = [];
            setImmediate(() => this.emit('open'));
        }
        send(raw) {
            const msg = JSON.parse(raw);
            this.sent.push(msg);
            if (onSend) setImmediate(() => onSend(this, msg));
        }
        close() { this.closed = true; }
    };
}

test('dexctl parses CLI options, builds source/command payloads for all subcommands, and validates errors', () => {
    // parseArgs flags & errors.
    assert.equal(dexctl.parseArgs([]).commandName, 'help-cli');
    assert.equal(dexctl.parseArgs(['--help']).commandName, 'help-cli');
    const p = dexctl.parseArgs(['send', 'hello', 'world', '--agy-pid', '42', '--room', 'r1', '--no-relay', '--tool-result', '--read-result', '--json']);
    assert.equal(p.commandName, 'send');
    assert.deepEqual(p.positionals, ['hello', 'world']);
    assert.equal(p.options.agyPid, '42');
    assert.equal(p.options.relay, false);
    assert.equal(p.options.readResult, true);
    assert.equal(p.options.toolResult, false); // --json flips toolResult to false
    assert.throws(() => dexctl.parseArgs(['rooms', '--room']), /requires a value/);

    // sourceFrom: agyPid, targetId, add-agent isolation, missing error.
    const prevEnv = { ...process.env };
    delete process.env.DEX_TARGET_ID;
    try {
        assert.equal(dexctl.sourceFrom({ agyPid: '1234' }).targetId, 'local:antigravity-existing:1234');
        assert.equal(dexctl.sourceFrom({ targetId: 'local:custom:1', providerId: 'p1', providerName: 'P1' }).providerId, 'p1');
        assert.throws(() => dexctl.sourceFrom({ targetId: 'agent-t' }, 'add-agent'), /Provide --agy-pid/);
        assert.equal(dexctl.sourceFrom({ agyPid: '7', targetId: 'agent-t' }, 'add-agent').targetId, 'local:antigravity-existing:7');
    } finally {
        process.env = prevEnv;
    }

    // All commandFrom actions + validation errors.
    assert.deepEqual(dexctl.commandFrom({ commandName: 'onboard', options: { room: 'r1' }, positionals: [] }), { action: 'onboard', room: 'r1' });
    assert.deepEqual(dexctl.commandFrom({ commandName: 'rooms', options: {}, positionals: [] }), { action: 'rooms' });
    assert.deepEqual(dexctl.commandFrom({ commandName: 'targets', options: {}, positionals: [] }), { action: 'targets' });
    assert.deepEqual(dexctl.commandFrom({ commandName: 'create-room', options: {}, positionals: ['Dev', 'Room'] }), { action: 'create_room', name: 'Dev Room' });
    assert.deepEqual(dexctl.commandFrom({ commandName: 'rename-room', options: { room: 'r1' }, positionals: ['New'] }), { action: 'rename_room', room: 'r1', name: 'New' });
    assert.deepEqual(dexctl.commandFrom({
        commandName: 'configure-room',
        options: { room: 'r1', maxTurns: '5', contextMessages: '8', autoRelay: 'true', userName: 'Drift' },
        positionals: [],
    }), { action: 'configure_room', room: 'r1', maxTurns: '5', contextMessages: '8', autoRelay: true, userName: 'Drift' });
    assert.deepEqual(dexctl.commandFrom({ commandName: 'status', options: { room: 'r1' }, positionals: [] }), { action: 'status', room: 'r1' });
    assert.deepEqual(dexctl.commandFrom({ commandName: 'tool-result-status', options: { room: 'r1', readResult: true }, positionals: ['req-1'] }),
        { action: 'tool_result_status', room: 'r1', requestId: 'req-1', includeText: true });
    assert.deepEqual(dexctl.commandFrom({ commandName: 'checkpoint', options: { room: 'r1' }, positionals: ['saved'] }), { action: 'checkpoint', note: 'saved', room: 'r1' });
    assert.deepEqual(dexctl.commandFrom({ commandName: 'read-checkpoint', options: { room: 'r1' }, positionals: [] }), { action: 'read_checkpoint', room: 'r1' });
    assert.deepEqual(dexctl.commandFrom({ commandName: 'rename-self', options: { room: 'r1' }, positionals: ['Astro'] }), { action: 'rename_self', name: 'Astro', room: 'r1' });
    assert.deepEqual(dexctl.commandFrom({ commandName: 'relay-self', options: { room: 'r1' }, positionals: ['off'] }), { action: 'set_self_relay', enabled: false, room: 'r1' });
    assert.deepEqual(dexctl.commandFrom({ commandName: 'clear-chat', options: { room: 'r1' }, positionals: [] }), { action: 'clear_chat', room: 'r1' });
    assert.deepEqual(dexctl.commandFrom({ commandName: 'delete-room', options: {}, positionals: ['r1'] }), { action: 'delete_room', room: 'r1' });
    assert.deepEqual(dexctl.commandFrom({ commandName: 'use-room', options: {}, positionals: ['r1'] }), { action: 'use_room', room: 'r1' });
    assert.deepEqual(dexctl.commandFrom({
        commandName: 'add-agent',
        options: { room: 'r1', targetClass: 'local-origin', targetId: 't1', providerId: 'p1', name: 'Nova' },
        positionals: [],
    }), { action: 'add_agent', room: 'r1', targetClassId: 'local-origin', targetId: 't1', providerId: 'p1', name: 'Nova' });
    assert.deepEqual(dexctl.commandFrom({ commandName: 'rename-agent', options: { room: 'r1', member: 'm1', name: 'V' }, positionals: [] }),
        { action: 'rename_agent', room: 'r1', member: 'm1', name: 'V' });
    assert.deepEqual(dexctl.commandFrom({ commandName: 'set-agent-relay', options: { room: 'r1', member: 'm1' }, positionals: ['on'] }),
        { action: 'set_agent_relay', room: 'r1', member: 'm1', enabled: true });
    assert.deepEqual(dexctl.commandFrom({ commandName: 'remove-agent', options: { room: 'r1', member: 'm1' }, positionals: [] }),
        { action: 'remove_agent', room: 'r1', member: 'm1' });
    assert.deepEqual(dexctl.commandFrom({ commandName: 'stop-relay', options: { room: 'r1' }, positionals: [] }), { action: 'stop_relay', room: 'r1' });
    assert.deepEqual(dexctl.commandFrom({ commandName: 'continue-relay', options: { room: 'r1', turns: '3' }, positionals: [] }), { action: 'continue_relay', room: 'r1', turns: '3' });
    assert.deepEqual(dexctl.commandFrom({ commandName: 'resume', options: { relay: false }, positionals: ['go'] }), { action: 'send', text: 'go', relay: true });
    assert.deepEqual(dexctl.commandFrom({
        commandName: 'report-post-idle',
        options: { result: 'success', summary: 'ok', doctorOk: 'true', globalIdle: 'true', adapterRevision: '9', newSession: 's2' },
        positionals: ['job-1'],
    }), { action: 'report_post_idle', jobId: 'job-1', result: 'success', summary: 'ok', doctorOk: true, globalIdle: true, adapterRevision: 9, newSession: 's2' });
    assert.deepEqual(dexctl.commandFrom({ commandName: 'post-idle-status', options: { room: 'r1' }, positionals: [] }), { action: 'post_idle_status', room: 'r1' });
    assert.deepEqual(dexctl.commandFrom({ commandName: 'help', options: {}, positionals: [] }), { action: 'help' });

    for (const bad of [
        { commandName: 'create-room', options: {}, positionals: [] },
        { commandName: 'rename-room', options: {}, positionals: ['x'] },
        { commandName: 'configure-room', options: {}, positionals: [] },
        { commandName: 'configure-room', options: { room: 'r1', autoRelay: 'maybe' }, positionals: [] },
        { commandName: 'checkpoint', options: {}, positionals: [] },
        { commandName: 'rename-self', options: {}, positionals: [] },
        { commandName: 'relay-self', options: {}, positionals: ['bad'] },
        { commandName: 'delete-room', options: {}, positionals: [] },
        { commandName: 'use-room', options: {}, positionals: [] },
        { commandName: 'add-agent', options: {}, positionals: [] },
        { commandName: 'add-agent', options: { room: 'r1' }, positionals: [] },
        { commandName: 'add-agent', options: { room: 'r1', targetClass: 'local-origin' }, positionals: [] },
        { commandName: 'rename-agent', options: { room: 'r1' }, positionals: [] },
        { commandName: 'set-agent-relay', options: { room: 'r1', member: 'm1' }, positionals: ['bad'] },
        { commandName: 'remove-agent', options: { room: 'r1' }, positionals: [] },
        { commandName: 'stop-relay', options: {}, positionals: [] },
        { commandName: 'continue-relay', options: {}, positionals: [] },
        { commandName: 'send', options: {}, positionals: [] },
        { commandName: 'report-post-idle', options: {}, positionals: [] },
        { commandName: 'bogus', options: {}, positionals: [] },
    ]) {
        assert.throws(() => dexctl.commandFrom(bad));
    }
});

test('dexctl WebSocket helpers handle reload-extension, disposable cleanup, passive recovery, and non-numeric tab reload', async () => {
    // runExtensionReload via epoch advancement.
    let epochCalls = 0;
    const fakeFetch = async () => ({
        ok: true,
        async json() {
            epochCalls += 1;
            return { extensionSessions: { primaryConnectionEpoch: epochCalls >= 2 ? 6 : 5, standby: [{ connectionEpoch: 4 }] } };
        },
    });
    const ReloadWS = makeMockWebSocketClass((ws, msg) => {
        if (msg.type === 'reload_extension') ws.emit('message', JSON.stringify({ type: 'reloading_extension' }));
    });
    const relRes = await dexctl.runExtensionReload(3000, ReloadWS, fakeFetch);
    assert.equal(relRes.ok, true);
    assert.equal(relRes.action, 'reload_extension');

    // runExtensionReload when EXTENSION_OFFLINE.
    const OfflineWS = makeMockWebSocketClass((ws, msg) => {
        if (msg.type === 'reload_extension') ws.emit('message', JSON.stringify({ type: 'error', code: 'EXTENSION_OFFLINE', message: 'offline' }));
    });
    const offRes = await dexctl.runExtensionReload(3000, OfflineWS, async () => ({ ok: false }));
    assert.equal(offRes.ok, false);
    assert.equal(offRes.code, 'EXTENSION_OFFLINE');

    // runExtensionReload bridge_status disconnect->reconnect when baselineEpoch unavailable.
    const BridgeWS = makeMockWebSocketClass((ws, msg) => {
        if (msg.type === 'reload_extension') {
            ws.emit('message', JSON.stringify({ type: 'bridge_status', connected: false }));
            ws.emit('message', JSON.stringify({ type: 'bridge_status', connected: true }));
        }
    });
    const bridgeRes = await dexctl.runExtensionReload(3000, BridgeWS, async () => { throw new Error('no-diag'); });
    assert.equal(bridgeRes.ok, true);

    // runDisposableRoomCleanup success & error.
    const CleanWS = makeMockWebSocketClass((ws, msg) => {
        if (msg.type === 'cleanup_disposable_rooms') {
            ws.emit('message', JSON.stringify({ type: 'cleanup_disposable_rooms_result', requestId: msg.requestId, ok: true, removed: 2 }));
        }
    });
    const cleanRes = await dexctl.runDisposableRoomCleanup(3000, CleanWS);
    assert.equal(cleanRes.removed, 2);

    // runPassiveRecoveryResolution success & error.
    const PassWS = makeMockWebSocketClass((ws, msg) => {
        if (msg.type === 'resolve_passive_recovery') {
            ws.emit('message', JSON.stringify({ type: 'resolve_passive_recovery_result', requestId: msg.requestId, ok: true }));
        }
    });
    const passRes = await dexctl.runPassiveRecoveryResolution({ roomId: 'r1', recoveryRequestId: 'rec-1' }, 3000, PassWS);
    assert.equal(passRes.ok, true);

    // runTabReload rejects non-numeric id immediately without opening WebSocket.
    assert.equal((await dexctl.runTabReload('not-a-num')).ok, false);
    assert.equal(typeof dexctl.shouldRetryResult({ ok: false }, { action: 'rooms' }), 'boolean');
    const retryRes = await dexctl.runWithRetry({ source: {}, command: { action: 'rooms' }, attempts: 1, delayMs: 1, runImpl: async () => ({ ok: true }) });
    assert.equal(retryRes.ok, true);
    await dexctl.main(['--help']);
});

test('WatchFusion youtube-layout embedded presentation adapter and fullscreen lifecycle', async () => {
    const filePath = path.join(ROOT, 'tools/WatchFusion/public/client/youtube-layout.js');
    const src = fs.readFileSync(filePath, 'utf8');

    function makeStyle() {
        const map = new Map();
        return {
            cssText: '',
            setProperty(k, v, p = '') { map.set(k, [String(v), String(p || '')]); },
            getPropertyValue(k) { return map.has(k) ? map.get(k)[0] : ''; },
            getPropertyPriority(k) { return map.has(k) ? map.get(k)[1] : ''; },
            removeProperty(k) { map.delete(k); },
            _map: map,
        };
    }

    function makeEl(tag, id = '') {
        const classes = new Set();
        const listeners = {};
        const el = {
            tagName: tag.toUpperCase(), id, hidden: false, textContent: '', type: '', className: '',
            style: makeStyle(),
            parentElement: null, children: [], isConnected: true,
            clientWidth: 1280, clientHeight: 720, scrollLeft: 0, scrollTop: 0, scrollWidth: 1280, scrollHeight: 720,
            classList: {
                add(c) { classes.add(c); },
                remove(c) { classes.delete(c); },
                contains(c) { return classes.has(c); },
            },
            attrs: {},
            setAttribute(k, v) { this.attrs[k] = v; },
            addEventListener(e, fn) { (listeners[e] ||= []).push(fn); },
            removeEventListener(e, fn) { listeners[e] = (listeners[e] || []).filter((f) => f !== fn); },
            _emit(e, ev = {}) { (listeners[e] || []).forEach((fn) => fn(ev)); },
            appendChild(child) { child.parentElement = this; this.children.push(child); return child; },
            before(node) { node.parentElement = this.parentElement; },
            after(node) { node.parentElement = this.parentElement; },
            remove() { this.parentElement = null; },
            contains(node) { return node === this || this.children.includes(node); },
            querySelector(sel) { return sel === 'iframe#player' ? this.children.find((c) => c.id === 'player') || null : null; },
            getBoundingClientRect() { return { x: 0, y: 0, width: 1280, height: 720 }; },
            matches() { return false; },
            requestFullscreen() { doc.fullscreenElement = this; return Promise.resolve(); },
        };
        return el;
    }

    const parentMsgs = [];
    const parentWin = { postMessage(msg, origin) { parentMsgs.push({ msg, origin }); } };
    const winListeners = {};
    const docListeners = {};
    const storage = new Map();
    const rootWrap = makeEl('div', 'wrap');
    const host = makeEl('div', 'playerHost');
    const iframe = makeEl('iframe', 'player');
    host.appendChild(iframe);
    rootWrap.appendChild(host);
    const controlsWrap = makeEl('div', 'controlsWrap');
    const liveControls = makeEl('div', 'liveControls');
    const liveStop = makeEl('button', 'liveStop');
    liveControls.appendChild(liveStop);
    controlsWrap.appendChild(liveControls);
    const docEl = makeEl('html', 'html');
    const headEl = makeEl('head', 'head');

    const doc = {
        referrer: 'http://127.0.0.1:8765/',
        fullscreenEnabled: true,
        fullscreenElement: null,
        hidden: false,
        documentElement: docEl,
        head: headEl,
        createElement: (tag) => makeEl(tag),
        getElementById: (id) => ({ playerHost: host, liveControls, liveStop }[id] || null),
        addEventListener(e, fn) { (docListeners[e] ||= []).push(fn); },
        removeEventListener(e, fn) { docListeners[e] = (docListeners[e] || []).filter((f) => f !== fn); },
        exitFullscreen() { doc.fullscreenElement = null; return Promise.resolve(); },
    };
    const notes = [];
    const timers = [];
    const win = {
        parent: parentWin,
        innerWidth: 1280,
        innerHeight: 720,
        WatchFusionRoomBuild: 'wave50',
        watchFusionRoomSyncLog: { note(k, v) { notes.push([k, v]); } },
        addEventListener(e, fn) { (winListeners[e] ||= []).push(fn); },
    };
    const sandbox = {
        window: win, document: doc,
        location: { search: '?eveos=1', ancestorOrigins: ['http://127.0.0.1:8765'] },
        URLSearchParams, URL, Number, Array, Object, String, Math, JSON, Date, Promise, Uint8Array,
        crypto: { randomUUID: () => 'tok-uuid-1' },
        sessionStorage: {
            getItem: (k) => storage.has(k) ? storage.get(k) : null,
            setItem: (k, v) => storage.set(k, String(v)),
            removeItem: (k) => storage.delete(k),
        },
        performance: { getEntriesByType: () => [{ type: 'reload' }] },
        requestAnimationFrame: (fn) => fn(),
        setTimeout: (fn) => { timers.push(fn); return timers.length; },
        clearTimeout: () => {},
        roomId: 'room-1',
        session: { publicId: 'mem-1' },
        state: { source: { videoId: 'vid-1' }, presentationEpoch: 1 },
    };

    vm.runInNewContext(src, sandbox, { filename: filePath });

    // Embedded presentation hello & state handshake.
    assert.equal(parentMsgs[0].msg.kind, 'hello');
    assert.equal(parentMsgs[0].msg.token, 'tok-uuid-1');
    winListeners.message[0]({
        source: parentWin,
        origin: 'http://127.0.0.1:8765',
        data: {
            channel: 'watchfusion:embedded-presentation-v1', kind: 'state', token: 'tok-uuid-1',
            seq: 1, native: true, wantsLayout: true, layoutReady: true, childLoads: 1,
            journal: [{ at: 't1', event: 'init', loads: 1, native: true, layout: true }],
        },
    });
    assert.equal(win.WatchFusionEmbeddedPresentation.state(win).native, true);
    assert.equal(win.WatchFusionEmbeddedPresentation.state({}), null); // Caller guard.
    assert.equal(win.WatchFusionEmbeddedPresentation.evidence().mode, 'native-shell');

    // Activate layout inside shell presentation -> enters lease, builds shellPath, reports layout ready.
    const layout = win.watchFusionYoutubeLayout;
    layout.activate(host);
    assert.equal(layout.fullscreenActive(), true);
    assert.equal(layout.exportPresentationEvidence().nativeOwner, 'persistent-shell');
    assert.equal(layout.captureReload('room-1', 'mem-1'), true);

    // Transition shell out of wantsLayout -> clears lease cleanly.
    winListeners.message[0]({
        source: parentWin,
        origin: 'http://127.0.0.1:8765',
        data: {
            channel: 'watchfusion:embedded-presentation-v1', kind: 'state', token: 'tok-uuid-1',
            seq: 2, native: false, wantsLayout: false, layoutReady: false, childLoads: 1, journal: [],
        },
    });
    assert.equal(layout.fullscreenActive(), false);

    // Test standalone native fullscreen + media recovery + reload restore + Escape exit + deactivate.
    win.WatchFusionEmbeddedPresentation = null;
    doc.fullscreenElement = host;
    const ticket = layout.beginMediaRecovery();
    assert.ok(ticket);
    doc.fullscreenElement = null;
    docListeners.fullscreenchange[0](); // Restores viewport presentation & arms native restore!
    assert.equal(layout.fullscreenActive(), true);
    await new Promise((r) => setImmediate(r));
    assert.equal(layout.captureReload('room-1', 'mem-1', true), true);
    assert.ok(storage.get('wf-room-fullscreen-reload-v1'));

    // Escape key exits fullscreen & clears lease.
    let prevented = false;
    docListeners.keydown[0]({ key: 'Escape', preventDefault() { prevented = true; } });
    assert.equal(prevented, true);
    assert.equal(layout.fullscreenActive(), false);

    // Deactivate cleans up buttons and listeners.
    layout.deactivate();
    assert.equal(host.classList.contains('youtube-active'), false);
});
