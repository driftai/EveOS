'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const DS = 'js/modules/features/data-state';

function loadScopedCapture(stateFixture, extra = {}) {
    const warnings = [];
    const audioflixCalls = [];
    const sandbox = {
        window: {},
        console: { log() {}, warn: (m) => warnings.push(String(m)), error() {} },
        Map, Set, Array, Object, Number, String, JSON
    };
    sandbox.window = sandbox;
    if (extra.audioflix !== false) {
        sandbox.EveAudioflixLinks = {
            captureScopedBackup(req, opts) {
                audioflixCalls.push({ req, opts });
                return { captured: req.scopeType, workspaceId: req.workspaceId };
            }
        };
    }
    vm.createContext(sandbox);
    const files = extra.files || [
        `${DS}/data-state.capture.clone.js`,
        `${DS}/data-state.capture.scoped.filters.js`,
        `${DS}/data-state.capture.scoped.structure.js`,
        `${DS}/data-state.capture.scoped.base.js`,
        `${DS}/data-state.capture.scoped.pins.js`,
        `${DS}/data-state.capture.scoped.captures.js`,
        `${DS}/data-state.capture.scoped.js`
    ];
    for (const rel of files) {
        const full = path.join(ROOT, rel);
        vm.runInContext(fs.readFileSync(full, 'utf8'), sandbox, { filename: full });
    }
    const base = {
        getConfig: () => stateFixture.config,
        getLinks: () => stateFixture.links,
        cloneConnections: () => stateFixture.connections.map((c) => ({ ...c })),
        cloneBookmarkFolders: () => JSON.parse(JSON.stringify(stateFixture.folders)),
        cloneQuickPins: () => stateFixture.pins.map((p) => ({ ...p })),
        getLibraryStateModule: () => ({
            parseScopedCategoryKey(key) {
                const idx = String(key).indexOf('::');
                return idx >= 0
                    ? { key, workspaceId: key.slice(0, idx), categoryName: key.slice(idx + 2), scoped: true }
                    : { key, workspaceId: '', categoryName: key, scoped: false };
            },
            buildScopedCategoryKey: (cat, ws) => `${ws || 'main'}::${cat || 'Unsorted'}`
        }),
        captureState: () => JSON.parse(JSON.stringify({
            metadata: { version: 1 },
            bookmarks: { links: stateFixture.links, config: stateFixture.config, folders: stateFixture.folders, pins: stateFixture.pins },
            library: { categories: stateFixture.categories, connections: stateFixture.connections },
            knowledge: stateFixture.knowledge
        })),
        normalizeKnowledgeContextKey: (v) => String(v || '').trim().toLowerCase(),
        filterKnowledgeState: (k, ctx) => ({ keptContexts: ctx, raw: k })
    };
    if (extra.useKnowledgeStore) {
        const helpers = sandbox.EveDataStore.CaptureModules.createCaptureCloneHelpers();
        base.normalizeKnowledgeContextKey = helpers.normalizeKnowledgeContextKey;
        base.filterKnowledgeState = helpers.filterKnowledgeState;
    }
    const api = sandbox.EveDataStore.CaptureModules.createCaptureScopedHelpers(base);
    return { api, warnings, audioflixCalls, sandbox };
}

function makeFixture() {
    return {
        config: {
            activeWorkspace: 'ws1',
            groupOverviewId: 'grp1',
            workspaces: [
                { id: 'ws1', name: 'Alpha', groupId: 'grp1', subTabs: [{ id: 'ws1a', name: 'Alpha Child' }] },
                { id: 'ws2', name: 'Beta', groupId: 'grp2', subTabs: [] }
            ],
            sidebarGroups: [{ id: 'grp1', name: 'Group One' }],
            sidebarManualOrder: {
                root: ['group:grp1', 'group:grp2', 'workspace:ws1', 'workspace:ws2', 'invalid', 'other:x'],
                parents: { ws1: ['workspace:ws1a', 'workspace:ws2'], ws2: ['workspace:ws2'] }
            }
        },
        links: [
            { id: 'l1', workspace: 'ws1', category: 'Reading', folderId: 'f1', title: 'Book 1' },
            { id: 'l2', workspace: 'ws1', category: 'Reading', folderId: 'f2', title: 'Book 2' },
            { id: 'l3', workspace: 'ws1', category: 'Reading', folderId: 'f3', title: 'Sibling' },
            { id: 'l4', workspace: 'ws1a', category: 'Notes', title: 'Child Tab Link' },
            { id: 'l5', workspace: 'ws2', category: 'Other', title: 'Other WS' }
        ],
        folders: {
            'ws1::Reading': {
                nodes: [
                    { id: 'f1', parentId: null, name: 'Root F1', order: 2 },
                    { id: 'f2', parentId: 'f1', name: 'Child F2', order: 1 },
                    { id: 'f3', parentId: null, name: 'Alpha F3', order: 1 },
                    { id: 'f4', parentId: 'f1', name: 'AAA F4', order: 1 },
                    { id: '', parentId: null, name: 'Blank' }
                ]
            },
            'ws2::Other': { nodes: [{ id: 'o1', parentId: null, name: 'Other' }] }
        },
        pins: [
            { targetType: 'bookmark', targetId: 'l1' },
            { targetType: 'bookmark', targetId: 'l2' },
            { targetType: 'bookmark', targetId: 'l3' },
            { targetType: 'bookmark', targetId: 'missing' },
            { targetType: 'card', targetId: 'ws1::Reading' },
            { targetType: 'folder', targetId: 'ws1::Reading::f2' },
            { targetType: 'folder', targetId: 'ws1::Reading::f3' },
            { targetType: 'card', targetId: 'ws2::Other' },
            { targetType: 'unknown', targetId: 'x' }
        ],
        categories: {
            'ws1::Reading': { title: 'Reading', entries: [{ id: 'e1' }, { id: 'e2' }] },
            'ws2::Other': { title: 'Other', entries: [{ id: 'e3' }, { id: 'e4' }] }
        },
        connections: [
            { workspace: 'ws1', categoryName: 'Reading', linkId: 'l1', libraryEntryId: 'e1' },
            { workspace: 'ws1', categoryName: 'Reading', linkId: 'l2', libraryEntryId: 'e4' },
            { workspace: 'ws2', categoryName: 'Other', linkId: 'l5', libraryEntryId: 'e3' }
        ],
        knowledge: { reading: { items: 1 } }
    };
}

test('structure helpers sort folder maps, extract subtrees, filter categories, and parse targets', () => {
    const { api } = loadScopedCapture(makeFixture());
    const { nodeById, childrenByParent } = api.buildFolderMaps(makeFixture().folders['ws1::Reading'].nodes);
    assert.equal(nodeById.size, 4);
    assert.deepEqual(childrenByParent.get('__root__').map((n) => n.id), ['f3', 'f1']);
    assert.deepEqual(childrenByParent.get('f1').map((n) => n.id), ['f4', 'f2']);

    assert.deepEqual(Array.from(api.collectFolderSubtreeIds('', childrenByParent)), []);
    assert.deepEqual(Array.from(api.collectFolderSubtreeIds('f1', childrenByParent)).sort(), ['f1', 'f2', 'f4']);

    const sub = api.buildFolderSubtree(makeFixture().folders['ws1::Reading'].nodes, 'f2');
    assert.equal(sub.length, 1);
    assert.equal(sub[0].id, 'f2');
    assert.equal(sub[0].parentId, null);
    assert.deepEqual(api.buildFolderSubtree(makeFixture().folders['ws1::Reading'].nodes, 'missing'), []);
    assert.deepEqual(api.buildFolderSubtree([{ id: 'orphan', parentId: 'missing' }], 'missing'), []);

    const cats = api.filterCategoriesForConnections(makeFixture().categories, makeFixture().connections.slice(0, 2));
    assert.deepEqual(cats['ws1::Reading'].entries.map((e) => e.id), ['e1']);
    assert.deepEqual(cats['ws2::Other'].entries.map((e) => e.id), ['e4']);
    assert.deepEqual(api.filterCategoriesForConnections(makeFixture().categories, []), {});

    assert.equal(api.getWorkspaceName('ws1'), 'Alpha');
    assert.equal(api.getWorkspaceName('unknown'), 'unknown');
    assert.deepEqual(api.parseCardTargetId('Reading'), { workspaceId: 'main', categoryName: 'Reading' });
    assert.deepEqual(api.parseCardTargetId('ws1::Reading'), { workspaceId: 'ws1', categoryName: 'Reading' });
    assert.deepEqual(api.parseFolderTargetId('ws1::Reading::sub::id'), { workspaceId: 'ws1', categoryName: 'Reading', folderId: 'sub::id' });
});

test('a known group with no workspace roots cannot produce an empty restore snapshot', () => {
    const state = makeFixture();
    state.config.sidebarGroups.push({ id: 'empty', name: 'Empty' });
    const { api, audioflixCalls } = loadScopedCapture(state);
    assert.strictEqual(api.captureGroup('empty'), null);
    assert.deepEqual(audioflixCalls, []);
});

function loadRestore(extraModules = []) {
    const state = makeFixture();
    const { sandbox } = loadScopedCapture(state);
    const writes = [];
    sandbox.eveState = { links: state.links, config: state.config, bookmarkFolders: state.folders };
    const library = path.join(ROOT, 'js/modules/features/library/library-state.js');
    vm.runInContext(fs.readFileSync(library, 'utf8'), sandbox, { filename: library });
    sandbox.EveLibrary.State.setAllLibraries(state.categories);
    sandbox.EveLibrary.Connections = state.connections;
    sandbox.saveData = options => writes.push(options.source);
    sandbox.saveConfig = () => writes.push('config');
    const modules = ['capture.clone', 'capture', 'apply.shared', 'apply.scoped.helpers', 'apply.scoped.folder',
        'apply.scoped.variants', 'apply.scoped', 'apply', ...extraModules];
    for (const name of modules) {
        const filename = path.join(ROOT, DS, 'data-state.' + name + '.js');
        vm.runInContext(fs.readFileSync(filename, 'utf8'), sandbox, { filename });
    }
    return { state, sandbox, writes, store: sandbox.EveDataStore };
}

test('folder restore refuses a startup hold or colliding bookmark before replacing only its subtree', () => {
    const { state, sandbox, store, writes } = loadRestore();
    const key = 'ws1::Reading';
    const incoming = {
        metadata: { workspaceId: 'ws1', categoryName: 'Reading', folderId: 'f2' },
        bookmarks: {
            folders: { [key]: { nodes: [{ id: 'source', name: 'New' }, { id: 'leaf', parentId: 'source' }] } },
            links: [{ id: 'new', folderId: 'leaf', pinned: true }]
        },
        library: { categories: { [key]: { entries: [{ id: 'e2', title: 'Edited' }, { id: 'e3' }] } } }
    };
    sandbox.__eveCoreStartupHold = true;
    assert.strictEqual(store.applyFolderState(incoming), false);
    sandbox.__eveCoreStartupHold = false;
    const collision = { ...incoming, bookmarks: { ...incoming.bookmarks, links: [{ id: 'l5' }] } };
    assert.throws(() => store.applyFolderState(collision), /duplicate a bookmark ID/);
    assert.deepEqual(writes, []);
    assert.strictEqual(sandbox.eveState.links, state.links);

    assert.strictEqual(store.applyFolderState(incoming), true);
    const links = sandbox.eveState.links;
    assert.deepEqual(links.map(link => link.id), ['l1', 'l3', 'l4', 'l5', 'new']);
    assert.deepEqual(links.at(-1), { id: 'new', folderId: 'leaf', workspace: 'ws1', category: 'Reading' });
    const nodes = sandbox.bookmarkFolders[key].nodes;
    assert.deepEqual(nodes.find(n => n.id === 'f2'), { id: 'f2', name: 'New', parentId: 'f1' });
    assert.strictEqual(nodes.find(n => n.id === 'leaf').parentId, 'f2');
    assert.strictEqual(incoming.bookmarks.folders[key].nodes[1].parentId, 'source');
    assert.deepEqual(sandbox.bookmarkFolders['ws2::Other'], state.folders['ws2::Other']);
    const categories = sandbox.EveLibrary.State.getAllLibraries();
    assert.deepEqual(categories[key].entries, [{ id: 'e1' }, { id: 'e2', title: 'Edited' }, { id: 'e3' }]);
    assert.deepEqual(categories['ws2::Other'].entries, state.categories['ws2::Other'].entries);
    assert.deepEqual(sandbox.EveLibrary.Connections.map(row => row.linkId), ['l1', 'l5']);
});

test('bookmark restore cannot replace a live link when the incoming workspace is unknown', () => {
    const { sandbox, store, writes, state } = loadRestore();
    assert.strictEqual(store.applyBookmarkState({ bookmarks: { links: [{ id: 'l1', title: 'Replacement' }] } }), false);
    assert.strictEqual(sandbox.eveState.links, state.links);
    assert.deepEqual(writes, []);
});

test('knowledge replacement requires a payload and clears only owned keys', () => {
    const { store, sandbox } = loadRestore();
    const data = new Map([['wikiCategories', '["old"]'], ['reading_wikiEntries', '[]'], ['theme', 'dark']]);
    sandbox.localStorage = {
        get length() { return data.size; },
        key: index => Array.from(data.keys())[index],
        removeItem: key => data.delete(key),
        setItem: (key, value) => data.set(key, value)
    };
    const before = Array.from(data);
    store.applyKnowledgeState('invalid');
    assert.deepEqual(Array.from(data), before);
    store.applyKnowledgeState({ scopedStorage: { reading: { wikiEntries: [{ id: 'new' }] } } });
    assert.deepEqual(Array.from(data), [['theme', 'dark'], ['reading_wikiEntries', '[{"id":"new"}]']]);
});

test('a failed knowledge write restores the previous category context', () => {
    const { store, sandbox } = loadRestore();
    const manager = sandbox.StorageManager = {
        categoryContext: 'original',
        setCategoryContext(value) { this.categoryContext = value; },
        saveData(key) { throw Error('Cannot save ' + this.categoryContext + ':' + key); }
    };
    const payload = { scopedStorage: { reading: { wikiEntries: [] } } };
    assert.throws(() => store.applyKnowledgeState(payload), /Cannot save reading:wikiEntries/);
    assert.strictEqual(manager.categoryContext, 'original');
});

test('native recovery rejects snapshots that would lose data when serialized', () => {
    const { store } = loadRestore(['native-reservation']);
    const wire = store._nativeReservation.strictWire;
    assert.strictEqual(wire({ z: false, a: [1, null] }), '{"a":[1,null],"z":false}');
    for (const invalid of [{ title: undefined }, [NaN], Array(2)]) {
        assert.throws(() => wire(invalid), /unsupported witness/);
    }
});

test('native audio inspection rejects a different terminal ID before accessing archived data', async () => {
    const { store, sandbox } = loadRestore(['native-reservation', 'native-audio']);
    const reads = [];
    const options = { id: 'selected', generation: 2, decision: 'inspect-native-terminal', archiveDigest: 'expected' };
    store._modularSync = { state: { localStateEpoch: 1 }, isReviewedSelectionLeaseCurrent: () => true };
    sandbox.EveCoreStorage = { previewReviewedTerminalCore() { throw Error('Unexpected preview'); } };
    sandbox.IDBStore = {
        isAvailable: () => true,
        get: async key => {
            reads.push(key);
            return { id: 'other', epoch: 1, archiveDigest: options.archiveDigest };
        }
    };
    const result = await store._nativeAudio.inspectTerminal(options, { decision: options.decision });
    assert.deepEqual(result, { ok: false, reason: 'terminal-identity-held', writeAuthorized: false, settlementAuthorized: false });
    assert.deepEqual(reads, ['eve.modular.selection.terminal.v1']);
});

test('pin helpers resolve bookmark/card/folder contexts and scope folder pins to the subtree', () => {
    const { api } = loadScopedCapture(makeFixture());
    assert.deepEqual(api.getPinContext({ targetType: 'bookmark', targetId: 'l2' }), { workspaceId: 'ws1', categoryName: 'Reading', folderId: 'f2' });
    assert.equal(api.getPinContext({ targetType: 'bookmark', targetId: 'missing' }), null);
    assert.equal(api.getPinContext({ targetType: 'unknown', targetId: 'x' }), null);
    assert.equal(api.getPinContext(null), null);

    assert.equal(api.filterPinsForWorkspace('ws2').length, 1);
    assert.equal(api.filterPinsForCard('ws1', 'Reading').length, 6);
    assert.deepEqual(api.filterPinsForBookmark('l1').map((p) => p.targetId), ['l1']);
    assert.deepEqual(api.filterPinsForBookmark(''), []);

    const folderPins = api.filterPinsForFolder('ws1', 'Reading', 'f1');
    assert.deepEqual(folderPins.map((p) => `${p.targetType}:${p.targetId}`).sort(), ['bookmark:l1', 'bookmark:l2', 'folder:ws1::Reading::f2']);
    assert.deepEqual(api.filterPinsForFolder('ws1', 'Reading', ''), []);
});

test('folder backups keep their own knowledge and exclude sibling and global caches', () => {
    const state = makeFixture();
    state.links.push({ id: 'l6', workspace: 'ws1', category: 'Notes' });
    const reading = { wikiEntries: [{ id: 'book' }] };
    state.knowledge = { scopedStorage: {
        Reading: reading, notes: { wikiEntries: [{ id: 'note' }] }, __global__: { apiSearchPrefs: { shared: true } }
    } };
    const { api } = loadScopedCapture(state, { useKnowledgeStore: true });
    const folder = api.captureFolder('ws1', 'Reading', 'f1');
    assert.deepStrictEqual(JSON.parse(JSON.stringify(folder.knowledge)), { scopedStorage: { reading } });
    folder.knowledge.scopedStorage.reading.wikiEntries[0].id = 'changed';
    assert.equal(reading.wikiEntries[0].id, 'book');
});

test('scoped captures isolate workspace, group, card, bookmark, and folder slices cleanly', () => {
    const { api, audioflixCalls } = loadScopedCapture(makeFixture());

    const ws = api.captureWorkspace('ws1');
    assert.equal(ws.metadata.type, 'workspace');
    assert.equal(ws.metadata.workspaceName, 'Alpha');
    assert.deepEqual(ws.bookmarks.links.map((l) => l.id), ['l1', 'l2', 'l3']);
    assert.deepEqual(ws.knowledge.keptContexts, ['reading']);
    assert.equal(ws.audioflix.captured, 'workspace');

    const grp = api.captureGroup('grp1');
    assert.equal(grp.metadata.type, 'group');
    assert.equal(grp.metadata.groupName, 'Group One');
    assert.deepEqual(grp.bookmarks.links.map((l) => l.id), ['l1', 'l2', 'l3', 'l4']);
    assert.deepEqual(grp.bookmarks.config.sidebarManualOrder.root, ['group:grp1', 'workspace:ws1']);
    assert.deepEqual(grp.bookmarks.config.sidebarManualOrder.parents, { ws1: ['workspace:ws1a'] });
    assert.equal(api.captureGroup('missing'), null);
    assert.equal(api.captureGroup(''), null);

    const card = api.captureCard('ws1', 'Reading');
    assert.equal(card.metadata.type, 'card');
    assert.equal(card.bookmarks.links.length, 3);

    const bm = api.captureBookmark('ws1', 'Reading', 'l1');
    assert.equal(bm.metadata.type, 'bookmark');
    assert.equal(bm.metadata.bookmarkId, 'l1');
    assert.equal(bm.bookmarks.links.length, 1);
    assert.equal(bm.bookmarks.pins.length, 1);
    assert.equal(audioflixCalls.at(-1).opts.directOnly, true);
    assert.equal(api.captureBookmark('ws1', 'Reading', 'missing'), null);

    const folder = api.captureFolder('ws1', 'Reading', 'f1');
    assert.equal(folder.metadata.type, 'folder');
    assert.deepEqual(folder.bookmarks.links.map((l) => l.id), ['l1', 'l2']);
    assert.deepEqual(folder.bookmarks.folders['ws1::Reading'].nodes.map((n) => n.id).sort(), ['f1', 'f2', 'f4']);
    assert.equal(folder.bookmarks.pins.length, 3);
    assert.equal(api.captureFolder('ws1', 'Reading', 'missing'), null);

    assert.equal(api.findCategoryLibraryData(makeFixture().categories, 'ws1', 'Reading').title, 'Reading');
    assert.equal(api.findCategoryLibraryData(makeFixture().categories, 'ws1', 'Unknown'), null);

    const missing = loadScopedCapture(makeFixture(), { files: [`${DS}/data-state.capture.scoped.js`] });
    assert.deepEqual(missing.api, {});
    assert.equal(missing.warnings.length, 1);
});
