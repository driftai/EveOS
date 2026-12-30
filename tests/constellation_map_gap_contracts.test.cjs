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

test('particle effects draw complete frames and preserve cursor coordinates on the viewport edge', () => {
    const ns = load({_shared:{getFxTuningValue: () => 1, getMapThemeRgba: key => key}}, 'constellation-map.fx.base.effect.js');
    load(ns, 'constellation-map.fx.base.js');
    load(ns, 'constellation-map.fx.effects.canvas.interactive.js');
    load(ns, 'constellation-map.fx.effects.canvas.ambient.js');
    const colors = [], gradients = [], strokes = [], arcs = [];
    const ctx = {
        clearRect() {}, fillRect() {}, beginPath() {}, moveTo() {}, lineTo() {}, quadraticCurveTo() {},
        stroke() { strokes.push(this.strokeStyle); }, fill() {}, arc(x,y) { arcs.push([x,y]); },
        createRadialGradient(...args) {
            gradients.push(args);
            return {addColorStop: (offset, color) => colors.push([offset,color])};
        }
    };
    const setup = effect => Object.assign(effect, {ctx, width: 400, height: 200,
        pointer:{px:0,py:0,x:0,y:0,active:true}});
    const {LinesDotsEffect, AttractionEffect, AuraCursorEffect} = ns._fxCanvasInteractive;
    const lines = setup(new LinesDotsEffect());
    lines.particles = [
        {x:10,y:10,vx:0,vy:0,size:2}, {x:20,y:20,vx:0,vy:0,size:2}
    ];
    lines.drawFrame(0);
    assert.deepEqual(colors.filter(([offset]) => offset === 0).map(([,color]) => color), ['auraAccent','mapAccent']);
    assert.equal(arcs.length, 4);
    assert.equal(strokes.length, 1);
    assert.ok(lines.particles[0].vx < 0, 'cursor at x=0 must attract toward zero, not viewport midpoint');
    const attraction = setup(new AttractionEffect());
    attraction.trail = [];
    attraction.drawFrame(0); attraction.drawFrame(1);
    assert.equal(attraction.trail[0].x, 0);
    assert.equal(attraction.trail[0].y, 0);
    const aura = setup(new AuraCursorEffect());
    aura.orbiters = [];
    aura.drawFrame(0);
    assert.deepEqual(gradients.at(-1).slice(0,2), [0,0]);
    const memento = setup(new ns._fxCanvasAmbient.MementoEffect());
    memento.particles = [{x:10,y:10,vx:0,vy:0,trail:[]}];
    memento.drawFrame(0);
    assert.ok(memento.particles[0].vx < 0);
});
