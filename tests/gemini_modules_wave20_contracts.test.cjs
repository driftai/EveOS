'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { makeMiniEl } = require('./helpers/mini_dom_harness.cjs');

const ROOT = path.resolve(__dirname, '..');

function runScript(relPath, ctx) {
    const filename = path.join(ROOT, relPath);
    vm.runInContext(fs.readFileSync(filename, 'utf8'), ctx, { filename });
}

test('geminiServerControl.connection handles auth, manual stop, ownership transfer, boot readiness, and disconnect', async () => {
    const listeners = Object.create(null);
    const statuses = [];
    const connected = [];
    const closed = [];
    const rootEl = makeMiniEl('div', 'gemini-ui-root');
    const textInput = makeMiniEl('textarea', 'textInput');
    const sendButton = makeMiniEl('button', 'sendButton');
    let prefEnabled = true;
    let manualStop = false;
    let autoRecover = false;
    const state = { running: false, desiredRunning: true, connectionPhase: 'idle', message: '' };
    const ctx = {
        console: { warn() {}, log() {}, error() {} },
        WebSocket: { CONNECTING: 0, OPEN: 1, CLOSING: 2, CLOSED: 3 },
        CustomEvent: class { constructor(type, init = {}) { this.type = type; this.detail = init.detail; } },
        Promise, setTimeout: (fn) => { fn(); return 1; }, clearTimeout() {},
        setInterval: () => 1, clearInterval() {},
        document: { getElementById: (id) => ({ 'gemini-ui-root': rootEl, textInput, sendButton }[id] || null) },
        addEventListener: (t, fn) => { (listeners[t] = listeners[t] || []).push(fn); },
        removeEventListener: (t, fn) => { if (listeners[t]) listeners[t] = listeners[t].filter((f) => f !== fn); },
        dispatchEvent: (ev) => { for (const fn of listeners[ev.type] || []) fn(ev); return true; },
        updateConnectionStatus: (s, m) => statuses.push([s, m]),
        GeminiServerControlRuntime: {
            stateApi: {
                state, publish() {},
                isManualStopActive: () => manualStop,
                setConnectionPreference: (v) => { prefEnabled = !!v; },
                isConnectionPreferenceEnabled: () => prefEnabled,
                clearMissingCredentialGateIfVaultReady: () => false,
                shouldAutoRecoverDisabledConnection: () => autoRecover,
            },
        },
        SocketGlobalState: { credentialRequired: false, isConnecting: false, sessionOwnershipTransferred: false, geminiApiReady: true },
        SocketConnectionCore: { connect: () => connected.push('core'), EventHandlers: {} },
        webSocket: null,
        __EVE_GEMINI_SESSION_AUTHORIZED: false,
    };
    ctx.window = ctx;
    vm.createContext(ctx);
    runScript('js/modules/gemini/server_control/geminiServerControl.connection.js', ctx);
    const api = ctx.GeminiServerControlRuntime.connectionApi;

    // Unauthorized -> passive
    assert.equal(await api.reconcileClientConnection(), false);
    assert.equal(state.connectionPhase, 'passive');

    // Manual stop closes active socket
    ctx.__EVE_GEMINI_SESSION_AUTHORIZED = true;
    manualStop = true;
    ctx.webSocket = { readyState: 1, close: (c, r) => closed.push([c, r]) };
    assert.equal(await api.reconcileClientConnection(), false);
    assert.equal(state.connectionPhase, 'manual-stop');
    assert.equal(closed.length, 1);
    manualStop = false;
    ctx.webSocket = null;

    // Ownership transferred
    ctx.SocketGlobalState.sessionOwnershipTransferred = true;
    assert.equal(await api.reconcileClientConnection(), false);
    assert.equal(state.connectionPhase, 'ownership-transferred');
    ctx.SocketGlobalState.sessionOwnershipTransferred = false;

    // Offline while desiredRunning -> recovering
    state.running = false;
    state.desiredRunning = true;
    assert.equal(await api.reconcileClientConnection(), false);
    assert.equal(state.connectionPhase, 'recovering');

    // Running + credentialRequired gate
    state.running = true;
    ctx.SocketGlobalState.credentialRequired = true;
    assert.equal(await api.reconcileClientConnection(), false);
    assert.equal(state.connectionPhase, 'credentials-required');
    ctx.SocketGlobalState.credentialRequired = false;

    // Running + disabled pref auto-recovers and boots workspace to connect
    prefEnabled = false;
    autoRecover = true;
    rootEl.dataset.geminiMonitorView = 'full';
    ctx.__loadGeminiScriptsNow = async () => {
        ctx.__GEMINI_WORKSPACE_READY = true;
        ctx.__GEMINI_SOCKET_READY = true;
        ctx.sendTextMessage = () => {};
    };
    assert.equal(await api.reconcileClientConnection(), true);
    assert.equal(prefEnabled, true);
    assert.deepEqual(connected, ['core']);

    // Already OPEN socket reports connected
    ctx.webSocket = { readyState: 1, close: (c, r) => closed.push([c, r]) };
    assert.equal(await api.reconcileClientConnection(), true);
    assert.equal(state.connectionPhase, 'connected');
    api.disconnectClient();
    assert.equal(closed.length, 2);

    // Boot error captured cleanly
    ctx.webSocket = null;
    ctx.__loadGeminiScriptsNow = async () => { throw new Error('script failed'); };
    assert.equal(await api.bootWorkspaceForConnection(), false);
    assert.equal(state.connectionPhase, 'workspace-error');
});

test('searchMonitorUpdates installs panel, renders plan, confirms/cancels restarts, and handles provider reload', async () => {
    const html = makeMiniEl('html');
    const host = makeMiniEl('div');
    const toolbar = makeMiniEl('div', '', { className: 'gemini-monitor-shell-toolbar' });
    const actions = makeMiniEl('div', '', { className: 'gemini-monitor-toolbar-actions' });
    const reloadUi = makeMiniEl('button');
    reloadUi.setAttribute('data-search-monitor-reload-ui', '');
    actions.appendChild(reloadUi);
    toolbar.appendChild(actions);
    const workspace = makeMiniEl('div');
    workspace.setAttribute('data-ai-home-workspace', '');
    const note = makeMiniEl('p', '', { className: 'gemini-monitor-workspace-note' });
    workspace.appendChild(note);
    const providerBtn = makeMiniEl('button', '', { textContent: 'Reload Gemini' });
    providerBtn.dataset.providerReload = 'gemini';
    host.append(toolbar, workspace, providerBtn);
    html.appendChild(host);

    const docListeners = Object.create(null);
    const storage = new Map();
    let reloadedPage = 0;
    const applied = [];
    const restarted = [];
    let currentPlan = {
        changed: true,
        actions: [
            { component: 'gemini', label: 'Gemini', action: 'restartService' },
            { component: 'web', label: 'EveOS UI', action: 'reloadPage' },
            { component: 'localControl', label: 'Local Control', action: 'replaceControlPlane' },
        ],
    };

    const ctx = {
        console: { warn() {}, log() {}, error() {} },
        WeakSet, Promise, Date, Object, Array, String, JSON,
        setTimeout: (fn) => { fn(); return 1; },
        queueMicrotask: (fn) => fn(),
        MutationObserver: class { observe() {} },
        sessionStorage: {
            getItem: (k) => storage.get(k) ?? null,
            setItem: (k, v) => storage.set(k, String(v)),
            removeItem: (k) => storage.delete(k),
        },
        location: { reload: () => { reloadedPage += 1; } },
        document: {
            documentElement: html,
            createElement: (tag) => makeMiniEl(tag),
            querySelectorAll: (sel) => html.querySelectorAll(sel),
            addEventListener: (t, fn) => { (docListeners[t] = docListeners[t] || []).push(fn); },
        },
        EveOSLocalControl: {
            baseUrl: () => 'http://127.0.0.1:9082',
            fetchJson: async (url) => {
                if (url.endsWith('/api/gemini-server/status')) return { payload: { running: true } };
                if (url.endsWith('/api/control-plane/health')) {
                    return { payload: { running: true, instanceId: 'new-id', sourceFingerprint: 'fp2', scopedStartup: true } };
                }
                return { payload: { running: false } };
            },
        },
        EveOSServiceReload: {
            checkUpdates: async () => currentPlan,
            restart: async (svc) => {
                restarted.push(svc);
                if (svc === 'localControl') return { previousInstanceId: 'old-id', expectedSourceFingerprint: 'fp2' };
                return { serviceRestarted: true };
            },
            markApplied: async (comp) => applied.push(comp),
        },
    };
    ctx.window = ctx;
    vm.createContext(ctx);
    runScript('js/modules/gemini/search_monitor/searchMonitorUpdates.js', ctx);

    const api = ctx.EveOSSearchMonitorUpdates;
    assert.ok(toolbar.querySelector('[data-search-monitor-check-updates]'));
    const panel = host.querySelector('[data-search-monitor-update-panel]');
    assert.ok(panel);

    await api.checkUpdates(host);
    assert.equal(panel.hidden, false);
    assert.equal(panel.querySelector('[data-update-stage]').textContent, 'Review');

    // First applyRestarts enters Confirm stage; second executes restarts in order (non-control first, control last)
    await api.applyRestarts(host);
    assert.equal(panel.querySelector('[data-update-stage]').textContent, 'Confirm');
    currentPlan = { changed: false, actions: [] };
    await api.applyRestarts(host);
    assert.deepEqual(restarted, ['gemini', 'localControl']);
    assert.deepEqual(applied, ['gemini', 'localControl']);
    assert.equal(panel.querySelector('[data-update-stage]').textContent, 'Ready');

    // Page reload two-step confirmation via delegated document click
    const fireClick = (target) => {
        for (const fn of docListeners.click || []) {
            fn({ target, preventDefault() {}, stopImmediatePropagation() {} });
        }
    };
    fireClick(reloadUi);
    assert.equal(panel.querySelector('[data-update-stage]').textContent, 'Confirm');
    fireClick(reloadUi);
    assert.equal(reloadedPage, 1);
    assert.equal(storage.get('eveos-lane4-browser-reload-pending'), '1');

    // Provider quick reload button
    fireClick(providerBtn);
    await new Promise((r) => setTimeout(r, 15));
    assert.equal(providerBtn.disabled, false);
});

test('ingestCoordinator schedules waveform RMS bars and routes interim, handoff, sequential, worklet, and fallback audio', async () => {
    const renderedBars = [];
    const playerEl = makeMiniEl('div', '', {
        className: 'audio-player-container',
        isPlaying: false,
        _renderWaveBars: (bars) => renderedBars.push(bars),
    });
    const body = makeMiniEl('body');
    body.appendChild(playerEl);

    let nowMs = 1000;
    const rafQueue = [];
    const timerQueue = [];
    const messages = [];
    const calls = [];
    const ctx = {
        console: { log() {}, warn() {}, error() {} },
        Promise, Set, Array, Math, Number, Date, Error,
        atob: (b64) => Buffer.from(b64, 'base64').toString('binary'),
        performance: { now: () => nowMs },
        setTimeout: (fn) => { const id = timerQueue.length + 1; timerQueue.push(fn); return id; },
        clearTimeout() {},
        requestAnimationFrame: (fn) => { rafQueue.push(fn); return rafQueue.length; },
        document: { body, querySelectorAll: () => [playerEl] },
        playProcessedAudio: true,
        sequentialAudioPlay: true,
        autoAudioPlay: true,
        workletNode: { port: {} },
        audioInputContext: { state: 'suspended', currentTime: 0.5, usingWorklet: true, usingFallback: false, resume: async () => { ctx.audioInputContext.state = 'running'; } },
        displayMessage: (m) => messages.push(m),
        stopAllAudioPlayback: () => calls.push('stopAll'),
        base64ToArrayBuffer: (b64) => Buffer.from(b64, 'base64').buffer,
        playAudioWithFallbackMethod: (buf) => calls.push(['fallback', buf.byteLength]),
        AudioIngestCore: {
            InterimIngestHandler: {
                activeSources: [],
                _streaming: false,
                playInterimAudio: async () => calls.push('interim'),
                isStillStreaming: () => ctx.AudioIngestCore.InterimIngestHandler._streaming,
                reset: () => calls.push('interimReset'),
            },
            SequentialIngestHandler: {
                handleSequentialIngest: async () => calls.push('sequential'),
            },
            WorkletIngestHandler: {
                playViaWorklet: async () => calls.push('worklet'),
            },
            ErrorRecoveryHandler: {
                handleIngestError: async (err) => calls.push(['err', err.message]),
            },
        },
    };
    ctx.window = ctx;
    vm.createContext(ctx);
    runScript('js/modules/gemini/agentic/audio_proc/playback_proc/audio_injest_core/ingestCoordinator.js', ctx);

    // Waveform PCM scheduling & loop settling
    assert.equal(ctx.EveLiveWaveform.setSyncDelay(40), 40);
    assert.equal(ctx.EveLiveWaveform.getSyncDelay(), 40);
    const pcm = Buffer.alloc(64);
    for (let i = 0; i < 32; i += 1) pcm.writeInt16LE(12000, i * 2);
    ctx.EveLiveWaveform.queueFromPcm(pcm.toString('base64'), playerEl, { durationMs: 40, startInMs: 0 });
    while (timerQueue.length) timerQueue.shift()();
    while (rafQueue.length) {
        const fn = rafQueue.shift();
        nowMs += 10;
        fn();
    }
    assert.ok(renderedBars.length >= 1);
    assert.ok(renderedBars[0].some((v) => v > 0.1));
    ctx.EveLiveWaveform.reset();
    // Switch setTimeout back to immediate for async playback handoff waits below.
    ctx.setTimeout = (fn) => { fn(); return 1; };

    // Null chunk skip & master toggle off
    await ctx.injestAudioChuckToPlay(null, true);
    ctx.playProcessedAudio = false;
    await ctx.injestAudioChuckToPlay('AAAA', true);
    assert.deepEqual(calls, []);
    ctx.playProcessedAudio = true;

    // Interim chunk
    await ctx.injestAudioChuckToPlay('AAAA', false, playerEl);
    assert.equal(ctx.audioInputContext.state, 'running');
    assert.deepEqual(calls, ['interim']);

    // Turn handoff while interim still streaming (sequential enabled -> archives; disabled -> leaves live stream)
    ctx.AudioIngestCore.InterimIngestHandler._streaming = true;
    await ctx.injestAudioChuckToPlay('AAAA', true);
    assert.equal(calls.at(-1), 'sequential');
    ctx.sequentialAudioPlay = false;
    const beforeLen = calls.length;
    await ctx.injestAudioChuckToPlay('AAAA', true);
    assert.equal(calls.length, beforeLen);

    // Non-streamed worklet path, then fallback path, then error recovery path
    ctx.AudioIngestCore.InterimIngestHandler._streaming = false;
    await ctx.injestAudioChuckToPlay('AAAA', true);
    assert.ok(calls.includes('worklet'));

    ctx.audioInputContext.usingWorklet = false;
    ctx.audioInputContext.usingFallback = true;
    await ctx.injestAudioChuckToPlay('AAAA', true);
    assert.ok(calls.some((c) => Array.isArray(c) && c[0] === 'fallback'));

    ctx.audioInputContext.usingFallback = false;
    await ctx.injestAudioChuckToPlay('AAAA', true);
    assert.ok(calls.some((c) => Array.isArray(c) && c[0] === 'err'));
});

function selfTalkRig() {
    const data = new Map([['aiSelftalkEnabled', 'true']]), sent = [], handlers = [], delays = [], cleared = [];
    const toggle = {
        parentElement: { classList: { contains: v => v === 'mdl-switch', add() {}, remove() {} } },
        addEventListener(type, fn) { if (type === 'change') handlers.push(fn); },
    };
    const ctx = vm.createContext({
        console: { log() {}, error() {}, warn() {} }, WebSocket: { OPEN: 1 },
        webSocket: { readyState: 1, send: raw => sent.push(JSON.parse(raw)) },
        document: { getElementById: id => id === 'aiSelftalkToggle' ? toggle : null },
        localStorage: { getItem: k => data.get(k), setItem: (k, v) => data.set(k, v) },
        setTimeout(fn, ms) { delays.push(ms); return fn; }, clearTimeout(fn) { cleared.push(fn); },
        setInterval(fn, ms) { assert.equal(ms, 5000); return fn; }, clearInterval(fn) { cleared.push(fn); },
    });
    ctx.window = ctx;
    const base = 'js/modules/gemini/agentic/self_talk/ai_self_talk_features/ai_self_talk_core/';
    for (const name of ['selfTalkState', 'selfTalkExecution', 'selfTalkToggleHandler']) runScript(base + name + '.js', ctx);
    const { State: state, Execution: exec, UI } = ctx.AiSelfTalkAgentic;
    Object.assign(state, { prompt: 'prompt', systemMessage: 'instruction', baseDelay: 5000, maxDelayOffset: 0 });
    UI.initializeToggleHandler();
    function change(value) {
        toggle.checked = value;
        handlers.forEach(fn => fn.call(toggle));
    }
    return { ctx, state, exec, UI, sent, data, delays, cleared, change };
}

test('a self-talk timer belongs to its original session and cannot displace a newer timer', () => {
    const { ctx, state, exec, sent, change, cleared } = selfTalkRig();
    change(true);
    const first = state.timeout;
    ctx.webSocket = { ...ctx.webSocket };
    first();
    assert.deepEqual(sent, []);
    assert.equal(state.timeout, null);
    state.heartbeatInterval();
    const second = state.timeout;
    exec.initiateSelftalk();
    const latest = state.timeout;
    assert.ok(cleared.includes(second));
    second();
    assert.equal(state.timeout, latest);
    latest();
    assert.deepEqual(sent, [{ realtime_input: { media_chunks: [{ mime_type: 'text/plain', data: 'instruction\n\nprompt' }] },
        is_selftalk: true }]);
    assert.equal(state.timeout, null);
});

test('self-talk binds once, backs off long streaks and cancels both timers on disable', () => {
    const { ctx, UI, state, data, delays, cleared, change, sent } = selfTalkRig();
    UI.initializeToggleHandler();
    assert.equal(state.isEnabled, false);
    assert.equal(data.get('aiSelftalkEnabled'), 'false');
    change(true);
    assert.deepEqual(delays, [5000]);
    const beat = state.heartbeatInterval;
    beat();
    assert.deepEqual(delays, [5000]);
    state.timeout();
    state.consecutiveCount = state.maxConsecutiveLimit;
    beat();
    assert.equal(delays.at(-1), 15000);
    ctx.webSocket.send = () => { throw Error('closed'); };
    state.timeout();
    assert.equal(state.consecutiveCount, 0);
    beat();
    const pending = state.timeout;
    change(false);
    assert.ok(cleared.includes(beat) && cleared.includes(pending));
    assert.equal(state.timeout, null);
    assert.equal(state.heartbeatInterval, null);
    pending();
    assert.equal(sent.length, 1);
    assert.equal(data.get('aiSelftalkEnabled'), 'false');
});
