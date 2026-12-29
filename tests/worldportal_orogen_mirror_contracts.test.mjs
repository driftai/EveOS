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
