'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function loadScript(relPath, sandbox) {
  const full = path.join(ROOT, relPath);
  const code = fs.readFileSync(full, 'utf8');
  sandbox.globalThis = sandbox;
  sandbox.window = sandbox;
  sandbox.console = { log() {}, warn() {}, error() {}, group() {}, groupEnd() {} };
  vm.createContext(sandbox);
  vm.runInContext(code, sandbox, { filename: full });
  return sandbox;
}

function mkNode(tag = 'div', id = '') {
  const classes = new Set();
  const listeners = {};
  const node = {
    tagName: tag.toUpperCase(), id, innerHTML: '', textContent: '', value: '', href: '',
    style: {}, children: [], parentNode: null,
    get className() { return [...classes].join(' '); },
    set className(v) { classes.clear(); String(v || '').split(/\s+/).filter(Boolean).forEach((c) => classes.add(c)); },
    classList: { add: (c) => classes.add(c), remove: (c) => classes.delete(c), contains: (c) => classes.has(c) },
    addEventListener: (e, fn) => { (listeners[e] ||= []).push(fn); },
    emit: (e, ev = {}) => (listeners[e] || []).forEach((fn) => fn(ev)),
    appendChild: (c) => { c.parentNode = node; node.children.push(c); return c; },
    removeChild: (c) => { node.children = node.children.filter((x) => x !== c); c.parentNode = null; },
    remove: () => { node._removed = true; },
    closest: (sel) => { let cur = node; while (cur) { if (sel === '#' + cur.id || (sel.startsWith('.') && cur.classList.contains(sel.slice(1)))) return cur; cur = cur.parentNode; } return null; },
    querySelector: (sel) => node.children.find((c) => (sel.startsWith('.') ? c.classList.contains(sel.slice(1)) : c.id === sel.slice(1))) || null,
  };
  return node;
}

test('Scraper pfd-cse-monitoring fixes anchor-parent bug and recovers hidden errors & empty CSE freezes', () => {
  const docListeners = {};
  const body = mkNode('body');
  const box = mkNode('div', 'google-searchbox-container');
  const res = mkNode('div', 'google-results-container');
  body.appendChild(box);
  body.appendChild(res);
  const timers = [];
  const sb = {
    Date,
    location: { href: 'http://127.0.0.1/page' },
    setTimeout: (fn) => { timers.push(fn); return timers.length; },
    GoogleCSEEmbedded: { _initialized: true, _defaultQuery: 'naruto' },
    document: {
      body,
      addEventListener: (e, fn) => { (docListeners[e] ||= []).push(fn); },
      getElementById: (id) => (id === 'google-searchbox-container' ? box : id === 'google-results-container' ? res : body.children.find((c) => c.id === id) || null),
      createElement: (t) => mkNode(t),
    },
  };
  loadScript('js/modules/features/scraper/utils/page-freeze/detector-components/pfd-cse-monitoring.js', sb);
  let recovered = 0;
  const host = {
    Monitoring: sb.PageFreezeCSE.Monitoring,
    _state: { knownFreezePatterns: { googleCse: { detected: true, lastRecoveryTime: 0 } } },
    _checkForGoogleCSEIssues: () => sb.PageFreezeCSE.Monitoring._checkForGoogleCSEIssues.call(host),
    _recoverFromGoogleCSEFreeze: () => { recovered += 1; },
  };
  sb.PageFreezeCSE.Monitoring._setupGoogleCSEMonitoring.call(host);
  sb.PageFreezeCSE.Monitoring._monitorNavigationBlocking.call(host);

  // Input resets detected flag
  box.emit('input', {});
  assert.equal(host._state.knownFreezePatterns.googleCse.detected, false);

  // Submit schedules check -> triggers freeze recovery when results empty
  const form = mkNode('form'); form.className = 'gsc-search-box';
  docListeners.submit[0]({ target: form });
  timers.shift()();
  assert.equal(recovered, 1);

  // Hidden error text adds recovery button
  res.innerHTML = '<span>request failed</span>';
  res.textContent = 'request failed';
  host._checkForGoogleCSEIssues();
  const btn = sb.document.getElementById('cse-recovery-button');
  assert.ok(btn);
  btn.onclick();
  assert.equal(recovered, 2);

  // Regression: direct <a class="gs-title"> with parentNode === null must NOT crash and MUST navigate!
  const detachedAnchor = mkNode('a');
  detachedAnchor.className = 'gs-title';
  detachedAnchor.href = 'https://wiki.example/article';
  docListeners.click[0]({ target: detachedAnchor });
  timers.shift()();
  assert.equal(sb.location.href, 'https://wiki.example/article');
});

test('Scraper dr-events escapes error HTML and wires search/fandom/add handlers', async () => {
  const els = {
    searchBtn: mkNode('button', 'searchBtn'),
    searchInput: mkNode('input', 'searchInput'),
    searchWikisBtn: mkNode('button', 'searchWikisBtn'),
    discoveryInput: mkNode('input', 'discoveryInput'),
    'loading-indicator': mkNode('div', 'loading-indicator'),
    discoveryResults: mkNode('div', 'discoveryResults'),
    addWikiBtn: mkNode('button', 'addWikiBtn'),
    addFandomBtn: mkNode('button', 'addFandomBtn'),
  };
  const alerts = [], calls = [];
  const sb = {
    document: { getElementById: (id) => els[id] || null },
    alert: (m) => alerts.push(m),
    ModuleRegistry: { register: (n) => calls.push('reg:' + n) },
  };
  loadScript('js/modules/features/scraper/ui/direct-renderer/components/dr-events.js', sb);
  sb.DREvents.init().setupDirectEventHandlers();

  els.searchInput.value = 'one piece';
  els.searchBtn.onclick();
  assert.equal(alerts.at(-1), 'Search function not available');
  sb.searchContent = (q) => calls.push('search:' + q);
  els.searchBtn.onclick();
  assert.equal(calls.at(-1), 'search:one piece');

  // Empty discovery input alerts
  els.searchWikisBtn.onclick();
  assert.equal(alerts.at(-1), 'Please enter a search term');

  // Regression: XSS payload in rejected FandomDiscovery error must be HTML-escaped
  els.discoveryInput.value = 'bleach';
  sb.FandomDiscovery = { searchFandom: async () => { throw new Error('<img src=x onerror=alert(1)>'); } };
  els.searchWikisBtn.onclick();
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(els.discoveryResults.innerHTML.includes('<img'), false);
  assert.equal(els.discoveryResults.innerHTML.includes('&lt;img'), true);
  assert.equal(els['loading-indicator'].style.display, 'none');

  // FandomDiscovery happy path
  sb.FandomDiscovery = { searchFandom: async () => [{ name: 'bleach' }], displayResults: (r) => calls.push('disp:' + r.length) };
  els.searchWikisBtn.onclick();
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(calls.at(-1), 'disp:1');

  // Fallback directSearchFandom success & error escaping
  delete sb.FandomDiscovery;
  sb.directSearchFandom = async () => [{ id: 1 }, { id: 2 }];
  els.searchWikisBtn.onclick();
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(els.discoveryResults.innerHTML, 'Found 2 results');
  sb.directSearchFandom = async () => { throw new Error('<b>bad</b>'); };
  els.searchWikisBtn.onclick();
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(els.discoveryResults.innerHTML.includes('&lt;b&gt;bad&lt;/b&gt;'), true);

  // Add buttons missing vs present
  els.addWikiBtn.onclick();
  els.addFandomBtn.onclick();
  sb.directAddWikiEntry = () => calls.push('addWiki');
  sb.directAddFandomDomain = () => calls.push('addFandom');
  els.addWikiBtn.onclick();
  els.addFandomBtn.onclick();
  assert.equal(calls.includes('addWiki') && calls.includes('addFandom'), true);
});

test('Scraper cse-results, ui-core.feedback, wur-categories, and ef-core contracts', () => {
  // 1) cse-results.js
  const box = mkNode('div', 'sb'), res = mkNode('div', 'rc'), stale = mkNode('div');
  const execs = [], uiErrs = [], timers = [];
  let goCalls = 0, navSetups = 0;
  const cseSb = {
    setTimeout: (fn) => timers.push(fn),
    document: {
      querySelectorAll: () => [stale],
      getElementById: (id) => (id === 'sb' ? box : id === 'rc' ? res : null),
    },
    CSEUtils: { ensureContainersExist: () => {} },
    CSEHandlers: { setupNavigationPreventers: () => { navSetups += 1; } },
    UI: { showErrorInMonitor: (m) => uiErrs.push(m) },
    google: {
      search: {
        cse: {
          element: {
            go: () => { goCalls += 1; },
            getElement: (n) => (n === 'gsearch' && execs.length === 0 ? { execute: (q) => execs.push('g:' + q) } : null),
            getAllElements: () => (execs.length === 1 ? { alt: { execute: (q) => execs.push('a:' + q) } } : {}),
          },
        },
      },
    },
  };
  loadScript('js/modules/features/scraper/search/google-cse/cse-results.js', cseSb);
  const cfg = { containerIds: { searchBoxId: 'sb', resultsContainerId: 'rc' }, preventNavigation: true };
  assert.equal(cseSb.CSEResults.hasRendered(), false);
  cseSb.CSEResults.renderCSE(cfg);
  assert.equal(cseSb.CSEResults.hasRendered(), true);
  assert.equal(goCalls, 1);
  assert.equal(stale._removed, true);
  timers.shift()();
  assert.equal(navSetups, 1);
  cseSb.CSEResults.executeSearch('q1');
  cseSb.CSEResults.executeSearch('q2');
  assert.deepEqual(execs, ['g:q1', 'a:q2']);
  let retried = 0;
  cseSb.CSEResults.executeSearch('q3', 0, () => { retried += 1; });
  timers.shift()();
  assert.equal(retried, 1);
  cseSb.CSEResults.executeSearch('q4', 3);
  assert.equal(uiErrs.length, 1);
  cseSb.CSEResults.resetRenderState();
  assert.equal(cseSb.CSEResults.hasRendered(), false);

  // 2) ui-core.feedback.js
  const errEl = mkNode('div', 'errorDisplay');
  const fBody = mkNode('body');
  const fTimers = [], fCalls = [];
  const fbSb = {
    setTimeout: (fn) => fTimers.push(fn),
    document: {
      body: fBody,
      getElementById: (id) => (id === 'errorDisplay' ? errEl : null),
      querySelector: (s) => fBody.querySelector(s),
      createElement: (t) => mkNode(t),
    },
    LoadingIndicator: {
      toggleCompactMode: () => fCalls.push('compact'),
      updateEnhanced: (a, b) => fCalls.push(`enh:${a}:${b}`),
      showErrorInMonitor: (m) => fCalls.push('err:' + m),
      update: (s, m) => fCalls.push(`upd:${s}:${m}`),
    },
    DiscoveryRenderer: {
      displayFandomResults: () => fCalls.push('fandom'),
      displayWikiResults: () => fCalls.push('wiki'),
    },
  };
  loadScript('js/modules/features/scraper/ui/core/ui-core.feedback.js', fbSb);
  const fb = fbSb.UICoreModules.createFeedbackHelpers();
  assert.equal(fb.showError('Boom'), true);
  assert.equal(errEl.style.display, 'block');
  fTimers.shift()();
  assert.equal(errEl.style.display, 'none');
  assert.equal(fb.stripHtml('<b>hi</b>'), 'hi');
  assert.equal(fb.cleanHtmlSnippet('<i>ok</i>'), 'ok');
  fb.showNotification('First', 'info', 100);
  fb.showNotification('Second', 'warn', 100);
  while (fTimers.length) fTimers.shift()();
  fbSb.ToastNotification = { show: (m) => fCalls.push('toast:' + m) };
  fb.showNotification('Toasted');
  fb.toggleLoadingIndicator();
  fb.updateLoadingIndicatorEnhanced(true, 'Go', {});
  fb.showErrorInMonitor('M');
  fb.updateLoadingIndicator(true, 'x', 'Wait');
  fb.displayDiscoveryResults([], 'q', {});
  fb.displayWikiDiscoveryResults([], 'q', {}, []);
  assert.ok(fCalls.includes('toast:Toasted') && fCalls.includes('wiki') && fCalls.includes('fandom'));

  // 3) wur-categories.js
  const opened = [], catEvents = [];
  const listEl = mkNode('ul');
  const wurSb = {
    encodeURIComponent,
    document: { createElement: (t) => mkNode(t) },
    open: (u) => opened.push(u),
  };
  loadScript('js/modules/features/scraper/wiki/wiki-ui-renderer/wur-categories.js', wurSb);
  wurSb.WikiUIRenderer.renderWikiCategoryList([], listEl, {}, {});
  assert.match(listEl.innerHTML, /No categories/);
  wurSb.WikiUIRenderer.getCategoryCacheStatus = () => '<span>Cached</span>';
  wurSb.WikiUIRenderer.renderWikiCategoryList([{ category: 'Anime', name: 'Anime' }], listEl, {}, {
    onVisit: (u) => catEvents.push('visit:' + u),
    onViewCache: (c) => catEvents.push('cache:' + c),
    onRemove: (c) => catEvents.push('del:' + c),
  });
  const li = listEl.children[0];
  li.children[0].onclick({ target: { tagName: 'DIV' } });
  li.children[1].children.forEach((b) => b.onclick({ stopPropagation() {} }));
  assert.equal(opened.length, 1);
  assert.equal(catEvents.length, 3);

  // 4) ef-core.js
  const ls = new Map();
  const efSb = {
    localStorage: { getItem: (k) => (ls.has(k) ? ls.get(k) : null), setItem: (k, v) => ls.set(k, v), removeItem: (k) => ls.delete(k) },
    ModuleRegistry: { register: () => {} },
  };
  loadScript('js/modules/features/scraper/core/emergency-fallbacks/components/ef-core.js', efSb);
  efSb.EmergencyFallbacksCore.init();
  // Must NOT install before __eveAllScriptsLoaded === true
  efSb.EmergencyFallbacksCore._ensureStorageManager();
  assert.equal(efSb.StorageManager, undefined);
  efSb.__eveAllScriptsLoaded = true;
  efSb.EmergencyFallbacksCore._ensureStorageManager();
  assert.equal(efSb.StorageManager.set('k', { a: 1 }), true);
  assert.deepEqual({ ...efSb.StorageManager.get('k', null) }, { a: 1 });
  assert.equal(efSb.StorageManager.remove('k'), true);
  assert.equal(efSb.StorageManager.get('k', 'def'), 'def');

  efSb.EmergencyFallbacksCore._ensureEventBus();
  const got = [];
  const fn = (d) => got.push(d);
  efSb.EventBus.subscribe('ev', fn);
  efSb.EventBus.on('ev', () => { throw Error('bad cb'); });
  efSb.EventBus.init(); // re-init preserves listeners
  efSb.EventBus.publish('ev', 42);
  assert.deepEqual(got, [42]);
  efSb.EventBus.unsubscribe('ev', fn);
  efSb.EventBus.off('ev');
});

test('Scraper popup-viewer, popup-manager, module-utilities, discovery, search-manager, and module-debugger facades', async () => {
  const trace = [];
  const pvSb = {
    open: (u) => trace.push('open:' + u),
    PVUI: {
      toggleDataPopup: (v) => trace.push('data:' + v), updateWikiTitle: (t) => trace.push('wtitle:' + t),
      updateDataTitle: (t) => trace.push('dtitle:' + t), toggleWikiPopup: (v) => trace.push('wiki:' + v),
      setDataContentVisibility() {}, setDataFrameVisibility() {},
    },
    PVLoader: {
      loadWikiUrl: (u) => trace.push('load:' + u), clearWikiUrl: () => trace.push('clearW'), clearDataUrl: () => trace.push('clearD'),
      showCachedContent: (d) => trace.push('cache:' + d), showWikiCachedContent: (t) => trace.push('wcache:' + t), renderCategoryCache: (c) => trace.push('ccache:' + c),
    },
    PVState: { addToHistory: () => trace.push('pvHist'), renderState: (s) => trace.push('render:' + s.type) },
    PopupHistory: {
      _popupHistory: [], _currentHistoryIndex: 0, addToHistory: () => trace.push('histAdd'), resetHistory: () => trace.push('histReset'),
      updateNavigationButtons: () => trace.push('navUpd'), navigatePopupHistory: () => trace.push('nav'), navigatePopupBack: () => trace.push('back'),
      navigatePopupForward: () => trace.push('fwd'), getCurrentHistoryState: () => ({ ok: true }), canGoBack: () => true, canGoForward: () => false,
    },
    PopupConfirmation: { showConfirmation: async (m) => m === 'yes', closeConfirmation: () => trace.push('closeConf') },
    ModuleRegistry: { register() {}, isRegistered: () => false, hasModule: () => true, modules: {} },
    document: { getElementById: () => null, addEventListener() {} }, confirm: () => true,
  };
  loadScript('js/modules/features/scraper/ui/popup-manager/components/popup-viewer.js', pvSb);
  loadScript('js/modules/features/scraper/ui/popup-manager/popup-manager.js', pvSb);
  pvSb.PopupManager.init();
  assert.equal(pvSb.PopupManager.openPopup('https://a.test', 'A'), true);
  pvSb.PopupManager.openPopupFromCache('https://b.test', 'B'); pvSb.PopupManager.viewCachedData('dom');
  pvSb.PopupManager.viewWikiCachedData('Entry'); pvSb.PopupManager.viewCategoryCachedData('Cat', 'CatName');
  pvSb.PopupViewer.renderState({ type: 'page' }); pvSb.PopupManager.closePopup(); pvSb.PopupManager.closeDataPopup();
  assert.equal(await pvSb.PopupManager.showConfirmation('yes'), true); pvSb.PopupManager.closeConfirmation(true);
  pvSb.PopupManager._addToHistory({}); pvSb.PopupManager.navigatePopupHistory(-1); pvSb.PopupManager.navigatePopupBack();
  pvSb.PopupManager.navigatePopupForward(); pvSb.PopupManager.updateNavigationButtons();
  assert.equal(pvSb.PopupManager.canGoBack(), true); assert.equal(pvSb.PopupManager.canGoForward(), false);
  assert.equal(pvSb.PopupManager.getCurrentHistoryState().ok, true);
  pvSb.PopupManager._popupHistory = [1]; pvSb.PopupManager._currentHistoryIndex = 0; assert.equal(pvSb.PopupManager._popupHistory.length, 1);

  // ModuleUtilities, Discovery, SearchManager, ModuleDebugger
  const muSb = {
    encodeURIComponent,
    setTimeout: (fn) => fn(),
    document: { addEventListener: () => {}, getElementById: () => mkNode('div') },
    addEventListener: () => {},
    StorageManager: { init() {}, version: '1.0' },
    DirectRenderer: {
      performAutoRepair() {}, ensureWikiListsRendered() {}, renderListsDirect() {},
      renderWikiEntriesDirect() {}, renderFandomDomainsDirect() {}, verifyUIVisibility() {},
      setupDirectEventHandlers() {}, setupDirectTabSwitching() {},
    },
    EmergencyFallbacks: { ensureCriticalFunctionality() {} },
    DOMUtils: { safeId: (s) => 'id_' + s, toggleSnippet() {}, toggleCategories() {}, checkOverflow: () => true, updateViewMoreButtons() {}, initViewMoreResizeListener() {} },
    ContentInferrer: {
      inferContentTypeFromTitle: () => 'manga', inferContentTypeFromCategories: () => 'novel',
      inferCategoriesAndType: () => ({ inferredContentType: 'a', inferredCategories: [] }),
      filterResults: (r) => r, getContentTypeIcon: () => 'M', createSnippet: (t) => t,
    },
    PopularWikis: { init() { this._initialized = true; } },
    DiscoverySearchOrchestrator: { searchForRealFandomWikis: async () => [{ n: 1 }], findMatchingPopularWikis: () => [{ n: 2 }] },
    DiscoveryDomains: { validateFandomCommunity: async () => true, checkDomainExists: (_d, cb) => cb(true), generatePotentialDomains: () => ['a.fandom.com'], formatFandomDomain: (s) => s + '.fandom.com' },
    DiscoveryLogic: { getSpecialVariations: () => ['v1'], sortWikiResults: (r) => r, cleanHtmlSnippet: (h) => h.replace(/<[^>]+>/g, '') },
    FandomAPI: { getWikiArticles: async () => ['art1'] },
    SearchUIHandler: { init() {} },
    SearchCoordinator: { retryLastSearch: () => 'retried', performContentSearch: async () => ['r'], _searchManagedWikipedia: async () => ['w'], _searchManagedFandom: async () => ['f'], isEffectivelyCached: () => true },
    SearchHandlers: { _handleMainSearch() {}, handleSearchButtonClick() {}, _handleSearchSubmit() {} },
    SearchOptions: { getOptions: () => ({ opt: 1 }), getGlobalOptions: () => ({ g: 1 }) },
    SearchDiscoveryBroker: { searchFandomCommunities() {}, fetchWikipediaThumbnails: async (r) => r, discoverWikipediaArticles() {} },
    SearchEnhancer: { _performGoogleSearch() {}, _displayBasicResults() {}, enhanceResultsWithWebData: async (r) => r },
    ThumbnailLoader: { loadFandomThumbnails: () => 'loaded' },
  };
  loadScript('js/modules/features/scraper/core/module-system/module-utilities.js', muSb);
  loadScript('js/modules/features/scraper/discovery/system/discovery.js', muSb);
  loadScript('js/modules/features/scraper/features/search-manager/search-manager.js', muSb);
  loadScript('js/modules/features/scraper/helpers/module-debugger.js', muSb);

  muSb.ModuleUtilities.init();
  muSb.ModuleUtilities.updateLoadingStatus('Loading');
  muSb.ModuleUtilities.forceInitializeAllModules();
  muSb.ModuleUtilities.ensureCriticalFunctionality();
  muSb.ModuleUtilities.performAutoRepair();
  muSb.ModuleUtilities.ensureWikiListsRendered();
  muSb.ModuleUtilities.renderListsDirect();
  muSb.ModuleUtilities.renderWikiEntriesDirect();
  muSb.ModuleUtilities.renderFandomDomainsDirect();
  muSb.ModuleUtilities.verifyUIVisibility();
  muSb.ModuleUtilities.setupDirectEventHandlers();
  muSb.ModuleUtilities.setupDirectTabSwitching();
  assert.equal(muSb.ModuleUtilities.safeId('x'), 'id_x');
  assert.equal(muSb.ModuleUtilities.inferContentTypeFromTitle('a', 'b'), 'manga');
  assert.equal(muSb.ModuleUtilities.getContentTypeIcon('x'), 'M');

  muSb.Discovery.init();
  assert.equal((await muSb.Discovery.searchForRealFandomWikis('a')).length, 1);
  assert.equal(await muSb.Discovery.validateFandomCommunity('a.fandom.com'), true);
  let exists = false;
  muSb.Discovery.checkDomainExists('a', (v) => { exists = v; });
  assert.equal(exists, true);
  assert.equal(muSb.Discovery.formatFandomDomain('naruto'), 'naruto.fandom.com');
  assert.equal(muSb.Discovery.cleanHtmlSnippet('<b>x</b>'), 'x');
  assert.deepEqual([...(await muSb.Discovery.getWikiArticles('a'))], ['art1']);
  assert.equal(muSb.Discovery.findMatchingPopularWikis('a', []).length, 1);

  muSb.SearchManager.init();
  assert.equal(muSb.retryLastSearch(true), 'retried');
  assert.equal((await muSb.SearchManager.performSearch('q')).length, 1);
  assert.equal(muSb.SearchManager.isEffectivelyCached('d', 'q'), true);
  assert.equal(muSb.loadFandomThumbnails([], '#c'), 'loaded');
  muSb.SearchManager.searchFandomCommunities('q');
  muSb.SearchManager.discoverWikipediaArticles('q');
  await muSb.SearchManager.fetchWikipediaThumbnails([]);
  await muSb.SearchManager.enhanceResultsWithWebData([], 'q');

  const regStatus = muSb.ModuleDebugger.fixModuleRegistry({ quiet: true });
  assert.ok(regStatus.total >= 2);
  assert.equal(muSb.ModuleDebugger.reregisterModule('StorageManager'), true);
  assert.equal(muSb.ModuleDebugger.reregisterModule('NonExistentMod'), false);
});
