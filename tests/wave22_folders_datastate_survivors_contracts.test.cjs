'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { makeMiniEl } = require('./helpers/mini_dom_harness.cjs');

const ROOT = path.resolve(__dirname, '..');

function runFile(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

function manifestMatches(pattern) {
    const dir = path.join(ROOT, 'js/config/manifest/scripts.parts');
    const text = fs.readdirSync(dir).map((n) => fs.readFileSync(path.join(dir, n), 'utf8')).join('\n');
    return [...new Set(text.match(pattern) || [])].map((rel) => 'js/modules/' + rel);
}

test('bookmark-folders survivors: core ready, behavior scope keys, ghost recursion/sensors, integrity, drop guards, cross-scope cleanup', () => {
    let docChangeAdds = 0;
    const warnings = [];
    const ctx = vm.createContext({
        console: { warn: (m) => warnings.push(m), log() {}, error() {} },
        Date, Math, Object, Array, Set, Map, String, Number, JSON,
        setTimeout, clearTimeout,
        document: {
            getElementById: () => null,
            querySelectorAll: () => [],
            addEventListener: (t) => { if (t === 'change') docChangeAdds += 1; },
            createElement: (tag) => makeMiniEl(tag),
        },
    });
    ctx.window = ctx;
    ctx.eveState = {
        config: {
            activeWorkspace: 'main',
            workspaces: [{ id: 'main' }, { id: 'work' }],
            hideStats: ['Books'],
            hideStatsScoped: [],
        },
        bookmarkFolders: {
            'main::Manga': { nodes: [{ id: 'f1', name: 'A', parentId: null, order: 0 }], settings: { clickBehaviorMode: 'inherit' } },
            'work::Books': { nodes: [{ id: 'f2', name: 'Orphan', parentId: 'missing-parent', order: 0 }], settings: { clickBehaviorMode: 'inherit' } },
        },
        links: [
            { id: 'l1', workspace: 'main', category: 'Manga', folderId: 'f1', title: 'Alpha Old', url: 'https://alpha.test/1', createdAt: '2020-01-01T00:00:00Z' },
            { id: 'l1b', workspace: 'main', category: 'Manga', folderId: 'f1', title: 'Beta Old', url: 'https://beta.test/2', createdAt: '2020-02-01T00:00:00Z' },
            { id: 'l1c', workspace: 'main', category: 'Manga', folderId: 'f1', title: 'Gamma', url: 'https://gamma.test/3', createdAt: '2020-03-01T00:00:00Z' },
            { id: 'l2', workspace: 'main', category: 'Manga', folderId: 'other', title: 'Other', url: 'https://other.test/4' },
        ],
    };
    manifestMatches(/features\/bookmark-folders\/[^?'"]*/g).forEach((rel) => runFile(ctx, rel));

    const bf = ctx.EveBookmarkFolders;
    // 1. bookmark-folders.core.js:3 -> ready flag
    assert.equal(bf.ready, true);

    // 2. bookmark-folders.management.drop.js:11 -> second load does not double-bind change listener
    assert.equal(ctx.__eveBookmarkFolderEditorBinding, true);
    const beforeAdds = docChangeAdds;
    runFile(ctx, 'js/modules/features/bookmark-folders/bookmark-folders.management.drop.js');
    assert.equal(docChangeAdds, beforeAdds);

    // 3. bookmark-folders.behavior.js:113 -> task scope migration includes work::Books from bookmarkFolders
    assert.equal(bf.isCardTaskEnabled('work', 'Books'), false);
    assert.ok(ctx.eveState.config.hideStatsScoped.includes('work::Books'));

    // 4. bookmark-folders.ghost-recursion.helpers.js:23 -> filterDerivedBuckets skips empty-key buckets
    const filtered = bf._ghostRecursionHelpers.filterDerivedBuckets(
        { buildBuckets: () => [{ key: '  ', links: [ctx.eveState.links[0]] }, { key: 'ok', links: [ctx.eveState.links[0]] }] },
        ctx.eveState.links, [], 10,
    );
    assert.deepEqual(filtered.map((b) => b.key), ['ok']);

    // 5-7. ghost-sensors.js:98, ghost-recursion.definitions.js:130, ghost-recursion.js:187 -> full buildGhostSensorState + populateGhostHierarchy
    const realNodes = [{ id: 'f1', name: 'A', parentId: null, order: 0 }];
    const realNodeMap = new Map([['f1', realNodes[0]]]);
    const realChildrenMap = new Map([['f1', []]]);
    const sensorState = bf._ghostSensors.buildGhostSensorState({
        workspaceId: 'main',
        categoryName: 'Manga',
        scopedCardKey: 'main::Manga',
        cardLinks: ctx.eveState.links,
        scopedNodes: realNodes,
        activeRealFolderId: 'f1',
        realNodeMap,
        realChildrenMap,
    });
    sensorState.isGhostEnabled = (k) => k === 'missing_covers' || k === 'missing_icons' || k === 'untagged';
    sensorState.derivedGhostNodeBudget = { count: 0, max: 4 };
    // Only f1 links are inside folder f1 scope (l2 in 'other' is excluded)
    assert.deepEqual(sensorState.activeLinks.map((l) => l.id), ['l1', 'l1b', 'l1c']);
    bf._ghostRecursion.populateGhostHierarchy(sensorState);
    assert.equal(sensorState.derivedGhostNodeBudget.count, 4);
    assert.equal(sensorState.activeSubGhosts.some((g) => g.isGhostDerivedValue && String(g.id || '').includes('untagged__')), false);

    // Explicitly verify insights definitions return 'ancients' bucket for 2020 links
    const defs = bf._ghostRecursionDefinitions.create({
        nowMs: Date.now(),
        ancientsMs: 365 * 86400000,
        getNormalizedDuplicateUrl: () => '',
        getDerivedRatingValue: () => NaN,
        getCachedEntry: () => null,
        buildNodeMap: () => new Map(),
        normalizeFolderId: (x) => x,
        scopedNodes: [],
    });
    const insightsDef = defs.recursiveGhostGroupDefinitions.find((d) => d.key === 'insights');
    const insightsBuckets = insightsDef.buildBuckets(ctx.eveState.links);
    assert.ok(insightsBuckets.some((b) => b.key === 'ancients' && b.links.length === 3));

    // 8. bookmark-folders.integrity.js:233 -> repairFolderIntegrity increments rootedFolders for orphan parentId
    const rep = bf.repairFolderIntegrity({ workspaceId: 'work', categoryName: 'Books', persist: false });
    assert.equal(rep.rootedFolders, 1);

    // 9. bookmark-folders.management.drop.actions.js:304 -> empty rawData bails before parseDragPayload
    const getDataTypes = [];
    ctx.moveBookmarksToFolderDrop({
        preventDefault() {},
        stopPropagation() {},
        dataTransfer: { getData: (t) => { getDataTypes.push(t); return ''; } },
        currentTarget: makeMiniEl('div'),
    }, 'Manga', 'f1', 'main');
    assert.deepEqual(getDataTypes, ['text/plain', 'application/json']);

    // 10. bookmark-folders.management.mutations.cross-scope.js:89 -> transferring last folder deletes emptied inherit scope key
    bf.transferFolderToCategory('f1', 'main', 'Manga', 'work', 'Books', null, { persist: false });
    assert.equal(Object.prototype.hasOwnProperty.call(ctx.eveState.bookmarkFolders, 'main::Manga'), false);
});

test('data-state survivors: scoped folder guard, helpers [], variants saveConfig, shared deleteKnowledgeBucket, clone alias/skip, base guard, captures knowledge, filters key, detached intent', () => {
    const warnings = [];
    const getItemKeys = [];
    const lsMap = new Map([
        ['unrelated_key', 'ignored'],
        ['manga_wikiDataStore', '{"entries":[]}'],
        ['anime_wikiDataStore', '{"entries":[]}'],
        ['api_manga_apiSearchCachePool', '{"queries":{}}'],
    ]);
    const localStorage = {
        get length() { return lsMap.size; },
        key: (i) => [...lsMap.keys()][i] ?? null,
        getItem: (k) => { getItemKeys.push(k); return lsMap.has(k) ? lsMap.get(k) : null; },
        setItem: (k, v) => lsMap.set(k, String(v)),
        removeItem: (k) => lsMap.delete(k),
    };
    let savedConfigCalls = 0;
    const ctx = vm.createContext({
        console: { warn: (m) => warnings.push(m), log() {}, error() {} },
        Date, Math, Object, Array, Set, Map, String, Number, JSON, Error,
        localStorage,
        saveConfig: () => { savedConfigCalls += 1; },
        document: { getElementById: () => null },
        eveState: {
            config: { activeWorkspace: 'main', workspaces: [{ id: 'main', name: 'Main' }] },
            links: [{ id: 'l1', workspace: 'main', category: 'Manga', folderId: 'f1', url: 'https://x.test' }],
            bookmarkFolders: { 'main::Manga': { nodes: [{ id: 'f1', name: 'Root', parentId: null, order: 0 }], settings: {} } },
            quickPins: [],
        },
    });
    ctx.window = ctx;
    manifestMatches(/features\/data-state\/[^?'"]*/g).forEach((rel) => runFile(ctx, rel));

    const ds = ctx.EveDataStore;

    // 1. data-state.apply.scoped.folder.js:42 -> returns false when folderId missing even with valid incomingTree
    assert.equal(ds.Store.applyFolderState({
        metadata: { workspaceId: 'main', categoryName: 'Manga', folderId: '' },
        bookmarks: { links: [], folders: { 'main::Manga': { nodes: [{ id: 'f1', name: 'Root', parentId: null, order: 0 }], settings: {} } }, quickPins: [] },
    }), false);

    // 2. data-state.apply.scoped.helpers.js:136 -> getFolderNodes returns [] on invalid tree
    assert.deepEqual([...ds.getFolderNodes(null)], []);

    // 3. data-state.apply.scoped.variants.js:245 -> applyCardState invokes saveConfig() exact count
    savedConfigCalls = 0;
    ds.Store.applyCardState({
        schemaVersion: 1,
        metadata: { scopeType: 'card', workspaceId: 'main', categoryName: 'Manga' },
        bookmarks: { links: [], bookmarkFolders: {}, quickPins: [] },
    });
    assert.equal(savedConfigCalls, 2);

    // 4. data-state.apply.shared.js:89 -> applyKnowledgeState scoped context calls deleteKnowledgeBucket -> removes localStorage keys
    ds.applyKnowledgeState({ scopedStorage: {} }, ['manga']);
    assert.equal(lsMap.has('manga_wikiDataStore'), false);
    assert.equal(lsMap.has('api_manga_apiSearchCachePool'), false);
    assert.equal(lsMap.has('unrelated_key'), true);

    // 5. data-state.capture.clone.js:166 & :272 -> skips non-knowledge keys BEFORE getItem AND rejects ambiguous alias with unverified-knowledge-progress
    lsMap.set('manga_wikiDataStore', '{"a":1}');
    getItemKeys.length = 0;
    const cloneHelpers = ds.CaptureModules.createCaptureCloneHelpers();
    const cloned = cloneHelpers.cloneKnowledgeState();
    assert.equal(Object.prototype.hasOwnProperty.call(cloned.scopedStorage, 'unrelated_key'), false);
    assert.equal(getItemKeys.includes('unrelated_key'), false);
    const badPlan = cloneHelpers.inspectReviewedKnowledgeProgress({
        before: [['manga_apiSearchCachePool', '{}'], ['api_manga_apiSearchCachePool', '{}']],
        after: [],
    });
    assert.equal(badPlan.ok, false);
    assert.equal(badPlan.reason, 'unverified-knowledge-progress');

    // 6. data-state.capture.scoped.base.js:25 -> warns when filter/structure modules missing
    const bare = vm.createContext({ console: { warn: (m) => warnings.push(m), log() {} }, EveDataStore: { CaptureModules: {} } });
    bare.window = bare;
    runFile(bare, 'js/modules/features/data-state/data-state.capture.scoped.base.js');
    const bareHelpers = bare.EveDataStore.CaptureModules.createCaptureScopedBaseHelpers({});
    assert.deepEqual({ ...bareHelpers }, {});
    assert.ok(warnings.some((w) => /base helper facade not initialized/i.test(w)));

    // 7. data-state.capture.scoped.filters.js:61 -> buildScopedCategoryKey returns ws::cat
    const filterH = ds.CaptureModules.createCaptureScopedFilterHelpers({
        getLinks: () => [], cloneConnections: () => [], getLibraryStateModule: () => null,
    });
    assert.equal(filterH.buildScopedCategoryKey('main', 'Manga'), 'main::Manga');

    // 8. data-state.capture.scoped.captures.js:339 -> captureFolder filters knowledge bucket to ONLY normalizedCategory
    ctx.eveState.links = [{ id: 'l1', workspace: 'main', category: 'Manga', folderId: 'f1', url: 'https://x.test' }];
    ctx.eveState.bookmarkFolders = { 'main::Manga': { nodes: [{ id: 'f1', name: 'Root', parentId: null, order: 0 }], settings: {} } };
    const folderSnap = ds.Store.captureFolder('main', 'Manga', 'f1');
    assert.ok(folderSnap?.knowledge?.scopedStorage?.manga);
    assert.equal(Object.prototype.hasOwnProperty.call(folderSnap.knowledge.scopedStorage, 'anime'), false);

    // 9. data-state.detached-card-intent.js:34 -> rejects links with mismatched categoryName !== category on otherwise valid card intent
    const validAfter = {
        bookmarks: { config: { workspaces: [{ id: 'main', subTabs: [] }] }, links: [{ id: 'l2', workspace: 'main', category: 'Manga' }] },
        library: { categories: { 'main::Manga': { entries: [{ id: 'e2' }] } }, connections: [{ id: 'c2', workspace: 'main', categoryName: 'Manga', linkId: 'l2', libraryEntryId: 'e2' }] },
    };
    const mismatchBefore = {
        bookmarks: { config: { workspaces: [{ id: 'main', subTabs: [] }] }, links: [{ id: 'l1', workspace: 'main', category: 'Manga', categoryName: 'Other' }] },
        library: { categories: { 'main::Manga': { entries: [{ id: 'e1' }] } }, connections: [{ id: 'c1', workspace: 'main', categoryName: 'Manga', linkId: 'l1', libraryEntryId: 'e1' }] },
    };
    const badIntent = ds._detachedCardIntent.verifyCardIntent(
        { workspaceId: 'main', categoryName: 'Manga' },
        mismatchBefore,
        validAfter,
        ['eveLibraryConnections', 'eveLibraryData', 'eveV22Data'],
        JSON.stringify,
    );
    assert.equal(badIntent, false);
});
