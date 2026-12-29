'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { makeMiniEl } = require('./helpers/mini_dom_harness.cjs');

const ROOT = path.resolve(__dirname, '..');

function runFile(rel, ctx) {
    const filename = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(filename, 'utf8'), ctx, { filename });
}

test('FandomCSUI_Renderer renders loading, errors, empty states, result cards, image fallback chain, and WikiManager add', () => {
    const addedDomains = [];
    const alerts = [];
    let loadingVal = true;
    const ctx = {
        console: { log() {}, warn() {}, error() {} },
        URL, parseInt, encodeURIComponent,
        alert: (m) => alerts.push(m),
        document: {
            createElement: (tag) => makeMiniEl(tag),
            createDocumentFragment: () => makeMiniEl('fragment'),
        },
        FandomCSCore: { setLoading: (v) => { loadingVal = v; } },
        EveFaviconUtils: { getBestEffortSrc: (d) => `https://favicon.invalid/${d}` },
        WikiManager: {
            fandomDomains: [{ domain: 'existing.fandom.com' }],
            addFandomDomainFromDiscovery: (link, title, img) => addedDomains.push({ link, title, img }),
        },
    };
    ctx.window = ctx;
    vm.createContext(ctx);
    runFile('js/modules/features/scraper/search/fandom-community/fandom-cs-ui-components/ui-renderer.js', ctx);

    const R = ctx.FandomCSUI_Renderer;
    const elements = {
        resultsDiv: makeMiniEl('div'),
        searchBtn: makeMiniEl('button'), resetBtn: makeMiniEl('button'),
        prevBtn: makeMiniEl('button'), nextBtn: makeMiniEl('button'),
    };
    R.updateLoadingState(elements, true);
    assert.equal(elements.searchBtn.disabled, true);
    assert.equal(elements.prevBtn.disabled, true);
    R.updateLoadingState(elements, false);
    assert.equal(elements.searchBtn.disabled, false);

    R.showError(elements, 'Quota exceeded');
    assert.ok(elements.resultsDiv.querySelector('p.error'));
    R.showManualSearchMessage(elements, 'zelda wiki');
    assert.equal(loadingVal, false);
    assert.ok(elements.resultsDiv.querySelector('a'));
    R.showInfoMessage(elements, '<span>Info</span>');
    assert.ok(elements.resultsDiv.querySelector('.info-message'));

    // Empty page 1 vs page 2
    R.displayResults(elements, [], 1);
    assert.match(elements.resultsDiv.querySelector('p').textContent, /No results found/);
    R.displayResults(elements, [], 2);
    assert.match(elements.resultsDiv.querySelector('p').textContent, /No more results/);

    // Render cards: one new with pagemap image, one already added with favicon fallback
    R.displayResults(elements, [
        {
            link: 'https://newgame.fandom.com/wiki/Home', title: 'NewGame Wiki', snippet: 'Info',
            pagemap: { cse_image: [{ src: 'https://cdn.invalid/logo.png' }] },
        },
        {
            link: 'https://existing.fandom.com/wiki/Main', htmlTitle: '<b>Existing</b>',
            pagemap: { cse_thumbnail: [{ src: 'https://cdn.invalid/thumb.png' }] },
        },
        { link: 'https://favicononly.fandom.com/wiki/X', title: 'Favicon Wiki' },
    ], 1);
    const cards = elements.resultsDiv.querySelectorAll('.fandom-result');
    assert.equal(cards.length, 3);

    // Image onerror 3-stage fallback chain: original -> apple-touch -> SVG -> display:none
    const img = cards[0].querySelector('img');
    img.onerror();
    assert.match(img.src, /apple-touch-icon\.png/);
    img.onerror();
    assert.match(img.src, /^data:image\/svg\+xml/);
    img.onerror();
    assert.equal(img.style.display, 'none');

    // Add button adds domain and disables itself; existing domain starts disabled
    const addBtn0 = cards[0].querySelector('button.add-wiki-btn');
    assert.equal(addBtn0.disabled, false);
    addBtn0.onclick({ preventDefault() {}, stopPropagation() {} });
    assert.equal(addBtn0.textContent, 'Added');
    assert.equal(addBtn0.disabled, true);
    assert.equal(addedDomains.length, 1);

    const addBtn1 = cards[1].querySelector('button.add-wiki-btn');
    assert.equal(addBtn1.disabled, true);
    assert.equal(addBtn1.textContent, 'Added');
});

test('DirectSearchTestRunner exercises online/offline mode switches and full diagnostic test runner', async () => {
    const ctx = {
        console: { log() {}, warn() {}, error() {} },
        navigator: { onLine: true },
        DirectSearch: {
            version: '2.1', _initialized: true, _functional: false, _offlineMode: false,
            checkFunctionality: async () => true,
            discoverWikipedia: async () => [{ title: 'Test', fallback: false }],
            searchFandom: async () => [{ title: 'Fandom', fallback: true }],
            setupFallbackMethods() {},
            testEndpointAccess() {},
        },
        ConnectivityTest: {
            getStatus: () => ({ online: true, canAccessWikipedia: true, canAccessFandom: true, needsCorsProxy: false }),
        },
    };
    ctx.window = ctx;
    vm.createContext(ctx);
    runFile('js/modules/features/scraper/search/direct-search-test-components/dst-runner.js', ctx);

    const runner = ctx.DirectSearchTestRunner;
    runner.init();
    assert.equal(runner.forceOfflineMode(), true);
    assert.equal(ctx.DirectSearch._offlineMode, true);
    assert.equal(runner.forceOnlineMode(), true);
    assert.equal(ctx.DirectSearch._offlineMode, false);

    const res = await runner.runTests();
    assert.equal(res.exists, true);
    assert.equal(res.onlineStatus, true);
    assert.equal(res.searchTests.wikipedia.success, true);
    assert.equal(res.searchTests.fandom.fallback, true);
    assert.equal(res.connectivity.online, true);

    // Error paths & missing module guard
    ctx.DirectSearch.checkFunctionality = async () => { throw new Error('offline'); };
    ctx.DirectSearch.discoverWikipedia = async () => { throw new Error('wiki err'); };
    ctx.DirectSearch.searchFandom = async () => { throw new Error('fandom err'); };
    const errRes = await runner.runTests();
    assert.equal(errRes.onlineStatus, false);
    assert.equal(errRes.searchTests.wikipedia.success, false);
    assert.equal(errRes.searchTests.fandom.success, false);

    ctx.DirectSearch = null;
    assert.equal(runner.forceOnlineMode(), false);
    assert.equal(runner.forceOfflineMode(), false);
    assert.equal((await runner.runTests()).exists, false);
});

test('LoadCore wires listeners, completes loading, deduplicates timestamped scripts, and resolves/rejects loadScript', async () => {
    const head = makeMiniEl('head');
    const errorDisplay = makeMiniEl('div', 'errorDisplay');
    const initialLoading = makeMiniEl('div', 'initialLoading');
    const loadingStatus = makeMiniEl('div', 'loadingStatus');
    const mainEl = makeMiniEl('main');
    const docListeners = Object.create(null);
    const winListeners = Object.create(null);
    let suppressed = 0;
    let repaired = 0;
    let monitorWired = 0;

    const ctx = {
        console: { log() {}, warn() {}, error() {} },
        Date, Promise, Error,
        location: { protocol: 'file:' },
        setTimeout: (fn) => { fn(); return 1; },
        document: {
            head,
            createElement: (tag) => makeMiniEl(tag),
            getElementById: (id) => ({ errorDisplay, initialLoading, loadingStatus }[id] || null),
            querySelector: (sel) => (sel === 'main' ? mainEl : null),
            addEventListener: (t, fn) => { (docListeners[t] = docListeners[t] || []).push(fn); },
        },
        addEventListener: (t, fn) => { (winListeners[t] = winListeners[t] || []).push(fn); },
        LoadMonitor: { setupErrorSectionRemover: () => { monitorWired += 1; } },
        ErrorSuppressor: { suppressAllErrors: () => { suppressed += 1; } },
        repairApplication: () => { repaired += 1; },
    };
    ctx.window = ctx;
    vm.createContext(ctx);
    runFile('js/modules/features/scraper/core/html-loader-components/load-core.js', ctx);

    const core = ctx.LoadCore;
    core.init();
    assert.equal(core._initialized, true);
    assert.equal(core.checkIfLocal(), true);

    for (const fn of docListeners.DOMContentLoaded || []) fn();
    assert.equal(monitorWired, 1);
    assert.equal(suppressed, 1);
    assert.equal(initialLoading.style.display, 'none');
    assert.equal(mainEl.style.display, 'block');

    for (const fn of winListeners.load || []) fn();
    assert.equal(repaired, 1);

    // addScriptWithTimestamp loads, deduplicates, and handles error
    core.addScriptWithTimestamp('js/modA.js');
    core.addScriptWithTimestamp('js/modA.js'); // duplicate skipped
    assert.equal(head.children.length, 1);
    head.children[0].onload();
    assert.deepEqual([...ctx.loadedScripts], ['js/modA.js']);
    assert.match(loadingStatus.textContent, /Loaded 1 modules/);

    core.addScriptWithTimestamp('js/modBad.js');
    head.children[1].onerror(new Error('404'));
    assert.deepEqual([...ctx.failedScripts], ['js/modBad.js']);

    // Promise loadScript resolves on onload and rejects on onerror
    const okP = core.loadScript('js/ok.js');
    head.children.at(-1).onload();
    assert.equal(await okP, 'js/ok.js');

    const failP = core.loadScript('js/fail.js');
    head.children.at(-1).onerror(new Error('net'));
    await assert.rejects(() => failP, /Failed to load script/);
});
