'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function makeEl(tag = 'div', dataset = {}) {
  const listeners = new Map(), classes = new Set(), attrs = {};
  const node = {
    tagName: tag.toUpperCase(), className: '', textContent: '', value: '', checked: false,
    disabled: false, hidden: false, dataset: { ...dataset }, style: {}, children: [],
    parentNode: null, files: [],
    classList: {
      add(c) { classes.add(c); }, remove(c) { classes.delete(c); }, contains(c) { return classes.has(c); },
      toggle(c, f) { if (f === undefined ? !classes.has(c) : f) classes.add(c); else classes.delete(c); },
    },
    setAttribute(k, v) { attrs[k] = String(v); }, getAttribute(k) { return attrs[k] ?? null; },
    appendChild(c) { c.parentNode = node; node.children.push(c); return c; },
    replaceChildren(...items) { node.children = []; items.forEach((c) => node.appendChild(c)); },
    addEventListener(t, fn) { if (!listeners.has(t)) listeners.set(t, []); listeners.get(t).push(fn); },
    async fire(t, ev = {}) {
      const e = { target: node, preventDefault() { e.defaultPrevented = true; }, stopPropagation() {}, ...ev };
      for (const fn of listeners.get(t) || []) await fn(e);
      return e;
    },
    focus() { node._focused = true; },
    click() { node._clicked = (node._clicked || 0) + 1; },
    matches(sel) {
      if (sel.startsWith('.')) return node.className.split(/\s+/).includes(sel.slice(1)) || classes.has(sel.slice(1));
      if (sel.startsWith('[') && sel.endsWith(']')) {
        const attr = sel.slice(1, -1);
        const camel = attr.replace(/^data-/, '').replace(/-([a-z])/g, (_, c) => c.toUpperCase());
        return attr in attrs || camel in node.dataset;
      }
      return false;
    },
    closest(sel) { let cur = node; while (cur) { if (cur.matches(sel)) return cur; cur = cur.parentNode; } return null; },
    querySelector(sel) { return node._bySel?.get(sel) || null; },
    querySelectorAll(sel) { return node._allSel?.get(sel) || []; },
    _bySel: new Map(), _allSel: new Map(),
  };
  return node;
}

async function setupWorkspace() {
  const code = fs.readFileSync(path.join(ROOT, 'js/modules/features/world-book/world-book.notes.workspace.js'), 'utf8');
  const storage = new Map();
  const winListeners = new Map();
  const copied = [];
  let confirmAnswer = true;
  let promptAnswer = 'chapter.md';
  let writeConflict = false;
  let serviceRunning = true;
  const clientCalls = [];

  const overlay = makeEl('div');
  overlay.classList.add('is-open');
  const shell = makeEl('div');
  const selectors = [
    '[data-eve-notes-status]', '[data-eve-notes-editor]', '[data-eve-notes-title]', '[data-eve-notes-meta]',
    '[data-eve-notes-root]', '[data-eve-notes-untrack]', '[data-eve-notes-list]', '[data-eve-notes-filter]',
    '[data-eve-notes-markdown]', '[data-eve-notes-path]', '[data-eve-notes-up]', '[data-eve-notes-favorite]',
    '[data-eve-notes-save]', '[data-eve-notes-track-path]', '[data-eve-notes-track]', '[data-eve-notes-font]',
    '[data-eve-notes-font-size]', '[data-eve-notes-font-size-label]', '[data-eve-notes-import-file]',
    '[data-world-book-notes]',
  ];
  for (const sel of selectors) overlay._bySel.set(sel, makeEl('input'));
  overlay._bySel.set('.notes-world-book-shell', shell);
  const modeBtns = ['scratchpad', 'files', 'spatial'].map((m) => makeEl('button', { eveNotesMode: m }));
  const createBtns = ['file', 'folder'].map((k) => makeEl('button', { eveNotesCreate: k }));
  const editorBtns = [makeEl('button'), makeEl('button')];
  overlay._allSel.set('[data-eve-notes-mode]', modeBtns);
  overlay._allSel.set('[data-eve-notes-create]', createBtns);
  overlay._allSel.set('.eve-notes-editor-actions button', editorBtns);

  const notesClient = {
    async refresh() { return { running: serviceRunning }; },
    async start() { serviceRunning = true; return { running: true }; },
    resetConnection() { clientCalls.push('reset'); },
    async workspace() {
      return {
        roots: [
          { id: 'r1', kind: 'folder', name: 'Notes', available: true },
          { id: 'spatial', kind: 'folder', name: 'Spatial', available: true },
        ],
      };
    },
    async list(rootId, relPath, md) {
      clientCalls.push(['list', rootId, relPath, md]);
      return {
        path: relPath,
        entries: [
          { path: 'sub', name: 'sub', kind: 'folder', rootId },
          { path: 'note.md', name: 'note.md', kind: 'file', extension: '.md', favorite: false, linkCount: 1, rootId },
        ],
      };
    },
    async read(rootId, relPath) {
      return {
        entry: { path: relPath, name: path.basename(relPath), extension: '.md', size: 12, revision: 'rev1', favorite: false, noteRef: `eve-note://${rootId}/${relPath}` },
        content: 'hello world',
      };
    },
    async write(rootId, relPath, content, rev) {
      clientCalls.push(['write', rootId, relPath, content, rev]);
      if (writeConflict) throw Object.assign(new Error('conflict'), { payload: { conflict: true } });
      return { entry: { path: relPath, name: path.basename(relPath), extension: '.md', revision: 'rev2', noteRef: `eve-note://${rootId}/${relPath}` }, message: 'Saved ok' };
    },
    async track(p) { clientCalls.push(['track', p]); return { root: { id: 'r1' }, message: 'Tracked' }; },
    async untrack(id) { clientCalls.push(['untrack', id]); return { ok: true }; },
    async create(r, p, name, kind) { clientCalls.push(['create', r, p, name, kind]); return { message: 'Created' }; },
    async favorite(r, p) { clientCalls.push(['fav', r, p]); return { favorite: true }; },
    async link(a, b) { clientCalls.push(['link', a, b]); return { links: [b] }; },
  };

  const windowObj = {
    EveWorldBook: {
      notesClient,
      notesBackup: {
        async exportSpatial() { return 'Exported backup'; },
        async importSpatial() { return { message: 'Imported backup' }; },
      },
    },
    showConfirm: async () => confirmAnswer,
    showPrompt: async () => promptAnswer,
    setTimeout: () => 1,
    clearTimeout: () => {},
    addEventListener(t, fn) { if (!winListeners.has(t)) winListeners.set(t, []); winListeners.get(t).push(fn); },
  };

  const ctx = {
    window: windowObj,
    document: { createElement: (t) => makeEl(t) },
    navigator: { clipboard: { writeText: async (txt) => copied.push(txt) } },
    localStorage: { getItem: (k) => (storage.has(k) ? storage.get(k) : null), setItem: (k, v) => storage.set(k, String(v)) },
    Array, Object, String, Number, Date, Error, Promise,
  };
  vm.runInNewContext(code, ctx, { filename: path.join(ROOT, 'js/modules/features/world-book/world-book.notes.workspace.js') });

  const ws = windowObj.EveWorldBook.notesWorkspace;
  await ws.activate(overlay);
  return { ws, windowObj, overlay, notesClient, modeBtns, createBtns, copied, winListeners, clientCalls,
    conflict(value) { writeConflict = value; } };
}

const turn = () => new Promise(resolve => setImmediate(resolve));
async function openFiles() {
  const app = await setupWorkspace();
  await app.overlay.fire('click', { target: app.modeBtns[1] });
  await turn();
  await app.ws.openEntry('note.md', 'file');
  return app;
}

test('a pending stop-tracking confirmation cannot remove a newly selected location', async () => {
  const { ws, windowObj, overlay, clientCalls } = await openFiles();
  let respond;
  windowObj.showConfirm = () => new Promise(resolve => { respond = resolve; });
  await overlay.fire('click', { target: makeEl('button', { eveNotesUntrack: '1' }) });
  await turn();
  await ws.openReference('spatial', 'second.md');
  respond(true);
  await turn();
  assert.deepEqual(clientCalls.filter(c => c[0] === 'untrack'), []);
  assert.equal(ws.context().opened.path, 'second.md');
});

test('a late name prompt cannot create a note in a different root', async () => {
  const { ws, windowObj, createBtns, clientCalls } = await openFiles();
  let respond;
  windowObj.showPrompt = () => new Promise(resolve => { respond = resolve; });
  await createBtns[0].fire('click');
  await ws.openReference('spatial', 'new.md');
  respond('old-folder.md');
  await turn();
  assert.deepEqual(clientCalls.filter(c => c[0] === 'create'), []);
  assert.equal(ws.context().opened.path, 'new.md');
  assert.equal(createBtns[0].disabled, false);
});

test('tracking respects discard cancellation and keeps edits made while the service responds', async () => {
  const { ws, windowObj, overlay, notesClient, clientCalls } = await openFiles();
  const editor = overlay._bySel.get('[data-eve-notes-editor]');
  const track = overlay._bySel.get('[data-eve-notes-track]');
  const input = overlay._bySel.get('[data-eve-notes-track-path]');
  input.value = 'folder';
  editor.value = 'draft before confirmation';
  windowObj.showConfirm = async () => false;
  await track.fire('click');
  await turn();
  assert.equal(clientCalls.filter(c => c[0] === 'track').length, 0);
  assert.equal(editor.value, 'draft before confirmation');
  windowObj.showConfirm = async () => true;
  let finish;
  notesClient.track = () => new Promise(resolve => { finish = resolve; });
  await track.fire('click');
  await turn();
  editor.value = 'keep these edits';
  finish({root: {id: 'r2'}});
  await turn();
  assert.equal(editor.value, 'keep these edits');
  assert.equal(ws.context().rootId, 'r1');
  assert.equal(ws.isDirty(), true);
  assert.equal(track.disabled, false);
});

test('a failed workspace refresh leaves the current draft available for recovery', async () => {
  const { ws, overlay, notesClient } = await openFiles();
  const editor = overlay._bySel.get('[data-eve-notes-editor]');
  editor.value = 'still editing';
  notesClient.workspace = async () => { throw Error('service offline'); };
  await overlay.fire('click', {target: makeEl('button', {eveNotesRefresh:'1'})});
  await turn();
  assert.equal(editor.value, 'still editing');
  assert.equal(ws.isDirty(), true);
  assert.match(overlay._bySel.get('[data-eve-notes-status]').textContent, /offline/);
});

test('world-book.notes.workspace: modes, track/untrack, create, open, conflict save, renameHold, links and backups', async () => {
  const { ws, overlay, modeBtns, createBtns, copied, winListeners, clientCalls, conflict } = await setupWorkspace();
  ws.focusActive();
  assert.equal(overlay._bySel.get('[data-world-book-notes]')._focused, true);

  // Switch to files mode via delegated mode button
  await overlay.fire('click', { target: modeBtns[1] });
  await new Promise((r) => setTimeout(r, 15));
  assert.equal(ws.context().mode, 'files');
  assert.equal(ws.context().rootId, 'r1');

  // Track quoted path (and empty path warning)
  await overlay._bySel.get('[data-eve-notes-track]').fire('click');
  overlay._bySel.get('[data-eve-notes-track-path]').value = '"C:\\notes\\vault"';
  await overlay._bySel.get('[data-eve-notes-track-path]').fire('keydown', { key: 'Enter' });
  await new Promise((r) => setTimeout(r, 15));
  assert.ok(clientCalls.some((c) => Array.isArray(c) && c[0] === 'track' && c[1] === 'C:\\notes\\vault'));

  // Create .md note enables markdown toggle
  await createBtns[0].fire('click');
  await new Promise((r) => setTimeout(r, 15));
  assert.equal(overlay._bySel.get('[data-eve-notes-markdown]').checked, true);

  // Open folder then open note file
  await ws.openEntry('sub', 'folder');
  await ws.openEntry('note.md', 'file');
  assert.equal(ws.context().opened.path, 'note.md');
  assert.equal(ws.isOpenedDiskCurrent(ws.context().opened), true);

  // Edit note -> dirty -> Ctrl+S save
  const editor = overlay._bySel.get('[data-eve-notes-editor]');
  editor.value = 'updated draft';
  await editor.fire('input');
  assert.equal(ws.isDirty(), true);
  // beforeunload warns when dirty
  const buEv = { preventDefault() { this.dp = true; }, returnValue: null };
  for (const fn of winListeners.get('beforeunload') || []) fn(buEv);
  assert.equal(buEv.dp, true);

  await overlay.fire('keydown', { ctrlKey: true, key: 's' });
  await new Promise((r) => setTimeout(r, 15));
  assert.equal(ws.isDirty(), false);

  // Save conflict prompts reload
  editor.value = 'conflicting edit';
  conflict(true);
  await overlay._bySel.get('[data-eve-notes-save]').fire('click');
  await new Promise((r) => setTimeout(r, 15));
  conflict(false);

  // Favorite, copy ref, link note, export/import backup, untrack
  for (const attr of ['eveNotesFavorite', 'eveNotesCopyRef', 'eveNotesLink', 'eveNotesExport', 'eveNotesImport']) {
    const btn = makeEl('button', { [attr]: '1' });
    await overlay.fire('click', { target: btn });
    await new Promise((r) => setTimeout(r, 10));
  }
  assert.equal(copied.length, 1);
  overlay._bySel.get('[data-eve-notes-import-file]').files = [{ name: 'b.json' }];
  await overlay._bySel.get('[data-eve-notes-import-file]').fire('change');
  await new Promise((r) => setTimeout(r, 10));

  // holdIncompleteRename with dirty draft locks save
  editor.value = 'unsaved during rename';
  const held = ws.holdIncompleteRename(ws.context().opened, { oldPath: 'note.md', newPath: 'renamed.md' });
  assert.equal(held.draftHeld, true);
  await overlay._bySel.get('[data-eve-notes-save]').fire('click');
  assert.match(overlay._bySel.get('[data-eve-notes-status]').textContent, /renamed\.md/);

  // openReference, resume, untrack, showEntries
  await ws.openReference('spatial', 'dir/a.md');
  assert.equal(ws.context().mode, 'spatial');
  ws.showEntries([], 'Empty view');
  await ws.resume();
  await overlay.fire('click', { target: modeBtns[1] });
  await new Promise((r) => setTimeout(r, 10));
  const untrackBtn = makeEl('button', { eveNotesUntrack: '1' });
  await overlay.fire('click', { target: untrackBtn });
  await new Promise((r) => setTimeout(r, 15));
  assert.ok(clientCalls.some((c) => Array.isArray(c) && c[0] === 'untrack'));
});

test('world-book.narration.bridge: settings, queueing, local & remote playback, message protocol', async () => {
  const code = fs.readFileSync(path.join(ROOT, 'js/modules/features/world-book/world-book.narration.bridge.js'), 'utf8');
  const storage = new Map();
  const winListeners = new Map();
  const dispatched = [];
  const postedToFrame = [];
  const runtimeCalls = [];
  const companionCalls = [];
  const nativeCalls = [];
  let nativeOk = true;

  const frameWin = { postMessage(msg, targetOrigin) { postedToFrame.push({ msg, targetOrigin }); } };
  class FakeCustomEvent { constructor(type, init = {}) { this.type = type; this.detail = init.detail; } }

  const windowObj = {
    addEventListener(t, fn) { if (!winListeners.has(t)) winListeners.set(t, []); winListeners.get(t).push(fn); },
    dispatchEvent(ev) {
      dispatched.push(ev);
      for (const fn of winListeners.get(ev.type) || []) fn(ev);
    },
    EveWorldBook: { open: () => runtimeCalls.push('open-wb'), getDetachedWindow: () => null },
    EveWorldBookNarrationRuntime: {
      configure: (s) => runtimeCalls.push(['configure', s.engine]),
      ownsSource: () => true,
      load: (src) => runtimeCalls.push(['load', src.id]),
      play: () => runtimeCalls.push('play'),
      command: (a, d) => runtimeCalls.push(['cmd', a, d]),
    },
    EveWorldBookNarrationCompanion: {
      update: (st) => companionCalls.push(['update', st?.status]),
      open: (st) => { companionCalls.push(['open', st?.status]); return true; },
    },
    EveAudioflixNative: {
      playVoice: async (audio, opts) => { nativeCalls.push(['playVoice', opts.voiceId]); return nativeOk; },
      clearVoices: async (id) => { nativeCalls.push(['clearVoices', id]); },
    },
  };

  const ctx = {
    window: windowObj,
    document: { querySelector: (sel) => (sel === '[data-world-book-frame]' ? { contentWindow: frameWin } : null) },
    localStorage: { getItem: (k) => (storage.has(k) ? storage.get(k) : null), setItem: (k, v) => storage.set(k, String(v)) },
    CustomEvent: FakeCustomEvent,
    WeakSet, Set, Object, String, Number, Math, JSON,
  };
  vm.runInNewContext(code, ctx, { filename: path.join(ROOT, 'js/modules/features/world-book/world-book.narration.bridge.js') });

  const bridge = windowObj.EveWorldBookNarrationBridge;
  const saved = bridge.saveSettings({ engine: 'gemini', browserVoice: 'VoiceA', rate: 5, cacheMb: 9999 });
  assert.equal(saved.engine, 'gemini');
  assert.equal(saved.rate, 2);
  assert.equal(saved.cacheMb, 1024);
  assert.ok(dispatched.some((e) => e.type === 'eve:browser-tts-voice'));

  // Queue command before target ready + openReader
  bridge.openReader();
  assert.equal(bridge.readSource({ text: '   ' }), false);
  assert.equal(bridge.readSource({ id: 'doc1', title: 'Doc', text: 'Hello narration' }, { autoplay: true }), true);
  assert.equal(bridge.broadcastCommand('pause'), 0);

  // Local mode readSource + local command dispatch
  assert.equal(bridge.readSource({ id: 'loc1', text: 'Local text' }, { local: true, autoplay: true }), true);
  assert.equal(bridge.broadcastCommand('pause'), 1);
  assert.ok(runtimeCalls.some((c) => Array.isArray(c) && c[0] === 'cmd' && c[1] === 'pause'));

  // PostMessage ready flushes queued commands + pendingReaderOpen
  const sendMsg = (data, origin = 'http://127.0.0.1:8766', source = frameWin) => {
    for (const fn of winListeners.get('message') || []) fn({ data, origin, source });
  };
  sendMsg({ type: 'eve-world-book-narration-ready' }, 'https://evil.invalid'); // ignored
  sendMsg({ type: 'eve-world-book-narration-ready' });
  assert.ok(postedToFrame.some((p) => p.msg.type === 'eve-world-book-narration-command' && p.msg.action === 'open-reader'));

  // Message handlers: settings-change, play (ok + fail), stop, state, detach, cache-stats
  sendMsg({ type: 'eve-world-book-narration-settings-change', settings: { pitch: 1.5 } });
  assert.equal(bridge.settings().pitch, 1.5);
  sendMsg({ type: 'eve-world-book-narration-play', requestId: 'req1', audio: 'pcm', sessionId: 's1' });
  await new Promise((r) => setImmediate(r));
  nativeOk = false;
  sendMsg({ type: 'eve-world-book-narration-play', requestId: 'req2', audio: 'pcm' });
  await new Promise((r) => setImmediate(r));
  sendMsg({ type: 'eve-world-book-narration-stop' });
  sendMsg({ type: 'eve-world-book-narration-state', detail: { status: 'playing', source: { id: 'doc1' } } });
  assert.equal(bridge.getState().status, 'playing');
  sendMsg({ type: 'eve-world-book-narration-detach' });
  sendMsg({ type: 'eve-world-book-narration-cache-stats', stats: { bytes: 42 } });

  // Local state & frame-loading events
  windowObj.dispatchEvent(new FakeCustomEvent('eve:world-book-narration-local-state', { detail: { status: 'paused' } }));
  assert.equal(bridge.getState().status, 'paused');
  windowObj.dispatchEvent(new FakeCustomEvent('eve:world-book-frame-loading', { detail: { target: frameWin } }));
  assert.ok(nativeCalls.some((c) => c[0] === 'clearVoices'));
});
