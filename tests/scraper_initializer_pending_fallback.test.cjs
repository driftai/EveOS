const assert = require('node:assert/strict');
const { test } = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const sourcePath = 'js/modules/features/scraper/core/module-system/module-initializer.js';
const source = fs.readFileSync(path.resolve(__dirname, '..', sourcePath), 'utf8');
const cors = 'js/modules/features/scraper/utils/cors-proxy/cors-proxy-manager.js';
const suppressor = 'js/modules/features/scraper/utils/error-handling/suppressor/error-suppressor.js';
const initialized = () => ({_initialized: true});

function fixture(missing = ['CORSProxyManager']) {
    const requests = [], callbacks = {}, registered = [];
    let rejectAppend = false;
    const registry = {
        modules: {},
        register(name, value) { this.modules[name] = value; registered.push([name, value]); },
        hasModule(name) { return !!this.modules[name]; }
    };
    const window = { ModuleRegistry: registry, addEventListener(name, cb) { callbacks[name] = cb; } };
    for (const key of ['StorageManager', 'CacheManager', 'GlobalFix', 'ModuleLoader', 'CORSProxyManager', 'ErrorSuppressor']) {
        if (!missing.includes(key)) window[key] = initialized();
    }
    const document = {
        readyState: 'interactive',
        createElement(tag) { assert.equal(tag, 'script'); return {tag}; },
        head: { appendChild(script) {
            if (rejectAppend) { rejectAppend = false; throw new Error('synthetic append failure'); }
            requests.push(script);
        } }
    };
    const context = vm.createContext({window, document, console: {warn() {}}, setTimeout(cb, delay) {
        assert.equal(delay, 100); callbacks.timer = cb;
    }});
    new vm.Script(source, {filename: sourcePath}).runInContext(context, {timeout: 1000});
    assert.equal(typeof callbacks.timer, 'function');
    assert.equal(typeof callbacks.load, 'function');
    return {window, registry, callbacks, requests, registered,
        failNextAppend() { rejectAppend = true; },
        select(prefix) { return requests.filter(node => node.src.split('?')[0] === prefix); },
        check() { window.ModuleInitializer.ensureAllModulesRegistered(); }};
}

for (const order of [['timer', 'load'], ['load', 'timer']]) {
    test(`actual startup callbacks ${order.join(' then ')} share one pending CORS fallback`, () => {
        const f = fixture();
        f.callbacks[order[0]](); f.callbacks[order[1]]();
        assert.equal(f.requests.length, 1, 'overlapping CORS fallbacks must append exactly once');
        assert.equal(f.select(cors).length, 1);
        assert.equal(f.registry.modules.CORSProxyManager, undefined);
        const target = {initCalls: 0, init() { this.initCalls++; }};
        f.window.CORSProxyManager = target;
        f.requests[0].onload(); f.check();
        assert.equal(f.registry.modules.CORSProxyManager, target);
        assert.equal(target.initCalls, 1);
        assert.equal(f.requests.length, 1);
    });
}

test('terminal error permits retry; a stale terminal callback cannot clear a newer request', () => {
    const f = fixture(); f.callbacks.timer();
    const first = f.requests[0];
    assert.equal(typeof first.onerror, 'function'); first.onerror();
    f.callbacks.load(); assert.equal(f.select(cors).length, 2);
    first.onerror(); first.onload(); f.check();
    assert.equal(f.select(cors).length, 2);
    f.window.CORSProxyManager = initialized(); f.requests[1].onload(); f.check();
    assert.equal(f.select(cors).length, 2);
    assert.equal(f.registry.modules.CORSProxyManager, f.window.CORSProxyManager);
});

test('successful load with no exported target permits a later retry', () => {
    const f = fixture(); f.callbacks.timer(); f.requests[0].onload();
    f.callbacks.load(); assert.equal(f.select(cors).length, 2);
    f.check(); assert.equal(f.select(cors).length, 2);
});

test('synchronous append failure preserves the thrown error and permits retry', () => {
    const f = fixture(); f.failNextAppend();
    assert.throws(() => f.callbacks.timer(), /synthetic append failure/);
    assert.equal(f.requests.length, 0);
    f.callbacks.load(); f.check(); assert.equal(f.select(cors).length, 1);
});

test('independent missing modules each get one request and settle independently', () => {
    const f = fixture(['CORSProxyManager', 'ErrorSuppressor']);
    f.callbacks.load(); f.callbacks.timer();
    assert.equal(f.select(cors).length, 1); assert.equal(f.select(suppressor).length, 1);
    f.select(cors)[0].onerror(); f.check();
    assert.equal(f.select(cors).length, 2); assert.equal(f.select(suppressor).length, 1);
    f.window.ErrorSuppressor = initialized(); f.select(suppressor)[0].onload(); f.check();
    assert.equal(f.select(cors).length, 2); assert.equal(f.select(suppressor).length, 1);
});

test('present target and completed startup fallback preserve original behavior', () => {
    const present = fixture([]); present.callbacks.timer(); present.callbacks.load();
    assert.equal(present.requests.length, 0);
    const settled = fixture(); settled.callbacks.timer();
    settled.window.CORSProxyManager = initialized(); settled.requests[0].onload(); settled.callbacks.load();
    assert.equal(settled.select(cors).length, 1);
    assert.equal(settled.registry.modules.CORSProxyManager, settled.window.CORSProxyManager);
});

test('direct loadScript remains a separate append/callback operation', () => {
    const f = fixture([]); let calls = 0;
    const cb = () => {calls++;};
    assert.equal(f.window.ModuleInitializer.loadScript('urn:inert:direct', cb), undefined);
    assert.equal(f.window.ModuleInitializer.loadScript('urn:inert:direct', cb), undefined);
    assert.equal(f.requests.length, 2);
    assert.equal(f.requests[0].onload, cb);
    assert.equal(f.requests[0].onerror, undefined);
    f.requests[0].onload(); f.requests[1].onload(); assert.equal(calls, 2);
});
