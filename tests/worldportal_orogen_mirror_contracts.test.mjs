import test from 'node:test';
import assert from 'node:assert/strict';

const COMMIT = 'cc2662b4edd52231c4f65d8765f3ef12cd82d9b7';
const VOID = new Set(['input', 'img', 'br', 'hr']);

function makeEl(tag = 'div', id = '') {
    const attrs = new Map();
    const listeners = Object.create(null);
    const classes = new Set();
    const styleProps = Object.create(null);
    let hiddenFlag = false;
    const dataset = new Proxy(Object.create(null), {
        get(t, k) { return t[k]; },
        set(t, k, v) { t[k] = String(v); attrs.set('data-' + String(k).replace(/([A-Z])/g, '-$1').toLowerCase(), String(v)); return true; },
    });
    const el = {
        tagName: String(tag).toUpperCase(), id, width: 640, height: 360, videoWidth: 640, videoHeight: 360,
        isConnected: true, srcObject: null, textContent: '', className: '', dataset, children: [],
        parentElement: null, _listeners: listeners,
        style: { setProperty: (k, v) => { styleProps[k] = v; }, removeProperty: (k) => { delete styleProps[k]; }, _props: styleProps },
        get hidden() { return hiddenFlag; },
        set hidden(v) { hiddenFlag = !!v; if (hiddenFlag) attrs.set('hidden', ''); else attrs.delete('hidden'); },
        classList: {
            add: (...xs) => xs.forEach((c) => classes.add(c)),
            remove: (...xs) => xs.forEach((c) => classes.delete(c)),
            contains: (c) => classes.has(c),
            toggle(c, f) { const n = f === undefined ? !classes.has(c) : !!f; n ? classes.add(c) : classes.delete(c); return n; },
        },
        setAttribute(k, v) {
            const key = String(k).toLowerCase(); attrs.set(key, String(v));
            if (key === 'id') this.id = String(v);
            else if (key === 'class') { this.className = String(v); String(v).split(/\s+/).filter(Boolean).forEach((c) => classes.add(c)); }
            else if (key === 'hidden') hiddenFlag = true;
            else if (key.startsWith('data-')) dataset[key.slice(5).replace(/-([a-z0-9])/gi, (_, c) => c.toUpperCase())] = String(v);
        },
        getAttribute(k) { return attrs.get(String(k).toLowerCase()) ?? null; },
        appendChild(c) { if (c && typeof c === 'object') { c.parentElement = this; this.children.push(c); } return c; },
        remove() { if (this.parentElement) this.parentElement.children = this.parentElement.children.filter((x) => x !== this); },
        getBoundingClientRect: () => ({ left: 0, top: 0, width: 640, height: 360 }),
        getContext: () => ({ drawImage() {} }),
        play: async () => {},
        pause() {},
        closest: () => null,
        addEventListener(t, fn) { (listeners[t] = listeners[t] || []).push(fn); },
        removeEventListener(t, fn) { if (listeners[t]) listeners[t] = listeners[t].filter((x) => x !== fn); },
        dispatchEvent(ev) { for (const fn of listeners[ev?.type] || []) fn(ev); return true; },
        matches(sel) {
            const s = sel.trim();
            const tagM = s.match(/^[a-z0-9-]+/i);
            if (tagM && this.tagName !== tagM[0].toUpperCase()) return false;
            for (const m of s.matchAll(/\.([a-z0-9_-]+)/gi)) if (!classes.has(m[1])) return false;
            return true;
        },
        querySelectorAll(sel) {
            const out = [];
            const walk = (n) => { for (const c of n.children) { if (c.matches(sel)) out.push(c); walk(c); } };
            walk(this); return out;
        },
        querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
        set innerHTML(html) {
            this.children = [];
            const stack = [this];
            const re = /<(\/?)([a-z0-9-]+)([^>]*)>|([^<]+)/gi;
            let m;
            while ((m = re.exec(String(html || '')))) {
                const top = stack[stack.length - 1];
                if (m[4]) { if (m[4].trim()) top.textContent += m[4]; continue; }
                const t = m[2].toLowerCase();
                if (m[1] === '/') { if (stack.length > 1) stack.pop(); continue; }
                const node = makeEl(t);
                for (const a of (m[3] || '').matchAll(/([a-z0-9_-]+)(?:="([^"]*)")?/gi)) node.setAttribute(a[1], a[2] ?? '');
                top.appendChild(node);
                if (!VOID.has(t)) stack.push(node);
            }
        },
    };
    return el;
}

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

        // Pure view-sync & input-relay math contracts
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

        // selectOrogenRenderCanvas picks largest area canvas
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

        // 1. Reject missing context, then prepare & start with captureStream transport
        const badPrep = await mirror.prepare(null, null);
        assert.equal(badPrep.prepared, false);
        const started = await mirror.start(frame, context, { attempts: 1, interval: 1 });
        assert.equal(started.connected, true);
        assert.equal(started.transport, 'canvas-capture-stream');
        assert.equal(started.activeView, 'orogen');

        // 2. Switch back to world-portal, suspend, and start canvas-copy fallback when captureStream absent
        const portalView = mirror.selectView('world-portal');
        assert.equal(portalView.activeView, 'world-portal');
        mirror.suspend();
        delete large.captureStream;
        const fallback = await mirror.start(frame, context, { attempts: 1, interval: 1 });
        assert.equal(fallback.connected, true);
        assert.equal(fallback.transport, 'canvas-copy');

        // 3. Invalidate & destroy cleanly
        mirror.destroy();
        assert.equal(mirror.getState().connected, false);
        assert.ok(stoppedTracks >= 1);
    } finally {
        Object.assign(globalThis, saved);
    }
});
