import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

import {
    buildFeaturePreservingMask,
    assimilateHeightEvidence,
    clipHeightmapToMask,
    extractClimatePalette,
    buildProvisionalEnvironmentalZones,
} from '../tools/World-Book/tools/World-Portal/assets/js/refinement/evidence-assimilation-core.js';

const require = createRequire(import.meta.url);
const { makeMiniEl } = require('./helpers/mini_dom_harness.cjs');

test('World-Portal evidence-assimilation-core: mask, height assimilation, clip, climate palette & zones', () => {
    const W = 12, H = 12;
    const canonical = new Uint8Array(W * H);
    // 4x4 continent at (2..5, 2..5)
    for (let y = 2; y <= 5; y += 1) {
        for (let x = 2; x <= 5; x += 1) canonical[y * W + x] = 255;
    }

    // Evidence 0: coastline expansion + nearby 2x2 island + remote 2x2 island
    const ev0 = new Uint8Array(canonical);
    ev0[2 * W + 6] = 255; // expands coastline by 1px
    for (let y = 8; y <= 9; y += 1) for (let x = 3; x <= 4; x += 1) ev0[y * W + x] = 255; // nearby island (area 4, dist 3)
    for (let y = 10; y <= 11; y += 1) for (let x = 10; x <= 11; x += 1) ev0[y * W + x] = 255; // remote island

    // Evidence 1: over-covered global land (> 0.35 coverage -> skipped)
    const evGlobal = new Uint8Array(W * H).fill(255);
    // Evidence 2: zero trust weight -> skipped
    const evZero = new Uint8Array(W * H);

    // Clean style does no expansion
    const clean = buildFeaturePreservingMask({
        canonical, evidence: [ev0], width: W, height: H, style: 'clean', minimumIslandArea: 2,
    });
    assert.equal(clean.stats.addedPixels, 0);
    assert.equal(clean.gray[2 * W + 6], 0);

    // Hybrid style accepts ev0, skips evGlobal & evZero, expands coastline, preserves nearby island, rejects remote
    const hybrid = buildFeaturePreservingMask({
        canonical,
        evidence: [ev0, evGlobal, evZero],
        weights: [1, 1, 0],
        width: W,
        height: H,
        style: 'hybrid',
        coastlineExpansion: 1,
        nearbyIslandDistance: 4,
        minimumIslandArea: 4,
        evidenceSupport: 0.5,
        maximumEvidenceCoverage: 0.4,
    });
    assert.equal(hybrid.stats.acceptedEvidenceCount, 1);
    assert.equal(hybrid.stats.skippedEvidence.length, 2);
    assert.equal(hybrid.gray[2 * W + 6], 255);
    assert.equal(hybrid.stats.preservedIslandCount, 1);
    assert.ok(hybrid.stats.rejectedRemoteComponents >= 1);

    // assimilateHeightEvidence: zero-weight fallback + weighted assimilation
    const sourceH = new Uint8Array(W * H);
    const evH = new Uint8Array(W * H);
    for (let i = 0; i < W * H; i += 1) {
        if (canonical[i]) {
            sourceH[i] = 40 + (i % 60);
            evH[i] = 80 + ((i * 7) % 140);
        }
    }
    const noWeight = assimilateHeightEvidence({ mask: canonical, source: sourceH, evidence: [evH], weights: [0], width: W, height: H, coastFloor: 20 });
    assert.equal(noWeight.stats.evidenceCount, 0);
    assert.equal(noWeight.gray[0], 0);
    assert.ok(noWeight.gray[2 * W + 2] >= 20);

    const blended = assimilateHeightEvidence({ mask: canonical, source: sourceH, evidence: [evH], weights: [1], width: W, height: H, coastFloor: 18, smoothing: 1 });
    assert.equal(blended.stats.evidenceCount, 1);
    assert.ok(blended.stats.maximum >= blended.stats.minimum);
    assert.equal(blended.gray[0], 0);

    // clipHeightmapToMask
    const clipped = clipHeightmapToMask({ mask: canonical, heightmap: new Uint8Array(W * H).fill(10), coastFloor: 25 });
    assert.equal(clipped[0], 0);
    assert.equal(clipped[2 * W + 2], 25);

    // extractClimatePalette + buildProvisionalEnvironmentalZones
    const rgba = new Uint8ClampedArray(W * H * 4);
    for (let i = 0; i < W * H; i += 1) {
        const p = i * 4;
        rgba[p] = (i % 2 === 0) ? 200 : 40;
        rgba[p + 1] = (i % 2 === 0) ? 100 : 180;
        rgba[p + 2] = 60;
        rgba[p + 3] = 255;
    }
    const pal = extractClimatePalette({ rgba, mask: canonical, width: W, height: H });
    assert.equal(pal.includedPixels, 16);
    assert.equal(pal.scope, 'canonical-land-only');
    assert.equal(pal.latitudeBands.length, 12);

    const zones = buildProvisionalEnvironmentalZones({ rgba, mask: canonical, width: W, height: H, zoneCount: 2 });
    assert.equal(zones.metadata.zoneCount, 2);
    assert.equal(zones.metadata.includedPixels, 16);
    assert.throws(() => buildProvisionalEnvironmentalZones({ rgba, mask: new Uint8Array(W * H), width: W, height: H }), /no pixels/i);
});

test('World-Portal ui/world-manager.js: refresh, world switching, add/save/export/import/remove lifecycle', async (t) => {
    const prevWindow = globalThis.window;
    const prevDoc = globalThis.document;
    const prevCustomEvent = globalThis.CustomEvent;
    const prevFileReader = globalThis.FileReader;
    const prevURL = globalThis.URL;

    const els = new Map();
    const elHandlers = new Map();
    const ids = [
        'worldSelect', 'worldName', 'worldMapFile', 'worldPackageFile',
        'addWorldMap', 'saveWorldMap', 'exportWorldMap', 'importWorldMap',
        'removeWorldMap', 'worldMetadataSummary', 'worldManagerStatus', 'worldSaveState',
    ];
    for (const id of ids) {
        const el = makeMiniEl(id.includes('Select') ? 'select' : id.includes('Name') || id.includes('File') ? 'input' : 'button', id);
        el.replaceChildren = function (...nodes) { this.children = nodes; };
        const origAdd = el.addEventListener.bind(el);
        const hmap = {};
        elHandlers.set(id, hmap);
        el.addEventListener = (type, fn) => { (hmap[type] ||= []).push(fn); origAdd(type, fn); };
        els.set(id, el);
    }
    const subtitle = makeMiniEl('p');
    const body = makeMiniEl('body');
    const winListeners = new Map();
    const dispatched = [];
    const revoked = [];
    const clickedDownloads = [];

    globalThis.CustomEvent = class CustomEvent {
        constructor(type, init = {}) { this.type = type; this.detail = init.detail; }
    };
    globalThis.FileReader = class FileReader {
        readAsDataURL(blob) {
            blob.arrayBuffer().then((buf) => {
                this.result = `data:${blob.type || 'image/png'};base64,${Buffer.from(buf).toString('base64')}`;
                this.onload?.();
            });
        }
    };
    globalThis.URL = {
        createObjectURL: () => 'blob:mock-world-export',
        revokeObjectURL: (u) => revoked.push(u),
    };
    globalThis.document = {
        title: '',
        activeElement: null,
        body,
        getElementById: (id) => els.get(id) || null,
        querySelector: (sel) => (sel === '.brand-copy p' ? subtitle : null),
        createElement: (tag) => {
            const el = makeMiniEl(tag);
            el.remove = () => {};
            el.click = () => { if (tag === 'a') clickedDownloads.push(el.download); };
            return el;
        },
    };
    globalThis.window = {
        addEventListener: (type, fn) => {
            if (!winListeners.has(type)) winListeners.set(type, new Set());
            winListeners.get(type).add(fn);
        },
        removeEventListener: (type, fn) => { winListeners.get(type)?.delete(fn); },
        dispatchEvent: (ev) => {
            dispatched.push(ev);
            for (const fn of winListeners.get(ev.type) || []) fn(ev);
        },
        confirm: () => true,
        createImageBitmap: async () => ({ width: 2048, height: 1024, close() {} }),
        setTimeout: (fn) => { fn(); return 1; },
        clearTimeout: () => {},
    };

    t.after(() => {
        globalThis.window = prevWindow;
        globalThis.document = prevDoc;
        globalThis.CustomEvent = prevCustomEvent;
        globalThis.FileReader = prevFileReader;
        globalThis.URL = prevURL;
    });

    const { createWorldManager } = await import('../tools/World-Book/tools/World-Portal/assets/js/ui/world-manager.js');
    const { WORLD_PORTAL_STATE_EVENT } = await import('../tools/World-Book/tools/World-Portal/assets/js/world/world-events.js');

    const worlds = [
        { id: 'earth', name: 'Earth', builtin: true, saved: true, dirty: false, continentCount: 7, countryCount: 195, layerCount: 1, analysisSessionCount: 0, surface: { id: 's-earth' }, metadata: { celestialBodies: [] }, viewState: { zoom: 1 } },
        { id: 'custom-1', name: 'Aethel', builtin: false, saved: true, dirty: false, continentCount: 3, countryCount: 12, layerCount: 2, analysisSessionCount: 1, surface: { id: 's-aethel', textureBlob: new Blob([new Uint8Array([1, 2, 3])], { type: 'image/png' }), textureName: 'aethel.png', textureType: 'image/png' }, metadata: { continents: [], countriesByContinent: {}, countryGeography: {}, subdivisionsByCountry: {}, celestialBodies: [] }, assets: { layers: [], analyses: [] }, viewState: { zoom: 2 } },
    ];
    let activeId = 'earth';
    let surfaceFail = false;
    const flushes = [];
    const schedules = [];
    const appliedStates = [];
    const portal = {
        get activeWorldId() { return activeId; },
        getWorlds: () => worlds,
        getActiveWorld: () => worlds.find((w) => w.id === activeId),
        getActiveSurface: () => worlds.find((w) => w.id === activeId).surface,
        getActiveViewState: () => worlds.find((w) => w.id === activeId).viewState || {},
        updateActiveViewState: (st) => { worlds.find((w) => w.id === activeId).viewState = { ...st }; },
        activateWorld: (id) => { activeId = id; },
        renameActiveWorld: (name) => { worlds.find((w) => w.id === activeId).name = String(name).trim(); },
        addWorld: async (rec) => { worlds.push({ ...rec, saved: true, dirty: false, continentCount: 0, countryCount: 0, layerCount: 1, analysisSessionCount: 0 }); },
        removeWorld: async (id) => { const idx = worlds.findIndex((w) => w.id === id); if (idx >= 0) worlds.splice(idx, 1); activeId = worlds[0].id; },
        materializeActiveWorld: async (onProg) => { onProg?.(0.5); return worlds.find((w) => w.id === activeId); },
    };
    const state = {};
    const sceneApi = {
        setWorldSurface: async (_surf, onProg) => {
            onProg?.(0.5);
            if (surfaceFail) throw new Error('surface decode fail');
        },
        setCelestialBodies: () => {},
        applyState: (st) => appliedStates.push({ ...st }),
    };
    const uiApi = { syncCount: 0, syncFromState() { this.syncCount += 1; } };
    const autosave = {
        flush: async (reason) => { flushes.push(reason); },
        schedule: (reason) => { schedules.push(reason); },
    };

    const mgr = createWorldManager({ portal, state, sceneApi, uiApi, autosave });
    assert.equal(globalThis.document.title, 'World Portal — Earth');
    assert.equal(els.get('saveWorldMap').disabled, true);

    // Switch world (including rollback on surface error)
    const origErr = console.error;
    console.error = () => {};
    surfaceFail = true;
    await mgr.showWorld('custom-1');
    console.error = origErr;
    assert.equal(activeId, 'earth');
    assert.match(els.get('worldManagerStatus').textContent, /surface decode fail/);

    surfaceFail = false;
    await mgr.showWorld('custom-1');
    assert.equal(activeId, 'custom-1');
    assert.equal(els.get('saveWorldMap').disabled, false);

    // Save + rename + export
    els.get('worldName').value = 'Aethel Prime';
    elHandlers.get('worldName').change[0]();
    assert.equal(schedules[0], 'World renamed');
    await elHandlers.get('saveWorldMap').click[0]();
    assert.ok(flushes.includes('Manual world checkpoint'));
    await elHandlers.get('exportWorldMap').click[0]();
    assert.equal(clickedDownloads.length, 1);
    assert.deepEqual(revoked, ['blob:mock-world-export']);

    // Add world (no file guard -> then valid 2:1 image)
    await elHandlers.get('addWorldMap').click[0]();
    assert.match(els.get('worldManagerStatus').textContent, /2:1 equirectangular/i);
    const imgBlob = new Blob([new Uint8Array([137, 80, 78, 71])], { type: 'image/png' });
    imgBlob.name = 'new-world.png';
    els.get('worldMapFile').files = [imgBlob];
    els.get('worldName').value = 'Vesperia';
    await elHandlers.get('addWorldMap').click[0]();
    assert.equal(portal.getActiveWorld().name, 'Vesperia');

    // Remove newly added custom world
    await elHandlers.get('removeWorldMap').click[0]();
    assert.equal(activeId, 'earth');

    // World state save-status event updates badge
    globalThis.window.dispatchEvent(new globalThis.CustomEvent(WORLD_PORTAL_STATE_EVENT, {
        detail: { key: 'worldSaveState', value: 'saved', message: 'All saved.' },
    }));
    assert.equal(els.get('worldSaveState').textContent, 'All saved.');
    mgr.destroy();
});

test('World Portal keeps Forge previews, layer choices and pending returns scoped to the active world', async (t) => {
    const browser = await require('playwright').chromium.launch();
    t.after(() => browser.close());
    const page = await browser.newPage();
    page.setDefaultTimeout(5000);
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    const root = '/tools/World-Book/tools/World-Portal/';
    const base = 'http://127.0.0.1' + root;
    await page.context().route('**/*', route => {
        const url = route.request().url();
        if (!url.startsWith(base)) return route.abort();
        const path = url.slice(base.length);
        if (path === '' || path === 'outer/orogen/import.html') {
            return route.fulfill({ contentType: 'text/html', body: '<div id="viewport"></div>' });
        }
        if (/^assets\/js\/[a-z0-9_/-]+\.js$/i.test(path)) {
            const file = new URL('..' + root + path, import.meta.url);
            return route.fulfill({ contentType: 'text/javascript', body: require('node:fs').readFileSync(file) });
        }
        return route.fulfill({ status: 404, body: '' });
    });
    await page.goto(base);
    await page.evaluate(async () => {
        const { createHeightmapForge } = await import('./assets/js/heightmap/heightmap-forge-controller.js');
        const { createOuterToolPort } = await import('./assets/js/outer/outer-tool-port-controller.js');
        const { emitWorldStateChange } = await import('./assets/js/world/world-events.js');
        const canvas = document.createElement('canvas');
        canvas.width = 64;
        canvas.height = 32;
        const ctx = canvas.getContext('2d');
        ctx.fillStyle = '#075f94';
        ctx.fillRect(0, 0, 64, 32);
        ctx.fillStyle = '#ffffff';
        ctx.fillRect(16, 8, 32, 16);
        const textureBlob = await new Promise(resolve => canvas.toBlob(resolve));
        const records = {};
        for (const id of ['Atlas', 'Boreal']) {
            // The same layer IDs exist in both records. Only the user's selection should expire.
            records[id] = { id, name: id, assets: {
                layers: [
                    { id: 'alt', type: 'binary-land-mask', name: id + ' alternate' },
                    { id: 'mask', type: 'binary-land-mask', name: id + ' land', isCanonical: true },
                    { id: 'height', type: 'procedural-heightmap', name: id + ' relief', isCanonical: true },
                ],
                canonical: { maskLayerId: 'mask', heightmapLayerId: 'height' },
            } };
        }
        const portal = {
            activeWorldId: 'Atlas',
            getActiveWorld: () => records[portal.activeWorldId],
            getActiveRecord: () => records[portal.activeWorldId],
            getActiveSurface: () => portal.activeWorldId === 'Atlas' ? { textureBlob } : {},
        };
        window.changeWorld = id => {
            portal.activeWorldId = id;
            emitWorldStateChange('activeWorldId', id);
        };
        window.port = createOuterToolPort({ portal });
        window.forge = createHeightmapForge({ portal, state: {} });
        await forge.open();
    });
    const stats = await page.evaluate(() => forge.getCurrentResult()?.validation);
    assert.ok(stats, await page.textContent('#heightmapForgeStatus'));
    assert.deepEqual([stats.width, stats.height, stats.landmassCount], [1024, 512, 1]);
    assert.ok(stats.landCoverage > 0.2 && stats.landCoverage < 0.3);
    assert.equal(await page.isEnabled('#heightmapExportMask'), true);
    await page.evaluate(() => forge.applyParameters({ elevation: { seed: 42 } }, { regenerate: false }));
    assert.equal(await page.inputValue('#heightmapSeed'), '42');
    await page.waitForFunction(() => port.registry.isLoaded(), null, { timeout: 4000 });
    await page.evaluate(() => port.open());
    assert.equal(await page.inputValue('#outerPortMask'), 'mask');
    await page.selectOption('#outerPortMask', 'alt');
    assert.match(await page.textContent('#outerPortPairState'), /Atlas alternate \+ Atlas relief/);
    await page.setInputFiles('#outerPortReturnFiles', {
        name: 'atlas-height.png', mimeType: 'image/png', buffer: Buffer.from('pending'),
    });
    assert.match(await page.inputValue('#outerPortReturnFiles'), /atlas-height\.png$/);
    await page.evaluate(() => { forge.close(); changeWorld('Boreal'); });
    await page.waitForFunction(() => document.querySelector('#outerPortPairState').textContent.includes('Boreal'),
        null, { timeout: 4000 });
    assert.equal(await page.inputValue('#outerPortMask'), 'mask');
    assert.match(await page.textContent('#outerPortPairState'), /Boreal land \+ Boreal relief/);
    assert.equal(await page.inputValue('#outerPortReturnFiles'), '');
    assert.equal(await page.evaluate(() => forge.getCurrentResult() === null), true);
    assert.equal(await page.isDisabled('#heightmapExportMask'), true);
    await page.evaluate(() => forge.open());
    assert.match(await page.textContent('#heightmapForgeStatus'), /does not have a visual map/);
    await page.evaluate(async () => {
        forge.close();
        changeWorld('Atlas');
        await forge.open();
    });
    assert.equal(await page.isEnabled('#heightmapExportMask'), true);
    await page.evaluate(() => { forge.destroy(); port.destroy(); });
    assert.equal(await page.locator('#outerToolPortOverlay, #heightmapForgeOverlay').count(), 0);
    assert.deepEqual(errors, []);
});

test('World Portal separates ocean from weak land, clipped peaks and shared-land elevation changes', async () => {
    const { analyzeHeightmap, compareHeightmaps, analyzeVisual, compareVisuals } = await import(
        '../tools/World-Book/tools/World-Portal/assets/js/refinement/raster-intelligence.js'
    );
    const height = analyzeHeightmap(Uint8Array.of(0, 1, 64, 65, 128, 129, 200, 201, 255, 0), 5, 2);
    assert.equal(height.landCoverage, 0.8);
    assert.equal(height.relief, 254);
    assert.deepEqual(height.terrainCoverage, { lowlands: 0.25, hills: 0.25, mountains: 0.25, peaks: 0.25 });
    assert.equal(height.nearBlackLand.share1to8, 1 / 8);
    assert.equal(height.clippedPeakShare, 1 / 8);
    assert.deepEqual(height.anomalyFlags.sort(), ['clipped-peaks', 'near-black-land-risk']);
    const sea = analyzeHeightmap(new Uint8Array(8), 4, 2);
    assert.equal(sea.highestPoint, null);
    assert.equal(sea.elevationCenter, null);
    assert.equal(sea.nonZeroPixels, 0);
    const delta = compareHeightmaps([0, 20, 40, 30, 80], [90, 30, 36, 0, 0]);
    assert.equal(delta.sharedLandShareOfA, 1 / 2);
    assert.equal(delta.sharedLandShareOfB, 2 / 3);
    assert.equal(delta.meanBiasBMinusA, 3);
    assert.equal(delta.meanAbsoluteError, 7);
    assert.equal(delta.rootMeanSquareError, Math.sqrt(58));
    assert.equal(compareHeightmaps([0, 2], [2, 0]).correlation, 0);

    const gray = (...values) => Uint8ClampedArray.from(values.flatMap(x => [x, x, x, 255]));
    const mask = gray(0, 0, 255, 255);
    assert.equal(analyzeVisual(mask, 2, 2).contextProfile.likelyRole, 'binary-mask');
    const visual = compareVisuals(mask, gray(0, 8, 235, 255));
    assert.equal(visual.materiallyChangedPixelShare, 0.25);
    assert.equal(visual.meanAbsoluteChannelDifference, 7);
});
