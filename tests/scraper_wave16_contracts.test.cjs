const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const SC = 'js/modules/features/scraper';

function loadFile(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

test('cw-sync returns 0 on empty entries and cpm-state sorts Google-capable working proxies first', async () => {
    const calls = [];
    const win = {
        WikiManager: { wikiEntries: [], reloadWikiStatus: async () => { calls.push('reload'); } },
        SearchManager: { _fetchLiveWikipediaEntryData: async () => { calls.push('fetch'); return null; } },
        localStorage: { getItem: () => null, setItem() {} },
    };
    const ctx = vm.createContext({
        window: win,
        WikiManager: win.WikiManager,
        SearchManager: win.SearchManager,
        localStorage: win.localStorage,
        console: { log() {}, warn() {}, error() {} },
    });
    loadFile(ctx, `${SC}/storage/cache-wikipedia-components/cw-sync.js`);
    loadFile(ctx, `${SC}/utils/cors-proxy/components/cpm-state.js`);

    assert.equal(await win.CWSync.updateAllWikiEntries(async () => calls.push('cb')), 0);
    assert.deepEqual(calls, []);

    win.CPMState._proxies = [
        { url: 'https://broken.test', working: false, canAccessGoogle: false, priority: 1, responseTime: 10 },
        { url: 'https://plain-working.test', working: true, canAccessGoogle: false, priority: 1, responseTime: 10 },
        { url: 'https://google-working.test', working: true, canAccessGoogle: true, priority: 5, responseTime: 90 },
    ];
    win.CPMState.sortProxies();
    assert.deepEqual(win.CPMState._proxies.map((p) => p.url), [
        'https://google-working.test',
        'https://plain-working.test',
        'https://broken.test',
    ]);
});

test('sc-flow fails closed when Unidex API or container missing and sc-cache matches exact entry key', async () => {
    const errors = [];
    const win = {
        SearchManager: { _lastQueryOptions: {}, _lastSearchTimestamp: 0 },
        SearchOptions: { getOptions: () => ({ layout: 'grid', liveSearch: false }) },
        SearchUIRenderer: {
            showLoading() {},
            showError: (_id, msg) => errors.push(msg),
            displayError: (_id, msg) => errors.push(msg),
        },
        CacheManager: {
            wikiCacheStore: {
                entryResults: {
                    'example.wiki': Object.assign(
                        Object.create({ protoexact: { items: [1] } }),
                        { lastUpdate: 123, exactterm: { items: [1] } }
                    ),
                },
            },
        },
        localStorage: { getItem: () => null },
    };
    const ctx = vm.createContext({
        window: win,
        document: { getElementById: () => null },
        SearchManager: win.SearchManager,
        SearchOptions: win.SearchOptions,
        SearchUIRenderer: win.SearchUIRenderer,
        CacheManager: win.CacheManager,
        localStorage: win.localStorage,
        Date,
        console: { log() {}, warn() {}, error() {} },
    });
    loadFile(ctx, `${SC}/features/search-manager/search-coordinator-components/sc-cache.js`);
    loadFile(ctx, `${SC}/features/search-manager/search-coordinator-components/sc-flow.js`);

    assert.equal(win.SearchCoordinatorCache.isEffectivelyCached('example.wiki', 'EXACTTERM'), true);
    assert.equal(win.SearchCoordinatorCache.isEffectivelyCached('example.wiki', 'PROTOEXACT'), true);
    assert.equal(win.SearchCoordinatorCache.isEffectivelyCached('example.wiki', 'missing-xyz'), false);

    // Unidex source with missing EveOS.API.Manager.runUnifiedSearch must reject / surface error cleanly.
    const unidexRes = await win.SearchCoordinatorFlow.performContentSearch('berserk', 'unidex', { layout: 'grid', liveSearch: false }, false);
    assert.equal(Boolean(unidexRes?.success), false);
    assert.ok(errors.some((m) => /Unidex/i.test(String(m))) || unidexRes === undefined || unidexRes?.error);

    // sc-flow API source loadingCallback invokes SearchUIRenderer.showLoading ONLY while requestId matches active container
    const loadingCalls = [];
    const apiBox = { dataset: {}, style: {}, innerHTML: '' };
    win.SearchUIRenderer.showLoading = (show, id, msg) => loadingCalls.push([show, id, msg]);
    ctx.document.getElementById = (id) => (id === 'results' ? apiBox : null);
    win.EveOS = {
        API: {
            Manager: {
                runSearch: async (_q, _box, _unused, opts) => {
                    opts.loadingCallback(true, 'results', 'Loading active');
                    apiBox.dataset.eveSearchRequestId = 'superseded-req';
                    opts.loadingCallback(false, 'results', 'Stale ignored');
                    return { sources: { demo: [] } };
                },
            },
        },
    };
    await win.SearchCoordinatorFlow.performContentSearch('berserk', 'api', { layout: 'grid', liveSearch: false }, false);
    assert.equal(loadingCalls.some(([show, id, msg]) => show === true && id === 'results' && msg === 'Loading active'), true);
    assert.equal(loadingCalls.some(([, , msg]) => msg === 'Stale ignored'), false);
});

test('sc-managed delegates searchManagedFandom and be-proxy-manager fails closed without BrowserEmulator', async () => {
    const errs = [];
    const fandomCalls = [];
    const win = {
        FandomSearch: {
            searchManagedFandom: async (domains, query) => {
                fandomCalls.push([domains, query]);
                return [{ title: 'Hit' }];
            },
        },
    };
    const ctx = vm.createContext({
        window: win,
        FandomSearch: win.FandomSearch,
        console: { log() {}, warn() {}, error: (...a) => errs.push(a.join(' ')) },
    });
    loadFile(ctx, `${SC}/features/search-manager/search-coordinator-components/sc-managed.js`);
    loadFile(ctx, `${SC}/utils/browser-emulator/be-proxy-manager.js`);

    assert.equal(typeof win.SearchCoordinatorManaged.searchManagedFandom, 'function');
    const res = await win.SearchCoordinatorManaged.searchManagedFandom(['naruto.fandom.com'], 'naruto', {});
    assert.equal(res[0].title, 'Hit');
    assert.deepEqual(fandomCalls, [[['naruto.fandom.com'], 'naruto']]);
    assert.ok(errs.some((e) => /BrowserEmulator core must be loaded/i.test(e)));
});

test('rp-proxy recursion guard, cpt-tester missing dep guard, event-bus init, suh-search-control, fandom-discovery, cpm-core, and cors-proxy-manager', async () => {
    const warns = [];
    const errs = [];
    const searches = [];
    const searchInput = { value: '' };
    const win = { FandomDiscovery: {} };
    const ctx = vm.createContext({
        window: win,
        document: {
            readyState: 'complete',
            getElementById: (id) => (id === 'search-input' ? searchInput : null),
        },
        SearchManager: { search: (q, t) => searches.push([q, t]) },
        Date,
        Proxy,
        setTimeout: () => 0,
        clearTimeout: () => {},
        console: {
            log() {},
            warn: (...a) => warns.push(a.join(' ')),
            error: (...a) => errs.push(a.join(' ')),
        },
    });
    win.SearchManager = ctx.SearchManager;

    loadFile(ctx, `${SC}/core/registry-protection-components/rp-proxy.js`);
    loadFile(ctx, `${SC}/utils/cors-proxy-tester-components/cpt-tester.js`);
    loadFile(ctx, `${SC}/utils/event-bus.js`);
    win.EventBus = win.EventBus || vm.runInContext('EventBus', ctx);
    ctx.EventBus = win.EventBus;
    loadFile(ctx, `${SC}/search/search-ui-handler-components/suh-search-control.js`);
    loadFile(ctx, `${SC}/discovery/fandom-discovery/search-coordinator.js`);
    loadFile(ctx, `${SC}/utils/cors-proxy/cors-proxy-manager.js`);
    const cpm = win.CORSProxyManager || vm.runInContext('CORSProxyManager', ctx);

    // RPProxy recursive register fallback when call depth > 3
    const inner = { register: () => { throw new Error('should not recurse'); } };
    const wrapped = new Proxy({ _inner: inner }, win.RPProxy.createProxyHandler());
    win._registryMethodCalls = { register: 4 };
    const mod = { version: '2.0.0', _initialized: true };
    assert.equal(wrapped.register('DemoMod', mod), mod);
    assert.equal(inner._modules.DemoMod.instance, mod);
    assert.ok(warns.some((w) => /recursive call to register/i.test(w)));

    // CPTTester fails closed when CPTCommon is absent
    const missingDep = await win.CPTTester.testGoogleAccess('https://p.test/?u=');
    assert.equal(missingDep.accessible, false);
    assert.equal(missingDep.error, 'Missing dependencies');

    // EventBus.init returns this for chaining + SUHSearchControl subscribes to ui:searchRequested
    assert.equal(ctx.EventBus.init(), ctx.EventBus);
    assert.equal(ctx.EventBus._initialized, true);
    win.SUHSearchControl.setupEventBus();
    ctx.EventBus.publish('ui:searchRequested', { query: 'chainsaw', type: 'wiki' });
    assert.equal(searchInput.value, 'chainsaw');
    assert.deepEqual(searches, [['chainsaw', 'wiki']]);

    // FandomDiscovery empty query returns [] and warns
    const warnBefore = warns.length;
    const emptyRes = await win.FandomDiscovery.searchFandom('');
    assert.equal(Array.isArray(emptyRes), true);
    assert.equal(emptyRes.length, 0);
    assert.ok(warns.length > warnBefore);

    // CORSProxyManager.init returns false and logs error when CPMCore is absent
    const errBefore = errs.length;
    assert.equal(cpm.init(), false);
    assert.ok(errs.length > errBefore);

    // CPMCore.init short-circuits when already initialized
    loadFile(ctx, `${SC}/utils/cors-proxy/components/cpm-core.js`);
    let logCount = 0;
    ctx.console.log = () => { logCount += 1; };
    assert.equal(win.CPMCore.init(), true);
    assert.equal(logCount, 1);
    assert.equal(win.CPMCore.init(), true);
    assert.equal(logCount, 1);
});

test('Wiki refresh reports one awaited result through its actual facades and restores the reload control', async () => {
    let reads = 0, writes = 0, listWrites = 0, fail = false, deferred, hold = false;
    const notices = [], managerStorage = {categoryContext:'Alpha',_getPrefixedKey(key){return this.categoryContext+'_'+key;}};
    const ctx = vm.createContext({console:{log(){},warn(){},error(){}}, EventTarget, CustomEvent, setTimeout, clearTimeout,
        alert(){}, document:{readyState:"loading",addEventListener(){}}, StorageManager:managerStorage,
        EveOS:{API:{Core:{fetchWikimediaJson:async url=>{reads++; if (hold) return new Promise(resolve=>{deferred=resolve;});
            return fail || url.includes('Missing') ? {query:{pages:{p:{missing:true}}}} : {query:{pages:{p:{title:'Page',extract:'snippet',thumbnail:{source:'img'}}}}};}}}},
        CacheWikipedia:{updateWikipediaEntryData:async()=>{writes++;return true;}},
        EveStorageRuntime:{updateLegacyKnowledge:async(key,updater,physical)=>{listWrites++; assert.equal(physical,'Alpha_wikiEntries');return true;}}
    });
    ctx.window=ctx;
    for(const file of ['wiki-entries/wiki-entries-components/we-fetcher.js','wiki-entries/wiki-entries.js',
        'wiki-manager/wm-delegates.js','wiki-manager/wm-entries.js','wiki-manager/wiki-manager.js',
        'wiki-cache-manager/wiki-cache-manager-components/wcm-update.js','wiki-cache-manager/wiki-cache-manager.js']) loadFile(ctx,`${SC}/wiki/${file}`);
    ctx.WikiManager._wikiEntries=[{title:'Page',name:'My page'}];
    ctx.WikiManager.renderWikiEntryList=()=>{}; ctx.WikiManager._notify=(message,kind)=>notices.push([message,kind]);
    const result=await ctx.WikiEntries.updateWikipediaData('Page');
    assert.deepEqual([reads,writes,listWrites],[1,1,1],'one network result, cache write and list write');
    assert.equal(result,true);
    assert.equal(ctx.WikiManager.wikiEntries[0].imageUrl,'img','read-only facade must reflect saved owner state');
    const button={textContent:'Reload',disabled:false,style:{opacity:'',cursor:''}};
    hold=true;
    const pending=ctx.WikiManager.reloadWikiEntryStatus('Page',button);
    assert.equal(button.disabled,true);
    await Promise.resolve();
    assert.equal(notices.length,0,'do not report success until the actual fetch resolves');
    deferred({query:{pages:{p:{title:'Page',extract:'new',thumbnail:{source:'new-img'}}}}});
    await pending;
    assert.equal(button.disabled,false); assert.equal(button.textContent,'Reload');
    assert.equal(notices.at(-1)[1],'success'); assert.equal(ctx.WikiManager.wikiEntries[0].imageUrl,'new-img');
    hold=false; fail=true;
    await ctx.WikiManager.reloadWikiEntryStatus('Missing',button);
    assert.equal(button.disabled,false); assert.equal(notices.at(-1)[1],'error');
    fail=false; ctx.WikiManager._wikiEntries.push({title:'Missing'});
    await ctx.WikiManager.reloadAllWikiStatus();
    assert.equal(notices.at(-1)[1],'warning'); assert.match(notices.at(-1)[0],/Updated 1\/2/);
    hold=true; fail=false;
    const stale=ctx.WikiManager._updateWikipediaData('Page');
    const before=[writes,listWrites]; managerStorage.categoryContext='Beta';
    ctx.WikiManager._wikiEntries=[{title:'Page',name:'Beta',imageUrl:'beta'}];
    deferred({query:{pages:{p:{title:'Page',thumbnail:{source:'old-alpha'}}}}});
    assert.equal(await stale,false,'old category must not write into current category');
    assert.deepEqual([writes,listWrites],before); assert.equal(ctx.WikiManager.wikiEntries[0].imageUrl,'beta');
});
