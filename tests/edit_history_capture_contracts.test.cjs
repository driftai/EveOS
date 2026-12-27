'use strict';
// Edit-history scoped capture: each scope (workspace, card, folder subtree, bookmark)
// takes exactly its own links, folder nodes and quick pins, as detached copies.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const SOURCE = path.resolve(__dirname, '..', 'js/modules/features/edit-history/edit-history.capture.js');

function capture() {
    const ctx = vm.createContext({ JSON, Map, Set, Array, Object, String });
    ctx.window = ctx;
    vm.runInContext(fs.readFileSync(SOURCE, 'utf8'), ctx, { filename: SOURCE });
    return ctx.EveEditHistory.Capture;
}

const plain = (value) => JSON.parse(JSON.stringify(value));
const ids = (list) => plain(list).map((entry) => entry.id || entry.targetId);

function historyFixture() {
    const disk = new Map(), timers = new Set(), saves = [];
    const ctx = vm.createContext({
        window: { eveState: {} }, config: {},
        localStorage: { getItem: key => disk.get(key), setItem: (key, value) => disk.set(key, value) },
        setTimeout(fn) { timers.add(fn); return fn; },
        clearTimeout: fn => timers.delete(fn),
        saveConfig: options => saves.push(options)
    });
    for (const name of ['capture', 'core', 'config', 'restore']) {
        const filename = path.join(path.dirname(SOURCE), 'edit-history.' + name + '.js');
        vm.runInContext(fs.readFileSync(filename, 'utf8'), ctx, { filename });
    }
    return { ctx, history: ctx.window.EveEditHistory, disk, timers, saves };
}

test('a card edit records its workspace and persists a detached undo snapshot', () => {
    const { history, disk, timers } = historyFixture();
    const before = snapshot(), after = snapshot();
    after.links[0].title = 'Edited';
    const delta = { affectedScopes: [{ workspaceId: 'A', categoryName: 'C' }] };
    assert.equal(history.recordDataMutation({ before, after, delta }), true);
    assert.deepEqual(Array.from(history.getEntries({ layer: 'workspace' }), e => e.scope.key), ['A']);
    const entry = history.getEntries({ layer: 'card' })[0];
    after.links[0].title = 'Later';
    assert.equal(timers.size, 1);
    for (const flush of timers) flush();
    const stored = Object.values(JSON.parse(disk.get(history.STORAGE_KEY)).buckets).flat();
    const card = stored.find(e => e.id === entry.id);
    assert.equal(card.after.links[0].title, 'Edited');
    assert.equal(card.scope.key, 'A::C');
});

test('config history tracks added and removed cards, moved cards and separately edited descriptions', () => {
    const { history } = historyFixture();
    const before = { categoryOrderByWorkspace: { A: ['One', 'Two'], B: ['Keep'] }, cardDescriptions: { 'B::Keep': 'Old' } };
    const after = { categoryOrderByWorkspace: { A: ['Two', 'Three'], B: ['Keep'] }, cardDescriptions: { 'B::Keep': 'New' } };
    const delta = { changedKeys: ['categoryOrderByWorkspace', 'cardDescriptions'] };
    assert.equal(history.recordConfigMutation({ before, after, delta }), true);
    const entries = history.getEntries({ layer: 'card' });
    assert.deepEqual(Array.from(entries, entry => entry.scope.key).sort(), ['A::One', 'A::Three', 'A::Two', 'B::Keep']);
    const kept = entries.find(entry => entry.scope.key === 'B::Keep');
    assert.equal(kept.before.stores.cardDescriptions, 'Old');
    assert.equal(kept.after.stores.cardDescriptions, 'New');
});

test('workspace undo restores in place and keeps unrelated later changes without recording another edit', async () => {
    const { history, ctx, saves } = historyFixture();
    const workspace = name => ({ id: 'A', name, subTabs: [] });
    const before = { workspaces: [workspace('Old')] }, after = { workspaces: [workspace('New')] };
    history.recordConfigMutation({ before, after, delta: { workspaceIds: ['A'] } });
    ctx.config = ctx.window.eveState.config = { workspaces: [workspace('New'), { id: 'B', name: 'Later', subTabs: [] }] };
    const entry = history.getEntries({ layer: 'workspace' })[0];
    assert.equal((await history.restoreEntry(entry.id)).ok, true);
    assert.deepEqual(Array.from(ctx.config.workspaces, w => w.name), ['Old', 'Later']);
    assert.equal(ctx.config, ctx.window.eveState.config);
    assert.equal(saves.length, 1);
    assert.equal(saves[0].meta.skipEditHistory, true);
    assert.equal(saves[0].meta.editHistoryEntryId, entry.id);
});

function snapshot() {
    return {
        links: [
            { id: 'l1', workspace: 'A', category: 'C', folderId: 'f1' },
            { id: 'l2', workspace: 'A', category: 'C', folderId: 'f2' },
            { id: 'l3', workspace: 'A', category: 'D' },
            { id: 'l4', workspace: 'B', category: 'C' },
            { workspace: 'A', category: 'C', folderId: 'f1' }
        ],
        bookmarkFolders: {
            'A::C': { nodes: [{ id: 'f1', parentId: '' }, { id: 'f2', parentId: 'f1' }, { id: 'f3', parentId: '' }, { id: 'f4', parentId: 'f2' }] },
            'B::C': [{ id: 'b1', parentId: '' }]
        },
        quickPins: [
            { targetType: 'bookmark', targetId: 'l1' },
            { targetType: 'bookmark', targetId: 'missing' },
            { targetType: 'card', targetId: 'A::C' },
            { targetType: 'Card', targetId: 'Orphan' },
            { targetType: 'folder', targetId: 'A::C::f2' },
            { targetType: 'folder', targetId: 'bad' },
            { targetType: 'weird', targetId: 'l1' }
        ]
    };
}

test('folder capture walks the whole subtree and keeps only its links and pins', () => {
    const data = capture().captureFolderData(snapshot(), 'A', 'C', 'f1');
    assert.deepEqual(plain(data.folderIds), ['f1', 'f2', 'f4']);
    assert.deepEqual(ids(data.nodes), ['f1', 'f2', 'f4']);
    assert.deepEqual(ids(data.links), ['l1', 'l2', undefined]);
    assert.deepEqual(ids(data.quickPins), ['l1', 'A::C::f2']);
    assert.equal(data.scopedKey, 'A::C');
    assert.deepEqual(plain(capture().captureFolderData(snapshot(), 'A', 'C', '').folderIds), [], 'no folder id captures nothing');
    const cyclic = { links: [], quickPins: [], bookmarkFolders: { 'A::C': [{ id: 'x', parentId: 'y' }, { id: 'y', parentId: 'x' }] } };
    assert.deepEqual(plain(capture().captureFolderData(cyclic, 'A', 'C', 'x').folderIds), ['x', 'y'], 'a parent cycle terminates');
});

test('card and workspace capture take their scope, including array-form folder trees', () => {
    const c = capture();
    const card = c.captureCardData(snapshot(), 'A', 'C');
    assert.deepEqual(ids(card.links), ['l1', 'l2', undefined]);
    assert.equal(plain(card.folderTree).nodes.length, 4);
    assert.deepEqual(ids(card.quickPins), ['l1', 'A::C', 'A::C::f2']);
    assert.equal(c.captureCardData(snapshot(), 'A', 'Nope').folderTree, null);

    const ws = c.captureWorkspaceData(snapshot(), 'B');
    assert.deepEqual(ids(ws.links), ['l4']);
    assert.deepEqual(Object.keys(ws.bookmarkFolders), ['B::C']);
    assert.deepEqual(plain(ws.quickPins), [], 'a card pin without a workspace belongs to main');
    assert.deepEqual(ids(c.captureWorkspaceData(snapshot(), 'main').quickPins), ['Orphan', 'bad']);
    assert.deepEqual(plain(c.captureFolderData(snapshot(), 'B', 'C', 'b1').folderIds), ['b1']);
});

test('bookmark capture is a detached copy with only that bookmark pins', () => {
    const snap = snapshot();
    const data = capture().captureBookmarkData(snap, ' l1 ');
    assert.equal(data.linkId, 'l1');
    assert.deepEqual(ids(data.quickPins), ['l1']);
    data.link.category = 'changed';
    data.quickPins[0].targetId = 'changed';
    assert.equal(snap.links[0].category, 'C');
    assert.equal(snap.quickPins[0].targetId, 'l1');
    assert.equal(capture().captureBookmarkData(snap, 'zzz').link, null);
});

test('scoped keys, folder targets and nested workspace config resolve with defaults', () => {
    const c = capture();
    assert.equal(c.scopedKey('', ''), 'main::Unsorted');
    assert.deepEqual(plain(c.splitScopedKey('A::C::sub')), { workspaceId: 'A', categoryName: 'C::sub' });
    assert.equal(c.pinKey({ targetId: 'x' }), 'bookmark::x');
    assert.deepEqual(plain(c.parseFolderTargetId('A::C::f::2')), { workspaceId: 'A', categoryName: 'C', folderId: 'f::2' });
    assert.deepEqual(plain(c.parseFolderTargetId('bad')), { workspaceId: 'main', categoryName: 'Unsorted', folderId: '' });
    assert.deepEqual(plain(c.parseFolderTargetId('A::C')), { workspaceId: 'main', categoryName: 'Unsorted', folderId: '' }, 'a card id is not a folder');
    const config = { workspaces: [{ id: 'top', subTabs: [{ id: 'deep', title: 'Deep' }] }] };
    assert.deepEqual(plain(c.captureWorkspaceConfig(config, 'deep')), { workspaceId: 'deep', node: { id: 'deep', title: 'Deep' } });
    assert.equal(c.captureWorkspaceConfig(config, 'none').node, null);
    const circular = { id: 'loop' };
    circular.self = circular;
    const snap = { links: [], quickPins: [], bookmarkFolders: { 'A::C': circular } };
    assert.equal(c.captureCardData(snap, 'A', 'C').folderTree, circular, 'uncloneable values are kept rather than lost');
});
