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

test('Scraper wdi-wikipedia.js: hybrid article merge, deep sync, add entry & category search', async () => {
    const input = makeMiniEl('input', 'wikiDiscoveryInput');
    input.value = 'Berserk';
    const resultsDiv = { innerHTML: '' };
    const loadingStates = [];
    const renderedCalls = [];
    const syncedUpdates = [];
    const addedEntries = [];
    const categoryRenders = [];
    const timeouts = [];
    let refreshed = 0;

    const ctx = vm.createContext({
        console: { log() {}, warn() {}, error() {} },
        Object, Array, Set, Map, String, Number, Date, Promise, encodeURIComponent,
        setTimeout: (fn) => { timeouts.push(fn); return timeouts.length; },
        alert: () => {},
        document: {
            getElementById: (id) => ({ wikiDiscoveryInput: input, wikiDiscoveryResults: resultsDiv }[id] || null),
        },
        WDIUI: {
            updateLoadingIndicator: (on, msg) => loadingStates.push([on, msg]),
            markButtonAsAdded: (btn) => { btn.added = true; },
            updateDiscoveryButtonStatus: () => {},
            renderCategoryResults: (cats, div) => categoryRenders.push([cats.length, div]),
            showError: (_id, msg) => { resultsDiv.innerHTML = msg; },
        },
        CacheManager: { logSearch: () => {} },
        SWOrchestrator: {
            searchManagedWikipedia: async () => [{ title: 'Berserk (manga)', url: 'https://en.wikipedia.org/wiki/Berserk', description: 'Dark fantasy' }],
        },
        WikipediaDiscovery: {
            discover: (_q, cb) => cb([
                { title: 'Berserk (manga)', url: 'https://en.wikipedia.org/wiki/Berserk' }, // duplicate URL skipped
                { title: 'Berserk Characters', snippet: 'Linked from: berserk' },
            ]),
            fetchThumbnails: async (list) => list.map((x) => ({ ...x, thumbnail: 'https://img.test/t.jpg' })),
        },
        ResultProcessor: { enrich: (list) => list.map((x) => ({ ...x, enriched: true })) },
        SearchUIRenderer: {
            renderWikipediaDiscoveryResults: (items, container, opts) => {
                renderedCalls.push({ items, container, opts });
                opts.isAdded(items[0]);
                const fakeBtn = {};
                opts.onAdd('New Title', 'https://img.test/n.jpg', fakeBtn);
                opts.onItemClick({}, items[0].url);
            },
        },
        WikiManager: {
            wikiEntries: [{ title: 'Berserk' }],
            handleWikiResultClick: () => {},
            addWikiEntry: (title, _u, img) => { addedEntries.push([title, img]); return { title }; },
            refreshCacheStores: () => { refreshed += 1; },
            renderWikiEntryList: () => { refreshed += 1; },
        },
        CacheWikipedia: {
            updateWikipediaEntryData: async (title, data) => { syncedUpdates.push([title, data]); },
        },
        EveOS: {
            API: {
                Core: {
                    fetchWikimediaJson: async () => ({ query: { search: [{ title: 'Category:Berserk' }] } }),
                },
            },
        },
    });
    ctx.window = ctx;
    runRel(ctx, 'js/modules/features/scraper/wiki/wiki-discovery-integration/wiki-discovery-components/wdi-wikipedia.js');
    ctx.WikiDiscoveryIntegration = ctx.WDIWikipedia;

    await ctx.WDIWikipedia.searchWikiArticles();
    assert.equal(renderedCalls.length, 1);
    assert.equal(renderedCalls[0].items.length, 2);
    assert.equal(renderedCalls[0].items[0].isManaged, true);
    assert.equal(addedEntries.length, 1);
    assert.ok(syncedUpdates.length >= 1);
    timeouts.pop()();
    assert.equal(refreshed, 2);

    // Category search success + empty result
    await ctx.WDIWikipedia.searchWikiCategories();
    assert.equal(categoryRenders[0][0], 1);
    ctx.EveOS.API.Core.fetchWikimediaJson = async () => ({ query: { search: [] } });
    await ctx.WDIWikipedia.searchWikiCategories();
    assert.match(resultsDiv.innerHTML, /No categories found/);

    // Empty article results branch
    ctx.SWOrchestrator.searchManagedWikipedia = async () => [];
    ctx.WikipediaDiscovery.discover = (_q, cb) => cb([]);
    await ctx.WDIWikipedia.searchWikiArticles();
    assert.match(resultsDiv.innerHTML, /No results found/);
});

test('Scraper BrowserEmulator: be-utils, local-strategy & be-render-orchestrator contracts', async () => {
    const cacheMap = new Map();
    let xhrBehavior = { status: 200, text: '<html><body><p>XHR rendered content with enough bytes to pass length checks</p></body></html>' };
    let scriptMode = 'success';
    const head = makeMiniEl('head');
    head.appendChild = function (node) {
        this.children.push(node);
        node.parentElement = this;
        const m = String(node.src || '').match(/callback=window\.(renderCallback\w+)/);
        if (m && scriptMode === 'success') {
            ctx[m[1]]('<html><body><p>JSONP rendered HTML content</p></body></html>');
        } else if (scriptMode === 'error') {
            node.onerror?.(new Error('script fail'));
        }
    };

    class FakeXHR {
        open(m, u) { this.method = m; this.url = u; }
        setRequestHeader() {}
        getAllResponseHeaders() { return 'content-type: text/html\r\n'; }
        send() {
            if (xhrBehavior.error) { this.onerror?.(); return; }
            this.status = xhrBehavior.status;
            this.statusText = 'OK';
            this.responseText = xhrBehavior.text;
            this.onload?.();
        }
    }

    const validHtml = '<html><body>' + 'x'.repeat(120) + '<div data-render-signature="1">ok</div></body></html>';
    const ctx = vm.createContext({
        console: { log() {}, warn() {}, error() {} },
        Object, Array, String, Number, Date, Math, JSON, URL, Promise, Error, RegExp,
        Headers: class Headers { constructor(o) { this.map = o; } },
        XMLHttpRequest: FakeXHR,
        setTimeout: () => 1,
        clearTimeout: () => {},
        document: {
            head,
            createElement: (tag) => {
                const el = makeMiniEl(tag);
                el.removeChild = (c) => { el.children = el.children.filter((x) => x !== c); };
                return el;
            },
        },
        DOMParser: class {
            parseFromString() {
                const g = makeMiniEl('div');
                g.className = 'g';
                const a = makeMiniEl('a');
                a.href = 'https://docs.example.com/page';
                const h3 = makeMiniEl('h3');
                h3.textContent = 'Example Doc';
                const desc = makeMiniEl('div');
                desc.className = 'VwiC3b';
                desc.textContent = 'Helpful snippet';
                g.appendChild(a); g.appendChild(h3); g.appendChild(desc);
                return { querySelectorAll: () => [g] };
            }
        },
        CacheManager: {
            get: async (k) => cacheMap.get(k) ?? null,
            set: async (k, v) => { cacheMap.set(k, v); },
        },
        CORSProxyManager: {
            fetch: async () => ({ ok: true, text: async () => validHtml }),
        },
        BrowserEmulator: {
            _initialized: false,
            _jsRenderProxies: ['p1'],
            _config: {
                disabledDomains: ['blocked.test'],
                requireRenderSignature: false,
                renderTimeout: 5000,
                proxyTimeout: 2000,
                iframeTimeout: 2000,
                cacheResults: true,
                cacheTimeToLive: 60000,
                useCORSProxies: true,
            },
            init() { this._initialized = true; },
        },
    });
    ctx.window = ctx;
    head.removeChild = (c) => { head.children = head.children.filter((x) => x !== c); };

    runRel(ctx, 'js/modules/features/scraper/utils/browser-emulator/be-utils.js');
    runRel(ctx, 'js/modules/features/scraper/utils/browser-emulator/local-strategy.js');
    runRel(ctx, 'js/modules/features/scraper/utils/browser-emulator/be-render-orchestrator.js');

    const be = ctx.BrowserEmulator;
    // be-utils domain rules, validation, Google result parser
    assert.equal(be._isDisabledDomain('https://sub.blocked.test/x'), true);
    assert.equal(be._isDisabledDomain('https://cse.google.com/cse'), true);
    assert.equal(be._isDisabledDomain('https://allowed.test/page'), false);
    be.disableForDomain('https://Extra.Test/foo');
    assert.equal(be._isDisabledDomain('extra.test/bar'), true);
    be.enableForDomain('extra.test');
    assert.equal(be._isDisabledDomain('extra.test/bar'), false);
    assert.equal(be._validateRenderedContent('short'), false);
    assert.equal(be._validateRenderedContent(validHtml), true);
    be._config.requireRenderSignature = true;
    assert.equal(be._validateRenderedContent(validHtml), true);
    be._config.requireRenderSignature = false;

    const parsed = be.parseGoogleResults('<div class="g">...</div>');
    assert.equal(parsed.length, 1);
    assert.equal(parsed[0].domain, 'docs.example.com');

    // local-strategy fetch polyfill + CORSProxy -> XHR -> JSONP -> all-failed cascade
    be._setupFetchPolyfill();
    const polyRes = await ctx.fetch('https://allowed.test/p', { headers: { 'X-Test': '1' } });
    assert.equal(polyRes.status, 200);
    assert.match(await polyRes.text(), /XHR rendered/);

    // renderUrl via local CORSProxyManager + cache write + cache hit
    const html1 = await be.renderUrl('https://allowed.test/item', { method: 'local' });
    assert.equal(html1, validHtml);
    assert.equal(cacheMap.get('browserEmulator_https://allowed.test/item'), validHtml);
    assert.equal(await be.renderUrl('https://allowed.test/item'), validHtml);

    // Disabled domain rejected
    await assert.rejects(() => be.renderUrl('https://blocked.test/p'), /disabled domain/i);

    // Fallback to XHR when CORSProxyManager fails, then JSONP when XHR fails, then reject when all fail
    ctx.CORSProxyManager.fetch = async () => { throw new Error('proxy down'); };
    const htmlXhr = await be.renderUrl('https://allowed.test/xhr', { method: 'local', useCache: false });
    assert.match(htmlXhr, /XHR rendered/);

    xhrBehavior = { error: true };
    const htmlJsonp = await be.renderUrl('https://allowed.test/jsonp', { method: 'local', useCache: false });
    assert.match(htmlJsonp, /JSONP rendered/);

    scriptMode = 'error';
    await assert.rejects(() => be.renderUrl('https://allowed.test/fail', { method: 'local', useCache: false }), /All local rendering methods failed/);

    // Proxy -> iframe cascade + testJSRendering
    be._tryRenderProxies = async () => ({ content: '<html><body>google <script></script></body></html>' });
    assert.equal(await be.testJSRendering(), true);
    be._tryRenderProxies = async () => { throw new Error('pfail'); };
    be._renderWithIframe = async () => '<html><body>iframe ok</body></html>';
    assert.match(await be.renderUrl('https://allowed.test/auto', { useCache: false }), /iframe ok/);
});

test('Scraper direct-search.js & smart-cache-stub.js: facade delegation, emergency fallbacks & smart proxy', async () => {
    const reg = new Map();
    const logged = [];
    const ctx = vm.createContext({
        console: { log() {}, warn() {}, error() {} },
        Object, Array, String, Number, Boolean, Promise, Error,
        ModuleRegistry: { register: (k, v) => reg.set(k, v), get: (k) => reg.get(k) },
        CacheWikipedia: { getEntryData: (n) => ({ name: n }), updateEntryData: () => true },
        CacheFandom: { getDomainData: (d) => ({ domain: d }), updateDomainData: () => true },
        CacheCore: { _isStub: true, get: (k) => `core:${k}`, set: () => true, clear: () => true },
        CacheUI: { viewCache: () => 'viewed' },
    });
    ctx.window = ctx;

    // SmartCacheStub fallback mode -> then live delegation mode
    runRel(ctx, 'js/modules/features/scraper/core/global-fix-components/smart-cache-stub.js');
    const stub = ctx.SmartCacheStub.createSmartCacheManagerStub();
    assert.equal(stub.init(), stub);
    assert.equal(stub.getWikipediaEntryData('A').name, 'A');
    assert.equal(stub.updateWikipediaEntryData('A', {}), true);
    assert.equal(stub.getFandomDomainData('wiki').domain, 'wiki');
    assert.equal(stub.updateFandomDomainData('wiki', {}), true);
    assert.equal(stub.get('k1'), 'core:k1');
    assert.equal(stub.set('k1', 'v1', 10), true);
    assert.equal(stub.clear(), true);
    assert.equal(stub.viewCache(), 'viewed');
    assert.equal(stub.logSearch('q', 'wiki', 1), true);

    // Install real CacheManager in ModuleRegistry -> stub forwards transparently
    const realCalls = [];
    reg.set('CacheManager', {
        _isStub: false,
        init: () => 'real-init',
        get: (k) => `real:${k}`,
        set: (k, v) => { realCalls.push([k, v]); return true; },
        clear: () => { realCalls.push('clear'); return true; },
        logSearch: (q, s) => { logged.push([q, s]); return true; },
        getWikipediaEntryData: (n) => `real-w:${n}`,
        updateWikipediaEntryData: () => 'real-uw',
        getFandomDomainData: (d) => `real-f:${d}`,
        updateFandomDomainData: () => 'real-uf',
        viewCache: () => 'real-view',
    });
    assert.equal(stub.init(), 'real-init');
    assert.equal(stub.get('k2'), 'real:k2');
    assert.equal(stub.getWikipediaEntryData('B'), 'real-w:B');
    assert.equal(stub.getFandomDomainData('D'), 'real-f:D');
    assert.equal(stub.viewCache(), 'real-view');

    // DirectSearch emergency fallback mode (when submodules absent)
    runRel(ctx, 'js/modules/features/scraper/search/direct-search.js');
    const ds = ctx.DirectSearch;
    assert.equal(reg.get('DirectSearch'), ds);
    ds.init();
    assert.equal(await ds.checkFunctionality(), false);
    assert.equal(await ds.testEndpointAccess(), false);
    assert.equal(ds.toggleBingFallback(true), false);
    assert.equal(ds.isBingFallbackEnabled(), false);
    assert.deepEqual([...await ds.executeSearch('')], []);
    const fbWiki = await ds.executeSearch('Berserk', true);
    assert.equal(fbWiki[0].fallback, true);
    const fbFandom = await ds.executeSearch('Berserk', false);
    assert.equal(fbFandom[0].source, 'fandom');
    assert.ok(logged.length >= 2);

    // DirectSearch with live submodules attached (fresh module load without fallback overwrite)
    ctx.DirectSearch = null;
    ctx.DirectSearchCore = { _functional: false, _offlineMode: true, init() {}, checkFunctionality: async () => true, testEndpointAccess: async () => true };
    ctx.DirectSearchWikipedia = { init() {}, discoverWikipedia: async (q) => [{ title: q }], filterWikipediaResults: (r) => r.slice(0, 1) };
    ctx.DirectSearchFandom = { _useBingFallback: false, init() {}, searchFandom: async (q) => [{ title: `f:${q}` }], toggleBingFallback: (v) => v, isBingFallbackEnabled: () => true };
    runRel(ctx, 'js/modules/features/scraper/search/direct-search.js');
    const dsLive = ctx.DirectSearch;
    dsLive.init();
    dsLive._functional = true;
    dsLive._offlineMode = false;
    dsLive._useBingFallback = true;
    assert.equal(dsLive._functional, true);
    assert.equal(dsLive._offlineMode, false);
    assert.equal(dsLive._useBingFallback, true);
    assert.equal(await dsLive.checkFunctionality(), true);
    assert.equal(await dsLive.testEndpointAccess(), true);
    assert.equal((await dsLive.executeSearch('One', true))[0].title, 'One');
    assert.equal((await dsLive.executeSearch('Two', false))[0].title, 'f:Two');
    assert.equal(dsLive.filterWikipediaResults([1, 2], 'q').length, 1);
    assert.equal(dsLive.toggleBingFallback(true), true);
    assert.equal(dsLive.isBingFallbackEnabled(), true);
});
