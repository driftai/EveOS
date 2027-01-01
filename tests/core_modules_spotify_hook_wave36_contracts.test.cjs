'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const { MAX_MEDIA_REFS, browserInit } = require('../server_modules/audioflix_spotify_browser_hook.js');

function runScriptInVm(relPath, sandbox) {
  const full = path.join(ROOT, relPath);
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(full, 'utf8'), sandbox, { filename: full });
  return sandbox;
}

test('audioflix_spotify_browser_hook guards origin/path, tracks media hooks, seeks playing first, and prunes', () => {
  assert.equal(MAX_MEDIA_REFS, 32);
  function runInit(hostname, pathname, payload = {}) {
    class FakeMedia {
      constructor(tag = 'AUDIO') {
        Object.assign(this, { tagName: tag, volume: 1, paused: true, ended: false, currentTime: 0, duration: 180, readyState: 4, isConnected: true, mediaKeys: null });
      }
      play() { this.paused = false; return 'played'; }
    }
    class FakeDoc { createElement(tag) { return new FakeMedia(String(tag).toUpperCase()); } }
    const domMedia = [];
    const doc = new FakeDoc();
    doc.querySelectorAll = () => domMedia;
    const win = { Audio: function FakeAudio() { return new FakeMedia('AUDIO'); } };
    const ctx = { window: win, location: { hostname, pathname }, document: doc, Document: FakeDoc, HTMLMediaElement: FakeMedia, Date, Math, Number, String, Boolean, Object, RegExp, Array };
    vm.createContext(ctx);
    vm.runInContext(`(${browserInit.toString()})(${JSON.stringify(payload)});`, ctx, { filename: path.join(ROOT, 'server_modules/audioflix_spotify_browser_hook.js') });
    return { ctx, win, doc, domMedia, FakeMedia };
  }

  assert.equal(runInit('example.com', '/embed/track/1').win.__eveSpotifyManagedControl, undefined);
  assert.equal(runInit('open.spotify.com', '/track/1').win.__eveSpotifyManagedControl, undefined);

  const env = runInit('open.spotify.com', '/embed/track/abc', { maxRefs: 4, initialVolume: 0.4 });
  const ctrl = env.win.__eveSpotifyManagedControl;
  assert.equal(ctrl.version, 2);
  vm.runInContext(`(${browserInit.toString()})({ initialVolume: 0.9 });`, env.ctx);
  assert.equal(ctrl.snapshot().desiredVolume, 0.4);

  const a1 = new env.win.Audio();
  const a2 = env.doc.createElement('video');
  const a3 = new env.FakeMedia('AUDIO');
  a3.play();
  env.domMedia.push(new env.FakeMedia('AUDIO'), new env.FakeMedia('AUDIO'));

  const snap = ctrl.snapshot();
  assert.equal(snap.mediaCount, 4);
  assert.equal(snap.playingCount, 1);
  assert.equal(a1.volume, 0.4);
  assert.equal(a2.volume, 0.4);
  assert.equal(a3.volume, 0.4);

  const vol = ctrl.setVolume(0.75);
  assert.equal(vol.desiredVolume, 0.75);
  assert.equal(vol.reached, 4);
  assert.equal(ctrl.setVolume(Number.NaN).desiredVolume, 0.75);
  assert.equal(ctrl.seek(-5).reached, false);
  const seeked = ctrl.seek(240);
  assert.equal(seeked.reached, true);
  assert.equal(seeked.currentTime, 180);
  assert.equal(a3.currentTime, 180);
  assert.equal(a1.currentTime, 0);
});

test('modular-state-sync capture worker hashes deterministically, skips volatile keys, recovers errors, and falls back', async () => {
  const sandbox = { window: { addEventListener() {} }, TextEncoder, TextDecoder, ArrayBuffer, Uint8Array, Map, Set, Promise, Error, TypeError, JSON, Math, Number, String, Object, Array, setTimeout, clearTimeout };
  runScriptInVm('js/modules/features/modular-state-sync/modular-state-sync.capture.worker.js', sandbox);
  const api = sandbox.window.EveModularCaptureWorker;

  function makeVmWorker(source) {
    const handle = { terminated: false, onmessage: null, onerror: null, onmessageerror: null };
    const wCtx = { self: { onmessage: null, postMessage(msg) { handle.onmessage?.({ data: msg }); } }, TextDecoder, ArrayBuffer, Uint8Array, Map, Set, Error, TypeError, JSON, Math, String, Object, Array };
    vm.createContext(wCtx);
    vm.runInContext(source, wCtx, { filename: 'capture-worker-body.js' });
    handle.postMessage = (data) => wCtx.self.onmessage?.({ data });
    handle.terminate = () => { handle.terminated = true; };
    return handle;
  }

  let latestWorker = null;
  const client = api.create({ workerFactory(src) { latestWorker = makeVmWorker(src); return latestWorker; }, TextEncoderCtor: TextEncoder });
  const h1 = await client.hashParts(new Map([
    ['links', JSON.stringify({ items: [1, true, false, null, 'x'], date: '2026-01-01', generatedAt: 1 })],
    ['lastUpdated', JSON.stringify(123)],
  ]));
  const h2 = await client.hashParts(new Map([
    ['links', JSON.stringify({ items: [1, true, false, null, 'x'], date: '2027-01-01', generatedAt: 9 })],
    ['lastUpdated', JSON.stringify(999)],
  ]));
  assert.equal(h1, h2);
  assert.match(h1, /^sections-v1:[0-9a-f]{16}$/);
  assert.notEqual(h1, await client.hashParts(new Map([['links', JSON.stringify({ items: [2] })]])));

  await assert.rejects(() => client.hashParts('not-a-map'), /must be a Map/);
  await assert.rejects(() => client.hashParts(new Map([['bad', 42]])), /string keys and JSON text/);
  await assert.rejects(() => client.hashParts(new Map([['badJson', '{broken']])), /JSON|Unexpected|Expected/);

  const noEncClient = api.create({ workerFactory: makeVmWorker, TextEncoderCtor: null });
  assert.match(await noEncClient.hashParts(new Map([['a', '{"k":1}']])), /^sections-v1:/);
  assert.equal(noEncClient.stats().stringCloneJobs, 1);

  let crashWorker = null;
  const crashing = api.create({ workerFactory() { crashWorker = { postMessage() {}, terminate() {} }; return crashWorker; }, TextEncoderCtor: null });
  const pendingJob = crashing.hashParts(new Map([['a', '{}']]));
  await Promise.resolve();
  crashWorker.onerror(new Error('worker boom'));
  await assert.rejects(() => pendingJob, /worker boom/);
  assert.equal(crashing.stats().mode, 'restart-pending');

  const inline = api.create({ WorkerCtor: null, codec: { hashParts: (parts) => `inline:${parts.size}` } });
  assert.equal(await inline.hashParts(new Map([['a', '1']])), 'inline:1');
  assert.equal(inline.stats().fallbacks, 1);

  client.destroy();
  assert.equal(latestWorker.terminated, true);
  assert.equal(client.stats().mode, 'destroyed');
});

test('tab-nav-history shared actions toggle tabs, groups, hover previews, order/sort modes, and labels', () => {
  const toasts = [];
  let saved = 0, popoverUpdates = 0, modalOpened = 0, hideScheduled = 0, sortActive = false, sortUiSynced = 0;
  const previewCalls = [];
  const config = { collapsedTabs: [], showInactiveTabs: false, showSidebarDatapackBadges: true, showHiddenSidebarGroups: false, orderMode: 'auto', groups: [] };
  const groupsApi = {
    ensureConfigDefaults(c) { c.orderMode = c.orderMode || 'auto'; },
    getGroups: (c) => c.groups,
    collapseAllGroups: (c) => { c.groupsCollapsed = true; },
    expandAllGroups: (c) => { c.groupsCollapsed = false; },
    setShowHiddenGroups: (_, c) => { c.showHiddenSidebarGroups = !c.showHiddenSidebarGroups; },
    getSidebarOrderMode: (c) => c.orderMode,
    setSidebarOrderMode: (m, c) => { c.orderMode = m; },
    resetManualOrder: (c) => { c.manualReset = true; },
  };
  const workspaces = [{ id: 'w1', subTabs: [{ id: 's1' }] }, { id: 'w2', subTabs: [] }];
  const win = {
    EveTabNavRuntime: {
      getConfigRef: () => config, getSidebarGroupsApi: () => groupsApi,
      walkWorkspaces: (fn) => workspaces.forEach(fn), saveAndRefreshSidebar: () => { saved += 1; },
      escHtml: (s) => String(s), scheduleHide: (ms) => { hideScheduled = ms; },
    },
    EveSidebarRuntime: {
      activateHoverRevealPreview: (opts) => { previewCalls.push(['start', opts]); return true; },
      queueHoverRevealDeactivation: (ms) => { previewCalls.push(['end', ms]); },
      isSidebarSortModeActive: () => sortActive,
      setSidebarSortModeActive: (v) => { sortActive = !!v; },
      syncSidebarSortModeUiState: () => { sortUiSynced += 1; },
    },
    showToast: (msg) => toasts.push(msg),
    openSidebarGroupModal: () => { modalOpened += 1; },
  };
  runScriptInVm('js/modules/ui/tab-nav-history.shared.actions.js', { window: win, updatePopover: () => { popoverUpdates += 1; }, Set, Array, String, Number, Boolean, Math, Object });
  const rt = win.EveTabNavRuntime;

  rt.collapseAllTabs();
  assert.deepEqual([...config.collapsedTabs], ['w1']);
  rt.expandAllTabs();
  assert.deepEqual([...config.collapsedTabs], []);
  rt.toggleShowInactiveTabs();
  assert.equal(config.showInactiveTabs, true);
  rt.toggleShowSidebarDatapackBadges();
  assert.equal(config.showSidebarDatapackBadges, false);
  rt.createSidebarGroup();
  assert.equal(modalOpened, 1);
  assert.equal(hideScheduled, 120);

  rt.collapseAllGroups();
  rt.expandAllGroups();
  assert.ok(toasts.includes('No groups to collapse'));
  config.groups = [{ id: 'g1' }];
  rt.collapseAllGroups();
  assert.equal(config.groupsCollapsed, true);
  rt.expandAllGroups();
  assert.equal(config.groupsCollapsed, false);
  rt.toggleShowHiddenGroups();
  assert.equal(config.showHiddenSidebarGroups, true);

  assert.equal(rt.beginSidebarHoverPreview('toggle-inactive'), true);
  assert.equal(rt.beginSidebarHoverPreview('toggle-hidden-groups'), true);
  assert.equal(rt.beginSidebarHoverPreview('other'), false);
  assert.equal(rt.endSidebarHoverPreview(0), true);
  assert.equal(previewCalls.at(-1)[1], 650);

  rt.toggleSidebarOrderMode();
  assert.equal(config.orderMode, 'manual');
  rt.toggleSidebarSortMode();
  assert.equal(sortActive, true);
  assert.equal(sortUiSynced, 1);
  rt.resetManualSidebarOrder();
  assert.equal(config.manualReset, true);
  rt.toggleSidebarOrderMode();
  assert.equal(config.orderMode, 'auto');
  assert.equal(sortActive, false);

  const buttons = new Map();
  for (const act of ['toggle-inactive', 'toggle-datapack-badges', 'toggle-hidden-groups', 'toggle-order-mode', 'reset-order', 'toggle-sort-mode']) {
    const cls = new Set(), attrs = {};
    buttons.set(`[data-tab-nav-action="${act}"]`, {
      innerHTML: '', title: '', style: {}, attrs,
      setAttribute: (k, v) => { attrs[k] = v; },
      classList: { toggle: (c, v) => { if (v) cls.add(c); else cls.delete(c); } },
    });
  }
  rt.updateSidebarActionLabels({ querySelector: (s) => buttons.get(s) || null });
  assert.match(buttons.get('[data-tab-nav-action="toggle-inactive"]').innerHTML, /Hide Inactive Tabs/);
  assert.equal(buttons.get('[data-tab-nav-action="reset-order"]').style.display, 'none');
  assert.ok(saved >= 8 && popoverUpdates >= 8);
});

test('semantic-drift enforces file:// guard and classifies dead, redirected, drifted, and CORS-blocked links', async () => {
  let fakeNow = 1_000_000;
  const store = new Map(), toasts = [];
  const win = {
    location: { protocol: 'https:', search: '' },
    localStorage: { getItem: (k) => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)), removeItem: (k) => store.delete(k) },
    addEventListener() {},
    getLiveLinks: () => [
      { url: 'https://ok.example/page', title: 'Alpha Beta Gamma' },
      { url: 'https://dead.example/404', title: 'Gone' },
      { url: 'https://cors.example/x', title: 'Cors' },
      { url: 'https://timeout.example/x', title: 'Timeout' },
      { url: 'javascript:void(0)', title: 'Skip' },
    ],
  };
  const fetchMock = async (url, opts = {}) => {
    if (url.includes('dead.example')) return { ok: false, status: 404, url };
    if (url.includes('cors.example')) throw new Error('Failed to fetch');
    if (url.includes('timeout.example')) { const e = new Error('aborted'); e.name = 'AbortError'; throw e; }
    if (opts.method === 'HEAD') return { ok: true, status: 200, url: 'https://moved.example/new' };
    return { ok: true, status: 200, text: async () => '<title>Completely Different &amp; New</title><meta property="og:image" content="https://img/a.png"><meta property="og:description" content="Desc">' };
  };
  runScriptInVm('js/modules/features/semantic-drift.js', {
    window: win, localStorage: win.localStorage,
    document: { readyState: 'loading', visibilityState: 'visible', createElement: () => ({ set innerHTML(v) { this.value = v.replace('&amp;', '&'); } }) },
    URL, URLSearchParams, AbortController, fetch: fetchMock, Date: { now: () => fakeNow },
    setTimeout: (fn) => { fn(); return 1; }, clearTimeout() {}, showToast: (m) => toasts.push(m),
    console, Promise, Array, String, Number, Math, Object, JSON, RegExp, Error,
  });
  fakeNow += 10_000;
  assert.equal(win.EveSemanticDrift.canScanLive(), true);
  win.EveSemanticDrift.forceRefreshScan();
  await new Promise((r) => setImmediate(r));
  await new Promise((r) => setImmediate(r));

  const okInfo = win.EveSemanticDrift.getHealthInfo('https://ok.example/page');
  assert.equal(okInfo.status, 'redirected');
  assert.equal(okInfo.hasTitleDrift, true);
  assert.equal(okInfo.liveTitle, 'Completely Different & New');
  assert.equal(okInfo.ogImage, 'https://img/a.png');
  assert.equal(win.EveSemanticDrift.getHealthInfo('https://dead.example/404').status, 'dead');
  assert.equal(win.EveSemanticDrift.getHealthInfo('https://cors.example/x').status, 'cors-blocked');
  assert.equal(win.EveSemanticDrift.getHealthInfo('https://timeout.example/x').status, 'dead');

  win.location.protocol = 'file:';
  assert.equal(win.EveSemanticDrift.canScanLive(), false);
  win.EveSemanticDrift.forceRefreshScan();
  assert.ok(toasts.some((m) => m.includes('disabled in file:// mode')));
});

test('chronos-engine migrates legacy snapshots, prunes beyond 5, guards conflict restore, and restores state', async () => {
  const ls = new Map(), idb = new Map(), toasts = [], listeners = new Map();
  let savedData = 0, savedCfg = 0, rendered = 0;
  for (let i = 1; i <= 6; i += 1) {
    ls.set(`eveos_pulse_snapshot_${1000 + i}`, JSON.stringify({ timestamp: 1000 + i, links: [{ id: i }], config: { n: i }, eveState: {} }));
  }
  const win = {
    location: { search: '' },
    localStorage: { get length() { return ls.size; }, key: (i) => Array.from(ls.keys())[i] ?? null, getItem: (k) => (ls.has(k) ? ls.get(k) : null), setItem: (k, v) => ls.set(k, String(v)), removeItem: (k) => ls.delete(k) },
    IDBStore: {
      init: async () => true, keys: async () => Array.from(idb.keys()), get: async (k) => idb.get(k),
      setIf: async (k, val, pred) => { if (!pred(idb.get(k))) return false; idb.set(k, val); return true; },
      remove: async (k) => idb.delete(k),
    },
    EveStorageRuntime: { captureOrdinaryWriteIntent: () => 'intent-1', isOrdinaryWriteIntentCurrent: () => true, withAcknowledgedLocalGuard: async (_, fn) => await fn() },
    getLiveLinks: () => [{ id: 'live' }], setLiveLinks: (next) => { win.links = next; },
    config: { theme: 'dark' }, eveState: { active: 1 },
    saveData: () => { savedData += 1; }, saveConfig: () => { savedCfg += 1; },
    renderSidebar: () => { rendered += 1; }, renderDashboard: () => { rendered += 1; },
    showToast: (m) => toasts.push(m), addEventListener: (ev, fn) => listeners.set(ev, fn), setTimeout: (fn) => { fn(); return 1; },
  };
  runScriptInVm('js/modules/features/chronos-engine.js', { window: win, localStorage: win.localStorage, URLSearchParams, Date, JSON, Set, Map, Array, String, Number, Math, Object, Promise, console, parseInt });

  assert.equal(await win.EveChronosEngine.captureSnapshot(), true);
  assert.equal(ls.size, 0);
  const list = await win.EveChronosEngine.getSnapshots();
  assert.equal(list.length, 5);

  const newestTs = list[0].time;
  ls.set(`eveos_pulse_snapshot_${newestTs}`, JSON.stringify({ timestamp: newestTs, links: [{ id: 'conflict' }] }));
  assert.equal(await win.EveChronosEngine.restoreSnapshot(newestTs), false);
  assert.ok(toasts.some((m) => m.includes('two different recovery snapshots')));

  ls.delete(`eveos_pulse_snapshot_${newestTs}`);
  assert.equal(await win.EveChronosEngine.restoreSnapshot(newestTs), true);
  assert.equal(savedData, 1);
  assert.equal(savedCfg, 1);
  assert.equal(rendered, 2);

  win.__eveCoreStartupHold = true;
  assert.equal(await win.EveChronosEngine.captureSnapshot(), false);
  win.__eveCoreStartupHold = false;
  listeners.get('eve:state-mutated')({ detail: { dirty: false } });
  listeners.get('eve:state-mutated')({ detail: { source: 'chronos-restore' } });
});
