'use strict';
// Behavioural contracts for Data State and AutoTitle lines the DEX usefulness
// sample showed no existing check would notice if removed.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const DS = 'js/modules/features/data-state/';
const AT = 'js/modules/features/autotitle/';
const plain = value => JSON.parse(JSON.stringify(value));

function loadFile(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

function context(extra = {}) {
    const warnings = [];
    const ctx = vm.createContext({
        console: { warn: message => warnings.push(message), log() {}, info() {}, error() {} },
        setTimeout, clearTimeout, URL, AbortController, ...extra
    });
    ctx.window = ctx;
    ctx._warnings = warnings;
    return ctx;
}

function dataStateScripts() {
    const dir = path.join(ROOT, 'js/config/manifest/scripts.parts');
    const text = fs.readdirSync(dir).map(name => fs.readFileSync(path.join(dir, name), 'utf8')).join('\n');
    return [...new Set(text.match(/features\/data-state\/[^?'"]*/g))].map(rel => 'js/modules/' + rel);
}

test('the data store facade publishes only when capture and apply are ready', () => {
    const full = context({ document: { getElementById: () => null } });
    dataStateScripts().forEach(rel => loadFile(full, rel));
    assert.equal(typeof full.EveDataStore.Store.applyCardState, 'function');
    assert.equal(full.EveDataStore.applyReady, true);
    assert.equal(full.EveDataStore.applyScopedReady, true);

    const core = context({ EveDataStore: { captureReady: true } });
    loadFile(core, DS + 'data-state.core.js');
    assert.equal(core.EveDataStore.Store, undefined);
    assert.equal(core._warnings.length, 1);

    const apply = context({ EveDataStore: { captureReady: true, applySharedReady: true } });
    loadFile(apply, DS + 'data-state.apply.js');
    assert.equal(apply.EveDataStore.applyReady, undefined);
    assert.equal(apply._warnings.length, 1);

    const scoped = context({ EveDataStore: { captureReady: true, applySharedReady: true, applyScopedHelpersReady: true } });
    loadFile(scoped, DS + 'data-state.apply.scoped.js');
    assert.equal(scoped.EveDataStore.applyScopedReady, undefined);
    assert.equal(scoped._warnings.length, 1);
});

test('restored folder maps order siblings by order, then name', () => {
    const ctx = context({ document: { getElementById: () => null } });
    dataStateScripts().forEach(rel => loadFile(ctx, rel));
    const { childrenByParent } = ctx.EveDataStore.buildFolderMaps([
        { id: 'c', name: 'Charlie', order: 2 },
        { id: 'b', name: 'Bravo', order: 1 },
        { id: 'a', name: 'Alpha', order: 1 },
        { id: 'k', name: 'Kid', parentId: 'c', order: 0 }
    ]);
    assert.deepEqual(plain(childrenByParent.get('__root__').map(node => node.id)), ['a', 'b', 'c']);
    assert.deepEqual(plain(childrenByParent.get('c').map(node => node.id)), ['k']);
});

test('workspace capture keys folder trees with the library state argument order', () => {
    const ctx = context({ EveDataStore: { CaptureModules: {} } });
    loadFile(ctx, DS + 'data-state.capture.scoped.filters.js');
    const helpers = ctx.EveDataStore.CaptureModules.createCaptureScopedFilterHelpers({
        getLinks: () => [], cloneConnections: () => [],
        getLibraryStateModule: () => ({
            parseScopedCategoryKey: key => { const [workspaceId, categoryName] = key.split('::'); return { workspaceId, categoryName, scoped: true }; },
            buildScopedCategoryKey: (categoryName, workspaceId) => `${workspaceId}|${categoryName}`
        })
    });
    assert.deepEqual(plain(helpers.filterFolderTreesForWorkspace({ 'main::Books': { n: 1 }, 'work::Books': { n: 2 } }, 'main')),
        { 'main|Books': { n: 1 } });
});

test('a strategy retry returns the best result even when none is accepted', async () => {
    const ctx = context({ EveOS: { Autotitle: { CoreUtils: {} } } });
    loadFile(ctx, AT + 'autotitle-core.helpers.js');
    const run = ctx.EveOS.Autotitle.RuntimeCore.createStrategyRunner('https://x.test/a');
    let calls = 0;
    const result = await run(async () => { calls += 1; return calls === 1 ? { title: 'Weak' } : null; }, 1000,
        { attempts: 2, retryDelayMs: 0, accept: () => false });
    assert.equal(calls, 2);
    assert.deepEqual(plain(result), { title: 'Weak' });
});

function htmlDoc(selectors) {
    const el = attrs => ({ textContent: attrs.text || '', getAttribute: key => (key in attrs ? attrs[key] : null) });
    const map = Object.fromEntries(Object.entries(selectors).map(([key, rows]) => [key, rows.map(el)]));
    return { querySelector: sel => (map[sel] || [])[0] || null, querySelectorAll: sel => map[sel] || [] };
}

function strategySandbox(doc, contents) {
    const ctx = context({
        location: { protocol: 'http:' }, encodeURIComponent, DOMException,
        DOMParser: class { parseFromString() { return doc; } }
    });
    ctx.EveOS = { Autotitle: { HtmlParse: { fetchJsonViaXhr: async () => ({ contents }) } } };
    return ctx;
}

test('MangaFire never picks an SVG cover over a real image', async () => {
    const doc = htmlDoc({
        'meta[property="og:title"]': [{ content: 'Blade' }],
        img: [{ src: 'https://static.mfcdn.cc/cover/webp/crown.svg' }, { src: 'https://static.mfcdn.cc/images/crown.jpg' }]
    });
    const ctx = strategySandbox(doc, '<html></html>');
    loadFile(ctx, AT + 'strategies/mangafire-html.js');
    const result = await ctx.EveOS.Autotitle.Strategies.MangaFireHtml('https://mangafire.to/manga/blade.1');
    assert.equal(result.coverUrl, 'https://static.mfcdn.cc/images/crown.jpg');
});

test('gallery pages fall back to an inline image URL in the page source', async () => {
    const doc = htmlDoc({ '#gn': [{ text: 'Sunset Anthology - ExampleGallery' }] });
    const ctx = strategySandbox(doc, '<div>https://cdn.examplegallery.org/w/12/34/inline-cover.webp</div>');
    loadFile(ctx, AT + 'strategies/gallery-page-html.js');
    const result = await ctx.EveOS.Autotitle.Strategies.GalleryPageHtml('https://examplegallery.org/g/12345/abcdef1234/');
    assert.equal(result.coverUrl, 'https://cdn.examplegallery.org/w/12/34/inline-cover.webp');
});

test('capture readiness refuses incomplete owners and recovers when all capture modules arrive', () => {
    const ctx=context({document:{getElementById:()=>null}});
    const load=name=>loadFile(ctx, DS+'data-state.'+name+'.js');
    load('capture');
    assert.equal(ctx.EveDataStore.captureReady,undefined,'No capture factories cannot mean ready');
    assert.equal(ctx.EveDataStore.captureState,undefined);
    ctx.EveDataStore.CaptureModules.createCaptureCloneHelpers=()=>({captureState(){return {};}});
    load('capture');
    load('apply.shared');
    assert.equal(ctx.EveDataStore.captureCloneReady,undefined,'An incomplete clone owner is not published');
    assert.equal(ctx.EveDataStore.applySharedReady,undefined,'Recovery is held until complete clone helpers exist');
    assert.equal(ctx.EveDataStore.captureState,undefined);
    load('capture.clone');
    load('capture.scoped');
    load('capture');
    assert.equal(ctx.EveDataStore.captureReady,undefined,'Missing scoped factories cannot mean ready');
    assert.equal(ctx.EveDataStore.captureCloneReady,true,'The complete independent clone owner must remain available');
    assert.equal(typeof ctx.EveDataStore.captureState,'function','Whole state capture does not require scoped factories');
    assert.equal(ctx.EveDataStore.captureWorkspace,undefined,'Do not publish incomplete scoped helpers');
    const cloneOwner=ctx.EveDataStore.captureState;
    load('apply.shared');
    assert.equal(ctx.EveDataStore.applySharedReady,true,'Independent clone-only recovery keeps its native owner');
    assert.equal(typeof ctx.EveDataStore.applyKnowledgeState,'function');
    for(const name of ['capture.scoped.base','capture.scoped.pins','capture.scoped.captures'])load(name);
    load('capture');
    assert.equal(ctx.EveDataStore.captureReady,undefined,'Missing base filter and structure helpers must remain held');
    load('capture.scoped.filters');
    load('capture.scoped.structure');
    load('capture');
    assert.equal(ctx.EveDataStore.captureReady,true);
    assert.equal(ctx.EveDataStore.captureState,cloneOwner,'Scoped retry must not replace already published clone owner');
    for(const name of ['captureState','captureStateSections','captureWorkspace','captureGroup','captureCard','captureFolder','captureBookmark'])
        assert.equal(typeof ctx.EveDataStore[name],'function',name);
    const owner=ctx.EveDataStore.captureState;
    load('capture');
    assert.equal(ctx.EveDataStore.captureState,owner,'A complete owner is published only once');
});
