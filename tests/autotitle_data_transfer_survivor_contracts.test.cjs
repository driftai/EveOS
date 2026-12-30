'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const AT = 'js/modules/features/autotitle';
const DT = 'js/modules/features/data-transfer';

function loadInFreshVm(rel, extra = {}) {
    const warns = [];
    const win = extra.window || {};
    const ctx = vm.createContext({
        window: win,
        globalThis: win,
        console: { log() {}, warn: (...args) => warns.push(args), error() {} },
        URL,
        URLSearchParams,
        Map,
        Set,
        AbortController,
        setTimeout,
        clearTimeout,
        fetch: async () => ({ ok: false, status: 500, json: async () => ({}), text: async () => '' }),
        ...extra,
    });
    ctx.window = win;
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
    return { ctx, win, warns };
}

test('autotitle modules bootstrap namespaces cold, set loaded flags, guard re-entry, and warn on failures', async () => {
    // 1. autotitle-core.bridges.js cold start creates window.EveOS and window.EveOS.Autotitle
    {
        const { win } = loadInFreshVm(`${AT}/autotitle-core.bridges.js`);
        assert.ok(win.EveOS && win.EveOS.Autotitle);
        assert.equal(win.EveOS.Autotitle.RuntimeCore.bridgesLoaded, true);
        assert.equal(typeof win.EveOS.Autotitle.RuntimeCore.getTitleFromUrlLightpanda, 'function');
    }

    // 2. autotitle-core.browser.js sets runtime.browserLoaded = true
    {
        const win = { EveOS: { Autotitle: {} } };
        loadInFreshVm(`${AT}/autotitle-core.browser.js`, { window: win });
        assert.equal(win.EveOS.Autotitle.RuntimeCore.browserLoaded, true);
        assert.equal(typeof win.EveOS.Autotitle.RuntimeCore.runBrowserHtmlStrategies, 'function');
    }

    // 3. autotitle-core.orchestrator.js respects runtime.orchestratorLoaded re-entry guard
    {
        const sentinel = () => 'sentinel';
        const win = { EveOS: { Autotitle: { RuntimeCore: { orchestratorLoaded: true, getTitleFromUrl: sentinel } } } };
        loadInFreshVm(`${AT}/autotitle-core.orchestrator.js`, { window: win });
        assert.equal(win.EveOS.Autotitle.RuntimeCore.getTitleFromUrl, sentinel);
    }

    // 4. autotitle-core.fallbacks.js logs console.warn when Camofox strategy rejects
    {
        const win = { EveOS: { Autotitle: { RuntimeCore: { mergeIntoPrimaryResult() {} } } } };
        const { warns } = loadInFreshVm(`${AT}/autotitle-core.fallbacks.js`, { window: win });
        const result = await win.EveOS.Autotitle.RuntimeCore.runSharedFallbackStrategies({
            fastTitleOnly: false,
            strats: { Camofox: async () => { throw new Error('camofox boom'); } },
            camofoxAttempted: false,
            primaryResult: null,
            url: 'https://example.com/item',
            looksLikeGenericSiteName: () => false,
            needsCoverUpgrade: () => false,
            runStrategy: (fn) => fn(),
            normalizeCamofoxResult: (r) => r,
        });
        assert.equal(result, null);
        assert.ok(warns.some((args) => String(args[0]).includes('Camofox strategy failed')));
    }

    // 5. Cold-start strategy scripts create missing EveOS / Autotitle / Strategies namespaces
    {
        const { win } = loadInFreshVm(`${AT}/strategies/corsproxy.js`, { window: { EveOS: {} } });
        assert.equal(typeof win.EveOS.Autotitle.Strategies.CorsProxy, 'function');
    }
    {
        const { win } = loadInFreshVm(`${AT}/strategies/google-search.js`);
        assert.equal(typeof win.EveOS.Autotitle.Strategies.GoogleSearch, 'function');
    }
    {
        const { win } = loadInFreshVm(`${AT}/strategies/lightpanda.js`, { window: { EveOS: {} } });
        assert.equal(typeof win.EveOS.Autotitle.Strategies.Lightpanda, 'function');
    }
    {
        const { win } = loadInFreshVm(`${AT}/strategies/scraper-engine.js`);
        assert.equal(typeof win.EveOS.Autotitle.Strategies.ScraperEngine, 'function');
    }

    // 6. strategies/url-slug.js warns and returns null on malformed URL input
    {
        const { win, warns } = loadInFreshVm(`${AT}/strategies/url-slug.js`);
        const out = await win.EveOS.Autotitle.Strategies.UrlSlug('://not-a-valid-url');
        assert.equal(out, null);
        assert.ok(warns.some((args) => String(args[0]).includes('Slug fallback failed')));
    }
});

test('data-transfer modules bootstrap cold, guard importReady re-entry, and expose legacy global alias', () => {
    for (const rel of [
        `${DT}/data-transfer.export.folder.writer.fs.js`,
        `${DT}/data-transfer.export.utils.js`,
        `${DT}/data-transfer.folder-import.parse.js`,
        `${DT}/data-transfer.shared.js`,
    ]) {
        const { win } = loadInFreshVm(rel);
        assert.ok(win.EveDataTransfer && typeof win.EveDataTransfer === 'object', `${rel} should create window.EveDataTransfer`);
    }

    // data-transfer.folder-import.js returns early without warning when importReady is already true
    {
        const win = { EveDataTransfer: { importReady: true } };
        const { warns } = loadInFreshVm(`${DT}/data-transfer.folder-import.js`, { window: win });
        assert.equal(warns.length, 0);
        assert.equal(win.EveDataTransfer.importReady, true);
    }

    // data-transfer.folder-import.restore.js sets window.importDataFolderBrowserOnly alias
    {
        const win = {
            EveDataTransfer: {
                sharedReady: true,
                exportReady: true,
                importParseReady: true,
            },
        };
        loadInFreshVm(`${DT}/data-transfer.folder-import.restore.js`, { window: win });
        assert.equal(typeof win.importDataFolderBrowserOnly, 'function');
        assert.equal(win.importDataFolderBrowserOnly, win.EveDataTransfer.importFullDataFromFolderBrowserOnly);
    }
});

test('Autotitle strategy deadline retires a transport that ignores AbortSignal', async () => {
    const timers=new Map();let seq=0, finish, signal;
    const {win}=loadInFreshVm(`${AT}/autotitle-core.helpers.js`, {
        setTimeout(fn){timers.set(++seq,fn);return seq;},clearTimeout(id){timers.delete(id);}
    });
    const run=win.EveOS.Autotitle.RuntimeCore.createStrategyRunner('https://example.invalid/a');
    const pending=run((_,current)=>{signal=current;return new Promise(resolve=>{finish=resolve;});},10);
    await Promise.resolve();
    [...timers.values()][0]();
    const result=await Promise.race([pending,new Promise(resolve=>setImmediate(()=>resolve('still pending')))]);
    finish({title:'Too late'});await pending;
    assert.equal(signal.aborted,true);assert.equal(result,null,'deadline cannot wait for an abort-oblivious provider');
    assert.equal(timers.size,0);
    assert.equal((await run(async()=>({title:'Current'}),10)).title,'Current');assert.equal(timers.size,0);
});

test('Advanced Scraper does not start fallback after abort or parse a stale render', async () => {
    let fetches=0,renders=0,finish,parses=0;
    const early=new AbortController();early.abort();
    const during=new AbortController();
    const {win}=loadInFreshVm(`${AT}/strategies/scraper-engine.js`, {
        window:{CORSProxyManager:{async fetch(){fetches++;during.abort();throw new DOMException('Aborted','AbortError');}},
            BrowserEmulator:{_initialized:true,renderUrl:async()=>{renders++;return '';}}},
        DOMParser:class {parseFromString(){parses++;throw Error('late metadata must not parse');}}
    });
    const fn=win.EveOS.Autotitle.Strategies.ScraperEngine;
    assert.equal(await fn('https://example.invalid/a',early.signal),null);
    assert.equal(fetches,0);assert.equal(renders,0);
    assert.equal(await fn('https://example.invalid/a',during.signal),null);
    assert.equal(fetches,1);assert.equal(renders,0);
    win.CORSProxyManager.fetch=async()=>({ok:false});
    win.BrowserEmulator.renderUrl=()=>{renders++;return new Promise(resolve=>{finish=resolve;});};
    const late=new AbortController(), pending=fn('https://example.invalid/a',late.signal);
    await new Promise(resolve=>setImmediate(resolve));assert.equal(typeof finish,"function");late.abort();finish('<title>Stale</title>');
    assert.equal(await pending,null);assert.equal(parses,0);assert.equal(renders,1);
    win.BrowserEmulator.renderUrl=async()=>{renders++;return '';};
    assert.equal(await fn('https://example.invalid/a'),null);assert.equal(renders,2,'ordinary failed proxy still falls back');
});
