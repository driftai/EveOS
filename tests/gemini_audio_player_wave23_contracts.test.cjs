'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { makeMiniEl } = require('./helpers/mini_dom_harness.cjs');

const ROOT = path.resolve(__dirname, '..');

function runRel(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

test('Gemini audioSeeker.js: seek, stop peers, native aligned PCM slice, cancel & onended reset', async () => {
    const stoppedPeers = [];
    const nativeChunks = [];
    const displayedMsgs = [];
    const progressStarts = [];
    let canceledAf = 0;
    let suppressNative = true;
    const timeouts = [];

    const makeIconBtn = () => {
        const btn = makeMiniEl('button');
        const icon = makeMiniEl('i');
        icon.textContent = 'play_arrow';
        btn.appendChild(icon);
        return { btn, icon };
    };

    const peerContainer = { isPlaying: true, isStartingPlayback: false, needsToStop: false };
    let lastSrc = null;
    const makeContainer = () => {
        const el = makeMiniEl('div');
        el.audioBuffer = { duration: 4.0 };
        el.audioDuration = 4.0;
        el.playbackRate = 1.25;
        el.volume = 0.6;
        el.audioData = Buffer.alloc(100, 7).toString('base64');
        el.animationFrame = 99;
        el.audioSource = { stop() { this.stopped = true; } };
        el.audioContext = {
            currentTime: 10,
            destination: { kind: 'dest' },
            createGain: () => ({ gain: { value: 1 }, connect(d) { return d; } }),
            createBufferSource: () => {
                const s = {
                    playbackRate: { value: 1 },
                    startedAt: null,
                    connect(d) { return d; },
                    start(w, off) { this.startedAt = [w, off]; },
                    stop() { this.stopped = true; },
                };
                lastSrc = s;
                return s;
            },
        };
        return el;
    };

    const playCalls = [];
    const ctx = vm.createContext({
        console: { log() {}, warn() {}, error() {} },
        Object, Array, Uint8Array, ArrayBuffer, String, Number, Math, parseFloat, Error,
        atob: (b) => Buffer.from(b, 'base64').toString('binary'),
        btoa: (s) => Buffer.from(s, 'binary').toString('base64'),
        setTimeout: (fn) => { timeouts.push(fn); return timeouts.length; },
        cancelAnimationFrame: () => { canceledAf += 1; },
        formatTime: (sec) => `00:0${Math.floor(sec)}`,
        stopAudioPlayback: (c) => stoppedPeers.push(c),
        startProgressUpdates: (c) => progressStarts.push(c),
        displayMessage: (m, isErr) => displayedMsgs.push([m, isErr]),
        playAudioFromBase64: (...args) => playCalls.push(args),
        document: { querySelectorAll: () => [peerContainer] },
        EveAudioflixNative: {
            shouldSuppressBrowserPlayback: () => suppressNative,
            sendGeminiChunk: async (b64, opts) => { nativeChunks.push([b64, opts]); return true; },
        },
    });
    ctx.window = ctx;
    runRel(ctx, 'js/modules/gemini/agentic/audio_proc/seek_ops/audioSeeker.js');

    // 1. Missing audioBuffer with audioData delegates to playAudioFromBase64
    const noBuf = { audioBuffer: null, audioData: 'AAAA' };
    const pb1 = makeMiniEl('div');
    const td1 = makeMiniEl('span');
    const { btn: b1 } = makeIconBtn();
    await ctx.seekAudio(noBuf, 0.5, b1, pb1, td1);
    assert.equal(pb1.style.width, '50%');
    assert.equal(playCalls.length, 1);

    // 2. Full seek with native AudioFlix suppression (gain=0, 2-byte aligned PCM slice, peer stopped, onended resets)
    const c = makeContainer();
    const { btn, icon } = makeIconBtn();
    const progressBar = makeMiniEl('div');
    const timeDisplay = makeMiniEl('span');
    await ctx.seekAudio(c, 0.25, btn, progressBar, timeDisplay);
    assert.equal(stoppedPeers.length, 1);
    assert.equal(c.gainNode.gain.value, 0);
    assert.equal(nativeChunks.length, 1);
    assert.equal(Buffer.from(nativeChunks[0][0], 'base64').byteLength % 2, 0);
    assert.deepEqual(lastSrc.startedAt, [0, 1.0]);
    assert.equal(icon.textContent, 'pause');
    assert.equal(canceledAf, 1);
    assert.equal(progressStarts.length, 1);

    // Trigger deferred timeout while needsToStop is set -> stops container
    c.needsToStop = true;
    timeouts.pop()();
    assert.equal(c.isStartingPlayback, false);
    assert.equal(c.needsToStop, false);
    assert.equal(stoppedPeers.length, 2);

    // Trigger onended resets UI
    c.animationFrame = 12;
    lastSrc.onended();
    assert.equal(icon.textContent, 'play_arrow');
    assert.equal(progressBar.style.width, '0%');
    assert.equal(c.isPlaying, false);

    // 3. Direct non-suppressed seek without volume/slider connects directly to destination
    suppressNative = false;
    const c2 = makeContainer();
    c2.volume = undefined;
    await ctx.seekAudio(c2, 0.5, btn, progressBar, timeDisplay);
    assert.equal(c2.isPlaying, true);

    // 4. Error in audioContext displays system message and resets flags
    const bad = makeContainer();
    bad.audioContext.createBufferSource = () => { throw new Error('boom'); };
    await ctx.seekAudio(bad, 0.5, btn, progressBar, timeDisplay);
    assert.match(displayedMsgs[0][0], /boom/);
    assert.equal(bad.isPlaying, false);
});

test('Gemini base64PlayerCoordinator.js: full lifecycle, fallback, native bridge, waveform latency delay & cancel', async () => {
    const cleanups = [];
    const fallbacks = [];
    const nativeChunks = [];
    const waveforms = [];
    const storage = new Map();
    const timeouts = [];
    let lifecycleEnded = 0;

    const makeIconBtn = () => {
        const btn = makeMiniEl('button');
        const icon = makeMiniEl('i');
        icon.textContent = 'play_arrow';
        btn.appendChild(icon);
        return { btn, icon };
    };

    const makeSource = () => ({
        connected: [],
        started: 0,
        stopped: 0,
        connect(n) { this.connected.push(n); return n; },
        start() { this.started += 1; },
        stop() { this.stopped += 1; },
    });

    let ctxInitResult = null;
    let createBufError = null;
    const ctx = vm.createContext({
        console: { log() {}, warn() {}, error() {} },
        Object, Array, Uint8Array, ArrayBuffer, String, Number, Math, Date, Error,
        localStorage: { setItem: (k, v) => storage.set(k, v) },
        setTimeout: (fn) => { timeouts.push(fn); return timeouts.length; },
        cancelAnimationFrame: () => {},
        formatTime: (s) => `00:0${Math.floor(s)}`,
        startProgressUpdates: () => {},
        stopAudioPlayback: () => {},
        displayMessage: () => {},
        AudioContextInitializer: {
            getOrInitializeContext: async (container) => {
                if (ctxInitResult instanceof Error) throw ctxInitResult;
                container.audioContext = ctxInitResult;
                return ctxInitResult;
            },
        },
        AudioSourceConfigurator: {
            setupSourceAndGain: () => makeSource(),
        },
        Base64PlayerCore: {
            StateManagement: {
                markAsAudioContainer: (c) => { c._marked = true; },
                initializeState: (c) => { c.playbackInitTime = Date.now(); c.isStartingPlayback = true; },
                cleanupState: (c, b) => cleanups.push([c, b]),
            },
            BufferHandler: {
                base64ToArrayBuffer: (b64) => Buffer.from(b64, 'base64'),
                createAudioBuffer: (buf) => {
                    if (createBufError) throw createBufError;
                    return { duration: 3.0, length: buf.byteLength };
                },
            },
            LifecycleHandler: {
                setupLifecycleEvents: (src) => {
                    src.onended = () => { lifecycleEnded += 1; };
                },
            },
        },
        EveAudioflixNative: {
            shouldSuppressBrowserPlayback: () => true,
            sendGeminiChunk: async (b64, opts) => { nativeChunks.push([b64, opts]); return true; },
        },
        AudioProcessingControlsAgentic: {
            playAudioWithFallbackMethod: (buf, c) => { fallbacks.push([buf.byteLength, c]); return 'fallback-ok'; },
        },
    });
    ctx.window = ctx;
    runRel(ctx, 'js/modules/gemini/agentic/audio_proc/audio_playback_core/base64_player_core/base64PlayerCoordinator.js');

    const { btn, icon } = makeIconBtn();
    const pb = makeMiniEl('div');
    const td = makeMiniEl('span');
    const b64 = Buffer.alloc(64, 1).toString('base64');

    // 1. Empty base64 returns cleanly
    await ctx.playAudioFromBase64({}, '', 'audio/pcm', btn, pb, td);
    assert.equal(fallbacks.length, 0);

    // 2. Context failure invokes attemptFallback
    ctxInitResult = new Error('ctx-fail');
    assert.equal(await ctx.playAudioFromBase64({}, b64, 'audio/pcm', btn, pb, td), 'fallback-ok');
    assert.equal(fallbacks.length, 1);

    // 3. Buffer creation error invokes attemptFallback
    const audioCtx = {
        state: 'suspended',
        currentTime: 2,
        outputLatency: 0.15,
        resumed: 0,
        async resume() { this.resumed += 1; this.state = 'running'; },
        createAnalyser: () => ({ fftSize: 0, smoothingTimeConstant: 0 }),
        createDelay: () => ({ delayTime: { value: 0 }, connect(n) { this.target = n; return n; } }),
    };
    ctxInitResult = audioCtx;
    createBufError = new Error('decode-fail');
    assert.equal(await ctx.playAudioFromBase64({}, b64, 'audio/pcm', btn, pb, td), 'fallback-ok');
    assert.equal(fallbacks.length, 2);

    // 4. Full happy path: suspended resume + localStorage unlock + native replay + waveform delay + icon='pause' + onended wrapper
    createBufError = null;
    const container = {
        animationFrame: 5,
        audioSource: { stop() { this.stopped = true; } },
        _startWaveform: (analyser) => waveforms.push(analyser),
    };
    await ctx.playAudioFromBase64(container, b64, 'audio/pcm', btn, pb, td);
    assert.equal(audioCtx.resumed, 1);
    assert.equal(storage.get('audioContextUnlocked'), 'true');
    assert.equal(nativeChunks.length, 1);
    assert.equal(icon.textContent, 'pause');
    assert.equal(waveforms.length, 1);
    assert.equal(container._waveformDelay.delayTime.value, 0.15);
    container.audioSource.onended({});
    assert.equal(lifecycleEnded, 1);
    assert.ok(container._diagnostics.endedAt >= container._diagnostics.startRequestedAt);
    timeouts.pop()();
    assert.equal(container.isStartingPlayback, false);

    // 5. Cancellation before buffer creation triggers cleanupState
    const cancelled = { needsToStop: true };
    await ctx.playAudioFromBase64(cancelled, b64, 'audio/pcm', btn, pb, td);
    assert.equal(cleanups.length, 1);
});
