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

function load(ns, rel, globals = {}) {
    const abs = path.join(ROOT, CM + rel);
    const ctx = vm.createContext({ window: { EveConstellationMap: ns }, console, ...globals });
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

test('DotWave density controls rebuild only when changed and dispose the replaced grid', () => {
    let density = 1;
    const ns = load({_shared:{getFxTuningValue: key=>key==='density'?density:1}}, 'constellation-map.fx.base.effect.js');
    load(ns, 'constellation-map.fx.base.js');
    load(ns, 'constellation-map.fx.effects.canvas.waveforms.js');
    class Geometry {
        constructor(){this.attributes={};this.disposals=0;}
        setAttribute(name, value){this.attributes[name]=value;}
        dispose(){this.disposals++;}
    }
    class Attribute {constructor(array,itemSize){this.array=array;this.itemSize=itemSize;}}
    class Material {constructor(options){Object.assign(this,options);this.disposals=0;}dispose(){this.disposals++;}}
    class Points {constructor(geometry,material){this.geometry=geometry;this.material=material;}}
    const THREE={BufferGeometry:Geometry,BufferAttribute:Attribute,ShaderMaterial:Material,
        Color:class{},Points,AdditiveBlending:1};
    const members=new Set();
    const scene={add(p){members.add(p);},remove(p){members.delete(p);}};
    const renderer={frames:0,disposals:0,render(){this.frames++;},dispose(){this.disposals++;}};
    const effect = new ns._fxCanvasWaveforms.DotWaveEffect();
    effect.running=true;
    effect.syncSettings?.(); // manager may update before asynchronous Three.js loading finishes
    Object.assign(effect,{THREE,scene,renderer,camera:{position:{x:0,z:162}}});
    effect.buildGrid();
    const first=effect.points, originalCount=first.geometry.attributes.scale.array.length;
    assert.equal(originalCount,58*48);
    effect.syncSettings?.();
    assert.equal(effect.points,first,'unchanged density must not recreate a GPU grid');
    density=2;
    effect.syncSettings?.();
    const second=effect.points;
    assert.notEqual(second,first,'live density control must rebuild DotWave geometry');
    assert.equal(second.geometry.attributes.scale.array.length,82*68);
    assert.equal(first.geometry.disposals,1);assert.equal(first.material.disposals,1);
    assert.deepEqual([...members],[second]);
    effect.syncSettings?.();
    assert.equal(effect.points,second);
    effect.drawFrame(1);
    assert.equal(renderer.frames,1);
    assert.ok(second.geometry.attributes.position.array.some((value,i)=>i%3===1 && value!==0));
    assert.equal(second.geometry.attributes.scale.needsUpdate,true);
    effect.dispose();effect.dispose();
    assert.equal(second.geometry.disposals,1);assert.equal(second.material.disposals,1);
    assert.equal(renderer.disposals,1);assert.equal(members.size,0);
});

test('Focus labels render cursor and search matches and follow moving nodes at a stationary cursor', () => {
    const state={labelMode:'focus',nodes:[
        {id:'near',kind:'link',label:'Near',x:100,y:100,radius:8},
        {id:'match',kind:'link',label:'Match',x:400,y:100,radius:8},
        {id:'far',kind:'link',label:'Far',x:650,y:100,radius:8}
    ],pointer:{canvasX:100,canvasY:100},transform:{tx:0,ty:0,scale:1},canvas:{width:800,height:400},
    searchState:{matches:[{id:'match'}]}};
    const ns=load({_shared:{state,LABEL_CURSOR_RADIUS:60,LABEL_FOCUS_LIMIT:10,getMapThemeRgba:()=>''},
        _renderAnchors:{getScreenPoint:n=>({x:n.x,y:n.y})}},'constellation-map.render.labels.js');
    const ctx={measureText:t=>({width:t.length*8}),beginPath(){},roundRect(){},closePath(){},fill(){},strokeText(){},fillText(){}};
    ns._renderLabels.renderLabels(ctx);
    assert.deepEqual(Array.from(state.labelHitBoxes,box=>box.node.id).sort(),['match','near']);
    state.nodes[0].x=650; state.nodes[2].x=100;
    ns._renderLabels.renderLabels(ctx);
    assert.deepEqual(Array.from(state.labelHitBoxes,box=>box.node.id).sort(),['far','match']);
    state.labelMode='off';ns._renderLabels.renderLabels(ctx);
    assert.equal(state.labelHitBoxes.length,0);
});

test('Label collision grid follows a resized viewport even when cell count is unchanged', () => {
    const state={labelMode:'auto',pointer:{canvasX:0,canvasY:0},transform:{tx:0,ty:0,scale:1},
        canvas:{width:240,height:480},searchState:{matches:[]},
        nodes:[{id:'initial',kind:'link',label:'First',x:100,y:100,radius:8}]};
    const ns=load({_shared:{state,LABEL_CURSOR_RADIUS:50,LABEL_FOCUS_LIMIT:10,getMapThemeRgba:()=>''},
        _renderAnchors:{getScreenPoint:n=>({x:n.x,y:n.y})}},'constellation-map.render.labels.js');
    const ctx={measureText:t=>({width:t.length*8}),beginPath(){},roundRect(){},closePath(){},fill(){},strokeText(){},fillText(){}};
    ns._renderLabels.renderLabels(ctx);
    state.canvas={width:480,height:240};
    state.nodes=[{id:'a',kind:'link',label:'A',x:350,y:100,radius:8},{id:'b',kind:'link',label:'B',x:354,y:100,radius:8}];
    ns._renderLabels.renderLabels(ctx);
    assert.equal(state.labelHitBoxes.length,1,'overlapping boxes in new right-hand grid columns must still collide');
});


test('Reset All immediately disposes the active FX engine, overlay and CSS layers', () => {
    const ns = {};
    load(ns, 'constellation-map.shared.state.core.js');
    load(ns, 'constellation-map.shared.state.config.js');
    load(ns, 'constellation-map.shared.state.js');
    ns._sharedHelpers = {
        text: (value, fallback) => String(value || fallback || ''),
        clamp: (value, min, max) => Math.max(min, Math.min(max, value))
    };
    load(ns, 'constellation-map.shared.controls.js');
    let draws = 0, toolbar = 0;
    ns._shared = Object.assign({}, ns._sharedState, ns._sharedControls, {
        clearStaticLocks() {}, clearPolarityOverrides() {}
    });
    ns._graph = { buildGraphData() {} };
    ns._physics = { syncMotionAnchors() {} };
    ns._render = { renderHeader() {}, renderInspector() {}, renderToolbarState() { toolbar++; }, requestDraw() { draws++; } };
    load(ns, 'constellation-map.fx.base.manager.js');
    load(ns, 'constellation-map.toolbar.handlers.js');

    const state = ns._shared.state;
    const manager = new ns._fxBaseManager.FXManager();
    const classes = new Set(), disposed = [];
    const container = {
        classList: { toggle(name, enabled) { if (enabled) classes.add(name); else classes.delete(name); } },
        style: { setProperty() {} }
    };
    manager.register('dots', class { init() {} dispose() { disposed.push('dots'); } });
    manager.register('neuralhud', class { init() {} dispose() { disposed.push('hud'); } });
    Object.assign(state, {activeWebGlFx: 'dots', fxNeuralHudEnabled: true, fxGridEnabled: true});
    ns.FX = {manager};
    manager.init(container);
    assert.equal(manager.activeEngine.name, 'dots');
    assert.equal(manager.activeOverlays.size, 1);
    assert.equal(classes.has('fx-grid-enabled'), true);

    const click = () => ns._toolbarHandlers.handleToolbarClick({
        target: { closest: selector => selector === '[data-map-toolbar]' ? {dataset: {mapToolbar: 'controls-reset'}} : null }
    });
    click();
    assert.equal(state.activeWebGlFx, 'none');
    assert.equal(state.fxNeuralHudEnabled, false);
    assert.equal(manager.activeEngine, null);
    assert.equal(manager.activeOverlays.size, 0);
    assert.equal(classes.has('fx-grid-enabled'), false);
    assert.deepEqual(disposed, ['dots', 'hud']);
    assert.equal(draws, 1);
    click();
    assert.deepEqual(disposed, ['dots', 'hud'], 'repeated reset is harmless');
});


test('a failed FX startup is disposed and the selected effect can be retried', async () => {
    const warnings = [], started = [], disposed = [];
    const state = { activeWebGlFx: 'fragile' };
    const ns = load({_shared: {state}}, 'constellation-map.fx.base.manager.js', {
        console: {warn: (...args) => warnings.push(args)}
    });
    let fail = true;
    let failSynchronously = false;
    class FragileEffect {
        init() {
            started.push(this);
            if (failSynchronously) throw new Error('synchronous startup failure');
            if (fail) return Promise.reject(new Error('asynchronous startup failure'));
        }
        dispose() { disposed.push(this); }
    }
    const manager = new ns._fxBaseManager.FXManager();
    manager.register('fragile', FragileEffect);
    manager.init({classList: {toggle() {}}, style: {setProperty() {}}});
    await Promise.resolve();
    assert.equal(manager.activeEngine, null, 'rejected startup must not hold the selected engine');
    assert.deepEqual(disposed, [started[0]]);
    assert.equal(warnings.length, 1);
    fail = false;
    failSynchronously = true;
    manager.update();
    assert.equal(manager.activeEngine, null, 'synchronous init failure must release the engine too');
    assert.deepEqual(disposed, started);
    failSynchronously = false;
    manager.update();
    assert.equal(manager.activeEngine.instance, started[2]);
    manager.dispose();
    assert.deepEqual(disposed, started, 'each attempted instance is disposed exactly once');
    assert.equal(warnings.length, 2);

    // A cancelled async startup cannot remove the replacement.
    let rejectDelayed, delayedDisposals = 0;
    manager.register('delayed', class {
        init() { return new Promise((resolve, reject) => { rejectDelayed = reject; }); }
        dispose() { delayedDisposals++; }
    });
    state.activeWebGlFx = 'delayed';
    manager.init({classList: {toggle() {}}, style: {setProperty() {}}});
    state.activeWebGlFx = 'fragile';
    manager.update();
    const replacement = manager.activeEngine;
    rejectDelayed(new Error('cancelled startup'));
    await Promise.resolve();
    assert.equal(manager.activeEngine, replacement);
    assert.equal(delayedDisposals, 1);
    assert.equal(warnings.length, 2, 'stale failure is already cancelled');
    manager.dispose();
});
