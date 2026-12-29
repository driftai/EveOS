'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const CTRL_FILE = path.resolve(__dirname, '../tools/World-Book/app/assets/js/narration/controller.js');

function loadNarration(overrides = {}) {
    const store = new Map();
    const hostPosts = [];
    const states = [];
    let settings = { enabled: true, engine: 'gemini', geminiVoice: 'Aoede', strictVerbatim: true, backgroundPrefetch: true, rate: 1 };
    let synthCount = 0;
    let browserSpoken = [];

    class FakeBrowserNarrator {
        constructor() { this.paused = false; this.stopped = false; }
        async speak(text, _s, onBoundary) {
            browserSpoken.push(text);
            onBoundary?.({ charIndex: Math.floor(text.length / 2), name: 'word' });
        }
        pause() { this.paused = true; }
        resume() { this.paused = false; }
        stop() { this.stopped = true; }
    }

    class FakeGeminiNarrator {
        constructor() { this.generating = false; this.cancelled = 0; this.stopped = 0; }
        isPlayableRecord(r) { return Boolean(r && r.audioData); }
        isGenerating() { return this.generating; }
        cancelGeneration() { this.cancelled += 1; }
        stopPlayback() { this.stopped += 1; }
        async synthesize(passage) {
            synthCount += 1;
            return { audioData: `pcm:${passage}`, durationSec: 2.5, model: 'gemini-tts', spokenText: passage };
        }
        async play(_rec, _s, onProgress) {
            onProgress?.(0.5);
            onProgress?.(1);
        }
        async pause() {}
        async resume() {}
    }

    const ctx = {
        console: { log() {}, warn() {}, error() {} },
        EventTarget, Map, Set, Array, Object, String, Number, Math, Promise, Error,
        CustomEvent: class extends Event { constructor(t, init = {}) { super(t); this.detail = init.detail; } },
        performance: { now: () => 1000 },
        setInterval: () => 1,
        clearInterval() {},
        WorldBook: {
            BrowserNarrator: FakeBrowserNarrator,
            GeminiNarrator: FakeGeminiNarrator,
            NarrationHost: { post: (m) => hostPosts.push(m) },
            NarrationIntegrity: {
                hash: (v) => `h_${String(v).length}_${String(v).slice(0, 8)}`,
                inspectRecord: (rec) => ({ key: rec.key, valid: true }),
            },
            NarrationText: {
                split: (txt) => String(txt).split('|').map((s) => s.trim()).filter(Boolean),
                progressMarker: (p, r) => ({ start: Math.floor(p.length * r), end: p.length }),
                offsetForRatio: (p, r) => Math.floor(p.length * r),
                markerRange: (_p, b) => ({ start: b.charIndex, end: b.charIndex + 4 }),
            },
            GeminiNarrationAudio: { durationSeconds: () => 2 },
            NarrationStore: {
                settings: () => ({ ...settings }),
                getAudio: async (k) => store.get(k) || null,
                putAudio: async (rec) => { const saved = { ...rec, createdAt: 1 }; store.set(rec.key, saved); return saved; },
                deleteAudio: async (k) => { store.delete(k); },
                clearAudio: async () => { store.clear(); },
                clearSource: async (sid) => {
                    let n = 0;
                    for (const [k, v] of store) if (v.sourceId === sid) { store.delete(k); n += 1; }
                    return n;
                },
            },
        },
        ...overrides,
    };
    ctx.window = ctx;
    vm.createContext(ctx);
    vm.runInContext(fs.readFileSync(CTRL_FILE, 'utf8'), ctx, { filename: CTRL_FILE });
    const ctrl = ctx.WorldBook.Narration;
    ctrl.addEventListener('state', (e) => states.push(e.detail));
    return {
        ctrl, store, hostPosts, states, browserSpoken,
        setSettings: (patch) => { settings = { ...settings, ...patch }; },
        getSynthCount: () => synthCount,
    };
}

test('WorldBook NarrationController loads, synthesizes/caches Gemini passages, runs browser engine, seeks, pauses, and inspects cache', async () => {
    const env = loadNarration();
    const { ctrl, store, hostPosts } = env;

    assert.throws(() => ctrl.play(), /Choose an entry/);
    assert.throws(() => ctrl.load({ text: '' }), /does not contain speakable text/);

    const loaded = ctrl.load({ id: 'entry-1', title: 'Lore', locator: 'ch1', kind: 'entry', text: 'First passage here | Second passage here' });
    assert.equal(loaded.status, 'ready');
    assert.equal(loaded.passageCount, 2);

    // Play full Gemini run (synthesizes + caches + prefetches passage 2 -> completes)
    ctrl.play();
    await new Promise((r) => setTimeout(r, 25));
    assert.equal(ctrl.status, 'complete');
    assert.equal(store.size, 2);
    assert.equal(env.getSynthCount(), 2);
    assert.ok(hostPosts.length >= 4);

    // Inspect & focus cached passage record
    const rec0 = [...store.values()].find((r) => r.passageIndex === 0);
    assert.equal(ctrl.inspectCachedRecord(rec0).reading.status, 'complete');
    assert.equal(ctrl.focusCachedPassage({ sourceId: 'other', passageIndex: 0 }).ok, false);
    assert.equal(ctrl.focusCachedPassage(rec0).ok, true);
    assert.equal(ctrl.index, 0);
    assert.equal(ctrl.cachePassageStatus(rec0).status, 'selected');

    // seekProgress (midway & 1000=complete), pause/resume, next/previous
    ctrl.seekProgress(750, false);
    assert.equal(ctrl.index, 1);
    assert.equal(ctrl.passageRatio, 0.5);
    ctrl.seekProgress(1000, false);
    assert.equal(ctrl.status, 'complete');

    // Browser narration engine path
    env.setSettings({ engine: 'browser' });
    ctrl.seek(0, true);
    await new Promise((r) => setTimeout(r, 25));
    assert.equal(ctrl.status, 'complete');
    assert.equal(env.browserSpoken.length, 2);

    // Disabled narration emits error cleanly
    env.setSettings({ enabled: false });
    ctrl.play();
    await new Promise((r) => setTimeout(r, 15));
    assert.equal(ctrl.status, 'error');

    // Cache cleanup methods
    assert.equal(await ctrl.clearSourceCache('entry-1'), 2);
    await ctrl.clearAudioCache();
    assert.equal(store.size, 0);
});
