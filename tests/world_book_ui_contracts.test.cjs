'use strict';
// World Book lifecycle, Notes and reader-companion behavior with the DOM, network and storage replaced.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const DIR = 'js/modules/features/world-book/';
const tick = () => new Promise((resolve) => setImmediate(resolve));

function context(globals = {}) {
    const events = [];
    const ctx = vm.createContext({ console: { warn() {} }, setTimeout, clearTimeout, Promise, AbortController,
        btoa, atob, Uint8Array, Date, JSON, URLSearchParams, location: { protocol: 'file:', hostname: '', origin: 'null', search: '' },
        CustomEvent: class { constructor(type, init = {}) { this.type = type; this.detail = init.detail; } },
        addEventListener() {}, dispatchEvent: (event) => events.push(event), ...globals });
    ctx.window = ctx;
    ctx.events = events;
    return ctx;
}

function run(ctx, file) {
    const abs = path.join(ROOT, DIR, file);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
    return ctx;
}

function el(tag = 'div') {
    const node = { tagName: tag, dataset: {}, style: {}, attrs: {}, children: [], options: [], listeners: {}, q: {}, qa: {},
        isConnected: true, hidden: false, disabled: false, textContent: '', value: '',
        setAttribute(key, value) { this.attrs[key] = String(value); },
        getAttribute(key) { return this.attrs[key] ?? null; },
        addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); },
        querySelector(selector) { return (this.q[selector] ||= el()); },
        querySelectorAll(selector) { return this.qa[selector] || []; },
        append(...items) { this.children.push(...items); this.options.push(...items); },
        replaceChildren() { this.children = []; this.options = []; },
        remove() { this.isConnected = false; },
        attachShadow() { this.shadowRoot = el('#shadow'); return this.shadowRoot; },
        focus() {} };
    const set = new Set();
    node.classList = { add: (c) => set.add(c), remove: (c) => set.delete(c), contains: (c) => set.has(c),
        toggle(c, on) { const next = on === undefined ? !set.has(c) : Boolean(on); if (next) set.add(c); else set.delete(c); return next; } };
    return node;
}

function response(payload, ok = true) { return { ok, status: ok ? 200 : 500, json: async () => payload }; }

test('World Book discovery picks the first answering controller in priority order, then reuses only it', async () => {
    const calls = [];
    const fetch = async (url) => {
        calls.push(url);
        if (url.includes(':8765/api/world-book/status')) return response({ running: true, state: 'running', instanceId: 'a' });
        if (url.includes(':3000/api/world-book/status')) return response({ running: false, state: 'stopped' });
        throw new TypeError('connection refused');
    };
    const ctx = run(context({ fetch }), 'world-book.client.js');
    const first = await ctx.EveWorldBook.client.refresh(true);
    assert.equal(first.baseUrl, 'http://127.0.0.1:8765', '8765 outranks the later 3000 fallback');
    assert.equal(first.running, true);
    assert.equal(first.source, 'managed');
    assert.equal(first.instanceId, 'a');
    calls.length = 0;
    await ctx.EveWorldBook.client.refresh(true);
    assert.deepEqual(calls.filter((u) => u.includes('/api/world-book/status')), ['http://127.0.0.1:8765/api/world-book/status']);
});

test('Notes refresh answers from fresh health without republishing, and a dead port falls back to the controller', async () => {
    let health = { ok: true, service: 'eveos-notes', port: 8767 };
    const calls = [];
    const fetch = async (url) => {
        calls.push(url);
        if (url.endsWith('/api/health')) {
            if (!health) throw new TypeError('connection refused');
            return response(health);
        }
        return response({ running: false, state: 'stopped', port: 8767 });
    };
    const pending = new Set();
    const ctx = run(context({ fetch,
        setTimeout(fn) { pending.add(fn); return fn; },
        clearTimeout(fn) { pending.delete(fn); },
        EveOSLocalControl: { ensure: async () => ({ baseUrl: 'http://127.0.0.1:9082/' }) } }),
        'world-book.notes.client.js');
    const client = ctx.EveWorldBook.notesClient;
    const ready = await client.refresh();
    assert.equal(pending.size, 0);
    assert.equal(ready.running, true);
    assert.equal(ready.serverState, 'running');
    const published = ctx.events.length;
    const cached = await client.refresh();
    assert.equal(cached.running, true);
    assert.equal(calls.length, 1, 'fresh health makes no request');
    assert.equal(ctx.events.length, published, 'cached health is not republished');

    health = null;
    client.resetConnection();
    const fallback = await client.refresh();
    assert.equal(fallback.serverState, 'stopped');
    assert.equal(fallback.controllerAvailable, true);
    assert.equal(calls.at(-1), 'http://127.0.0.1:9082/api/notes-service/status');
    assert.equal(pending.size, 0);
});

test('Notes service pill and toggle reflect each lifecycle state', () => {
    const handlers = {};
    const ctx = run(context({ addEventListener: (type, fn) => { handlers[type] = fn; },
        EveWorldBook: { notesClient: { state: { running: false, serverState: 'stopped' } } } }),
        'world-book.notes.lifecycle.js');
    const overlay = el();
    overlay.dataset.view = 'notes';
    ctx.EveWorldBook.notesLifecycle.bind(overlay);
    const pill = overlay.querySelector('[data-notes-service-pill]');
    const toggle = overlay.querySelector('[data-notes-service-toggle]');
    assert.equal(toggle.dataset.notesLifecycleBound, '1');
    ctx.EveWorldBook.notesLifecycle.render({ running: false, serverState: 'blocked', message: 'Port in use', busy: true });
    assert.equal(pill.dataset.state, 'blocked');
    assert.equal(pill.textContent, 'Notes blocked');
    assert.equal(pill.title, 'Port in use');
    assert.equal(toggle.disabled, true);
    assert.equal(overlay.querySelector('[data-world-book-status]').textContent, 'Port in use');
    ctx.EveWorldBook.notesLifecycle.render({ running: true, serverState: 'running' });
    assert.equal(pill.dataset.state, 'running');
    assert.equal(pill.textContent, 'Notes online');
    assert.equal(toggle.textContent, 'Stop Notes');
    handlers['eve:notes-status']({ detail: { running: false, serverState: 'blocked', message: 'Busy' } });
    assert.equal(pill.dataset.state, 'blocked');
    assert.equal(pill.title, 'Busy');
    ctx.EveWorldBook.notesLifecycle.render({});
    assert.equal(pill.dataset.state, 'stopped');
});

test('server-only controls disable while World Book is offline and re-enable when it runs', () => {
    const ctx = run(context(), 'world-book.offline.js');
    const overlay = el();
    const buttons = [el('button'), el('button')];
    overlay.qa['[data-world-book-needs-server]'] = buttons;
    ctx.EveWorldBook.offline.setServerState(overlay, false);
    buttons.forEach((b) => { assert.equal(b.disabled, true); assert.equal(b.getAttribute('aria-disabled'), 'true'); });
    ctx.EveWorldBook.offline.setServerState(overlay, true);
    buttons.forEach((b) => { assert.equal(b.disabled, false); assert.equal(b.getAttribute('aria-disabled'), 'false'); });
});

test('switching views marks only the chosen tab active and remembers it', async () => {
    const overlay = el();
    overlay.dataset.view = 'world';
    const tabs = ['notes', 'world', 'portal'].map((view) => { const b = el('button'); b.dataset.worldBookView = view; return b; });
    overlay.qa['[data-world-book-view]'] = tabs;
    const saved = {};
    const document = { addEventListener() {}, getElementById: () => overlay, querySelector: () => null, body: el('body') };
    const ctx = run(context({ document, requestAnimationFrame() {},
        localStorage: { getItem: (k) => saved[k] ?? null, setItem: (k, v) => { saved[k] = v; } } }), 'world-book.overlay.js');
    await ctx.EveWorldBook.setView('notes');
    assert.equal(overlay.dataset.view, 'notes');
    assert.equal(saved.eveNotesWorldBookView, 'notes');
    assert.deepEqual(tabs.map((b) => [b.classList.contains('is-active'), b.getAttribute('aria-selected')]),
        [[true, 'true'], [false, 'false'], [false, 'false']]);
});

test('Notes delete sends the typed confirmation and revision, and a cancelled prompt deletes nothing', async () => {
    const deleted = [], cleared = [], statuses = [];
    let answer = 'a.md';
    const opened = { name: 'a.md', rootId: 'r1', path: 'p/a.md', revision: 7 };
    const ns = {
        notesClient: { delete: async (...args) => { deleted.push(args); return { message: 'Deleted a.md' }; } },
        notesWorkspace: { context: () => ({ opened, rootId: 'r1' }), isOpenedDiskCurrent: () => true, canLeave: async () => true,
            clearEditor: (m) => cleared.push(m), refreshList: async () => {}, status: (m) => statuses.push(m) }
    };
    const ctx = run(context({ EveWorldBook: ns, showPrompt: async () => answer }), 'world-book.notes.operations.js');
    const overlay = el();
    overlay.q['[data-eve-notes-filter]'] = { value: '   ' };
    ctx.EveWorldBook.notesOperations.bind(overlay);
    const click = (selector) => overlay.listeners.click[0]({ target: { closest: (s) => (s === selector ? {} : null) } });
    click('[data-eve-notes-delete]');
    for (let i = 0; i < 5; i += 1) await tick();
    assert.deepEqual(deleted, [['r1', 'p/a.md', 'a.md', 7]]);
    assert.deepEqual(cleared, ['Deleted a.md']);
    answer = null;
    click('[data-eve-notes-delete]');
    for (let i = 0; i < 5; i += 1) await tick();
    assert.equal(deleted.length, 1, 'cancelled confirmation');
    click('[data-eve-notes-search-all]');
    await tick();
    assert.deepEqual(statuses, ['Enter a search query first.']);
});

test('Spatial Notes import sends the whole file as base64, including files past one chunk', async () => {
    const sent = [];
    const ns = { notesClient: { importSpatial: async (encoded) => { sent.push(encoded); return { ok: true }; } } };
    const ctx = run(context({ EveWorldBook: ns }), 'world-book.notes.backup.js');
    const bytes = Uint8Array.from({ length: 0x8000 * 2 + 5 }, (_, i) => (i * 31) % 256);
    const result = await ctx.EveWorldBook.notesBackup.importSpatial({ arrayBuffer: async () => bytes.buffer });
    assert.deepEqual(result, { ok: true });
    assert.deepEqual(Buffer.from(sent[0], 'base64'), Buffer.from(bytes));
});

test('narration settings fall back to the shared browser voice unless one is saved for World Book', () => {
    const store = { eveBrowserTtsVoice: 'voice-9' };
    const localStorage = { getItem: (k) => store[k] ?? null, setItem: (k, v) => { store[k] = v; } };
    const bridge = run(context({ localStorage }), 'world-book.narration.bridge.js').EveWorldBookNarrationBridge;
    assert.equal(bridge.settings().browserVoice, 'voice-9');
    store.eveWorldBookNarrationSettings = JSON.stringify({ browserVoice: '', rate: 9 });
    assert.equal(bridge.settings().browserVoice, '', 'an explicit default is kept');
    assert.equal(bridge.settings().rate, 2);
});

test('narration clips split text into sentence-bounded passages under the limit with a stable hash', () => {
    const clips = run(context({ localStorage: { getItem: () => null, setItem() {} } }), 'world-book.narration.clips.js')
        .EveWorldBookNarrationClips;
    assert.equal(clips.ready, true);
    assert.deepEqual([...clips.split('One. Two!  Three?', 8)], ['One.', 'Two!', 'Three?']);
    assert.deepEqual([...clips.split('One. Two.', 600)], ['One. Two.']);
    assert.equal(clips.split(' \n ... ').length, 0);
    assert.equal(clips.hash('abc'), clips.hash('abc'));
    assert.notEqual(clips.hash('abc'), clips.hash('abd'));
    assert.equal(clips.defaults.geminiVoice, 'Aoede');
});

test('closing the inline reader companion clears it so the next open mounts a fresh surface', async () => {
    const hosts = [];
    const document = { querySelector: () => null, querySelectorAll: () => [], body: el('body'),
        createElement: (tag) => { const node = el(tag); if (tag === 'div') hosts.push(node); return node; } };
    class Option { constructor(text, value) { this.text = text; this.value = value; } }
    const ctx = run(context({ document, Option, open: () => null }), 'world-book.narration.companion.js');
    const companion = ctx.EveWorldBookNarrationCompanion;
    assert.equal(await companion.open({ source: { title: 'Dune' } }), 'inline');
    assert.equal(hosts[0].shadowRoot.querySelector('[data-reader-title]').textContent, 'Dune');
    companion.close();
    assert.equal(hosts[0].isConnected, false);
    assert.equal(companion.getMode(), '');
    assert.equal(await companion.open(), 'inline');
    assert.equal(hosts.length, 2, 'a fresh host is mounted');
});

test('loading a narration script twice keeps the live instance instead of replacing it', () => {
    const ctx = context({ localStorage: { getItem: () => null, setItem() {} } });
    const files = { EveWorldBookNarrationClips: ['world-book.narration.clips.js', 'split'],
        EveWorldBookNarrationNative: ['world-book.narration.native.js', 'play'],
        EveWorldBookNarrationAudio: ['world-book.narration.audio.js', 'prime'],
        EveWorldBookNarrationRuntime: ['world-book.narration.runtime.js', 'play'] };
    for (const [name, [file, fn]] of Object.entries(files)) {
        run(ctx, file);
        const live = ctx[name][fn];
        assert.equal(typeof live, 'function', name);
        run(ctx, file);
        assert.equal(ctx[name][fn], live, `${name} was replaced on reload`);
    }
});

test('the detached-window poll does not republish an unchanged open state', () => {
    let poll;
    const ctx = run(context({
        setInterval: fn => { poll = fn; }, document: { addEventListener() {} }
    }), 'world-book.detach.js');
    poll();
    const before = ctx.events.length;
    poll();
    assert.equal(ctx.events.length, before);
    assert.equal(ctx.EveWorldBook.detached.isOpen(), false);
});

test('Notes editor tools bind once and scratchpad edits leave other narration sources alone', () => {
    const overlay = el(), changes = [];
    const source = { id: 'chapter-1' };
    const ctx = context({ EveWorldBookNarrationRuntime: {
        getState: () => ({ source }), previewSource: text => changes.push(text)
    } });
    run(ctx, 'world-book.notes.editor-tools.js');
    run(ctx, 'world-book.notes.narration.js');
    const { notesEditorTools, notesNarration } = ctx.EveWorldBook;
    notesEditorTools.bind(overlay);
    notesEditorTools.bind(overlay);
    assert.equal(overlay.listeners.click.length, 1);
    assert.equal(overlay.querySelector('[data-eve-notes-editor]').listeners.input.length, 1);
    notesNarration.notifyChanged('unrelated');
    source.id = 'eveos:scratchpad';
    notesNarration.notifyChanged('current');
    assert.deepEqual(changes, ['current']);
});

test('unloading releases the narration connection and audio output', () => {
    const handlers = {}, closed = [];
    const ctx = context({
        addEventListener: (name, cb) => { handlers[name] = cb; },
        EveWorldBookNarrationGemini: { close: () => closed.push('gemini') },
        EveWorldBookNarrationAudio: { close: () => closed.push('audio') }
    });
    run(ctx, 'world-book.narration.clips.js');
    run(ctx, 'world-book.narration.runtime.js');
    handlers.beforeunload();
    assert.deepEqual(closed.sort(), ['audio', 'gemini']);
});

test('Notes font selection and size persist when the workspace is rebuilt', () => {
    const saved = new Map();
    const ctx = run(context({ localStorage: {
        getItem: key => saved.get(key) ?? null, setItem: (key, value) => saved.set(key, value)
    } }), 'world-book.notes.workspace.js');
    const first = el();
    ctx.EveWorldBook.notesWorkspace.bind(first);
    const font = first.querySelector('[data-eve-notes-font]');
    const size = first.querySelector('[data-eve-notes-font-size]');
    font.value = 'Verdana';
    font.listeners.change[0]();
    size.value = '21';
    size.listeners.input[0]();
    const second = el();
    ctx.EveWorldBook.notesWorkspace.bind(second);
    const editor = second.querySelector('[data-eve-notes-editor]');
    assert.equal(editor.style.fontFamily, 'Verdana');
    assert.equal(editor.style.fontSize, '21px');
});

test('a rebuilt overlay wires its Notes tab to a real view change', async () => {
    const root = el(), tab = el('button');
    root.qa['[data-world-book-view]'] = [tab];
    tab.dataset.worldBookView = 'notes';
    let mounted = null;
    const document = { addEventListener() {}, createElement: () => root, getElementById: () => mounted,
        querySelector: () => null, body: Object.assign(el('body'), { appendChild: node => { mounted = node; } }) };
    const ctx = run(context({ document, requestAnimationFrame() {},
        localStorage: { getItem: () => null, setItem() {} }
    }), 'world-book.overlay.js');
    await ctx.EveWorldBook.rehydrate();
    root.dataset.view = 'world';
    tab.listeners.click[0]();
    await tick();
    assert.equal(root.dataset.view, 'notes');
    assert.equal(tab.getAttribute('aria-selected'), 'true');
});
