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

const audioRoot = 'js/modules/gemini/agentic/audio_proc/';
function fallbackRig() {
    const calls = [], urls = [], timers = [], media = [], samples = [];
    const context = {
        state: 'running', destination: {},
        createBuffer(channels, length, rate) {
            assert.deepEqual([channels, rate], [1, 24000]);
            const data = new Float32Array(length);
            samples.push(data);
            return { duration: length / rate, getChannelData: () => data };
        },
        createBufferSource() {
            return { connect(node) { this.gain = node; }, start() { calls.push('start'); },
                stop() { calls.push('stop'); } };
        },
        createGain() { return { gain: {}, connect(target) { assert.equal(target, context.destination); } }; },
    };
    const icon = {}, player = {
        playButton: { querySelector: () => icon }, progressBar: { style: {} }, timeDisplay: {},
        audioDuration: 5, animationFrame: 12, _stopWaveform: () => calls.push('wave'),
        onPlaybackComplete: () => calls.push('done'),
    };
    const ctx = vm.createContext({
        console: { log() {}, warn() {}, error() {} }, Blob,
        URL: { createObjectURL(blob) { urls.push(blob); return 'blob:' + urls.length; },
            revokeObjectURL(url) { calls.push('release ' + url); } },
        Audio: class {
            constructor(src) { this.src = src; media.push(this); }
            play() { return new Promise((ok, fail) => Object.assign(this, { ok, fail })); }
            pause() { calls.push('pause ' + this.src); }
        },
        audioInputContext: context, cancelAnimationFrame: id => calls.push('cancel ' + id),
        document: { querySelectorAll: () => [player] }, formatTime: s => '00:0' + s,
        sequentialAudioPlay: true, audioQueue: [1], isPlayingFromQueue: true,
        setTimeout: fn => timers.push(fn), playNextInQueue: () => calls.push('next'),
        AudioIngestCore: { InterimIngestHandler: { stopAll: () => calls.push('interim') } },
        workletNode: { port: { postMessage: m => calls.push(m.command + ' worklet') } },
        EveAudioflixNative: { stopStream: () => calls.push('flush') },
    });
    ctx.window = ctx;
    for (const f of ['buffer_mgmt/audioBufferCreator', 'playback_ctrl/audioPlaybackStopper',
        ...['wavEncoder', 'html5AudioFallback', 'webAudioFallback', 'fallbackAudioCoordinator']
            .map(name => 'audio_playback_fallback/fallback_core/' + name)]) runRel(ctx, audioRoot + f + '.js');
    const play = () => ctx.playAudioWithFallbackMethod(new Int16Array([-32768, 16384]).buffer, player);
    return { ctx, player, context, media, calls, timers, urls, samples, play, icon };
}

test('Gemini HTML fallback preserves the same signed 24 kHz PCM samples as Web Audio', async () => {
    const { ctx, samples, urls, play } = fallbackRig();
    play();
    assert.deepEqual([...samples[0]], [-1, 0.5]);
    const pcm = new Int16Array([-32768, 1, 32767]);
    const wav = Buffer.from(ctx.FallbackAudioCore.createWAVFromPCM(pcm.buffer));
    assert.equal(wav.toString('ascii', 0, 4), 'RIFF');
    assert.equal(wav.toString('ascii', 8, 16), 'WAVEfmt ');
    assert.equal(wav.readUInt32LE(4), 42);
    assert.equal(wav.readUInt16LE(22), 1);
    assert.equal(wav.readUInt32LE(24), 24000);
    assert.equal(wav.readUInt32LE(28), 48000);
    assert.equal(wav.readUInt16LE(34), 16);
    assert.equal(wav.readUInt32LE(40), 6);
    assert.deepEqual(wav.subarray(44), Buffer.from(pcm.buffer));
    ctx.audioInputContext = null;
    const audio = play();
    assert.equal(urls[0].type, 'audio/wav');
    assert.deepEqual(Buffer.from(await urls[0].arrayBuffer()).subarray(44), Buffer.from([0, 128, 0, 64]));
    audio.onended();
});

test('late Web Audio events cannot clear another clip or schedule a second advance', () => {
    const { context, player, calls, timers, play, media } = fallbackRig();
    const old = play(), current = play();
    assert.equal(old.gain, current.gain);
    old.onended();
    old.onerror(Error('late'));
    assert.equal(context.currentSource, current);
    assert.equal(player.audioSource, current);
    assert.equal(player.isPlaying, true);
    assert.deepEqual([timers.length, media.length], [0, 0]);
    current.onended();
    current.onended();
    assert.deepEqual(calls.filter(x => x === 'done'), ['done']);
    assert.equal(timers.length, 1);
    timers.pop()();
    assert.equal(calls.at(-1), 'next');
});

test('Stop All interrupts pending HTML playback and does not let a late play promise restore it', async () => {
    const { ctx, context, player, calls, play, icon } = fallbackRig();
    context.state = 'suspended';
    context.resume = () => Promise.reject(Error('gesture required'));
    const pending = play();
    ctx.stopAllAudioPlayback();
    pending.ok();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(player.audioSource, null);
    assert.equal(player.isPlaying, false);
    assert.equal(player.isStartingPlayback, false);
    assert.equal(player.animationFrame, null);
    assert.equal(player.playbackStartPosition, 0);
    assert.equal(icon.textContent, 'play_arrow');
    assert.equal(player.progressBar.style.width, '0%');
    assert.equal(ctx.audioQueue.length, 0);
    assert.equal(ctx.isPlayingFromQueue, false);
    assert.deepEqual(calls.sort(), ['cancel 12', 'flush', 'interim', 'pause blob:1', 'release blob:1', 'stop worklet', 'wave']);
});

test('HTML playback failure and replacement release URLs once and cannot clear the current player', async () => {
    const { ctx, player, calls, play, media } = fallbackRig();
    play().onerror(Error('decode'));
    const first = media[0];
    first.ok();
    await Promise.resolve();
    assert.equal(player.audioSource, first);
    ctx.audioInputContext = null;
    const second = play();
    second.ok();
    await Promise.resolve();
    first.onerror(Error('old'));
    assert.equal(player.audioSource, second);
    second.onended();
    assert.equal(player.audioSource, null);
    const last = play();
    last.fail(Error('blocked'));
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(player.isPlaying, false);
    assert.equal(player.isStartingPlayback, false);
    assert.equal(player.audioSource, null);
    assert.deepEqual(calls.filter(x => x.startsWith('release')), ['release blob:1', 'release blob:2', 'release blob:3']);
    assert.equal(calls.filter(x => x === 'done').length, 1);
});

test('Stop All also stops ownerless HTML audio without advancing the queue', async () => {
    const { ctx, calls } = fallbackRig();
    ctx.audioInputContext = null;
    const audio = ctx.playAudioWithHTML5Fallback(new Int16Array([0]).buffer);
    audio.ok();
    await Promise.resolve();
    ctx.stopAllAudioPlayback();
    audio.onended();
    assert.deepEqual(calls, ['pause blob:1', 'release blob:1', 'interim']);
});

test('Web Audio can take over pending HTML playback without inheriting its startup flag', async () => {
    const { ctx, play, player, context, calls, timers } = fallbackRig();
    ctx.audioInputContext = null;
    const pending = play();
    ctx.audioInputContext = context;
    const source = play();
    pending.ok();
    await Promise.resolve();
    assert.equal(player.audioSource, source);
    assert.equal(player.isStartingPlayback, false);
    assert.equal(player.isPlaying, true);
    assert.ok(calls.includes('pause blob:1'));
    source.onended();
    ctx.stopAllAudioPlayback();
    timers.pop()();
    assert.ok(!calls.includes('next'));
});
