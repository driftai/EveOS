'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { createBrowserVm, loadIntoVm } = require('./helpers/browser_vm_harness.cjs');
const { makeMiniEl } = require('./helpers/mini_dom_harness.cjs');

function modules(names, globals, root = 'agentic/audio_proc/') {
    const { ctx } = createBrowserVm();
    ctx.console.debug = () => {};
    Object.assign(ctx, globals);
    ctx.window = ctx;
    for (const name of names) loadIntoVm(ctx, 'js/modules/gemini/' + root + name + '.js');
    return ctx;
}

function device({ rate = 24000, denied = 0, suspended = false } = {}) {
    const contexts = [], sinks = [], modulesTried = [], messages = [], delays = [], connections = [];
    const stored = new Map(), listeners = new Map(), toggle = { checked: true };
    const ctx = modules([
        'context_mgmt/audioContextState', 'context_mgmt/initialization_modules/audioWorkletInitializer',
        'context_mgmt/initialization_modules/legacyAudioInitializer', 'context_mgmt/audioContextCoreInit',
        'context_mgmt/audioContextReadiness', 'context_mgmt/containerContextFactory',
        'audio_playback_core/audioContextInitializer', 'playback_proc/audio_injest_core/errorRecoveryHandler',
    ], {
        AudioWorkletCode: { getProcessorCode: () => 'fixture code' },
        AudioWorkletNode: class {
            constructor(owner, name, config) {
                this.owner = owner;
                this.name = name;
                this.channels = config.outputChannelCount;
            }
            connect(target) { connections.push(target); }
        },
        AudioContext: class {
            constructor(options) {
                this.requested = options.sampleRate;
                this.sampleRate = rate;
                this.state = suspended ? 'suspended' : 'running';
                this.destination = {};
                this.audioWorklet = { async addModule(url) {
                    modulesTried.push(url);
                    if (modulesTried.length <= denied) throw Error('unavailable');
                } };
                contexts.push(this);
            }
            async resume() { this.state = 'running'; }
            async close() { this.state = 'closed'; }
            createGain() { return { gain: {}, connect: target => connections.push(target) }; }
        },
        EveAudioflixGemini: { applyVoiceSink: context => sinks.push(context) },
        UserGestureHandlers: { hasUserGesture: () => false, setupUserGestureListeners() {},
            setupEmergencyAudioUnlock() { messages.push('emergency'); } },
        document: { getElementById: key => key === 'autoAudioPlayToggle' ? toggle : null,
            addEventListener: (k, fn) => listeners.set(k, fn),
            removeEventListener(k, fn) { if (listeners.get(k) === fn) listeners.delete(k); } },
        localStorage: { getItem: k => stored.get(k), setItem: (k, v) => stored.set(k, v) },
        autoAudioPlay: true, audioContextUnlocked: false,
        displayMessage: m => messages.push(m),
        setTimeout(fn, ms) { delays.push(ms); fn(); },
    });
    return { ctx, api: ctx.AudioProcessingControlsAgentic, state: ctx.AudioContextState, init: ctx.AudioContextInitializer,
        contexts, sinks, modulesTried, messages, delays, connections, stored, toggle, listeners };
}

test('gesture defers device creation, concurrent starts share one owner and a closed device is replaced', async () => {
    const { api, contexts, sinks, modulesTried, state, connections } = device({ denied: 1 });
    await api.initializeAudioContext();
    assert.equal(contexts.length, 0);
    assert.equal(state.audioContextInitialized, false);
    const first = api.initializeAudioContextOnUserGesture();
    assert.equal(state.pendingAudioContextInit, true);
    assert.equal(await api.initializeAudioContext(true), false);
    assert.equal(await first, true);
    assert.equal(state.pendingAudioContextInit, false);
    assert.equal(await api.initializeAudioContext(), true);
    assert.equal(contexts.length, 1);
    const [context] = contexts;
    assert.equal(context.requested, 24000);
    assert.equal(modulesTried[0], 'data:application/javascript,fixture%20code');
    assert.match(modulesTried[1], /pcm-processor\.js/);
    assert.equal(state.workletNode.name, 'simple-audio-processor');
    assert.equal(state.workletNode.owner, context);
    assert.deepEqual([...state.workletNode.channels], [1]);
    assert.equal(connections[0], context.destination);
    assert.equal(context.usingWorklet, true);
    await context.close();
    assert.equal(await api.ensureAudioContextReady(), true);
    assert.equal(contexts.length, 2);
    assert.equal(state.audioInputContext, contexts[1]);
    assert.deepEqual(sinks, contexts);
});

test('rate mismatch bypasses the raw worklet, module failure falls back and gain reaches the active sink', async () => {
    for (const [options, attempts] of [[{ rate: 48000 }, 0], [{ denied: 2 }, 2]]) {
        const { api, state, connections, modulesTried } = device({ ...options, suspended: true });
        assert.equal(await api.initializeAudioContext(true), true);
        const context = state.audioInputContext;
        assert.equal(modulesTried.length, attempts);
        assert.equal(context.state, 'running');
        assert.equal(context.usingFallback, true);
        assert.equal(state.workletNode, null);
        assert.equal(context.gainNode.gain.value, 1);
        assert.deepEqual(connections, [context.destination]);
    }
});

test('resume retries are bounded and unlock is only stored once the device actually runs', async () => {
    const { api, state, stored, delays } = device();
    await api.initializeAudioContext(true);
    const context = state.audioInputContext;
    context.state = 'suspended';
    let attempts = 0;
    context.resume = async () => { if (++attempts === 3) context.state = 'running'; };
    assert.equal(await api.ensureAudioContextReady(), true);
    assert.equal(attempts, 3);
    assert.deepEqual(delays, [100, 200]);
    assert.equal(stored.get('audioContextUnlocked'), 'true');
    context.state = 'suspended';
    assert.equal(await api.ensureAudioContextReady(), false);
    assert.equal(attempts, 6);
    context.resume = async () => { throw Error('no gesture'); };
    assert.equal(await api.ensureAudioContextReady(), false);
});

test('log players replace closed contexts, resume on a gesture and remove all temporary listeners', async () => {
    const { api, init, contexts, sinks, listeners, stored, delays } = device();
    await api.initializeAudioContext(true);
    const player = { audioContext: { state: 'closed' }, gainNode: {} };
    const context = await init.getOrInitializeContext(player);
    assert.equal(context, contexts[1]);
    assert.equal(player.gainNode, null);
    assert.equal(sinks.at(-1), context);
    context.state = 'suspended';
    await init.getOrInitializeContext(player);
    assert.deepEqual([...listeners.keys()].sort(), ['click', 'keydown', 'pointerdown', 'touchstart']);
    await listeners.get('keydown')();
    assert.equal(context.state, 'running');
    assert.equal(stored.get('audioContextUnlocked'), 'true');
    assert.equal(listeners.size, 0);
    context.state = 'suspended';
    let attempts = 0;
    context.resume = async () => { if (++attempts === 3) context.state = 'running'; };
    assert.equal(await init.getOrInitializeContext(player), context);
    assert.deepEqual(delays, [100, 200]);
    assert.equal(contexts.length, 2);
});

test('failed ingest retries the same bytes through fallback and disables autoplay when recovery fails', async () => {
    const { ctx, stored, toggle, messages } = device({ rate: 48000 });
    const recovery = ctx.AudioIngestCore.ErrorRecoveryHandler;
    const calls = [];
    ctx.stopAllAudioPlayback = () => calls.push('stop');
    ctx.base64ToArrayBuffer = chunk => Buffer.from(chunk, 'base64');
    ctx.playAudioWithFallbackMethod = pcm => calls.push([...pcm]);
    ctx.initializeAudioContext = () => ctx.AudioProcessingControlsAgentic.initializeAudioContext(true);
    await recovery.handleIngestError(Error('offline'), 'AQI=');
    assert.deepEqual(calls, ['stop', [1, 2]]);
    assert.equal(ctx.autoAudioPlay, true);
    ctx.initializeAudioContext = async () => false;
    await recovery.handleIngestError(Error('offline'), 'AQI=');
    assert.equal(ctx.autoAudioPlay, false);
    assert.equal(stored.get('autoAudioPlay'), 'false');
    assert.equal(toggle.checked, false);
    assert.equal(messages.filter(m => m.includes('disabled')).length, 1);
});

function queueRig() {
    const jobs = [], calls = [], completed = [];
    const ctx = modules(['queue_mgmt/audioQueueStore', ...['queueItemSelector', 'queueCompletionHandler',
        'queueUIManager', 'queuePlaybackExecutor', 'queueProcessor'].map(f => 'queue_mgmt/queue_core/' + f),
    'playback_proc/audio_injest_core/sequentialIngestHandler'], {
        document: { createElement: makeMiniEl, querySelector: () => null, body: makeMiniEl('body') },
        playInterimAudio: true, GEMINI_AUDIO_QUEUE_MAX: 3,
        setTimeout: (fn, delay) => jobs.push({ fn, delay }),
        playAudioFromBase64: (...args) => calls.push(args),
    });
    function item(audioData, isInterim = false) {
        const container = makeMiniEl('div'), playButton = makeMiniEl('button');
        playButton.appendChild(makeMiniEl('i'));
        container.onPlaybackComplete = () => completed.push(audioData);
        return { container, playButton, progressBar: {}, timeDisplay: {}, audioData, format: 'audio/pcm', isInterim };
    }
    return { ctx, jobs, calls, completed, item };
}

test('interim audio gets priority while a complete response retains queue ownership', () => {
    const { ctx, jobs, calls, completed, item } = queueRig();
    const a = item('complete'), b = item('next'), live = item('live', true);
    ctx.audioQueue.push(a, b);
    ctx.playNextInQueue();
    assert.deepEqual(calls[0], [a.container, 'complete', 'audio/pcm', a.playButton, a.progressBar, a.timeDisplay]);
    assert.equal(a.playButton.querySelector('i').textContent, 'pause');
    assert.equal(a.container.querySelector('.audio-type-indicator').title, 'Complete audio response');
    ctx.audioQueue.push(live);
    ctx.playNextInQueue();
    assert.equal(calls.length, 1);
    assert.equal(ctx.audioQueue[0], live);
    a.container.onPlaybackComplete();
    assert.deepEqual(completed, ['complete']);
    assert.equal(a.container.isPlaying, false);
    assert.equal(a.container.querySelector('.audio-type-indicator'), null);
    assert.equal(a.playButton.querySelector('i').textContent, 'play_arrow');
    assert.equal(jobs[0].delay, 200);
    jobs.shift().fn();
    assert.equal(calls[1][1], 'live');
    assert.equal(live.container.querySelector('.audio-type-indicator').title, 'Streaming audio chunk');
    live.container.onPlaybackComplete();
    assert.equal(ctx.isPlayingFromQueue, false);
    assert.equal(ctx.audioQueue[0], b);
    ctx.playNextInQueue();
    assert.equal(calls[2][1], 'next');
    b.container.onPlaybackComplete();
    jobs.shift().fn();
    assert.deepEqual(completed, ['complete', 'live', 'next']);
    assert.equal(ctx.isPlayingFromQueue, false);
});

test('bounded sequential ingest sheds interim chunks before dropping the oldest completed response', async () => {
    const { ctx, calls } = queueRig();
    ctx.isPlayingFromQueue = true;
    const add = ctx.AudioIngestCore.SequentialIngestHandler.handleSequentialIngest;
    for (const chunk of ['a', 'live', 'b', 'c']) await add(chunk, chunk === 'live');
    assert.deepEqual(Array.from(ctx.audioQueue, i => i.audioData), ['a', 'b', 'c']);
    await add('d');
    assert.deepEqual(Array.from(ctx.audioQueue, i => i.audioData), ['b', 'c', 'd']);
    assert.ok(ctx.audioQueue.every(i => i.format === 'audio/pcm' && Number.isFinite(i.queuedAt)));
    assert.equal(calls.length, 0);
});

test('a failed queued clip resets its controls and schedules exactly one retry of the next entry', () => {
    const { ctx, item, jobs, calls } = queueRig();
    const play = ctx.playAudioFromBase64, broken = item('bad');
    ctx.playAudioFromBase64 = () => { throw Error('failed'); };
    ctx.audioQueue.push(broken, item('next'));
    ctx.playNextInQueue();
    assert.equal(ctx.isPlayingFromQueue, false);
    assert.equal(broken.container.isPlaying, false);
    assert.equal(jobs.length, 1);
    assert.equal(jobs[0].delay, 1000);
    ctx.playAudioFromBase64 = play;
    jobs[0].fn();
    assert.equal(calls[0][1], 'next');
});

function voiceRig() {
    const timers = new Map(), packets = [];
    const ctx = modules(['voiceMessageSender'], {
        atob, WebSocket: { OPEN: 1 },
        webSocket: { readyState: 1, send(raw) { packets.push(JSON.parse(raw).realtime_input.media_chunks); } },
        setTimeout(fn, ms) { timers.set(fn, ms); return fn; },
        clearTimeout(fn) { timers.delete(fn); },
    }, 'comm/mm_panel/voice_input/audio_input_operations/');
    async function advance(expected) {
        assert.deepEqual([...timers.values()], [expected]);
        const [fire] = timers.keys();
        timers.delete(fire);
        fire();
        await new Promise(resolve => setImmediate(resolve));
    }
    return { ctx, packets, timers, advance, sender: ctx.VoiceSender };
}

test('voice sends one chunk per acknowledgement and rechecks the socket before flushing', async () => {
    const { ctx, packets, timers, sender } = voiceRig();
    const first = sender.send('YQ==');
    const second = sender.send('Yg==');
    assert.deepEqual(packets, [[{ mime_type: 'audio/pcm', data: 'YQ==', seq: 1 }]]);
    ctx._pendingAudioAcks[1]();
    await first;
    assert.deepEqual(packets[1], [{ mime_type: 'audio/pcm', data: 'Yg==', seq: 2 }]);
    const rejected = assert.rejects(sender.send('Yw=='), /websocket not open/);
    ctx.webSocket.readyState = 3;
    ctx._pendingAudioAcks[2]();
    await Promise.all([second, rejected]);
    assert.equal(timers.size, 0);
    ctx.sendVoiceMessageImmediate('ZA==');
    assert.equal(packets.length, 2);
    ctx.webSocket.readyState = 1;
    ctx.sendVoiceMessageImmediate('ZQ==');
    assert.deepEqual(packets[2], [{ mime_type: 'audio/pcm', data: 'ZQ==' }]);
});

test('missing voice acknowledgements pace the next chunk by PCM duration and configured minimum', async () => {
    const { ctx, packets, timers, sender, advance } = voiceRig();
    const first = sender.send(Buffer.alloc(8000).toString('base64')); // 250 ms of mono PCM16 at 16 kHz
    const next = sender.send('YQ==');
    await advance(5000);
    assert.equal(ctx._pendingAudioAcks[1], undefined);
    assert.equal(packets.length, 1);
    await advance(1500);
    await first;
    assert.equal(packets.length, 2);
    sender.setPaceMode('normal');
    sender.setPaceFactor(0.5);
    sender.setMinInterval(375);
    await advance(5000);
    await advance(375);
    await next;
    assert.equal(timers.size, 0);
});
