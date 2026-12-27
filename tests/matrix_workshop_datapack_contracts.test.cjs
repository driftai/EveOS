'use strict';
// Matrix Workshop datapack contracts: snapshot building, field extraction,
// bookmark mutations and the phone bridge, each in an isolated browser realm.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const MODULE = 'js/modules/features/matrix-workshop/matrix-workshop';
const plain = (value) => JSON.parse(JSON.stringify(value));

function realm(globals, files) {
    const window = Object.assign({ console, URL }, globals);
    window.window = window;
    const ctx = vm.createContext(window);
    files.forEach((suffix) => {
        const abs = path.join(ROOT, MODULE + suffix);
        vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
    });
    return window;
}

test('title aliases come from entry and link fields, deduped, without the primary title', () => {
    const ns = realm({}, ['.datapack.fields.js']).EveMatrixWorkshop.DatapackFields;
    const aliases = ns.getTitleAliases(
        { aliases: 'Link Only; Dune' },
        { altTitles: [{ title: 'Entry Alias' }, 'link alias'], englishTitle: 'https://x.test/a' },
        'Dune'
    );
    assert.deepEqual(plain(aliases), ['Entry Alias', 'link alias', 'Link Only']);
});

test('related links prefer explicit labels and use the domain for an unlabeled URL', () => {
    const fields = realm({}, ['.datapack.fields.js']).EveMatrixWorkshop.DatapackFields;
    const url = 'https://www.books.test/series/1';
    const links = fields.getRelatedUrls({ relatedUrls: [
        url, { url, label: 'Duplicate' }, { href: 'https://catalog.test', title: 'Catalog' }, 'local note'
    ] });
    assert.deepEqual(plain(links.map(link => link.label)), ['books.test', 'Catalog', 'local note']);
});

test('opening the current Matrix view honors Unidex, then a group, then the active workspace', () => {
    const opened = [];
    let inUnidex = true;
    const group = { scope: 'all', workspaceIds: ['one', 'two'] };
    const win = realm({
        addEventListener() {}, dispatchEvent() {}, CustomEvent: class {},
        document: { getElementById: id => id === 'main-content'
            ? { classList: { contains: name => inUnidex && name === 'unidex-view-active' } } : null },
        UnidexView: { getMatrixScope: () => ({ scope: 'card', workspaceId: 'one', categoryName: 'Books' }) },
        eveState: { config: { activeWorkspace: 'two' } }
    }, ['.js']);
    const matrix = win.EveMatrixWorkshop;
    matrix.open = scope => opened.push(scope);
    matrix.getGroupOverviewScope = () => group;
    matrix.openCurrentView();
    inUnidex = false;
    matrix.openCurrentView();
    matrix.getGroupOverviewScope = () => null;
    matrix.openCurrentView();
    assert.deepEqual(plain(opened), [
        { scope: 'card', workspaceId: 'one', categoryName: 'Books' }, group,
        { scope: 'workspace', workspaceId: 'two' }
    ]);
});

test('snapshot counts folder bookmarks, child folders, root bookmarks and string tags', () => {
    const scope = { scope: 'workspace', workspaceId: 'main' };
    const win = realm({
        EveMatrixWorkshop: {
            normalizeScope: (value) => value, getScope: () => scope,
            resolveDisplayWorkspaces: () => [{ id: 'main', name: 'Main' }]
        },
        eveState: {
            links: [
                { id: 'a', title: 'A', category: 'Books', folderId: 'f1', tags: ['x', 'X', 'y, z'] },
                { id: 'b', title: 'B', category: 'Books', folderId: 'f1', tags: 'p, q' },
                { id: 'c', title: 'C', category: 'Books' }
            ],
            bookmarkFolders: { 'main::Books': { nodes: [{ id: 'f1', name: 'Shelf' }, { id: 'f2', parentId: 'f1' }] } }
        }
    }, ['.datapack.fields.js', '.datapack.js']);
    const snap = win.EveMatrixWorkshop.captureDatapackSnapshot(scope);
    const byId = Object.fromEntries(snap.folders.map((f) => [f.id, f]));
    const shelf = Object.values(byId).find((f) => f.name === 'Shelf');
    assert.equal(shelf.bookmarkCount, 2);
    assert.equal(shelf.childFolderCount, 1);
    assert.equal(snap.cards[0].rootBookmarkCount, 1);
    assert.equal(snap.workspaces[0].bookmarkCount, snap.cards[0].bookmarkCount);
    assert.equal(snap.uniqueBookmarkCount, 3);
    assert.deepEqual(plain(snap.audioflix), { scope, scopeLabel: snap.scopeLabel, bindings: [], items: [], count: 0 });
    const tags = Object.fromEntries(snap.bookmarks.map((b) => [b.sourceId, plain(b.tags)]));
    assert.deepEqual(tags, { a: ['x', 'y, z'], b: ['p', 'q'], c: [] });
    assert.equal(snap.bookmarks.find((b) => b.sourceId === 'a').folderName, 'Shelf');
    const audio = { items: [{ id: 'song-1' }], count: 1 };
    let received;
    win.EveAudioflixLinks = { captureForMatrixSnapshot(snapshot) { received = snapshot; return audio; } };
    const connected = win.EveMatrixWorkshop.captureDatapackSnapshot(scope);
    assert.equal(received, connected);
    assert.equal(connected.audioflix, audio);
});

test('bookmark update applies progress and notes, then persists the live link', async () => {
    const link = { id: 'n1', mediaTypes: ['novels'], notes: 'old\n\n=== Bookmark Merge ===\nkept' };
    const saves = [];
    const ns = realm({
        eveState: { links: [link] },
        saveData: (options) => { saves.push(options.source); return true; }
    }, ['.datapack.mutations.js']).EveMatrixWorkshop;
    const result = await ns.updateDatapackBookmark(' n1 ', { chapter: '7.9', personalNotes: 'mine' });
    assert.deepEqual(plain(result), { ok: true, sourceId: 'n1', linked: false, message: 'Bookmark changes saved.' });
    assert.equal(link.chapter, 7);
    assert.equal(link.novelChapter, 7);
    assert.equal(link.notes, 'mine\n\n=== Bookmark Merge ===\nkept');
    assert.deepEqual(saves, ['matrix-phone-bookmark-edit']);
    assert.equal((await ns.updateDatapackBookmark('missing', {})).ok, false);
});

function bridgeRealm() {
    const listeners = {}, timers = [];
    const frame = { posted: [], postMessage(m, o) { this.posted.push([m, o]); } };
    const detached = { closed: false, posted: [], postMessage(m, o) { this.posted.push([m, o]); } };
    const stranger = { posted: [], postMessage(m) { this.posted.push(m); } };
    const win = realm({
        location: { protocol: 'http:', origin: 'http://app.test' },
        document: { getElementById: (id) => (id === 'matrix-workshop-frame' ? { contentWindow: frame } : null) },
        addEventListener: (name, fn) => { listeners[name] = fn; },
        setTimeout: (fn) => { timers.push(fn); return timers.length; },
        clearTimeout() {},
        EveMatrixWorkshop: {
            getDetachedWindow: () => detached, getScope: () => 'scope-1',
            captureDatapackSnapshot: (scope) => ({ scope }),
            updateDatapackBookmark: async (id, patch) => ({ ok: true, id, patch })
        }
    }, ['.datapack.bridge.js']);
    return { win, listeners, timers, frame, detached, stranger };
}

test('bridge answers trusted frame and detached window, and ignores strangers', async () => {
    const b = bridgeRealm();
    const send = (source, data, origin = 'http://app.test') => b.listeners.message({ source, data, origin });
    await send(b.frame, { type: 'eve:matrix-phone:request-snapshot', requestId: 'r1' });
    assert.deepEqual(plain(b.frame.posted), [[{ type: 'eve:matrix-phone:snapshot', requestId: 'r1', snapshot: { scope: 'scope-1' } }, 'http://app.test']]);
    await send(b.detached, { type: 'eve:matrix-phone:update-bookmark', requestId: 'r2', sourceId: 's', patch: { chapter: 2 } });
    assert.deepEqual(plain(b.detached.posted[0][0].result), { ok: true, id: 's', patch: { chapter: 2 } });
    await send(b.stranger, { type: 'eve:matrix-phone:request-snapshot' });
    await send(b.frame, { type: 'eve:matrix-phone:request-snapshot' }, 'http://evil.test');
    assert.equal(b.stranger.posted.length, 0);
    assert.equal(b.frame.posted.length, 1);
});

test('state mutations broadcast one invalidation to every trusted client', () => {
    const b = bridgeRealm();
    b.listeners['eve:state-mutated']();
    b.timers.forEach((fn) => fn());
    const expected = [{ type: 'eve:matrix-phone:state-changed', reason: 'state-mutated', scope: 'scope-1' }, 'http://app.test'];
    assert.deepEqual(plain(b.frame.posted), [expected]);
    assert.deepEqual(plain(b.detached.posted), [expected]);
});
