'use strict';
// Script loader startup order, logging, deferred busy reasons and reload recovery with the browser replaced.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const FILE = path.join(ROOT, 'js/script-loader.js');
const settle = () => new Promise((resolve) => setImmediate(resolve));

function boot(scripts, { attempts = 0, recoverable = false, admit = true, globals = {} } = {}) {
    const appended = [], timers = [], idle = [], calls = [], logs = [], events = {};
    let now = 100;
    const page = { nodes: 0, images: 0, hydrating: null };
    const location = { href: 'file:///fixture/EveOS.html', origin: 'null', protocol: 'file:', hostname: '',
        reload: () => calls.push('reload') };
    const ctx = vm.createContext({
        URL, location, Date: { now: () => now }, Promise,
        console: { log: (msg) => logs.push(String(msg)), warn() {}, error() {} },
        EveModuleManifest: { scripts },
        EveCoreStartupAdmission: () => admit,
        EveScriptLoaderBootstrap: {
            MAX_BOOTSTRAP_RELOADS: 2,
            getReloadAttempts: () => attempts,
            setReloadAttempts: (n) => calls.push('set:' + n),
            clearReloadAttempts: () => calls.push('clear'),
            hasRecoverableBootContent: () => recoverable,
            preserveVisibleBootstrapState: (err, src) => calls.push('preserve:' + src + ':' + err.reason)
        },
        performance: { mark() {}, measure() {}, now: () => now },
        initModals: () => calls.push('initModals'),
        initContextMenus: () => calls.push('initContextMenus'),
        initScratchpad: () => calls.push('initScratchpad'),
        initBulkToolbar: () => calls.push('initBulkToolbar'),
        ScraperInit: { init: () => calls.push('scraper') },
        loadData: () => { calls.push('loadData'); return true; },
        addEventListener() {},
        requestIdleCallback(fn) { idle.push(fn); },
        setTimeout(fn, ms) { const task = { fn, ms }; timers.push(task); return task; },
        clearTimeout(task) { const i = timers.indexOf(task); if (i >= 0) timers.splice(i, 1); },
        document: {
            readyState: 'loading', visibilityState: 'visible', images: { get length() { return page.images; } },
            addEventListener(name, fn) { events[name] = fn; },
            querySelector: (selector) => (selector === '[data-card-hydrating="1"]' ? page.hydrating : null),
            body: { addEventListener() {}, getElementsByTagName: () => ({ length: page.nodes }) },
            head: { appendChild: (element) => appended.push(element) },
            createElement: () => ({ async: true })
        },
        ...globals
    });
    ctx.window = ctx;
    vm.runInContext(fs.readFileSync(FILE, 'utf8'), ctx, { filename: FILE });
    return { ctx, appended, timers, idle, calls, logs, page, start: () => events.DOMContentLoaded(),
        async step() { const task = timers.shift(); now += task.ms; task.fn(); await settle(); return task.ms; },
        setNow(value) { now = value; }, getNow: () => now };
}

test('admitted startup initializes modals, menus, scratchpad and toolbar in order before data', async () => {
    const b = boot(['js/core.js']);
    const ready = b.start();
    b.appended[0].onload();
    await ready;
    assert.deepEqual(b.calls, ['clear', 'initModals', 'initContextMenus', 'initScratchpad', 'initBulkToolbar', 'scraper', 'loadData']);

    const held = boot(['js/core.js'], { admit: false });
    const heldReady = held.start();
    held.appended[0].onload();
    await heldReady;
    assert.deepEqual(held.calls, ['clear'], 'a held admission initializes nothing and loads no data');
});

test('startup log names the critical share when scripts are deferred and the whole set otherwise', async () => {
    const split = boot(['js/core.js', 'js/scraper/a.js', 'js/scraper/b.js']);
    const ready = split.start();
    split.appended[0].onload();
    await ready;
    assert.ok(split.logs.some((m) => m.startsWith('Critical scripts loaded (1/3) in ')), split.logs.join('|'));
    assert.ok(!split.logs.some((m) => m.startsWith('All scripts loaded in ')));
    assert.ok(!split.calls.includes('scraper'), 'scraper waits for its deferred modules');

    const whole = boot(['js/core.js']);
    const wholeReady = whole.start();
    whole.appended[0].onload();
    await wholeReady;
    assert.ok(whole.logs.some((m) => m.startsWith('All scripts loaded in ')));
    assert.ok(!whole.logs.some((m) => m.startsWith('Critical scripts loaded')));
});

test('deferred loading names each busy reason while it waits for a quiet window', async () => {
    const b = boot(['js/core.js', 'js/scraper/a.js']);
    const ready = b.start();
    b.appended[0].onload();
    await ready;
    const ctx = b.ctx;
    const later = () => b.getNow() + 60000;
    ctx.__eveSuppressFaviconRefreshUntil = later();
    b.idle.shift()();
    const state = ctx.__EVE_DEFERRED_SCRIPT_STATE;
    assert.equal(state.pausedReason, 'favicon-suppressed');
    ctx.__eveSuppressFaviconRefreshUntil = 0;
    ctx.__eveLargeMutationActiveUntil = later();
    await b.step();
    assert.equal(state.pausedReason, 'large-mutation');
    ctx.__eveLargeMutationActiveUntil = 0;
    ctx._eveStartupBookmarkPaintActive = true;
    b.page.nodes = 6001;
    await b.step();
    assert.equal(state.pausedReason, 'startup-paint');
    assert.equal(state.domNodes, 6001);
    ctx._eveStartupBookmarkPaintActive = false;
    b.page.nodes = 12001;
    b.page.hydrating = {};
    await b.step();
    assert.equal(state.pausedReason, 'card-hydration');
    b.page.nodes = 0;
    b.page.hydrating = null;
    ctx.getLiveLinks = () => new Array(3500);
    await b.step();
    assert.equal(state.pausedReason, 'large-pack-startup-hold');
    assert.equal(b.appended.length, 1, 'nothing deferred loads while busy');
    ctx.getLiveLinks = () => [];
    await b.step();
    assert.equal(state.pausedReason, '');
    b.idle.shift()();
    await settle();
    assert.deepEqual(b.appended.slice(1).map((s) => s.src), ['js/scraper/a.js']);
});

function failBoot(options) {
    const b = boot(['js/core.js'], options);
    const ready = b.start();
    b.appended[0].onerror({});
    return ready.then(() => b);
}

test('a stale reload count is cleared at startup and a failed boot reloads once more', async () => {
    const stale = await failBoot({ attempts: 1 });
    assert.deepEqual(stale.calls, ['clear', 'set:2']);
    assert.equal(stale.timers.at(-1).ms, 250);
    await stale.step();
    assert.deepEqual(stale.calls, ['clear', 'set:2', 'reload']);

    const fresh = await failBoot({ attempts: 0 });
    assert.deepEqual(fresh.calls, ['set:1'], 'a first boot has nothing stale to clear');
});

test('a failed boot keeps visible content, and stops reloading once attempts run out', async () => {
    const kept = await failBoot({ attempts: 0, recoverable: true });
    assert.deepEqual(kept.calls, ['preserve:js/core.js:error']);
    assert.equal(kept.timers.length, 0);

    const spent = await failBoot({ attempts: 2 });
    assert.deepEqual(spent.calls, ['clear', 'clear']);
    assert.equal(spent.timers.length, 0, 'no further reload is scheduled');
});

test('large local HTTP boots yield between batches while remote hosts load in parallel', async () => {
    const scripts = Array.from({ length: 80 }, (_, i) => 'js/part' + i + '.js');
    for (const host of ['localhost', '127.0.0.1', 'dashboard.example']) {
        const b = boot(scripts, { globals: { location: new URL('http://' + host + '/EveOS.html') } });
        const ready = b.start();
        const local = host !== 'dashboard.example';
        assert.equal(b.appended.length, local ? 12 : 80);
        let done = 0;
        while (done < scripts.length) {
            const batch = b.appended.slice(done);
            assert.ok(batch.length > 0);
            batch.forEach(script => script.onload());
            done += batch.length;
            await settle();
            if (done < scripts.length) assert.equal(await b.step(), 3);
        }
        await ready;
        assert.equal(b.calls.at(-1), 'loadData');
    }
});
