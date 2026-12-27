const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function load(ctx, ...names) {
    for (const name of names) {
        const filename = path.resolve(__dirname, '../js/modules/features/api-search', name + '.js');
        vm.runInContext(fs.readFileSync(filename, 'utf8'), ctx, { filename });
    }
    return ctx.window.EveOS.API;
}

function runtime() {
    const counter = {};
    const ctx = vm.createContext({
        URL, window: {}, document: { getElementById: id => id === 'resultCount' ? counter : null }
    });
    const api = load(ctx, 'components/api-manager-utils');
    for (const [name, layers, ready] of [
        ['knowledge-core', ['shared', 'cache', 'results'], 'knowledgeCoreReady'],
        ['manager-orchestrator', ['shared', 'api', 'knowledge', 'run'], 'orchestratorReady']
    ]) {
        const base = 'components/api-' + name;
        load(ctx, base);
        assert.equal(api.SearchInternals[ready], undefined);
        load(ctx, ...layers.map(layer => base + '.' + layer), base);
        assert.equal(api.SearchInternals[ready], true);
    }
    const search = api.SearchInternals;
    search.resolveLivePreference = search.resolveHybridPreference = () => false;
    return { ctx, api, search, counter };
}

test('API entry points initialize their own namespace and wait for their dependencies', () => {
    for (const name of ['manager-orchestrator', 'knowledge-core']) {
        const ctx = vm.createContext({ window: {} });
        const api = load(ctx, 'components/api-' + name);
        assert.deepEqual(Object.keys(api.SearchInternals), []);
        assert.equal(load(ctx, 'components/api-' + name), api);
    }
});

test('API search renders only the current provider claim and reports cache hits and misses', async () => {
    const { api, search, counter } = runtime();
    const entry = { sources: { kitsuAnime: ['sky'], mangadex: ['sea'] } };
    const touches = [], rendered = [], after = [], progress = [];
    api.Cache = {
        getQuery: q => q === 'blue' ? entry : null,
        summarizeSources: s => ({ totalResults: Object.values(s).flat().filter(Boolean).length }),
        touchQuery: (...args) => touches.push(args)
    };
    search.renderProviderResultsSubset = (sources, target, select, provider, cached) => {
        rendered.push([target.id, provider, cached]);
        return search.filterSourcesByProvider(sources, provider);
    };
    search.renderCacheOnlyMessage = (el, q) => { el.innerHTML = 'missing ' + q; };
    const el = { id: 'results', style: {} };
    const options = {
        categoryName: ' Books ', providerKey: 'kitsuAnime',
        onAfterRender: data => after.push(data), loadingCallback: (...args) => progress.push(args)
    };
    assert.equal(await search.resolveApiSearchData(''), null);
    const stale = search.runSearch('blue', el, null, options);
    const current = search.runSearch(' blue ', el, null, options);
    assert.equal(await stale, null);
    assert.deepEqual({ ...(await current).sources }, { kitsuAnime: ['sky'] });
    assert.deepEqual(rendered, [['results', 'kitsuAnime', true]]);
    assert.equal(counter.textContent, '1');
    assert.deepEqual(after.map(r => [r.categoryName, r.fromCache, r.entry]), [['Books', true, entry]]);
    assert.deepEqual(progress.filter(p => !p[0]), [
        [false, 'api', 'API search data resolved'], [false, 'api', 'API search data resolved'],
        [false, 'results', 'Search complete']
    ]);
    const miss = await search.runSearch('red', el, null, options);
    assert.equal(miss.meta.cacheMiss, true);
    assert.equal(el.innerHTML, 'missing red');
    assert.equal(after.at(-1).cacheMiss, true);
    assert.equal(counter.textContent, '0');
    assert.equal(await search.loadCachedQuery('red', el, null, options), null);
    const callbacks = after.length;
    const hit = await search.loadCachedQuery('blue', el, null, options);
    assert.equal(hit.sources, entry);
    assert.equal(after.length, callbacks + 1);
    assert.equal(after.at(-1).entry, entry);
    assert.equal(after.at(-1).categoryName, 'Books');
    assert.equal(after.at(-1).fromCache, true);
    assert.deepEqual(touches.at(-1), ['blue', 'Books']);
    assert.equal(counter.textContent, '1');
});

test('provider failures escape the error and still render usable partial results', async () => {
    const { search } = runtime();
    const target = { id: 'results', style: {} }, rendered = [];
    const meta = { error: { message: '<offline>' }, summary: { totalResults: 0 } };
    const sources = { kitsuAnime: ['Sky'] };
    search.resolveApiSearchData = async () => ({ meta, allSources: sources });
    search.renderProviderResultsSubset = data => { rendered.push(data); return data; };
    assert.equal(await search.runSearch('sky', target), null);
    assert.match(target.innerHTML, /&lt;offline&gt;/);
    assert.doesNotMatch(target.innerHTML, /<offline>/);
    assert.deepEqual(rendered, []);
    meta.summary.totalResults = 1;
    assert.equal((await search.runSearch('sky', target)).sources, sources);
    assert.deepEqual(rendered, [sources]);
});

test('only the latest Unidex search refreshes saved sources and completes the progress indicator', async () => {
    const { ctx, search } = runtime();
    const events = [], progress = [], target = { id: 'results', style: {} };
    ctx.window.WikiManager = {
        refreshCacheStores: () => events.push('refresh'),
        renderWikiEntryList: cached => events.push(['wiki', cached]),
        renderFandomDomainList: cached => events.push(['fandom', cached])
    };
    search.resolveApiSearchData = async () => ({ meta: { summary: { totalResults: 2 } } });
    search.resolveKnowledgeSearchData = async source => ({ meta: { summary: { totalResults: source === 'fandom' ? 1 : 0 } } });
    search.renderUnifiedSearchResults = data => events.push(data.query);
    const options = { loadingCallback: (...args) => progress.push(args) };
    const stale = search.runUnifiedSearch('old', target, null, options);
    const current = search.runUnifiedSearch('new', target, null, options);
    assert.equal(await stale, null);
    assert.equal((await current).query, 'new');
    assert.deepEqual(events, ['new', 'refresh', ['wiki', true], ['fandom', true]]);
    assert.deepEqual(progress.filter(([show]) => !show).map(([show, id, msg, stats]) => [id, msg, { ...stats }]),
        [['results', 'Search Unidex complete', { totalWikis: 3, wikisSearched: 3, resultsFound: 3 }]]);
});

test('knowledge cache retains undated populated entries and ranks scoped offline results', async () => {
    const { ctx, search } = runtime();
    assert.equal(search.stripKnowledgeSourceSuffix(' Sky | Wikipedia ', ''), 'Sky | Wikipedia');
    assert.equal(search.stripKnowledgeSourceSuffix(' Sky | Wikipedia ', 'Wikipedia'), 'Sky');
    const excerpt = { title: 'Star', isTextMatch: true, matchNumber: 3 };
    assert.equal(search.resolveKnowledgeResultTitle(excerpt, 'wikipedia'), 'Star · Excerpt 3');
    assert.equal(search.resolveKnowledgeResultTitle({ ...excerpt, matchNumber: 0 }, 'wikipedia'), 'Star · Excerpt');
    ctx.Date = class extends Date { static now() { return 42000; } };
    search.loadSavedKnowledgeSources = () => ({
        wikiEntries: [{ title: 'Star' }, { title: 'Empty' }], fandomDomains: ['story.example']
    });
    const stores = {
        wikiCacheStore: { Star: { main: {}, searchResults: { a: {} } } },
        wikiDataStore: { searchResults: { 'story.example': { b: { timestamp: 123 } } } }
    };
    search.getScopedStorageValueAsync = (key, base) => stores[key] || base;
    const cached = await search.loadKnowledgeCacheEntries('Books');
    assert.deepEqual(Array.from(cached.wikipedia, r => [r.key, r.itemCount, r.updatedAt]), [['Star', 2, 42000]]);
    assert.equal(cached.fandom[0].updatedAt, 123);
    const all = await search.loadKnowledgeCacheEntries('Books', { includeUncached: true });
    assert.equal(all.wikipedia[1].hasCache, false);
    search.normalizeSavedFandomDomains = () => ['story.example'];
    ctx.FSLCache = ctx.window.FSLCache = {
        getCachedDomainStoreResults(q, domains) {
            assert.equal(q, 'sky');
            assert.deepEqual(domains, ['story.example']);
            return [{ matchScore: 1 }, { matchScore: 5 }];
        }
    };
    const events = [];
    const hit = await search.resolveKnowledgeSearchData(' FANDOM ', ' sky ', {}, (...args) => events.push(args));
    assert.equal(events[0][1], 'fandom');
    assert.equal(events[0][3].totalWikis, 1);
    assert.equal(hit.meta.fromCache, true);
    assert.equal(hit.meta.summary.totalResults, 2);
    assert.equal(hit.results[0].matchScore, 5);
});

test('display modules can load first and retain their mappings when helpers arrive', () => {
    const cases = [
        ['itunes', 'getiTunesMeta', { collectionViewUrl: 'https://example.test/9' }, 'https://example.test/9'],
        ['kitsu', 'getKitsuMeta', { id: 8, type: 'anime', attributes: {} }, 'https://kitsu.io/anime/8'],
        ['mangadex', 'getMangaDexMeta', { id: 7, attributes: {} }, 'https://mangadex.org/title/7'],
        ['wlnupdates', 'getWlnUpdatesMeta', { id: 4 }, 'https://www.wlnupdates.com/series-id/4/'],
        ['mangaupdates', 'getMangaUpdatesMeta', { record: { series_id: 5 } }, 'https://www.mangaupdates.com/series/5'],
        ['jikan', 'getJikanMeta', { url: 'https://example.test/6' }, 'https://example.test/6'],
        ['comick', 'getComicKMeta', { slug: 'sun' }, 'https://comick.dev/comic/sun']
    ];
    for (const [name, method, item, url] of cases) {
        const ctx = vm.createContext({ window: {} });
        const { DisplayInternals: display } = load(ctx, 'display-' + name);
        load(ctx, 'display-utils');
        assert.equal(display[method](item).url, url, name);
        if (name === 'mangadex') {
            const tags = ['genre', 'theme'].map(group => ({ attributes: { group, name: { en: group + ' label' } } }));
            const meta = display[method]({ ...item, attributes: { tags } });
            assert.deepEqual([...meta.genres], ['genre label']);
            assert.ok(meta.tags.includes('theme label'));
        }
        if (name === 'comick') {
            assert.equal(display[method]({ ...item, country: 'kr' }).mediaType, 'Manhwa');
            assert.equal(display[method]({ ...item, country: 'cn' }).mediaType, 'Manhua');
            assert.equal(display[method](item).mediaType, 'Manga');
            const genres = [{ md_genres: { name: 'Adventure' } }, { label: 'Comedy' }];
            assert.deepEqual([...display[method]({ ...item, genres }).genres], ['Adventure', 'Comedy']);
            for (const [done, label] of [[true, 'Completed'], [false, 'Ongoing']]) {
                assert.equal(display[method]({ ...item, translation_completed: done }).format, label + ' Translation');
            }
        }
    }
});

test('AniList manga results reach their own section with cache and selection state intact', () => {
    const { ctx, api } = runtime();
    const cards = [], select = () => {};
    const element = () => ({ children: [], classList: { add() {} }, appendChild(el) { this.children.push(el); } });
    ctx.document.createElement = element;
    api.CardUI = { createMangaCard: (data, parent, handler) => cards.push([data.title, data.isCached, parent, handler]) };
    const adapters = ['utils', 'jikan', 'kitsu', 'anilist', 'comick', 'mangadex', 'mangaupdates',
        'tvmaze', 'itunes', 'wlnupdates', 'openlibrary'];
    load(ctx, ...adapters.map(name => 'display-' + name), 'display');
    const grid = element(), media = [{ title: { english: 'Blue' }, type: 'MANGA' }];
    api.Display.displayResults({ anilistManga: { data: { Page: { media } } } }, grid, select, { isCached: true });
    assert.equal(grid.children.length, 1);
    const [summary, body] = grid.children[0].children;
    assert.match(summary.innerHTML, /AniList Manga.*1 result/);
    assert.deepEqual(cards, [['Blue', true, body, select]]);
});

test('provider adapters encode queries, join known categories and preserve empty results', async () => {
    const ctx = vm.createContext({ window: {} });
    const api = load(ctx, 'api-core.fetch', 'kitsu', 'wlnupdates');
    const calls = [];
    api.Core = {
        KITSU_ANIME_API: '/anime', KITSU_MANGA_API: '/manga', WLNUPDATES_API: '/titles',
        fetchDirectThenProxy(url, opts) {
            calls.push([url, opts]);
            if (url === '/titles') return null;
            return {
                data: [{ relationships: { categories: { data: [{ id: 'a' }, { id: 'b' }] } } }],
                included: [{ type: 'categories', id: 'a', attributes: { title: 'Sky' } }]
            };
        }
    };
    for (const kind of ['Anime', 'Manga']) {
        const result = await api.Kitsu['searchKitsu' + kind]('a & b');
        assert.deepEqual([...result.data[0]._extractedTags], ['Sky']);
        assert.equal(calls.at(-1)[0], '/' + kind.toLowerCase() + '?filter[text]=a%20%26%20b&page[limit]=3&include=categories');
    }
    assert.equal((await api.WlnUpdates.searchWlnUpdates('Town')).data.length, 0);
    assert.equal(calls.at(-1)[1].method, 'POST');
    assert.deepEqual(JSON.parse(calls.at(-1)[1].body), { mode: 'search-title', title: 'Town' });
});

test('popup routing avoids double proxying and preserves file-origin fallback', async () => {
    const ctx = vm.createContext({ URL, window: {} });
    const rt = load(ctx, 'api-core.fetch').CoreRuntime;
    let probes = 0;
    Object.assign(rt, {
        sharedReady: true, probeLocalServices: () => ++probes,
        _bridgeAvailability: {}, _activeProxyBase: 'https://proxy.example', POPUP_BRIDGE_BASE: 'https://popup.example'
    });
    load(ctx, 'api-core.fetch');
    const local = 'http://localhost/api/item';
    assert.equal(await rt.getPopupViewerUrl(' '), '');
    assert.equal(await rt.getPopupViewerUrl(local), local);
    assert.equal(probes, 0);
    const target = 'https://example.test/page?a=b';
    const suffix = '/api/popup-view?url=' + encodeURIComponent(target);
    assert.equal(await rt.getPopupViewerUrl(target), rt._activeProxyBase + suffix);
    ctx.window.location = { protocol: 'file:' };
    assert.equal(await rt.getPopupViewerUrl(target), target);
    rt._bridgeAvailability.popup = true;
    assert.equal(await rt.getPopupViewerUrl(target), rt.POPUP_BRIDGE_BASE + suffix);
});

test('API Core waits for its runtime and rejects HTTP errors even if the status body claims success', async () => {
    const ctx = vm.createContext({
        window: { location: { protocol: 'file:' } }, AbortController, setTimeout, clearTimeout, URL
    });
    const api = load(ctx, 'api-core');
    assert.equal(api.Core, undefined);
    ctx.config = { bridges: { corsProxyUrl: ' https://proxy.test/?url= ' } };
    load(ctx, 'api-core.shared', 'api-core.fetch', 'api-core.wikimedia', 'api-core');
    assert.equal(api.Core.PROXY_URL, 'https://proxy.test/?url=');
    const rt = api.CoreRuntime;
    let reads = 0;
    ctx.fetch = async () => ({ ok: false, json() { reads++; return { status: 'ok' }; } });
    assert.equal(await rt.probeStatus('https://offline.test'), null);
    assert.equal(reads, 0);
    const calls = [], waits = [];
    rt.probeLocalServices = async () => {};
    rt._bridgeAvailability.popupWikimedia = true;
    rt.sleep = async ms => waits.push(ms);
    const ok = { status: 200 };
    ctx.fetch = async url => {
        calls.push(url);
        return calls.length === 1 ? { status: 429, headers: { get: () => '2' } } : ok;
    };
    const page = 'https://en.wikipedia.org/wiki/Blue?x=1';
    assert.equal(await api.Core.fetchWikimediaResponse(page), ok);
    assert.deepEqual(waits, [2000]);
    assert.deepEqual(calls, Array(2).fill(rt.POPUP_BRIDGE_BASE + '/api/proxy?url=' + encodeURIComponent(page)));
});

test('live preference sync respects keyboard focus and binds a single change handler', async () => {
    const { ctx, search } = runtime();
    const handlers = [], events = [];
    const toggle = { checked: false, dataset: {}, addEventListener: (type, fn) => handlers.push([type, fn]) };
    ctx.document.getElementById = id => id === 'liveSearchToggle' ? toggle : null;
    load(ctx, 'components/api-manager-ui-core');
    search.resolveLivePreference = () => true;
    search.persistLivePreference = async (name, checked) => events.push([name, checked]);
    ctx.window.applyFilters = () => events.push('filter');
    ctx.document.activeElement = toggle;
    await search.ensureScraperLiveToggleBinding('Books');
    assert.equal(toggle.checked, false);
    ctx.document.activeElement = null;
    await search.ensureScraperLiveToggleBinding('Books');
    assert.equal(toggle.checked, true);
    assert.deepEqual(handlers.map(h => h[0]), ['change']);
    toggle.checked = false;
    await handlers[0][1]();
    assert.deepEqual(events, [['Books', false], 'filter']);
});

test('search settings save to the current category and update the scraper controls', async () => {
    const { ctx, api, search } = runtime();
    load(ctx, 'components/api-manager-prefs', 'components/api-manager-ui-core', 'components/api-manager-ui-panels');
    const saves = [];
    api.Cache = {
        loadPrefs: async () => ({ ttlMs: 3600000, liveResults: false }),
        savePrefs: (patch, category) => saves.push([category, { ...patch }])
    };
    const input = props => ({ ...props, addEventListener(type, handler) { this[type] = handler; } });
    const live = input({ checked: false }), ttl = input({ value: '3600000' });
    const form = { '[data-api-live-toggle="search"]': live, '[data-api-ttl-select="search"]': ttl };
    const mirror = { checked: false }, mirrorTtl = {};
    const controls = { '[data-api-live-toggle="scraper"]': mirror, '[data-api-ttl-select="scraper"]': mirrorTtl };
    ctx.document.querySelectorAll = key => controls[key] ? [controls[key]] : [];
    search.wireUnifiedCacheList = () => {};
    await search.renderSearchUI({ querySelector: key => form[key], querySelectorAll: () => [] }, {}, ' Books ');
    assert.equal(mirrorTtl.value, '3600000');
    live.checked = true;
    await live.change();
    ttl.value = '7200000';
    await ttl.change();
    assert.deepEqual(saves, [['Books', { liveResults: true }], ['Books', { ttlMs: 7200000 }]]);
    assert.equal(mirror.checked, true);
    assert.equal(mirrorTtl.value, '7200000');
});

test('Unidex result buttons forward trimmed destinations and ignore empty links', () => {
    const { ctx, search } = runtime();
    load(ctx, 'components/api-manager-ui-unidex.results');
    const calls = [], event = {};
    const attrs = { 'data-unidex-link-url': ' https://site.test/page ', 'data-unidex-link-category': ' Books ' };
    const button = { getAttribute: key => attrs[key], addEventListener(type, fn) { this[type] = fn; } };
    search.handleResultLinkClick = (e, href, title, options) => calls.push([e, href, title, options.categoryName]);
    search.bindUnifiedResultLinks({ querySelectorAll: key => key === '[data-unidex-link-button="1"]' ? [button] : [] });
    button.click(event);
    attrs['data-unidex-link-url'] = ' ';
    button.click(event);
    assert.deepEqual(calls, [[event, 'https://site.test/page', 'Search Result', 'Books']]);
});

test('Unidex excludes empty sources and resolves a cache group again at click time', async () => {
    const { ctx, search } = runtime();
    load(ctx, 'components/api-manager-ui-unidex.markup', 'components/api-manager-ui-cache');
    const input = {}, changes = [];
    ctx.document.getElementById = id => id === 'searchInput' ? input : null;
    ctx.window.updateSource = name => changes.push(name);
    const groups = [{ id: '8', title: 'Sky' }];
    Object.assign(search, {
        getProviderLabel: key => key, PROVIDER_ORDER: [['one'], ['two']], escapeHtml: String,
        formatRelativeTime: () => 'now', ensureCategoryContext: name => name,
        buildUnifiedCacheListMarkup: () => '', buildSourceCacheGroups: () => groups
    });
    const html = search.buildUnidexApiProviderRows([
        { query: 'old', updatedAt: 1, summary: { perSource: { one: 3, two: 0 } } },
        { query: 'new', updatedAt: 2, summary: { perSource: { one: 1 } } }
    ]);
    assert.match(html, /4 results . 2 queries/);
    assert.match(html, /data-query="new"/);
    assert.doesNotMatch(html, /data-provider-key="two"/);
    let click;
    const button = { dataset: { groupKey: '8' }, addEventListener(type, fn) { if (type === 'click') click = fn; } };
    const list = { querySelectorAll: sel => sel === '.api-cache-open-group-btn' ? [button] : [] };
    await search.wireUnifiedCacheList(list, 'Books');
    await click();
    assert.equal(input.value, 'Sky');
    groups.length = 0;
    await click();
    assert.deepEqual(changes, ['unidex']);
});

test('api-manager-providers routes every provider key to its own client and rejects unknown keys', async () => {
    const routes = {
        mangadex: ['MangaDex', 'searchMangaDex'], jikanManga: ['Jikan', 'searchJikanManga'], jikanAnime: ['Jikan', 'searchJikanAnime'],
        anilistManga: ['AniList', 'searchAniListManga'], anilistAnime: ['AniList', 'searchAniListAnime'],
        mangaupdates: ['MangaUpdates', 'searchMangaUpdates'], kitsuAnime: ['Kitsu', 'searchKitsuAnime'], kitsuManga: ['Kitsu', 'searchKitsuManga'],
        tvmaze: ['TVmaze', 'searchTVmaze'], itunes: ['iTunes', 'searchiTunes'], wlnupdates: ['WlnUpdates', 'searchWlnUpdates'],
        openlibrary: ['OpenLibrary', 'searchOpenLibrary'], comick: ['ComicK', 'searchComicK']
    };
    const api = {};
    for (const [client, fn] of Object.values(routes)) {
        api[client] = api[client] || {};
        api[client][fn] = async (query) => `${client}.${fn}:${query}`;
    }
    const sandbox = { EveOS: { API: api } };
    sandbox.window = sandbox;
    vm.createContext(sandbox);
    const full = path.join(__dirname, '..', 'js/modules/features/api-search/components/api-manager-providers.js');
    vm.runInContext(fs.readFileSync(full, 'utf8'), sandbox, { filename: full });
    const fetchProviderResults = api.SearchInternals.fetchProviderResults;
    for (const [key, [client, fn]] of Object.entries(routes)) {
        assert.equal(await fetchProviderResults('berserk', key), `${client}.${fn}:berserk`, key);
    }
    await assert.rejects(fetchProviderResults('berserk', 'nope'), /Unsupported API provider source: nope/);
});
