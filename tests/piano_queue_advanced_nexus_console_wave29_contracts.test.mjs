import test from 'node:test';
import assert from 'node:assert/strict';
import EventEmitter from 'node:events';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, '..');

function makePlannerNode(tag = 'div', attrs = {}) {
  const listeners = new Map();
  const classes = new Set();
  const attrMap = { ...attrs };
  const node = {
    tagName: tag.toUpperCase(),
    id: attrs.id || '',
    className: '',
    textContent: '',
    value: '',
    type: 'text',
    disabled: false,
    checked: false,
    dataset: { ...(attrs.dataset || {}) },
    children: [],
    options: [],
    classList: {
      add(c) { classes.add(c); },
      remove(c) { classes.delete(c); },
      toggle(c, f) { if (f === undefined ? !classes.has(c) : f) classes.add(c); else classes.delete(c); },
      contains(c) { return classes.has(c); },
    },
    setAttribute(k, v) { attrMap[k] = String(v); },
    getAttribute(k) { return attrMap[k] ?? null; },
    append(...items) {
      for (const item of items) {
        if (item && typeof item === 'object') {
          this.children.push(item);
          if (this.tagName === 'SELECT' && item.tagName === 'OPTION') this.options.push(item);
        }
      }
    },
    replaceChildren(...items) {
      this.children = [];
      this.options = [];
      this.append(...items);
    },
    addEventListener(t, fn) { if (!listeners.has(t)) listeners.set(t, []); listeners.get(t).push(fn); },
    async fire(t, ev = {}) {
      const e = { target: node, preventDefault() {}, stopPropagation() {}, ...ev };
      for (const fn of listeners.get(t) || []) await fn(e);
    },
    querySelector(sel) { return node._bySel?.get(sel) || null; },
    querySelectorAll(sel) { return node._allSel?.get(sel) || []; },
    _bySel: new Map(),
    _allSel: new Map(),
  };
  return node;
}

test('player_queue_advanced: planner install, pills, filters, favorite rollback, queue actions and editor save', async () => {
  const prev = {
    window: globalThis.window,
    document: globalThis.document,
    localStorage: globalThis.localStorage,
    Option: globalThis.Option,
    fetch: globalThis.fetch,
  };

  const storage = new Map();
  const winListeners = new Map();
  const head = makePlannerNode('head');
  const workspace = makePlannerNode('div');
  const statusText = makePlannerNode('span', { id: 'statusText' });
  const statusChip = makePlannerNode('span', { id: 'statusChip' });
  let sectionRef = null;

  const songsDb = [
    {
      id: 's1', title: 'Moonlight', artist: 'Beethoven', kind: 'sheet', duration_ms: 180000,
      identifiers: { author: 'Beethoven', genre: ['Classical'], tags: ['calm'], personal_rating: 5, custom: { favorite: 'true', piano_folders_v1: ['practice'], piano_groups_v1: ['night'], override_speed: '1.1', era: '1800s' } },
      automatic_identifiers: { source: 'local', source_host: 'local', kind: 'sheet', duration_ms: 180000, event_count: 120, note_count: 100, event_density_per_minute: 40, conversion_rating: 4.5 },
    },
    {
      id: 's2', title: 'Cyber Pulse', artist: 'Synth', kind: 'recording', duration_ms: 90000,
      identifiers: { author: 'Synth', genre: ['Electronic'], tags: ['fast'], personal_rating: 4, custom: { favorite: 'false' } },
      automatic_identifiers: { source: 'yt', source_host: 'youtube.com', kind: 'recording', duration_ms: 90000, event_count: 60, note_count: 55, event_density_per_minute: 40, conversion_rating: 4.0 },
    },
  ];

  let failNextIdentifierSave = false;
  let queueItems = ['s1'];
  let queueActive = false;
  const queueCalls = [];

  const queueApi = {
    getState: () => ({ active: queueActive, items: queueItems.map((id, i) => ({ id, position: i + 1 })) }),
    hasSong: (id) => queueItems.includes(String(id)),
    getSongPosition: (id) => queueItems.indexOf(String(id)),
    getSongEntries: (id) => queueItems
      .map((item, idx) => (item === String(id) ? { position: idx + 1, status: idx === 0 && queueActive ? 'current' : 'queued' } : null))
      .filter(Boolean),
    addSongs: async (songs, opts) => {
      queueCalls.push(['add', songs.map((s) => s.id), opts]);
      if (opts?.replace) queueItems = [];
      for (const s of songs) queueItems.push(String(s.id));
      if (opts?.play) queueActive = true;
      return songs.length;
    },
    removeSongs: (ids) => {
      queueCalls.push(['remove', ids]);
      const before = queueItems.length;
      queueItems = queueItems.filter((x) => !ids.includes(x));
      return before - queueItems.length;
    },
    removeAllSongs: (ids) => {
      queueCalls.push(['removeAll', ids]);
      const before = queueItems.length;
      queueItems = queueItems.filter((x) => !ids.includes(x));
      return before - queueItems.length;
    },
    shuffleSelected: (ids) => { queueCalls.push(['shuffle', ids]); return ids.length; },
    playSongNow: (id) => { queueCalls.push(['playNow', id]); queueActive = true; },
    stopQueue: () => { queueCalls.push(['stop']); queueActive = false; },
    moveSong: (id, delta) => { queueCalls.push(['move', id, delta]); },
  };

  function wireSection(sec) {
    const selectors = [
      '[data-p-search]', '[data-p-genre]', '[data-p-author]', '[data-p-host]', '[data-p-kind]', '[data-p-tags]',
      '[data-p-min-rating]', '[data-p-min-conversion]', '[data-p-min-duration]', '[data-p-max-duration]',
      '[data-p-min-events]', '[data-p-max-events]', '[data-p-sort]', '[data-p-list]', '[data-planner-count]',
      '[data-p-selection]', '[data-p-editor-title]', '[data-p-author-edit]', '[data-p-genre-edit]',
      '[data-p-tags-edit]', '[data-p-folders-edit]', '[data-p-groups-edit]', '[data-p-rating-edit]',
      '[data-p-custom-edit]', '[data-p-auto-chips]', '[data-p-save-meta]', '[data-p-ov-speed]',
      '[data-p-ov-interval]', '[data-p-ov-hold]', '[data-p-ov-gate]', '[data-p-queue-status]',
      '[data-p-q-play]', '[data-p-q-toggle]', '[data-p-q-up]', '[data-p-q-down]',
      '[data-p-go-queue]', '[data-p-play]', '[data-p-select-all]', '[data-p-clear-selection]',
      '[data-p-add]', '[data-p-remove]', '[data-p-remove-all]', '[data-p-replace]', '[data-p-shuffle]',
    ];
    for (const sel of selectors) {
      const isSelect = ['[data-p-genre]', '[data-p-author]', '[data-p-host]', '[data-p-kind]', '[data-p-sort]', '[data-p-rating-edit]'].includes(sel);
      sec._bySel.set(sel, makePlannerNode(isSelect ? 'select' : 'input'));
    }
    sec._bySel.get('[data-p-sort]').value = 'updated';
    const pills = ['all', 'favorites', 'sheets', 'recordings', 'queued'].map((p) => makePlannerNode('button', { dataset: { pill: p } }));
    sec._allSel.set('[data-pill]', pills);
  }

  globalThis.Option = function Option(text = '', value = text) {
    return Object.assign(makePlannerNode('option'), { text, value });
  };
  globalThis.localStorage = {
    getItem: (k) => (storage.has(k) ? storage.get(k) : null),
    setItem: (k, v) => storage.set(k, String(v)),
  };
  globalThis.window = {
    PianoPlayerQueue: queueApi,
    addEventListener(t, fn) { if (!winListeners.has(t)) winListeners.set(t, []); winListeners.get(t).push(fn); },
  };
  globalThis.document = {
    readyState: 'complete',
    head,
    getElementById(id) {
      if (id === 'statusText') return statusText;
      if (id === 'statusChip') return statusChip;
      return null;
    },
    querySelector(sel) { return sel === '.sheet-workspace' ? workspace : null; },
    createElement(tag) {
      const n = makePlannerNode(tag);
      if (tag === 'details') {
        sectionRef = n;
        wireSection(n);
      }
      return n;
    },
    createTextNode(txt) { return { nodeType: 3, textContent: txt }; },
  };
  globalThis.fetch = async (url, init = {}) => {
    const mk = (ok, status, body) => ({
      ok,
      status,
      headers: { get: () => 'application/json' },
      json: async () => body,
      text: async () => JSON.stringify(body),
    });
    if (String(url).includes('/identifiers')) {
      if (failNextIdentifierSave) return mk(false, 500, { error: 'save rejected' });
      const payload = JSON.parse(init.body || '{}');
      const idx = songsDb.findIndex((s) => s.id === payload.id);
      if (idx >= 0) songsDb[idx] = { ...songsDb[idx], identifiers: payload.identifiers };
      return mk(true, 200, { song: songsDb[idx] || null });
    }
    return mk(true, 200, { songs: songsDb });
  };

  try {
    await import('../tools/Piano-Auto-Player/web/player_queue_advanced.js');
    await new Promise((r) => setTimeout(r, 30));
    assert.ok(sectionRef);
    const list = sectionRef._bySel.get('[data-p-list]');
    assert.equal(list.children.length, 2);
    assert.equal(sectionRef._bySel.get('[data-planner-count]').textContent, '2 matches');

    // Click pills (favorites -> queued -> go back -> all)
    const pills = sectionRef._allSel.get('[data-pill]');
    await pills[1].fire('click'); // favorites
    assert.equal(list.children.length, 1);
    await sectionRef._bySel.get('[data-p-go-queue]').fire('click');
    assert.equal(sectionRef._bySel.get('[data-p-go-queue]').textContent, 'Go back');
    await sectionRef._bySel.get('[data-p-go-queue]').fire('click');
    await pills[0].fire('click'); // all
    assert.equal(list.children.length, 2);

    // Filter input
    sectionRef._bySel.get('[data-p-search]').value = 'Moon';
    await sectionRef._bySel.get('[data-p-search]').fire('input');
    assert.equal(list.children.length, 1);
    sectionRef._bySel.get('[data-p-search]').value = '';
    await sectionRef._bySel.get('[data-p-search]').fire('input');

    // Favorite toggle success + error rollback
    const firstRow = list.children[0];
    const favBtn = firstRow.children[1];
    await favBtn.fire('click');
    await new Promise((r) => setTimeout(r, 15));
    assert.equal(songsDb[0].identifiers.custom.favorite, 'false');

    failNextIdentifierSave = true;
    await list.children[0].children[1].fire('click');
    await new Promise((r) => setTimeout(r, 15));
    assert.equal(songsDb[0].identifiers.custom.favorite, 'false');
    assert.equal(statusChip.dataset.state, 'error');
    failNextIdentifierSave = false;

    // Select all, add/replace/play/stop/shuffle/remove/removeAll
    await sectionRef._bySel.get('[data-p-select-all]').fire('click');
    assert.equal(sectionRef._bySel.get('[data-p-selection]').textContent, '2 selected');
    await sectionRef._bySel.get('[data-p-add]').fire('click');
    await new Promise((r) => setTimeout(r, 15));
    await sectionRef._bySel.get('[data-p-select-all]').fire('click');
    await sectionRef._bySel.get('[data-p-shuffle]').fire('click');
    await sectionRef._bySel.get('[data-p-play]').fire('click'); // starts playback
    await new Promise((r) => setTimeout(r, 15));
    assert.equal(queueActive, true);
    await sectionRef._bySel.get('[data-p-play]').fire('click'); // stops playback
    assert.equal(queueActive, false);
    await sectionRef._bySel.get('[data-p-select-all]').fire('click');
    await sectionRef._bySel.get('[data-p-remove]').fire('click');
    await sectionRef._bySel.get('[data-p-select-all]').fire('click');
    await sectionRef._bySel.get('[data-p-replace]').fire('click');
    await new Promise((r) => setTimeout(r, 15));
    await sectionRef._bySel.get('[data-p-select-all]').fire('click');
    await sectionRef._bySel.get('[data-p-remove-all]').fire('click');
    await sectionRef._bySel.get('[data-p-clear-selection]').fire('click');

    // Open editor via row's Edit button, update fields, save & use editor queue buttons
    const editBtn = list.children[0].children[3].children[2];
    await editBtn.fire('click');
    sectionRef._bySel.get('[data-p-author-edit]').value = 'L. Beethoven';
    sectionRef._bySel.get('[data-p-custom-edit]').value = 'mood=dramatic';
    sectionRef._bySel.get('[data-p-ov-speed]').value = '1.25';
    await sectionRef._bySel.get('[data-p-save-meta]').fire('click');
    await new Promise((r) => setTimeout(r, 15));
    assert.equal(songsDb[0].identifiers.author, 'L. Beethoven');
    assert.equal(songsDb[0].identifiers.custom.mood, 'dramatic');

    await sectionRef._bySel.get('[data-p-q-toggle]').fire('click');
    await sectionRef._bySel.get('[data-p-q-play]').fire('click');
    await sectionRef._bySel.get('[data-p-q-up]').fire('click');
    await sectionRef._bySel.get('[data-p-q-down]').fire('click');

    for (const fn of winListeners.get('piano:queue-updated') || []) fn();
    for (const fn of winListeners.get('piano:unified-refresh-requested') || []) fn();
    await new Promise((r) => setTimeout(r, 15));
    assert.ok(queueCalls.length >= 6);
  } finally {
    globalThis.window = prev.window;
    globalThis.document = prev.document;
    globalThis.localStorage = prev.localStorage;
    globalThis.Option = prev.Option;
    globalThis.fetch = prev.fetch;
  }
});

test('nexus local-agent-console: websocket handshake, streaming partials/finals, activity and readline commands', () => {
  const code = fs.readFileSync(path.join(ROOT, 'tools/Nexus-Browser/scripts/local-agent-console.js'), 'utf8');
  const sent = [];
  const logs = [];
  const errs = [];
  const writes = [];
  let wsInstance = null;
  let rlInstance = null;

  class FakeWebSocket extends EventEmitter {
    constructor(url) {
      super();
      this.url = url;
      this.readyState = 1;
      wsInstance = this;
    }
    send(raw) { sent.push(JSON.parse(raw)); }
    close() { this.readyState = 3; this.emit('close'); }
  }
  FakeWebSocket.OPEN = 1;

  const fakeReadline = {
    createInterface() {
      const rl = new EventEmitter();
      rl.promptCalls = 0;
      rl.setPrompt = (p) => { rl.promptStr = p; };
      rl.prompt = () => { rl.promptCalls += 1; };
      rl.close = () => { rl.closed = true; rl.emit('close'); };
      rlInstance = rl;
      return rl;
    },
  };

  const ctx = {
    require(id) {
      if (id === 'node:readline') return fakeReadline;
      if (id === 'ws') return { WebSocket: FakeWebSocket };
      if (id === '../runtime-config') return { urls: () => ({ websocket: 'ws://127.0.0.1:8787/ws' }) };
      throw new Error(`unexpected require: ${id}`);
    },
    process: {
      env: {},
      argv: ['node', 'local-agent-console.js'],
      stdin: {},
      stdout: { write: (s) => writes.push(String(s)) },
    },
    console: {
      log: (...a) => logs.push(a.join(' ')),
      error: (...a) => errs.push(a.join(' ')),
    },
    Map, Date, Math, JSON, Array, String,
  };
  vm.runInNewContext(code, ctx, { filename: 'tools/Nexus-Browser/scripts/local-agent-console.js' });

  assert.ok(wsInstance);
  wsInstance.emit('open');
  assert.deepEqual(sent.at(-1), { type: 'hello', role: 'ui', clientKind: 'console' });

  // Missing target error, then valid target selection
  wsInstance.emit('message', JSON.stringify({ type: 'local_targets_update', targets: [] }));
  assert.ok(errs.some((e) => e.includes('No Antigravity Local-Origin target')));
  wsInstance.emit('message', JSON.stringify({
    type: 'local_targets_update',
    targets: [{ id: 't1', providerId: 'local-antigravity-cli', title: 'Astro CLI' }],
  }));
  assert.deepEqual(sent.at(-1), { type: 'select_local_target', targetId: 't1' });

  wsInstance.emit('message', JSON.stringify({
    type: 'local_target_selected',
    target: { id: 't1', title: 'Astro CLI' },
    status: { running: true, pid: 123, busy: true, queued: 1, conversationId: 'conv-1' },
  }));
  assert.ok(rlInstance);
  assert.ok(logs.some((l) => l.includes('running · pid=123 · busy · queued=1 · conversation=conv-1')));

  // Status, prompt echo, streaming partial + final + standalone final + activity + error + bad JSON
  wsInstance.emit('message', JSON.stringify({ type: 'local_target_status', targetId: 't1', status: { running: false } }));
  wsInstance.emit('message', JSON.stringify({ type: 'local_prompt_echo', text: 'echoed' }));
  wsInstance.emit('message', JSON.stringify({ type: 'prompt_accepted' }));
  wsInstance.emit('message', JSON.stringify({ type: 'response_partial', requestId: 'r1', providerName: 'Astro', text: 'Hel' }));
  wsInstance.emit('message', JSON.stringify({ type: 'response_partial', requestId: 'r1', providerName: 'Astro', text: 'Hello' }));
  wsInstance.emit('message', JSON.stringify({ type: 'response_final', requestId: 'r1', providerName: 'Astro', text: 'Hello world', conversationId: 'c1' }));
  assert.ok(writes.join('').includes('Astro> Hello world'));
  wsInstance.emit('message', JSON.stringify({ type: 'response_final', requestId: 'r2', text: 'Direct reply' }));
  wsInstance.emit('message', JSON.stringify({
    type: 'activity_update',
    requestId: 'r1',
    activity: { events: [{ label: 'Tool', text: 'running' }] },
  }));
  wsInstance.emit('message', JSON.stringify({ type: 'error', code: 'BUSY', message: 'busy now' }));
  wsInstance.emit('message', '{bad-json');
  assert.ok(errs.some((e) => e.includes('Invalid bridge message')));

  // Readline commands: empty, /status, prompt, /quit + ws error
  rlInstance.emit('line', '   ');
  rlInstance.emit('line', '/status');
  assert.equal(sent.at(-1).type, 'request_local_status');
  rlInstance.emit('line', 'Hello agent');
  assert.equal(sent.at(-1).type, 'send_prompt');
  assert.equal(sent.at(-1).text, 'Hello agent');
  wsInstance.emit('error', new Error('refused'));
  rlInstance.emit('line', '/quit');
  assert.equal(rlInstance.closed, true);
});
