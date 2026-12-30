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

test('WikiStore mutations and ordinary manager actions require storage acknowledgement and exact category scope', async () => {
    const kept={fandomDomains:[{domain:'old.fandom.com'}],wikiEntries:[{title:'Old'}],wikiCategories:[{category:'Old'}]};
    const saves=[], notices=[], rendered=[], changes=[]; let accepted=false, finishLoad, deferRead=false;
    const storage={categoryContext:'Alpha',KEYS:{},
        async loadDataAsync(key,fallback,scope){const value=(kept[key]||fallback).map(item=>({...item}));
            if(deferRead)return new Promise(resolve=>{finishLoad=()=>resolve(value);});return value;},
        async saveDataAsync(key,next,scope){saves.push([key,scope,next]); if(accepted)kept[key]=next;return accepted;}};
    const ctx=vm.createContext({window:null,StorageManager:storage,console:{log(){},warn(){},error(){}},
        alert:msg=>notices.push(msg),confirm:()=>true}); ctx.window=ctx;
    for(const file of ['wiki-store/wiki-store.js','wiki-manager/wm-entries.js','wiki-manager/wm-fandom.js','wiki-manager/wm-categories.js'])
        loadFile(ctx,`${SC}/wiki/${file}`);
    const api=ctx.WikiStore;
    for(const [method,args] of [['addFandomDomain',['new.fandom.com']],['updateFandomDomain',['old.fandom.com',{name:'Changed'}]],
        ['removeFandomDomain',['old.fandom.com']],['addWikiEntry',['New']],['removeWikiEntry',['Old']],
        ['addWikiCategory',['New']],['removeWikiCategory',['Old']]]) assert.equal(await api[method](...args),false,method);
    assert.equal(saves.length,7); assert.ok(saves.every(row=>row[1]==='Alpha'),'all writes must bind captured scope');
    assert.deepEqual(kept.wikiEntries,[{title:'Old'}]);
    ctx.WikiManagerEntries.renderWikiEntryList=async()=>rendered.push('entry');
    ctx.WikiManagerCategories.renderWikiCategoryList=async()=>rendered.push('category');
    ctx.WikiManagerFandom.renderFandomDomainList=async()=>rendered.push('fandom');
    ctx.WikiManagerDelegates={updateWikipediaData:()=>changes.push('refresh'),updateFandomData:()=>changes.push('refresh'),
        updateDiscoveryButtonStatus:(...args)=>changes.push(args)};
    for(const [owner,method,args] of [[ctx.WikiManagerEntries,'addWikiEntry',['New']],[ctx.WikiManagerEntries,'removeWikiEntry',['Old']],
        [ctx.WikiManagerFandom,'addFandomDomain',['new.fandom.com']],[ctx.WikiManagerFandom,'removeFandomDomain',['old.fandom.com']],
        [ctx.WikiManagerCategories,'addWikiCategory',['New']],[ctx.WikiManagerCategories,'removeWikiCategory',['Old']]])
        assert.equal(await owner[method](...args),false,method);
    assert.deepEqual([rendered.length,changes.length],[0,0],'held writes may not announce changed UI');
    accepted=true; assert.equal(await ctx.WikiManagerEntries.addWikiEntry('New'),true);
    assert.deepEqual(kept.wikiEntries.map(row=>row.title),['Old','New']);
    assert.equal(rendered.length,1); assert.equal(changes.length,2);
    const before=saves.length; deferRead=true;
    const pending=api.addWikiEntry('Stale'); storage.categoryContext='Beta'; finishLoad();
    assert.equal(await pending,false); assert.equal(saves.length,before,'old read must not write into new category');
});

test('ordinary Wiki input owners bind actual inputs once and only clear an acknowledged unchanged form', async () => {
    let finish, count=0, categorySearch=0, categoryAdds=0, fallbackClicks=0, directRendererClicks=0; const elements=new Map();
    function element(id,value='') {const handlers=[];const node={value,disabled:false,handlers,addEventListener(type,fn){handlers.push(fn);},
        removeEventListener(type,fn){const index=handlers.indexOf(fn);if(index>=0)handlers.splice(index,1);}};elements.set(id,node);return node;}
    const wiki=element('wikiEntryInput','New title'); const wikiBtn=element('addWikiBtn');
    const fandom=element('fandomDomainInput','new.fandom.com');element('addFandomBtn');
    const category=element('wikiCategoryInput','New category');const catBtn=element('addWikiCategoryBtn'); const searchBtn=element('searchWikiCategoriesBtn');
    const ctx=vm.createContext({window:null,document:{getElementById:id=>elements.get(id)||null},console:{log(){},warn(){},error(){}},
        alert(){},WikiManager:{addWikiEntry:()=>{count++;return new Promise(resolve=>{finish=resolve;});},
            addFandomDomain:async()=>false,addWikiCategory:async()=>{categoryAdds++;return true;},searchWikiCategories:()=>{categorySearch++;}}});ctx.window=ctx;
    ctx.directAddWikiEntry=()=>{fallbackClicks++;};
    loadFile(ctx,`${SC}/utils/event-manager/em-wiki.js`);
    ctx.EventManagerWiki.setupWikiManagement();ctx.EventManagerWiki.setupWikiManagement();
    assert.equal(wikiBtn.handlers.length,1,'one temporary emergency binding'); wikiBtn.handlers[0](); assert.equal(fallbackClicks,1);
    loadFile(ctx,`${SC}/wiki/wiki-manager/wm-input.js`);
    ctx.WikiManagerInput.setupButtonHandlers();ctx.EventManagerWiki.setupWikiManagement();ctx.WikiManagerInput.setupButtonHandlers();
    assert.equal(wikiBtn.handlers.length,1,'one owner per Add Entry button, replaces temporary fallback');
    wikiBtn.onclick=()=>{directRendererClicks++;}; let stopped=false;
    let pending=wikiBtn.handlers[0]({stopImmediatePropagation(){stopped=true;}}); if(!stopped)wikiBtn.onclick();
    assert.equal(directRendererClicks,0,'legacy onclick cannot duplicate ordinary Add Entry');
    assert.equal(count,1);finish(false);await pending;assert.equal(wiki.value,'New title');
    pending=wikiBtn.handlers[0](); wiki.value='Newer draft';finish(true);await pending;assert.equal(wiki.value,'Newer draft');
    pending=wikiBtn.handlers[0]();finish(true);await pending;assert.equal(wiki.value,'');
    await ctx.WikiManagerInput.handleAddFandomClick();assert.equal(fandom.value,'new.fandom.com');
    await catBtn.handlers[0]();assert.equal(category.value,'');assert.equal(categoryAdds,1);
    await searchBtn.handlers[0]();assert.equal(categorySearch,1);assert.equal(categoryAdds,1);
    const template=fs.readFileSync(path.join(ROOT,SC,'ui/templates/scraper-panel-template.js'),'utf8');
    assert.doesNotMatch(template,/id="addWikiCategoryBtn"[^>]*onclick=/,'the category action is owned by the bound handler');
});

test('ordinary result dedup preserves distinct Wikipedia excerpts and merges only exact excerpt URLs', () => {
    const ctx = vm.createContext({ console: {log(){}, warn(){}, error(){}} });
    ctx.window = ctx;
    loadFile(ctx, `${SC}/features/result-processor/result-deduplicator-components/rd-similarity.js`);
    loadFile(ctx, `${SC}/features/result-processor/result-deduplicator.js`);
    loadFile(ctx, `${SC}/features/result-processor/result-processor.js`);
    const base = 'https://en.wikipedia.org/wiki/Example';
    const article = {title:'Example', url:base, isMainArticle:true, source:'wikipedia'};
    const a = {title:'Example', url:base+'#:~:text=First', isTextMatch:true, matchNumber:1, source:'wikipedia'};
    const b = {...a, url:base+'#:~:text=first', matchNumber:2};
    const c = {...a, url:base+'#:~:text=Second', matchNumber:3};
    const duplicate = {...a, source:'cache', snippet:'An excerpt returned by both providers'};
    const inputs = [article,a,b,c,duplicate];
    assert.equal(ctx.ResultProcessor.process(inputs,{smartDedup:false}).length,5);
    const result = ctx.ResultProcessor.process(inputs);
    assert.equal(result.length, 4);
    assert.equal(result.find(row => row.url === base).isMainArticle,true);
    assert.equal(result.find(row => row.url === a.url).sourceCount,2);
    assert.equal(result.find(row => row.url === b.url).matchNumber,2);
    assert.equal(result.find(row => row.url === c.url).matchNumber,3);
    assert.deepEqual(Array.from(result.find(row => row.url === a.url).mergedSources).sort(), ['cache','wikipedia']);
});

test('ordinary result dedup accepts object-property titles and retains true article aliases', () => {
    const ctx = vm.createContext({ console: {log(){}, warn(){}, error(){}} });
    ctx.window = ctx;
    loadFile(ctx, `${SC}/features/result-processor/result-deduplicator-components/rd-similarity.js`);
    loadFile(ctx, `${SC}/features/result-processor/result-deduplicator.js`);
    loadFile(ctx, `${SC}/features/result-processor/result-processor.js`);
    const result = ctx.ResultProcessor.deduplicate([
        {title:'constructor', source:'wikipedia'},
        {title:'__proto__', source:'wikipedia'},
        {title:'Spider-Man', isMainArticle:true, source:'wikipedia', categories:['Heroes']},
        {title:'Spiderman', source:'fandom', categories:['Marvel']},
        {title:'Peter Parker', source:'other', aliases:['Spider-Man']}
    ]);
    assert.equal(result.length,3);
    assert.ok(result.some(row => row.title === 'constructor'));
    assert.ok(result.some(row => row.title === '__proto__'));
    const article=result.find(row => row.title==='Spider-Man');
    assert.equal(article.sourceCount,3);
    assert.deepEqual(Array.from(article.categories).sort(), ['Heroes','Marvel']);
    assert.deepEqual(Array.from(article.mergedSources).sort(), ['fandom','other','wikipedia']);
});

test('ordinary overlapping WikiStore list mutations do not overwrite acknowledged siblings', async () => {
    let entries=[{title:'Old'}], failNext=false;
    const storage={categoryContext:'Alpha', KEYS:{WIKI_ENTRIES:'wikiEntries'},
        loadDataAsync:async()=>structuredClone(entries),
        saveDataAsync:async(key,next,scope)=>{
            assert.equal(scope,'Alpha');
            if(failNext){failNext=false;return false;}
            entries=structuredClone(next);return true;
        }};
    const ctx=vm.createContext({StorageManager:storage,console:{log(){},warn(){},error(){}}}); ctx.window=ctx;
    loadFile(ctx,`${SC}/wiki/wiki-store/wiki-store.js`);
    const [one,two]=await Promise.all([ctx.WikiStore.addWikiEntry('One'),ctx.WikiStore.addWikiEntry('Two')]);
    assert.deepEqual([one,two],[true,true]);
    assert.deepEqual(entries.map(x=>x.title),['Old','One','Two']);
    failNext=true;
    const [failed,ok]=await Promise.all([ctx.WikiStore.removeWikiEntry('Old'),ctx.WikiStore.addWikiEntry('Three')]);
    assert.deepEqual([failed,ok],[false,true]);
    assert.deepEqual(entries.map(x=>x.title),['Old','One','Two','Three']);
    let release, started, reads=0;
    const saveStarted=new Promise(resolve=>{started=resolve;});
    storage.loadDataAsync=async()=>{reads++;return structuredClone(entries);};
    storage.saveDataAsync=async()=>new Promise(resolve=>{release=resolve;started();});
    const inFlight=ctx.WikiStore.addWikiEntry('Four');
    const queued=ctx.WikiStore.addWikiEntry('Five');
    await saveStarted;
    assert.equal(reads,1,'second list read waits for first write acknowledgement');
    storage.categoryContext='Beta';
    release(true);
    assert.deepEqual(await Promise.all([inFlight,queued]),[false,false]);
    assert.equal(reads,1,'stale queued record cannot read or save against a different scope');
});
