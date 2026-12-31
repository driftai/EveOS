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
