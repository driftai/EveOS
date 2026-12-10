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
