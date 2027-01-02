'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function runVm(relPath, sandbox) {
  const full = path.join(ROOT, relPath);
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(full, 'utf8'), sandbox, { filename: full });
  return sandbox;
}

test('audioflix.provider.capture.ui renders status card, syncs live DOM, and executes managed/local actions', async () => {
  const listeners = {};
  let presentation = 'hidden';
  let localStatus = { state: 'idle', active: false, message: 'Idle' };
  let managedCap = { state: 'idle', active: false, source: 'managed-spotify', chunks: 2, dropped: 1, gain: 0.8, endpoint: 'sd:2' };
  const sent = [];
  let testToneCalls = 0, armCalls = 0, stopLocalCalls = 0, paused = 0, ensureCalls = 0;

  const cardSlots = new Map();
  for (const sel of [
    '[data-af-provider-state]', '[data-af-provider-message]', '[data-af-provider-facts]', '[data-af-provider-counts]',
    '[data-af-action="provider-test-tone"]', '[data-af-action="provider-managed-toggle"]',
    '[data-af-action="provider-managed-capture-toggle"]', '[data-af-action="provider-arm"]',
    '[data-af-action="provider-retry"]', '[data-af-action="provider-stop"]',
  ]) cardSlots.set(sel, { textContent: '', hidden: false, disabled: false });
  const card = {
    classList: { toggle() {} },
    querySelector: (s) => cardSlots.get(s) || null,
  };

  const win = {
    addEventListener: (ev, fn) => { listeners[ev] = fn; },
    EveAudioflixRouting: { renderStatusCards: () => '<base/>' },
    EveAudioflixProviderCapture: {
      getStatus: () => localStatus,
      testTone: async () => { testToneCalls += 1; },
      armProviderTab: async () => { armCalls += 1; },
      stop: async () => { stopLocalCalls += 1; },
    },
    EveAudioflixSpotifyRemote: {
      snapshot: () => ({ connected: true, lastState: { managed: { presentation, capture: managedCap } } }),
      connect: async () => ({ connected: true }),
      send: async (cmd, payload) => {
        sent.push([cmd, payload]);
        if (cmd === 'take-control') return { ok: true, isOwner: true };
        if (cmd === 'engine-presentation') { presentation = payload.mode; return { ok: true }; }
        if (cmd === 'engine-capture-stop') { managedCap = { ...managedCap, active: false, state: 'stopped' }; return { ok: true, managed: { capture: managedCap } }; }
        return { ok: false, reason: 'unknown' };
      },
    },
    EveAudioflixSpotifyAnyBrowser: { snapshot: () => ({ playback: { item: { id: 't1' } } }) },
    EveAudioflixPlaybackPolicy: { resolve: () => ({ outputKind: 'native', outputId: 'sd:2', outputLabel: 'VB-Cable' }) },
    EveAudioflixSpotifyNativeCapture: { ensure: async () => { ensureCalls += 1; managedCap = { ...managedCap, active: true, state: 'capturing' }; } },
    EveAudioflixAudio: { pause: async () => { paused += 1; } },
  };
  runVm('js/modules/features/audioflix/audioflix.provider.capture.ui.js', {
    window: win, document: { querySelectorAll: () => [card] },
    Math, String, Object, Array, Error, Promise,
  });

  const ui = win.EveAudioflixProviderCaptureUi;
  assert.match(win.EveAudioflixRouting.renderStatusCards(), /<base\/>[\s\S]*Provider Audio Capture/);
  const ctx = { playbackStatus: '', rerenders: 0, rerender() { this.rerenders += 1; } };
  assert.equal(await ui.handleAction(null, 'unknown', ctx), false);
  assert.equal(await ui.handleAction(null, 'provider-test-tone', ctx), true);
  assert.equal(testToneCalls, 1);

  await ui.handleAction(null, 'provider-managed-toggle', ctx);
  assert.equal(presentation, 'window');
  await ui.handleAction(null, 'provider-managed-toggle', ctx);
  assert.equal(presentation, 'hidden');

  await ui.handleAction(null, 'provider-managed-capture-toggle', ctx);
  assert.equal(ensureCalls, 1);
  assert.equal(managedCap.active, true);
  listeners['eve:audioflix-provider-capture']();
  assert.equal(cardSlots.get('[data-af-action="provider-managed-capture-toggle"]').textContent, 'Stop Engine Capture');

  await ui.handleAction(null, 'provider-stop', ctx);
  assert.equal(managedCap.active, false);
  assert.equal(paused, 1);

  managedCap = { state: 'error', active: false, source: 'managed-spotify' };
  await ui.handleAction(null, 'provider-retry', ctx);
  assert.equal(ensureCalls, 2);

  await ui.handleAction(null, 'provider-arm', ctx);
  assert.equal(armCalls, 1);
  managedCap = { state: 'idle', active: false, source: 'managed-spotify' };
  await ui.handleAction(null, 'provider-stop', ctx);
  assert.equal(stopLocalCalls, 1);

  win.EveAudioflixPlaybackPolicy.resolve = () => ({ outputKind: 'browser', outputId: '' });
  assert.throws(() => ui.managedRoute(), /exact native output/);
});

test('audioflix.mode.sensors.v042 resolves capability rows and classifies managed runtime states', async () => {
  const docListeners = {};
  const makeLeaf = (text, parent) => ({ textContent: text, title: '', dataset: {}, children: [], parentElement: parent, closest: () => parent, contains: () => false });
  const rows = [];
  for (const lbl of ['Edge Beta', 'Windows app routing adapter', 'Managed Engine prerequisites', 'Official Embed prerequisites']) {
    const row = { children: [], parentElement: null };
    const lNode = makeLeaf(lbl, row);
    const vNode = makeLeaf('Not checked', row);
    row.children = [lNode, vNode];
    row.lastElementChild = vNode;
    row.querySelectorAll = () => [lNode, vNode];
    rows.push({ row, lNode, vNode });
  }
  const panel = {
    isConnected: true,
    querySelectorAll: (sel) => (sel === '*' ? rows.flatMap((r) => [r.row, r.lNode, r.vNode]) : []),
  };
  for (const r of rows) r.row.parentElement = panel;

  let statusResp = { ok: true, nodeAvailable: true, playwrightAvailable: true, helperExists: true, browserRunning: true, helperReachable: true, pageAttached: true, sessionPresent: true, authState: 'signed-in' };
  const win = {
    addEventListener() {},
    EveAudioflixState: { ensure: () => ({ nativeOutputId: 'sd:3' }) },
    EveAudioflixNative: {
      listSystemOutputs: async () => ({
        playbackAvailable: true,
        devices: [{ id: 'sd:3', playable: true, kind: 'output' }],
        modeCapabilitiesV042: { schemaVersion: 1, edgeBeta: { status: 'detected', detail: 'Beta ok' }, windowsAppRouting: { status: 'installed', detail: 'Mod ok' } },
      }),
      request: async () => statusResp,
    },
  };
  runVm('js/modules/features/audioflix/audioflix.mode.sensors.v042.js', {
    window: win,
    document: {
      addEventListener: (ev, fn) => { docListeners[ev] = fn; },
      querySelectorAll: () => rows.flatMap((r) => [r.lNode, r.vNode]),
    },
    setTimeout: (fn) => { fn(); return 1; },
    Set, Array, String, Object, Boolean, Promise, Error,
  });

  const v42 = win.EveAudioflixModeSensorsV042;
  assert.equal(v42.resolveRows(null)['Edge Beta'].label, 'Not checked');
  const missingRes = v42.resolveRows({ modeCapabilitiesV042: { schemaVersion: 1, edgeBeta: { status: 'missing' }, windowsAppRouting: { status: 'unsupported' } } });
  assert.equal(missingRes['Official Embed prerequisites'].label, 'Needs setup');

  const reconciled = await v42.reconcile(panel);
  assert.equal(reconciled['Official Embed prerequisites'].label, 'Dependencies detected');
  assert.equal(rows[0].vNode.textContent, 'Detected');
  assert.equal(rows[1].vNode.textContent, 'Module detected');

  const rt = win.EveAudioflixManagedRuntimeStatus;
  assert.equal(rt.classify({ ok: false })[0], 'Error');
  assert.equal(rt.classify({ ok: true, nodeAvailable: false })[0], 'Unavailable');
  assert.equal(rt.classify({ ok: true, nodeAvailable: true, playwrightAvailable: true, helperExists: true, browserRunning: false })[0], 'Stopped (available)');
  assert.equal(rt.classify({ ok: true, nodeAvailable: true, playwrightAvailable: true, helperExists: true, browserRunning: true, helperReachable: false })[0], 'Starting / disconnected');
  assert.equal(rt.classify({ ok: true, nodeAvailable: true, playwrightAvailable: true, helperExists: true, browserRunning: true, helperReachable: true, pageAttached: true, sessionPresent: true, authState: 'signed-out' })[0], 'Sign-in required');
  assert.equal(rt.classify(statusResp)[0], 'Ready');

  await rt.refresh();
  assert.equal(rows[2].vNode.textContent, 'Ready');
});

test('SDBUI renders Wikipedia discovery items, handles WikiManager add, and escapes loading/error HTML', () => {
  const added = [], alerts = [];
  const makeEl = (tag) => {
    const el = { tagName: tag, className: '', textContent: '', innerHTML: '', href: '', target: '', disabled: false, style: {}, children: [], appendChild: (c) => el.children.push(c), querySelector: () => null };
    return el;
  };
  const win = {
    WikiManager: {
      wikiEntries: [{ title: 'Existing Wiki' }],
      addWikiEntryFromDiscovery: (title, img) => added.push([title, img]),
    },
  };
  runVm('js/modules/features/scraper/search/discovery-broker/sdb-ui.js', {
    window: win, WikiManager: win.WikiManager,
    document: { createElement: makeEl },
    alert: (m) => alerts.push(m),
    console, String, Array, Object,
  });

  const ui = win.SDBUI;
  const container = makeEl('div'), indicator = makeEl('div');
  indicator.textContent = 'old';
  ui.renderWikipediaResults([], container, indicator);
  assert.equal(indicator.style.display, 'none');
  assert.match(container.innerHTML, /No Wikipedia articles/);

  ui.renderWikipediaResults([
    { title: 'Existing Wiki', url: 'https://en.wikipedia.org/wiki/Existing', description: 'Already in' },
    { title: 'New Entry', url: 'https://en.wikipedia.org/wiki/New', thumbnail: 'https://img/t.jpg' },
    null,
  ], container, indicator);
  assert.equal(container.children.length, 2);
  assert.equal(container.children[0].children[1].disabled, true);
  container.children[1].children[1].onclick();
  assert.deepEqual(added, [['New Entry', 'https://img/t.jpg']]);

  ui.toggleLoading(true, indicator, container, 'Loading...');
  assert.equal(indicator.style.display, 'block');
  assert.equal(indicator.textContent, 'Loading...');
  // Escaping regression for loading & error HTML.
  ui.toggleLoading(true, null, container, '<script>x</script>');
  assert.ok(!container.innerHTML.includes('<script>'));
  ui.displayError(container, '<img onerror=1>');
  assert.ok(!container.innerHTML.includes('<img'));
  assert.ok(container.innerHTML.includes('&lt;img'));
});

test('library-bulk-auto.core opens modal with escaped ids, toggles checkboxes, and updates matched entries', async () => {
  const toasts = [], saves = [], updates = [], promoted = [], moved = [];
  const checkboxes = [];
  const statusEls = new Map();
  const listEl = { innerHTML: '', children: [], appendChild(el) { this.children.push(el); } };
  const runBtn = { disabled: false, innerText: 'Run' };
  const titleEl = { textContent: '' }, hintEl = { textContent: '' }, modalEl = { style: {} };
  const byId = { bulkLibraryAutoList: listEl, btnRunBulkLibraryAuto: runBtn, bulkLibraryAutoModalTitle: titleEl, bulkLibraryAutoModalHint: hintEl, bulkLibraryAutoModal: modalEl };
  const linksData = [
    { id: 'id"1', title: 'Alpha', url: 'https://a.example', category: 'Manga' },
    { id: 'id2', title: 'FailOne', url: 'https://b.example', category: 'Manga' },
  ];
  const win = {
    EveLibrary: {
      BulkAutoUtils: { escapeHtml: (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])) },
      BulkAutoApi: {
        ensureDependencies() {},
        findExactSourcesForTitle: async (t) => {
          if (t === 'FailOne') throw new Error('provider fail');
          return [{ provider: 'anilist', title: t }];
        },
      },
      BulkAutoPatch: {
        getCategoryLinks: () => linksData,
        getLinkById: (id) => linksData.find((l) => l.id === id) || null,
        buildLibraryPatch: (_link, _entry, srcs) => ({ sourceCount: srcs.length }),
      },
      ConnectionsAPI: {
        findConnectionByLinkId: () => null,
        promoteLink: (id) => promoted.push(id),
        moveLinkedEntryToCategory: (id, cat) => moved.push([id, cat]),
        getLinkedEntry: (id) => ({ entry: { id } }),
        updateLinkedEntry: (id, patch) => updates.push([id, patch]),
      },
    },
  };
  runVm('js/modules/features/library/library-bulk-auto.core.js', {
    window: win, config: { activeWorkspace: 'main' }, links: linksData,
    document: {
      getElementById: (id) => byId[id] || statusEls.get(id) || null,
      createElement: () => ({ style: {}, innerHTML: '' }),
      querySelectorAll: (sel) => (sel.includes(':checked') ? checkboxes.filter((c) => c.checked) : checkboxes),
    },
    showToast: (m, lvl) => toasts.push([m, lvl]),
    saveData: (opts) => saves.push(opts),
    Set, Array, String, Object, Error, Promise, console,
  });

  win.openBulkLibraryAutoModal({ categoryName: 'Manga', linkIds: ['id"1', 'id2'], title: 'Custom' });
  assert.equal(titleEl.textContent, 'Custom');
  assert.equal(listEl.children.length, 2);
  assert.ok(listEl.children[0].innerHTML.includes('&quot;')); // escaped link.id regression

  checkboxes.push(
    { checked: true, getAttribute: () => 'id"1' },
    { checked: true, getAttribute: () => 'id2' },
    { checked: true, getAttribute: () => 'missing' },
  );
  statusEls.set('bulk-lib-status-id"1', { textContent: '', style: {} });
  statusEls.set('bulk-lib-status-id2', { textContent: '', style: {} });
  win.toggleAllBulkLibraryAuto(false);
  await win.runBulkLibraryAutoUpdate();
  assert.equal(toasts.at(-1)[0], 'Select at least one bookmark.');

  win.toggleAllBulkLibraryAuto(true);
  await win.runBulkLibraryAutoUpdate();
  assert.deepEqual(promoted, ['id"1']);
  assert.equal(updates.length, 1);
  assert.equal(statusEls.get('bulk-lib-status-id"1').textContent, '1/3');
  assert.equal(statusEls.get('bulk-lib-status-id2').textContent, 'ERR');
  assert.equal(saves.length, 1);
});

test('modal-bookmark-focus.view.library populates fields, fixes unrated 0/10 bug, and merges bookmark notes', () => {
  const byId = {};
  for (const id of [
    'bookmarkFocusSaveLibraryBtn', 'bookmarkFocusRecalibrateBtn', 'bookmarkFocusStatus',
    'bookmarkFocusGraphicWrap', 'bookmarkFocusNovelWrap', 'bookmarkFocusSeasonWrap', 'bookmarkFocusEpisodeWrap',
    'bookmarkFocusLibrarySection', 'bookmarkFocusLibraryFields', 'bookmarkFocusLibraryMissing', 'bookmarkFocusLibraryCategory',
    'bookmarkFocusRating', 'bookmarkFocusGraphicChapter', 'bookmarkFocusNovelChapter', 'bookmarkFocusSeason',
    'bookmarkFocusEpisode', 'bookmarkFocusSummary', 'bookmarkFocusPrimaryTitle', 'bookmarkFocusTitleAltNames',
    'bookmarkFocusAliasHint', 'bookmarkFocusAliasSection', 'bookmarkFocusAliasSummary', 'bookmarkFocusUnifiedRating',
  ]) {
    const cls = new Set();
    byId[id] = { value: '', textContent: '', innerHTML: '', title: '', disabled: false, open: true, style: {}, classList: { toggle: (c, v) => { if (v) cls.add(c); else cls.delete(c); }, has: (c) => cls.has(c) } };
  }
  let currentRecord = null;
  const win = {
    EveBookmarkFocus: { _viewShared: { getEntryTitleAliases: (e) => e.aliases || [] } },
    EveLibrary: {
      State: {
        getCategoryDataType: () => 'graphicNovels',
        getStatusOptionsForMediaTypes: () => ['Reading', 'Completed'],
      },
      ConnectionsAPI: { getLinkedEntry: () => currentRecord },
    },
    EveLibraryNotesSections: { syncFocusFromRaw() {} },
    eveState: { links: [{ id: 'L1', notes: '=== Bookmark Merge ===\nMerged note' }] },
  };
  runVm('js/modules/modals/modal-bookmark-focus.view.library.js', {
    window: win, document: { getElementById: (id) => byId[id] || null },
    Number, String, Array, Object,
  });

  // Missing linked record hides fields and disables buttons.
  assert.equal(win.EveBookmarkFocus.loadLinkedRecord('L1'), null);
  assert.equal(byId.bookmarkFocusSaveLibraryBtn.disabled, true);
  assert.equal(byId.bookmarkFocusLibraryMissing.style.display, 'block');

  // Regression: null unified rating renders '-' (is-empty), NOT '0 / 10'.
  currentRecord = {
    connection: { linkId: 'L1', categoryName: 'Manga' },
    entry: { title: 'Unrated', status: 'CustomStatus', derivedRatings: { activeValue: null }, mediaTypes: ['graphicNovels', 'films'], aliases: ['Alias One'], summary: 'Base' },
  };
  win.EveBookmarkFocus.loadLinkedRecord('L1');
  assert.equal(byId.bookmarkFocusUnifiedRating.textContent, '-');
  assert.equal(byId.bookmarkFocusUnifiedRating.classList.has('is-empty'), true);
  assert.equal(byId.bookmarkFocusStatus.value, 'CustomStatus');
  assert.equal(byId.bookmarkFocusGraphicWrap.style.display, 'flex');
  assert.equal(byId.bookmarkFocusSeasonWrap.style.display, 'flex');
  assert.equal(byId.bookmarkFocusNovelWrap.style.display, 'none');
  assert.match(byId.bookmarkFocusSummary.value, /Bookmark Merge/);
  assert.match(byId.bookmarkFocusAliasSummary.textContent, /1 alias/);

  // Numeric unified rating formats cleanly (e.g. 8.75 / 10 and 10 / 10).
  currentRecord.entry.derivedRatings = { activeValue: 8.75 };
  win.EveBookmarkFocus.loadLinkedRecord('L1');
  assert.equal(byId.bookmarkFocusUnifiedRating.textContent, '8.75 / 10');
  currentRecord.entry.derivedRatings = { activeValue: 10 };
  win.EveBookmarkFocus.loadLinkedRecord('L1');
  assert.equal(byId.bookmarkFocusUnifiedRating.textContent, '10 / 10');
});
