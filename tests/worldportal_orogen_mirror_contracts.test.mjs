import test from 'node:test';
import assert from 'node:assert/strict';
import miniDom from './helpers/mini_dom_harness.cjs';

const { makeMiniEl: makeEl } = miniDom;
const COMMIT = 'cc2662b4edd52231c4f65d8765f3ef12cd82d9b7';

test('World-Portal orogen-planet-mirror selects canvas, prepares exact origin/revision, starts stream & canvas fallback, syncs views, and cleans up', async () => {
    const saved = {
        window: globalThis.window, document: globalThis.document, location: globalThis.location,
        requestAnimationFrame: globalThis.requestAnimationFrame, cancelAnimationFrame: globalThis.cancelAnimationFrame,
    };

    try {
        const viewport = makeEl('div', 'viewport');
        const body = makeEl('body');
        const stateChanges = [];
        const spinPauses = [];
        const appliedPortalViews = [];

        globalThis.requestAnimationFrame = () => 1;
        globalThis.cancelAnimationFrame = () => {};
        globalThis.document = {
            body,
            createElement: (tag) => makeEl(tag),
            getElementById: (id) => (id === 'viewport' ? viewport : null),
            addEventListener() {}, removeEventListener() {},
        };
        globalThis.location = { origin: 'http://127.0.0.1:8766', href: 'http://127.0.0.1:8766/world-portal.html' };
        globalThis.window = {
            location: globalThis.location,
            setTimeout: (fn) => { fn(); return 1; },
            clearTimeout() {},
            requestAnimationFrame: (fn) => { fn(); return 1; },
            cancelAnimationFrame() {},
            addEventListener() {}, removeEventListener() {},
        };

        const { selectOrogenRenderCanvas, createOrogenPlanetMirror } = await import(
            '../tools/World-Book/tools/World-Portal/assets/js/outer/orogen-planet-mirror.js'
        );
        const {
            normalizePlanetDirection, directionToOrogenSpherical, orogenSphericalToDirection,
            advanceOrogenViewDirection, planOrogenViewAlignment,
        } = await import('../tools/World-Book/tools/World-Portal/assets/js/outer/orogen-view-sync.js');
        const {
            computeContainedMediaRect, mapMirrorPoint, advanceOrogenPinch,
        } = await import('../tools/World-Book/tools/World-Portal/assets/js/outer/orogen-mirror-input-relay.js');

        const dir = normalizePlanetDirection([0, 1, 1]);
        const sph = directionToOrogenSpherical(dir);
        const roundTrip = orogenSphericalToDirection(sph);
        assert.ok(Math.abs(roundTrip[1] - dir[1]) < 1e-6);
        const advanced = advanceOrogenViewDirection(dir, 20, -10, 400);
        assert.equal(advanced.length, 3);
        const plan = planOrogenViewAlignment(dir, advanced, 400);
        assert.ok(plan.moves.length >= 1);
        const rect = computeContainedMediaRect({ left: 0, top: 0, width: 800, height: 400 }, 400, 400);
        assert.equal(rect.width, 400);
        assert.ok(mapMirrorPoint({ clientX: 400, clientY: 200 }, rect, { left: 0, top: 0, width: 400, height: 400 }));
        assert.ok(advanceOrogenPinch(100, 130).wheelDeltas.length >= 1);

        const small = { width: 100, height: 100 };
        const large = makeEl('canvas'); large.width = 640; large.height = 360;
        assert.equal(selectOrogenRenderCanvas({ querySelectorAll: () => [small, large] }), large);

        const mirror = createOrogenPlanetMirror({
            viewport,
            sceneApi: {
                getPlanetViewState: () => ({ centerDirection: [0, 0.1414213562373095, 0.9899494936611665] }),
                applyPlanetViewState: (v) => { appliedPortalViews.push(v); return true; },
                setSpinPauseReason: (reason, paused) => spinPauses.push({ reason, paused }),
            },
            onStateChange: (s) => stateChanges.push(s),
        });

        const context = {
            worldKey: 'w1', worldName: 'Terra', revision: 3, syncToken: 'tok-1',
            handoffId: 'h-1', toolId: 'orogen', sourceCommit: COMMIT,
        };
        const frameUrl = `http://127.0.0.1:8766/outer/orogen/import.html?wpWorldKey=w1&wpWorldName=Terra&wpSyncRevision=3&wpSyncToken=tok-1&wpHandoffId=h-1&wpToolId=orogen&wpSourceCommit=${COMMIT}`;
        const wrapper = makeEl('div');
        let stoppedTracks = 0;
        large.captureStream = () => ({ getVideoTracks: () => [{ stop: () => { stoppedTracks += 1; } }], getTracks: () => [{ stop: () => { stoppedTracks += 1; } }] });

        function FakeMouseEvent(type, init) { this.type = type; Object.assign(this, init || {}); }
        function FakeWheelEvent(type, init) { this.type = type; Object.assign(this, init || {}); }
        const frameDoc = { querySelectorAll: (s) => (s === 'canvas' ? [large] : []), addEventListener() {}, removeEventListener() {} };
        large.ownerDocument = frameDoc;
        const frame = {
            src: frameUrl,
            parentElement: wrapper,
            contentDocument: frameDoc,
            contentWindow: {
                location: { href: frameUrl },
                Event: function FakeEv(t) { this.type = t; },
                PointerEvent: FakeMouseEvent,
                MouseEvent: FakeMouseEvent,
                WheelEvent: FakeWheelEvent,
                dispatchEvent() {},
                addEventListener() {}, removeEventListener() {},
            },
        };

        const badPrep = await mirror.prepare(null, null);
        assert.equal(badPrep.prepared, false);
        const started = await mirror.start(frame, context, { attempts: 1, interval: 1 });
        assert.equal(started.connected, true);
        assert.equal(started.transport, 'canvas-capture-stream');
        assert.equal(started.activeView, 'orogen');

        const portalView = mirror.selectView('world-portal');
        assert.equal(portalView.activeView, 'world-portal');
        mirror.suspend();
        delete large.captureStream;
        const fallback = await mirror.start(frame, context, { attempts: 1, interval: 1 });
        assert.equal(fallback.connected, true);
        assert.equal(fallback.transport, 'canvas-copy');

        mirror.destroy();
        assert.equal(mirror.getState().connected, false);
        assert.ok(stoppedTracks >= 1);
    } finally {
        Object.assign(globalThis, saved);
    }
});

test('World-Portal refinement binds Orogen returns to the exported baseline and gates plan acceptance', async () => {
    const saved = { window: globalThis.window, document: globalThis.document };
    const body = makeEl('body');
    const byId = id => body.querySelector('#' + id);
    globalThis.document = { body, createElement: tag => makeEl(tag), getElementById: byId };
    globalThis.window = new EventTarget();
    try {
        const { createRefinementMissionMode } = await import(
            '../tools/World-Book/tools/World-Portal/assets/js/mission/refinement-mission-controller.js'
        );
        const world = { id: 'w1', name: 'Atlas', builtin: true };
        const record = { id: world.id, name: world.name };
        const saves = [], imports = [], selections = [], contexts = [];
        const baseline = { maskLayerId: 'mask', heightmapLayerId: 'height' };
        const exported = {
            generatedOutputLayerIds: { heightmapLayerId: 'sent-height' },
            files: { mask: { sha256: 'mask-digest', width: 12, height: 8 }, heightmap: { sha256: 'height-digest' } },
        };
        const session = { id: 'return-1', name: 'Return' };
        const layer = (id, type, extra = {}) => ({ id, name: id, type, width: 12, height: 8, ...extra });
        const mission = createRefinementMissionMode({
            portal: { getActiveRecord: () => record, getActiveWorld: () => world, activeWorldId: world.id },
            autosave: { flush: reason => saves.push(reason), schedule: reason => saves.push(reason) },
            orogenLab: {
                exportInputSet(options) {
                    assert.deepEqual(options, baseline);
                    return exported;
                },
                importSessionFiles(files, options) {
                    imports.push({ files, options });
                    const layers = [layer('returned', 'orogen-land-mask', { sessionId: session.id, width: 11 })];
                    record.assets.layers.push(...layers);
                    return { session, layers };
                },
                engine: {
                    async analyze(layer) {
                        return layer.id === 'returned' ? { anomalyFlags: ['uncertain coastline'] } : { relief: 42 };
                    },
                    compareAnalysis: (a, b) => {
                        assert.deepEqual([a.id, b.id], ['mask', 'returned']);
                        assert.deepEqual([a.analysis.relief, b.analysis.anomalyFlags], [42, ['uncertain coastline']]);
                        return { intersectionOverUnion: 0.75, pixelAgreement: 0.9 };
                    },
                },
                selectLayers: selection => selections.push(selection),
            },
            eveGuided: {
                setAccuracy: profile => assert.equal(profile, 'balanced'),
                exportContext(options) {
                    contexts.push(options);
                    return { manifest: { contextHash: 'review-1', accuracyProfile: 'balanced' } };
                },
            },
        });
        await assert.rejects(mission.createMission(), /custom world/);
        assert.equal(mission.getActiveMission(), null);
        world.builtin = false;
        const active = await mission.createMission();
        await assert.rejects(mission.exportBaseline(), /canonical mask and heightmap/);
        await assert.rejects(mission.askEve(), /compare Orogen results first/);
        assert.equal(active.passes.length, 0);
        record.assets.layers.push(layer('mask', 'binary-land-mask'), layer('height', 'procedural-heightmap'),
            layer('other', 'satellite', { sessionId: 'unrelated' }));
        record.assets.canonical = { ...baseline };
        await mission.exportBaseline();
        mission.open();
        const action = () => byId('missionPrimaryAction').dataset.action;
        assert.equal(action(), 'import-results');
        assert.deepEqual(active.checkpoints.at(-1).export, exported);
        await assert.rejects(mission.importResults([{ name: 'unknown.png' }]), /role confidence/);
        assert.equal(imports.length, 0);
        const files = [{ name: 'land-mask.png' }];
        await mission.importResults(files);
        const pass = active.passes[0];
        assert.deepEqual(imports[0].files, files);
        const opts = imports[0].options;
        assert.deepEqual([opts.missionId, opts.missionPassId, opts.expectedBaselineId], [active.id, pass.id, 'sent-height']);
        assert.deepEqual(opts.expectedBaseline, { maskSha256: 'mask-digest', heightmapSha256: 'height-digest', width: 12, height: 8 });
        assert.equal(session.status, 'needs-review');
        assert.deepEqual(pass.comparison.anomalies[0], {
            layerId: 'returned', layerName: 'returned', issue: 'uncertain coastline',
        });
        assert.match(pass.comparison.anomalies[1].issue, /dimensions/);
        assert.deepEqual(pass.importedSessionIds, [session.id]);
        assert.deepEqual(selections, [{ layerAId: 'mask', layerBId: 'returned', coastlineMaskLayerId: 'mask' }]);
        await mission.askEve();
        assert.deepEqual(contexts[0].selectedLayerIds, ['mask', 'height', 'returned']);
        assert.equal(pass.eveContext.hash, 'review-1');
        assert.equal(pass.status, 'waiting-eve-review');

        const emit = (key, detail) => window.dispatchEvent(new CustomEvent('world-portal-state-change', {
            detail: { key, value: world.id, ...detail },
        }));
        emit('evePlanReviewed', { validation: { valid: false } });
        assert.equal(action(), 'import-plan');
        emit('evePlanReviewed', { validation: { valid: true, requiresConfirmation: true }, plan: { title: 'Adjust coast' } });
        assert.equal(action(), 'confirm');
        assert.equal(pass.evePlan.title, 'Adjust coast');
        assert.equal(pass.status, 'waiting-eve-review');
        emit('evePlanPaused', { result: { pendingDecision: { id: 'coast' } } });
        assert.equal(action(), 'review-candidates');
        assert.equal(active.pendingDecision.id, 'coast');
        record.assets.canonical.maskLayerId = 'returned';
        emit('evePlanApplied', { execution: { id: 'approved-1' } });
        assert.equal(action(), 'build-next');
        assert.equal(pass.status, 'accepted');
        assert.deepEqual(pass.acceptedLayerIds, ['returned', 'height']);
        assert.equal(active.checkpoints.at(-1).canonical.maskLayerId, 'returned');
        assert.equal(active.checkpoints.at(-1).executionId, 'approved-1');
        assert.equal(saves.at(-1), 'Mission Eve plan applied');
    } finally {
        Object.assign(globalThis, saved);
    }
});

test('World-Portal resumes candidate review without regenerating or exporting an unselected Orogen input', async () => {
    const { createMissionOrchestrator } = await import(
        '../tools/World-Book/tools/World-Portal/assets/js/mission/eve-mission-orchestrator.js'
    );
    const layer = (id, type) => ({ id, type, width: 12, height: 8 });
    const layers = [layer('vis', 'visual-map'), layer('mask', 'binary-land-mask'), layer('height', 'procedural-heightmap'),
        layer('coast', 'orogen-land-mask'), layer('peaks', 'orogen-land-heightmap'), layer('other', 'orogen-land-mask')];
    const original = { visualLayerId: 'vis', maskLayerId: 'mask', heightmapLayerId: 'height' };
    const session = { id: 'run', outputLayerIds: ['coast', 'vis', 'peaks', 'deleted'] };
    const record = { id: 'a', name: 'Atlas', assets: { layers, canonical: { ...original }, analysisSessions: [session] } };
    const builds = [], finalized = [], exports = [], saves = [];
    const orchestrator = createMissionOrchestrator({
        portal: { getActiveRecord: () => record, getActiveWorld: () => record },
        autosave: { flush: reason => saves.push(reason) },
        orogenLab: {
            commands: {
                buildEvidenceNextPass(inputs) {
                    const n = builds.push(inputs);
                    layers.push(layer('m' + n, 'repaired-mask'), layer('h' + n, 'composite-heightmap'));
                    return { generatedMaskLayerId: 'm' + n, generatedHeightmapLayerId: 'h' + n };
                },
            },
            engine: { compareAnalysis: (a, b) => [a.id, b.id] },
            finalizeInput(options) {
                finalized.push(options);
                return { finalMaskLayerId: 'final-m', finalHeightmapLayerId: 'final-h',
                    width: 24, height: 16, settings: { coastFloor: 4 }, validation: { valid: true } };
            },
            exportInputSet(options) {
                exports.push(options);
                return { generatedOutputLayerIds: { heightmapLayerId: 'manifest-h' } };
            },
        },
    });
    const { missionId } = await orchestrator.ensure({ planId: 'plan' });
    const active = orchestrator.getActiveMission();
    record.assets.activeRefinementMissionId = null;
    const resumed = await orchestrator.ensure({ planId: 'plan' });
    assert.deepEqual([resumed.created, resumed.missionId, record.assets.refinementMissions.length], [false, missionId, 1]);
    const { passId } = await orchestrator.startPass({ missionId });
    const run = { missionId, sessionId: session.id };
    await assert.rejects(orchestrator.attachOrogenSession({ missionId, sessionId: 'missing' }), /unavailable/);
    await orchestrator.attachOrogenSession(run);
    await orchestrator.attachOrogenSession(run);
    assert.deepEqual(active.importedSessionIds, ['run']);
    assert.deepEqual(active.passes[0].importedSessionIds, ['run']);
    assert.equal(session.missionPassId, passId);

    layers[1].analysis = { exactBlackShare: 0.2, exactWhiteShare: 0.7 };
    const blocked = await orchestrator.prepareNextOrogenInput(run);
    assert.equal(blocked.pauseForReview, true);
    assert.equal(blocked.pendingDecision.type, 'prerequisite-repair');
    assert.deepEqual(blocked.prerequisites.issues.map(issue => issue.code), ['canonical-mask-not-binary']);
    assert.equal(builds.length, 0);
    layers[1].analysis.exactWhiteShare = 0.8;
    const review = await orchestrator.prepareNextOrogenInput(run);
    assert.equal(review.pauseForReview, true);
    assert.equal(review.pendingDecision.type, 'candidate-selection');
    assert.ok(review.resumeToken);
    assert.equal(review.candidateIds.length, 3);
    assert.deepEqual(review.comparison.candidates[1].comparedToClean, { mask: ['m1', 'm2'], heightmap: ['h1', 'h2'] });
    for (const build of builds) {
        assert.deepEqual(build.maskEvidenceLayerIds, ['coast']);
        assert.deepEqual(build.heightEvidenceLayerIds, ['peaks']);
        assert.deepEqual([build.missionId, build.missionPassId], [missionId, passId]);
    }
    const retry = await orchestrator.prepareNextOrogenInput(run);
    assert.equal(retry.resumeToken, review.resumeToken);
    assert.equal(builds.length, 3);
    await assert.rejects(orchestrator.selectCandidate({ missionId, candidateId: 'missing' }), /unavailable/);
    assert.equal(active.selectedCandidateId, null);
    const candidateId = review.candidateIds[1];
    await orchestrator.selectCandidate({ missionId, candidateId });
        assert.equal(active.pendingDecision.candidateSetId, review.candidateSetId);
        assert.equal(active.pendingDecision.selectedCandidateId, candidateId);
        assert.ok(Number.isFinite(Date.parse(active.pendingDecision.resolvedAt)));
    const preview = await orchestrator.prepareNextOrogenInput({ ...run, dryRun: true });
    assert.deepEqual([preview.selectedMaskLayerId, preview.selectedHeightmapLayerId], ['m2', 'h2']);
    assert.deepEqual([finalized.length, exports.length], [0, 0]);
    assert.equal(active.resumeToken, review.resumeToken);
    const result = await orchestrator.prepareNextOrogenInput({ ...run, outputWidth: 24, outputHeight: 16, coastFloor: 0 });
    const limits = { outputWidth: 24, outputHeight: 16, strictBinaryMask: true, requireMatchingLandSupport: true };
    assert.deepEqual(finalized, [{ ...limits, maskLayerId: 'm2', heightmapLayerId: 'h2', coastFloor: 0 }]);
    assert.deepEqual(exports, [{ ...limits, maskLayerId: 'final-m', heightmapLayerId: 'final-h', coastFloor: 4 }]);
    assert.equal(result.exportManifestId, 'manifest-h');
    assert.equal(active.stage, 'awaiting-orogen');
    assert.deepEqual([active.pendingDecision, active.resumeToken], [null, null]);
    assert.deepEqual(active.passes[0].acceptedLayerIds, ['final-m', 'final-h']);
    assert.deepEqual(record.assets.canonical, original);
    assert.equal(saves.at(-1), 'Mission next Orogen input prepared');
});
test('World-Portal frame navigation clears stale sync authority and ignores retired frame loads', async () => {
    const saved = { window: globalThis.window, document: globalThis.document };
    try {
        const base = 'http://127.0.0.1:8766/';
        globalThis.window = { location: new URL(base) };
        let actual = 'about:blank', inaccessible = false, callback;
        const element = {
            src: '', setAttribute() {}, remove() {},
            addEventListener(type, cb) { if (type === 'load') callback = cb; },
            contentWindow: { get location() {
                if (inaccessible) throw new Error('cross-origin');
                return { href: actual };
            } },
        };
        globalThis.document = { createElement: () => element };
        const { createOuterToolFrame, matchOuterToolFrameContext } = await import(
            '../tools/World-Book/tools/World-Portal/assets/js/outer/outer-tool-frame.js'
        );
        const ctx = { worldKey: 'a', worldName: 'A', revision: 3, syncToken: 'token',
            handoffId: 'handoff', toolId: 'orogen', sourceCommit: COMMIT };
        const frame = createOuterToolFrame();
        frame.load('orogen', 'outer/orogen/import.html', { context: ctx });
        callback(); // Initial about:blank before the requested page completes.
        assert.equal(frame.getState().loading, true);
        actual = element.src; callback();
        assert.equal(matchOuterToolFrameContext(frame.getState(), ctx, base), ctx);
        inaccessible = true; callback();
        assert.equal(matchOuterToolFrameContext(frame.getState(), ctx, base), null);
        assert.equal(frame.getState().sourceUrl, null);
        inaccessible = false; actual = element.src; callback();
        assert.equal(matchOuterToolFrameContext(frame.getState(), ctx, base), ctx);
        actual = 'about:blank'; callback();
        assert.equal(matchOuterToolFrameContext(frame.getState(), ctx, base), null);
        frame.destroy();
        const state = frame.getState(); callback();
        assert.deepEqual(frame.getState(), state);
    } finally {
        Object.assign(globalThis, saved);
    }
});
test('World-Portal Orogen commands cannot write an old world result into the newly active world', async () => {
    const { createOrogenCommandService } = await import('../tools/World-Book/tools/World-Portal/assets/js/refinement/orogen-command-service.js');
    const { createLayerRecord, upsertLayer } = await import('../tools/World-Book/tools/World-Portal/assets/js/world/world-layer-store.js');
    const blob = new Blob(['fixture'], {type:'image/png'});
    const makeWorld = id => {
        const world={id,name:id,assets:{}};
        for(const layerId of ['mask-a','mask-b']) upsertLayer(world,createLayerRecord({id:layerId,blob,type:'binary-land-mask'}));
        return world;
    };
    const a=makeWorld('world-a'), b=makeWorld('world-b');
    let active=a, releaseMerge, releaseBlob, flushes=0;
    const result={type:'repaired-mask',width:2,height:1,analysis:{}};
    const engine={mergeMasks:()=>new Promise(resolve=>{releaseMerge=resolve;}), resultToBlob:async()=>blob};
    const service=createOrogenCommandService({portal:{getActiveRecord:()=>active,getActiveWorld:()=>active},
        engine,autosave:{flush:async()=>{flushes++;}}});
    const pending=service.mergeMasks({layerAId:'mask-a',layerBId:'mask-b'});
    active=b; releaseMerge(result);
    await assert.rejects(pending,/active world changed/i);
    assert.equal(a.assets.layers.length,2);
    assert.equal(b.assets.layers.length,2);
    assert.equal(flushes,0);
    active=a; engine.mergeMasks=async()=>result; engine.resultToBlob=()=>new Promise(resolve=>{releaseBlob=resolve;});
    const encoding=service.mergeMasks({layerAId:'mask-a',layerBId:'mask-b'});
    await new Promise(r=>setImmediate(r)); active=b; releaseBlob(blob);
    await assert.rejects(encoding,/active world changed/i);
    assert.equal(b.assets.layers.length,2);
    active=a; engine.resultToBlob=async()=>blob;
    const saved=await service.mergeMasks({layerAId:'mask-a',layerBId:'mask-b'});
    const output=a.assets.layers.find(layer=>layer.id===saved.generatedLayerId);
    assert.deepEqual(output.parentLayerIds,['mask-a','mask-b']);
    assert.equal(b.assets.layers.length,2);
    assert.equal(flushes,1);
});
test('World-Portal Lab does not surface an old-world provisional candidate after switching', async () => {
    const previous={window:globalThis.window,document:globalThis.document,Worker:globalThis.Worker,console:globalThis.console};
    const body=makeEl('body'), listeners=new Map(), errors=[];globalThis.console={...console,error:e=>errors.push(e)};
    globalThis.document={body,getElementById:id=>body.querySelector('#'+id),createElement:tag=>{
        const el=makeEl(tag), setter=Object.getOwnPropertyDescriptor(el,'innerHTML').set;
        Object.defineProperty(el,'innerHTML',{set(html){setter.call(el,html);for(const control of el.querySelectorAll('select'))
            Object.defineProperty(control,'selectedOptions',{get:()=>control.options.filter(o=>o.value===control.value)});}});return el;
    }};
    globalThis.window={addEventListener:(k,fn)=>listeners.set(k,fn),removeEventListener:k=>listeners.delete(k)};
    globalThis.Worker=class { terminate(){} };
    let lab;
    try {
        const { createOrogenLab }=await import('../tools/World-Book/tools/World-Portal/assets/js/refinement/orogen-lab-controller.js');
        const { createLayerRecord,upsertLayer }=await import('../tools/World-Book/tools/World-Portal/assets/js/world/world-layer-store.js');
        const { WORLD_PORTAL_STATE_EVENT }=await import('../tools/World-Book/tools/World-Portal/assets/js/world/world-events.js');
        const blob=new Blob(['fixture'],{type:'image/png'}), makeWorld=id=>{const r={id,name:id,assets:{}};
            for(const layerId of ['a','b'])upsertLayer(r,createLayerRecord({id:layerId,type:'binary-land-mask',blob,analysis:{},analysisVersion:'2.0.0',metadata:{imageContainer:{}}}));return r;};
        const a=makeWorld('a'), b=makeWorld('b');let active=a, release;
        const portal={getActiveRecord:()=>active,getActiveWorld:()=>active,get activeWorldId(){return active.id;}};
        lab=createOrogenLab({portal,state:{},sceneApi:{},autosave:{schedule(){},async flush(){}}});
        Object.assign(lab.engine,{renderCompare:async()=>{},analyze:async()=>({}),compareAnalysis:async()=>null,drawResult(){},mergeMasks:()=>new Promise(r=>{release=r;})});
        lab.open();
        body.querySelector('#compareLayerA').value='a';body.querySelector('#compareLayerB').value='b';
        body.querySelector('#buildMaskMerge').click();
        active=b;listeners.get(WORLD_PORTAL_STATE_EVENT)({detail:{key:'activeWorldId'}});
        release({width:2,height:1,type:'repaired-mask',gray:new Uint8Array([255,0])});
        await new Promise(r=>setImmediate(r));
        assert.equal(body.querySelector('#orogenResultShell').hidden,true,'old world must not create a new result in B');
        body.querySelector('#saveProvisionalLayer').click();await new Promise(r=>setImmediate(r));
        assert.equal(b.assets.layers.length,2);assert.equal(errors.length,1);assert.match(errors[0].message,/Generate a refinement result first/);
    } finally {lab?.destroy();Object.assign(globalThis,previous);}
});
