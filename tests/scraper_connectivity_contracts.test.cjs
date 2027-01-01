'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { createBrowserVm, loadIntoVm } = require('./helpers/browser_vm_harness.cjs');

const root = 'js/modules/features/scraper/utils/connectivity/';
const capabilities = ['canAccessWikipedia', 'canAccessFandom', 'canAccessGeneral', 'canAccessGoogle'];
const flush = () => new Promise(resolve => setImmediate(resolve));

function fixture() {
    const { ctx } = createBrowserVm();
    const calls = [], listeners = new Map();
    Object.assign(ctx, {
        navigator: { onLine: true },
        location: { hostname: 'fixture.invalid', protocol: 'https:' },
        ModuleRegistry: { register(name, value) { ctx[name] = value; } },
        addEventListener(name, fn) { listeners.set(name, fn); },
        DirectSearch: {}, SearchManager: {}, TabManager: {},
        fetch: async (url, options) => { calls.push([url, options]); return { ok: true }; },
    });
    ctx.window = ctx;
    const load = file => loadIntoVm(ctx, root + file + '.js');
    ['connectivity-core', 'connectivity-diagnostics', 'connectivity-status-updater'].forEach(load);
    return { ctx, core: ctx.ConnectivityCore, calls, load, listeners };
}

function deferred() {
    let finish;
    const promise = new Promise(resolve => { finish = resolve; });
    return { promise, finish };
}

test('going offline during a check invalidates late replies even with a healthy cached proxy', async () => {
    const { ctx, core, listeners, load } = fixture();
    ctx.CORSProxyManager = { _functional: true, fetch: ctx.fetch };
    load('connectivity-test');
    await flush();
    assert.ok(capabilities.every(key => core.getStatus()[key]));
    const slow = deferred();
    ctx.fetch = () => slow.promise;
    const checking = ctx.runConnectivityTest();
    ctx.navigator.onLine = false;
    listeners.get('offline')();
    slow.finish({ ok: true });
    await checking;
    const now = ctx.ConnectivityTest.getStatus();
    assert.equal(now.online, false);
    assert.deepEqual(capabilities.map(k => now[k]), [false, false, false, false]);
    assert.equal(ctx.DirectSearch._offlineMode, true);
    assert.equal(ctx.SearchManager._functional, false);
    assert.equal(ctx.TabManager._functional, true);
    ctx.fetch = async () => ({ ok: true });
    ctx.navigator.onLine = true;
    listeners.get('online')();
    await flush();
    assert.equal(ctx.DirectSearch._offlineMode, false);
    assert.equal(ctx.SearchManager._functional, true);
});

test('latest check wins and an explicit offline check clears every prior endpoint', async () => {
    const { ctx, core } = fixture();
    const first = deferred();
    ctx.fetch = () => first.promise;
    const checking = core.runTests();
    ctx.fetch = async () => { throw Error('unavailable'); };
    await core.runTests();
    first.finish({ ok: true });
    const late = await checking;
    assert.equal(late.canAccessWikipedia, false);
    assert.equal(core.getStatus().needsCorsProxy, true);
    ctx.fetch = async () => ({ ok: true });
    await core.runTests();
    ctx.navigator.onLine = false;
    const now = await core.runTests();
    assert.ok(capabilities.every(key => now[key] === false));
});

test('local checks use the origin-enabled endpoint only and return an independent snapshot', async () => {
    for (const location of [{ protocol: 'file:' }, { hostname: 'localhost' }, { hostname: '127.0.0.1' }]) {
        const { ctx, core, calls } = fixture();
        ctx.location = location;
        await core.runTests();
        assert.equal(calls.length, 1);
        const [url, options] = calls[0];
        assert.match(url, /wikipedia/);
        assert.deepEqual([options.method, options.mode, options.cache], ['GET', 'cors', 'no-store']);
        const status = core.getStatus();
        assert.ok(capabilities.every(k => status[k]));
        assert.equal(status.needsCorsProxy, false);
        status.online = false;
        assert.equal(core.getStatus().online, true);
    }
});

test('proxy errors retry via HEAD and diagnostics distinguish failed routes from offline mode', async () => {
    const { ctx, core, calls, load } = fixture();
    ctx.CORSProxyManager = {
        _functional: true,
        fetch: async () => { throw Error('down'); },
        getProxyStatus: () => [{ working: false }, { working: true }],
    };
    assert.equal(await core.testUrl('https://fixture.invalid/'), true);
    assert.equal(calls[0][1].method, 'HEAD');
    assert.equal(calls[0][1].mode, 'no-cors');
    ctx.fetch = async () => { throw Error('network'); };
    load('connectivity-test');
    await flush();
    const info = await ctx.runConnectivityDiagnostic();
    assert.ok(info.connectionStatus.needsCorsProxy);
    assert.match(info.recommendations.join(' '), /Using 1 working/);
    assert.equal(ctx.DirectSearch._offlineMode, false);
    ctx.CORSProxyManager.getProxyStatus = () => [];
    assert.match((await ctx.runConnectivityDiagnostic()).recommendations.join(' '), /No working/);
    ctx.CORSProxyManager._functional = false;
    ctx.navigator.onLine = false;
    assert.match((await ctx.runConnectivityDiagnostic()).recommendations.join(' '), /offline/);
    const order = [];
    ctx.CORSProxyManager.testAllProxies = () => order.push('proxy');
    ctx.DirectSearch.checkFunctionality = () => {
        ctx.DirectSearch._functional = false;
        order.push('direct');
    };
    ctx.DirectSearch.setupFallbackMethods = () => order.push('fallback');
    await ctx.runComprehensiveConnectivityTest();
    assert.deepEqual(order, ['proxy', 'direct', 'fallback']);
});

function google() {
    const rig = fixture();
    ['components/cg-core', 'components/cg-api', 'components/cg-ui', 'connectivity-google'].forEach(rig.load);
    return rig;
}

test('an unsuccessful direct request stays unsuccessful even when a renderer can draw results', async () => {
    const { ctx, core } = google();
    ctx.fetch = async () => { throw Error('no connection'); };
    ctx.DOMParser = class {
        parseFromString() { return { querySelector: selector => selector === 'input[name="q"]' ? {} : null }; }
    };
    ctx.BrowserEmulator = { renderUrl: () => '<html>google-logo</html>' };
    const status = await core.testGoogleJsRendering();
    assert.equal(status.directAccessible, false);
    assert.equal(status.jsRenderingWorking, true);
    assert.equal(core._testResults.directAccessGoogle, false);
    ctx.BrowserEmulator.renderUrl = () => '<html></html>';
    assert.equal((await core.testGoogleJsRendering()).jsRenderingWorking, false);
    ctx.BrowserEmulator.renderUrl = () => { throw Error('renderer unavailable'); };
    assert.equal((await core.testGoogleJsRendering()).error, 'renderer unavailable');
});

test('local and embedded search report rendering availability without external requests', async () => {
    const { ctx, core, calls } = google();
    ctx.location.protocol = 'file:';
    assert.equal((await core.testGoogleJsRendering()).jsRenderingWorking, false);
    ctx.location = { hostname: 'localhost' };
    assert.equal((await core.testGoogleJsRendering()).jsRenderingWorking, true);
    ctx.document.getElementById = () => ({});
    const status = await core.testGoogleConnectivity();
    assert.equal(status.accessMethod, 'direct');
    assert.equal(status.jsRendering, true);
    assert.equal((await core.testGoogleJsRendering()).jsRenderingWorking, true);
    assert.equal(calls.length, 0);
});

test('provider diagnostics reject short, blocked and unrelated responses and preserve successful metadata', async () => {
    const { ctx, core } = google();
    const proxy = 'https://fixture.invalid/?url=';
    const api = ctx.ConnectivityGoogleAPI;
    assert.match((await api.testViaProxy()).error, /No proxy/);
    let payload = '';
    ctx.CORSProxyManager = { getProxies: () => [proxy] };
    ctx.fetch = async (url, options) => {
        if (!url.startsWith(proxy)) throw Error('offline');
        assert.equal(options.credentials, 'omit');
        return { ok: true, text: () => payload };
    };
    assert.equal((await api.testViaProxy()).accessible, false);
    payload = 'x'.repeat(1000);
    assert.equal((await api.testViaProxy()).error, 'Non-Google content');
    payload += 'unusual traffic';
    assert.equal((await core.testGoogleConnectivity()).captchaDetected, true);
    payload = '<html>google</html>'.repeat(100);
    const status = await core.testGoogleConnectivity();
    assert.equal(status.accessMethod, 'proxy');
    assert.equal(status.accessible, true);
    const saved = ctx.ConnectivityGoogleCore.getTestResults();
    assert.equal(saved.workingGoogleProxy, proxy);
    saved.workingGoogleProxy = null;
    assert.equal(ctx.ConnectivityGoogleCore.getTestResults().workingGoogleProxy, proxy);
    ctx.fetch = async () => ({ ok: false, status: 503 });
    assert.equal((await api.testViaProxy()).error, 'HTTP 503');
});
