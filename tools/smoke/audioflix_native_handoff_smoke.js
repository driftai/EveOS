const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.resolve(__dirname, '..', '..');
const CAPTURE = path.join(ROOT, 'js', 'modules', 'features', 'audioflix', 'audioflix.audio.capture.js');
const AUDIO = path.join(ROOT, 'js', 'modules', 'features', 'audioflix', 'audioflix.audio.js');
const UI = path.join(ROOT, 'js', 'modules', 'features', 'audioflix', 'audioflix.ui.js');
const COMPLETION = path.join(ROOT, 'js', 'modules', 'features', 'audioflix', 'audioflix.queue.completion.js');
const assert = (condition, message) => { if (!condition) throw new Error(`ASSERT FAILED: ${message}`); };

let frameTap = null;
let speakerMuted = false;
const sent = [];
const encoded = [];
const stopped = [];
const waveform = {
    ensureGraph() {},
    setFrameTap(value) { frameTap = value; return Promise.resolve(value ? 1000 : 0); },
    setSpeakerMuted(value) { speakerMuted = value; }
};
const window = {
    EveAudioflixAudioCapture: {},
    EveAudioflixAudioBridge: { encodePcm: (pcm, _start, _count, gain) => {
        encoded.push({ firstSample: pcm[0], gain });
        return 'pcm';
    } },
    EveAudioflixNative: {
        isBridgeOffline: () => false,
        warm: async () => true,
        sendGeminiChunk: async (payload, detail) => { sent.push({ payload, ...detail }); return true; },
        stopStream: async (detail) => { stopped.push(detail); return true; }
    }
};
const context = vm.createContext({ window, console, Float32Array, Promise, Symbol, Date, Math, setTimeout, clearTimeout });
vm.runInContext(fs.readFileSync(CAPTURE, 'utf8'), context, { filename: CAPTURE });

function frames(count = 450) {
    const data = new Float32Array(count).fill(0.1);
    frameTap?.({ numberOfChannels: 1, getChannelData: () => data }, 1000);
}

async function assertWorkletStartup() {
    const waveformSource = fs.readFileSync(path.join(path.dirname(CAPTURE), 'audioflix.audio.waveform.js'), 'utf8');
    function fixture() {
        const requests = [];
        const worklets = [];
        const fallbacks = [];
        const connected = new Set();
        class Node {
            constructor() { this.gain = { value: 1 }; this.port = { postMessage() {} }; }
            connect() {}
            disconnect() {}
        }
        class AudioContext {
            constructor() {
                this.sampleRate = 48000;
                this.audioWorklet = { addModule: () => new Promise((resolve, reject) => requests.push({ resolve, reject })) };
            }
            createAnalyser() {
                return { connect: node => connected.add(node), disconnect: node => connected.delete(node) };
            }
            createGain() { return new Node(); }
            createScriptProcessor() { const tap = new Node(); fallbacks.push(tap); return tap; }
        }
        class AudioWorkletNode extends Node {
            constructor() { super(); worklets.push(this); }
        }
        const window = { AudioContext, EveAudioflixCaptureProcessorSrc: 'fixture processor' };
        vm.runInNewContext(waveformSource, { window, AudioWorkletNode, console: { warn() {} } });
        return { graph: window.EveAudioflixAudioWaveform.createController(() => null),
            requests, worklets, fallbacks, connected };
    }

    const stopped = fixture();
    const cancelled = stopped.graph.setFrameTap(() => {});
    await stopped.graph.setFrameTap(null);
    stopped.requests[0].resolve();
    assert(await cancelled === 0 && stopped.worklets.length === 0,
        'a load that completes after stop must not attach a worklet');

    const replaced = fixture();
    const handler = () => {};
    const earlier = replaced.graph.setFrameTap(handler);
    const latest = replaced.graph.setFrameTap(handler);
    assert(replaced.requests.length === 1, 'concurrent starts must share one module load');
    replaced.requests[0].resolve();
    assert(await earlier === 0 && await latest === 48000 && replaced.worklets.length === 1,
        'only the latest tap request may attach a node, even with the same handler');
    await replaced.graph.setFrameTap(null);
    assert(!replaced.connected.has(replaced.worklets[0]), 'stop must disconnect the analyser from the retired tap');

    const retry = fixture();
    const first = retry.graph.setFrameTap(handler);
    retry.requests[0].reject(new Error('module unavailable'));
    assert(await first === 48000 && retry.fallbacks.length === 1, 'failed module load permits the fallback tap');
    await retry.graph.setFrameTap(null);
    const second = retry.graph.setFrameTap(handler);
    assert(retry.requests.length === 2, 'the next start must be able to retry a failed module load');
    retry.requests[1].resolve();
    assert(await second === 48000 && retry.worklets.length === 1, 'successful retry must use the worklet');
    await retry.graph.setFrameTap(null);
}

async function assertPlaybackStartupOwnership() {
    let playCalls = 0;
    let captureStops = 0;
    let captureStart = async () => true;
    let routeStart = async () => '';
    const plays = [];
    class Audio {
        addEventListener() {}
        play() { playCalls++; this.paused = false; return Promise.resolve(); }
        pause() { this.paused = true; }
    }
    const window = {
        dispatchEvent() {},
        EveAudioflixState: { normalizeVolume: () => 1, recordPlay: item => plays.push(item.title) },
        EveAudioflixNative: { shouldSuppressBrowserPlayback: () => true },
        EveAudioflixAudioNative: { createController: () => ({ stopNativePlayback: async () => {} }) },
        EveAudioflixAudioOutput: { createController: () => ({ routeBrowserStream: () => routeStart() }) },
        EveAudioflixAudioCapture: { createController: () => ({
            start: () => captureStart(), stop: async () => { captureStops++; }
        }) },
        EveAudioflixAudioLayers: { createController: () => ({ stopAll: () => [], stopItemLayers: () => [] }) },
        EveAudioflixLocalPlayback: { clearMediaSource: player => { player.src = ''; } }
    };
    vm.runInNewContext(fs.readFileSync(AUDIO, 'utf8'), { window, Audio, CustomEvent: class {}, console });
    const playback = window.EveAudioflixAudio;
    const item = title => ({ id: 'same-track', title, type: 'music', url: 'fixture.mp3' });
    function delay() {
        let ready, finish;
        const started = new Promise(resolve => { ready = resolve; });
        const pending = new Promise(resolve => { finish = resolve; });
        return { started, finish, wait: () => { ready(); return pending; } };
    }

    const route = delay();
    routeStart = route.wait;
    const stopped = playback.playItem(item('stopped'));
    await route.started;
    await playback.stopAll();
    route.finish('');
    assert(await stopped === false && playCalls === 0 && plays.length === 0,
        'Stop during output selection cannot let a retired request play');

    routeStart = async () => '';
    const warm = delay();
    captureStart = warm.wait;
    const superseded = playback.playItem(item('superseded'));
    await warm.started;
    captureStart = async () => true;
    assert(await playback.playItem(item('replayed')) === true, 'replacement using the same track ID plays');
    const stopsBeforeLateReply = captureStops;
    warm.finish(false);
    assert(await superseded === false && playCalls === 1 && plays.join(',') === 'replayed'
        && captureStops === stopsBeforeLateReply && playback.getPlaybackState().item.title === 'replayed',
        'a late device reply cannot stop or play the replacement track');
}

(async function main() {
    const player = { paused: false };
    const controller = window.EveAudioflixAudioCapture.createController({
        getWaveform: () => waveform,
        getPlayer: () => player,
        // Non-unity legacy setting makes regressions double-scale an already adjusted sample.
        getVolume: () => 0.25
    });

    assert(await controller.start(player, 'alpha'), 'first native stream starts');
    frames();
    await new Promise((resolve) => setTimeout(resolve, 10));
    assert(sent.length > 0 && Math.abs(encoded[0].firstSample - 0.1) < 1e-6 && encoded[0].gain === 1,
        'the bridge encodes post-volume PCM without applying track and master gain again');
    const alphaStream = sent[0]?.streamId;
    assert(alphaStream?.startsWith('music:alpha:'), 'PCM chunks carry a unique track stream ID');
    await controller.stop();
    assert(stopped[0]?.itemId === alphaStream, 'manual stop targets the exact active stream');

    assert(await controller.start(player, 'beta'), 'second stream starts after the first handoff');
    frames();
    await new Promise((resolve) => setTimeout(resolve, 10));
    const betaStream = sent.find((entry) => entry.streamId?.startsWith('music:beta:'))?.streamId;
    assert(betaStream && betaStream !== alphaStream, 'successive tracks cannot share a native stream queue');
    const audioSource = fs.readFileSync(AUDIO, 'utf8');
    const directRoute = audioSource.indexOf('await routeBrowserStream');
    const captureFallback = audioSource.indexOf('await musicCapture?.start');
    assert(directRoute >= 0 && captureFallback > directRoute, 'direct browser sink is attempted before main-thread PCM capture');
    assert(audioSource.includes("musicCapture?.start?.(player, currentItem.id, window.EveAudioflixPlaybackPolicy?.policyOf?.(currentItem))"),
        'resuming a paused native-routed music track must restore its capture lane and effective endpoint policy');
    // Queue completion has one owner (audioflix.queue.completion.js); ui.js only routes Ended to it.
    const uiSource = fs.readFileSync(UI, 'utf8');
    const completionSource = fs.readFileSync(COMPLETION, 'utf8');
    assert(uiSource.includes('EveAudioflixQueueCompletion'), 'UI routes Ended through the canonical queue completion owner');
    assert(completionSource.includes('Promise.resolve(detail.settle)'), 'queue advancement waits for the native tail handoff');
    vm.runInContext(completionSource, context, { filename: COMPLETION });
    const queue = { entries: [{ id: 'beta' }, { id: 'gamma' }, { id: 'delta' }],
        currentIndex: 0, playbackRunId: 1, isPlaying: true };
    let advances = 0;
    let advancing = Promise.resolve();
    const complete = window.EveAudioflixQueueCompletion.create({
        snapshot: () => queue,
        advance: () => {
            advances += 1;
            queue.currentIndex += 1;
            queue.playbackRunId += 1;
            advancing = controller.start(player, queue.entries[queue.currentIndex].id);
            return advancing;
        },
        restart: () => { throw new Error('Native queue handoff must advance, not repeat'); }
    });
    const settle = controller.stop({ drain: true });
    const ended = { status: 'Ended', item: { id: 'beta' }, settle };
    assert(complete(ended) === true, 'natural Ended claims the current native queue run');
    assert(complete(ended) === false && complete({ ...ended }) === false,
        'duplicate Ended objects cannot claim the same queue run');
    await new Promise((resolve) => setTimeout(resolve, 10));
    assert(advances === 0 && queue.currentIndex === 0, 'native drain holds advancement until the tail settles');
    assert(frameTap === null && !controller.isActive(), 'ending native capture releases its frame tap');
    await settle;
    await new Promise((resolve) => setTimeout(resolve, 0));
    assert(await advancing, 'next native capture starts after drain');
    assert(advances === 1 && queue.currentIndex === 1, 'duplicate Ended advances exactly one slot, without skipping');
    assert(complete(ended) === false, 'late Ended cannot advance the successor');
    const gammaStream = controller.getStats().streamId;
    assert(gammaStream.startsWith('music:gamma:') && gammaStream !== betaStream,
        'queue successor owns a fresh native stream');
    assert(stopped.length === 1, 'natural drain does not clear the native tail');
    await controller.stop();
    assert(stopped.length === 2 && stopped[1].itemId === gammaStream,
        'successor cleanup targets only its exact native stream');
    assert(frameTap === null && !controller.isActive(), 'final native capture and tap are released');

    let finishWarm;
    let signalWarm;
    const warming = new Promise(resolve => { signalWarm = resolve; });
    window.EveAudioflixNative.warm = () => new Promise(resolve => {
        finishWarm = resolve;
        signalWarm();
    });
    const pendingStart = controller.start(player, 'cancelled');
    await warming;
    await controller.stop();
    window.EveAudioflixNative.warm = async () => true;
    assert(await controller.start(player, 'replacement'), 'replacement starts while old warm request is pending');
    const replacementStream = controller.getStats().streamId;
    const replacementTap = frameTap;
    finishWarm(false);
    assert(await pendingStart === false, 'a retired warm request cannot claim ownership');
    assert(frameTap === replacementTap && speakerMuted && controller.getStats().streamId === replacementStream,
        'a late warm failure cannot erase the replacement stream or frame tap');
    await controller.stop();

    const noReplacement = new Promise(resolve => { signalWarm = resolve; });
    window.EveAudioflixNative.warm = () => new Promise(resolve => {
        finishWarm = resolve;
        signalWarm();
    });
    const stoppedStart = controller.start(player, 'stopped');
    await noReplacement;
    await controller.stop();
    finishWarm(true);
    assert(await stoppedStart === false && !controller.isActive() && !speakerMuted && !frameTap,
        'stop during a successful warm must not reactivate capture or mute speakers');

    await assertWorkletStartup();
    await assertPlaybackStartupOwnership();
    console.log('AUDIOFLIX_NATIVE_HANDOFF_SMOKE_OK');
})().catch((error) => { console.error(error); process.exit(1); });
