'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function makeNode(tag, id = '') {
  const listeners = new Map(), classes = new Set(), attrs = {}, styleProps = {};
  const node = {
    tagName: String(tag || 'div').toUpperCase(), id, className: '', value: '', type: 'text',
    disabled: false, checked: false, textContent: '', _innerHTML: '', dataset: {}, children: [],
    parentNode: null, offsetLeft: 40, offsetTop: 50, offsetWidth: 320, offsetHeight: 540,
    style: { left: '', top: '', display: '', setProperty(k, v) { styleProps[k] = v; }, getPropertyValue(k) { return styleProps[k] || ''; } },
    classList: {
      add(c) { classes.add(c); }, remove(c) { classes.delete(c); }, contains(c) { return classes.has(c); },
      toggle(c, f) { if (f === undefined ? !classes.has(c) : f) classes.add(c); else classes.delete(c); },
    },
    setAttribute(k, v) { attrs[k] = String(v); }, getAttribute(k) { return attrs[k] ?? null; },
    setPointerCapture(pid) { node._captured = pid; },
    appendChild(child) { child.parentNode = node; node.children.push(child); return child; },
    addEventListener(type, fn) { if (!listeners.has(type)) listeners.set(type, []); listeners.get(type).push(fn); },
    dispatch(type, ev = {}) {
      const e = { target: node, preventDefault() { e.defaultPrevented = true; }, ...ev };
      for (const fn of listeners.get(type) || []) fn(e);
      return e;
    },
    click() { node._clicked = (node._clicked || 0) + 1; node.dispatch('click', { target: node }); },
    matches(sel) {
      if (sel.startsWith('.')) return node.className.split(/\s+/).includes(sel.slice(1)) || classes.has(sel.slice(1));
      if (sel.startsWith('[') && sel.endsWith(']')) {
        const attr = sel.slice(1, -1);
        return attr in attrs || attr.replace(/^data-/, '').replace(/-([a-z])/g, (_, c) => c.toUpperCase()) in node.dataset;
      }
      return false;
    },
    closest(sel) { let cur = node; while (cur) { if (cur.matches(sel)) return cur; cur = cur.parentNode; } return null; },
    querySelector(sel) { return node._bySel?.get(sel) || null; },
    querySelectorAll(sel) { return node._allSel?.get(sel) || []; },
    _bySel: new Map(), _allSel: new Map(),
  };
  Object.defineProperty(node, 'innerHTML', { get() { return node._innerHTML; }, set(v) { node._innerHTML = String(v); } });
  return node;
}

test('matrix-datapack-phone: lifecycle, nav, edit-save, audio, slideshow, drag and prefs', async () => {
  const code = fs.readFileSync(path.join(ROOT, 'tools/workshop/matrix-datapack-phone.js'), 'utf8');
  const storage = new Map();
  storage.set('eveMatrixDatapackPhoneV1', JSON.stringify({
    enabled: false, x: '24px', y: '36px', slideShuffle: true, slideSpeed: 2000, slideOpacity: 85,
  }));

  let widgetRef = null;
  const checkbox = makeNode('input', 'datapackPhoneCheckbox');
  const body = makeNode('body');
  const parts = {};
  const partSels = [
    '[data-phone-back]', '[data-phone-home]', '[data-phone-refresh]',
    '[data-phone-prev]', '[data-phone-next]', '[data-phone-search]',
    '[data-phone-content]', '[data-phone-drag]', '[data-phone-clock]',
  ];
  for (const s of partSels) parts[s] = makeNode('div');

  const winListeners = new Map();
  const renders = [];
  const slideCalls = [];
  let subscribedCb = null;
  let unsubscribed = 0;
  let captureScope = 'scope-a';
  let captureShouldFail = false;
  let updateResult = { ok: true };
  let audioResult = { ok: true };

  const windowObj = {
    innerWidth: 1200,
    innerHeight: 800,
    addEventListener(type, fn) { if (!winListeners.has(type)) winListeners.set(type, []); winListeners.get(type).push(fn); },
    EveMatrixDatapackPhoneBridge: {
      capture: async () => {
        if (captureShouldFail) throw new Error('capture boom');
        return { scope: captureScope, items: [] };
      },
      subscribe(cb) { subscribedCb = cb; return () => { unsubscribed += 1; }; },
      updateBookmark: async (id, patch) => ({ ...updateResult, id, patch }),
      playAudio: async (kind, id) => {
        if (audioResult instanceof Error) throw audioResult;
        return { ...audioResult, kind, id };
      },
    },
    EveMatrixDatapackPhoneRenderer: {
      render(st, w) { renders.push({ route: { ...st.route }, page: st.page, query: st.query, hasW: !!w }); },
      getCoverItems(_st, type, key) { return [{ type, key }]; },
    },
    EveMatrixPhoneSlideshow: {
      create(st, renderFn) {
        return {
          setItems(items) { st.slideItems = items; slideCalls.push(['setItems', items.length]); },
          start() { st.slidePlaying = true; slideCalls.push(['start']); },
          stop() { st.slidePlaying = false; slideCalls.push(['stop']); },
          move(d) { slideCalls.push(['move', d]); renderFn(); },
          toggle() { slideCalls.push(['toggle']); },
          toggleShuffle() { st.slideShuffle = !st.slideShuffle; slideCalls.push(['shuffle']); },
          adjustSpeed(d) { st.slideSpeed += d * 500; slideCalls.push(['speed', d]); },
          goTo(i) { slideCalls.push(['goTo', i]); },
          setOpacity(v) { st.slideOpacity = Number(v); slideCalls.push(['opacity', v]); },
        };
      },
    },
  };

  const doc = {
    body,
    createElement(tag) {
      const el = makeNode(tag);
      if (tag === 'section') {
        widgetRef = el;
        for (const s of partSels) el._bySel.set(s, parts[s]);
      }
      return el;
    },
    getElementById(id) {
      if (id === 'eveDatapackPhoneWidget') return widgetRef;
      if (id === 'datapackPhoneCheckbox') return checkbox;
      return null;
    },
    querySelector(sel) { return parts[sel] || null; },
  };

  const ctx = {
    window: windowObj, document: doc,
    localStorage: { getItem: (k) => (storage.has(k) ? storage.get(k) : null), setItem: (k, v) => storage.set(k, String(v)) },
    color: '#00ccff', Date, Number, String, Math, JSON, Promise, Error, decodeURIComponent,
    setTimeout: (fn) => { fn(); return 1; }, setInterval: () => 1,
  };
  vm.runInNewContext(code, ctx, { filename: 'tools/workshop/matrix-datapack-phone.js' });

  const api = windowObj.EveMatrixDatapackPhone;
  assert.ok(api && widgetRef);
  assert.equal(widgetRef.style.getPropertyValue('--matrix-phone-accent'), '#00ccff');
  assert.equal(api.getState().slideShuffle, true);
  assert.equal(api.getState().slideSpeed, 2000);
  assert.equal(api.getState().slideOpacity, 85);

  api.toggle(true);
  await new Promise((r) => setImmediate(r));
  assert.equal(api.getState().enabled, true);
  assert.equal(checkbox.checked, true);
  assert.equal(widgetRef.style.display, 'block');
  assert.equal(api.getState().snapshot.scope, 'scope-a');

  const fireAction = (action) => {
    const btn = makeNode('button'); btn.dataset.phoneAction = action;
    parts['[data-phone-content]'].dispatch('click', { target: btn }); return btn;
  };
  fireAction('matrix-tabs'); assert.equal(api.getState().route.name, 'matrix-tabs');
  fireAction('matrix-cards|ws1'); assert.equal(api.getState().route.workspaceId, 'ws1');
  fireAction('matrix-bookmarks|card1'); assert.equal(api.getState().route.cardKey, 'card1');
  fireAction('matrix-folder|card1|f9'); assert.equal(api.getState().route.folderId, 'f9');
  for (const a of ['cover-scopes', 'cover-groups|tag', 'cover-list|tag|sci-fi', 'bookmark|bm1', 'audioflix-links']) fireAction(a);
  assert.equal(api.getState().route.name, 'audioflix-links');

  parts['[data-phone-next]'].click(); assert.equal(api.getState().page, 1);
  parts['[data-phone-prev]'].click(); assert.equal(api.getState().page, 0);
  parts['[data-phone-search]'].value = 'hello';
  parts['[data-phone-search]'].dispatch('input', { target: parts['[data-phone-search]'] });
  assert.equal(api.getState().query, 'hello');
  parts['[data-phone-back]'].click(); assert.equal(api.getState().route.name, 'bookmark');
  parts['[data-phone-home]'].click(); assert.equal(api.getState().route.name, 'home');
  parts['[data-phone-back]'].click(); assert.equal(api.getState().route.name, 'home');

  fireAction('slideshow|tag|sci-fi'); assert.equal(api.getState().route.name, 'slideshow');
  for (const a of ['slide-prev', 'slide-next', 'slide-toggle', 'slide-shuffle', 'slide-slower', 'slide-faster', 'slide-go|2']) fireAction(a);
  const opInput = makeNode('input'); opInput.setAttribute('data-phone-slide-opacity', ''); opInput.value = '70';
  parts['[data-phone-content]'].dispatch('input', { target: opInput });
  assert.equal(api.getState().slideOpacity, 70);

  // Scope change on refresh resets route back to home
  captureScope = 'scope-b';
  await api.refresh();
  assert.equal(api.getState().route.name, 'home');

  // Capture failure sets snapshot null
  captureShouldFail = true;
  await api.refresh();
  assert.equal(api.getState().snapshot, null);
  captureShouldFail = false;

  // Edit form input, submit, and save-bookmark (ok + error)
  const form = makeNode('form');
  form.className = 'eve-matrix-phone-edit-form';
  const titleField = makeNode('input');
  titleField.dataset.phoneEditField = 'title';
  titleField.value = 'New Title';
  const ratingField = makeNode('input');
  ratingField.type = 'number';
  ratingField.dataset.phoneEditField = 'rating';
  ratingField.value = '4.8';
  const saveBtn = makeNode('button');
  saveBtn.className = 'eve-matrix-phone-edit-save';
  saveBtn.dataset.phoneAction = 'save-bookmark|bm1';
  const statusEl = makeNode('span');
  form.appendChild(titleField);
  form.appendChild(ratingField);
  form.appendChild(saveBtn);
  form.appendChild(statusEl);
  form._bySel.set('.eve-matrix-phone-edit-save', saveBtn);
  form._bySel.set('[data-phone-save-status]', statusEl);
  form._allSel.set('[data-phone-edit-field]', [titleField, ratingField]);

  parts['[data-phone-content]'].dispatch('input', { target: titleField });
  assert.equal(form.classList.contains('is-dirty'), true);
  parts['[data-phone-content]'].dispatch('submit', { target: form });
  assert.equal(saveBtn._clicked, 1);

  parts['[data-phone-content]'].dispatch('click', { target: saveBtn });
  await new Promise((r) => setImmediate(r));
  assert.equal(statusEl.textContent, 'SAVED');
  // Invalidation ignored right after save
  subscribedCb();

  updateResult = { ok: false, message: 'Disk full' };
  parts['[data-phone-content]'].dispatch('click', { target: saveBtn });
  await new Promise((r) => setImmediate(r));
  assert.equal(statusEl.textContent, 'Disk full');
  assert.equal(saveBtn.disabled, false);

  // Audio playback ok, fail, throw
  fireAction('audio-play|track|t1');
  await new Promise((r) => setImmediate(r));
  assert.equal(api.getState().audioStatus.message, 'Playing through Audioflix');
  audioResult = { ok: false, message: 'No bridge' };
  fireAction('audio-play|track|t2');
  await new Promise((r) => setImmediate(r));
  assert.equal(api.getState().audioStatus.message, 'No bridge');
  audioResult = new Error('Socket error');
  fireAction('audio-play|track|t3');
  await new Promise((r) => setImmediate(r));
  assert.equal(api.getState().audioStatus.message, 'Socket error');

  // Dragging & resize
  const handle = parts['[data-phone-drag]'];
  handle.dispatch('pointerdown', { clientX: 60, clientY: 80, pointerId: 3 });
  handle.dispatch('pointermove', { clientX: 160, clientY: 180 });
  assert.equal(widgetRef.style.left, '140px');
  assert.equal(widgetRef.style.top, '150px');
  handle.dispatch('pointerup', {});
  handle.dispatch('pointercancel', {});
  for (const fn of winListeners.get('resize') || []) fn();

  // Export & apply settings + toggle off
  const exported = api.exportSettings();
  assert.equal(exported.enabled, true);
  api.applySettings({ enabled: false, x: '10px', y: '20px', slideShuffle: false, slideSpeed: 4000, slideOpacity: 60 });
  assert.equal(api.getState().enabled, false);
  assert.equal(unsubscribed, 1);
});

test('data-transfer.folder-import.restore: all 4 browser-only folder restore paths & guards', async () => {
  const code = fs.readFileSync(
    path.join(ROOT, 'js/modules/features/data-transfer/data-transfer.folder-import.restore.js'),
    'utf8',
  );
  const toasts = [];
  let confirmAnswer = true;
  let pickerError = null;
  const applied = { full: [], ws: [], card: [], folder: [] };
  let applyOk = true;
  let persistResult = { ok: true };
  let directFiles = {};
  let parsedTabs = [];
  let parsedCards = [];
  let parsedFolderCard = null;
  let dataStoreRef = {
    applyState(st) { applied.full.push(st); return applyOk; },
    applyWorkspaceState(st) { applied.ws.push(st); return applyOk; },
    applyCardState(st) { applied.card.push(st); return applyOk; },
    applyFolderState(st) { applied.folder.push(st); return applyOk; },
  };

  const ns = {
    sharedReady: true,
    exportReady: true,
    importParseReady: true,
    getDataStore: () => dataStoreRef,
    getAppConfig: () => ({ activeWorkspace: 'wsA' }),
    getWorkspaceSelect: () => ({ value: 'wsA' }),
    getCardWorkspaceSelect: () => ({ value: 'wsA' }),
    getCardCategorySelect: () => ({ value: '' }),
    getFolderWorkspaceSelect: () => ({ value: 'wsA' }),
    getFolderCategorySelect: () => ({ value: 'Cat1' }),
    getFolderSelect: () => ({ value: 'fld1' }),
    getWorkspaceMeta: (id) => ({ id, name: 'WS ' + id, icon: 'star' }),
    getUniqueCategoryName: (_ws, name) => `${name} (2)`,
    getDirectoryHandleIfExists: async (_root, name) => (name === 'state' && Object.keys(directFiles).length ? { dir: 'state' } : null),
    readJsonFileIfExists: async (_dir, file) => directFiles[file] || null,
    parseFullStateFromFolder: async () => ({ metadata: { type: 'full' }, links: [] }),
    resolveTabFoldersFromRoot: async () => parsedTabs.map((_, i) => ({ idx: i })),
    parseTabFolderHandle: async (h) => parsedTabs[h.idx],
    resolveCardFoldersFromRoot: async () => parsedCards.map((_, i) => ({ idx: i })),
    parseCardFolderHandle: async (h) => (h.idx !== undefined ? parsedCards[h.idx] : parsedFolderCard),
    remapWorkspaceStateForRestore: (st, wsId) => ({ ...st, remappedWs: wsId }),
    remapCardStateForRestore: (st, opts) => ({ ...st, remappedCard: opts }),
    remapFolderStateForRestore: (st, opts) => ({ ...st, remappedFolder: opts }),
    buildUnifiedStateFromParsed: (tabs, opts) => ({ metadata: { type: opts.metadataType }, tabs }),
    persistAndReloadAfterRestore: async (opts) => ({ ...persistResult, opts }),
  };

  const windowObj = {
    EveDataTransfer: ns,
    location: { pathname: '/EveOS.html' },
    showDirectoryPicker: async () => {
      if (pickerError) throw pickerError;
      return { root: true };
    },
  };
  const ctx = {
    window: windowObj,
    showConfirm: async () => confirmAnswer,
    showToast: (msg, kind) => toasts.push({ msg, kind }),
    console: { warn() {}, error() {} },
    encodeURIComponent,
    Array,
    String,
    Object,
    Error,
  };
  vm.runInNewContext(code, ctx, { filename: 'data-transfer.folder-import.restore.js' });
  assert.equal(ns.importRestoreReady, true);

  // 1. Full restore: success, persist error, applyState false, AbortError, missing picker
  await ns.importFullDataFromFolderBrowserOnly();
  assert.equal(applied.full.length, 1);
  persistResult = { ok: false, error: 'quota' };
  await ns.importFullDataFromFolderBrowserOnly();
  assert.ok(toasts.some((t) => t.msg.includes('quota')));
  persistResult = { ok: true };
  applyOk = false;
  await ns.importFullDataFromFolderBrowserOnly();
  assert.ok(toasts.some((t) => t.msg.includes('could not be applied')));
  applyOk = true;
  pickerError = Object.assign(new Error('canceled'), { name: 'AbortError' });
  await ns.importFullDataFromFolderBrowserOnly();
  assert.ok(toasts.some((t) => t.kind === 'info'));
  pickerError = null;

  // 2. Workspace restore: direct state/workspace-state.json + parsed tab folder fallback
  directFiles = { 'workspace-state.json': { metadata: { type: 'workspace' } } };
  await ns.importWorkspaceFromFolderBrowserOnly();
  assert.equal(applied.ws.at(-1).remappedWs, 'wsA');
  directFiles = {};
  parsedTabs = [{
    workspaceId: 'oldWs',
    workspaceName: 'Old',
    parsedCards: [{ workspaceId: 'oldWs', links: [{ workspace: 'oldWs' }], connections: [{ workspace: 'oldWs' }] }],
  }];
  await ns.importWorkspaceFromFolderBrowserOnly();
  assert.equal(applied.ws.at(-1).metadata.workspaceId, 'wsA');
  assert.equal(parsedTabs[0].parsedCards[0].links[0].workspace, 'wsA');
  parsedTabs = [];
  await ns.importWorkspaceFromFolderBrowserOnly();
  assert.ok(toasts.some((t) => t.msg.includes('No tab folder found')));

  // 3. Card restore: direct state/card-state.json + parsed card folder fallback (unique name)
  directFiles = { 'card-state.json': { metadata: { type: 'card', workspaceId: 'wsA' } } };
  await ns.importCardFromFolderBrowserOnly();
  assert.equal(applied.card.at(-1).remappedCard.createUniqueCategory, true);
  directFiles = {};
  parsedCards = [{
    workspaceId: 'other',
    categoryName: 'Tools',
    links: [{ workspace: 'other', category: 'Tools' }],
    connections: [{ workspace: 'other', categoryName: 'Tools' }],
  }];
  await ns.importCardFromFolderBrowserOnly();
  assert.equal(applied.card.at(-1).metadata.categoryName, 'Tools (2)');
  assert.equal(parsedCards[0].links[0].category, 'Tools (2)');

  // 4. Folder restore: direct state/folder-state.json + parsed folder subtree + empty tree error
  directFiles = { 'folder-state.json': { metadata: { type: 'folder' } } };
  await ns.importFolderFromFolderBrowserOnly();
  assert.equal(applied.folder.at(-1).remappedFolder.folderId, 'fld1');
  directFiles = {};
  parsedFolderCard = { workspaceId: 'wsA', categoryName: 'Cat1', folderTree: { nodes: [{ id: 'n1' }] } };
  await ns.importFolderFromFolderBrowserOnly();
  assert.equal(applied.folder.at(-1).metadata.type, 'folder');
  parsedFolderCard = { workspaceId: 'wsA', categoryName: 'Cat1', folderTree: { nodes: [] } };
  await ns.importFolderFromFolderBrowserOnly();
  assert.ok(toasts.some((t) => t.msg.includes('No folder structure found')));

  // Guard checks: cancel confirm, missing dataStore, missing picker, missing persist
  confirmAnswer = false;
  await ns.importFullDataFromFolderBrowserOnly();
  confirmAnswer = true;
  const savedStore = dataStoreRef;
  dataStoreRef = null;
  await ns.importWorkspaceFromFolderBrowserOnly();
  await ns.importCardFromFolderBrowserOnly();
  await ns.importFolderFromFolderBrowserOnly();
  dataStoreRef = savedStore;
  const savedPicker = windowObj.showDirectoryPicker;
  windowObj.showDirectoryPicker = null;
  await ns.importFullDataFromFolderBrowserOnly();
  windowObj.showDirectoryPicker = savedPicker;
  ns.persistAndReloadAfterRestore = null;
  await ns.importFullDataFromFolderBrowserOnly();
  assert.ok(toasts.some((t) => t.msg.includes('Restore persistence is unavailable')));
});
