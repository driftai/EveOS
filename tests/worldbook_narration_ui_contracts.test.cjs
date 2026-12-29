'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function makeNode(id = '', tag = 'div') {
    const attrs = new Map();
    const classes = new Set();
    const listeners = Object.create(null);
    return {
        id, tagName: tag.toUpperCase(), open: false, disabled: false, value: '', textContent: '',
        href: '', title: '', className: '', files: [], isConnected: true,
        dataset: Object.create(null), children: [],
        classList: {
            add: (...xs) => xs.forEach((c) => classes.add(c)),
            remove: (...xs) => xs.forEach((c) => classes.delete(c)),
            contains: (c) => classes.has(c),
        },
        setAttribute(k, v) { attrs.set(k, String(v)); if (k === 'open') this.open = true; },
        removeAttribute(k) { attrs.delete(k); if (k === 'open') this.open = false; },
        showModal() { this.open = true; },
        close() { this.open = false; },
        append(...ns) { this.children.push(...ns); },
        replaceChildren(...ns) { this.children = [...ns]; },
        closest: () => ({ open: true }),
        scrollIntoView() { this._scrolled = true; },
        addEventListener(t, fn) { (listeners[t] = listeners[t] || []).push(fn); },
        emit(t, ev = {}) { for (const fn of listeners[t] || []) fn({ currentTarget: this, ...ev }); },
        click() { this.emit('click'); },
    };
}

test('World-Book narration UI initializes dialog, documents CRUD, dictation, settings, playback state, and host commands', async () => {
    const els = Object.create(null);
    for (const id of [
        'reader-library-dialog', 'reader-status', 'reader-cache-stats', 'reader-document-list',
        'reader-paste-title', 'reader-paste-text', 'reader-dictate-btn', 'reader-browser-voice',
        'reader-engine', 'reader-gemini-voice', 'reader-rate', 'reader-pitch', 'reader-volume',
        'reader-engine-note', 'reader-source-title', 'reader-progress', 'reader-progress-label',
        'reader-play-btn', 'reader-cache-list', 'reader-passage-preview', 'reader-library-btn',
        'read-aloud-btn', 'reader-detach-btn', 'reader-file-input', 'reader-save-text-btn',
        'reader-pause-btn', 'reader-stop-btn', 'reader-next-btn', 'reader-previous-btn',
        'reader-clear-cache-btn',
    ]) els[id] = makeNode(id);

    const closeBtn = makeNode('close', 'button');
    const cacheDetails = makeNode('cache-details', 'details'); cacheDetails.open = true;
    const winListeners = Object.create(null);
    const ctrlListeners = Object.create(null);
    const loaded = [];
    const actions = [];
    const posted = [];
    const savedSettings = [];
    let docs = [{ id: 'd1', title: 'World Lore', format: 'md', characterCount: 250, hasSource: true }];

    let recognitionInst = null;
    class FakeSpeechRec {
        constructor() { recognitionInst = this; }
        start() { this.started = true; }
        stop() { this.stopped = true; this.onend?.(); }
    }

    const win = {
        SpeechRecognition: FakeSpeechRec,
        speechSynthesis: { addEventListener() {} },
        setTimeout: () => 1,
        addEventListener: (t, fn) => { (winListeners[t] = winListeners[t] || []).push(fn); },
        WorldBook: {
            Narration: {
                browser: { voices: () => [{ name: 'Aria', lang: 'en-US', voiceURI: 'aria' }] },
                load: (src) => { if (!src?.text) throw new Error('empty'); loaded.push(src); },
                play: () => actions.push('play'),
                pause: () => actions.push('pause'),
                stop: () => actions.push('stop'),
                next: () => actions.push('next'),
                previous: () => actions.push('previous'),
                seekProgress: (v, a) => actions.push({ seek: v, autoplay: a }),
                snapshot: () => ({ status: 'playing' }),
                clearSourceCache: async (id) => actions.push({ clearSource: id }),
                clearAudioCache: async () => actions.push('clearAudioCache'),
                focusCachedPassage: () => ({ ok: true, message: 'Focused passage 1' }),
                addEventListener: (t, fn) => { (ctrlListeners[t] = ctrlListeners[t] || []).push(fn); },
            },
            NarrationLayout: { preference: () => 'split', apply() {}, bind() {} },
            NarrationPresentation: { humanBytes: (b) => `${b} B`, renderPassage() {} },
            NarrationStore: {
                stats: async () => ({ count: 3, sources: 1, bytes: 4096 }),
                settings: () => ({ engine: 'gemini', browserVoice: '', geminiVoice: 'Puck', rate: 1, pitch: 1, volume: 0.8 }),
                saveSettings: (patch) => savedSettings.push(patch),
            },
            NarrationHost: { isHostEvent: () => true, post: (m) => posted.push(m) },
            NarrationCacheUI: { refresh: async () => {} },
            NarrationText: { editorSource: () => ({ id: 'ed:1', title: 'Entry', text: 'Hello realm' }) },
            API: {
                getReaderDocuments: async () => ({ documents: docs }),
                getReaderDocument: async (id) => ({ document: { id, title: 'World Lore', text: 'Ancient history.' } }),
                deleteReaderDocument: async (id) => { docs = docs.filter((d) => d.id !== id); },
                importReaderDocument: async (file) => ({ document: { id: 'd2', title: file.name, text: 'Imported text' } }),
                saveReaderText: async (title, text) => ({ document: { id: 'd3', title, text } }),
                readerDocumentDownloadUrl: (id) => `/api/reader/${id}/download`,
            },
        },
    };

    const ctx = vm.createContext({
        window: win,
        document: {
            getElementById: (id) => els[id] || null,
            createElement: (tag) => makeNode('', tag),
            querySelector: (sel) => (sel === '[data-reader-close]' ? closeBtn : sel === '.narration-cache-manager' ? cacheDetails : null),
        },
        Option: function FakeOption(text, value) { this.text = text; this.value = value; },
        Map,
        Date,
    });

    const abs = path.join(ROOT, 'tools/World-Book/app/assets/js/narration/ui.js');
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });

    // 1. Initialization announces ready and disables browser-only controls under Gemini engine
    assert.ok(posted.some((m) => m.type === 'eve-world-book-narration-ready'));
    assert.equal(els['reader-browser-voice'].disabled, true);
    assert.equal(els['reader-gemini-voice'].disabled, false);

    // 2. Open dialog loads documents & cache stats, two-click delete removes document + source cache
    els['reader-library-btn'].click();
    await new Promise((r) => setImmediate(r));
    assert.equal(els['reader-library-dialog'].open, true);
    assert.equal(els['reader-document-list'].children.length, 1);
    const card = els['reader-document-list'].children[0];
    const openBtn = card.children[0];
    openBtn.click();
    await new Promise((r) => setImmediate(r));
    assert.equal(loaded.at(-1).id, 'reader:d1');

    const deleteBtn = card.children[1].children[1];
    deleteBtn.click();
    assert.equal(deleteBtn.textContent, 'Remove now');
    deleteBtn.click();
    await new Promise((r) => setImmediate(r));
    assert.equal(docs.length, 0);

    // 3. Save pasted text, file import, dictation start/result/stop
    els['reader-paste-title'].value = 'Notes';
    els['reader-paste-text'].value = 'Read this aloud.';
    els['reader-save-text-btn'].click();
    await new Promise((r) => setImmediate(r));
    assert.equal(loaded.at(-1).id, 'reader:d3');

    els['reader-file-input'].files = [{ name: 'chapter.txt' }];
    els['reader-file-input'].emit('change');
    await new Promise((r) => setImmediate(r));
    assert.equal(loaded.at(-1).id, 'reader:d2');

    els['reader-dictate-btn'].click();
    assert.ok(recognitionInst?.started);
    recognitionInst.onresult({ resultIndex: 0, results: [{ isFinal: true, 0: { transcript: 'Spoken line' } }] });
    assert.ok(els['reader-paste-text'].value.includes('Spoken line'));
    els['reader-dictate-btn'].click();
    assert.equal(els['reader-dictate-btn'].textContent, 'Dictate');

    // 4. Settings change, transport buttons, two-step clear cache, state render, go-to-cached, host commands
    els['reader-engine'].value = 'browser';
    els['reader-engine'].emit('change');
    assert.equal(els['reader-browser-voice'].disabled, false);
    assert.ok(savedSettings.some((s) => s.engine === 'browser'));

    for (const id of ['reader-play-btn', 'reader-pause-btn', 'reader-stop-btn', 'reader-next-btn', 'reader-previous-btn']) {
        els[id].click();
    }
    els['reader-progress'].value = '500';
    els['reader-progress'].emit('input');
    els['reader-progress'].emit('change');
    els['reader-clear-cache-btn'].click();
    els['reader-clear-cache-btn'].click();
    await new Promise((r) => setImmediate(r));
    assert.ok(actions.includes('clearAudioCache'));

    ctrlListeners.state[0]({ detail: { source: { title: 'Atlas' }, index: 0, passageCount: 2, passageRatio: 0.5, overallRatio: 0.25, status: 'paused' } });
    assert.equal(els['reader-play-btn'].textContent, 'Resume');
    winListeners['eve:world-book-narration-go-to'][0]({ detail: { index: 0 } });
    assert.equal(els['reader-passage-preview']._scrolled, true);

    for (const fn of winListeners.message) {
        await fn({ data: { type: 'eve-world-book-narration-settings', settings: { engine: 'gemini', volume: 0.7 } } });
        await fn({ data: { type: 'eve-world-book-narration-command', action: 'load-source', data: { source: { id: 'h1', text: 'Host text' }, autoplay: true, showReader: true } } });
        await fn({ data: { type: 'eve-world-book-narration-command', action: 'seek-progress', data: { value: 400, autoplay: false } } });
    }
    closeBtn.click();
    assert.equal(els['reader-library-dialog'].open, false);
});
