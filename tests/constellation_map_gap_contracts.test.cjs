'use strict';
// Behavioural contracts for constellation-map lines the DEX usefulness sample
// showed no existing check would notice if they were removed.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const CM = 'js/modules/features/constellation-map/';
const plain = (value) => JSON.parse(JSON.stringify(value));

function load(ns, rel) {
    const abs = path.join(ROOT, CM + rel);
    const ctx = vm.createContext({ window: { EveConstellationMap: ns }, console });
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
    return ctx.window.EveConstellationMap;
}

test('core actions publish the action wheel opener the canvas long-press calls', () => {
    const opened = [];
    const ns = load({
        _coreActionWheel: { openActionWheel: (node, x, y) => opened.push([node.id, x, y]) },
    }, 'constellation-map.core.actions.js');
    assert.equal(typeof ns._openConstellationActionWheel, 'function');
    ns._openConstellationActionWheel({ id: 'n1' }, 10, 20);
    assert.deepEqual(opened, [['n1', 10, 20]]);
});

test('detached parking draws a link node for every parked bookmark entry', () => {
    const added = [];
    const ns = load({
        _shared: {
            text: (v, d) => (v == null || String(v).trim() === '' ? d : String(v)),
            placeOnRing: (i) => ({ x: i * 10, y: i * 5 }),
            createNode: (node) => node,
            addNode: (node) => { added.push(node); return node; },
            addEdge() {},
            getLinkColor: () => '#fff',
            getLinkMeta: () => '',
        },
        _detached: {
            getDetachedEntriesForScope: () => [
                { id: 'e1', kind: 'link', link: { id: 'l1', title: 'Saved', url: 'https://a.invalid/' } },
                { id: 'e2', link: { id: 'l2', title: '' } },
            ],
        },
    }, 'constellation-map.graph.detached.js');
    ns._graphDetached.addDetachedParking({ scope: 'all' }, 0, 0, 400, 300);
    assert.deepEqual(plain(added.map((n) => [n.id, n.label, n.data.linkId, n.data.detachedRoot])), [
        ['detached_link_e1', 'Saved', 'l1', true],
        ['detached_link_e2', 'Detached Bookmark', 'l2', true],
    ]);
});
