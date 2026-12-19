const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

const owner = path.resolve(__dirname, '../js/modules/features/library/library-connections-components');
function connectionOwner() {
    const window = {};
    const deny = () => assert.fail('Read-only preview touched storage');
    const context = vm.createContext({ window, localStorage: { getItem: deny, setItem: deny } });
    for (const name of ['lc-state.js', 'lc-entry-lookup.js']) {
        const file = path.join(owner, name);
        vm.runInContext(fs.readFileSync(file, 'utf8'), context, { filename: file });
    }
    return window.EveLibrary.ConnectionsCore;
}

test('native preview cannot reinterpret numeric or padded library IDs', () => {
    const preview = connectionOwner().previewReviewedConnections;
    const row = { id: 'c1', linkId: 'link-a', libraryEntryId: '1', workspace: 'main', categoryName: 'Reading' };
    const links = [{ id: 'link-a', workspace: 'main', category: 'Reading' }];
    const inspect = ids => {
        const buckets = { 'main::Reading': { entries: ids.map(id => ({ id })) },
            'other::Reading': { entries: [{ id: '1' }] } };
        const before = JSON.stringify(buckets);
        const result = preview([row], links, buckets, { activeWorkspace: 'main' });
        assert.equal(JSON.stringify(buckets), before);
        return result;
    };
    assert.equal(JSON.stringify(inspect(['1'])), JSON.stringify([row]));
    assert.equal(inspect([1]), null);
    assert.equal(inspect([1, '1']), null);
    assert.equal(inspect(['1', ' 1 ']), null);
    assert.equal(inspect([]), null);
    assert.equal(inspect(['01']), null);
    assert.equal(preview([{ ...row, libraryEntryId: 1 }], links, {}, {}), null);
});

function scopedCardFixture() {
    const window = {};
    const deny = () => assert.fail('Intent validation touched storage');
    const context = vm.createContext({ window, localStorage: { getItem: deny, setItem: deny } });
    for (const file of ['js/modules/core/storage.runtime.shared.js',
        'js/modules/features/data-state/data-state.detached-card-intent.js']) {
        const absolute = path.resolve(__dirname, '..', file);
        vm.runInContext(fs.readFileSync(absolute, 'utf8'), context, { filename: absolute });
    }
    const { verifyCardIntent, verifyPhysicalCardIntent } = window.EveDataStore._detachedCardIntent;
    const { ownerWire } = window.EveStorageRuntime;
    const scope = { workspaceId: 'main', categoryName: 'Reading' };
    const keys = ['eveLibraryConnections', 'eveLibraryData', 'eveV22Data'];
    const link = (id, workspace, category) => ({ id, workspace, category, title: id });
    const row = (id, linkId, libraryEntryId, workspace, categoryName) =>
        ({ id, linkId, libraryEntryId, workspace, categoryName });
    const before = {
        metadata: { version: 1 },
        bookmarks: {
            config: { activeWorkspace: 'main', workspaces: [{ id: 'main', subTabs: [{ id: 'other', subTabs: [] }] }] },
            links: [link('out-a', 'other', 'Reading'), link('in-a', 'main', 'Reading'), link('out-b', 'other', 'Reading')],
            folders: {}, pins: []
        },
        library: {
            categories: { 'main::Reading': { entries: [{ id: 'entry-a' }] }, 'other::Reading': { entries: [{ id: 'entry-other' }] } },
            connections: [
                row('out-a-row', 'out-a', 'entry-other', 'other', 'Reading'),
                row('in-a-row', 'in-a', 'entry-a', 'main', 'Reading'),
                row('out-b-row', 'out-b', 'entry-other', 'other', 'Reading')
            ]
        },
        audioflix: {}, knowledge: { scopedStorage: {} }
    };
    const after = structuredClone(before);
    const selected = after.bookmarks.links.splice(1, 1)[0];
    after.bookmarks.links.push({ ...selected, title: 'Updated in-card title' });
    after.library.categories['main::Reading'].entries.push({ id: 'entry-b' });
    after.library.connections.splice(1, 1);
    after.library.connections.push(row('next-in-row', 'in-a', 'entry-b', 'main', 'Reading'));
    const physical = state => ({
        eveV22Config: state.bookmarks.config, eveV22Data: state.bookmarks.links,
        eveLibraryData: state.library.categories, eveLibraryConnections: state.library.connections
    });
    return { before, after, scope, keys, physical, ownerWire,
        check: (a, b, intent = scope, owners = keys) => verifyCardIntent(intent, a, b, owners, ownerWire),
        physicalCheck: (a, b) => verifyPhysicalCardIntent(scope, a, b, keys, ownerWire) };
}

test('held card intent accepts exact three-owner edits without changing outside scope', () => {
    const { before, after, physical, ownerWire, check, physicalCheck } = scopedCardFixture();
    const unchanged = ownerWire([before, after]);
    assert.equal(check(before, after), true);
    assert.equal(physicalCheck(physical(before), physical(after)), true);
    assert.equal(ownerWire([before, after]), unchanged);
});

test('held card intent refuses outside-card value and order changes in permitted owners', () => {
    const { before, after, physical, check, physicalCheck } = scopedCardFixture();
    for (const [label, alter] of [
        ['foreign bookmark value', candidate => { candidate.bookmarks.links[0].title = 'Changed outside card'; }],
        ['foreign bookmark order', candidate => { candidate.bookmarks.links.splice(0, 2, candidate.bookmarks.links[1], candidate.bookmarks.links[0]); }],
        ['foreign Library bucket', candidate => { candidate.library.categories['other::Reading'].entries.push({ id: 'another' }); }],
        ['foreign connection order', candidate => {
            const rows = candidate.library.connections;
            rows.splice(0, 2, rows[1], rows[0]);
        }]
    ]) {
        const candidate = structuredClone(after);
        alter(candidate);
        assert.equal(check(before, candidate), false, label);
        assert.equal(physicalCheck(physical(before), physical(candidate)), false, label);
    }
});

test('held card intent requires exact scope, all three real changes, and valid correspondence', () => {
    const { before, after, scope, keys, check } = scopedCardFixture();
    assert.equal(check(before, after, { ...scope, workspaceId: 'other' }), false);
    assert.equal(check(before, after, { ...scope, categoryName: 'Reading::Other' }), false);
    assert.equal(check(before, after, scope, keys.slice(1)), false);
    const noop = structuredClone(after);
    noop.library.categories = structuredClone(before.library.categories);
    assert.equal(check(before, noop), false);
    const missing = structuredClone(after);
    missing.library.connections.at(-1).libraryEntryId = 'missing-entry';
    assert.equal(check(before, missing), false);
    const ambiguousBefore = structuredClone(before), ambiguousAfter = structuredClone(after);
    for (const state of [ambiguousBefore, ambiguousAfter]) {
        state.bookmarks.config.workspaces[0].subTabs.push({ id: 'MAIN', subTabs: [] });
    }
    assert.equal(check(ambiguousBefore, ambiguousAfter), false);
});
