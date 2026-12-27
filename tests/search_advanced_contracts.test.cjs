const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const SA_DIR = 'js/modules/features/search-advanced';

function loadInto(ctx, relPath) {
    const abs = path.join(ROOT, relPath);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

function searchPage(files, globals = {}) {
    const page = vm.createContext({ console, URL, ...globals });
    page.window = page;
    for (const file of files) loadInto(page, SA_DIR + '/sa-' + file + '.js');
    return page;
}

function makeSearchContext(overrides = {}) {
    const folderTrees = overrides.folderTrees || {};
    let integrityCalls = 0;
    const windowObj = Object.assign({
        EveOS: {
            SearchAdvanced: {
                IndexShared: {
                    text: (v, d = '') => (v == null || String(v).trim() === '' ? d : String(v).trim()),
                    toArray: (v) => (Array.isArray(v) ? v : []),
                    readBookmarkFolders: () => folderTrees,
                    getScopedKey: (ws, cat) => `${ws}::${cat}`,
                    computeFreshness: (ts) => ({ state: ts && ts < 100 ? 'stale' : 'fresh' }),
                    readLinks: () => overrides.links || [],
                    readConfig: () => overrides.config || {},
                },
                IndexRuntimeIntegrity: {
                    computeVisibility: (rec) => ({ state: rec.vis || 'visible' }),
                    computeHealth: (rec) => ({ state: rec.health || 'healthy' }),
                },
            },
        },
        EveBookmarkFolders: {
            collectFolderIntegrity: ({ workspaceId, categoryName }) => {
                integrityCalls += 1;
                return (overrides.reports || {})[`${workspaceId}::${categoryName}`] || null;
            },
        },
    }, overrides.window || {});
    const ctx = vm.createContext({
        window: windowObj,
        setTimeout,
        clearTimeout,
        Worker: overrides.Worker,
        console,
    });
    ctx._getIntegrityCalls = () => integrityCalls;
    return ctx;
}

test('sa-index.records.folder-diagnostics detects missing folders, cycles, and caches integrity reports', () => {
    const ctx = makeSearchContext({
        folderTrees: {
            'main::Manga': { nodes: [{ id: 'f_ok' }, { id: 'f_cyc' }] },
            'main::RawArr': [{ id: 'f_arr' }],
        },
        reports: {
            'main::Manga': {
                folders: [
                    { folderId: 'f_cyc', issueTypes: ['folder_parent_cycle'], reasons: ['Cycle A'] },
                    { folderId: 'f_cyc', issueTypes: ['folder_parent_cycle', 'unreachable_folder'], reasons: ['Cycle A', 'Orphan'] },
                ],
            },
        },
    });
    loadInto(ctx, `${SA_DIR}/sa-index.records.folder-diagnostics.js`);
    const api = ctx.window.EveOS.SearchAdvanced.IndexRecordFolderDiagnostics;

    assert.equal(api.hasFolderNode('main', 'Manga', ''), true);
    assert.equal(api.hasFolderNode('main', 'Manga', 'f_ok'), true);
    assert.equal(api.hasFolderNode('main', 'RawArr', 'f_arr'), true);
    assert.equal(api.hasFolderNode('main', 'Manga', 'f_nope'), false);

    const cache = new Map();
    const emptyDiag = api.getBookmarkFolderDiagnostic(cache, 'main', 'Manga', '');
    assert.equal(emptyDiag.missingFolder, false);
    assert.equal(emptyDiag.missingParent, false);

    const cycDiag = api.getBookmarkFolderDiagnostic(cache, 'main', 'Manga', 'f_cyc');
    assert.equal(cycDiag.missingFolder, false);
    assert.equal(cycDiag.folderParentBroken, true);
    assert.equal(cycDiag.folderUnreachable, true);
    assert.equal(cycDiag.missingParent, true);
    assert.deepEqual([...cycDiag.folderIssueReasons], ['Cycle A', 'Orphan']);

    const missDiag = api.getBookmarkFolderDiagnostic(cache, 'main', 'Manga', 'f_missing');
    assert.equal(missDiag.missingFolder, true);
    assert.equal(missDiag.missingParent, true);
    assert.equal(ctx._getIntegrityCalls(), 1);
});

test('sa-index.runtime.summary aggregates totals, workspaces, cards, groups, and caches snapshots', () => {
    const ctx = makeSearchContext();
    loadInto(ctx, `${SA_DIR}/sa-index.runtime.summary.js`);
    const api = ctx.window.EveOS.SearchAdvanced.IndexRuntimeSummary;

    const empty = api.buildStructureSummary(null);
    assert.equal(empty.totals.recordCount, 0);

    const snapshot = {
        builtAt: 500,
        records: [
            { type: 'card', workspaceId: 'main', categoryName: 'Anime', groupId: 'g1', groupName: 'Media', updatedAt: 200 },
            { type: 'folder', workspaceId: 'main', categoryName: 'Anime', groupId: 'g1', vis: 'hidden', health: 'warning', updatedAt: 50 },
            { type: 'smartView', workspaceId: 'main', categoryName: 'Anime', provenance: { sourceOnly: true }, updatedAt: 200 },
            { type: 'bookmark', workspaceId: 'main', categoryName: 'Anime', groupId: 'g1', provenance: { done: true, orphaned: true, missingFolder: true }, updatedAt: 200 },
            { type: 'library', workspaceId: 'alt', categoryName: 'Books', groupId: 'g1', health: 'broken', updatedAt: 200 },
            { type: 'knowledge', workspaceId: 'alt', updatedAt: 200 },
            { type: 'cached', workspaceId: 'alt', updatedAt: 200 },
        ],
    };
    const s1 = api.buildStructureSummary(snapshot);
    assert.equal(s1.builtAt, 500);
    assert.equal(s1.totals.recordCount, 7);
    assert.equal(s1.totals.cardCount, 1);
    assert.equal(s1.totals.folderCount, 2);
    assert.equal(s1.totals.realFolderCount, 1);
    assert.equal(s1.totals.smartViewCount, 1);
    assert.equal(s1.totals.bookmarkCount, 1);
    assert.equal(s1.totals.doneBookmarkCount, 1);
    assert.equal(s1.totals.libraryCount, 1);
    assert.equal(s1.totals.knowledgeCount, 1);
    assert.equal(s1.totals.cachedCount, 1);
    assert.equal(s1.totals.hiddenCount, 1);
    assert.equal(s1.totals.brokenCount, 1);
    assert.equal(s1.totals.warningCount, 1);
    assert.equal(s1.totals.staleCount, 1);
    assert.equal(s1.totals.orphanedCount, 1);
    assert.equal(s1.totals.missingParentCount, 1);
    assert.equal(s1.totals.sourceOnlyCount, 1);
    assert.equal(s1.totals.localIssueCount, 2);
    assert.equal(s1.groups.g1.workspaceCount, 2);
    assert.equal(s1.cards['main::Anime'].recordCount, 4);
    assert.strictEqual(api.buildStructureSummary(snapshot), s1);
});

test('sa-index.records.chunking chunks builds, falls back on worker errors, and exposes NebulaJsonPatch facade', async () => {
    const links = Array.from({ length: 260 }, (_, i) => ({ id: `L${i}` }));
    const ctx = makeSearchContext({ links, config: { nexusIndexBuildChunkSize: 100 } });
    loadInto(ctx, `${SA_DIR}/sa-index.records.chunking.js`);
    const chunker = ctx.window.EveOS.SearchAdvanced.IndexRecordChunking.create({
        local: {
            buildCategoryMap: (ls) => new Map([['main::A', ls]]),
            buildCardRecords: () => [{ type: 'card' }],
            buildFolderRecords: () => [{ type: 'folder' }],
            buildSmartViewRecords: () => [{ type: 'smartView' }],
            buildBookmarkRecords: (ls) => ls.map((l) => ({ type: 'bookmark', id: l.id })),
            buildLibraryRecords: () => [{ type: 'library' }],
        },
    });
    assert.equal(chunker.getLocalRecordChunkSize(), 100);
    const bundle = await chunker.buildLocalRecordBundleChunked();
    assert.equal(bundle.links.length, 260);
    assert.equal(bundle.records.length, 264);

    // Worker failure falls back cleanly to main thread.
    const bigLinks = Array.from({ length: 1050 }, (_, i) => ({ id: `W${i}` }));
    class FailingWorker {
        postMessage(msg) {
            queueMicrotask(() => this.onmessage && this.onmessage({
                data: { requestId: msg.requestId, type: 'bookmarkRecordsError', message: 'boom' },
            }));
        }
        terminate() {}
    }
    const wCtx = makeSearchContext({
        links: bigLinks,
        config: { nexusIndexBuildChunkSize: 600 },
        window: { Worker: FailingWorker },
        Worker: FailingWorker,
    });
    wCtx.window.EveOS.SearchAdvanced.IndexRecordWorkerContext = { buildBookmarkWorkerContext: () => ({ v: 1 }) };
    loadInto(wCtx, `${SA_DIR}/sa-index.records.chunking.js`);
    const wChunker = wCtx.window.EveOS.SearchAdvanced.IndexRecordChunking.create({
        local: {
            buildBookmarkRecords: (ls) => ls.map((l) => ({ id: l.id })),
            buildBookmarkRecordPayloads: (ls) => ls,
        },
    });
    const out = await wChunker.buildBookmarkRecordsChunked(bigLinks);
    assert.equal(out.length, 1050);
    assert.equal(wCtx.window.EveOS.SearchAdvanced._lastIndexWorkerStats.failed, true);

    // NebulaJsonPatch facade publishes to all 3 namespaces.
    const fn = () => 'ok';
    ctx.window.EveOS.SearchAdvanced._NebulaJsonPatchShared = { SUPPORTED_OPS: ['replace', 'add'] };
    ctx.window.EveOS.SearchAdvanced._NebulaJsonPatchParts = { buildPatch: fn, applyPatch: fn };
    loadInto(ctx, `${SA_DIR}/sa-nebula-json-patch.js`);
    assert.deepEqual([...ctx.window.NebulaJsonPatch.supportedOps], ['replace', 'add']);
    assert.strictEqual(ctx.window.EveOS.NebulaJsonPatch, ctx.window.NebulaJsonPatch);
    assert.strictEqual(ctx.window.EveOS.SearchAdvanced.NebulaJsonPatch, ctx.window.NebulaJsonPatch);
});

test('derived search opens the owning card and keeps only selected bookmarks in the graph', () => {
    const page = searchPage(['index.shared', 'index.runtime.integrity', 'index.graph', 'index.exact-scope']);
    const ns = page.EveOS.SearchAdvanced;
    const shared = ns.IndexShared;
    const runtimeIntegrity = ns.IndexRuntimeIntegrity;
    const bookmark = (linkId, workspaceId) => ({
        id: 'bookmark::' + linkId, type: 'bookmark', workspaceId, categoryName: 'Books',
        path: { linkId, folderId: 'shelf' }
    });
    shared.state.snapshot = { builtAt: 1, records: [
        bookmark('a', 'main'), bookmark('b', 'main'), bookmark('c', 'other')
    ] };
    shared.state.dirty = false;
    ns.Index = {
        ...ns.IndexGraphProjection.create({ shared, runtimeIntegrity }),
        ...ns.IndexExactScopeRuntime.create({ shared, runtimeIntegrity, hasReadableLinkSnapshot: () => true })
    };
    loadInto(page, SA_DIR + '/sa-index.bridge.js');
    const card = { workspaceId: 'main', categoryName: 'Books' };
    const index = page.EveOS.DatapackIndex;
    assert.deepEqual([...index.getExactBookmarkLinkIds({ ...card, folderId: 'shelf' })], ['a', 'b']);
    assert.deepEqual([...index.getExactBookmarkLinkIds({ ...card, folderId: 'missing' })], []);
    const scope = { ...card, scope: 'derived', linkIds: ['a', 'c'] };
    const graph = page.EveOS.DatapackGraph.getProjection(scope);
    assert.deepEqual([...graph.preferredRootIds], ['card::main::Books']);
    assert.deepEqual([...graph.nodes].filter(n => n.kind === 'bookmark').map(n => n.id), ['bookmark::a']);
});

test('search matches shared workspaces case insensitively and explains broken results', () => {
    const page = searchPage(['index.shared', 'index.runtime.integrity']);
    const api = page.EveOS.SearchAdvanced.IndexRuntimeIntegrity;
    const item = { type: 'bookmark', workspaceIds: ['main', 'Reading'], categoryName: 'Books',
        baseHealth: { state: 'broken', reasons: ['Missing parent folder'] } };
    assert.equal(api.matchesScope(item, { workspaceIds: ['READING'] }), true);
    assert.equal(api.matchesScope(item, { workspaceIds: ['archive'] }), false);
    assert.equal(api.matchesScope(item, { workspaceId: 'Main', categoryName: 'Movies' }), false);
    const report = api.diagnoseRecord(item);
    assert.equal(report.severity, 'error');
    assert.equal(report.health.state, 'broken');
    assert.ok(report.reasons.includes('Missing parent folder'));
});

test('the worker snapshot includes nested tabs and stays isolated from later edits', () => {
    const config = { activeWorkspace: 'main', workspaces: [
        { id: 'main', subTabs: [{ id: 'one', subTabs: [{ id: 'two' }] }] }
    ] };
    const page = searchPage(['index.shared', 'index.records.worker-context'], { eveState: { config } });
    const snapshot = page.EveOS.SearchAdvanced.IndexRecordWorkerContext.buildBookmarkWorkerContext();
    config.workspaces[0].subTabs.length = 0;
    assert.deepEqual([...snapshot.knownWorkspaceIds].sort(), ['main', 'one', 'two']);
    assert.equal(snapshot.workspaces[0].subTabs[0].subTabs[0].id, 'two');
});

test('moving a bookmark invalidates both cards and deduplicates repeated scopes', () => {
    const ns = searchPage(['index.shared', 'index.invalidation']).EveOS.SearchAdvanced;
    const api = ns.IndexInvalidationRuntime.create({ shared: ns.IndexShared });
    const sourceScope = { workspaceId: 'main', categoryName: 'Books' };
    const targetScope = { workspaceId: 'main', categoryName: 'Archive' };
    const { dataDelta } = api.normalizeMutationMeta({ linkId: 'a', sourceScope, targetScope,
        affectedScopes: [sourceScope, sourceScope] });
    assert.deepEqual([...dataDelta.categoryNames].sort(), ['Archive', 'Books']);
    assert.deepEqual([...dataDelta.workspaceIds], ['main']);
    assert.deepEqual([...dataDelta.updatedLinkIds], ['a']);
    assert.equal(dataDelta.affectedScopes.length, 2);
});

test('knowledge records retain nonblank aliases as searchable terms', async () => {
    const page = searchPage(['index.shared']);
    const ns = page.EveOS.SearchAdvanced;
    ns.IndexRecordBuildersLocal = {};
    page.EveOS.API = { SearchInternals: {
        buildSourceCacheGroups: async () => [{ title: 'Field Guide', aliases: [' Atlas ', '', 'Handbook'] }]
    } };
    loadInto(page, SA_DIR + '/sa-index.records.sources.js');
    const categories = new Map([['main::Books', { categoryName: 'Books', workspaceIds: ['main'] }]]);
    const [record] = await ns.IndexRecordBuildersSources.buildKnowledgeRecords(categories);
    assert.deepEqual([...record.provenance.aliases], ['Atlas', 'Handbook']);
    assert.match(record.searchableText, /atlas handbook/i);
});

test('bookmark patches distinguish an omitted identifiers field from an explicit clear', () => {
    const page = searchPage(['nebula-json-patch.shared', 'nebula-json-patch.validate', 'nebula-json-patch']);
    page.NebulaJsonLink = {
        resolveLink() {},
        validateLink: () => ({ valid: true, resolution: { parsed: { type: 'bookmark', bookmarkId: 'a' } } })
    };
    const validate = changes => page.NebulaJsonPatch.validatePatch({
        op: 'set-bookmark-identifiers', target: 'bookmark-a', changes
    });
    const missing = validate({});
    assert.equal(missing.ok, false);
    assert.deepEqual([...missing.errors], ['missing_bookmark_identifiers']);
    assert.equal(validate({ identifiers: [] }).ok, true);
});

test('datapack view preserves nested paths, escaped folder names and linked library dates', () => {
    const edited = '2025-01-14T18:00:00Z';
    const nodes = [{ id: 'p', name: 'Parent' }, { id: 'f', parentId: 'p', name: 'A & B' }];
    const links = [{ id: 'a', workspace: 'main', category: 'Books', folderId: 'f', title: 'Atlas' }];
    let overlay;
    const page = searchPage(['nebula-json-link.shared', 'nebula-json-patch.shared', 'datapack-view.shared',
        'datapack-view.gateway', 'datapack-view.micro', 'datapack-view.macro-actions', 'datapack-view.runtime'], {
        eveState: { links, bookmarkFolders: { 'main::Books': { nodes } } },
        EveWorkspaceHelpers: { getPath: () => [{ name: ' Home ' }, { id: 'main' }] },
        EveLibrary: { ConnectionsAPI: { getLinkedEntry: () => ({ entry: { id: 'e1', lastEdited: edited } }) } },
        document: { addEventListener() {}, querySelectorAll: () => [], createElement: () => ({}),
            body: { appendChild(node) { overlay = node; } } }
    });
    const ns = page.EveOS.SearchAdvanced;
    assert.equal(ns._NebulaJsonLinkShared.getFolderPathLabel('main', 'Books', 'f'), 'Parent / A & B');
    const view = ns.DatapackView;
    const gateway = view.buildGatewayState({ workspaceId: 'main', categoryName: 'Books' });
    assert.equal(gateway.cards.length, 1);
    assert.equal(gateway.cards[0].workspaceLabel, 'Home > main');
    const card = view.openCardInternals('main', 'Books');
    assert.match(overlay.innerHTML, /<strong>A &amp; B<\/strong>/);
    assert.equal(card.folders.find(folder => folder.id === 'f').bookmarks, 1);
    assert.equal(card.bookmarks[0].library.lastEdited, new Date(edited).toLocaleString(undefined, {
        year: 'numeric', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit'
    }));
});

test('previewing a card edit shows the proposed rename without applying a transaction', () => {
    let click;
    const link = { id: 'a', title: 'Old', workspace: 'main', category: 'Books' };
    const page = searchPage(['nebula-json-patch.shared', 'nebula-json-patch.validate', 'nebula-json-patch',
        'datapack-view.shared', 'datapack-view.micro', 'datapack-view.macro-actions', 'datapack-view.runtime'], {
        eveState: { links: [link] },
        document: { addEventListener(name, fn) { if (name === 'click') click = fn; } }
    });
    const patch = page.NebulaJsonPatch;
    patch.applyTransaction = () => assert.fail('preview must never commit changes');
    patch.previewTransaction = transaction => {
        assert.equal(transaction.patches.length, 1);
        const [change] = transaction.patches;
        assert.equal(change.op, 'rename-bookmark');
        assert.equal(change.target, 'bookmark-a');
        return { ok: true, previews: [{ op: change.op, before: link.title, after: change.changes.title }] };
    };
    const diff = { hidden: true };
    const row = {
        getAttribute: name => name === 'data-link-id' ? 'a' : 'bookmark-a',
        querySelector: selector => selector === '[data-nx-dv-field="bookmarkTitle"]' ? { value: '<New>' } : null
    };
    const panel = { querySelectorAll: () => [row], querySelector: () => diff };
    const overlay = { querySelector: () => panel };
    const action = { getAttribute: () => 'preview-micro',
        closest: selector => selector === '.nx-dv-micro-overlay' ? overlay : null };
    click({ target: { closest: () => action }, preventDefault() {} });
    assert.equal(diff.hidden, false);
    assert.match(diff.innerHTML, /Old.*&lt;New&gt;/);
    assert.equal(link.title, 'Old');
});

test('search form opens the datapack view and expands Gemini into the full workspace', () => {
    const actions = [];
    const buttons = { nxDatapackViewBtn: {}, nxGeminiLinkBtn: new EventTarget() };
    const full = { classList: { contains: () => false }, click: () => actions.push('full') };
    const root = { querySelector: () => full, scrollIntoView() {}, focus: () => actions.push('focus') };
    const page = searchPage(['ui.form', 'ui.results', 'ui.helpers'], {
        document: { body: { insertAdjacentHTML() {} }, getElementById: id => id === 'gemini-ui-root' ? root : null },
        SearchMonitorBoot: { expand: () => actions.push('expand') },
        setTimeout: fn => fn()
    });
    const ns = page.EveOS.SearchAdvanced;
    ns.DatapackView = { openGateway: () => actions.push('gateway') };
    ns.Modules.createUiFormFields = () => ({ byId: id => buttons[id] });
    ns.Modules.createUiHelpers({}).createModalIfNeeded();
    buttons.nxDatapackViewBtn.onclick();
    assert.deepEqual(actions, ['gateway']);
    buttons.nxGeminiLinkBtn.dispatchEvent(new Event('click'));
    assert.deepEqual(actions, ['gateway', 'expand', 'full', 'focus']);
});

test('search-advanced compact matcher folds accents, URL escapes and separators, and collects coverage tokens', () => {
    const ctx = vm.createContext({ WeakMap, Set, Array, String, RegExp, decodeURIComponent });
    ctx.window = ctx;
    const abs = path.join(ROOT, SA_DIR, 'sa-index.search.compact.js');
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
    const c = ctx.EveOS.SearchAdvanced.IndexSearchCompact;
    assert.equal(c.matchesRecord({ title: 'Spider-Man: Homecoming' }, 'spiderman'), true);
    assert.equal(c.matchesRecord({ title: 'Pokémon Adventures' }, 'pokemon'), true);
    assert.equal(c.matchesRecord({ url: 'https://example.com/One%20Piece' }, 'onepiece'), true);
    assert.equal(c.matchesRecord({ path: { pathLabel: 'Manga / Shonen' } }, 'manga shonen'), true);
    assert.equal(c.matchesRecord({ title: 'Spider-Man' }, 'sp'), false, 'needles under 3 characters never match');
    assert.equal(c.matchesRecord({ title: 'Batman' }, 'spiderman'), false);
    assert.equal(c.matchesRecord(null, 'anything'), false);
    assert.deepEqual([...c.getCoverageTokens({ title: 'One Piece', searchableText: 'Piece of cake' })], ['one', 'piece', 'of', 'cake']);
    assert.deepEqual([...c.prepare('One  Piece!').tokens], ['one', 'piece']);
});
