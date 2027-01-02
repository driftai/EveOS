import test from 'node:test';
import assert from 'node:assert/strict';

import {
  ensureLayerAssets,
  markLayerCanonical,
  upsertLayer,
} from '../tools/World-Book/tools/World-Portal/assets/js/world/world-layer-store.js';
import {
  resolveOrogenSource,
} from '../tools/World-Book/tools/World-Portal/assets/js/orogen/orogen-source-resolver.js';
import {
  persistGeneratedElevation,
  persistGeneratedMask,
} from '../tools/World-Book/tools/World-Portal/assets/js/heightmap/heightmap-generated-output.js';

function makeWorldRecord() {
  const record = { id: 'world-w53', name: 'Wave 53 Atlas', builtin: false, assets: {} };
  ensureLayerAssets(record);
  const visual = upsertLayer(record, {
    id: 'vis-1',
    type: 'visual-map',
    name: 'Visual Base',
    blob: new Blob(['visual']),
    width: 4,
    height: 4,
  });
  const maskA = upsertLayer(record, {
    id: 'mask-canon',
    type: 'binary-land-mask',
    name: 'Canonical Mask',
    blob: new Blob(['mask-canon']),
    width: 4,
    height: 4,
    analysis: { landPixels: 10, componentCount: 2 },
  });
  const hmA = upsertLayer(record, {
    id: 'hm-canon',
    type: 'procedural-heightmap',
    name: 'Canonical Heightmap',
    blob: new Blob(['hm-canon']),
    width: 4,
    height: 4,
    analysis: { nonzeroPixels: 9, landmassCount: 2 },
  });
  markLayerCanonical(record, visual.id);
  markLayerCanonical(record, maskA.id);
  markLayerCanonical(record, hmA.id);
  return { record, visual, maskA, hmA };
}

test('resolveOrogenSource resolves canonical, explicit, accepted-pass, and mission-selected candidates and guards conflicts', () => {
  const { record, maskA, hmA } = makeWorldRecord();

  // 1. Clean canonical fallback
  const canonicalRes = resolveOrogenSource(record, { coastFloor: Number.NaN });
  assert.equal(canonicalRes.sourceType, 'canonical-fallback');
  assert.equal(canonicalRes.mask.id, maskA.id);
  assert.equal(canonicalRes.heightmap.id, hmA.id);
  assert.equal(canonicalRes.requestedCoastFloor, 8);
  assert.equal(canonicalRes.resolved.mask.landPixelCount, 10);
  assert.equal(canonicalRes.resolved.heightmap.componentCount, 2);

  // 2. Unselected newer generated layer blocks silent canonical fallback
  const maskNew = upsertLayer(record, {
    id: 'mask-new',
    type: 'binary-land-mask',
    name: 'Newer Mask',
    blob: new Blob(['mask-new']),
    width: 4,
    height: 4,
  });
  const hmNew = upsertLayer(record, {
    id: 'hm-new',
    type: 'procedural-heightmap',
    name: 'Newer Heightmap',
    blob: new Blob(['hm-new']),
    width: 4,
    height: 4,
  });
  record.assets.heightmapForge = { latestGeneratedMaskLayerId: maskNew.id };
  assert.throws(
    () => resolveOrogenSource(record),
    /newer generated mask or heightmap exists/i,
  );

  // 3. Explicit layer IDs bypass conflict and honor explicit coastFloor
  const explicitRes = resolveOrogenSource(record, {
    maskLayerId: maskNew.id,
    heightmapLayerId: hmNew.id,
    coastFloor: 14,
  });
  assert.equal(explicitRes.sourceType, 'explicit-layer-ids');
  assert.equal(explicitRes.mask.id, maskNew.id);
  assert.equal(explicitRes.heightmap.id, hmNew.id);
  assert.equal(explicitRes.requestedCoastFloor, 14);

  // Missing explicit layer throws unavailable
  assert.throws(
    () => resolveOrogenSource(record, { maskLayerId: 'does-not-exist' }),
    /Mask layer does-not-exist is unavailable/i,
  );

  // Wrong domain fails validatePair
  assert.throws(
    () => resolveOrogenSource(record, { maskLayerId: hmNew.id, heightmapLayerId: hmNew.id }),
    /not a mask layer/i,
  );
  assert.throws(
    () => resolveOrogenSource(record, { maskLayerId: maskNew.id, heightmapLayerId: maskNew.id }),
    /not a heightmap layer/i,
  );

  // Missing blob fails validatePair
  upsertLayer(record, { id: 'mask-empty', type: 'binary-land-mask', name: 'Empty', blob: null });
  assert.throws(
    () => resolveOrogenSource(record, { maskLayerId: 'mask-empty', heightmapLayerId: hmNew.id }),
    /both required/i,
  );

  // 4. Mission accepted pass resolution (via export.generatedOutputLayerIds)
  record.assets.activeRefinementMissionId = 'm-1';
  record.assets.refinementMissions = [{
    id: 'm-1',
    status: 'active',
    activePassId: 'p-1',
    candidateSets: [],
    passes: [{
      id: 'p-1',
      acceptedLayerIds: [],
      export: {
        generatedOutputLayerIds: { maskLayerId: maskNew.id, heightmapLayerId: hmNew.id },
        coastFloor: 11,
      },
    }],
  }];
  const passRes = resolveOrogenSource(record);
  assert.equal(passRes.sourceType, 'mission-accepted-pass');
  assert.equal(passRes.mask.id, maskNew.id);
  assert.equal(passRes.requestedCoastFloor, 11);

  // 5. Mission selected candidate takes precedence over accepted pass
  record.assets.refinementMissions[0].selectedCandidateId = 'c-1';
  record.assets.refinementMissions[0].candidateSets = [{
    id: 'cs-1',
    candidates: [{
      id: 'c-1',
      style: 'alpine',
      maskLayerId: maskA.id,
      heightmapLayerId: hmA.id,
      settings: { coastFloor: 6 },
    }],
  }];
  const candRes = resolveOrogenSource(record);
  assert.equal(candRes.sourceType, 'mission-selected-candidate');
  assert.equal(candRes.mask.id, maskA.id);
  assert.equal(candRes.requested.candidateStyle, 'alpine');
  assert.equal(candRes.requestedCoastFloor, 6);
});

test('persistGeneratedMask and persistGeneratedElevation encode blobs, reuse matching mask fingerprint, and honor assertCurrent', async () => {
  const prevDocument = globalThis.document;
  const prevWindow = globalThis.window;
  const dispatched = [];

  globalThis.document = {
    createElement(tag) {
      assert.equal(tag, 'canvas');
      let lastData = null;
      return {
        width: 0,
        height: 0,
        getContext(kind) {
          assert.equal(kind, '2d');
          return {
            createImageData(w, h) {
              return { width: w, height: h, data: new Uint8ClampedArray(w * h * 4) };
            },
            putImageData(img) {
              lastData = img.data;
            },
          };
        },
        toBlob(cb, type) {
          cb(new Blob([lastData || new Uint8Array([1, 2, 3, 4])], { type }));
        },
      };
    },
  };
  globalThis.window = {
    dispatchEvent(event) {
      dispatched.push({ type: event.type, detail: event.detail });
    },
  };

  try {
    const { record, visual } = makeWorldRecord();
    let viewUpdates = 0;
    let saveCalls = 0;
    const flushes = [];
    const portal = {
      activeWorldId: record.id,
      getActiveRecord: () => record,
      updateActiveViewState: () => { viewUpdates += 1; },
      saveActiveWorld: async () => { saveCalls += 1; },
    };
    const settings = { seed: 42, scale: 1.5 };
    const result = {
      width: 2,
      height: 2,
      mask: new Uint8Array([1, 0, 1, 0]),
      heightmap: new Uint8Array([200, 10, 180, 0]),
      validation: { landPixels: 2 },
    };

    // persistGeneratedMask with autosave
    const maskOut = await persistGeneratedMask({
      portal,
      state: { active: true },
      autosave: { flush: async (label) => flushes.push(label) },
      result,
      settings,
    });
    assert.ok(maskOut.generatedMaskLayerId.includes('-forge-generated-mask-'));
    assert.equal(flushes[0], 'Generated mask saved');
    assert.equal(saveCalls, 0);
    const savedMask = record.assets.layers.find((l) => l.id === maskOut.generatedMaskLayerId);
    assert.deepEqual(savedMask.parentLayerIds, [visual.id]);
    assert.equal(typeof savedMask.checksum, 'string');
    assert.equal(savedMask.checksum.length, 64);

    // persistGeneratedElevation reuses matching fingerprint mask and falls back to saveActiveWorld when autosave omitted
    const elevOut1 = await persistGeneratedElevation({
      portal,
      state: { active: true },
      autosave: null,
      result,
      settings,
    });
    assert.equal(elevOut1.generatedMaskLayerId, maskOut.generatedMaskLayerId);
    assert.equal(saveCalls, 1);
    assert.equal(viewUpdates, 2);

    // Changed settings triggers auto-generation of a fresh matching mask before heightmap
    const elevOut2 = await persistGeneratedElevation({
      portal,
      state: { active: true },
      autosave: { flush: async (label) => flushes.push(label) },
      result,
      settings: { seed: 99, scale: 2.0 },
    });
    assert.notEqual(elevOut2.generatedMaskLayerId, maskOut.generatedMaskLayerId);
    assert.ok(dispatched.some((e) => e.detail.reason === 'forge-generated-heightmap'));

    // Stale assertCurrent aborts before writing
    await assert.rejects(
      () => persistGeneratedElevation({
        portal,
        state: {},
        result,
        settings,
        assertCurrent: () => { throw new Error('world switched'); },
      }),
      /world switched/,
    );
  } finally {
    globalThis.document = prevDocument;
    globalThis.window = prevWindow;
  }
});
