'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const SCRAPER = path.join(ROOT, 'js/modules/features/scraper');

function makeSandbox(extra = {}) {
    const sb = {
        window: null,
        console: { log() {}, info() {}, warn() {}, error() {} },
        Object, Array, Set, Map, String, Number, Boolean, Math, Date, JSON, Promise, Error, RegExp,
        setTimeout: (fn) => { fn(); return 1; },
        clearTimeout: () => {},
        ...extra
    };
    sb.window = sb;
    vm.createContext(sb);
    return sb;
}

function loadScraper(sb, rel) {
    const full = path.join(SCRAPER, rel);
    vm.runInContext(fs.readFileSync(full, 'utf8'), sb, { filename: full });
}

test('CacheFandom loads snapshots, clears domain/all caches, views index fallbacks, and updates domains', async () => {
    const toasts = [], clearedPrefixes = [], displayed = [], saved = [], updatedDomains = [];
    let refreshed = 0, listUpdated = 0, storeSaved = 0;
    const wikiStore = { searchResults: { 'naruto.fandom.com': { items: [1, 2] } } };
    const cacheIndex = {
        'naruto.fandom.com': { updatedAt: '2026-12-01', itemCount: 2 },
        'bleach.fandom.com': { updatedAt: '2026-12-02', itemCount: 5, sampleTitles: ['Ichigo'] }
    };

    const sb = makeSandbox({
        currentCategoryCtx: 'Anime',
        CacheCore: {
            wikiDataStore: wikiStore,
            init: () => {},
            saveWikiDataStore: () => { storeSaved++; },
            clearInternalApiCache: (p) => clearedPrefixes.push(p)
        },
        StorageManager: {
            loadDataAsync: async (key) => (key === 'fandomCacheIndex' ? cacheIndex : {}),
            saveData: (k, v) => saved.push({ k, v }),
            loadHeavyData: async () => wikiStore
        },
        CacheUI: {
            showToast: (msg, kind) => toasts.push({ msg, kind }),
            displayCachedData: (data, name) => displayed.push({ data, name })
        },
        WikiManager: {
            fandomDomains: [
                { domain: 'naruto.fandom.com', name: 'Naruto Wiki' },
                { domain: 'bleach.fandom.com', name: 'Bleach Wiki' }
            ],
            refreshCacheStores: () => { refreshed++; },
            updateFandomCacheStatus: async (d) => updatedDomains.push(d)
        },
        updateFandomDomainList: () => { listUpdated++; }
    });
    loadScraper(sb, 'storage/cache-fandom.js');

    const cf = sb.CacheFandom.init();
    assert.equal(cf._resolveContext(), 'Anime');
    assert.equal(cf._resolveWikiName('naruto.fandom.com'), 'Naruto Wiki');

    // View direct domain data merges lastUpdate from index.
    await cf.viewFandomCachedData('naruto.fandom.com');
    assert.equal(displayed[0].name, 'Naruto Wiki');
    assert.equal(displayed[0].data.lastUpdate, '2026-12-01');

    // View index-only domain synthesizes summary display.
    await cf.viewFandomCachedData('bleach.fandom.com');
    assert.equal(displayed[1].name, 'Bleach Wiki');
    assert.equal(displayed[1].data.summary.itemCount, 5);

    // Unknown domain emits warning toast.
    await cf.viewFandomCachedData('unknown.fandom.com');
    assert.equal(toasts.some((t) => t.kind === 'warning'), true);

    // Clear single domain removes searchResults + index entry + internal API cache.
    cf.clearFandomCache('naruto.fandom.com');
    await new Promise((r) => setImmediate(r));
    assert.equal('naruto.fandom.com' in wikiStore.searchResults, false);
    assert.equal(clearedPrefixes.includes('fandom_naruto.fandom.com_'), true);
    assert.equal(storeSaved, 1);
    assert.equal(refreshed, 1);
    assert.equal(listUpdated, 1);

    // Update all domains invokes progress callback and WikiManager updater.
    const progress = [];
    const updatedCount = await cf.updateAllFandomDomains((cur, tot, label) => progress.push(`${cur}/${tot}:${label}`));
    assert.equal(updatedCount, 2);
    assert.deepEqual(updatedDomains, ['naruto.fandom.com', 'bleach.fandom.com']);
    assert.equal(progress[0], '1/2:Naruto Wiki');

    // Clear all resets store and index.
    await cf.clearAllFandomCaches();
    assert.deepEqual({ ...wikiStore.searchResults }, {});
    assert.equal(clearedPrefixes.includes('fandom_'), true);
});

test('handleForceReloadClick suppresses known module-registration noise and invokes ForceReload.reload', () => {
    const classes = new Set();
    const appended = [];
    let blockedDialogs = 0, hiddenDialogs = 0, reloaded = 0, manualReloads = 0;
    const errorDisplay = { style: { display: 'block' }, textContent: 'old err' };
    const sb = makeSandbox({
        ModuleErrorInterceptor: {
            blockNativeErrorDialogs: () => { blockedDialogs++; },
            hideErrorDialogs: () => { hiddenDialogs++; }
        },
        ForceReload: { reload: () => { reloaded++; return true; } },
        alert: () => {},
        confirm: () => true,
        stop: () => {},
        location: { reload: () => { manualReloads++; } },
        document: {
            getElementById: (id) => (id === 'errorDisplay' ? errorDisplay : null),
            createElement: (tag) => ({ tagName: tag, id: '', className: '', parentNode: null }),
            body: {
                style: { opacity: '1' },
                classList: { add: (c) => classes.add(c), remove: (c) => classes.delete(c) },
                appendChild: (node) => { node.parentNode = { removeChild: () => {} }; appended.push(node); }
            }
        }
    });
    // Defer setTimeout so we can inspect active window.onerror/alert before restoration.
    const deferred = [];
    sb.setTimeout = (fn) => { deferred.push(fn); return deferred.length; };

    loadScraper(sb, 'ui/force-reload-handler/force-reload-handler.js');
    assert.equal(sb.handleForceReloadClick(), false);
    assert.equal(blockedDialogs, 1);
    assert.equal(hiddenDialogs, 1);
    assert.equal(reloaded, 1);
    assert.equal(errorDisplay.style.display, 'none');
    assert.equal(sb.onerror('modules.forEach is not a function'), true);
    assert.equal(sb.onerror('unrelated fatal error'), false);
    deferred.forEach((fn) => fn());
    assert.equal(classes.has('force-reload-active'), false);

    // Missing ForceReload enters catch, restores onerror/class, and returns false safely.
    sb.ForceReload = null;
    sb.forceReload = null;
    assert.equal(sb.handleForceReloadClick(), false);
    assert.equal(classes.has('force-reload-active'), false);
    assert.equal(manualReloads, 0);
});

test('SearchCoordinatorFlow routes unidex, bookmark-intel, api, wikipedia/fandom, and retryLastSearch cleanly', async () => {
    const loadingCalls = [], errors = [], displayed = [], notices = [];
    const resultsEl = { dataset: {}, innerHTML: '', style: { display: '' } };
    const countEl = { textContent: '' };
    const panelEl = {};
    const storage = new Map([['wikiEntries', JSON.stringify([{ title: 'Solaris' }])]]);
    let thumbLoaded = 0, refreshed = 0;

    const sb = makeSandbox({
        currentCategoryCtx: 'SciFi',
        localStorage: { getItem: (k) => (storage.has(k) ? storage.get(k) : null) },
        document: {
            getElementById: (id) => ({
                results: resultsEl, resultCount: countEl,
                'unidex-scraper-panel-container': panelEl,
                'bookmark-intel-scraper-panel-container': panelEl,
                'api-scraper-panel-container': panelEl
            }[id] || null)
        },
        SearchManager: {},
        SearchOptions: { getOptions: () => ({ layout: 'grid', liveSearch: false, hybridSearch: true }) },
        SearchUIRenderer: {
            showLoading: (show, id, msg) => loadingCalls.push({ show, id, msg }),
            showError: (msg) => errors.push(msg)
        },
        EveOS: {
            API: {
                Manager: {
                    isProviderSource: (s) => s === 'anilist',
                    getProviderLabel: (s) => s.toUpperCase(),
                    renderUnidexPanelUI: () => {},
                    renderScraperPanelUI: () => {},
                    runUnifiedSearch: async (q) => ({ query: q, hits: 2 }),
                    runSearch: async (q, _el, _x, opts) => { opts.onAfterRender?.(); return { sources: { [q]: [1] } }; }
                }
            }
        },
        BookmarkIntelManager: { renderPanelUI: () => {} },
        WikiManager: {
            wikiEntries: [],
            fandomDomains: [{ domain: 'dune.fandom.com' }],
            refreshCacheStores: () => { refreshed++; },
            renderWikiEntryList: () => {},
            renderFandomDomainList: () => {},
            _notify: (m, kind) => notices.push({ m, kind })
        },
        SearchCoordinatorManaged: {
            searchManagedWikipedia: async (_list, q) => [{ title: `Wiki:${q}` }],
            searchManagedFandom: async (_list, q) => [{ title: `Fandom:${q}` }]
        },
        WikipediaDiscovery: {
            enhanceResults: async (r) => r.map((x) => ({ ...x, enhanced: true })),
            fetchThumbnails: async (r) => r
        },
        ResultProcessor: { process: (r) => r },
        ModuleUtilities: { filterResults: (r) => r },
        ResultDisplay: { displayResults: (r, sel) => displayed.push({ r, sel }) },
        ThumbnailLoader: { loadFandomThumbnails: () => { thumbLoaded++; } }
    });
    loadScraper(sb, 'features/search-manager/search-coordinator-components/sc-flow.js');
    const flow = sb.SearchCoordinatorFlow;
    flow.init();

    // Retry before any search warns cleanly.
    assert.equal(flow.retryLastSearch(), null);
    assert.equal(notices[0].kind, 'warning');

    // Unidex, Bookmark Intel, and API provider routes.
    await flow.performContentSearch('nebula', 'unidex');
    assert.equal(sb.SearchManager._lastSearchResults.hits, 2);

    await flow.performContentSearch('links', 'bookmark-intel');
    assert.match(resultsEl.innerHTML, /Bookmark Intel analyzer is active/);

    await flow.performContentSearch('frieren', 'anilist');
    assert.deepEqual({ ...sb.SearchManager._lastSearchResults }, { frieren: [1] });

    // Wikipedia pulls localStorage fallback when WikiManager.wikiEntries is empty, enhances, and displays.
    await flow.performContentSearch('solaris', 'wikipedia');
    assert.equal(displayed[0].r[0].title, 'Wiki:solaris');
    assert.equal(displayed[0].r[0].enhanced, true);
    assert.equal(sb.WikiManager.wikiEntries.length, 1);

    // Fandom route displays results and triggers lazy thumbnails; retryLastSearch forces liveSearch.
    await flow.performContentSearch('arrakis', 'fandom');
    assert.equal(displayed[1].r[0].title, 'Fandom:arrakis');
    assert.equal(thumbLoaded, 1);
    assert.ok(refreshed >= 2);
    await flow.retryLastSearch(true);
    assert.equal(sb.SearchManager._lastQueryOptions.options.liveSearch, true);
    assert.equal(errors.length, 0);
});

test('CORSProxy components construct proxy URLs, manage/sort state, rotate fetch fallbacks, and run proxy tests', async () => {
    const toggled = {};
    const mkInd = (name) => ({ classList: { toggle(cls, flag) { toggled[name] = { cls, flag }; } } });
    const fetchCalls = [];
    const sb = makeSandbox({
        URL,
        location: { hostname: '127.0.0.1', protocol: 'http:', origin: 'http://127.0.0.1:8765' },
        document: {
            querySelector: (sel) => (sel === '.local-server-indicator' ? mkInd('local') : sel === '.cors-proxy-status' ? mkInd('proxy') : null),
        },
        fetch: async (url, opts) => {
            fetchCalls.push({ url, opts });
            if (url.startsWith('http://localhost:8765/ok')) return { ok: true, status: 200, body: 'local' };
            if (url.includes('origin=*') && url.includes('direct-ok')) return { ok: true, status: 200, body: 'direct' };
            if (url.includes('fail500.example')) return { ok: false, status: 500 };
            if (url.includes('throw.example')) throw new Error('conn refused');
            if (url.includes('good.example')) return { ok: true, status: 200, body: 'proxied' };
            return { ok: false, status: 502 };
        },
        EveOS: {
            API: {
                Core: {
                    isWikimediaUrl: (u) => u.includes('wikipedia.org'),
                    fetchWikimediaResponse: async (u) => ({ ok: true, status: 200, body: `wiki:${u}` }),
                },
            },
        },
    });
    loadScraper(sb, 'utils/cors-proxy/components/cpm-utils.js');
    loadScraper(sb, 'utils/cors-proxy/components/cpm-state.js');
    loadScraper(sb, 'utils/cors-proxy/components/cpm-fetch.js');
    loadScraper(sb, 'utils/cors-proxy/components/cpm-testing.js');
    loadScraper(sb, 'utils/cors-proxy-tester-components/cpt-common.js');

    sb.CPMUtils.checkLocalDevMode();
    assert.equal(sb.CPMUtils.isLocalDevMode(), true);
    assert.equal(sb.CPMUtils.isFileProtocol(), false);
    sb.CPMUtils.initStatusIndicators([{ url: 'x' }]);
    assert.equal(toggled.local.flag, true);
    assert.equal(toggled.proxy.flag, true);
    assert.equal(sb.CPMUtils.constructProxyUrl('https://a.test/x', 'https://p/?'), 'https://p/?https%3A%2F%2Fa.test%2Fx');
    assert.equal(sb.CPMUtils.constructProxyUrl('https://a.test/x', 'https://p/get?url=&fmt=1'), 'https://p/get?url=https%3A%2F%2Fa.test%2Fx&fmt=1');
    assert.equal(sb.CPMUtils.constructProxyUrl('https://a.test/x', 'https://p/${url}/raw'), 'https://p/https%3A%2F%2Fa.test%2Fx/raw');
    assert.equal(sb.CPTCommon.constructProxyUrl('https://a.test/x', 'https://p/fetch'), 'https://p/fetch/https://a.test/x');
    assert.equal(sb.CPMUtils.needsProxying('http://127.0.0.1:8765/local'), false);
    assert.equal(sb.CPMUtils.needsProxying('https://remote.example/page'), true);
    assert.equal(sb.CPMUtils.needsProxying('not a url'), false);

    // State add, status marking, and sorting (Google-capable > working > failed).
    assert.equal(sb.CPMState.addProxy('https://fail500.example/?'), true);
    assert.equal(sb.CPMState.addProxy('https://fail500.example/?'), false);
    sb.CPMState.addLocalProxy('http://localhost:3999');
    assert.equal(sb.CPMState.getLocalProxies().includes('http://localhost:3999'), true);
    sb.CPMState._proxies = [
        { url: 'https://fail500.example/?', working: true, priority: 1, failures: 0 },
        { url: 'https://throw.example/?', working: true, priority: 2, failures: 0 },
        { url: 'https://good.example/?', working: true, priority: 3, failures: 0 },
    ];

    // Fetch: local dev shortcut, wikimedia shortcut, origin=* shortcut, and proxy rotation fallback.
    await assert.rejects(() => sb.CPMFetch.fetch(''), /No URL provided/);
    assert.equal((await sb.CPMFetch.fetch('http://localhost:8765/ok')).body, 'local');
    assert.match((await sb.CPMFetch.fetch('https://en.wikipedia.org/w/api.php')).body, /^wiki:/);
    assert.equal((await sb.CPMFetch.fetch('https://fandom.example/api?origin=*&direct-ok=1')).body, 'direct');
    assert.equal((await sb.CPMFetch.fetch('https://target.example/page')).body, 'proxied');
    assert.equal(sb.CPMState.getProxies()[0].working, false);
    assert.equal(sb.CPMState.getProxies()[1].working, false);
    assert.equal(sb.CPMState.getProxies()[2].working, true);

    // Testing component tests proxies, detects Google access, sorts, and updates manager status.
    let statusUpdated = 0;
    sb.CORSProxyTester = {
        testAllProxies: async () => [
            { url: 'https://fail500.example/?', working: false, responseTime: 900 },
            { url: 'https://good.example/?', working: true, responseTime: 40 },
        ],
        testGoogleAccess: async (u) => ({ accessible: u.includes('good.example') }),
    };
    const mgr = { _updateModuleStatus: () => { statusUpdated++; }, getProxyStatus: () => sb.CPMState.getProxies() };
    const tested = await sb.CPMTesting.testAllProxies(sb.CPMState, mgr);
    assert.equal(tested[0].url, 'https://good.example/?');
    assert.equal(tested[0].canAccessGoogle, true);
    assert.equal(sb.CPMState.hasGoogleCapableProxies(), true);
    assert.equal(sb.CPMState.getStatus().allProxiesTested, true);
    assert.ok(statusUpdated >= 2);
});

test('search controls route submit, main click and Enter to their respective handlers', () => {
    const calls = [];
    const button = () => ({ addEventListener(name, listener) { this[name] = listener; } });
    const controls = { 'search-button': button(), searchBtn: button(), searchInput: button() };
    const sb = makeSandbox({
        document: { getElementById: id => controls[id] },
        SearchManager: {
            _handleSearchSubmit: event => calls.push(event),
            _handleMainSearch: () => calls.push('main')
        }
    });
    loadScraper(sb, 'search/search-ui-handler-components/suh-search-control.js');
    sb.SUHSearchControl.setupSearchButtons();
    const submit = { type: 'click' };
    controls['search-button'].click(submit);
    const preventDefault = () => calls.push('prevented');
    controls.searchBtn.click({ preventDefault });
    controls.searchInput.keypress({ key: 'Escape', preventDefault });
    controls.searchInput.keypress({ key: 'Enter', preventDefault });
    assert.deepEqual(calls, [submit, 'prevented', 'main', 'prevented', 'main']);
});

test('delayed proxy startup detects the page protocol and reports readiness on the first attempt', () => {
    const queued = [];
    const sb = makeSandbox({
        location: new URL('file:///dashboard.html'),
        setTimeout: fn => queued.push(fn)
    });
    const load = name => loadScraper(sb, 'utils/cors-proxy/' + name + '.js');
    load('cors-proxy-manager');
    assert.equal(sb.CORSProxyManager.init(), false);
    load('components/cpm-utils');
    load('components/cpm-core');
    assert.equal(sb.CPMCore.isInitialized(), false);
    assert.equal(sb.CORSProxyManager.init(), true);
    assert.equal(sb.CPMCore.isInitialized(), true);
    assert.equal(sb.CPMUtils.isFileProtocol(), true);
    sb.location = new URL('http://localhost:8765/');
    queued.shift()();
    assert.equal(sb.CPMUtils.isFileProtocol(), false);
    assert.equal(sb.CPMUtils.isLocalDevMode(), true);
});

test('optional scraper extensions tolerate a missing owner and work when loaded after it', async () => {
    const sb = makeSandbox();
    const discovery = 'discovery/fandom-discovery/search-coordinator.js';
    const strategy = 'utils/browser-emulator/proxy-strategy.js';
    loadScraper(sb, discovery);
    loadScraper(sb, strategy);
    assert.equal(sb.FandomDiscovery, undefined);
    assert.equal(sb.BrowserEmulator, undefined);
    sb.FandomDiscovery = {};
    sb.BrowserEmulator = { _config: {}, _proxyStats: { successful: ['stale'], failed: {} } };
    loadScraper(sb, discovery);
    loadScraper(sb, strategy);
    assert.deepEqual(Array.from(await sb.FandomDiscovery.searchFandom('')), []);
    sb.BrowserEmulator._recordFailedProxy('stale');
    assert.deepEqual(sb.BrowserEmulator._proxyStats, { successful: [], failed: { stale: 1 } });
});
