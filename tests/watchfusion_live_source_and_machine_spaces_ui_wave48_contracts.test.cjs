'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

class FakeEl {
    constructor(tag = 'div', id = '') {
        this.tagName = tag.toUpperCase();
        this.id = id;
        this.className = '';
        this.textContent = '';
        this.innerHTML = '';
        this.value = '';
        this.valueAsNumber = 0;
        this.max = 0;
        this.checked = false;
        this.disabled = false;
        this.hidden = false;
        this.muted = false;
        this.open = false;
        this.srcObject = null;
        this.scrollTop = 0;
        this.scrollHeight = 100;
        this.style = {};
        this.dataset = {};
        this.attrs = new Map();
        this.children = [];
        this.parentNode = null;
        this.listeners = new Map();
        this._classes = new Set();
        this.classList = {
            toggle: (c, f) => { const on = f === undefined ? !this._classes.has(c) : !!f; if (on) this._classes.add(c); else this._classes.delete(c); return on; },
            contains: (c) => this._classes.has(c)
        };
    }
    setAttribute(k, v) { this.attrs.set(k, String(v)); }
    getAttribute(k) { return this.attrs.get(k) ?? null; }
    appendChild(el) { el.parentNode = this; this.children.push(el); return el; }
    append(...els) { els.forEach((el) => this.appendChild(el)); }
    replaceChildren(...els) { this.children = []; els.forEach((el) => this.appendChild(el)); }
    remove() { if (this.parentNode) this.parentNode.children = this.parentNode.children.filter((c) => c !== this); this.parentNode = null; }
    addEventListener(t, fn) { if (!this.listeners.has(t)) this.listeners.set(t, []); this.listeners.get(t).push(fn); }
    dispatch(type, ev = {}) {
        const event = { type, target: this, currentTarget: this, preventDefault() {}, stopImmediatePropagation() {}, ...ev };
        if (type === 'click' && typeof this.onclick === 'function') this.onclick(event);
        if (type === 'change' && typeof this.onchange === 'function') this.onchange(event);
        if (type === 'input' && typeof this.oninput === 'function') this.oninput(event);
        for (const fn of [...(this.listeners.get(type) || [])]) fn(event);
    }
    click() { this.dispatch('click'); }
    _walk(out = []) { for (const c of this.children) { out.push(c); c._walk(out); } return out; }
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
    querySelectorAll(sel) {
        return this._walk().filter((el) => {
            if (sel === '[data-live-action]') return !!el.dataset.liveAction;
            if (sel === '[data-machine-more]') return !!el.dataset.machineMore;
            if (sel === '.message-body') return el.className.includes('message-body');
            if (sel === '.dex-room-item.active') return el.className.includes('dex-room-item') && el.className.includes('active');
            const m = sel.match(/^\[data-machine-message-id="([^"]+)"\]$/);
            if (m) return el.dataset.machineMessageId === m[1];
            return false;
        });
    }
    closest(sel) {
        let cur = this;
        while (cur) {
            if (sel === '[data-live-action]' && cur.dataset.liveAction) return cur;
            cur = cur.parentNode;
        }
        return null;
    }
    play() { return this._playFail ? Promise.reject(new Error('autoplay blocked')) : Promise.resolve(); }
}

test('WatchFusion live-source.js: AudioFlix handshake, delay graph, auto-sync, queue controls, and folder bridge', async () => {
    const els = new Map();
    const $ = (id) => { if (!els.has(id)) els.set(id, new FakeEl('div', id)); return els.get(id); };
    const ls = new Map();
    const localStorage = { getItem: (k) => ls.get(k) ?? null, setItem: (k, v) => ls.set(k, String(v)), removeItem: (k) => ls.delete(k) };
    const storage = { get: (k, d) => (ls.has(k) ? ls.get(k) : d), set: (k, v) => ls.set(k, String(v)) };
    const winListeners = new Map();
    const peerControls = [];
    const syncSent = [];
    const statusLog = [];
    let peerOpts = null;

    class FakeAudioContext {
        constructor() { this.baseLatency = 0.01; this.outputLatency = 0.02; this.currentTime = 0; this.destination = {}; }
        createMediaStreamSource() { return { connect: (n) => n, disconnect() {} }; }
        createDelay() { return { delayTime: { setTargetAtTime() {} }, connect() {}, disconnect() {} }; }
        async resume() {}
        async close() {}
    }

    const parentTarget = {
        postMessage(data) {
            if (data.type === 'watchfusion:audioflix-probe') {
                setImmediate(() => dispatchWin('message', { source: parentTarget, origin: 'http://127.0.0.1:8765', data: { type: 'watchfusion:audioflix-ready', requestId: data.requestId } }));
            } else if (data.type === 'watchfusion:audioflix-start') {
                setImmediate(() => dispatchWin('message', { source: parentTarget, origin: 'http://127.0.0.1:8765', data: { type: 'watchfusion:audioflix-result', requestId: data.requestId } }));
            } else if (data.type === 'watchfusion:extension-folder') {
                setImmediate(() => dispatchWin('message', { source: parentTarget, origin: 'http://127.0.0.1:8765', data: { type: 'watchfusion:extension-folder-result', requestId: data.requestId, ok: true, message: 'Opened ext folder' } }));
            }
        }
    };
    function dispatchWin(type, ev) {
        for (const fn of [...(winListeners.get(type) || [])]) fn(ev);
    }

    const providers = [];
    const windowObj = {
        parent: parentTarget,
        AudioContext: FakeAudioContext,
        addEventListener: (t, fn) => { if (!winListeners.has(t)) winListeners.set(t, []); winListeners.get(t).push(fn); },
        removeEventListener: (t, fn) => { winListeners.set(t, (winListeners.get(t) || []).filter((f) => f !== fn)); },
        watchPartyProviders: { register: (p) => providers.push(p) },
        WatchFusionLivePeer: class {
            constructor(opts) { peerOpts = opts; }
            stop() {}
            control(a, v) { peerControls.push([a, v]); }
            async audioSyncSample() { return { estimatedPlayoutTimestamp: 5000 }; }
            syncAudio(s) { syncSent.push(s); }
            async diagnostics() { return [{ state: 'connected' }]; }
        },
        watchFusionRoomSyncLog: { note() {} }
    };
    let reqCounter = 0;
    const sandbox = {
        window: windowObj,
        document: { activeElement: null, createElement: (t) => new FakeEl(t) },
        location: { origin: 'http://127.0.0.1:8787' },
        navigator: { userAgent: 'Desktop', maxTouchPoints: 0 },
        localStorage, storage, $,
        state: { source: null },
        roomId: 'RM1',
        session: { memberId: 'm1' },
        isHost: () => true,
        isTryCloudflare: false,
        apiUrl: (p) => 'http://127.0.0.1:8787' + p,
        makeClientId: () => 'cid-' + (++reqCounter),
        setStatus: (m) => statusLog.push(m),
        render: () => {},
        applySoloSource: (s) => { sandbox.state.source = s; },
        copyText: async () => true,
        setCopyButtonFeedback: () => {},
        fetch: async (url) => {
            if (url.endsWith('/api/live')) return { ok: true, json: async () => ({ id: 'live-1', publisherToken: 'pt1', viewerToken: 'vt1' }) };
            if (url.includes('/room')) return { ok: true, json: async () => ({ state: { source: { kind: 'live', mode: 'audioflix', streamId: 'live-1', title: 'Audioflix' } } }) };
            return { ok: true, json: async () => ({ ok: true }) };
        },
        performance: { now: () => 1000 },
        setTimeout: (fn, ms) => { const t = setTimeout(fn, ms); t.unref?.(); return t; },
        clearTimeout,
        setInterval: () => 1,
        clearInterval: () => {},
        Promise, Map, Array, Object, Number, String, Math, JSON, URL, Error
    };

    const abs = path.join(ROOT, 'tools/WatchFusion/public/client/live-source.js');
    vm.runInNewContext(fs.readFileSync(abs, 'utf8'), sandbox, { filename: abs });
    assert.equal(providers.length, 1);

    // Connect Audioflix via challenge handshake -> load -> stream -> autoSync -> metadata controls -> interactions.
    await $('linkAudioflixBtn').onclick();
    assert.match(statusLog.at(-1), /Audioflix connected/);
    windowObj.watchFusionLive.load(sandbox.state.source);
    assert.ok(peerOpts);
    peerOpts.onStream({ getVideoTracks: () => [{ readyState: 'live' }] });
    peerOpts.onAudioSync({ available: true, peers: 3, delayMs: 85 });
    assert.match($('liveAudioSyncValue').textContent, /Auto \+85 ms/);

    peerOpts.onMetadata({
        title: 'Song A', group: 'Mix', paused: false, currentTime: 65, duration: 200, rate: 1, volume: 0.7,
        shuffle: true, loop: false, canReorder: true, index: 0, status: 'Playing',
        actions: [{ id: 'next', label: 'Next', pressed: false }],
        queue: [{ title: 'Song A' }, { title: 'Song B' }]
    });
    assert.equal($('liveTime').textContent, '1:05 / 3:20');
    assert.equal($('liveQueue').children.length, 2);

    // Delegated action click, seek/rate/volume controls, stats, audioSync toggle, folder open, and unload.
    const jumpBtn = $('liveQueue').children[1].children[0];
    $('liveControls').dispatch('click', { target: jumpBtn });
    assert.deepEqual(peerControls.at(-1), ['jump', 1]);
    $('liveSeek').value = '42'; $('liveSeek').onchange();
    $('liveRate').value = '1.25'; $('liveRate').onchange();
    $('liveVolume').valueAsNumber = 0.5; $('liveVolume').dispatch('input'); $('liveVolume').dispatch('change');
    $('liveAudioSyncAuto').checked = false; $('liveAudioSyncAuto').onchange({ currentTarget: $('liveAudioSyncAuto') });
    $('liveAudioSync').value = '120'; $('liveAudioSync').oninput({ currentTarget: $('liveAudioSync') });
    await $('liveStats').onclick();
    await $('livePairFolder').onclick();
    assert.equal($('livePairFeedback').textContent, 'Opened ext folder');
    await $('liveListen').onclick();
    await $('liveStop').onclick();
    assert.equal($('liveControls').hidden, true);
});

test('Nexus-Browser machine-spaces-ui.js: targets, base command approval, paged output, room grants, and requests', async () => {
    const els = new Map();
    const byId = (id) => { if (!els.has(id)) els.set(id, new FakeEl('div', id)); return els.get(id); };
    const sent = [];
    let sockCfg = null;
    const dialogs = [];

    const roomItem = new FakeEl('div');
    roomItem.className = 'dex-room-item active';
    roomItem.dataset.roomId = 'room-9';
    byId('dexRoomList').appendChild(roomItem);
    byId('dexModePanel').dataset.humanInput = 'enabled';
    byId('targetClassSelect').value = 'terminal-origin';

    const sandbox = {
        globalThis: null,
        document: { getElementById: byId, createElement: (t) => new FakeEl(t) },
        location: { protocol: 'http:', host: '127.0.0.1:9222' },
        localStorage: { getItem: () => null, setItem() {} },
        CSS: { escape: (s) => s },
        MutationObserver: class { observe() {} },
        BrowserAiBridgeUiSocket: {
            createClient: (cfg) => {
                sockCfg = cfg;
                return { connect() { cfg.onPhase({ phase: 'connected' }); cfg.onOpen(); }, stop() {}, send: (m) => { sent.push(m); return true; } };
            }
        },
        BrowserAiBridgeMachineDialog: {
            confirm: async (t) => { dialogs.push(['confirm', t]); return true; },
            prompt: async (t) => { dialogs.push(['prompt', t]); return 'CHALLENGE-OK'; }
        },
        BrowserAiBridgeMachineHumanGate: { authorize: (p) => ({ ...p, gated: true }) },
        Map, Set, Array, Object, String, Date, Math, Error
    };
    sandbox.globalThis = sandbox;
    const abs = path.join(ROOT, 'tools/Nexus-Browser/public/machine-spaces-ui.js');
    vm.runInNewContext(fs.readFileSync(abs, 'utf8'), sandbox, { filename: abs });

    // Targets update -> prepare base command -> high-risk prepared approval -> started -> complete -> paginated output.
    sockCfg.onMessage({
        type: 'machine_targets_update',
        targetTypes: [{ id: 'ps', name: 'PowerShell' }],
        targets: [{ id: 't1', title: 'Repo Shell', type: 'ps', cwd: 'C:\\EveOS', busy: false }],
        selectedTarget: { id: 't1' }
    });
    assert.match(byId('targetStatus').textContent, /Repo Shell/);

    byId('prompt').value = 'git status';
    byId('sendPrompt').click();
    const prepMsg = sent.find((m) => m.type === 'machine_prepare_command');
    assert.ok(prepMsg);
    await sockCfg.onMessage({
        type: 'machine_command_prepared', requestId: prepMsg.requestId, approvalId: 'ap-1',
        targetId: 't1', command: 'git status', risk: 'high', challenge: 'CHALLENGE-OK'
    });
    assert.ok(sent.some((m) => m.type === 'machine_approve_command' && m.challenge === 'CHALLENGE-OK'));

    sockCfg.onMessage({ type: 'machine_command_started', requestId: prepMsg.requestId, targetId: 't1' });
    sockCfg.onMessage({ type: 'machine_command_complete', requestId: prepMsg.requestId, state: 'completed', exitCode: 0, outputId: 'out-1' });
    sockCfg.onMessage({ type: 'machine_output_page', requestId: prepMsg.requestId, outputId: 'out-1', offset: 0, nextOffset: 5, totalChars: 10, stream: 'combined', text: 'hello' });
    const moreBtn = byId('transcript').querySelector('[data-machine-more]');
    assert.ok(moreBtn);
    moreBtn.click();
    assert.ok(sent.some((m) => m.type === 'machine_output_page' && m.offset === 5));

    // Room snapshot with active grants, resources, live & historical terminal + filesystem requests.
    sockCfg.onMessage({
        type: 'machine_room_snapshot', roomId: 'room-9',
        spaces: [{
            id: 'sp-1', name: 'Dev Space', archived: false,
            grant: { enabled: true, policy: 'repo-safe-v1', repoRoot: 'C:\\EveOS' },
            fileGrants: [{ id: 'fg-1', enabled: true, mode: 'persistent', capabilities: ['files.read'], repoRoot: 'C:\\EveOS', targetId: 't1', usesRemaining: 1 }],
            resources: [{ id: 't1', title: 'Repo Shell', type: 'ps', cwd: 'C:\\EveOS', available: true }],
            requests: [
                { id: 'r1', actorName: 'Nova', terminalId: 't1', state: 'approval-required', approvalId: 'ap-2', command: 'npm test', risk: 'low', outputId: 'out-1', createdAt: '2027-01-02T00:00:02Z' },
                { id: 'r2', actorName: 'Nova', terminalId: 't1', state: 'completed', approvalMode: 'repo-safe-v1', exitCode: 0, bytes: 12, preview: 'ok', createdAt: '2027-01-02T00:00:00Z' }
            ],
            fileRequests: [
                { id: 'fr1', actorName: 'Iris', terminalId: 't1', capability: 'files.read', state: 'completed', grantId: 'fg-1', operationSummary: 'read README.md', operationDigest: 'abcdef123456', resultSummary: 'ok', createdAt: '2027-01-02T00:00:01Z' }
            ]
        }]
    });
    assert.match(byId('machineSpaceStatus').textContent, /Dev Space/);
    assert.ok(byId('machineSpaceRequests').children.length >= 2);

    // Trigger toolbar actions (create/archive space, attach, stop target, captureLatest, denied & error messages).
    byId('machineCreateSpace').click();
    byId('machineArchiveSpace').click();
    byId('machineAttach').click();
    byId('captureLatest').click();
    byId('stopTerminalTarget').click();
    await new Promise((r) => setImmediate(r));
    sockCfg.onMessage({ type: 'machine_command_denied', requestId: 'r-den' });
    sockCfg.onMessage({ type: 'error', code: 'MACHINE_BUSY', message: 'busy' });
    assert.ok(sent.some((m) => m.type === 'machine_create_space'));
    assert.ok(sent.some((m) => m.type === 'machine_archive_space'));
    assert.ok(sent.some((m) => m.type === 'machine_stop_target'));
});
