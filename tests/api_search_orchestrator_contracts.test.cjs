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
    const hit = await search.loadCachedQuery('blue', el, null, options);
    assert.equal(hit.sources, entry);
    assert.deepEqual(touches.at(-1), ['blue', 'Books']);
    assert.equal(counter.textContent, '1');
});

test('knowledge cache retains undated populated entries and ranks scoped offline results', async () => {
    const { ctx, search } = runtime();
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
        if (name === 'comick') {
            for (const [done, label] of [[true, 'Completed'], [false, 'Ongoing']]) {
                assert.equal(display[method]({ ...item, translation_completed: done }).format, label + ' Translation');
            }
        }
    }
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
