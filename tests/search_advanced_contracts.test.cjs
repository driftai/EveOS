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
