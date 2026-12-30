'use strict';
// Behavioural contracts for Data Transfer and Library lines the DEX usefulness
// sample showed no existing check would notice if they were removed.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const LIB = 'js/modules/features/library/';
const LC = LIB + 'library-connections-components/';

function loadFile(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

const plain = value => JSON.parse(JSON.stringify(value));

function context(extra = {}) {
    const ctx = vm.createContext({ console: { warn() {}, log() {}, error() {} }, setTimeout, clearTimeout, ...extra });
    ctx.window = ctx;
    return ctx;
}

function dataTransferScripts() {
    const dir = path.join(ROOT, 'js/config/manifest/scripts.parts');
    const text = fs.readdirSync(dir).map(name => fs.readFileSync(path.join(dir, name), 'utf8')).join('\n');
    return text.match(/data-transfer\/data-transfer[^?'"]*/g).map(rel => 'js/modules/features/' + rel);
}

function loadDataTransfer() {
    const ctx = context({ document: { getElementById: () => null, addEventListener() {}, createElement: () => ({}) } });
    dataTransferScripts().forEach(rel => loadFile(ctx, rel));
    return ctx;
}

test('the manifest chain readies folder import and publishes the folder picker globally', () => {
    const ctx = loadDataTransfer();
    const ns = ctx.EveDataTransfer;
    assert.equal(ns.importParseReady, true);
    assert.equal(ns.importActivateReady, true);
    assert.equal(typeof ctx.activateDataPackFolderFromPicker, 'function');
    assert.equal(ctx.activateDataPackFolderFromPicker, ns.activateDataPackFolderFromPicker);
});

test('folder import infers workspace and card names and treats a missing file as null', async () => {
    const ns = loadDataTransfer().EveDataTransfer;
    assert.equal(ns.inferWorkspaceIdFromFolderName('Work-Desk--a1b2'), 'work');
    assert.equal(ns.inferWorkspaceIdFromFolderName('', 'home'), 'home');
    assert.equal(ns.inferCategoryFromFolderName('reading_list--x9'), 'Reading List');
    const parent = { async getFileHandle(name) { if (name === 'ok.json') return { name }; throw new Error('NotFound'); } };
    assert.deepEqual(await ns.getFileHandleIfExists(parent, 'ok.json'), { name: 'ok.json' });
    assert.strictEqual(await ns.getFileHandleIfExists(parent, 'missing.json'), null);
});

test('card restore moves scoped folder and library buckets to the target card', () => {
    const ns = loadDataTransfer().EveDataTransfer;
    const state = {
        metadata: { type: 'card', workspaceId: 'home', categoryName: 'Manga' },
        bookmarks: {
            links: [{ id: 'l1', workspace: 'home', category: 'Manga' }],
            folders: { 'home::Manga': { nodes: [{ id: 'f1' }] }, 'home::Other': { nodes: [] } }
        },
        library: { categories: { 'home::Manga': { entries: [{ id: 'e1' }] } }, connections: [] }
    };
    const next = ns.remapCardStateForRestore(state, { workspaceId: 'work', categoryName: 'Comics' });
    assert.deepEqual(Object.keys(next.bookmarks.folders).sort(), ['work::Comics', 'work::Other']);
    assert.deepEqual(plain(next.bookmarks.folders['work::Comics']), { nodes: [{ id: 'f1' }] });
    assert.deepEqual(plain(next.library.categories['work::Comics']), { entries: [{ id: 'e1' }] });
});

test('the export folder writer stays uninitialized while shared helpers are missing', () => {
    const calls = [], warnings = [];
    const factory = name => () => { calls.push(name); return {}; };
    const ctx = context({
        console: { warn: message => warnings.push(message) },
        EveDataTransfer: {
            exportUtilsReady: true,
            ExportModules: {
                createFolderWriterFsHelpers: factory('fs'),
                createFolderWriterTreeHelpers: factory('tree'),
                createFolderWriterCardHelpers: factory('cards')
            }
        }
    });
    loadFile(ctx, 'js/modules/features/data-transfer/data-transfer.export.folder.writer.js');
    assert.equal(ctx.EveDataTransfer.exportFolderWriterReady, undefined);
    assert.deepEqual(calls, []);
    assert.equal(warnings.length, 1);
    assert.match(warnings[0], /Shared or export utils missing/);
});

test('library folder indexes normalize parent ids for root and child nodes', () => {
    const ctx = context({ EveLibrary: { State: { getBookmarkFolderNodes: () => [
        { id: 'root', name: 'Root', parentId: '   ' },
        { id: 'child', name: 'Child', parentId: ' root ' },
        { id: 'child', name: 'Duplicate', parentId: null }
    ] } } });
    loadFile(ctx, LIB + 'search-filters.helpers.js');
    const { nodeMap, childrenMap } = ctx.EveLibrary.SearchModules.helpers.buildFolderIndexes('Manga', 'main');
    assert.strictEqual(nodeMap.get('root').parentId, null);
    assert.equal(nodeMap.get('child').parentId, 'root');
    assert.equal(nodeMap.get('child').name, 'Child');
    assert.deepEqual(plain(childrenMap.get('root').map(node => node.id)), ['child']);
});

test('connection repair saves when it drops a malformed connection', () => {
    const saves = [];
    const conn = { id: 'c1', linkId: 'l1', libraryEntryId: 'e1', workspace: 'main', categoryName: 'Manga' };
    const lib = { entries: [{ id: 'e1' }] };
    const ctx = context({ EveLibrary: {
        State: { getCategoryLibrary: () => lib, getAllLibraries: () => ({ 'main::Manga': lib }) },
        ConnectionsCore: {
            connections: [null, conn],
            findLinkById: () => ({ id: 'l1', workspace: 'main', category: 'Manga' }),
            normalizeWorkspaceId: value => String(value || 'main'),
            normalizeCategoryName: value => String(value || 'Unsorted'),
            generateId: () => 'new', deepClone: value => JSON.parse(JSON.stringify(value)),
            saveConnections: () => saves.push('save')
        }
    } });
    loadFile(ctx, LC + 'lc-entry-lookup.js');
    ctx.EveLibrary.ConnectionsCore.repairScopedLibraryEntries();
    assert.deepEqual(plain(ctx.EveLibrary.ConnectionsCore.connections), [conn]);
    assert.deepEqual(saves, ['save']);
});

test('a library entry edit pushes its title to the linked bookmark', () => {
    const link = { id: 'b', title: 'Old', url: 'https://x.test/a', coverImage: 'c.png' };
    let saved = 0;
    const ctx = context({ EveLibrary: { ConnectionsCoreModules: {} } });
    loadFile(ctx, LC + 'lc-actions.sync.js');
    const core = {
        connections: [{ linkId: 'b', libraryEntryId: 'e', workspace: 'main', categoryName: 'Books' }],
        normalizeCategoryName: value => String(value || 'Unsorted'),
        normalizeWorkspaceId: value => String(value || 'main'),
        getLinks: () => [link], saveLinks: () => { saved += 1; }, emitLinkedEntryUpdated() {}
    };
    const actions = ctx.EveLibrary.ConnectionsCoreModules.createActionsSync(core);
    actions.syncFromLibraryEntry('Books', { id: 'e', title: 'New', image: 'c.png' }, 'main');
    assert.equal(link.title, 'New');
    assert.equal(link.url, 'https://x.test/a');
    assert.equal(saved, 1);
});

test('promoting a bookmark creates a library entry and connection in its scoped card', () => {
    const lib = { entries: [] };
    let libSaves = 0, connSaves = 0;
    const ctx = context({ showToast() {}, EveLibrary: {
        ConnectionsCoreModules: {},
        State: { getCategoryLibrary: (cat, ws) => { assert.deepEqual([cat, ws], ['Books', 'work']); return lib; } },
        Storage: { saveLibrary: () => { libSaves += 1; } }
    } });
    loadFile(ctx, LC + 'lc-actions.promote.js');
    const core = {
        connections: [],
        findLinkById: () => ({ id: 'b1', title: 'Dune', url: 'https://x.test/dune', category: 'Books', workspace: 'work' }),
        findConnectionByLinkId: () => null,
        normalizeWorkspaceId: value => String(value || 'main'),
        getDefaultStatus: () => 'Planned', generateId: () => 'c-new',
        saveConnections: () => { connSaves += 1; }
    };
    const actions = ctx.EveLibrary.ConnectionsCoreModules.createActionsPromote(core);
    const conn = actions.promoteLink('b1', { silent: true });
    assert.equal(conn.id, 'c-new');
    assert.equal(lib.entries.length, 1);
    assert.equal(lib.entries[0].title, 'Dune');
    assert.equal(conn.libraryEntryId, lib.entries[0].id);
    assert.deepEqual([libSaves, connSaves, core.connections.length], [1, 1, 1]);
    delete ctx.EveLibrary.Storage;
    assert.equal(actions.promoteLink('b1', { silent: true }), null);
    assert.deepEqual([lib.entries.length, core.connections.length], [1, 1]);
});

test('loading connections applies the legacy copy before persisted storage answers', async () => {
    const legacy = [{ id: 'c1', linkId: 'l1', libraryEntryId: 'e1', workspace: 'main', categoryName: 'Books' }];
    let resolve;
    const ctx = context({
        CustomEvent: class { constructor(type, init) { this.type = type; this.detail = init?.detail; } },
        dispatchEvent() {},
        localStorage: { getItem: key => (key === 'eveLibraryConnections' ? JSON.stringify(legacy) : null), setItem() {} },
        EveCoreStorage: { loadJson: () => new Promise(done => { resolve = done; }) }
    });
    loadFile(ctx, LC + 'lc-state.js');
    const core = ctx.EveLibrary.ConnectionsCore;
    const pending = core.loadConnections({ force: true });
    assert.deepEqual(plain(core.connections), legacy);
    assert.deepEqual(plain(ctx.EveLibrary.Connections), legacy);
    resolve([]);
    await pending;
    assert.deepEqual(plain(core.connections), []);
});

test('stats renderer remembers the distribution mode per card', () => {
    const seen = [];
    const ctx = context({ EveLibrary: {
        State: { getCategoryDataType: () => '' },
        StatsCalc: {}, ChartUtils: {},
        StatsRendererKpi: {}, StatsRendererWidgets: {},
        StatsRendererCharts: { renderCharts: params => seen.push(params) },
        createStatsRendererHelpers: () => ({
            getPrefix: cat => 'p-' + cat, getEntriesForStats: () => ({ entries: [] }),
            isFilmLikeEntry: () => false, getWorkspaceId: () => 'main', escapeHtml: v => v
        }),
        createStatsRendererActions: () => ({})
    } });
    loadFile(ctx, LIB + 'stats/stats-renderer.js');
    ctx.EveLibrary.StatsRenderer.setDistributionMode('Manga', 'TAGS');
    const { getDistributionMode, getBreakdownMode } = seen.at(-1);
    assert.equal(getDistributionMode('Manga'), 'tags');
    assert.equal(getDistributionMode('Books'), 'genre');
    assert.equal(getBreakdownMode('Manga'), 'status');
    ctx.EveLibrary.StatsRenderer.setDistributionMode('Manga', 'bogus');
    assert.equal(seen.at(-1).getDistributionMode('Manga'), 'genre');
});

test('publication chart shows a single zero bar when no entry has a year', () => {
    const charts = {};
    const ctx = context({ EveLibrary: {} });
    loadFile(ctx, LIB + 'stats/stats-renderer-charts.summary.js');
    ctx.EveLibrary.StatsRendererChartModules.summary.renderSummaryCharts({
        categoryName: 'Manga', entries: [],
        getPrefix: () => 'p-', getBreakdownMode: () => 'status', getDistributionMode: () => 'genre',
        axisMax: () => 10,
        StatsCalc: { calcPublicationYearCounts: () => ({}) },
        ChartUtils: new Proxy({}, { get: (_, name) => (name === 'createChart'
            ? (key, canvas, type, labels, datasets) => { charts[key] = plain({ labels, datasets }); }
            : () => []) })
    });
    const publication = charts['p-publicationChart'];
    assert.deepEqual(publication.labels, ['No Data']);
    assert.deepEqual(publication.datasets[0].data, [0]);
});

test('library panel binds realtime link updates once', () => {
    const listeners = [];
    const ctx = context({ EveLibrary: {} });
    loadFile(ctx, LIB + 'library-ui.panels.workflow.actions.js');
    const make = () => ctx.EveLibrary.UIModules.createPanelWorkflowActionHelpers({
        state: {}, forms: { getPrefix: () => 'p-' },
        addWindowListener: (type, handler) => listeners.push([type, handler])
    });
    make().bindRealtimeUpdates();
    make().bindRealtimeUpdates();
    assert.equal(ctx.__eveLibraryPanelRealtimeBound, true);
    assert.deepEqual(listeners.map(([type]) => type), ['eve:library-link-updated']);
});

test('entry form reads every provider rating field', () => {
    const fields = { 'lib-My_Books-title': { value: 'Dune' }, 'lib-My_Books-api-rating-kitsu': { value: '81' } };
    const ctx = context({
        document: { getElementById: id => fields[id] || null },
        EveLibrary: { UIShared: { parseUniqueCsvList: v => String(v || '').split(',').map(s => s.trim()).filter(Boolean) },
            RatingsEngineFoundation: { PROVIDERS: ['anilist', 'kitsu'] } }
    });
    loadFile(ctx, LIB + 'entry-manager.form.js');
    const form = ctx.EveLibrary.EntryManagerModules.createFormHelpers({ State: null, Ratings: null });
    const data = form.getFormData('My Books');
    assert.equal(data.title, 'Dune');
    assert.equal(data.apiRatingsProvided, true);
    assert.deepEqual({ ...data.apiRatings }, { anilist: null, kitsu: '81' });
});

test('backup imports recover from file read errors and allow retrying the same bookmark file', async () => {
    let pending, mode, applies = 0;
    const toasts = [];
    class Input {}
    const ctx = context({
        HTMLInputElement: Input,
        FileReader: class {
            readAsText() {
                if (mode === 'throw') throw new Error('Unreadable file');
                if (mode === 'error') { this.error = new Error('Unreadable file'); this.onerror?.(); }
                if (mode === 'abort') this.onabort?.();
                if (mode === 'invalid') pending = this.onload({target:{result:'invalid JSON'}});
                if (mode === 'valid') pending = this.onload({target:{result:'{"metadata":{"type":"bookmark"}}'}});
            }
        },
        showToast: (message, type) => toasts.push([message, type]),
        EveDataTransfer: {
            sharedReady:true, importReady:true, robustParseJson: JSON.parse,
            getDataStore: () => ({applyBookmarkState: () => { applies++; return true; }}),
            persistAndReloadAfterRestore: async () => ({ok:true})
        }
    });
    loadFile(ctx, 'js/modules/features/data-transfer/data-transfer.import-actions.js');
    const input = new Input();
    input.files = [{}];
    for (const name of ['importData', 'importWorkspaceBackup', 'importCardBackup', 'importFolderBackup', 'importBookmarkBackup']) {
        for (mode of ['error', 'throw', 'abort']) {
            input.value = 'selected.json';
            const before = toasts.length;
            assert.doesNotThrow(() => ctx[name](input), name + ': ' + mode);
            assert.equal(input.value, '', name + ': ' + mode);
            assert.equal(toasts.length, before + 1);
            assert.equal(toasts.at(-1)[1], mode === 'abort' ? 'info' : 'error');
            assert.equal(applies, 0);
        }
    }
    mode = 'invalid'; input.value = 'selected.json';
    ctx.importBookmarkBackup(input); await pending;
    assert.equal(input.value, '', 'invalid bookmark must reset the picker');
    assert.equal(applies, 0);
    mode = 'valid'; input.value = 'selected.json';
    ctx.importBookmarkBackup(input); await pending;
    assert.equal(applies, 1);
    assert.equal(input.value, '');
});

test('source metadata imports once with or without the optional derived-ratings engine', () => {
    const patches = [], toasts = [], fields = {};
    for (const [id,value] of Object.entries({editId:'link-1',newTitle:'Book',newUrl:'',
        libAuthor:'Primary',libAuthorAltNames:'Alias',libTitleAltNames:'Earlier Name',
        libArtist:'',libGenre:'',libTags:'',libLanguage:'',libSourceUrl:'',
        libImageUrl:'',libSummary:'Existing note',libRating:'',libStatus:''})) {
        fields[id] = {value};
    }
    fields.libStatus.options = [{value:''},{value:'Reading'}];
    const ctx = context({
        document:{getElementById:id=>fields[id]||null},
        showToast:(message,type)=>toasts.push([message,type]),
        EveLibrary:{ConnectionsAPI:{
            getLinkedEntry:()=>({entry:{title:'Book'}}),
            findConnectionByLinkId:id=>id==='link-1',
            updateLinkedEntry:(id,patch)=>patches.push([id,plain(patch)])
        }},
        EveLinkForm:{getLibraryFormToggle:()=>({checked:false}),setLibraryFieldsCollapsed(){},setLibraryFieldsVisibility(){}}
    });
    loadFile(ctx, LIB+'library-ui.shared.js');
    const base='js/modules/modals/logic/link-form.';
    for (const name of ['shared.data.js','library.ratings.js','library.metadata.js']) loadFile(ctx,base+name);
    const source={title:'Book',author:['Primary','New Author'],artist:'Illustrator',
        genres:['Fantasy'],tags:['Adventure'],synonyms:['Book','Other Title'],
        countryOfOrigin:'JP',providerUrl:'example.test/book',status:'Ongoing',
        description:'Existing note\nNew note\nNew note'};
    assert.equal(ctx.EveLinkForm.applySourceMetadataToLibraryFields(source),true);
    assert.equal(fields.libSummary.value,'Existing note\n\nNew note');
    assert.equal(fields.libAuthorAltNames.value,'Alias, New Author');
    assert.equal(fields.libLanguage.value,'Japanese');
    assert.equal(fields.libStatus.value,'Reading');
    assert.equal(fields.newUrl.value,'https://example.test/book');
    assert.equal(patches.length,1);
    assert.equal(patches[0][0],'link-1');
    assert.equal(patches[0][1].summary,'Existing note\n\nNew note');
    assert.equal(toasts.at(-1)[1],'success');
    assert.doesNotMatch(toasts.at(-1)[0],/API avg/);
    ctx.EveLibrary.Ratings={computeDerivedRatings:()=>({apiAverage10:0,apiWeighted10:0,activeValue:0})};
    assert.equal(ctx.EveLinkForm.applySourceMetadataToLibraryFields(source),true);
    assert.equal(fields.libSummary.value,'Existing note\n\nNew note');
    assert.ok(!Object.hasOwn(patches.at(-1)[1],'summary'));
    assert.match(toasts.at(-1)[0],/API avg 0/);
});

test('library folder paths cannot cross a stale sibling or an inconsistent linked workspace', () => {
    const nodes = [{id:'a',name:'A'},{id:'b',name:'B'},
        {id:'c',name:'C',parentId:'a'},{id:'d',name:'D',parentId:'b'}];
    const view = {root:'folder:a',chain:[{selection:'child:b'}],expanded:true};
    const links = [{id:'la',workspace:'main',category:'Manga',folderId:'a'},
        {id:'lb',workspace:'main',category:'Manga',folderId:'b'},
        {id:'lc',workspace:'main',category:'Manga',folderId:'c'},
        {id:'wrong-ws',workspace:'other',category:'Manga',folderId:'a'},
        {id:'wrong-cat',workspace:'main',category:'Books',folderId:'a'}];
    const State = {getCurrentWorkspaceId:()=> 'main',getCategoryFolderView:()=>view,getBookmarkFolderNodes:()=>nodes};
    const ctx = context({EveLibrary:{State,ConnectionsAPI:{getAll:()=>links.map(link=>({
        libraryEntryId:link.id,linkId:link.id,workspace:'main',categoryName:'Manga'}))}},eveState:{links}});
    loadFile(ctx, LIB+'search-filters.helpers.js');
    const search = ctx.EveLibrary.SearchModules.helpers;
    assert.equal(search.resolveFolderSelection('Manga').folderId,'a','Stale sibling selection must remain in its parent');
    assert.equal(search.matchesEntryFolderSelection({id:'la'},'Manga'),true);
    for(const id of ['lb','lc','wrong-ws','wrong-cat']) assert.equal(search.matchesEntryFolderSelection({id},'Manga'),false,id);
    view.chain=[{selection:'child:c'}];
    assert.equal(search.resolveFolderSelection('Manga').folderId,'c');
    assert.equal(search.matchesEntryFolderSelection({id:'lc'},'Manga'),true);
    view.chain=[{selection:'child:b'}];
    const createElement = tag => ({tag,children:[],classList:{toggle(){}},
        appendChild(child){this.children.push(child);}, addEventListener(){ }});
    const container=createElement('div'), selections=[];
    const doc={getElementById:()=>container,createElement};
    loadFile(ctx, LIB+'library-ui.panels.workflow.panel.js');
    const ui=ctx.EveLibrary.UIModules.createPanelWorkflowPanelHelpers({State,Search:search,
        forms:{getPrefix:()=> 'lib-'},getDocument:()=>doc});
    ui.renderFolderFilterBar('Manga');
    for(const wrapper of container.children.filter(node=>node.tag==='label')){
        const select=wrapper.children.find(child=>child.tag==='select');
        selections.push(select.children.find(option=>option.selected)?.value);
    }
    assert.deepEqual(selections,['folder:a','self'],'Visible path must agree with the actual folder filter');
});

test('batch library deletion removes only matching connections and saves each owner once', () => {
    const lib = { entries: [{id:'a'}, {id:'b'}, {id:'keep'}] };
    let libSaves = 0, connSaves = 0, renders = 0;
    const ctx = context({ EveLibrary: { ConnectionsCoreModules: {} } });
    loadFile(ctx, LC + 'lc-actions.promote.js');
    loadFile(ctx, LIB + 'entry-manager.crud.js');
    const conn = (id, workspace='work', categoryName='Books') => ({ libraryEntryId:id, workspace, categoryName });
    const core = { connections:[conn('a'),conn('b'),conn('keep'),conn('a','main'),conn('b','work','Films'),conn('absent')],
        normalizeCategoryName:String,normalizeWorkspaceId:String,loadConnections(){},saveConnections(){connSaves++;} };
    Object.assign(core, ctx.EveLibrary.ConnectionsCoreModules.createActionsPromote(core));
    ctx.EveLibrary.ConnectionsCore = core; loadFile(ctx, LIB + 'library-connections.core.js');
    const crud = ctx.EveLibrary.EntryManagerModules.createCrudHelpers({
        State:{getCategoryLibrary:()=>lib}, Storage:{saveLibrary(){libSaves++;}}
    },{getWorkspaceId:()=> 'work'});
    crud.batchDelete('Books',['a','b','b','absent'],()=>{renders++;});
    assert.deepEqual(plain(lib.entries),[{id:'keep'}]);
    assert.deepEqual(plain(core.connections),[conn('keep'),conn('a','main'),conn('b','work','Films'),conn('absent')]);
    assert.deepEqual([libSaves,connSaves,renders],[1,1,1]);
    assert.equal(crud.deleteEntry('Books','keep'),true);
    assert.deepEqual(plain(core.connections),[conn('a','main'),conn('b','work','Films'),conn('absent')]);
    assert.deepEqual([libSaves,connSaves],[2,2]);
});
