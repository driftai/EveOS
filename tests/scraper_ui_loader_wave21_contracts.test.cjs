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

test('Fandom lazy thumbnails use the actual proxy owner on file pages and retry a failed domain later', async () => {
    const calls=[], inserted=[]; let fail=true;
    const links=new Map();
    const container={querySelector(selector){ return selector==='a[href]'?null:links.get(selector.slice(8,-2))||null; },
        querySelectorAll(){return Array.from(links.values());}};
    function addLink(url){
        const item={firstChild:null,querySelector:()=>null,insertBefore:img=>inserted.push([url,img.src]),classList:{add(){}}};
        links.set(url,{getAttribute:key=>key==='href'?url:null,closest:()=>item});
    }
    const a={domain:'one.fandom.com',url:'https://one.fandom.com/wiki/First'};
    const b={url:'https://one.fandom.com/wiki/Second'};
    const c={url:'https://two.fandom.com/wiki/Next'};
    const malformed={url:'not a URL'};
    const unrelated={url:'https://fandom.com.example/wiki/Misleading'};
    for(const row of [a,b,c])addLink(row.url);
    const ctx=vm.createContext({URL, console:{log(){},warn(){},error(){}},location:{protocol:'file:'},
        document:{querySelector:()=>container,createElement:()=>({style:{}})},
        CORSProxyManager:{async fetch(url){calls.push(url);if(fail&&url.includes('one.fandom.com'))return {ok:false};
            return {ok:true,json:async()=>({image:'https://images.example.test/'+new URL(url).hostname})};}},
        fetch:async()=>{throw new Error('raw file-page fetch must not bypass proxy owner');}});
    ctx.window=ctx;
    runFile('js/modules/features/scraper/search/shared/thumbnail-loader.js', ctx);
    await ctx.ThumbnailLoader.loadFandomThumbnails([malformed,unrelated,a,b,c]);
    assert.equal(calls.length,2,'one request per valid domain');
    assert.equal(c.thumbnail,'https://images.example.test/two.fandom.com');
    assert.equal(a.thumbnail,undefined);assert.equal(b.thumbnail,undefined);
    assert.equal(a.hasTriedThumbnail,false,'transient failure must not poison later retry');
    fail=false;
    await ctx.ThumbnailLoader.loadFandomThumbnails([a,b,c]);
    assert.equal(calls.length,3,'one retry for failed domain, successful domain remains cached');
    assert.equal(a.thumbnail,'https://images.example.test/one.fandom.com');
    assert.equal(b.thumbnail,a.thumbnail);
    assert.equal(inserted.length,3);
    assert.ok(inserted.some(row=>row[0]===b.url),'each distinct article row receives the shared domain image');
    const cached={domain:'ONE.FANDOM.COM',url:'https://one.fandom.com/wiki/Quote"Part'};
    addLink(cached.url);
    await ctx.ThumbnailLoader.loadFandomThumbnails([cached]);
    assert.equal(calls.length,3,'same normalized domain reuses the successfully fetched image');
    assert.ok(inserted.some(row=>row[0]===cached.url),'quoted href is matched as data, not a selector');
    delete ctx.CORSProxyManager;
    const noTransport={url:'https://three.fandom.com/wiki/Skip'};
    await ctx.ThumbnailLoader.loadFandomThumbnails([noTransport]);
    assert.equal(noTransport.hasTriedThumbnail,undefined,'unavailable transport must not poison result');
});

test('ordinary Wiki export uses one captured storage scope and refuses a switched export', async () => {
    let switched=true; const scopes=[], dialogs=[], notices=[];
    const manager={categoryContext:'Alpha',KEYS:{FANDOM_DOMAINS:'fandomDomains',WIKI_ENTRIES:'wikiEntries',
        WIKI_DATA_STORE:'wikiDataStore',WIKI_CACHE_STORE:'wikiCacheStore',WIKI_CATEGORIES:'wikiCategories'},
        async loadDataAsync(key,fallback,context){scopes.push([key,context]);
            if(switched&&key==='fandomDomains')this.categoryContext='Beta';
            return Array.isArray(fallback)?[{scope:context||this.categoryContext}]:{scope:context||this.categoryContext};},
        loadFandomDomains(){return this.loadDataAsync('fandomDomains',[],this.categoryContext);},
        loadWikiEntries(){return this.loadDataAsync('wikiEntries',[],this.categoryContext);},
        loadFromDataStore(){return this.loadDataAsync('wikiDataStore',{},this.categoryContext);},
        loadFromCacheStore(){return this.loadDataAsync('wikiCacheStore',{},this.categoryContext);}
    };
    const ctx=vm.createContext({StorageManager:manager,location:{protocol:'file:'},console:{log(){},warn(){},error(){}},
        DMUtils:{showToast:(...args)=>notices.push(args)}});ctx.window=ctx;
    runFile('js/modules/features/scraper/data/data-manager-components/dm-export.js', ctx);
    runFile('js/modules/features/scraper/data/data-manager.js', ctx);
    ctx.DMExport._showExportDialog=(raw,name)=>dialogs.push([JSON.parse(raw),name]);
    assert.equal(await ctx.DataManager.exportData(),false,'A card switch cannot produce a mixed backup');
    assert.equal(dialogs.length,0);
    assert.equal(notices.at(-1)[1],'error');
    manager.categoryContext='Alpha';switched=false;scopes.length=0;
    assert.equal(await ctx.DataManager.exportData(),true);
    assert.equal(dialogs.length,1);
    assert.equal(dialogs[0][1],'wiki-data-backup.json');
    assert.deepEqual(scopes.map(row=>row[1]),Array(5).fill('Alpha'));
    const data=dialogs[0][0];
    assert.equal(data.fandomDomains[0].scope,'Alpha');
    assert.equal(data.wikiEntries[0].scope,'Alpha');
    assert.equal(data.wikiDataStore.scope,'Alpha');
    assert.equal(data.wikiCacheStore.scope,'Alpha');
    assert.equal(data.wikiCategories[0].scope,'Alpha');
    manager.loadDataAsync=async()=>{throw new Error('synthetic read failure');};
    assert.equal(await ctx.DataManager.exportData(),false);
    assert.equal(dialogs.length,1,'a failed read cannot create another export dialog');
    assert.equal(notices.at(-1)[1],'error');
});

test('Wiki export text stays literal and clipboard failure is not a successful copy', () => {
    const nodes=new Map(); const notices=[]; let copied=false, inner='';
    function element(){return {style:{},appendChild(){},remove(){},select(){},querySelector(selector){return nodes.get(selector.slice(1));},
        set innerHTML(value){inner=value;},get innerHTML(){return inner;}};}
    for(const id of ['export-textarea','export-filename','export-copy-btn','export-download-btn','export-close-btn'])nodes.set(id,element());
    const doc={createElement:element,body:element(),getElementById:id=>nodes.get(id)||null,execCommand:()=>copied};
    const ctx=vm.createContext({document:doc,console:{log(){},warn(){},error(){}},DMUtils:{showToast:(...args)=>notices.push(args)}});
    ctx.window=ctx;
    runFile('js/modules/features/scraper/data/data-manager-components/dm-export.js', ctx);
    const raw=JSON.stringify({title:'</textarea><img src=x onerror="unwanted()"> & text'});
    ctx.DMExport._showExportDialog(raw,'wiki-data-backup.json');
    assert.equal(nodes.get('export-textarea').value,raw,'Every export byte belongs to textarea value');
    assert.doesNotMatch(inner,/unwanted\(\)/,'Export content must never enter HTML markup');
    nodes.get('export-copy-btn').onclick();
    assert.equal(notices.at(-1)[1],'warning');
    copied=true;nodes.get('export-copy-btn').onclick();
    assert.equal(notices.at(-1)[1],'success');
});

test('Page freeze recovery never sweeps unrelated persistence, media, or global timer IDs', () => {
    const retained = new Map([['eve-state-fixture','personal'],['cache-fixture','backup'],['googleSearchEnabled','true']]);
    let reset=0, globalPause=0, scopedPause=0, cancelledFrames=0, timersCleared=0, googleInit=0;
    const outside={parentNode:{removeChild(){globalPause++;}}}, taskTimers=[];
    const search={innerHTML:'search',getAnimations:()=>[{pause(){scopedPause++;}}]};
    const results={innerHTML:'results',getAnimations:()=>[]};
    const ctx={console:{log(){},warn(){},error(){}},localStorage:{get length(){return retained.size;},key:i=>[...retained.keys()][i],removeItem:key=>retained.delete(key)},
        document:{readyState:'complete',getAnimations:()=>[{pause(){globalPause++;}}],querySelectorAll:sel=>sel.includes('video')||sel.includes('audio')?[{paused:false,pause(){globalPause++;}}]:[outside],
            getElementById:id=>id==='google-searchbox-container'?search:id==='google-results-container'?results:null},
        ModuleRegistry:{register(){},resetAll(){reset++;}},GoogleCSEEmbedded:{_initialized:true,init(){googleInit++;}},
        requestAnimationFrame:()=>3,cancelAnimationFrame(){cancelledFrames++;},clearTimeout(){timersCleared++;},clearInterval(){timersCleared++;},
        setTimeout:fn=>{taskTimers.push(fn);return taskTimers.length;}};
    ctx.window=ctx;vm.createContext(ctx);
    for(const file of ['components/pfr-ops.js','components/pfr-cse.js','page-freeze-recovery.js'])runFile(`js/modules/features/scraper/utils/page-freeze/${file}`,ctx);
    const messages=[];ctx.PageFreezeRecovery.performGeneralRecovery({},msg=>messages.push(msg));
    ctx.PageFreezeRecovery.performDeepRecovery(msg=>messages.push(msg));
    for(const fn of taskTimers)fn();
    assert.equal(retained.size,3);assert.equal(reset,0);assert.equal(globalPause,0);
    assert.equal(cancelledFrames,0);assert.equal(timersCleared,0);assert.equal(scopedPause,1);
    assert.equal(search.innerHTML,'');assert.equal(googleInit,1);
    assert.match(messages[0],/not confirmed|manual/i);
    assert.equal(ctx.PageFreezeRecovery.clearTimersOverThreshold(100),0);
    ctx.PFRCSE=undefined;ctx.PageFreezeRecovery.performDeepRecovery(msg=>messages.push(msg));
    assert.match(messages.at(-1),/Recovery failed/);assert.equal(retained.size,3);assert.equal(reset,0);
});
