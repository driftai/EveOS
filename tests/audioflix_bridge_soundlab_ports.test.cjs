'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const AF = 'js/modules/features/audioflix';

function loadSoundLabProxy() {
    const sockets = [];
    class FakeWebSocket {
        constructor(url) {
            this.url = url;
            this.readyState = 1;
            this.sent = [];
            this.closed = false;
            this._handlers = {};
            sockets.push(this);
        }
        addEventListener(type, fn) { (this._handlers[type] = this._handlers[type] || []).push(fn); }
        emit(type, ev = {}) { (this._handlers[type] || []).forEach((fn) => fn(ev)); }
        send(raw) { this.sent.push(JSON.parse(raw)); }
        close() { this.closed = true; this.readyState = 3; }
    }
    FakeWebSocket.OPEN = 1;
    const sandbox = {
        window: {},
        WebSocket: FakeWebSocket,
        SocketGlobalState: { WS_URL: 'ws://127.0.0.1:9999' },
        Promise, Object, Error, JSON,
        console: { log() {}, warn() {}, error() {} }
    };
    sandbox.window = sandbox;
    vm.createContext(sandbox);
    const proxyPath = path.join(ROOT, `${AF}/audioflix.soundlab.proxy.js`);
    vm.runInContext(fs.readFileSync(proxyPath, 'utf8'), sandbox, { filename: proxyPath });
    return { proxy: sandbox.EveAudioflixSoundLabProxy, sockets };
}

function loadAudioBridge() {
    let clock = 1000;
    const timers = new Map();
    let nextTimer = 1;
    const sandbox = {
        window: {},
        performance: { now: () => clock },
        setTimeout: (fn) => { const id = nextTimer++; timers.set(id, { fn, kind: 'timeout' }); return id; },
        clearTimeout: (id) => timers.delete(id),
        setInterval: (fn) => { const id = nextTimer++; timers.set(id, { fn, kind: 'interval' }); return id; },
        clearInterval: (id) => timers.delete(id),
        btoa: (bin) => Buffer.from(bin, 'binary').toString('base64'),
        Int16Array, Uint8Array, Float32Array, Math, Number, String, Object, Error, Promise,
        console: { log() {}, warn() {}, error() {} }
    };
    sandbox.window = sandbox;
    vm.createContext(sandbox);
    const bridgePath = path.join(ROOT, `${AF}/audioflix.audio.bridge.js`);
    vm.runInContext(fs.readFileSync(bridgePath, 'utf8'), sandbox, { filename: bridgePath });
    return { bridge: sandbox.EveAudioflixAudioBridge, timers, setClock: (v) => { clock = v; } };
}

test('audioflix.soundlab.proxy handshakes, relays commands/messages, and rejects on errors or premature close', async () => {
    const { proxy, sockets } = loadSoundLabProxy();
    assert.equal(proxy.socketUrl(), 'ws://127.0.0.1:9999');

    const msgs = [];
    const closedEvents = [];
    const seenSockets = [];
    const connP = proxy.connect({
        model: 'lyria-test',
        onSocket: (s) => seenSockets.push(s),
        callbacks: { onmessage: (m) => msgs.push(m), onclose: (e) => closedEvents.push(e) }
    });
    const ws = sockets[0];
    assert.equal(seenSockets[0], ws);
    ws.emit('open');
    assert.deepEqual(ws.sent[0], { sessionRole: 'sonic_forge', model: 'lyria-test', voice: 'Aoede' });
    ws.emit('message', { data: 'not-json' });
    ws.emit('message', { data: JSON.stringify({ type: 'sonic_forge_ready' }) });
    const session = await connP;
    assert.deepEqual(msgs[0], { setupComplete: {} });

    ws.emit('message', { data: JSON.stringify({ type: 'sonic_forge_message', message: { chunk: 1 } }) });
    assert.deepEqual(msgs[1], { chunk: 1 });

    await session.setWeightedPrompts({ weightedPrompts: [{ text: 'rain', weight: 1 }] });
    await session.setWeightedPrompts([{ text: 'wind', weight: 0.5 }]);
    await session.setMusicGenerationConfig({ musicGenerationConfig: { bpm: 90 } });
    await session.setMusicGenerationConfig({ bpm: 120 });
    await session.play();
    await session.pause();
    await session.stop();
    await session.resetContext();
    assert.deepEqual(ws.sent.slice(1).map((m) => m.action), [
        'set_weighted_prompts', 'set_weighted_prompts', 'set_music_generation_config',
        'set_music_generation_config', 'play', 'pause', 'stop', 'reset_context'
    ]);
    assert.deepEqual(ws.sent[2].prompts, [{ text: 'wind', weight: 0.5 }]);
    assert.deepEqual(ws.sent[4].config, { bpm: 120 });

    session.close();
    assert.equal(ws.sent.at(-1).action, 'close');
    await assert.rejects(session.play(), /not open/);
    ws.emit('close', { code: 1000, reason: 'done', wasClean: true });
    assert.equal(closedEvents[0].code, 1000);

    // Error event, is_error payload, & premature close reject cleanly.
    const errSeen = [];
    const pErr = proxy.connect({ callbacks: { onerror: (e) => errSeen.push(e.reason) } });
    sockets[1].emit('message', { data: JSON.stringify({ type: 'sonic_forge_error', message: 'bad key' }) });
    await assert.rejects(pErr, /bad key/);
    assert.equal(errSeen[0], 'bad key');

    const pNetErr = proxy.connect({ callbacks: { onerror: (e) => errSeen.push(e.reason) } });
    sockets[2].emit('error');
    await assert.rejects(pNetErr, /Could not reach/);

    const pClose = proxy.connect({});
    sockets[3].emit('close', { code: 1006, reason: 'dropped', wasClean: false });
    await assert.rejects(pClose, /dropped/);
});

test('audioflix.audio.bridge encodes clamped PCM, tracks timelines, pumps stream chunks, and propagates rejections', async () => {
    const { bridge, timers, setClock } = loadAudioBridge();
    assert.equal(bridge.CHUNK_SECONDS, 0.5);
    assert.equal(bridge.LEAD_SECONDS, 3.0);
    const samples = new Float32Array([2.0, -2.0, 0.5, 0]);
    const b64 = bridge.encodePcm(samples, 0, 4, 0.5);
    const bytes = Buffer.from(b64, 'binary' ? 'base64' : 'base64');
    const pcm = new Int16Array(bytes.buffer, bytes.byteOffset, bytes.byteLength / 2);
    assert.equal(pcm[0], 32767);
    assert.equal(pcm[1], -32768);
    assert.equal(Math.round(pcm[2] / 100), 82);
    assert.equal(pcm[3], 0);

    // Zero-duration timeline does not arm an interval; stopped timeline freezes time.
    const zeroTl = bridge.createTimeline({ duration: 0, startAt: 0 });
    assert.equal(zeroTl.currentTime(), 0);
    zeroTl.stop();

    const progress = [];
    let ended = 0;
    const tl = bridge.createTimeline({ duration: 2, startAt: 0.5, onProgress: (c, d) => progress.push([c, d]), onEnded: () => { ended += 1; } });
    assert.equal(tl.currentTime(), 0.5);
    setClock(3500);
    for (const entry of Array.from(timers.values())) entry.fn();
    assert.equal(ended, 1);
    assert.equal(progress.at(-1)[0], 2);
    tl.stop();

    assert.throws(() => bridge.createStream({}), /decoded AudioBuffer/);

    const chunks = [];
    let stopRemoteCalls = 0;
    let streamEnded = 0;
    const audioBuf = { sampleRate: 100, getChannelData: () => new Float32Array(100) };
    const stream = bridge.createStream({
        buffer: audioBuf,
        volume: 0.8,
        stopRemote: async () => { stopRemoteCalls += 1; },
        sendChunk: async (data, meta) => { chunks.push({ data, meta }); return true; },
        onEnded: () => { streamEnded += 1; }
    });
    assert.equal(await stream.ready, true);
    assert.equal(stopRemoteCalls, 1);
    assert.equal(chunks.length, 2);
    assert.deepEqual(chunks[0].meta, { sampleRate: 100, channels: 1 });
    stream.setVolume(0.2);
    for (const entry of Array.from(timers.values())) entry.fn();
    assert.equal(streamEnded, 1);
    await stream.stop({ clearRemote: false });
    assert.equal(stopRemoteCalls, 1);

    const errors = [];
    const badStream = bridge.createStream({
        buffer: audioBuf,
        clearBeforeStart: false,
        sendChunk: async () => false,
        onError: (e) => errors.push(e.message)
    });
    assert.equal(await badStream.ready, false);
    assert.match(errors[0], /rejected/);
});

test('stopping a live timeline cancels its progress timer without reporting completion', () => {
    const { bridge, timers } = loadAudioBridge();
    const timeline = bridge.createTimeline({ duration: 42, onEnded: assert.fail });
    assert.strictEqual(timers.size, 1);
    timeline.stop();
    timeline.stop();
    assert.strictEqual(timers.size, 0);
});

function audioModule(name, overrides = {}) {
    const ctx = vm.createContext({ setTimeout, clearTimeout, AbortController, URL,
        document: { addEventListener() {} }, ...overrides });
    ctx.window = ctx;
    const filename = path.join(ROOT, AF, 'audioflix.' + name + '.js');
    vm.runInContext(fs.readFileSync(filename, 'utf8'), ctx, { filename });
    return ctx;
}

test('stopping all voices publishes one empty snapshot per affected item', () => {
    const notices = [];
    const { EveAudioflixAudioLayers } = audioModule('audio.layers', {
        EveAudioflixState: { normalizeVolume: (volume, fallback) => volume ?? fallback },
        setInterval: () => 1, clearInterval() {}, performance: { now: () => 1000 }
    });
    const layers = EveAudioflixAudioLayers.createController({
        dispatch: (type, detail) => notices.push([type, detail.itemId, detail.voices.length])
    });
    for (const [itemId, voiceId] of [['a', 'one'], ['a', 'two'], ['b', 'three']]) {
        assert.strictEqual(layers.projectExternalLayer({ itemId, voiceId, duration: 40 }), true);
    }
    notices.length = 0;
    layers.stopAll();
    assert.strictEqual(layers.hasLayers(), false);
    assert.deepStrictEqual(notices, [
        ['eve:audioflix-layer-voices', 'a', 0], ['eve:audioflix-layer-voices', 'b', 0]
    ]);
});

test('online playback preparation preserves the original item without claiming a local file', async () => {
    const { EveAudioflixLocalPlayback } = audioModule('audio.local');
    const item = Object.freeze({ id: 'sample', url: 'https://media.example.org/sample.ogg' });
    const ready = await EveAudioflixLocalPlayback.prepare(item);
    assert.deepStrictEqual({ ...ready.item }, { ...item });
    assert.notStrictEqual(ready.item, item);
    assert.strictEqual(ready.localPath, '');
    assert.strictEqual(ready.status, '');
});

test('native bridge caches the expected service only and can retry a rejected endpoint after refresh', async () => {
    const calls = [];
    let service = 'another-app';
    const { EveAudioflixNativeIdentity: identity } = audioModule('native.identity', {
        fetch: async url => { calls.push(url); return { json: async () => ({ service }) }; }
    });
    const base = 'http://localhost:8765';
    assert.strictEqual(await identity.isEveOsBridge(base), false);
    service = 'eveos-local-server';
    assert.strictEqual(await identity.isEveOsBridge(base), false);
    identity.requestFreshProbe();
    assert.strictEqual(await identity.isEveOsBridge(base), true);
    assert.strictEqual(await identity.isEveOsBridge(base), true);
    assert.deepStrictEqual(calls, [base + '/api/status', base + '/api/status']);
});

test('SoundLab overlay shows real playback and output diagnostics only when enabled', () => {
    const { EveAudioflixSoundLabVisualizerOverlay: overlay } = audioModule('soundlab.visualizer.overlay');
    const labels = [];
    const options = {
        canvas: { width: 500, height: 260 }, state: { diagnostics: {} },
        context: { fillRect() {}, strokeRect() {}, fillText: label => labels.push(label) },
        engineDiagnostics: { playback: { jitterMs: 3.7, underruns: 2 }, native: { queuedMs: 47, dropped: 1 } }
    };
    overlay.draw(options);
    assert.deepStrictEqual(labels, []);
    options.state.diagnostics.showTelemetry = true;
    overlay.draw(options);
    assert.deepStrictEqual(labels, ['jitter 4ms', 'underrun 2', 'route 47ms / drop 1']);
});
