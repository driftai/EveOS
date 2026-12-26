const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const path = require('node:path');
const fs = require('node:fs');

function worldBook(globals = {}) {
    const ctx = vm.createContext({ window: {}, ...globals });
    for (const name of ['api', 'state', 'links', 'canon', 'smart-collections', 'tree']) {
        const filename = path.resolve(__dirname, '../tools/World-Book/app/assets/js', name + '.js');
        vm.runInContext(fs.readFileSync(filename, 'utf8'), ctx, { filename });
    }
    return ctx.window.WorldBook;
}

test('virtual moves reject cycles, support undo and restore deleted entries without overwriting siblings', () => {
    const wb = worldBook();
    const leaf = wb.createVirtualNode('file', 'Notes', { content: 'original' });
    const branch = wb.createVirtualNode('folder', 'Branch', { children: [leaf] });
    const folder = wb.createVirtualNode('folder', 'Folder', { children: [branch] });
    const root = wb.createVirtualNode('folder', 'World', { id: 'root', children: [folder] });
    const state = { virtualRoot: root };
    assert.throws(() => wb.moveVirtualTo(root, folder.id, branch.id), /descendants/);
    assert.throws(() => wb.moveVirtualRelative(root, folder.id, leaf.id, 'inside'), /Only folders/);
    const move = wb.moveVirtualRelative(root, leaf.id, folder.id, 'before');
    assert.equal(root.children[0], leaf);
    wb.undoVirtualMove(root, move);
    assert.equal(wb.findVirtualParent(root, leaf.id), branch);
    const record = wb.deleteVirtualToHistory(state, leaf.id);
    assert.equal(record.parentPath, 'World / Folder / Branch');
    assert.equal(wb.findVirtual(root, leaf.id), null);
    wb.deleteVirtualToHistory(state, branch.id);
    root.children.push(wb.createVirtualNode('file', 'notes'), wb.createVirtualNode('file', 'Notes (restored)'));
    const restored = wb.restoreDeletedVirtual(state, record.id);
    assert.equal(restored.parent, root);
    assert.equal(restored.node.name, 'Notes (restored) 2');
    assert.equal(restored.node.content, 'original');
    assert.throws(() => wb.restoreDeletedVirtual(state, record.id), /no longer available/);
});

test('smart collections follow canonical relationships without recursively collecting aliases', () => {
    const wb = worldBook();
    wb.Taxonomy = { virtualTagInfo: (_, node) => ({ effective: node.tags }) };
    const city = wb.createVirtualNode('file', 'City', { semanticKind: 'location' });
    const hero = wb.createVirtualNode('file', 'Traveler', {
        semanticKind: 'character', tags: ['north', 'guild'],
        links: [{ targetId: city.id, relationshipType: 'visits' }, { targetId: '  ' }]
    });
    const root = wb.createVirtualNode('folder', 'Atlas', { children: [hero, city] });
    const state = { virtualRoot: root };
    wb.Links.normalizeState(state);
    assert.equal(hero.links.length, 1);
    assert.equal(wb.Links.resolveTarget(state, hero.links[0]), city);
    const [incoming] = wb.Links.forEntry(state, city.id);
    assert.equal(incoming._incoming, true);
    assert.equal(incoming.targetId, hero.id);
    const rule = {
        semanticKinds: 'character, character', tagsAny: 'guild,south', tagsAll: 'North',
        relationshipType: 'visits', relationshipTargetId: city.id
    };
    const collections = wb.SmartCollections;
    const collection = collections.save(state, { parentId: root.id, name: 'city', rule });
    assert.equal(collection.name, 'city 2');
    assert.deepEqual([...collection.collectionRule.semanticKinds], ['character']);
    assert.equal(collection.children.length, 1);
    const ref = collection.children[0];
    assert.equal(ref.referenceTargetId, hero.id);
    assert.equal(ref.nodeRole, 'reference');
    ref.name = 'Scout';
    wb.Canon.refreshSmartCollection(state, collection);
    assert.equal(collection.children[0].name, 'Scout');
    assert.equal(hero.name, 'Traveler');
    assert.deepEqual(Array.from(collections.preview(state, rule, collection.id), n => n.id), [hero.id]);
    assert.ok(wb.Links.collectTargets(state, city.id).every(n => n.id !== ref.id));
    hero.links = [];
    wb.Canon.refreshSmartCollection(state, collection);
    assert.equal(collection.children.length, 0);
    assert.throws(() => collections.save(state, { parentId: city.id }), /folder/);
});

test('virtual tree routes drops by row position and leaves references without drag handles', () => {
    const createElement = () => ({
        dataset: {}, events: {}, children: [], classList: { add() {}, remove() {} },
        addEventListener(k, fn) { this.events[k] = fn; }, setAttribute() {},
        appendChild(n) { this.children.push(n); }, append(...nodes) { this.children.push(...nodes); },
        getBoundingClientRect: () => ({ top: 50, height: 100 })
    });
    const wb = worldBook({ document: { createElement } });
    const drops = [];
    const handlers = { draggedId: () => 'source', onDrop: (id, n, position) => drops.push([id, n.id, position]) };
    for (const [type, id, role] of [['folder', 'f'], ['file', 'a', 'reference'], ['folder', 'root']]) {
        const node = wb.createVirtualNode(type, id, { id, nodeRole: role });
        const row = wb.Tree.renderVirtualNode(node, 'virtual:' + id, handlers).children[0];
        assert.match(row.className, /selected/);
        assert.equal(!!row.draggable, id === 'f');
        for (const clientY of [60, 100, 140]) row.events.drop({ clientY, preventDefault() {}, stopPropagation() {} });
    }
    assert.deepEqual(drops.map(d => d[2]), [
        'before', 'inside', 'after', 'before', 'after', 'after', 'inside', 'inside', 'inside'
    ]);
});

test('World Book API encodes paths, preserves write content and surfaces server errors', async () => {
    const calls = [];
    const { API } = worldBook({ fetch: async (url, options) => {
        calls.push([url, options]);
        return {
            ok: !url.startsWith('/api/search'), headers: { get: () => 'application/json; charset=utf-8' },
            json: async () => url.startsWith('/api/search') ? { error: 'Unavailable' } : { ok: true }
        };
    } });
    await API.read('drafts/a+b & c');
    assert.equal(calls[0][0], '/api/read?path=drafts%2Fa%2Bb%20%26%20c');
    assert.equal(calls[0][1].cache, 'no-store');
    await API.write('a', 'draft\n');
    assert.equal(calls[1][1].method, 'POST');
    assert.deepEqual(JSON.parse(calls[1][1].body), { path: 'a', content: 'draft\n' });
    await assert.rejects(API.search('a & b'), /Unavailable/);
});
