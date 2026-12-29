'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function runRel(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

test('World-Book taxonomy/core.js: normalizeState, CRUD, conflict guards, virtualTagInfo inheritance & entries', () => {
    let seq = 0;
    function walkVirtual(node, fn) {
        if (!node) return;
        fn(node);
        for (const child of node.children || []) walkVirtual(child, fn);
    }
    function virtualPath(root, targetId) {
        const trail = [];
        function visit(node) {
            if (!node) return false;
            trail.push(node);
            if (node.id === targetId) return true;
            for (const child of node.children || []) {
                if (visit(child)) return true;
            }
            trail.pop();
            return false;
        }
        return visit(root) ? trail : [];
    }
    const normalizeTags = (arr) => {
        const seen = new Set();
        const out = [];
        for (const raw of Array.isArray(arr) ? arr : []) {
            const clean = String(raw || '').trim();
            if (!clean) continue;
            const k = clean.toLowerCase();
            if (seen.has(k)) continue;
            seen.add(k);
            out.push(clean);
        }
        return out;
    };

    const ctx = vm.createContext({
        Object, Array, Set, Map, String, Number, Boolean, JSON, Math, Error,
        WorldBook: {
            nowISO: () => '2026-12-28T00:00:00Z',
            makeId: (prefix) => `${prefix}_${++seq}`,
            walkVirtual,
            virtualPath,
            normalizeTags,
            TagMentions: {
                find: (_state, content, existing) => {
                    const lower = String(content || '').toLowerCase();
                    return ['Lore', 'Magic'].filter((t) => lower.includes(t.toLowerCase()) && !existing.includes(t));
                },
            },
        },
    });
    ctx.window = ctx;
    runRel(ctx, 'tools/World-Book/app/assets/js/taxonomy/core.js');
    const tax = ctx.WorldBook.Taxonomy;

    const leaf = { id: 'n_leaf', type: 'note', name: 'Arcane Scroll', tags: ['Alpha', 'alpha'], sharedTags: ['Alpha'], status: 'custom_state', content: 'Mentions Magic lore' };
    const region = { id: 'n_region', type: 'folder', name: 'Highlands', tags: ['World', 'Orphan'], sharedTags: ['World', 'NotManual'], children: [leaf] };
    const book = { id: 'n_book', type: 'folder', name: 'Atlas', tags: [], sharedTags: [], children: [region] };
    const state = {
        tagDefinitions: ['Legacy', { id: 't1', name: 'Alpha' }, { id: 't_dup', name: 'alpha' }, null, { name: '  ' }],
        statusDefinitions: [null, { id: 'canon', name: 'Canon' }, { id: 'canon', name: 'Dup' }, { id: 'draft', name: '' }],
        tagAutomation: {},
        fileMeta: {
            'a.md': { tags: ['Beta', 'Beta'], sharedTags: ['Beta', 'Ghost'], status: 'draft' },
            'bad': null,
        },
        virtualRoot: { id: 'root', type: 'folder', name: 'Root', tags: [], sharedTags: ['IgnoredRoot'], children: [book] },
    };

    assert.equal(tax.normalizeState(state), true);
    assert.equal(state.tagAutomation.pathTagsEnabled, true);
    assert.equal(state.tagAutomation.mentionTagsEnabled, true);
    assert.deepEqual([...state.fileMeta['a.md'].sharedTags], ['Beta']);
    assert.deepEqual([...leaf.sharedTags], []);
    assert.deepEqual([...region.sharedTags], ['World']);
    assert.equal(tax.statusName(state, 'custom_state'), 'Custom state');
    assert.equal(tax.statusName(state, 'unknown_one'), 'Unknown one');

    // ensureTag / createStatus idempotency & blank rejection
    assert.equal(tax.ensureTag(state, '   '), null);
    const createdTag = tax.ensureTag(state, 'Zeta');
    assert.equal(tax.ensureTag(state, 'zeta').id, createdTag.id);
    assert.equal(tax.createStatus(state, ''), null);
    const createdStatus = tax.createStatus(state, 'Archive');
    assert.equal(tax.createStatus(state, 'archive').id, createdStatus.id);

    // renameTag conflict + cascading rename
    assert.equal(tax.renameTag(state, 'missing', 'X'), false);
    assert.throws(() => tax.renameTag(state, createdTag.id, 'alpha'), /already exists/i);
    assert.equal(tax.renameTag(state, 't1', 'AlphaPrime'), true);
    assert.ok(leaf.tags.includes('AlphaPrime'));
    assert.equal(tax.deleteTag(state, 'missing'), false);
    assert.equal(tax.deleteTag(state, createdTag.id), true);

    // renameStatus / statusUsage / deleteStatus guards
    assert.equal(tax.renameStatus(state, 'missing', 'X'), false);
    assert.throws(() => tax.renameStatus(state, createdStatus.id, 'Canon'), /already exists/i);
    assert.equal(tax.renameStatus(state, createdStatus.id, 'Archived'), true);
    assert.ok(tax.statusUsage(state, 'custom_state') >= 1);
    assert.throws(() => tax.deleteStatus(state, 'custom_state'), /still attached/i);
    assert.equal(tax.deleteStatus(state, createdStatus.id), true);
    const singleState = { statusDefinitions: [{ id: 'only', name: 'Only' }], fileMeta: {}, virtualRoot: { id: 'r', status: 'other', children: [] } };
    assert.throws(() => tax.deleteStatus(singleState, 'only'), /At least one status/i);

    // simpleTagInfo + virtualTagInfo + tagSourceLabel + virtualTaggedEntries
    const simple = tax.simpleTagInfo(['A', 'B'], ['b']);
    assert.equal(simple.effective.length, 2);
    assert.deepEqual(simple.visible.map((v) => v.name), ['B']);

    const vinfo = tax.virtualTagInfo(state, leaf);
    const names = vinfo.effective.map((e) => e.name);
    assert.ok(names.includes('AlphaPrime'));
    assert.ok(names.includes('World'));
    assert.ok(names.includes('Highlands'));
    assert.ok(names.includes('Magic'));
    assert.equal(tax.tagSourceLabel({ type: 'manual' }), 'Manual');
    assert.equal(tax.tagSourceLabel({ type: 'shared', origin: 'Highlands' }), 'Shared from Highlands');
    assert.equal(tax.tagSourceLabel({ type: 'path' }), 'Path');
    assert.equal(tax.tagSourceLabel({ type: 'mention' }), 'Mentioned in connected notes');

    const tagged = tax.virtualTaggedEntries(state);
    assert.ok(tagged.some((e) => e.id === 'n_leaf' && e.path.includes('Highlands')));
});

test('World-Book narration/gemini.js: audio normalization, WS synthesize, WebAudio + native playback & cancellation', async () => {
    const sockets = [];
    const hostPosts = [];
    let hostReply = { ok: true };
    let timerId = 0;
    const timers = new Map();
    const intervals = new Map();
    let nowMs = 1000;

    class FakeWebSocket {
        constructor(url) {
            this.url = url;
            this.readyState = 0;
            this.sent = [];
            this.closed = false;
            sockets.push(this);
        }
        send(payload) { this.sent.push(JSON.parse(payload)); }
        close() { this.closed = true; this.readyState = 3; this.onclose?.(); }
        triggerOpen() { this.readyState = 1; this.onopen?.(); }
        triggerMsg(obj) { this.onmessage?.({ data: JSON.stringify(obj) }); }
    }
    FakeWebSocket.OPEN = 1;

    let lastSource = null;
    class FakeAudioContext {
        constructor(opts) {
            this.sampleRate = opts.sampleRate;
            this.currentTime = 0;
            this.suspended = 0;
            this.resumed = 0;
            this.destination = { kind: 'dest' };
        }
        async resume() { this.resumed += 1; }
        async suspend() { this.suspended += 1; }
        createBuffer(_ch, frames) {
            const data = new Float32Array(frames);
            return { getChannelData: () => data, data };
        }
        createBufferSource() {
            const src = {
                started: null,
                stopped: false,
                connect(node) { return node; },
                start(when, offset) { this.started = [when, offset]; },
                stop() { this.stopped = true; this.onended?.(); },
            };
            lastSource = src;
            return src;
        }
        createGain() {
            return { gain: { value: 1 }, connect(dest) { return dest; } };
        }
    }

    const ctx = vm.createContext({
        Object, Array, Set, Map, String, Number, Boolean, Math, JSON, Error, Promise, Date,
        Uint8Array, Int16Array, Float32Array, ArrayBuffer, DataView,
        atob: (b64) => Buffer.from(b64, 'base64').toString('binary'),
        btoa: (bin) => Buffer.from(bin, 'binary').toString('base64'),
        WebSocket: FakeWebSocket,
        AudioContext: FakeAudioContext,
        performance: { now: () => nowMs },
        setTimeout: (fn) => { const id = ++timerId; timers.set(id, fn); return id; },
        clearTimeout: (id) => { timers.delete(id); },
        setInterval: (fn) => { const id = ++timerId; intervals.set(id, fn); return id; },
        clearInterval: (id) => { intervals.delete(id); },
        WorldBook: {
            NarrationHost: {
                request: async (msg) => { hostPosts.push(msg); return hostReply; },
                post: (msg) => { hostPosts.push(msg); },
            },
        },
    });
    ctx.window = ctx;
    runRel(ctx, 'tools/World-Book/app/assets/js/narration/gemini.js');

    const { GeminiNarrator, GeminiNarrationAudio } = ctx.WorldBook;
    // normalizeRecord & durationSeconds
    const pcm1s = new ArrayBuffer(24000 * 2);
    const normBuf = GeminiNarrationAudio.normalizeRecord({ pcm: pcm1s, sampleRate: 24000 });
    assert.equal(GeminiNarrationAudio.durationSeconds(normBuf), 1);
    const viewNorm = GeminiNarrationAudio.normalizeRecord({ pcm: new Uint8Array(pcm1s, 0, 4800), sampleRate: 100 });
    assert.equal(viewNorm.sampleRate, 8000);
    assert.equal(GeminiNarrationAudio.normalizeRecord({ pcm: new ArrayBuffer(3) }), null);

    // setupMessage verbatim modes
    const narrator = new GeminiNarrator();
    assert.match(narrator.setupMessage({ strictVerbatim: true }).setup.systemInstruction.parts[0].text, /exactly/i);
    assert.match(narrator.setupMessage({ strictVerbatim: false }).setup.systemInstruction.parts[0].text, /naturally/i);

    // synthesize success + transcript merge + model migration
    const synthPromise = narrator.synthesize('Hello world passage', { geminiVoice: 'Aoede' });
    assert.equal(sockets.length, 1);
    sockets[0].triggerOpen();
    await new Promise((r) => setImmediate(r));
    assert.equal(narrator.isGenerating(), true);
    await assert.rejects(() => narrator.synthesize('Concurrent', { geminiVoice: 'Aoede' }), /already narrating/i);
    sockets[0].triggerMsg({ type: 'session_ready', model: 'gemini-test-1' });
    sockets[0].triggerMsg({ type: 'model_migrated', to: 'gemini-test-2' });
    sockets[0].triggerMsg({ audio: Buffer.alloc(24000).toString('base64') }); // 0.5s > 0.25s min
    sockets[0].triggerMsg({ type: 'transcription', text: 'Hello' });
    sockets[0].triggerMsg({ type: 'transcription', text: 'Hello world' });
    sockets[0].triggerMsg({ type: 'transcription', text: 'world' });
    sockets[0].triggerMsg({ type: 'transcription', text: 'passage' });
    sockets[0].triggerMsg({ type: 'turn_complete' });
    const record = await synthPromise;
    assert.equal(record.model, 'gemini-test-2');
    assert.equal(record.spokenText, 'Hello world passage');
    assert.equal(narrator.isPlayableRecord(record), true);

    const flushMicro = () => new Promise((r) => setImmediate(r));
    // Short-audio rejection + server error + cancelGeneration
    const shortP = narrator.synthesize('A'.repeat(200), { geminiVoice: 'Aoede' });
    await flushMicro();
    sockets[0].triggerMsg({ audio: Buffer.alloc(100).toString('base64') });
    sockets[0].triggerMsg({ type: 'turn_complete' });
    await assert.rejects(() => shortP, /ended before/i);

    const errP = narrator.synthesize('Err', { geminiVoice: 'Aoede' });
    await flushMicro();
    sockets[0].triggerMsg({ type: 'error', message: 'Quota hit' });
    await assert.rejects(() => errP, /Quota hit/);

    const cancelP = narrator.synthesize('Cancel me', { geminiVoice: 'Aoede' });
    await flushMicro();
    narrator.cancelGeneration();
    await assert.rejects(() => cancelP, /stopped/i);

    // Corrupt playback throw + WebAudio play/pause/resume/end
    await assert.rejects(() => narrator.play({ pcm: null }), /corrupt/i);
    const ratios = [];
    const playP = narrator.play(record, { volume: 0.7 }, (r) => ratios.push(r), 0.25);
    await flushMicro();
    await narrator.pause();
    await narrator.resume();
    lastSource.onended();
    await playP;
    assert.equal(ratios[0], 0.25);
    assert.equal(ratios[ratios.length - 1], 1);

    // Native AudioFlix routing play + pause + resume + timer finish
    const nativeRatios = [];
    const nativeP = narrator.play(record, { routeToAudioflix: true, volume: 0.8 }, (r) => nativeRatios.push(r), 0.2);
    await flushMicro();
    assert.ok(hostPosts.some((m) => m.type === 'eve-world-book-narration-play'));
    nowMs += 200;
    for (const fn of intervals.values()) fn();
    await narrator.pause();
    await narrator.resume();
    await flushMicro();
    for (const fn of [...timers.values()]) fn();
    assert.equal(await nativeP, true);
    assert.equal(nativeRatios[nativeRatios.length - 1], 1);

    // Native routing rejection falls back to WebAudio
    hostReply = { ok: false };
    const fbP = narrator.play(record, { routeToAudioflix: true }, null, 0);
    await flushMicro();
    lastSource.onended();
    await fbP;
    narrator.close();
});
