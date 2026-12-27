'use strict';
// World Book narration behavior with browser, device and service boundaries replaced.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const DIR = 'js/modules/features/world-book/';

function load(file, globals = {}) {
    const ctx = vm.createContext({ console: { warn() {} }, setTimeout, clearTimeout, clearInterval,
        setInterval: (fn, ms) => setInterval(fn, ms).unref(),
        performance, Promise, ...globals });
    ctx.window = ctx;
    const abs = path.join(ROOT, DIR, file);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
    return ctx;
}

function fakeIndexedDb() {
    const rows = new Map();
    const req = (fn) => { const r = {}; queueMicrotask(() => { r.result = fn(); }); return r; };
    const store = { get: (k) => req(() => rows.get(k)), put: (v) => req(() => rows.set(v.key, v)),
        delete: (k) => req(() => rows.delete(k)), getAll: () => req(() => [...rows.values()]) };
    const db = { objectStoreNames: { contains: () => true },
        transaction() { const tx = { objectStore: () => store }; setTimeout(() => tx.oncomplete?.(), 0); return tx; } };
    return { rows, api: { open() { const r = { result: db }; setTimeout(() => r.onsuccess?.(), 0); return r; } } };
}

test('narration cache keys separate voice, policy, source and passage, and records what was cached', async () => {
    const idb = fakeIndexedDb();
    const ctx = load('world-book.narration.cache.js', { indexedDB: idb.api, localStorage: { getItem: () => null } });
    const cache = ctx.EveWorldBookNarrationCache;
    const source = { id: 'book-1', title: 'Dune', locator: 'p1', kind: 'pdf', revision: 'r2' };
    const base = cache.key(source, 'Hello', 0, {});
    assert.match(base, /^gemini:world-book-narration-v2:verbatim:Aoede:/);
    assert.notEqual(cache.key(source, 'Hello', 0, { strictVerbatim: false }), base);
    assert.notEqual(cache.key(source, 'Hello', 0, { geminiVoice: 'Puck' }), base);
    assert.notEqual(cache.key(source, 'Hello', 1, {}), base);
    assert.notEqual(cache.key(source, 'Hello!', 0, {}), base);
    assert.notEqual(cache.key({ id: 'book-2' }, 'Hello', 0, {}), base);
    assert.equal(cache.hash('abc'), cache.hash('abc'));
    assert.notEqual(cache.hash('abc'), cache.hash('abd'));

    const pcm = new Uint8Array(10).buffer;
    const saved = await cache.put(source, '  Hello\n  world  ', 0, 3, {}, { pcm, createdAt: 5 });
    assert.equal(saved.passagePreview, 'Hello world');
    assert.equal(saved.size, 10);
    assert.equal(saved.createdAt, 5);
    assert.equal(saved.narrationPolicy, 'verbatim');
    assert.equal(saved.sourceTitle, 'Dune');
    assert.equal(saved.passageCount, 3);
    const hit = await cache.get(source, '  Hello\n  world  ', 0, {});
    assert.equal(hit.key, saved.key);
    assert.equal(await cache.get(source, 'other', 0, {}), null);
    const emptyKey = cache.key({ id: 'x' }, 'p', 0, {});
    idb.rows.set(emptyKey, { key: emptyKey, pcm: new ArrayBuffer(0) });
    assert.equal(await cache.get({ id: 'x' }, 'p', 0, {}), null, 'a record without audio is a miss');
});

test('narration cache prunes expired passages, then the least recently used beyond the size cap', async () => {
    const idb = fakeIndexedDb();
    const day = 86400000, now = Date.now(), mb = 1024 * 1024;
    const ctx = load('world-book.narration.cache.js', { indexedDB: idb.api,
        localStorage: { getItem: () => JSON.stringify({ cacheMb: 1, cacheDays: 2 }) } });
    [['new', now, 6 * mb], ['old', now - 3 * day, 1], ['mid', now - 1000, 6 * mb], ['lru', now - day, 10 * mb]]
        .forEach(([key, lastUsed, size]) => idb.rows.set(key, { key, lastUsed, size }));
    await ctx.EveWorldBookNarrationCache.prune();
    assert.deepEqual([...idb.rows.keys()].sort(), ['mid', 'new'], 'cap is at least 16 MB; expired and oldest go first');
});

test('browser narration resumes from the ratio, uses the chosen voice and treats cancellation as a clean stop', async () => {
    const spoken = [];
    class Utterance { constructor(text) { this.text = text; } }
    const synth = { getVoices: () => [{ voiceURI: 'v2', lang: 'en-GB' }], speak: (u) => spoken.push(u), cancel() {} };
    const ctx = load('world-book.narration.outputs.js', { speechSynthesis: synth, SpeechSynthesisUtterance: Utterance });
    const out = ctx.EveWorldBookNarrationOutputs;
    const progress = [];
    const done = out.browser('0123456789', { startRatio: 0.5, config: { browserVoice: 'v2', rate: 2, pitch: 0, volume: 'x' },
        onProgress: (r) => progress.push(r) });
    const u = spoken[0];
    assert.equal(u.text, '56789');
    assert.equal(u.lang, 'en-GB');
    assert.equal(u.rate, 2);
    assert.equal(u.pitch, 0, 'a zero pitch is kept');
    assert.equal(u.volume, 1, 'a non-numeric volume falls back to full');
    assert.equal(out.hasBrowserUtterance(), true);
    u.onboundary({ charIndex: 2 });
    assert.equal(progress.at(-1), 0.7);
    u.onerror({ error: 'interrupted' });
    assert.equal(await done, false);
    assert.equal(out.hasBrowserUtterance(), false);

    const failing = out.browser('abc', {});
    spoken.at(-1).onerror({ error: 'synthesis-failed' });
    await assert.rejects(failing, /Browser narration failed: synthesis-failed/);
    const blank = Promise.race([out.browser('abc  ', { startRatio: 1 }), new Promise((r) => setTimeout(r, 50, 'pending'))]);
    assert.equal(await blank, true, 'nothing left to say resolves at once');
    await assert.rejects(load('world-book.narration.outputs.js').EveWorldBookNarrationOutputs.browser('x'), /unavailable/);
});

test('audioflix narration starts on a whole 16-bit sample and fails loudly when routing is inactive', async () => {
    const sent = [];
    const ctx = load('world-book.narration.outputs.js', {
        EveWorldBookNarrationAudio: { bytesBase64: (bytes) => Buffer.from(bytes).toString('hex') },
        EveAudioflixNative: { playVoice: async (encoded, opts) => { sent.push([encoded, { ...opts }]); return sent.length === 1; } }
    });
    const out = ctx.EveWorldBookNarrationOutputs;
    const record = { pcm: Uint8Array.from([0, 1, 2, 3, 4, 5, 6, 7, 8, 9]).buffer, sampleRate: 8000, durationSec: 0.0001 };
    assert.equal(await out.audioflix(record, { startRatio: 0.5, volume: 0.3 }), true);
    assert.equal(sent[0][0], '040506070809', 'start offset rounds down to an even byte');
    assert.deepEqual(sent[0][1], { sampleRate: 8000, channels: 1, volume: 0.3, voiceId: 'world-book-narration', replace: true });
    await assert.rejects(out.audioflix(record, {}), /Audioflix native routing is not active/);
});

test('closing narration releases the shared audio context once and allows a fresh session', async () => {
    const contexts = [];
    class AudioContext {
        state = 'running';
        currentTime = 0;
        closes = 0;
        constructor() { contexts.push(this); }
        createGain() { return { gain: {}, connect() {} }; }
        async close() { this.closes++; this.state = 'closed'; }
    }
    const audio = load('world-book.narration.audio.js', { AudioContext }).EveWorldBookNarrationAudio;
    assert.equal((await audio.prime()).ok, true);
    await audio.prime();
    assert.equal(contexts.length, 1);
    await audio.close();
    await audio.close();
    assert.equal(contexts[0].closes, 1);
    assert.equal(audio.getState(), 'uninitialized');
    assert.equal((await audio.prime()).ok, true);
    assert.equal(contexts.length, 2);
    await audio.close();
    assert.equal(contexts[1].closes, 1);
});

test('native narration skips offline playback, then plays and clears only the narration voice', async () => {
    let online = false;
    const posts = [];
    const native = load('world-book.narration.native.js', {
        AbortController,
        EveWorldBookNarrationAudio: { bytesBase64: bytes => Buffer.from(bytes).toString('base64') },
        async fetch(url, options) {
            if (options.method === 'POST') posts.push([url, JSON.parse(options.body)]);
            return { ok: true, json: async () => ({ ok: true, playbackAvailable: online }) };
        }
    }).EveWorldBookNarrationNative;
    const record = { pcm: Uint8Array.of(1, 2, 3, 4).buffer, sampleRate: 16000 };
    assert.equal(await native.play(record), false);
    assert.equal(posts.length, 0);
    online = true;
    assert.equal(await native.available(true), true);
    const starts = [];
    await native.play(record, { startRatio: 0.5, volume: 0.4,
        onStart: event => starts.push(event.output), isCancelled: () => starts.length > 0 });
    assert.deepEqual(starts, ['native-default']);
    assert.equal(await native.stop(), true);
    assert.deepEqual(posts, [
        ['/api/audioflix/play-voice', { audio: 'AwQ=', deviceId: 'default', sampleRate: 16000,
            channels: 1, volume: 0.4, voiceId: 'world-book-narration', replace: true }],
        ['/api/audioflix/clear-voices', { deviceId: 'default', sampleRate: 24000,
            voiceId: 'world-book-narration', allDevices: true }]
    ]);
});

test('closing Gemini narration rejects the pending passage and releases its socket exactly once', async () => {
    const sent = [];
    let socket;
    class WebSocket {
        static OPEN = 1;
        static CLOSED = 3;
        readyState = WebSocket.OPEN;
        closes = 0;
        constructor() { socket = this; }
        send(message) { sent.push(JSON.parse(message)); }
        close() { this.closes++; this.readyState = WebSocket.CLOSED; this.onclose(); }
    }
    const gemini = load('world-book.narration.gemini.js', {
        WebSocket, setTimeout: () => 1, clearTimeout() {}
    }).EveWorldBookNarrationGemini;
    const passage = gemini.synthesize('Chapter one', { geminiVoice: 'Puck' });
    socket.onopen();
    await new Promise(setImmediate);
    assert.equal(sent[0].setup.speechConfig.voiceConfig.prebuiltVoiceConfig.voiceName, 'Puck');
    assert.equal(sent[1].realtime_input.media_chunks[0].data, 'Chapter one');
    gemini.close('Reader closed');
    await assert.rejects(passage, /Reader closed/);
    gemini.close();
    assert.equal(socket.closes, 1);
    assert.equal(gemini.getConnectionState(), WebSocket.CLOSED);
});

test('an open narration dialog restores the saved voice at startup and refreshes late voices', () => {
    const voices = [{ name: 'Alto', lang: 'en', voiceURI: 'alto' }];
    const select = {
        options: [],
        replaceChildren(first) { this.options = [first]; },
        append(option) { this.options.push(option); }
    };
    const dialog = { dataset: { browserTtsVoiceBound: '1' },
        querySelector: selector => selector === '[data-narration-browser-voice]' ? select : null };
    const synth = new EventTarget();
    synth.getVoices = () => voices;
    load('world-book.narration.agentic.js', {
        document: { readyState: 'complete',
            getElementById: id => id === 'world-book-narration-settings-dialog' ? dialog : null },
        addEventListener() {},
        Option: class { constructor(text, value) { this.text = text; this.value = value; } },
        speechSynthesis: synth,
        EveWorldBookNarrationBridge: { settings: () => ({ browserVoice: 'alto' }) }
    });
    assert.deepEqual(select.options.map(o => o.value), ['', 'alto']);
    assert.equal(select.value, 'alto');
    voices.push({ name: 'Bass', lang: 'en', voiceURI: 'bass' });
    synth.dispatchEvent(new Event('voiceschanged'));
    assert.deepEqual(select.options.map(o => o.value), ['', 'alto', 'bass']);
    assert.equal(select.value, 'alto');
});
