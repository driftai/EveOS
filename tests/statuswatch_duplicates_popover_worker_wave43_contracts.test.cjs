'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function runScriptVm(relPath, sandbox) {
  const full = path.join(ROOT, relPath);
  const code = fs.readFileSync(full, 'utf8');
  sandbox.globalThis = sandbox;
  sandbox.window = sandbox;
  sandbox.console = { log() {}, warn() {}, error() {} };
  vm.createContext(sandbox);
  vm.runInContext(code, sandbox, { filename: full });
  return sandbox;
}

function mkMiniEl(tag = 'div', opts = {}) {
  const attrs = { ...(opts.attrs || {}) };
  const classes = new Set((opts.className || '').split(/\s+/).filter(Boolean));
  const listeners = {};
  const el = {
    tagName: tag.toUpperCase(), id: opts.id || '', value: opts.value ?? '', disabled: false,
    textContent: opts.textContent || '', innerHTML: '', style: {}, dataset: {},
    children: [], parentNode: null,
    get className() { return [...classes].join(' '); },
    set className(v) { classes.clear(); String(v || '').split(/\s+/).filter(Boolean).forEach((c) => classes.add(c)); },
    classList: { add: (c) => classes.add(c), remove: (c) => classes.delete(c), contains: (c) => classes.has(c) },
    getAttribute: (k) => (k in attrs ? attrs[k] : null),
    setAttribute: (k, v) => { attrs[k] = String(v); },
    addEventListener: (e, fn) => { (listeners[e] ||= []).push(fn); },
    emit: (e, ev = {}) => (listeners[e] || []).forEach((fn) => fn({ target: el, currentTarget: el, preventDefault() {}, stopPropagation() {}, ...ev })),
    click: () => el.emit('click'),
    appendChild: (c) => { c.parentNode = el; el.children.push(c); return c; },
    getBoundingClientRect: () => ({ left: 20, bottom: 50, width: 100, height: 30 }),
    matches: (sel) => String(sel).split(',').some((s) => {
      const t = s.trim();
      if (t === ':hover') return !!el._hover;
      if (t.startsWith('#')) return el.id === t.slice(1);
      if (t.startsWith('.')) return classes.has(t.slice(1).split(':')[0]) && (!t.includes(':not([disabled])') || !el.disabled);
      if (t.startsWith('[')) { const k = t.slice(1, -1); return k in attrs; }
      return false;
    }),
    closest: (sel) => { let cur = el; while (cur) { if (cur.matches(sel)) return cur; cur = cur.parentNode; } return null; },
    contains: (o) => { let cur = o; while (cur) { if (cur === el) return true; cur = cur.parentNode; } return false; },
    querySelectorAll: (sel) => { const out = []; const w = (n) => { for (const c of n.children) { if (c.matches(sel)) out.push(c); w(c); } }; w(el); return out; },
    querySelector: (sel) => el.querySelectorAll(sel)[0] || null,
  };
  return el;
}

test('AudioFlix Spotify status-watch lifecycle, monotonic cursor, degraded recovery, and authoritative idle restart', async () => {
  const docListeners = {};
  const timers = [];
  const sb = {
    Number, Boolean, Math, String, Promise,
    setInterval: (fn) => { timers.push({ kind: 'i', fn }); return timers.length; },
    clearInterval: () => {},
    setTimeout: (fn) => { timers.push({ kind: 't', fn }); return timers.length; },
    clearTimeout: () => {},
    document: {
      visibilityState: 'visible',
      addEventListener: (e, fn) => { (docListeners[e] ||= []).push(fn); },
      removeEventListener: (e) => { delete docListeners[e]; },
    },
    EveAudioflixDiagnostics: { span: () => () => {} },
  };
  runScriptVm('js/modules/features/audioflix/audioflix.spotify.status-watch.js', sb);
  const sw = sb.EveAudioflixSpotifyStatusWatch;

  // Monotonic cursor comparison across epochs & clientId scopes
  assert.equal(sw.isCurrentState({ clientId: 'a', engineEpoch: 2, ownerEpoch: 1, engine: { generation: 1, eventCursor: 1 } },
    { clientId: 'a', engineEpoch: 1, ownerEpoch: 9, engine: { generation: 9, eventCursor: 9 } }), true);
  assert.equal(sw.isCurrentState({ clientId: 'a', engineEpoch: 1, ownerEpoch: 1, engine: { generation: 1, eventCursor: 2 } },
    { clientId: 'a', engineEpoch: 1, ownerEpoch: 1, engine: { generation: 1, eventCursor: 5 } }), false);
  assert.equal(sw.isCurrentState({ clientId: 'b', engineEpoch: 0 }, { clientId: 'a', engineEpoch: 9 }), true);

  let runId = 1, active = true, sendCount = 0;
  const applied = [], recoveries = [];
  let statusReply = { ok: true, engineEpoch: 1, ownerEpoch: 1, engine: { generation: 1, eventCursor: 2 } };
  const remote = {
    snapshot: () => ({ connected: true }),
    status: async () => statusReply,
    send: async () => {
      sendCount += 1;
      if (sendCount === 1) return { ok: true, watchSupported: true, engineEpoch: 1, ownerEpoch: 1, engine: { generation: 1, eventCursor: 3 } };
      return { ok: false, managed: { helperReachable: false } };
    },
  };
  const watcher = sw.create({
    remote: () => remote,
    applyState: (r) => applied.push(r),
    isActive: () => active,
    currentRun: () => runId,
    isEnded: () => false,
    onRecovery: (r) => recoveries.push(r.state),
  });
  watcher.start({ ok: true, engineEpoch: 1, ownerEpoch: 1, engine: { generation: 1, eventCursor: 1 } });
  // Drain 5 retry timeouts to enter degraded + schedule recovery probe
  for (let i = 0; i < 6; i += 1) {
    await new Promise((r) => setTimeout(r, 5));
    while (timers.length) {
      const next = timers.shift();
      if (next.kind === 't') next.fn();
    }
  }
  assert.ok(recoveries.includes('reconnecting') && recoveries.includes('degraded'));

  // Authoritative idle restart probe reports 'reset'
  statusReply = { ok: true, isOwner: false, ownerClientId: '', managed: { helperReachable: true }, engineEpoch: 2, ownerEpoch: 0, engine: { generation: 0, status: 'idle', eventCursor: 0 } };
  for (let i = 0; i < 2; i += 1) {
    await new Promise((r) => setTimeout(r, 5));
    while (timers.length) { const n = timers.shift(); if (n.kind === 't') await n.fn(); }
  }
  assert.ok(recoveries.includes('reset'));

  // Suspend -> resume -> visibilitychange -> dispose
  sendCount = 0;
  remote.send = async () => ({ ok: true, watchSupported: false, engineEpoch: 2, engine: { generation: 1, eventCursor: 1 } });
  watcher.start({ ok: true, engineEpoch: 2, engine: { generation: 1, eventCursor: 0 } });
  await new Promise((r) => setTimeout(r, 5));
  docListeners.visibilitychange[0]();
  watcher.suspend();
  watcher.resume();
  assert.equal(typeof watcher.diagnostics().watchJobs, 'number');
  watcher.dispose();
  assert.equal(watcher.diagnostics().state, 'stopped');
});

test('Settings Duplicate Sensor modal rendering, HTML escaping, and merge re-scan contracts', () => {
  const nodes = {};
  for (const s of ['Full', 'Workspace', 'Card', 'Folder']) {
    nodes[`duplicateSensorSummary${s}`] = mkMiniEl('div', { id: `duplicateSensorSummary${s}` });
    nodes[`duplicateSensorResults${s}`] = mkMiniEl('div', { id: `duplicateSensorResults${s}` });
  }
  for (const id of ['tabBackupSelect', 'cardBackupWorkspaceSelect', 'cardBackupCategorySelect', 'folderBackupWorkspaceSelect', 'folderBackupCategorySelect', 'folderBackupFolderSelect']) {
    nodes[id] = mkMiniEl('select', { id });
  }
  const toasts = [];
  let scanReport = { scope: 'all_tabs', scannedUrls: 5, totalFolders: 2, duplicateGroups: 0, duplicateFolderGroups: 0 };
  const dSb = {
    JSON, Object, String,
    eveState: { config: { activeWorkspace: 'main' } },
    document: { getElementById: (id) => nodes[id] || null },
    showToast: (m, t) => toasts.push(`${t}:${m}`),
    renderSidebar: () => {}, renderDashboard: () => {},
    EveDuplicateSensor: {
      scan: (opts) => ({ ...scanReport, ...opts }),
      mergeDuplicateGroup: (ids) => (ids.length > 1 ? { removedIds: ids.slice(1) } : null),
      mergeDuplicateFolderGroup: (ids) => (ids.length > 1 ? { removedIds: ids.slice(1) } : null),
    },
  };
  runScriptVm('js/modules/modals/modal-settings.duplicates.js', dSb);
  dSb.refreshIntegratedDuplicateSensorControls();
  assert.match(nodes.duplicateSensorSummaryFull.textContent, /across all tabs/);
  nodes.tabBackupSelect.emit('change');
  assert.match(nodes.duplicateSensorSummaryWorkspace.textContent, /Selection changed/);

  dSb.runDuplicateSensorForFullBackup();
  assert.match(nodes.duplicateSensorSummaryFull.textContent, /No duplicates found/);

  // Guard checks when selections missing
  dSb.runDuplicateSensorForCard();
  assert.match(nodes.duplicateSensorSummaryCard.textContent, /Select a tab and card/);
  nodes.folderBackupCategorySelect.value = 'CatA';
  dSb.runDuplicateSensorForFolder();
  assert.match(nodes.duplicateSensorSummaryFolder.textContent, /Select a folder/);

  // Populated report with bookmark & folder groups + HTML escaping
  scanReport = {
    scannedUrls: 10, totalFolders: 4, duplicateGroups: 1, duplicateBookmarks: 1,
    duplicateFolderGroups: 1, duplicateFolderCount: 1,
    folderGroups: [{ count: 2, duplicateCount: 1, normalizedName: '<b>f</b>', items: [{ folderId: 'f1', name: '<b>f</b>', workspaceName: 'W', categoryName: 'C' }, { folderId: 'f2', name: 'f', workspaceName: 'W', categoryName: 'C' }] }],
    groups: [{ count: 2, duplicateCount: 1, normalizedUrl: 'https://a.test', items: [{ linkId: 'l1', title: '<img src=x>', workspaceName: 'W', categoryName: 'C', url: 'https://a.test' }, { linkId: 'l2', title: 'B', workspaceName: 'W', categoryName: 'C', url: 'https://a.test' }] }],
  };
  nodes.cardBackupWorkspaceSelect.value = 'ws1'; nodes.cardBackupCategorySelect.value = 'CatA';
  dSb.runDuplicateSensorForCard();
  assert.equal(nodes.duplicateSensorResultsCard.innerHTML.includes('&lt;img src=x&gt;'), true);
  assert.equal(nodes.duplicateSensorResultsCard.innerHTML.includes('&lt;b&gt;f&lt;/b&gt;'), true);

  nodes.folderBackupWorkspaceSelect.value = 'ws1'; nodes.folderBackupFolderSelect.value = 'f1';
  dSb.runDuplicateSensorForFolder();
  dSb.runDuplicateSensorForWorkspace();

  dSb.mergeDuplicateSensorGroup('[&quot;l1&quot;,&quot;l2&quot;]', 'card');
  dSb.mergeDuplicateSensorGroup('[&quot;l1&quot;]', 'card'); // fails gracefully
  dSb.mergeDuplicateSensorGroup('{bad', 'card'); // catch path
  dSb.mergeDuplicateSensorFolderGroup('[&quot;f1&quot;,&quot;f2&quot;]', 'full');
  dSb.mergeDuplicateSensorFolderGroup('[&quot;f1&quot;]', 'full');
  dSb.clearDuplicateSensorResults();
  assert.ok(toasts.some((t) => t.startsWith('success:Merged')) && toasts.some((t) => t.startsWith('success:Consolidated')));
});

test('Tab Nav popover controls, search navigation, and keyboard shortcuts contracts', () => {
  const docListeners = {}, calls = [];
  const body = mkMiniEl('body');
  const toggleBtn = mkMiniEl('button', { id: 'sidebar-toggle-btn' });
  const pop = mkMiniEl('div', { className: 'tab-nav-popover' });
  const back = mkMiniEl('button', { id: 'tab-nav-back' });
  const fwd = mkMiniEl('button', { id: 'tab-nav-forward' });
  const pos = mkMiniEl('span', { id: 'tab-nav-position' });
  const crumbWrap = mkMiniEl('div', { id: 'tab-nav-breadcrumb' });
  const crumbBtn = mkMiniEl('button', { className: 'tab-nav-crumb', attrs: { 'data-ws-id': 'main' } });
  crumbWrap.appendChild(crumbBtn);
  const searchInput = mkMiniEl('input', { id: 'tab-nav-search-input' });
  const searchResults = mkMiniEl('div', { id: 'tab-nav-search-results' });
  const resBtn = mkMiniEl('button', { className: 'tab-nav-search-result', attrs: { 'data-tab-nav-search-ws-id': 'ws2' } });
  searchResults.appendChild(resBtn);
  pop.appendChild(back); pop.appendChild(fwd); pop.appendChild(pos);
  pop.appendChild(crumbWrap); pop.appendChild(searchInput); pop.appendChild(searchResults);

  const actions = ['collapse-all', 'expand-all', 'toggle-inactive', 'toggle-datapack-badges', 'create-group', 'collapse-groups', 'expand-groups', 'toggle-hidden-groups', 'toggle-sort-mode', 'toggle-order-mode', 'reset-order'];
  const actionBtns = actions.map((a) => {
    const b = mkMiniEl('button', { attrs: { 'data-tab-nav-action': a, ...(a === 'toggle-inactive' ? { 'data-tab-nav-hover-preview': '1' } : {}) } });
    pop.appendChild(b);
    return b;
  });

  const pSb = {
    Math, String,
    setTimeout: (fn) => { fn(); return 1; },
    clearTimeout: () => {},
    config: { activeWorkspace: 'main' },
    switchWorkspace: (id) => calls.push('switch:' + id),
    EveSidebarRuntime: { isHoverRevealActive: () => true },
    document: {
      readyState: 'complete', body,
      createElement: () => pop,
      getElementById: (id) => (id === 'sidebar-toggle-btn' ? toggleBtn : null),
      addEventListener: (e, fn) => { (docListeners[e] ||= []).push(fn); },
    },
    EveTabNavRuntime: {
      sharedReady: true, DEFAULT_ICON: 'F',
      state: { history: ['main', 'ws2'], historyIndex: 1, popoverEl: null, hideTimeout: null, searchResultsCache: [] },
      goBack: () => calls.push('back'), goForward: () => calls.push('fwd'),
      canGoBack: () => true, canGoForward: () => false,
      hookSwitchWorkspace: () => calls.push('hook'),
      escHtml: (s) => String(s),
      buildBreadcrumbPath: () => [{ id: 'main', name: 'Main' }, { id: 'ws2', name: 'Two' }],
      updateSidebarActionLabels: () => calls.push('labels'),
      getWorkspaceSearchResults: (q) => (q === 'two' ? [{ id: 'ws2', name: 'Two', depth: 1, depthLabelText: 'Sub-tab', pathText: 'Main > Two', groupName: 'G', inactive: false }] : []),
      collapseAllTabs: () => calls.push('collapse-all'), expandAllTabs: () => calls.push('expand-all'),
      toggleShowInactiveTabs: () => calls.push('toggle-inactive'), toggleShowSidebarDatapackBadges: () => calls.push('toggle-badges'),
      createSidebarGroup: () => calls.push('create-group'), collapseAllGroups: () => calls.push('collapse-groups'),
      expandAllGroups: () => calls.push('expand-groups'), toggleShowHiddenGroups: () => calls.push('toggle-hidden'),
      toggleSidebarSortMode: () => calls.push('sort'), toggleSidebarOrderMode: () => calls.push('order'),
      resetManualSidebarOrder: () => calls.push('reset'),
      beginSidebarHoverPreview: (a) => calls.push('preview:' + a),
      endSidebarHoverPreview: () => calls.push('previewEnd'),
    },
  };
  runScriptVm('js/modules/ui/tab-nav-history.popover.js', pSb);
  toggleBtn.emit('mouseenter');
  assert.equal(pop.classList.contains('is-visible'), true);
  back.click(); fwd.click(); crumbBtn.click();
  searchInput.value = 'two'; searchInput.emit('input');
  assert.match(searchResults.innerHTML, /Two/);
  searchInput.emit('keydown', { key: 'Enter' });
  pop.emit('click', { target: resBtn });
  searchInput.emit('keydown', { key: 'Escape' });
  for (const b of actionBtns) pop.emit('click', { target: b });
  pop.emit('mouseover', { target: actionBtns[2] });
  pop.emit('mouseout', { target: actionBtns[2], relatedTarget: null });
  pop.emit('mouseenter'); pop.emit('mouseleave');
  docListeners.keydown[0]({ altKey: true, key: 'ArrowLeft', preventDefault() {} });
  docListeners.keydown[0]({ altKey: true, key: 'ArrowRight', preventDefault() {} });
  assert.ok(calls.includes('switch:ws2') && calls.includes('reset') && calls.includes('previewEnd'));
});

test('Modular state sync capture worker hashing & fallback, plus WatchFusion youtube diagnostic metric script', async () => {
  // 1) modular-state-sync.capture.worker.js
  const wSb = {
    Map, Set, Array, Object, Math, Number, String, Error, TypeError, Promise, JSON,
    ArrayBuffer, Uint8Array, TextEncoder, TextDecoder,
    setTimeout, clearTimeout,
    EveModularCaptureCodec: { hashParts: (m) => `inline:${m.size}` },
  };
  runScriptVm('js/modules/features/modular-state-sync/modular-state-sync.capture.worker.js', wSb);
  const wApi = wSb.EveModularCaptureWorker;
  // Inline fallback when no WorkerCtor
  const inlineClient = wApi.create({ WorkerCtor: null });
  assert.equal(await inlineClient.hashParts(new Map([['a', '{"x":1}']])), 'inline:1');
  assert.equal(inlineClient.stats().fallbacks, 1);

  // Real workerMain code executed via custom workerFactory
  const factoryClient = wApi.create({
    workerFactory: (src) => {
      const workerSelf = { postMessage: (data) => fakeWorker.onmessage?.({ data }) };
      const fakeWorker = {
        onmessage: null, onerror: null, onmessageerror: null, terminated: false,
        terminate() { this.terminated = true; },
        postMessage(data) { workerSelf.onmessage?.({ data }); },
      };
      const wCtx = { self: workerSelf, Map, Set, Array, Object, Math, String, Number, TypeError, JSON, ArrayBuffer, Uint8Array, TextDecoder };
      vm.createContext(wCtx);
      vm.runInContext(src, wCtx);
      return fakeWorker;
    },
  });
  const h1 = await factoryClient.hashParts(new Map([
    ['bookmarks', JSON.stringify({ list: [1, true, false, null, 'a'], date: 'volatile1' })],
    ['lastUpdated', '"ignored"'],
  ]));
  const h2 = await factoryClient.hashParts(new Map([
    ['bookmarks', JSON.stringify({ list: [1, true, false, null, 'a'], date: 'volatile2' })],
    ['lastUpdated', '"different"'],
  ]));
  assert.equal(h1, h2); // volatile keys ignored!
  assert.match(h1, /^sections-v1:[0-9a-f]{16}$/);
  assert.ok(factoryClient.stats().completed === 2 && factoryClient.stats().transferredBytes > 0);
  await assert.rejects(() => factoryClient.hashParts('not-a-map'), TypeError);
  factoryClient.destroy();
  assert.equal(factoryClient.stats().mode, 'destroyed');

  // 2) tools/WatchFusion/scripts/diagnose-watchfusion-youtube.cjs (mocked Playwright; zero network/browser!)
  let sampleIdx = 0;
  const times = [1.0, 1.01, 2.5];
  const fakeEnv = {
    document: { querySelector: () => ({ textContent: 'Ready', src: 'https://yt' }) },
    performance: { now: () => sampleIdx * 250 },
    PerformanceObserver: class { constructor(cb) { this.cb = cb; } observe() { this.cb({ getEntries: () => [{ startTime: 1, duration: 60 }] }); } },
    setInterval: (fn) => { fn(); sampleIdx = 1; fn(); sampleIdx = 2; fn(); return 42; },
    clearInterval: () => {},
    render: () => 'r', ensurePlayer: () => 'e',
    roomId: 'R1', state: { source: { id: 'ds3sGeb8pK0' } }, ytPlayerReady: true,
    watchFusionLinkedTab: { active: () => false },
    ytPlayer: {
      playVideo() {}, pauseVideo() {}, seekTo() {}, cueVideoById() {}, loadVideoById() {}, setPlaybackRate() {},
      getPlayerState: () => 1,
      getCurrentTime: () => times[Math.min(sampleIdx, times.length - 1)],
      getVideoLoadedFraction: () => 0.5,
      getVideoData: () => ({ video_id: 'ds3sGeb8pK0' }),
    },
  };
  let logged = '';
  const fakePage = {
    on: (ev, cb) => { if (ev === 'console') cb({ type: () => 'error', text: () => 'e1' }); if (ev === 'requestfailed') cb({ url: () => 'http://x', failure: () => ({ errorText: 'aborted' }) }); },
    goto: async () => {},
    locator: () => ({ fill: async () => {}, click: async () => {} }),
    waitForFunction: async (fn) => { const g = Object.assign({}, globalThis, fakeEnv); assert.equal(vm.runInNewContext(`(${fn})()`, g), true); },
    waitForTimeout: async () => {},
    screenshot: async () => {},
    evaluate: async (fn) => vm.runInNewContext(`(${fn})()`, fakeEnv),
  };
  const fakePw = { chromium: { launch: async () => ({ newPage: async () => fakePage, close: async () => {} }) } };
  const diagSb = {
    require: (m) => (m === 'playwright' ? fakePw : require(m)),
    process: { exitCode: 0 },
    console: { log: (s) => { logged = String(s); }, error: () => {} },
    JSON,
  };
  const diagPath = path.join(ROOT, 'tools/WatchFusion/scripts/diagnose-watchfusion-youtube.cjs');
  vm.createContext(diagSb);
  vm.runInContext(fs.readFileSync(diagPath, 'utf8'), diagSb, { filename: diagPath });
  await new Promise((r) => setTimeout(r, 25));
  const parsed = JSON.parse(logged);
  assert.equal(parsed.result.playingSamples, 2);
  assert.equal(parsed.result.stalledPlayingSamples, 1);
  assert.equal(parsed.result.longTasks.length, 1);
});
