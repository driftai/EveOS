'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { makeMiniEl } = require('./helpers/mini_dom_harness.cjs');

const ROOT = path.resolve(__dirname, '..');

function runRel(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

test('api-search survivors: deleteQueryEntry, wikimedia pacing, knowledge group title, orchestrator panel, unidex link btn, providers', async () => {
    const warnings = [];
    const sleeps = [];
    const renderedPanels = [];
    const addedWikis = [];
    const apiContainer = makeMiniEl('div', 'api-scraper-panel-container');
    apiContainer.dataset.providerKey = 'jikan';
    Object.defineProperty(apiContainer, 'innerHTML', { value: '<div>active</div>', writable: true });
    const searchInput = makeMiniEl('input', 'searchInput', { value: 'berserk' });

    const ctx = vm.createContext({
        console: { warn: (m) => warnings.push(m), log() {}, error() {} },
        Date: { now: () => 1050 },
        URL, Math, String, Number, Object, Array, Set, Map, Promise, JSON, RegExp, encodeURIComponent,
        document: {
            getElementById: (id) => ({ 'api-scraper-panel-container': apiContainer, searchInput }[id] || null),
            createElement: (tag) => makeMiniEl(tag),
        },
        currentCategoryCtx: 'Manga',
        WikiManager: {
            addWikiEntry: (k, t) => addedWikis.push([k, t]),
            addFandomDomain: (d, t) => addedWikis.push([d, t]),
        },
        EveOS: {
            API: {
                Core: {
                    fetchJson: async () => ({ data: [] }),
                    fetchWithFallback: async () => ({ data: [] }),
                    fetchText: async () => '',
                    fetchHtml: async () => '',
                },
                CoreRuntime: {
                    sharedReady: true,
                    _wikimediaLastRequestAt: 1000,
                    _wikimediaQueue: Promise.resolve(),
                    WIKIMEDIA_MIN_INTERVAL_MS: 200,
                    sleep: async (ms) => sleeps.push(ms),
                },
                CacheRuntime: {
                    sharedReady: true,
                    storageReady: true,
                    normalizeQuery: (q) => String(q || '').trim().toLowerCase(),
                    loadPool: async () => ({ queries: {}, order: [] }),
                    savePool: async () => {},
                },
                Manager: {
                    renderScraperPanelUI: (...args) => renderedPanels.push(args),
                },
            },
        },
    });
    ctx.window = ctx;

    // 1. api-cache.query.js:157 -> deleteQueryEntry returns false when absent
    runRel(ctx, 'js/modules/features/api-search/api-cache.query.js');
    assert.equal(await ctx.EveOS.API.CacheRuntime.deleteQueryEntry('absent', 'Manga'), false);

    // 2. api-core.wikimedia.js:39 -> enqueueWikimediaRequest awaits rt.sleep(waitMs)
    runRel(ctx, 'js/modules/features/api-search/api-core.wikimedia.js');
    const wikiOut = await ctx.EveOS.API.CoreRuntime.enqueueWikimediaRequest(async () => 'ok');
    assert.equal(wikiOut, 'ok');
    assert.deepEqual(sleeps, [150]);

    // 3. api-manager-orchestrator.shared.js:31 -> notifyScraperStatusUpdate calls renderScraperPanelUI
    runRel(ctx, 'js/modules/features/api-search/components/api-manager-orchestrator.shared.js');
    ctx.EveOS.API.SearchInternals.notifyScraperStatusUpdate();
    assert.equal(renderedPanels.length, 1);
    assert.equal(renderedPanels[0][2].query, 'berserk');

    // 4. api-manager-ui-unidex.js:5 -> idempotency guard skips when unidexReady already set
    runRel(ctx, 'js/modules/features/api-search/components/api-manager-ui-unidex.js');
    assert.equal(ctx.EveOS.API.SearchInternals.unidexReady, true);
    ctx.EveOS.API.SearchInternals.unidexReady = 'kept';
    runRel(ctx, 'js/modules/features/api-search/components/api-manager-ui-unidex.js');
    assert.equal(ctx.EveOS.API.SearchInternals.unidexReady, 'kept');

    // 5. api-manager-ui-unidex.panel.js:172 -> .unidex-link-source-btn triggers WikiManager.addWikiEntry
    runRel(ctx, 'js/modules/features/api-search/components/api-manager-ui-unidex.panel.js');
    Object.assign(ctx.EveOS.API.SearchInternals, {
        ensureCategoryContext: (c) => c || 'Manga',
        buildUnifiedGroups: async () => [{
            groupKey: 'g1', title: 'Berserk', apiEntries: [{ query: 'Berserk', sources: {} }],
            wikipediaEntry: null, fandomEntry: null, aliases: [], lastUpdated: 1,
        }],
        matchesGroupFilter: () => true,
        buildUnidexManagementMarkup: async () => '<button class="unidex-link-source-btn" data-link-scope="wikipedia" data-link-title="Berserk">Link</button>',
        suggestFandomDomain: (t) => t.toLowerCase() + '.fandom.com',
    });
    const unidexContainer = makeMiniEl('div');
    await ctx.EveOS.API.SearchInternals.renderUnidexPanelUI(unidexContainer, 'Manga');
    unidexContainer.querySelector('.unidex-link-source-btn').click();
    assert.deepEqual(addedWikis, [['Berserk', 'Berserk']]);

    // 6. jikan.js:25, mangadex.js:45, mangaupdates.js:271 -> global API objects attached
    runRel(ctx, 'js/modules/features/api-search/jikan.js');
    runRel(ctx, 'js/modules/features/api-search/mangadex.js');
    runRel(ctx, 'js/modules/features/api-search/mangaupdates.js');
    assert.equal(typeof ctx.EveOS.API.Jikan.searchJikan, 'function');
    assert.equal(typeof ctx.EveOS.API.MangaDex.searchMangaDex, 'function');
    assert.equal(typeof ctx.EveOS.API.MangaUpdates.searchMangaUpdates, 'function');

    // 7. api-knowledge-core.cache.js:273 -> group.title updates from entry.query when no wiki/fandom
    const kcCtx = vm.createContext({
        console: { warn() {}, log() {}, error() {} },
        Object, Array, Set, Map, String, Number, Date, JSON, Promise, RegExp, URL,
        EveOS: {
            API: {
                Cache: { listQueries: async () => [{ query: '  Claymore  ', sources: {}, lastUsedAt: 10 }] },
                SearchInternals: {
                    ensureCategoryContext: (c) => c,
                    getScopedStorageValueAsync: async (_k, d) => d,
                },
            },
        },
        StorageManager: { categoryContext: 'Manga', loadData: (_k, d) => d, loadDataAsync: async (_k, d) => d },
        WikiManager: { wikiEntries: [], fandomDomains: [], wikiCacheStore: {}, fandomCacheStore: { searchResults: {} } },
    });
    kcCtx.window = kcCtx;
    runRel(kcCtx, 'js/modules/features/api-search/components/api-knowledge-core.shared.js');
    runRel(kcCtx, 'js/modules/features/api-search/components/api-knowledge-core.cache.js');
    const groups = await kcCtx.EveOS.API.SearchInternals.buildSourceCacheGroups('Manga');
    assert.equal(groups[0].title, 'Claymore');

    // 8. comick.js:139 -> accessibility snapshot matches present row and returns '' for absent row
    ctx.DOMParser = class {
        parseFromString(html) {
            const body = { innerText: html, textContent: html, querySelectorAll: () => [], querySelector: () => null };
            return { body, querySelectorAll: () => [], querySelector: () => null };
        }
    };
    ctx.EveOS.API.Core = {
        fetchWithFallback: async () => [{ slug: 'sample', title: 'Sample' }],
        fetchTextWithFallback: async () => '- heading "Sample Title"\n- text "Origination: Japan"\n- paragraph "Body"',
    };
    runRel(ctx, 'js/modules/features/api-search/comick.js');
    const comickRes = await ctx.EveOS.API.ComicK.searchComicK('Sample');
    assert.equal(comickRes[0]._detail.origination, 'Japan');
    assert.equal(comickRes[0]._detail.statusText, '');
});

test('library survivors: missing-module guards, lc-actions.sync coverImage, options-updaters label, engine-settings return, summary chart', () => {
    const warnings = [];
    const charts = [];
    const sortBy = makeMiniEl('select', 'lib-Manga-sort-by');

    const ctx = vm.createContext({
        console: { warn: (m) => warnings.push(m), log() {}, error() {} },
        Object, Array, String, Number, Math, Set, Map,
        document: {
            getElementById: (id) => (id === 'lib-Manga-sort-by' ? sortBy : null),
            createElement: (tag) => makeMiniEl(tag),
        },
        EveLibrary: {
            ConnectionsCore: {},
            ConnectionsCoreModules: {},
            SearchModules: {},
            RatingsEngineModules: {},
            RatingsEngineFoundationModules: {},
            StatsRendererChartModules: {},
            State: {
                getCategoryLibrary: () => ({ dataType: 'graphicNovels', entries: [] }),
                getDataType: () => ({ sortOptions: ['selectedRating', 'customField'] }),
            },
            StatsChartUtils: {
                Colors: { PRIMARY: '#4b0082', SECONDARY: '#00d4ff', ACCENT: '#22c55e', WARNING: '#f59e0b', DANGER: '#ef4444', SUCCESS: '#10b981', INFO: '#38bdf8' },
                createChart: (...args) => charts.push(args),
                generateColors: (n) => Array.from({ length: n }, () => '#fff'),
            },
        },
    });
    ctx.window = ctx;

    // Missing-dependency guards warn and bail cleanly without throwing
    runRel(ctx, 'js/modules/features/library/library-bulk-auto.core.js');
    runRel(ctx, 'js/modules/features/library/library-connections-components/lc-actions.js');
    runRel(ctx, 'js/modules/features/library/library-connections.core.js');
    runRel(ctx, 'js/modules/features/library/ratings/engine.js');
    runRel(ctx, 'js/modules/features/library/search-filters.js');
    assert.equal(warnings.length, 5);
    assert.equal(ctx.EveLibrary.ConnectionsAPI, undefined);
    assert.equal(ctx.EveLibrary.Search, undefined);

    // lc-actions.sync.js:129 -> copies link.coverImage onto entry.image when different
    runRel(ctx, 'js/modules/features/library/library-connections-components/lc-actions.sync.js');
    const entry = { id: 'e1', title: 'Same', image: 'old.png' };
    const link = { id: 'l1', title: 'Same', coverImage: 'https://img.test/new.png', category: 'Manga', workspace: 'main' };
    let saved = 0;
    ctx.eveState = { links: [link] };
    ctx.EveLibrary.Storage = { saveLibrary: () => { saved += 1; } };
    const conn = { linkId: 'l1', libraryEntryId: 'e1', categoryName: 'Manga', workspaceId: 'main' };
    const syncCore = {
        getConnections: () => [conn],
        findConnectionByLinkId: () => conn,
        findLinkById: () => link,
        normalizeWorkspaceId: (w) => w || 'main',
        normalizeCategoryName: (c) => c || 'Unsorted',
        getActiveWorkspaceId: () => 'main',
        findEntryByConnection: () => ({ categoryName: 'Manga', entry }),
        emitLinkedEntryUpdated: () => {},
        saveConnections: () => {},
        promoteLink: () => {},
        saveLinks: () => {},
    };
    const syncApi = ctx.EveLibrary.ConnectionsCoreModules.createActionsSync(syncCore);
    assert.equal(syncApi.syncFromLink('l1').changed, true);
    assert.equal(entry.image, 'https://img.test/new.png');
    assert.equal(saved, 1);

    // options-updaters.js:99 -> sets sortBy option textContent from labelMap & capitalized fallback
    runRel(ctx, 'js/modules/features/library/options-updaters.js');
    ctx.EveLibrary.OptionsUpdaters.updateSortByOptions('Manga');
    const opts = sortBy.querySelectorAll('option');
    assert.equal(opts.find((o) => o.value === 'selectedRating').textContent, 'Unified Rating');
    assert.equal(opts.find((o) => o.value === 'customField').textContent, 'CustomField');

    // engine-settings.js:61 -> ensureConfigDefaults returns target.ratingSettings
    ctx.EveLibrary.RatingsEngineFoundation = {
        DEFAULTS: {
            activeScale: 'hybrid', personalWeight: 0.5, missingScoreMode: 'ignore',
            enabledProviders: { jikan: true }, providerWeights: { jikan: 1 },
        },
        PROVIDERS: [{ key: 'jikan' }],
        clamp: (v, lo, hi) => Math.max(lo, Math.min(hi, v)),
        round: (v) => Math.round(v * 100) / 100,
        toNumberOrNull: (v) => (Number.isFinite(Number(v)) ? Number(v) : null),
    };
    runRel(ctx, 'js/modules/features/library/ratings/engine-components/engine-settings.js');
    const cfg = {};
    const outSettings = ctx.EveLibrary.RatingsEngineSettings.ensureConfigDefaults(cfg);
    assert.equal(outSettings, cfg.ratingSettings);
    assert.equal(outSettings.activeScale, 'hybrid');

    // stats-renderer-charts.summary.js:33 -> calls ChartUtils.createChart for breakdownChart
    runRel(ctx, 'js/modules/features/library/stats/stats-renderer-charts.summary.js');
    ctx.EveLibrary.StatsRendererChartModules.summary.renderSummaryCharts({
        categoryName: 'Manga',
        entries: [{ status: 'Reading' }],
        getPrefix: () => 'lib-',
        getBreakdownMode: () => 'status',
        getDistributionMode: () => 'status',
        axisMax: (vals) => Math.max(1, ...vals),
        StatsCalc: {
            calcStatusCounts: () => ({ Reading: 2 }),
            calcOriginCounts: () => ({ JP: 2 }),
            calcRatingDistribution: () => ({ '8': 1 }),
            calcGenreCounts: () => ({ Action: 2 }),
            calcDemographicCounts: () => ({ Seinen: 2 }),
            calcTagCounts: () => ({}),
            calcPublicationYearCounts: () => ({}),
            calcPersonalRatingDistribution: () => ({}),
            calcUnifiedRatingDistribution: () => ({}),
        },
        ChartUtils: ctx.EveLibrary.StatsChartUtils,
    });
    assert.ok(charts.some((args) => args[0] === 'lib-breakdownChart'));
});

test('scraper survivors: sc-flow finally showLoading, cw-sync empty, cpm-state reset failures, cpm-testing responseTime, cors-proxy-manager ModuleRegistry', async () => {
    const loadingCalls = [];
    const registered = [];
    const resultsContainer = makeMiniEl('div', 'searchResults');
    const biContainer = makeMiniEl('div', 'bookmark-intel-scraper-panel-container');

    const ctx = vm.createContext({
        console: { log() {}, warn() {}, error() {} },
        Date, Object, Array, Set, Map, String, Number, Promise,
        setTimeout: () => 1, clearTimeout() {},
        document: {
            getElementById: (id) => ({ searchResults: resultsContainer, 'bookmark-intel-scraper-panel-container': biContainer }[id] || null),
        },
        SearchUIRenderer: {
            showLoading: (flag, id) => loadingCalls.push([flag, id]),
            showError() {},
        },
        BookmarkIntelManager: { renderPanelUI() {} },
        CORSProxyTester: {
            testAllProxies: async () => [{ url: 'https://p1.invalid', working: true, responseTime: 123 }],
        },
        ModuleRegistry: { register: (name, ref) => registered.push([name, !!ref]) },
        CPMConfig: { getDefaultProxies: () => [] },
        WikiManager: { wikiEntries: [] },
    });
    ctx.window = ctx;

    // 1. sc-flow.js:142 -> Bookmark Intel branch calls SearchUIRenderer.showLoading(false, id) in finally
    runRel(ctx, 'js/modules/features/scraper/features/search-manager/search-coordinator-components/sc-flow.js');
    await ctx.SearchCoordinatorFlow.performContentSearch('demo', 'bookmark-intel', { resultsContainerId: 'searchResults' }, false);
    assert.ok(loadingCalls.some(([flag]) => flag === false));

    // 2. cw-sync.js:18 -> empty wikiEntries returns 0 immediately
    runRel(ctx, 'js/modules/features/scraper/storage/cache-wikipedia-components/cw-sync.js');
    assert.equal(await ctx.CWSync.updateAllWikiEntries(() => {}, () => {}), 0);

    // 3. cpm-state.js:103 -> markProxyStatus(url, true) resets proxyObj.failures = 0
    runRel(ctx, 'js/modules/features/scraper/utils/cors-proxy/components/cpm-state.js');
    ctx.CPMState._proxies = [{ url: 'https://p1.invalid', working: false, failures: 3, responseTime: 999 }];
    ctx.CPMState.markProxyStatus('https://p1.invalid', true);
    assert.equal(ctx.CPMState._proxies[0].failures, 0);

    // 4. cpm-testing.js:42 -> testAllProxies updates proxy.responseTime
    runRel(ctx, 'js/modules/features/scraper/utils/cors-proxy/components/cpm-testing.js');
    ctx.CPMState.getProxies = () => ctx.CPMState._proxies;
    ctx.CPMState.sortProxies = () => {};
    ctx.CPMState.updateStatusCounts = () => {};
    ctx.CPMState.hasWorkingProxies = () => false;
    await ctx.CPMTesting.testAllProxies(ctx.CPMState, { getProxyStatus: () => ({ ok: true }) });
    assert.equal(ctx.CPMState._proxies[0].responseTime, 123);

    // 5. cors-proxy-manager.js:150 -> auto-registers with ModuleRegistry and exposes helper
    runRel(ctx, 'js/modules/features/scraper/utils/cors-proxy/cors-proxy-manager.js');
    assert.ok(registered.some(([name, ok]) => name === 'CORSProxyManager' && ok));
    assert.equal(ctx.CORSProxyManager._constructProxyUrl('https://a.test', 'https://p.test/'), 'https://a.test');
});

test('API cache scoped async operations never replace the active category or leak write queues', async () => {
    let finishLoad, finishDelete, deleted, failSave = false;
    const values = new Map([['alpha_apiSearchCachePool', { owner: 'alpha' }],
        ['other_apiSearchCachePool', { owner: 'other' }]]);
    const manager = {
        categoryContext: 'Initial',
        setCategoryContext(value) { this.categoryContext = value; },
        _getPrefixedKey(key, category = null) { return (category || this.categoryContext).toLowerCase() + '_' + key; },
        loadData(key, fallback, category) { return values.get(this._getPrefixedKey(key, category)) ?? fallback; },
        saveData(key, value, category) {
            if (failSave) throw new Error('synthetic storage failure');
            values.set(this._getPrefixedKey(key, category), value); return true;
        },
        loadHeavyData() { return new Promise(resolve => { finishLoad = resolve; }); },
        deleteHeavyData() {
            deleted = this.categoryContext;
            return new Promise(resolve => { finishDelete = resolve; });
        }
    };
    const ctx = vm.createContext({ window: { StorageManager: manager, EveOS: { API: {} } },
        console: { log() {}, warn() {}, error() {} }, localStorage: { getItem: () => null } });
    runRel(ctx, 'js/modules/features/api-search/api-cache.shared.js');
    runRel(ctx, 'js/modules/features/api-search/api-cache.storage.js');
    const rt = ctx.window.EveOS.API.CacheRuntime;

    const fallback = { owner: 'missing' };
    const pending = rt.loadScopedValue(rt.CACHE_KEY, fallback, 'Alpha');
    manager.setCategoryContext('Other');
    finishLoad(fallback);
    assert.equal((await pending).owner, 'alpha', 'delayed IDB miss must retain the requested category');
    assert.equal(manager.categoryContext, 'Other', 'late cache completion must not revert the active category');

    const removal = rt.deleteScopedValue(rt.CACHE_KEY, 'Beta');
    assert.equal(deleted, 'beta');
    assert.equal(manager.categoryContext, 'Other', 'heavy deletion must restore context before awaiting');
    manager.setCategoryContext('Newer');
    finishDelete(true);
    assert.equal(await removal, true);
    assert.equal(manager.categoryContext, 'Newer');

    await Promise.all([rt.savePrefs({ liveResults: true }, 'Alpha'),
        rt.savePrefs({ openMode: 'newtab' }, 'Alpha')]);
    const prefs = await rt.loadPrefs('Alpha');
    assert.equal(prefs.liveResults, true);
    assert.equal(prefs.openMode, 'newtab');
    assert.equal(Object.hasOwn(rt._prefsWrites, 'alpha'), false, 'settled per-category write chain must be released');
    failSave = true;
    await assert.rejects(rt.savePrefs({ liveResults: false }, 'Alpha'), /synthetic storage failure/);
    assert.equal(Object.hasOwn(rt._prefsWrites, 'alpha'), false);
    failSave = false;
    assert.equal((await rt.savePrefs({ liveResults: false }, 'Alpha')).liveResults, false);
});

test('API cache clear fences old and concurrent category pool loads', async () => {
    const pool = label => ({ queries: { [label]: { query: label, sources: {}, createdAt: Date.now() } }, order: [label] });
    const pools = new Map([['alpha', pool('old')], ['beta', pool('other')], ['gamma', pool('stale')]]);
    const reads = [], deletes = [];
    const manager = {
        categoryContext: 'active',
        setCategoryContext(value) { this.categoryContext = value; },
        loadHeavyData(key, fallback, category) {
            const snapshot = pools.get(category) ?? fallback;
            return new Promise(resolve => reads.push({ category, resolve: () => resolve(snapshot) }));
        },
        deleteHeavyData() {
            const category = this.categoryContext;
            return new Promise(resolve => deletes.push(() => { pools.delete(category); resolve(true); }));
        },
        deleteData() { return true; }
    };
    const ctx = vm.createContext({ window: { StorageManager: manager, EveOS: { API: {} } },
        console: { log() {}, warn() {} }, localStorage: { getItem: () => null } });
    runRel(ctx, 'js/modules/features/api-search/api-cache.shared.js');
    runRel(ctx, 'js/modules/features/api-search/api-cache.storage.js');
    const rt = ctx.window.EveOS.API.CacheRuntime;
    const earlier = rt.loadPool('Alpha');
    const beta = rt.loadPool('Beta');
    reads[1].resolve();
    assert.deepEqual(Array.from((await beta).order), ['other']);
    const clear = rt.clearAll('Alpha');
    const during = rt.loadPool('Alpha');
    deletes.shift()();
    assert.equal(await clear, true);
    const later = rt.loadPool('Alpha');
    assert.equal(reads.filter(read => read.category === 'alpha').length, 2, 'clear must detach old in-flight load');
    const owned = rt._poolLoadPromises.alpha;
    reads[0].resolve();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(rt._poolLoadPromises.alpha, owned, 'old cleanup must retain the newer owner');
    reads[2].resolve();
    for (const value of await Promise.all([earlier, during, later])) assert.deepEqual(Array.from(value.order), []);
    assert.deepEqual(Array.from((await rt.loadPool('Alpha')).order), []);
    assert.deepEqual(Array.from((await rt.loadPool('Beta')).order), ['other']);
    assert.equal(Object.hasOwn(rt._poolLoadPromises, 'alpha'), false);

    const gammaClear = rt.clearAll('Gamma');
    const duringClear = rt.loadPool('Gamma');
    assert.equal(reads.filter(read => read.category === 'gamma').length, 0, 'do not read from storage during deletion');
    deletes.shift()();
    assert.equal(await gammaClear, true);
    assert.equal(reads[3].category, 'gamma');
    reads[3].resolve();
    assert.deepEqual(Array.from((await duringClear).order), []);
});
