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
