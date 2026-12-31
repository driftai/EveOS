'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const { ROOT, createBrowserVm, loadIntoVm } = require('./helpers/browser_vm_harness.cjs');
const BASE = 'js/modules/features/scraper/';
const community = 'search/fandom-community/fandom-cs-api-components/';

function lookup({ engine = 'google', results = [], page = 1, scraper = true, term = 'Star Fish', busy = false } = {}) {
    const log = { requests: [], loading: [], errors: [], info: [], engines: [], pages: [], displayed: [] };
    const core = {
        state: { searchEngine: engine, lastSearchTerm: term, isLoading: busy, totalResults: 100 },
        config: { RESULTS_PER_PAGE: 15 },
        setLoading(v) { log.loading.push(v); this.state.isLoading = v; },
        setSearchEngine(v) { this.state.searchEngine = v; },
    };
    const ui = {
        elements: { searchEngineSelector: { value: engine } },
        displayResults(rows, n) { log.displayed.push([Array.from(rows), n]); },
        showInfoMessage(text) { log.info.push(text); },
        showError(text) { log.errors.push(text); },
        updatePagination(...args) { log.pages.push(args); },
        showManualSearchMessage(q) { log.engines.push(['manual', q]); },
    };
    const fallback = {
        performDomainGuessSearch(q) { log.engines.push(['guess', q]); },
        performYahooSearchFallback(q) { log.engines.push(['yahoo', q]); },
        performBraveSearchFallback(q) { log.engines.push(['brave', q]); },
    };
    const bindings = { FandomCSCore: core, FandomCSUI: ui, FandomCSScraper: scraper ? fallback : undefined };
    const h = createBrowserVm({ window: { ...bindings, config: { expandedSearch: { apiKey: 'fixture' } } },
        globals: { ...bindings, URL, fetch: async url => {
            const value = results[log.requests.length];
            log.requests.push(Object.fromEntries(new URL(url).searchParams));
            if (value instanceof Error) throw value;
            return { json: async () => value };
        } } });
    loadIntoVm(h, BASE + community + 'fcsa-process.js');
    h.ctx.FCSAProcess = h.win.FCSAProcess;
    loadIntoVm(h, BASE + community + 'fcsa-fetch.js');
    h.win.FCSAFetch.fetchResults(page);
    return new Promise(resolve => setImmediate(() => resolve({ ...log, core, ui })));
}

test('community search fills one page in order, limits the API and keeps the best link for each wiki', async () => {
    const items = Array.from({ length: 10 }, (_, i) => ({ link: 'https://world' + i + '.fandom.com/wiki/Entry' }));
    const original = { link: 'http://starfish.fandom.com/wiki/User:Bob' };
    items[0] = original;
    const more = ['starfish.fandom.com/wiki/Main_Page', 'starfishplus.fandom.com/', 'fish.fandom.com/wiki/',
        'moon.fandom.com/wiki/Sub/Page', 'world1.fandom.com/wiki/World_Wiki'].map(host => ({ link: 'https://' + host }));
    const result = await lookup({ page: 2, results: [{ items, searchInformation: { totalResults: '1234' } }, { items: more }] });
    assert.deepEqual(result.requests.map(r => [r.start, r.num, r.key, r.q]), [
        ['16', '10', 'fixture', 'Star Fish site:fandom.com -site:www.fandom.com'],
        ['26', '5', 'fixture', 'Star Fish site:fandom.com -site:www.fandom.com'],
    ]);
    assert.equal(result.core.state.totalResults, 100);
    assert.deepEqual(result.loading, [true, false]);
    assert.equal(result.displayed.length, 1);
    const [[rows, page]] = result.displayed;
    assert.equal(page, 2);
    assert.equal(rows.length, 13);
    assert.deepEqual(rows.slice(0, 3).map(r => r.displayLink), ['starfish.fandom.com', 'starfishplus.fandom.com', 'fish.fandom.com']);
    assert.equal(rows[0].link, 'https://starfish.fandom.com');
    assert.equal(rows[0].title, 'Starfish Wiki');
    assert.equal(original.link, 'http://starfish.fandom.com/wiki/User:Bob');
    const partial = await lookup({ results: [{ items }, Error('late offline')] });
    assert.equal(partial.displayed[0][0].length, 10);
    assert.deepEqual(partial.loading, [true, false]);
    const end = await lookup({ page: 8 });
    assert.deepEqual(end.pages, [[8, 7]]);
    assert.deepEqual(end.requests, []);
    assert.deepEqual(end.loading, [true, false]);
    const empty = await lookup({ results: [{}] });
    assert.deepEqual(empty.displayed, [[[], 1]]);
});

test('community search delegates exactly once, distinguishes quotas from network failures and ignores reentry', async () => {
    for (const args of [{ busy: true }, { term: '' }]) {
        const r = await lookup(args);
        assert.deepEqual([r.requests, r.loading, r.engines], [[], [], []]);
    }
    for (const [engine, method] of [['yahoo', 'yahoo'], ['brave', 'brave'], ['domain-guess', 'guess']]) {
        const r = await lookup({ engine });
        assert.deepEqual(r.engines, [[method, 'Star Fish']]);
        assert.deepEqual(r.requests, []);
    }
    for (const code of [403, 429, 503]) {
        const r = await lookup({ results: [{ error: { code } }], scraper: code !== 503 });
        assert.equal(r.core.state.searchEngine, 'yahoo');
        assert.equal(r.ui.elements.searchEngineSelector.value, 'yahoo');
        assert.deepEqual(r.engines, [[code === 503 ? 'manual' : 'yahoo', 'Star Fish']]);
        assert.match(r.info[0], /fallback/i);
    }
    for (const [response, pattern] of [[Error('offline'), /network/i], [{ error: { code: 400, message: 'invalid query' } }, /invalid query/]]) {
        const r = await lookup({ results: [response] });
        assert.match(r.errors[0], pattern);
        assert.deepEqual(r.engines, []);
        assert.deepEqual(r.loading, [true, false]);
    }
});

test('reload isolates broken initializers, preserves ready modules and registers only missing entries', () => {
    const events = [], registry = new Map();
    const h = createBrowserVm({ globals: { forceInitializeAllModules: () => events.push('legacy') } });
    const w = h.win;
    const names = [null, 'Missing', 'Ready', 'Bad', 'Good'];
    Object.assign(w, {
        ForceReloadConfig: { criticalModules: names, modulesToRegister: names },
        Ready: { _initialized: true, init() { events.push('duplicate'); } },
        Bad: { init() { events.push('failed'); throw Error('bad'); } },
        Good: { init() { events.push('good'); this._initialized = true; } },
        ModuleInitializer: { initializeAllModules: () => events.push('all') },
        ModuleRegistry: {
            register(name, obj) { registry.set(name, obj); events.push(name); },
            exists: name => registry.has(name),
            initAllModules: () => events.push('registry'),
        },
    });
    registry.set('Ready', w.Ready);
    h.ctx.ModuleInitializer = w.ModuleInitializer;
    loadIntoVm(h, BASE + 'utils/force-reload/fr-modules-init.js');
    const reload = w.ForceReload;
    reload.ensureRegistry = () => events.push('ensure');
    reload.registerAndInitializeModules();
    assert.equal(registry.get('Good'), w.Good);
    assert.deepEqual(events, ['ensure', 'Bad', 'failed', 'Good', 'good', 'legacy', 'all', 'registry', 'failed']);
    assert.equal(w.Bad._initialized, undefined);
    events.length = 0;
    w.Bad.init = () => events.push('recovered');
    reload.initializeCriticalModules();
    reload.initializeCriticalModules();
    assert.deepEqual(events, ['recovered']);
    assert.equal(w.Bad._initialized, true);
    events.length = 0;
    registry.delete('Good');
    reload.moduleExists = name => registry.has(name);
    reload.registerAndInitializeModules();
    assert.deepEqual(events, ['ensure', 'Good', 'legacy', 'all', 'registry']);
    w.ForceReloadConfig = { criticalModules: null, modulesToRegister: {} };
    events.length = 0;
    reload.initializeCriticalModules();
    reload.registerAndInitializeModules();
    assert.deepEqual(events, ['ensure']);
});

test('search monitor and diagnostics work in an isolated document without a server', async t => {
    const browser = await require('playwright').chromium.launch({ args: ['--disable-gpu-shader-disk-cache'] });
    t.after(() => browser.close());
    const page = await browser.newPage();
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    await page.route('**/*', route => route.fulfill({ contentType: 'text/html', body: '<body><button id="outside">Home</button></body>' }));
    await page.goto('https://fixture.invalid/');
    for (const script of ['loading-indicator/components/li-dom.js', 'loading-indicator/components/li-display.js',
        'loading-indicator/components/li-stats.js', 'debug-panel/components/dp-panel.js']) {
        await page.addScriptTag({ path: path.join(ROOT, BASE, 'ui', script) });
    }
    await page.evaluate(() => {
        const api = {}, state = {};
        const ctx = { api, state };
        window.monitor = Object.assign(api, LoadingIndicatorModules.createDomHelpers(ctx),
            LoadingIndicatorModules.createDisplayHelpers(ctx));
        const section = document.createElement('section');
        section.innerHTML = '<div id="loadingIndicator" class="compact"><div class="indicator-content"><b class="indicator-title">Monitor</b><span></span></div></div>';
        document.body.append(section);
        localStorage.setItem('searchMonitorWide', 'true');
        localStorage.setItem('searchMonitorDetailsCollapsed', '1');
        monitor.createLoadingIndicator();
        monitor.createLoadingIndicator();
    });
    const el = page.locator('body > #loadingIndicator');
    assert.equal(await el.locator('#nexusTraceRow').count(), 1);
    assert.equal(await el.locator('.status-group').count(), 1);
    const modes = () => el.evaluate(e => ['compact', 'wide-mode', 'fullscreen-mode', 'details-collapsed'].map(c => e.classList.contains(c)));
    await el.locator('.indicator-title').click();
    assert.deepEqual(await modes(), [false, true, false, true]);
    await el.locator('.status-group').click();
    assert.equal(await page.evaluate(() => localStorage.searchMonitorDetailsCollapsed), '0');
    await el.locator('.monitor-fullscreen-toggle').click();
    assert.deepEqual(await modes(), [false, false, true, false]);
    await el.locator('.monitor-wide-toggle').click();
    assert.deepEqual(await modes(), [false, true, false, false]);
    assert.equal(await page.evaluate(() => localStorage.searchMonitorWide), 'true');
    const outside = await page.evaluate(() => {
        window.visits = 0;
        const node = document.getElementById('outside');
        node.onclick = () => visits++;
        node.setAttribute('data-search-monitor-owned', 'true');
        node.click();
        node.removeAttribute('data-search-monitor-owned');
        node.setAttribute('role', 'dialog');
        node.click();
        node.removeAttribute('role');
        node.click();
        return [visits, monitor._loadingIndicatorCompact];
    });
    assert.deepEqual(outside, [2, true]);
    await page.evaluate(() => {
        monitor.expand();
        monitor.updateEnhanced(true, 'Lookup', { currentResult: 'X'.repeat(38), statusPhase: 'fetch',
            wikisSearched: 3, totalWikis: 5, resultsFound: 4, monitorLabels: { progress: 'Checked' } });
    });
    assert.match(await el.locator('.status-text').textContent(), /Fetching: X{32}\.\.\./);
    assert.equal(await el.locator('#wikisSearched').textContent(), '3/5');
    assert.equal(await el.locator('#wikisSearchedLabel').textContent(), 'Checked:');
    assert.equal(await el.locator('#resultsFound').textContent(), '4');
    await page.evaluate(() => monitor.showErrorInMonitor('Retry later'));
    assert.equal(await el.locator('#searchStatus').textContent(), 'Retry later');
    assert.equal(await el.evaluate(e => e.matches('.error:not(.searching):not(.compact)')), true);
    await page.evaluate(() => monitor.forceReset());
    assert.equal(await el.isVisible(), false);
    await page.locator('#outside').click();
    assert.equal(await page.evaluate(() => visits), 3, 'the hidden fallback must release the first click');
    for (const script of ['search-monitor-boot.trace.js', 'search-monitor-boot.js']) {
        await page.addScriptTag({ path: path.join(ROOT, 'js/modules/core', script) });
    }
    await page.addScriptTag({ path: path.join(ROOT, BASE, 'ui/loading-indicator/loading-indicator.js') });
    await page.evaluate(() => { LoadingIndicator.init(); SearchMonitorBoot.bind(); });
    for (const [index, action] of ['hide', 'updateEnhanced', 'forceReset'].entries()) {
        await page.evaluate(action => {
            SearchMonitorBoot.expand();
            LoadingIndicator.updateEnhanced(true, 'Working');
            LoadingIndicator[action](false);
        }, action);
        assert.equal(await el.isVisible(), false);
        await page.locator('#outside').click();
        assert.equal(await page.evaluate(() => visits), 4 + index, action + ' must release the first click');
        assert.equal((await modes())[0], true);
    }
    await page.evaluate(() => {
        const report = window.report = [];
        window.alert = msg => report.push(msg);
        window.DebugDiagnostics = { diagnoseCriticalIssues: () => report.push('diagnose') };
        window.UIModuleStatus = { showModuleStatus: ({ view }) => report.push(view) };
        DPPanel.init();
        DPPanel.createFullDebugPanel({ refreshErrorLog: () => report.push('refresh') });
    });
    for (const name of ['Run Diagnostics', 'Clear Console', 'Module Status', '×']) {
        await page.getByRole('button', { name, exact: true }).click();
    }
    assert.deepEqual(await page.evaluate(() => report), ['diagnose', 'refresh', 'refresh', 'full']);
    assert.equal(await page.locator('#errorDebugPanel').isVisible(), false);
    const fallback = await page.evaluate(() => {
        const panel = DPPanel.createEmergencyDebugPanel();
        panel.querySelector('button').click();
        return [panel.style.display, DPPanel.createEmergencyDebugPanel() === panel, panel.style.display, panel.querySelectorAll('li').length];
    });
    assert.deepEqual(fallback, ['none', true, 'block', 5]);
    assert.deepEqual(errors, []);
});

test('Bookmark Intel restores panel width on hide, reuses its popout and controls the local service', async t => {
    const browser = await require('playwright').chromium.launch();
    t.after(() => browser.close());
    const page = await browser.newPage();
    await page.route('**/*', r => r.fulfill({ contentType: 'text/html', body:
        '<main class="app-layout"><section id="bookmarkIntelManagement"><div id="panel"></div></section></main>' }));
    await page.goto('https://fixture.invalid/');
    await page.addScriptTag({ path: path.join(ROOT, BASE, 'ui/bookmark-intel/bookmark-intel-manager.js') });
    const result = await page.evaluate(async () => {
        const api = BookmarkIntelManager, box = document.querySelector('#panel');
        const expanded = () => document.querySelector('main').classList.contains('bookmark-intel-workspace-expanded');
        const posts = [], windows = [];
        let running = false, focus = 0;
        window.fetch = async (url, opts) => {
            if (opts.method === 'POST') {
                posts.push(new URL(url).pathname);
                running = url.endsWith('/start');
            }
            return { ok: true, json: async () => ({ running, state: running ? 'running' : 'stopped' }) };
        };
        window.open = (url, name) => {
            windows.push([url, name]);
            return { focus: () => focus++, closed: false };
        };
        await api.renderPanelUI(box);
        await new Promise(resolve => setTimeout(resolve, 0));
        const btn = box.querySelector('.btn-bi-expand');
        btn.click();
        const before = [expanded(), btn.getAttribute('aria-pressed')];
        bookmarkIntelManagement.style.display = 'none';
        await Promise.resolve();
        const after = [expanded(), btn.getAttribute('aria-pressed')];
        const first = api.detach();
        const reused = api.detach() === first;
        first.closed = true;
        const next = api.detach('https://fixture.invalid/other');
        await api.startService();
        const on = api.getStatus();
        await api.stopService();
        return { before, after, reused, replaced: next !== first && api.getDetachedWindow() === next,
            windows, focus, posts, states: [on.running, api.getStatus().running] };
    });
    assert.deepEqual(result.before, [true, 'true']);
    assert.deepEqual(result.after, [false, 'false']);
    assert.deepEqual([result.reused, result.replaced, result.focus], [true, true, 3]);
    assert.deepEqual(result.windows, [['http://127.0.0.1:9077/', 'eveBookmarkIntelWindow'],
        ['https://fixture.invalid/other', 'eveBookmarkIntelWindow']]);
    assert.deepEqual(result.posts, ['/api/bookmark-intel/start', '/api/bookmark-intel/stop']);
    assert.deepEqual(result.states, [true, false]);
});

test('rendered metadata survives page isolation and limits descriptions and same-host links', async t => {
    const { extractSnapshot, scoreMetadata } = require('../server_modules/lightpanda_render_extract.js');
    const browser = await require('playwright').chromium.launch();
    t.after(() => browser.close());
    const page = await browser.newPage();
    const links = Array.from({ length: 10 }, (_, i) => '<a href="/p' + i + '">Page ' + i + '</a>').join('');
    await page.route('**/*', r => r.fulfill({ contentType: 'text/html', body:
        '<title>Home</title><meta property="og:title" content="  North   Star ">' +
        '<meta name="description" content="  Read    ' + 'x'.repeat(600) + '"><link rel="icon" href="/icon">' +
        '<link rel="canonical" href="/story"><script type="application/ld+json">{"image":{"url":"cover"}}</script>' +
        '<a href="https://outside.invalid/">Outside</a><a href="/p0">page 0</a>' + links }));
    await page.goto('https://fixture.invalid/books/');
    const result = await extractSnapshot(page);
    assert.equal(result.title, 'North Star');
    assert.equal(result.description, 'Read ' + 'x'.repeat(492) + '...');
    assert.equal(result.coverUrl, 'https://fixture.invalid/books/cover');
    assert.equal(result.icon, 'https://fixture.invalid/icon');
    assert.equal(result.canonicalUrl, 'https://fixture.invalid/story');
    assert.deepEqual(result.quickLinks.map(v => v.url), Array.from({ length: 8 }, (_, i) => 'https://fixture.invalid/p' + i));
    await page.setContent('<title>Access denied</title>');
    const blocked = await extractSnapshot(page);
    assert.equal(blocked.blocked, true);
    assert.ok(scoreMetadata(result) > scoreMetadata(blocked));
});

test('Lightpanda CLI honors the readiness budget, keeps the better snapshot and stops the owned helper', async () => {
    const vm = require('node:vm');
    const fs = require('node:fs');
    const filename = path.join(ROOT, 'server_modules/lightpanda_render_extract.js');
    const script = new vm.Script(fs.readFileSync(filename, 'utf8'), { filename });
    const target = 'https://fixture.invalid/item';
    const cookies = [{ name: 'theme', value: 'dark', url: target }];
    async function render(closed) {
        const calls = [], signals = [], output = [], errors = [];
        const snapshots = [{ title: 'Name', coverUrl: 'cover', quickLinks: [] }, { genericTitle: true }];
        const page = {
            goto: async url => calls.push(url), isClosed: () => closed,
            waitForFunction: async (_fn, _arg, options) => calls.push(options?.timeout),
            waitForTimeout: async () => {}, waitForLoadState: async () => {},
            evaluate: async () => snapshots.shift(), content: async () => '<title>Name</title>'
        };
        const context = { newPage: async () => page, addCookies: async data => calls.push(JSON.stringify(data)) };
        const child = {
            exitCode: null, stderr: { on() {} },
            kill(signal) { signals.push(signal); this.exitCode = 0; },
            once(_event, done) { done(); }
        };
        const net = {
            createServer: () => ({ unref() {}, on() {}, listen(_port, _host, done) { done(); },
                address: () => ({ port: 32123 }), close(done) { done(); } }),
            createConnection: () => ({ setTimeout() {}, destroy() {}, once(name, done) { if (name === 'connect') done(); } })
        };
        const modules = {
            net, os: { networkInterfaces: () => ({}) },
            child_process: { spawn: () => child },
            'playwright-core': { chromium: { connectOverCDP: async url => {
                calls.push(url);
                return { contexts: () => [context] };
            } } }
        };
        const entry = {};
        await script.runInNewContext({
            require: Object.assign(id => modules[id], { main: entry }), module: entry, Buffer,
            setTimeout: fn => queueMicrotask(fn),
            process: { argv: ['node', filename, 'fixture-bin', target, Buffer.from(JSON.stringify(cookies)).toString('base64')],
                exit: code => errors.push(code) },
            console: { log: text => output.push(JSON.parse(text)), error: text => errors.push(text) }
        });
        assert.deepEqual(signals, ['SIGTERM']);
        return { calls, errors, output };
    }
    const result = await render(false);
    assert.deepEqual(result.errors, []);
    assert.deepEqual(result.calls, ['ws://127.0.0.1:32123', JSON.stringify(cookies), target, 8000]);
    assert.deepEqual(result.output, [{ metadata: { title: 'Name', coverUrl: 'cover', quickLinks: [] }, html: '<title>Name</title>' }]);
    const failure = await render(true);
    assert.deepEqual(failure.output, []);
    assert.match(failure.errors[0], /page closed during navigation/);
    assert.equal(failure.errors[1], 1);
});
