'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { createBrowserVm, loadIntoVm } = require('./helpers/browser_vm_harness.cjs');

const base = 'js/modules/features/scraper/';
const query = 'Blue & Gold';
const unavailable = async () => { throw Error('offline'); };
const response = search => ({ ok: true, json: async () => ({ query: { search } }) });

function direct(extra = {}) {
    const jobs = [], registry = new Map();
    const { ctx } = createBrowserVm({
        navigator: { onLine: true },
        setTimeout: job => jobs.push(job),
        globals: { URL, fetch: unavailable, ModuleRegistry: { register: (k, v) => registry.set(k, v) }, ...extra },
    });
    ctx.window = ctx;
    for (const file of ['ds-core', 'wikipedia-core', 'wikipedia-api', 'wikipedia-logic',
        'wikipedia-fallbacks', 'fandom-core', 'fandom-logic', 'fandom-fallbacks']) {
        loadIntoVm(ctx, base + 'search/direct-search/' + file + '.js');
    }
    loadIntoVm(ctx, base + 'search/direct-search.js');
    const api = registry.get('DirectSearch');
    api.init();
    assert.equal(jobs.length, 1);
    return { ctx, api, probe: jobs[0] };
}

test('network probing prefers cached availability, then API, proxy and reachability in order', async () => {
    const requests = [];
    const { ctx, api, probe } = direct({
        ConnectivityTest: { getStatus: () => ({ canAccessWikipedia: true }) },
        fetch: async (url, opts) => { requests.push([opts.method, url]); return { ok: false }; },
        CORSProxyManager: { fetch: async url => { requests.push(['proxy', url]); return { ok: false }; } },
    });
    assert.equal(await api.checkFunctionality(), true);
    assert.deepEqual(requests, []);
    delete ctx.ConnectivityTest;
    assert.equal(await api.checkFunctionality(), true);
    assert.deepEqual(requests.map(r => r[0]), ['GET', 'proxy', 'HEAD']);
    assert.match(requests[0][1], /origin=\*/);
    assert.doesNotMatch(requests[1][1], /origin=/);
    ctx.navigator.onLine = false;
    probe();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(api._offlineMode, true);
    assert.equal(api._functional, true);
    assert.equal(requests.length, 3);
    ctx.navigator.onLine = true;
    ctx.fetch = unavailable;
    assert.equal(await api.checkFunctionality(), false);
    ctx.CORSProxyManager.fetch = async () => ({ ok: true });
    assert.equal(await api.checkFunctionality(), true);
    assert.equal(api._offlineMode, false);
    delete ctx.fetch;
    assert.equal(await api.checkFunctionality(), false);
});

test('Wikipedia falls through malformed proxy JSON, keeps relevant articles and preserves query encoding', async () => {
    const attempts = [];
    const { ctx, api } = direct({
        CORSProxyManager: { fetch: async url => { attempts.push(url); return { json: unavailable }; } },
        EveOS: { API: { Core: { fetchWikimediaResponse: async url => {
            attempts.push(url);
            return response(['List of Blue', 'Episode guide', 'Blue cast', 'Portal:Blue', 'History of Blue',
                'Blue soundtrack', 'Other franchise', 'Blue season 2', 'Blue chapter 3', query, query + ' series']
                .map(title => ({ title, snippet: 'article' })));
        } } } },
    });
    const articles = await api.discoverWikipedia(query);
    assert.equal(attempts.length, 2);
    assert.equal(attempts[0], attempts[1]);
    assert.equal(new URL(attempts[0]).searchParams.get('srsearch'), query);
    assert.deepEqual(Array.from(articles, r => r.title), [query, query + ' series']);
    assert.equal(articles[0].url, 'https://en.wikipedia.org/wiki/Blue_%26_Gold');
    ctx.CORSProxyManager.fetch = async () => response([{ title: 'Other (disambiguation)' }, { title: 'Blue cast' }]);
    assert.equal((await api.discoverWikipedia(query))[0].title, 'Blue cast');
    assert.equal(attempts.length, 2);
    delete ctx.CORSProxyManager;
    delete ctx.EveOS;
    ctx.fetch = async () => ({ ok: false, status: 503 });
    ctx.WikipediaDiscovery = { discover: async q => [{ title: q }] };
    assert.equal((await api.discoverWikipedia(query))[0].title, query);
    ctx.WikipediaDiscovery.discover = unavailable;
    const choices = await api.discoverWikipedia(query);
    assert.deepEqual(Array.from(choices, r => r.source), ['wikipedia', 'external']);
    assert.ok(choices.every(r => r.fallback && r.url.includes(encodeURIComponent(query))));
});

test('Fandom respects provider precedence from native search through cards, discovery and the local list', async () => {
    const calls = [];
    const { ctx, api } = direct({
        FandomSearch: { search: async q => [{ title: q }] },
        CORSProxyManager: { fetch: async url => {
            calls.push(url);
            return { text: async () => '<a class="wiki-card" href="https://blue.fandom.com/wiki/Home">' +
                '<h3><b>Blue</b> Wiki</h3><p> A <em>world</em> </p><img src="blue.png"></a>' };
        } },
    });
    assert.equal((await api.searchFandom(query))[0].title, query);
    assert.deepEqual(calls, []);
    ctx.FandomSearch.search = unavailable;
    const [card] = await api.searchFandom(query);
    assert.deepEqual([card.title, card.snippet, card.thumbnail, card.domain],
        ['Blue Wiki', 'A world', 'blue.png', 'blue.fandom.com']);
    assert.equal(new URL(calls[0]).searchParams.get('q'), query);
    ctx.CORSProxyManager.fetch = unavailable;
    ctx.Discovery = { findWikis: async () => [{ title: 'discovered' }] };
    assert.equal((await api.searchFandom('Blue'))[0].title, 'discovered');
    ctx.Discovery.findWikis = unavailable;
    ctx.PopularWikis = { getPopularWikis: () => [
        { name: 'Ocean', domain: 'blue.fandom.com' }, { name: 'Other', domain: 'other.fandom.com' },
    ] };
    const local = await api.searchFandom('BLUE');
    assert.equal(local.length, 1);
    assert.equal(local[0].fromPopular, true);
    assert.equal(local[0].url, 'https://blue.fandom.com');
    const suggested = await api.searchFandom('Red Moon');
    assert.deepEqual(Array.from(suggested, r => r.domain), ['redmoon.fandom.com', 'red-moon.fandom.com', undefined]);
    assert.equal(suggested[2].url, 'https://www.fandom.com/search?q=Red%20Moon');
});

test('Bing fallback honors opt-out and keeps one result per distinct community origin', async () => {
    const calls = [];
    const { api, ctx } = direct({
        CORSProxyManager: { fetch: async url => { calls.push(url); return { text: async () => 'fixture' }; } },
        DOMParser: class {
            parseFromString() {
                return { querySelectorAll: () => ['bad url', 'https://www.fandom.com/', 'https://community.fandom.com/',
                    'https://blue.fandom.com/wiki/Home', 'https://blue.fandom.com/wiki/Other'].map(href => ({
                    querySelector: key => key === 'h2 a' ? { href, textContent: 'Blue Wiki | Fandom' } : { textContent: 'x'.repeat(250) },
                })) };
            }
        },
    });
    assert.equal(api.toggleBingFallback(false), false);
    assert.equal(await ctx.DirectSearchFandom.performBingFallback('Blue'), null);
    assert.deepEqual(calls, []);
    assert.equal(ctx.localStorage.getItem('directSearch_useBingFallback'), 'false');
    api.toggleBingFallback();
    assert.equal(api.isBingFallbackEnabled(), true);
    const results = await api.searchFandom('Blue');
    assert.equal(new URL(calls.at(-1)).searchParams.get('q'), 'Blue wiki fandom');
    assert.equal(results.length, 1);
    assert.deepEqual([results[0].title, results[0].url, results[0].snippet.length, results[0].fromBing],
        ['Blue Wiki', 'https://blue.fandom.com', 200, true]);
});

test('fallback adapters route callback providers, missing modules and offline search without live requests', async () => {
    const { ctx } = direct();
    const missing = [];
    ctx.ErrorNotifier = { showError: message => missing.push(message) };
    const wiki = ctx.DirectSearchWikipedia.getFallbackSearch();
    assert.equal((await wiki(query)).length, 0);
    assert.equal(missing.length, 1);
    ctx.WikipediaDiscovery = { discover: (q, done) => done([{ title: q }]) };
    assert.equal((await wiki(query))[0].title, query);
    ctx.GlobalFix = { discoverWikipedia: async () => ['preferred'] };
    assert.deepEqual(await wiki(query), ['preferred']);
    const fandom = ctx.DirectSearchFandom.getFallbackSearch();
    const calls = [];
    ctx.CORSProxyManager = { fetch: async url => {
        calls.push(url);
        return { ok: true, json: async () => ({ items: [{ name: 'Ocean', description: 'Guide' }] }) };
    } };
    const [hit] = await fandom(query);
    assert.deepEqual([hit.title, hit.snippet, hit.type], ['Ocean', 'Guide', 'community']);
    ctx.DirectSearchCore._offlineMode = true;
    const offline = await fandom(query);
    assert.equal(calls.length, 1);
    assert.deepEqual(Array.from(offline, r => r.source), ['fandom', 'external']);
    assert.ok(offline.every(r => r.fallback));
});

test('direct-search repair fills missing methods without replacing healthy providers', async () => {
    const { ctx } = direct();
    loadIntoVm(ctx, base + 'core/global-fix-components/fix-direct-search.js');
    const fix = () => ctx.FixDirectSearch.fixDirectSearch();
    const liveSearch = ctx.DirectSearch.searchFandom;
    fix();
    assert.equal(ctx.DirectSearch.searchFandom, liveSearch);
    ctx.DirectSearch = null;
    fix();
    const stub = ctx.DirectSearch;
    assert.equal(stub._offlineMode, true);
    assert.equal(await stub.testEndpointAccess(), false);
    assert.equal(await stub.checkFunctionality(), false);
    assert.equal((await stub.searchWikipedia(query))[0].source, 'wikipedia');
    assert.equal((await stub.searchFandom(query))[0].source, 'fandom');
    ctx.WikipediaDiscovery = { discover: (q, done) => done([q]) };
    assert.deepEqual(await stub.discoverWikipedia(query), [query]);
    for (const healthy of [false, true]) {
        ctx.DirectSearch = { _functional: healthy };
        fix();
        assert.equal(ctx.DirectSearch._functional, true);
        assert.equal(ctx.DirectSearch._offlineMode, !healthy);
        assert.deepEqual(await ctx.DirectSearch.discoverWikipedia(query), [query]);
        if (!healthy) {
            for (const method of ['searchWikipedia', 'searchFandom']) {
                const [row] = await ctx.DirectSearch[method](query);
                assert.equal(row.fallback, true);
                assert.ok(row.url.includes(encodeURIComponent(query)));
            }
        }
    }
});

function discoveryRig(overrides = {}) {
    const calls = [], events = [];
    const { ctx } = createBrowserVm({ globals: {
        URL, fetch: async (url, { method }) => { calls.push([method, url]); return { ok: true }; },
        EventBus: { subscribe: (...args) => events.push(args) },
        BrowserEmulator: { renderUrl() {} },
        ...overrides,
    } });
    ctx.window = ctx;
    for (const file of ['core', 'google-integration', 'direct-search', 'discovery-strategy-google',
        'discovery-strategy-fandom', 'search-coordinator']) {
        loadIntoVm(ctx, base + 'discovery/fandom-discovery/' + file + '.js');
    }
    return { ctx, api: ctx.FandomDiscovery, calls, events };
}

const wiki = name => ({ url: 'https://' + name + '.fandom.com', name });
const urls = rows => Array.from(rows, row => row.url);

test('discovery honors provider settings without a Google probe and generates distinct guesses only', async () => {
    const { api, calls, ctx } = discoveryRig({
        GoogleSearchScraper: { searchOptions: { googleSearchEnabled: false, fandomSearchEnabled: true } },
    });
    const results = await api.searchFandom('blue Moon');
    assert.deepEqual(calls, []);
    assert.deepEqual(urls(results), [wiki('bluemoon').url, wiki('bluemoon-wiki').url]);
    assert.ok(results.every(r => r.name === 'Blue Moon Wiki' && r.generated && !r.verified));
    assert.deepEqual(urls(await api.searchFandom('!?')), []);
    assert.deepEqual(urls(await ctx.FandomSearch.searchFandomWikis('star')), [wiki('star').url, wiki('star-wiki').url]);
    assert.deepEqual(calls, []);
});

test('discovery merges direct and structured supplemental results once without editing the original list', async () => {
    const original = Object.freeze([wiki('planet')]);
    const { ctx, api, events } = discoveryRig({ FandomSearch: { searchFandomWikis: async () => original,
        searchFandomWikisLocal: async () => [wiki('planet'), wiki('star')] } });
    api.init();
    assert.deepEqual(events.map(([key]) => key), ['fandom-search-initiated']);
    assert.deepEqual(urls(await ctx.FandomSearch.searchFandomWikis('planet')), [wiki('planet').url]);
    const rows = await ctx.FandomSearch.searchFandomWikis('planet', { useDiscovery: true, useGoogleSearch: false });
    assert.deepEqual(urls(rows), [wiki('planet').url, wiki('star').url]);
    assert.equal(original.length, 1);
    ctx.FandomSearch.searchFandomWikisLocal = unavailable;
    ctx.PopularWikis = { searchWikis: async () => [wiki('popular')] };
    assert.deepEqual(urls(await api.searchFandom('p', { useGoogleSearch: false })), [wiki('popular').url]);
    ctx.PopularWikis.searchWikis = unavailable;
    ctx.DomainGenerator = { generateFandomDomains: () => [wiki('generated')] };
    assert.deepEqual(urls(await api.searchFandom('p', { useGoogleSearch: false })), [wiki('generated').url]);
});

test('only the newest discovery can publish its results or end the active search', async () => {
    const jobs = new Map();
    const { api } = discoveryRig({ FandomSearch: {
        searchFandomWikisLocal: term => new Promise(resolve => jobs.set(term, resolve)),
    } });
    const start = term => api.discoverFandomCommunities(term, { useFandomSearch: true });
    const a = start('a'), b = start('b'), c = start('c');
    jobs.get('b')([wiki('b')]);
    assert.equal((await b).searchMethod, 'fandom');
    assert.equal(api.isSearchInProgress(), true);
    assert.equal(api.getLastSearchTerm(), '');
    jobs.get('c')([wiki('c')]);
    assert.equal((await c).success, true);
    assert.equal(api.isSearchInProgress(), false);
    jobs.get('a')([wiki('a')]);
    assert.deepEqual(urls((await a).results), [wiki('a').url]);
    assert.equal(api.getLastSearchTerm(), 'c');
    assert.deepEqual(urls(api.getLastSearchResults()), [wiki('c').url]);
});

test('Google discovery accepts both result formats, skips direct on success and recovers after failure', async () => {
    const warnings = [], local = [];
    const { ctx, api, calls } = discoveryRig({
        ErrorNotifier: { showGoogleSearchError: error => warnings.push(error.message) },
        GoogleSearchScraper: { searchOptions: { prioritizeGoogleSearch: true, fandomSearchEnabled: true },
            scrapeGoogleForFandomWikis: async () => [wiki('first')] },
        FandomSearch: { searchFandomWikisLocal: async term => { local.push(term); return [wiki('local')]; } },
    });
    assert.deepEqual(urls(await api.searchFandom('test')), [wiki('first').url]);
    assert.deepEqual(calls, [['HEAD', 'https://www.google.com/favicon.ico']]);
    ctx.GoogleSearchScraper.scrapeGoogleForFandomWikis = async () => ({ success: true, results: [wiki('second')] });
    assert.deepEqual(urls(await api.searchFandom('test', { useDirectFandom: false })), [wiki('second').url]);
    assert.deepEqual(local, []);
    ctx.GoogleSearchScraper.scrapeGoogleForFandomWikis = unavailable;
    assert.deepEqual(urls(await api.searchFandom('back')), [wiki('local').url]);
    assert.match(warnings[0], /offline/);
    ctx.fetch = unavailable;
    assert.deepEqual(urls(await api.searchFandom('network')), [wiki('local').url]);
    delete ctx.BrowserEmulator;
    assert.deepEqual(urls(await api.searchFandom('browser')), [wiki('local').url]);
    assert.match(warnings.at(-1), /BrowserEmulator/);
    assert.deepEqual(local, ['back', 'network', 'browser']);
});

test('installed Fandom strategy returns distinct guesses and merges local and remote formats by URL', async () => {
    const { ctx } = createBrowserVm({ globals: { URL } });
    ctx.window = ctx;
    for (const file of ['logic/strategy', 'logic']) {
        loadIntoVm(ctx, base + 'discovery/fandom-search-components/' + file + '.js');
    }
    const engine = ctx.FandomSearch;
    assert.deepEqual(urls(await engine.searchFandomWikis('A B')), [wiki('ab').url, wiki('ab-wiki').url]);
    assert.deepEqual(urls(await engine.searchFandomWikis('?!')), []);
    engine.searchFandomWikisLocal = async () => ({ results: [wiki('a')] });
    ctx.GoogleSearchScraper = { localFandomSearch: async () => ({ results: [wiki('a'), wiki('b')] }) };
    assert.deepEqual(urls(await engine.searchFandomWikis('ab', { useGoogleSearch: true })), [wiki('a').url, wiki('b').url]);
    ctx.GoogleSearchScraper.localFandomSearch = async () => [wiki('c'), wiki('a')];
    assert.deepEqual(urls(await engine.searchFandomWikis('ac', { useGoogleSearch: true })), [wiki('a').url, wiki('c').url]);
    engine.searchFandomWikisLocal = unavailable;
    ctx.GoogleSearchScraper.localFandomSearch = unavailable;
    ctx.DomainGenerator = { generateFandomDomains: () => ['star.fandom.com', { domain: 'moon.fandom.com' }] };
    assert.deepEqual(urls(await engine.searchFandomWikis('ab')), [wiki('star').url, wiki('moon').url]);
});
