import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

function makeNode(tag = 'div', attrs = {}) {
  const classes = new Set();
  const attrMap = new Map(Object.entries(attrs));
  const listeners = new Map();
  const node = {
    tagName: tag.toUpperCase(),
    id: attrs.id || '',
    className: '',
    textContent: '',
    innerHTML: '',
    hidden: false,
    disabled: false,
    title: '',
    type: '',
    offsetLeft: 10,
    offsetTop: 20,
    offsetWidth: 200,
    offsetHeight: 320,
    dataset: {},
    style: {},
    children: [],
    classList: {
      add: (c) => classes.add(c),
      remove: (c) => classes.delete(c),
      has: (c) => classes.has(c),
      toggle: (c, v) => { if (v === undefined) (classes.has(c) ? classes.delete(c) : classes.add(c)); else if (v) classes.add(c); else classes.delete(c); },
    },
    setAttribute: (k, v) => attrMap.set(k, String(v)),
    getAttribute: (k) => attrMap.get(k) ?? null,
    append: (...items) => node.children.push(...items),
    appendChild: (item) => { node.children.push(item); return item; },
    addEventListener: (ev, fn) => { if (!listeners.has(ev)) listeners.set(ev, []); listeners.get(ev).push(fn); },
    removeEventListener: (ev, fn) => { if (listeners.has(ev)) listeners.set(ev, listeners.get(ev).filter((f) => f !== fn)); },
    emit: (ev, payload = {}) => { const e = { preventDefault() {}, ...payload }; for (const fn of listeners.get(ev) || []) fn(e); },
    getBoundingClientRect: () => ({ left: 0, top: 0, width: 240, height: 440 }),
    querySelectorAll: (sel) => {
      if (sel === ':scope > section.panel') return node.children.filter((c) => c.tagName === 'SECTION');
      if (sel === '.phone-dot') return node.children.flatMap((c) => (c.className === 'phone-dot' ? [c] : c.children || []));
      return [];
    },
  };
  return node;
}

test('World Portal control-groups organizes panels, normalizes defaults, toggles collapse, and destroys cleanly', async (t) => {
  const prevWin = globalThis.window;
  const prevDoc = globalThis.document;
  const prevEv = globalThis.CustomEvent;
  const events = [];
  const container = makeNode('div', { id: 'controlSections' });
  for (const key of ['world-library', 'landmassPanel', 'heightmapForgePanel', 'planet-style', 'projection', 'customExtra']) {
    const sec = makeNode('section');
    sec.dataset.sectionKey = key;
    container.appendChild(sec);
  }
  globalThis.CustomEvent = class CustomEvent { constructor(type, init = {}) { this.type = type; this.detail = init.detail; } };
  globalThis.window = {
    dispatchEvent: (ev) => events.push(ev),
    setTimeout: (fn) => { fn(); return 1; },
    requestAnimationFrame: (fn) => fn(),
  };
  globalThis.document = {
    getElementById: (id) => (id === 'controlSections' ? container : null),
    createElement: (tag) => makeNode(tag),
  };
  t.after(() => { globalThis.window = prevWin; globalThis.document = prevDoc; globalThis.CustomEvent = prevEv; });

  const mod = await import('../tools/World-Book/tools/World-Portal/assets/js/ui/control-groups.js');
  const plan = mod.planControlGroups(['world-library', 'customExtra']);
  assert.equal(plan.groups.length, 1);
  assert.deepEqual(plan.unclaimed, ['customExtra']);
  assert.deepEqual(mod.normalizeCollapsedGroups(['group-world', 'invalid', 'group-world']), ['group-world']);

  const state = { groupsSeeded: false, collapsedGroups: [] };
  const sync = mod.createControlGroups(state);
  assert.equal(state.groupsSeeded, true);
  assert.deepEqual(state.collapsedGroups, ['group-appearance', 'group-view']);

  const worldGroup = container.children.find((c) => c.dataset.groupKey === 'group-world');
  const toggleBtn = worldGroup.children[0].children[2];
  toggleBtn.emit('click');
  assert.ok(state.collapsedGroups.includes('group-world'));
  toggleBtn.emit('click');
  assert.ok(!state.collapsedGroups.includes('group-world'));
  assert.ok(events.some((ev) => ev.type === 'world-portal-state-change'));
  sync.destroy();
});

test('Matrix Workshop bouncy dots runtime drives fullscreen animation, phone dots, touch, and drag clamping', () => {
  const winListeners = new Map();
  let arcs = 0, clears = 0;
  const ctx2d = {
    clearRect: () => { clears += 1; },
    beginPath() {},
    arc: () => { arcs += 1; },
    fill() {},
    fillStyle: '', shadowBlur: 0, shadowColor: '',
  };
  const dotsContainer = makeNode('div', { id: 'dots-container' });
  const bouncyScreen = makeNode('div', { id: 'bouncy-screen' });
  bouncyScreen.appendChild(dotsContainer);
  const bouncyPhoneWidget = makeNode('div', { id: 'bouncyPhoneWidget' });
  const bouncyDotsCanvas = makeNode('canvas', { id: 'bouncyDotsCanvas' });
  bouncyDotsCanvas.getContext = () => ctx2d;
  const phoneDragBar = makeNode('div', { id: 'phoneDragBar' });
  const bouncyDotsOptions = makeNode('div', { id: 'bouncyDotsOptions' });
  const byId = { bouncyDotsCanvas, bouncyPhoneWidget, bouncyScreen, 'bouncy-screen': bouncyScreen, 'dots-container': dotsContainer, phoneDragBar, bouncyDotsOptions };

  const sandbox = {
    window: {
      innerWidth: 800, innerHeight: 600,
      addEventListener: (ev, fn) => { if (!winListeners.has(ev)) winListeners.set(ev, []); winListeners.get(ev).push(fn); },
    },
    document: { getElementById: (id) => byId[id] || null, createElement: (t) => makeNode(t) },
    sizeCanvas() {},
    viewWidth: 160, viewHeight: 160, color: '#00ff88',
    Math, parseFloat, Array, Object, String, Number,
  };
  const full = path.join(ROOT, 'tools/workshop/matrix-workshop.runtime.bouncy.js');
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(full, 'utf8'), sandbox, { filename: full });

  sandbox.toggleBouncyDots(true);
  assert.equal(bouncyDotsCanvas.style.display, 'block');
  for (const fn of winListeners.get('mousemove') || []) fn({ clientX: 60, clientY: 60, preventDefault() {} });
  sandbox.animateBouncyDots();
  assert.ok(clears >= 1 && arcs > 0);

  sandbox.switchBouncyDotsMode('phone');
  assert.equal(bouncyPhoneWidget.style.display, 'block');
  assert.equal(dotsContainer.children.length, 22 * 12);

  bouncyScreen.emit('pointerdown', { clientX: 50, clientY: 50 });
  bouncyScreen.emit('pointermove', { clientX: 60, clientY: 60 });
  assert.ok(dotsContainer.children.some((d) => d.style.transform && d.style.transform !== 'none'));
  bouncyScreen.emit('pointerup');
  assert.ok(dotsContainer.children.every((d) => d.style.transform === 'none'));
  bouncyScreen.emit('touchstart');
  bouncyScreen.emit('touchmove', { touches: [{ clientX: 55, clientY: 55 }] });
  bouncyScreen.emit('touchend');

  phoneDragBar.emit('mousedown', { clientX: 100, clientY: 100 });
  for (const fn of winListeners.get('mousemove') || []) fn({ clientX: 9999, clientY: -50, preventDefault() {} });
  assert.equal(bouncyPhoneWidget.style.left, '600px');
  assert.equal(bouncyPhoneWidget.style.top, '0px');
  for (const fn of winListeners.get('mouseup') || []) fn({});
  assert.equal(bouncyPhoneWidget.style.zIndex, 1000);

  sandbox.toggleBouncyDots(false);
  assert.equal(bouncyPhoneWidget.style.display, 'none');
});

test('Matrix Workshop datapack phone renderer renders home, cover groups/lists, slideshow, and audioflix links', () => {
  const win = {
    EveMatrixDatapackPhoneMatrixRenderer: {
      render: (state) => (state.route.name === 'matrix-tabs' ? { title: 'Matrix Tabs', html: '<p>tabs</p>', count: 2 } : null),
      getCurrentItemCount: () => 2,
    },
  };
  const sandbox = { window: win, Set, Map, Array, String, Number, Math, Object, encodeURIComponent };
  const full = path.join(ROOT, 'tools/workshop/matrix-datapack-phone.render.js');
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(full, 'utf8'), sandbox, { filename: full });
  const renderer = win.EveMatrixDatapackPhoneRenderer;

  const slots = new Map();
  for (const k of ['[data-phone-title]', '[data-phone-subtitle]', '[data-phone-connection]', '[data-phone-content]', '[data-phone-back]', '[data-phone-page]', '[data-phone-prev]', '[data-phone-next]']) {
    slots.set(k, { textContent: '', innerHTML: '', disabled: false });
  }
  const classes = new Set();
  const widget = {
    querySelector: (sel) => slots.get(sel),
    classList: { toggle: (c, v) => { if (v) classes.add(c); else classes.delete(c); } },
  };
  const snapshot = {
    connected: true,
    scopeLabel: 'MAIN',
    workspaces: [{ id: 'w1', name: 'Main Tab' }],
    cards: [{ id: 'c1' }],
    bookmarks: [
      { id: 'b1', sourceId: 'b1', title: 'Alpha Story', workspaceId: 'w1', category: 'Manga', folderId: 'f1', folderName: 'Favs', status: 'Reading', tags: ['sci-fi'], coverUrl: 'https://img/1.jpg', hasAdditionalCovers: true },
      { id: 'b2', sourceId: 'b2', title: 'Beta Tale', workspaceId: 'w1', category: 'Novels', folderId: '', folderName: '', status: '', tags: ['fantasy'], coverUrl: 'https://img/2.jpg', hasAdditionalCovers: false },
    ],
    audioflix: { count: 2, items: [{ id: 'a1', title: 'Track 1', artist: 'Band', type: 'music', localized: true }, { id: 'a2', title: 'Chime', artist: '', type: 'sound' }] },
  };
  const baseState = { snapshot, page: 0, query: '', history: ['home'], audioStatus: { id: 'a1', message: 'Playing' }, slideItems: snapshot.bookmarks, slideIndex: 0, slidePlaying: true, slideShuffle: true, slideSpeed: 2500, slideOpacity: 80 };

  for (const route of [
    { name: 'home' },
    { name: 'matrix-tabs' },
    { name: 'cover-scopes' },
    ...['workspace', 'card', 'folder', 'letter', 'status', 'tag'].map((type) => ({ name: 'cover-groups', type })),
    { name: 'cover-list', type: 'all', key: '' },
    { name: 'cover-list', type: 'additional', key: '' },
    { name: 'cover-list', type: 'workspace', key: 'w1' },
    { name: 'cover-list', type: 'card', key: 'w1::Manga' },
    { name: 'cover-list', type: 'folder', key: 'w1::Manga::f1' },
    { name: 'cover-list', type: 'letter', key: 'A' },
    { name: 'cover-list', type: 'status', key: 'Untracked' },
    { name: 'cover-list', type: 'tag', key: 'sci-fi' },
    { name: 'slideshow' },
    { name: 'audioflix-links' },
  ]) {
    renderer.render({ ...baseState, route }, widget);
    assert.ok(slots.get('[data-phone-content]').innerHTML.length > 0);
  }
  assert.equal(slots.get('[data-phone-connection]').textContent, 'EVE LINK');
  renderer.render({ ...baseState, route: { name: 'slideshow' }, slideItems: [] }, widget);
  assert.match(slots.get('[data-phone-content]').innerHTML, /No covers/);
});

test('World Book narration store handles host messaging, settings persistence, IndexedDB cache, and pruning', async () => {
  const ls = new Map();
  const dbRows = new Map();
  const winListeners = {};
  const hostPosted = [];
  const parentWin = { postMessage: (msg) => hostPosted.push(msg) };
  class FakeIDBReq { constructor(res) { this.result = res; this.onsuccess = null; this.onerror = null; this.readyState = 'done'; } }
  const fakeIdb = {
    open() {
      const req = { result: null, onupgradeneeded: null, onsuccess: null, onerror: null };
      req.result = {
        createObjectStore() {},
        transaction() {
          const tx = {
            oncomplete: null, onerror: null, onabort: null,
            objectStore: () => ({
              get: (k) => new FakeIDBReq(dbRows.get(k)),
              put: (v) => { dbRows.set(v.key, v); return new FakeIDBReq(v.key); },
              getAll: () => new FakeIDBReq([...dbRows.values()]),
              delete: (k) => { dbRows.delete(k); return new FakeIDBReq(undefined); },
              clear: () => { dbRows.clear(); return new FakeIDBReq(undefined); },
            }),
          };
          setImmediate(() => tx.oncomplete?.());
          return tx;
        },
      };
      queueMicrotask(() => { req.onupgradeneeded?.(); req.onsuccess?.(); });
      return req;
    },
  };
  const win = {
    parent: parentWin,
    opener: null,
    indexedDB: fakeIdb,
    addEventListener: (ev, fn) => { winListeners[ev] = fn; },
    dispatchEvent() {},
    setTimeout, clearTimeout,
  };
  const sandbox = {
    window: win,
    indexedDB: fakeIdb,
    localStorage: { getItem: (k) => ls.get(k) ?? null, setItem: (k, v) => ls.set(k, String(v)) },
    CustomEvent: class CustomEvent { constructor(t, i) { this.type = t; this.detail = i?.detail; } },
    URL, Date, Math, Number, String, Boolean, Object, Array, Map, Set, JSON, Promise, Error, console,
  };
  const full = path.join(ROOT, 'tools/World-Book/app/assets/js/narration/store.js');
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(full, 'utf8'), sandbox, { filename: full });
  const { NarrationHost, NarrationStore } = win.WorldBook;

  assert.equal(NarrationHost.isHostEvent({ source: parentWin, origin: 'http://127.0.0.1:8765' }), true);
  assert.equal(NarrationHost.isHostEvent({ source: parentWin, origin: 'https://evil.example' }), false);

  const reqP = NarrationHost.request({ type: 'ping' }, 500);
  const sent = hostPosted.at(-1);
  winListeners.message({ source: parentWin, origin: 'null', data: { type: 'eve-world-book-narration-result', requestId: sent.requestId, ok: true, value: 42 } });
  assert.equal((await reqP).value, 42);

  const saved = NarrationStore.saveSettings({ cacheMb: 16, cacheDays: 1, rate: 1.25 });
  assert.equal(saved.rate, 1.25);

  const now = Date.now();
  await NarrationStore.putAudio({ key: 'old', sourceId: 's1', sourceTitle: 'Book 1', pcm: new Uint8Array(100), lastUsed: now - 10 * 86400000, createdAt: now - 10 * 86400000 });
  dbRows.get('old').lastUsed = now - 10 * 86400000;
  await NarrationStore.putAudio({ key: 'k1', sourceId: 's1', sourceTitle: 'Book 1', pcm: new Uint8Array(200) });
  await NarrationStore.putAudio({ key: 'k2', sourceId: 's2', sourceTitle: 'Book 2', pcm: new Uint8Array(300) });
  assert.equal(await NarrationStore.getAudio('old'), null); // pruned by cacheDays
  assert.equal((await NarrationStore.getAudio('k1')).key, 'k1');
  assert.equal((await NarrationStore.stats()).count, 2);
  assert.equal((await NarrationStore.inventory()).length, 2);
  assert.equal(await NarrationStore.clearSource('s1'), 1);
  await NarrationStore.deleteAudio('k2');
  await NarrationStore.clearAudio();
  assert.equal((await NarrationStore.stats()).count, 0);
});
