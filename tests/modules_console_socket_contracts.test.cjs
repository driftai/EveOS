'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function makeSimpleEl(tag = 'div') {
    const attrs = new Map();
    const listeners = Object.create(null);
    let text = '';
    return {
        tagName: tag.toUpperCase(),
        type: '',
        checked: false,
        disabled: false,
        className: '',
        get textContent() { return text; },
        set textContent(v) { text = String(v ?? ''); if (text === '') this.children = []; },
        title: '',
        src: '',
        loading: '',
        dataset: Object.create(null),
        style: Object.create(null),
        children: [],
        setAttribute(k, v) { attrs.set(k, String(v)); },
        getAttribute(k) { return attrs.get(k) ?? null; },
        appendChild(c) { this.children.push(c); return c; },
        append(...xs) { this.children.push(...xs); },
        addEventListener(t, fn) { (listeners[t] = listeners[t] || []).push(fn); },
        emit(t) { for (const fn of listeners[t] || []) fn(); },
        findAll(pred) {
            const out = [];
            const walk = (n) => {
                if (pred(n)) out.push(n);
                for (const c of n.children || []) walk(c);
            };
            walk(this);
            return out;
        },
    };
}

function loadScript(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

test('EveOSConsolePanel renders offline fallback, merges preference replies, starts services, toggles live view, and restarts running service', async () => {
    const host = makeSimpleEl('div');
    const fetchCalls = [];
    const restartCalls = [];
    let online = false;
    let payloadReply = {
        ok: true,
        default: false,
        envForced: false,
        keepLocalControlAfterToolStop: false,
        controlPlanePort: 9082,
        services: [
            { key: 'web', label: 'EveOS localhost', running: true, available: true, ports: [8765], headless: false, overridden: false },
            { key: 'watchFusion', label: 'WatchFusion', running: false, available: true, ports: [9087], headless: true, overridden: true },
        ],
    };

    const win = {
        EveOSPortRegistry: { get: (_name, fb) => fb },
        EveOSLocalControl: {
            baseUrl: () => 'http://127.0.0.1:9082',
            fetchJson: async (url, options) => {
                fetchCalls.push({ url, options });
                if (!online) throw new Error('offline');
                if (options?.method === 'POST') {
                    const body = JSON.parse(options.body);
                    if (body.service === 'web') {
                        return { preferencesOnly: true, default: false, envForced: false, keepLocalControlAfterToolStop: false, services: [{ key: 'web', headless: body.headless, overridden: true }] };
                    }
                    return { preferencesOnly: true, default: false, envForced: false, keepLocalControlAfterToolStop: body.keepLocalControlAfterToolStop, services: [] };
                }
                return payloadReply;
            },
            ensure: async () => { online = true; return { ok: true }; },
        },
        EveOSServiceReload: {
            restart: async (key, opts) => { restartCalls.push({ key, opts }); return { message: `${key} reloaded` }; },
        },
    };
    const ctx = vm.createContext({
        window: win,
        document: {
            querySelector: (sel) => (sel.includes('eveosConsolePanel') ? host : null),
            createElement: (tag) => makeSimpleEl(tag),
        },
        Map,
    });

    loadScript(ctx, 'js/modules/core/eveos-console-panel.js');
    const panelApi = win.EveOSConsolePanel;
    assert.ok(panelApi);

    // 1. Offline refresh renders disconnected fallback notice + disabled controls
    assert.equal(await panelApi.refresh(), null);
    assert.ok(host.findAll((n) => String(n.textContent).includes('Local Services controls are offline')).length >= 1);

    // 2. startLocalServices uses EveOSLocalControl.ensure -> becomes online and caches payload
    const started = await panelApi.startLocalServices();
    assert.equal(started.services.length, 2);
    assert.equal(panelApi.getLastPayload().services[0].running, true);

    // 3. setConsole merges preferencesOnly without wiping running/ports state
    await panelApi.setConsole('web', true);
    assert.equal(panelApi.getLastPayload().services[0].headless, true);
    assert.equal(panelApi.getLastPayload().services[0].running, true);

    // 4. setCloseLocalControlAfterToolStop updates keepLocalControlAfterToolStop
    await panelApi.setCloseLocalControlAfterToolStop(false);
    assert.equal(panelApi.getLastPayload().keepLocalControlAfterToolStop, true);

    // 5. Clicking "Show live view" mounts localhost iframe; clicking Restart invokes EveOSServiceReload.restart
    const liveBtn = host.findAll((n) => n.tagName === 'BUTTON' && n.textContent === 'Show live view')[0];
    assert.ok(liveBtn && !liveBtn.disabled);
    liveBtn.emit('click');
    assert.ok(host.findAll((n) => n.tagName === 'IFRAME' && n.src.includes('8765/EveOS.html')).length === 1);

    const restartBtn = host.findAll((n) => n.tagName === 'BUTTON' && n.dataset.eveosServiceRestart === 'web')[0];
    assert.ok(restartBtn && !restartBtn.disabled);
    restartBtn.emit('click');
    await new Promise((r) => setImmediate(r));
    assert.equal(restartCalls.length, 1);
    assert.equal(restartCalls[0].key, 'web');
    assert.equal(restartCalls[0].opts.port, 8765);

    // 6. envForced notice renders cleanly
    panelApi.render({ ...payloadReply, envForced: true });
    assert.ok(host.findAll((n) => String(n.textContent).includes('EVEOS_HEADLESS is set')).length === 1);
});

test('socketAudioLogic routes live tool calls, cancellations, interruptions, native suppression, and browser audio recovery', async () => {
    const dispatched = [];
    const sent = [];
    const fallbackCalls = [];
    const statuses = [];
    const displayMessages = [];
    const workletPosted = [];
    const nativeChunks = [];
    const mirrorChunks = [];
    const waveformQueued = [];
    let stopAllCalls = 0;
    let nativeStopCalls = 0;
    let nativeSuppress = true;
    let ingestAttempts = 0;
    let ingestFailOnce = false;

    const prevHandler = (ev) => fallbackCalls.push(ev.data);
    const fakeSocket = { readyState: 1, send: (m) => sent.push(JSON.parse(m)), onmessage: prevHandler };
    const win = {
        webSocket: fakeSocket,
        SocketGlobalState: { geminiApiReady: false },
        handleSocketMessage: prevHandler,
        workletNode: { port: { postMessage: (m) => workletPosted.push(m) } },
        audioQueue: [1, 2],
        generalAudioQueue: [3],
        isPlayingFromQueue: true,
        AudioContextState: { audioContextInitialized: true, audioInputContext: {} },
        audioInputContext: { state: 'suspended', resume: async () => { win.audioInputContext.state = 'running'; } },
        EveLiveWaveform: { reset() { this._reset = (this._reset || 0) + 1; }, queueFromPcm: (...a) => waveformQueued.push(a) },
        EveAudioflixNative: {
            stopStream: async () => { nativeStopCalls += 1; },
            sendGeminiChunk: async (audio, meta) => { nativeChunks.push({ audio, meta }); return true; },
            shouldSuppressBrowserPlayback: () => nativeSuppress,
        },
        EveAudioflixGemini: { mirrorAudioChunk: async (audio, meta) => mirrorChunks.push({ audio, meta }) },
        GeminiLiveToolBridge: {
            execute: async (call) => {
                if (call.name === 'boom') throw new Error('tool exploded');
                return { ok: true, value: call.args?.x ?? 42 };
            },
        },
        dispatchEvent: (ev) => dispatched.push(ev),
    };

    const ctx = vm.createContext({
        window: win,
        CustomEvent: function FakeCE(type, init) { this.type = type; this.detail = init?.detail; },
        WebSocket: { OPEN: 1 },
        Date,
        Set,
        setTimeout,
        clearTimeout,
        playProcessedAudio: true,
        playInterimAudio: true,
        autoAudioPlay: true,
        updateConnectionStatus: (st, msg) => statuses.push({ st, msg }),
        ensureAudioPlayerUI: (data) => ({ data }),
        displayMessage: (m) => displayMessages.push(m),
        stopAllAudioPlayback: () => { stopAllCalls += 1; },
        injestAudioChuckToPlay: async () => {
            ingestAttempts += 1;
            if (ingestFailOnce && ingestAttempts === 1) throw new Error('decode failed once');
        },
        console: { log() {}, warn() {}, error() {} },
    });

    loadScript(ctx, 'js/modules/gemini/client/connection_management/socket_core/socketAudioLogic.js');
    assert.equal(fakeSocket.onmessage, win.handleSocketMessage);
    assert.equal(win.handleSocketMessage.__eveLiveToolAware, true);

    // 1. Tool call executes through bridge, replies on socket, and deduplicates repeat requestId
    await win.handleSocketMessage({ target: fakeSocket, data: JSON.stringify({ type: 'gemini_tool_call', call: { requestId: 'r1', name: 'lookup', args: { x: 7 } } }) });
    await win.handleSocketMessage({ target: fakeSocket, data: JSON.stringify({ type: 'gemini_tool_call', call: { requestId: 'r1', name: 'lookup', args: { x: 7 } } }) });
    assert.equal(sent.length, 1);
    assert.equal(sent[0].type, 'gemini_tool_response');
    assert.equal(sent[0].response.value, 7);

    // 2. Failing tool call returns { ok: false, error } cleanly; ack/rejected/cancellation dispatch state; non-JSON falls through
    await win.handleSocketMessage({ target: fakeSocket, data: JSON.stringify({ type: 'gemini_tool_call', call: { requestId: 'r2', name: 'boom' } }) });
    assert.equal(sent[1].response.ok, false);
    await win.handleSocketMessage({ target: fakeSocket, data: JSON.stringify({ type: 'gemini_tool_call_cancelled', requestId: 'r3', name: 'slow' }) });
    await win.handleSocketMessage({ target: fakeSocket, data: JSON.stringify({ type: 'gemini_tool_response_ack', requestId: 'r1', name: 'lookup' }) });
    await win.handleSocketMessage({ target: fakeSocket, data: 'not-json' });
    assert.deepEqual(fallbackCalls, ['not-json']);

    // 3. Interruption cancels audio gate, clears queues, posts worklet stop, and stops native stream
    await win.handleSocketMessage({ target: fakeSocket, data: JSON.stringify({ type: 'gemini_interrupted', reason: 'user_speech' }) });
    assert.equal(win.GeminiLiveAudioGate.lastCancelReason, 'user_speech');
    assert.equal(win.audioQueue.length, 0);
    assert.equal(stopAllCalls, 1);
    assert.equal(nativeStopCalls, 1);
    assert.equal(workletPosted.length, 1);
    assert.equal(workletPosted[0].command, 'stop');

    // 4. handleAudioMessage: native-owned path suppresses browser ingest & queues waveform
    await win.handleAudioMessage({ audio: 'AAA=', sequential: true });
    assert.equal(nativeChunks.length, 1);
    assert.equal(mirrorChunks.length, 1);
    assert.equal(waveformQueued.length, 1);
    assert.equal(ingestAttempts, 0);

    // 5. handleAudioMessage: browser playback recovers on first ingest failure via retry
    nativeSuppress = false;
    ingestFailOnce = true;
    await win.handleAudioMessage({ is_transcription: true, audio_data: 'BBB=' });
    assert.equal(ingestAttempts, 2);
});
