import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { wireControlPanel } from '../outer/orogen/js/control-panel.js';
import { detailFromSlider, detailWarningLevel, shouldSkipClimateForDetail } from '../outer/orogen/js/detail-scale.js';

test('detail warning bands and automatic climate cutoff keep their strict boundaries', () => {
    assert.equal(detailFromSlider(0), 5000);
    assert.equal(detailFromSlider(1000), 2560000);
    for (const [touch, orange, red] of [[false, 640000, 1280000], [true, 200000, 500000]]) {
        assert.equal(detailWarningLevel(orange, touch), '');
        assert.equal(detailWarningLevel(orange + 1, touch), 'orange');
        assert.equal(detailWarningLevel(red, touch), 'orange');
        assert.equal(detailWarningLevel(red + 1, touch), 'red');
    }
    assert.equal(shouldSkipClimateForDetail(300000), false);
    assert.equal(shouldSkipClimateForDetail(300001), true);
});

function fixture(test, width) {
    const classes = new Set();
    const handlers = new Map();
    const node = name => ({
        addEventListener(event, fn) { handlers.set(name + ':' + event, fn); },
        offsetHeight: 380,
        style: {},
        setPointerCapture() {},
        releasePointerCapture() {},
        classList: {
            add: value => classes.add(value),
            remove: value => classes.delete(value),
            contains: value => classes.has(value),
            toggle(value) {
                if (classes.delete(value)) return false;
                classes.add(value);
                return true;
            }
        }
    });
    const panel = node('panel'), toggle = node('toggle'), handle = node('handle');
    let frame;
    for (const [key, value] of Object.entries({
        window: { innerWidth: width },
        document: { getElementById: key => ({ sidebarToggle: toggle, ui: panel, sheetHandle: handle })[key] },
        getComputedStyle: () => ({ transform: panel.style.transform || 'none' }),
        DOMMatrix: class { constructor(transform) { this.m42 = Number.parseFloat(transform.slice(11)) || 0; } },
        requestAnimationFrame: fn => { frame = fn; return 1; },
        cancelAnimationFrame: () => { frame = undefined; }
    })) {
        const descriptor = Object.getOwnPropertyDescriptor(globalThis, key);
        Object.defineProperty(globalThis, key, { configurable: true, writable: true, value });
        test.after(() => descriptor ? Object.defineProperty(globalThis, key, descriptor) : delete globalThis[key]);
    }
    return {
        panel, toggle, classes, emit(key, event = {}) { handlers.get(key)({ preventDefault() {}, ...event }); },
        flush() { const callback = frame; frame = undefined; callback?.(); }
    };
}

test('Generate and Import each wire the shared panel once and keep separate entry points', () => {
    for (const [page, module] of [['index', 'main'], ['import', 'import-main']]) {
        const root = new URL('../outer/orogen/', import.meta.url);
        const html = readFileSync(new URL(page + '.html', root), 'utf8');
        const source = readFileSync(new URL('js/' + module + '.js', root), 'utf8');
        assert.ok(html.includes('src="js/' + module + '.js"'));
        const imported = source.match(/import\s*\{([^}]+)\}\s*from '\.\/control-panel\.js'/)?.[1];
        assert.ok(imported?.split(',').some(name => name.trim() === 'wireControlPanel'));
        assert.equal([...source.matchAll(/wireControlPanel\(\)/g)].length, 1);
    }
});

test('desktop toggle updates its label without mobile collapse', t => {
    const ui = fixture(t, 900);
    const collapseOnMobile = wireControlPanel();
    collapseOnMobile();
    assert.equal(ui.classes.has('collapsed'), false);
    ui.emit('toggle:click');
    assert.equal(ui.toggle.title, 'Show panel');
    assert.equal(ui.classes.has('collapsed'), true);
    ui.emit('toggle:click');
    assert.equal(ui.toggle.title, 'Collapse panel');
    assert.equal(ui.classes.has('collapsed'), false);
});

test('mobile sheet starts collapsed, handles tap and clears a cancelled drag', t => {
    const ui = fixture(t, 600);
    const collapseOnMobile = wireControlPanel();
    assert.equal(ui.classes.has('collapsed'), true);
    ui.emit('handle:click');
    assert.equal(ui.classes.has('collapsed'), false);
    ui.emit('handle:pointerdown', { pointerId: 1, clientY: 100 });
    ui.emit('handle:pointermove', { pointerId: 1, clientY: 150 });
    ui.flush();
    assert.equal(ui.panel.style.transform, 'translateY(50px)');
    ui.emit('handle:pointercancel', { pointerId: 1 });
    assert.equal(ui.panel.style.transform, '');
    assert.equal(ui.classes.has('dragging'), false);
    collapseOnMobile();
    assert.equal(ui.classes.has('collapsed'), true);
});

test('land-only evidence synthesis respects the selected layer trust and status', async () => {
    const { createEvidenceAssimilationController } = await import('../assets/js/refinement/evidence-assimilation-controller.js');
    const { setEvidenceProfile } = await import('../assets/js/refinement/evidence-profile.js');
    const { createLayerRecord, upsertLayer } = await import('../assets/js/world/world-layer-store.js');
    const world = { id: 'fixture', name: 'Fixture', assets: {} };
    const blob = new Blob(['test']);
    for (const [id, type, canonical] of [['base', 'visual-map', true], ['mask', 'binary-land-mask', true], ['evidence', 'satellite', false]]) {
        upsertLayer(world, createLayerRecord({ id, type, blob, isCanonical: canonical }));
    }
    const selected = world.assets.layers.find(layer => layer.id === 'evidence');
    const handlers = new Map(), controls = {};
    const view = new Proxy(controls, { get(target, key) {
        return target[key] ||= { value: '', addEventListener(event, fn) { handlers.set(`${key}:${event}`, fn); } };
    }});
    view.compareB.value = 'evidence'; view.coastlineMask.value = 'mask';
    const calls = [];
    createEvidenceAssimilationController({ portal: { getActiveRecord: () => world, getActiveWorld: () => world }, view,
        commands: { async synthesizeVisual(options) { calls.push(options); return { generatedVisualLayerId: 'result' }; } },
        runTask: (_, task) => task(), setStatus() {}, refreshLab() {}, getActiveSessionId: () => null });
    const build = handlers.get('buildLandOnlyVisual:click');
    setEvidenceProfile(selected, { status: 'provisional', trust: { visual: 0.4 } });
    await build(); assert.equal(calls[0].landInfluence, 0.4);
    for (const [status, visual] of [['provisional', 0], ['rejected', 0.9], ['archived', 0.9]]) {
        setEvidenceProfile(selected, { status, trust: { visual } });
        await assert.rejects(build(), /trusted visual evidence/i);
    }
    assert.equal(calls.length, 1, 'excluded evidence must never invoke synthesis');
});

test('manual Lab image intake rolls back when its active world changes during decode', async t => {
    const { createOrogenLabSessionActions } = await import('../assets/js/refinement/orogen-lab-session-actions.js');
    const { ensureLayerAssets } = await import('../assets/js/world/world-layer-store.js');
    const { createHeightmapOperationGuard } = await import('../assets/js/heightmap/heightmap-forge-operation-guard.js');
    const a = {id:'a', name:'A', assets:{}}, b = {id:'b', name:'B', assets:{}};
    ensureLayerAssets(a); ensureLayerAssets(b);
    let active = a, release, session, flushes = 0;
    const guard = createHeightmapOperationGuard({ getWorldId: () => active.id });
    let ticket;
    for (const [key, value] of Object.entries({
        createImageBitmap: () => new Promise(resolve => { release = resolve; }),
        document: { createElement: () => ({ getContext: () => ({ drawImage() {}, getImageData: () => ({data:new Uint8ClampedArray(4)}) }) }) }
    })) {
        const before = Object.getOwnPropertyDescriptor(globalThis,key);
        Object.defineProperty(globalThis,key,{configurable:true,writable:true,value});
        t.after(() => before ? Object.defineProperty(globalThis,key,before) : delete globalThis[key]);
    }
    const view = Object.fromEntries(['files','sessionName','sourceVersion','sessionNotes'].map(key => [key,{value:''}]));
    const actions = createOrogenLabSessionActions({record:()=>active,view,engine:{analyze:async()=>({})},
        autosave:{flush:async()=>{flushes++;}},setStatus(){},refresh(){},setActiveSession:id=>{session=id;},
        runTask:(_,task)=>{ticket=guard.begin('lab-task');return task();}, assertTaskWorld:()=>guard.assertCurrent(ticket)});
    const file = new File(['synthetic'], 'mask.png', {type:'image/png'});
    const pending = actions.importFiles([file]);
    active=b; guard.advanceWorld(); active=a; guard.advanceWorld();
    release({width:1,height:1,close(){}});
    await assert.rejects(pending,/active world changed/i);
    assert.equal(a.assets.layers.length,0); assert.equal(a.assets.analysisSessions.length,0);
    assert.equal(b.assets.layers.length,0); assert.equal(flushes,0); assert.equal(session,undefined);
    const valid = actions.importFiles([file]); release({width:1,height:1,close(){}});
    const result = await valid;
    assert.equal(a.assets.layers.length,1); assert.equal(session,result.session.id); assert.equal(flushes,1);
});

test('world-switch checkpoint awaits the queued save of the original world', async t => {
    const { createWorldAutosave } = await import('../assets/js/world/world-autosave.js');
    const a = {id:'a', name:'A', revision:1}, b = {id:'b', name:'B', revision:1};
    let active = a, releases = [], writes = [], timers = new Map(), seq = 0, autosave;
    t.after(()=>autosave?.destroy());
    for (const [key,value] of Object.entries({window:{dispatchEvent(){},setTimeout(fn){timers.set(++seq,fn);return seq;},clearTimeout(id){timers.delete(id);}},document:{addEventListener(){},removeEventListener(){}}})) {
        const before=Object.getOwnPropertyDescriptor(globalThis,key);Object.defineProperty(globalThis,key,{configurable:true,writable:true,value});
        t.after(()=>before?Object.defineProperty(globalThis,key,before):delete globalThis[key]);
    }
    const portal={getActiveRecord:()=>active,getActiveWorld:()=>active,updateActiveViewState(){},
        saveActiveWorld(){const target=active;writes.push([target.id,target.revision]);return new Promise(resolve=>releases.push(()=>resolve(target)));}};
    autosave=createWorldAutosave({portal,state:{}});
    const first=autosave.flush('First edit'); a.revision=2;
    let completed=false; const checkpoint=autosave.flush('World switch checkpoint').then(()=>{completed=true;active=b;});
    const coalesced=autosave.flush("Concurrent checkpoint");
    releases.shift()(); await first; await new Promise(resolve=>setImmediate(resolve));
    assert.equal(completed,false,'the checkpoint must not resolve on the stale first save');
    assert.deepEqual(writes,[['a',1],['a',2]]);
    releases.shift()(); await Promise.all([checkpoint,coalesced]);
    assert.equal(active,b); assert.equal(timers.size,0,'nothing should be deferred to B');
    assert.deepEqual(writes,[['a',1],['a',2]]);
    autosave.schedule("B delayed update");
    const delayed=[...timers.values()][0]; timers.clear(); active=a; delayed();
    assert.equal(writes.length,2,"an old timer must not save a newly active world");
});
