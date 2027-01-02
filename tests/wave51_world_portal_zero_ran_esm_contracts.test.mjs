/* Wave 51 zero-ran World Portal ESM contracts: settings-store, country-detail-overlay, and orogen-input-finalizer. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { createSettingsStore } from '../tools/World-Book/tools/World-Portal/assets/js/core/settings-store.js';
import { createCountryDetailOverlay } from '../tools/World-Book/tools/World-Portal/assets/js/ui/country-detail-overlay.js';
import { finalizeOrogenInput } from '../tools/World-Book/tools/World-Portal/assets/js/orogen/orogen-input-finalizer.js';

test('World Portal settings-store migrates legacy key, validates types, debounces saves, and degrades gracefully', () => {
    const prevWin = globalThis.window;
    const map = new Map();
    const timers = new Map();
    let tid = 0;
    globalThis.window = {
        localStorage: {
            getItem: (k) => (map.has(k) ? map.get(k) : null),
            setItem: (k, v) => map.set(k, String(v)),
            removeItem: (k) => map.delete(k),
        },
        setTimeout: (fn) => { const id = ++tid; timers.set(id, fn); return id; },
        clearTimeout: (id) => timers.delete(id),
    };
    try {
        const defaults = { density: 5, enabled: true, mode: 'earth', tags: ['a'], cfg: { k: 1 }, extra: null };
        const store = createSettingsStore(defaults);
        assert.equal(store.available, true);
        assert.deepEqual(store.load(), defaults);

        // Legacy key migration & type validation fallback.
        map.set('cartoon-earth-lab.settings.v1', JSON.stringify({
            density: 'bad-num', enabled: 'bad-bool', mode: 99, tags: ['x', 'y'], cfg: { k: 2 }, extra: 'ignored',
        }));
        const loaded = store.load();
        assert.equal(loaded.density, 5);
        assert.equal(loaded.enabled, true);
        assert.equal(loaded.mode, 'earth');
        assert.deepEqual(loaded.tags, ['x', 'y']);
        assert.deepEqual(loaded.cfg, { k: 2 });
        assert.ok(map.has('world-portal.settings.v1'));

        // Corrupt JSON falls back cleanly to defaults.
        map.set('world-portal.settings.v1', '{bad');
        assert.deepEqual(store.load(), defaults);

        // saveNow, scheduleSave, and clear.
        store.scheduleSave({ ...defaults, density: 12 });
        assert.equal(timers.size, 1);
        timers.values().next().value();
        assert.equal(JSON.parse(map.get('world-portal.settings.v1')).density, 12);
        store.clear();
        assert.equal(map.has('world-portal.settings.v1'), false);

        // Unavailable localStorage returns defaults and no-ops safely.
        globalThis.window.localStorage.setItem = () => { throw new Error('quota'); };
        const brokenStore = createSettingsStore(defaults);
        assert.equal(brokenStore.available, false);
        assert.deepEqual(brokenStore.load(), defaults);
        brokenStore.saveNow(defaults);
        brokenStore.clear();
    } finally {
        if (prevWin === undefined) delete globalThis.window;
        else globalThis.window = prevWin;
    }
});

test('World Portal country-detail-overlay renders stats, handles toggles, backdrop click, and Escape close', () => {
    const prev = {
        window: globalThis.window, document: globalThis.document, Path2D: globalThis.Path2D, Image: globalThis.Image,
        requestAnimationFrame: globalThis.requestAnimationFrame, cancelAnimationFrame: globalThis.cancelAnimationFrame,
    };
    const makeEl = (id) => {
        const listeners = {};
        return {
            id, hidden: true, checked: false, textContent: '', innerHTML: '', width: 320, height: 200,
            addEventListener(e, fn) { (listeners[e] ||= []).push(fn); },
            emit(e, ev = {}) { (listeners[e] || []).forEach((fn) => fn(ev)); },
            getBoundingClientRect: () => ({ width: 320, height: 200 }),
            getContext: () => ({
                save() {}, restore() {}, setTransform() {}, clearRect() {}, fillRect() {}, strokeRect() {},
                beginPath() {}, closePath() {}, moveTo() {}, lineTo() {}, arc() {}, clip() {}, fill() {}, stroke() {},
                createLinearGradient: () => ({ addColorStop() {} }),
                createRadialGradient: () => ({ addColorStop() {} }),
                fillText() {}, measureText: () => ({ width: 10 }),
                setLineDash() {}, drawImage() {}, translate() {}, scale() {}, rotate() {},
                isPointInPath: () => true,
            }),
        };
    };
    const els = {};
    for (const id of [
        'countryDetailOverlay', 'countryDetailCanvas', 'countryDetailTitle', 'countryDetailSubtitle',
        'countryDetailStats', 'countryDetailNote', 'closeCountryDetail',
        'detailRiversToggle', 'detailLakesToggle', 'detailHexToggle',
    ]) els[id] = makeEl(id);
    const bodyClasses = new Set();
    const winListeners = {};
    const rafs = [];
    globalThis.Path2D = class FakePath2D { moveTo() {} lineTo() {} closePath() {} };
    globalThis.Image = class FakeImage {
        constructor() { this.complete = false; this.naturalWidth = 0; }
        addEventListener() {}
    };
    globalThis.requestAnimationFrame = (fn) => { rafs.push(fn); return rafs.length; };
    globalThis.cancelAnimationFrame = () => {};
    globalThis.window = {
        devicePixelRatio: 1,
        addEventListener(e, fn) { (winListeners[e] ||= []).push(fn); },
    };
    globalThis.document = {
        getElementById: (id) => els[id] || null,
        createElement: (tag) => makeEl(tag),
        body: { classList: { add: (c) => bodyClasses.add(c), remove: (c) => bodyClasses.delete(c) } },
    };
    try {
        const state = { hexDensity: 12, hexStrength: 0.4, hexBorderStrength: 0.3, hexEdgeWidth: 1, hexCohesion: 0.5 };
        const overlay = createCountryDetailOverlay(state);
        const sampleData = {
            code: 'TST',
            polygons: [[[[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]]],
            rivers: [[[1, 1], [5, 5]]],
            lakes: [[[[2, 2], [4, 2], [4, 4], [2, 4], [2, 2]]]],
            stats: {
                landAreaKm2: 12000, mappedGeometryAreaKm2: 11800, areaRank: 5, worldLandSharePercent: 0.5,
                boundaryPerimeterKm: 400, coastlineEstimateKm: 120, eastWestSpanKm: 100, northSouthSpanKm: 90,
                mappedLandPieces: 2, largestLandPiecePercent: 95, mappedRiverSegments: 1, mappedRiverLengthKm: 50,
                mappedLakePolygons: 1, mappedLakeAreaKm2: 10,
            },
        };
        overlay.open({ name: 'Testland' }, sampleData, { world: { name: 'Earth' }, continent: { name: 'Aethel' } });
        assert.equal(els.countryDetailOverlay.hidden, false);
        assert.equal(bodyClasses.has('country-detail-open'), true);
        assert.equal(els.countryDetailTitle.textContent, 'Testland');
        assert.match(els.countryDetailStats.innerHTML, /12,000 km²/);

        // Run renderLoop twice (second call hits signature cache), toggle rivers to invalidate.
        rafs[0]();
        rafs[1]();
        els.detailRiversToggle.checked = false;
        els.detailRiversToggle.emit('change');
        rafs[2]();

        // Escape key closes overlay; reopen and close via backdrop click.
        winListeners.keydown[0]({ key: 'Escape' });
        assert.equal(els.countryDetailOverlay.hidden, true);
        assert.equal(bodyClasses.has('country-detail-open'), false);
        overlay.open({ name: 'Testland' }, sampleData);
        els.countryDetailOverlay.emit('click', { target: els.countryDetailOverlay });
        assert.equal(els.countryDetailOverlay.hidden, true);
    } finally {
        for (const [k, v] of Object.entries(prev)) {
            if (v === undefined) delete globalThis[k];
            else globalThis[k] = v;
        }
    }
});

test('World Portal orogen-input-finalizer validates projections/dimensions and finalizes a 2:1 round-trip', async () => {
    const prevDoc = globalThis.document;
    const prevBitmap = globalThis.createImageBitmap;
    const prevImageData = globalThis.ImageData;
    globalThis.ImageData = class FakeImageData {
        constructor(a, b, c) {
            if (typeof a === 'number') { this.width = a; this.height = b; this.data = new Uint8ClampedArray(a * b * 4); }
            else { this.data = a; this.width = b; this.height = c; }
        }
    };
    // Validation failure guards.
    await assert.rejects(() => finalizeOrogenInput(null, {}), /mask layer and heightmap layer are required/);
    await assert.rejects(() => finalizeOrogenInput({ projection: 'mercator' }, { projection: 'equirectangular' }), /projections do not match/);
    await assert.rejects(() => finalizeOrogenInput({ projection: 'mercator' }, { projection: 'mercator' }), /requires equirectangular/);
    await assert.rejects(() => finalizeOrogenInput({ width: 10, height: 10 }, { width: 10, height: 10 }), /exact 2:1 resolution/);
    await assert.rejects(() => finalizeOrogenInput({ id: 'm1', width: 8, height: 4 }, { id: 'h1', width: 8, height: 4 }), /has no image data/);

    // Synthetic 8x4 round-trip canvas + createImageBitmap harness.
    const w = 8, h = 4;
    const maskGray = new Uint8Array(w * h);
    const heightGray = new Uint8Array(w * h);
    for (let y = 1; y < 3; y += 1) {
        for (let x = 2; x < 6; x += 1) {
            maskGray[y * w + x] = 255;
            heightGray[y * w + x] = 140 + x * 10;
        }
    }
    const blobStore = new WeakMap();
    const makeFakeBlob = (gray, bw, bh) => {
        const b = new Blob([gray], { type: 'image/png' });
        blobStore.set(b, { width: bw, height: bh, gray: new Uint8Array(gray) });
        return b;
    };
    globalThis.createImageBitmap = async (blob) => {
        const rec = blobStore.get(blob);
        return { width: rec.width, height: rec.height, gray: rec.gray, close() {} };
    };
    globalThis.document = {
        createElement: () => {
            let rgba = new Uint8ClampedArray(w * h * 4);
            const canvas = {
                width: w, height: h,
                getContext: () => ({
                    imageSmoothingEnabled: false, imageSmoothingQuality: 'low',
                    drawImage(bmp) {
                        rgba = new Uint8ClampedArray(bmp.width * bmp.height * 4);
                        for (let i = 0; i < bmp.gray.length; i += 1) {
                            const v = bmp.gray[i];
                            rgba[i * 4] = v; rgba[i * 4 + 1] = v; rgba[i * 4 + 2] = v; rgba[i * 4 + 3] = 255;
                        }
                    },
                    createImageData: (cw, ch) => ({ data: new Uint8ClampedArray(cw * ch * 4), width: cw, height: ch }),
                    putImageData(img) { rgba = img.data; },
                    getImageData: () => ({ data: rgba }),
                }),
                toBlob(cb) {
                    const outGray = new Uint8Array(canvas.width * canvas.height);
                    for (let i = 0; i < outGray.length; i += 1) outGray[i] = rgba[i * 4];
                    cb(makeFakeBlob(outGray, canvas.width, canvas.height));
                },
            };
            return canvas;
        },
    };
    try {
        const res = await finalizeOrogenInput(
            { id: 'mask-1', width: w, height: h, blob: makeFakeBlob(maskGray, w, h) },
            { id: 'height-1', width: w, height: h, blob: makeFakeBlob(heightGray, w, h) },
            { outputWidth: w, outputHeight: h },
        );
        assert.equal(res.width, w);
        assert.equal(res.height, h);
        assert.equal(res.validation.valid, true);
        assert.equal(res.selectedSourceLayerIds.maskLayerId, 'mask-1');
        assert.equal(typeof res.maskChecksum, 'string');
    } finally {
        if (prevDoc === undefined) delete globalThis.document;
        else globalThis.document = prevDoc;
        if (prevBitmap === undefined) delete globalThis.createImageBitmap;
        else globalThis.createImageBitmap = prevBitmap;
        if (prevImageData === undefined) delete globalThis.ImageData;
        else globalThis.ImageData = prevImageData;
    }
});
