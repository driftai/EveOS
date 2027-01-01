import test from "node:test";
import assert from "node:assert/strict";
import path from "node:path";
import { pathToFileURL } from "node:url";

const REPO = path.resolve(import.meta.dirname, "..");
const WORKER_URL = pathToFileURL(path.join(REPO, "tools/World-Book/tools/World-Portal/assets/js/refinement/refinement-worker.js")).href;
const MAP_URL = pathToFileURL(path.join(REPO, "tools/World-Book/tools/World-Portal/assets/js/ui/country-detail-map.js")).href;

function makeGrid(w, h, fn) {
  const arr = new Uint8Array(w * h);
  for (let y = 0; y < h; y += 1) {
    for (let x = 0; x < w; x += 1) arr[y * w + x] = fn(x, y);
  }
  return arr;
}

function makeRgba(w, h, fn) {
  const arr = new Uint8ClampedArray(w * h * 4);
  for (let y = 0; y < h; y += 1) {
    for (let x = 0; x < w; x += 1) {
      const [r, g, b, a = 255] = fn(x, y);
      const p = (y * w + x) * 4;
      arr[p] = r; arr[p + 1] = g; arr[p + 2] = b; arr[p + 3] = a;
    }
  }
  return arr;
}

test("World-Portal refinement-worker executes all 18 raster, mask, and assimilation operations", async () => {
  const replies = [];
  const origSelf = globalThis.self;
  globalThis.self = {
    onmessage: null,
    postMessage(msg, transfer) {
      replies.push({ msg, transfer });
    },
  };
  try {
    await import(WORKER_URL);
    assert.equal(typeof globalThis.self.onmessage, "function");

    const invoke = (id, operation, payload) => {
      replies.length = 0;
      globalThis.self.onmessage({ data: { id, operation, payload } });
      assert.equal(replies.length, 1);
      return replies[0];
    };

    const w = 12, h = 10;
    const maskA = makeGrid(w, h, (x, y) => (x >= 2 && x <= 5 && y >= 2 && y <= 5 ? 255 : (x === 10 && y === 8 ? 255 : 0)));
    const maskB = makeGrid(w, h, (x, y) => (x >= 4 && x <= 7 && y >= 2 && y <= 5 ? 255 : 0));
    const hA = makeGrid(w, h, (x, y) => (maskA[y * w + x] ? 60 + x * 12 + y * 5 : 0));
    const hB = makeGrid(w, h, (x, y) => (maskB[y * w + x] || maskA[y * w + x] ? 100 + x * 8 : 0));
    const rgbaA = makeRgba(w, h, (x, y) => [40 + x * 15, 110 + y * 10, 60]);
    const rgbaB = makeRgba(w, h, (x, y) => [160, 120, 70 + x * 10]);

    // Analyze & compare ops
    assert.ok(invoke(1, "analyze-mask", { gray: maskA, width: w, height: h, threshold: 127, tinyThreshold: 3 }).msg.result.landCoverage > 0);
    assert.ok(invoke(2, "analyze-heightmap", { gray: hA, width: w, height: h }).msg.result);
    assert.ok(invoke(3, "analyze-visual", { rgba: rgbaA, width: w, height: h }).msg.result);
    assert.ok(invoke(4, "compare-masks-stats", { a: maskA, b: maskB, width: w, height: h, thresholdA: 127, thresholdB: 127 }).msg.result);
    assert.ok(invoke(5, "compare-heightmaps-stats", { a: hA, b: hB }).msg.result);
    assert.ok(invoke(6, "compare-visuals-stats", { a: rgbaA, b: rgbaB }).msg.result);

    // Mask merge modes + small component pruning
    for (const mode of ["union", "intersection", "prefer-a", "prefer-b"]) {
      const r = invoke(7, "merge-masks", { a: maskA, b: maskB, mode, thresholdA: 127, thresholdB: 127, width: w, height: h, tinyThreshold: 3 });
      assert.equal(r.msg.result.length, w * h);
      assert.equal(r.msg.result[8 * w + 10], 0); // isolated 1px island removed
      assert.equal(r.transfer.length, 1);
    }

    const diff = invoke(8, "difference-masks", { a: maskA, b: maskB, thresholdA: 127, thresholdB: 127 });
    assert.equal(diff.msg.result.length, w * h * 4);
    assert.equal(diff.msg.result[(3 * w + 4) * 4], 78); // overlap green

    const conf = invoke(9, "confidence-map", { a: maskA, b: maskB, thresholdA: 127, thresholdB: 127 });
    assert.equal(conf.msg.result[3 * w + 4], 192);
    assert.equal(conf.msg.result[3 * w + 2], 96);
    assert.equal(conf.msg.result[0], 0);

    const cons = invoke(10, "consensus-masks", { sources: [maskA, maskB, maskA], votes: 2, thresholds: [127, 127, 127], width: w, height: h, tinyThreshold: 2 });
    assert.equal(cons.msg.result[3 * w + 3], 255);
    assert.equal(cons.msg.result[8 * w + 10], 0);

    const blended = invoke(11, "blend-heightmaps", {
      a: hA, b: hB, weightB: 0.4, detailStrength: 0.5, mask: maskA, maskThreshold: 127, contrast: 1.1, smoothing: 1, width: w, height: h,
    });
    assert.equal(blended.msg.result[0], 0);
    assert.ok(blended.msg.result[3 * w + 3] >= 1);

    const medOdd = invoke(12, "median-heightmaps", { sources: [hA, hB, hA], mask: maskA, maskThreshold: 127 });
    const medEven = invoke(13, "median-heightmaps", { sources: [hA, hB], mask: null, maskThreshold: 127 });
    assert.ok(medOdd.msg.result[3 * w + 3] >= 1);
    assert.equal(medEven.msg.result.length, w * h);

    const comp = invoke(14, "composite-visual", { a: rgbaA, b: rgbaB, mask: maskA, maskThreshold: 127, landInfluence: 0.5 });
    assert.equal(comp.msg.result[3], 255);
    assert.notEqual(comp.msg.result[(3 * w + 3) * 4], rgbaA[(3 * w + 3) * 4]);

    // Evidence assimilation ops: clean + hybrid (skipped evidence, coast expansion, nearby island, remote reject)
    const canonical = makeGrid(w, h, (x, y) => (x >= 1 && x <= 3 && y >= 1 && y <= 3 ? 255 : 0));
    const evGood = makeGrid(w, h, (x, y) => (
      (x >= 1 && x <= 4 && y >= 1 && y <= 3) || // coast expansion at x=4
      (x >= 6 && x <= 7 && y >= 2 && y <= 3) || // nearby 4px island
      (x === 11 && y === 9)                      // tiny/remote rejected component
    ) ? 255 : 0);
    const evGlobal = new Uint8Array(w * h).fill(255); // rejected as global-land coverage

    const fmClean = invoke(15, "build-feature-mask", { canonical, evidence: [evGood], width: w, height: h, style: "clean" });
    assert.equal(fmClean.msg.result.stats.addedPixels, 0);

    const fmHybrid = invoke(16, "build-feature-mask", {
      canonical, evidence: [evGood, evGlobal, evGood], weights: [1, 1, 0],
      width: w, height: h, style: "hybrid", coastlineExpansion: 1, nearbyIslandDistance: 4, minimumIslandArea: 4,
    });
    assert.equal(fmHybrid.msg.result.stats.skippedEvidence.length, 2);
    assert.ok(fmHybrid.msg.result.stats.addedPixels > 0);
    assert.equal(fmHybrid.msg.result.stats.preservedIslandCount, 1);

    const ahZero = invoke(17, "assimilate-height-evidence", { mask: maskA, source: hA, evidence: [hB], weights: [0], width: w, height: h });
    assert.equal(ahZero.msg.result.stats.evidenceCount, 0);
    const ahFull = invoke(18, "assimilate-height-evidence", { mask: maskA, source: hA, evidence: [hB, hA], weights: [0.6, 0.4], width: w, height: h, smoothing: 1 });
    assert.equal(ahFull.msg.result.stats.evidenceCount, 2);
    assert.ok(ahFull.msg.result.stats.maximum >= ahFull.msg.result.stats.minimum);

    const clipped = invoke(19, "clip-heightmap-to-mask", { mask: maskA, heightmap: hB, coastFloor: 12 });
    assert.equal(clipped.msg.result[0], 0);
    assert.ok(clipped.msg.result[3 * w + 3] >= 12);

    const pal = invoke(20, "extract-climate-palette", { rgba: rgbaA, mask: maskA, width: w, height: h });
    assert.equal(pal.msg.result.scope, "canonical-land-only");
    assert.ok(pal.msg.result.palette.length > 0);
    assert.equal(pal.msg.result.latitudeBands.length, 12);

    const zones = invoke(21, "build-provisional-zones", { rgba: rgbaA, mask: maskA, width: w, height: h, zoneCount: 4 });
    assert.ok(zones.msg.result.metadata.zoneCount >= 1);
    assert.equal(zones.msg.result.metadata.scope, "canonical-land-only");

    // Error paths: empty mask in build-provisional-zones & unknown operation
    const emptyErr = invoke(22, "build-provisional-zones", { rgba: rgbaA, mask: new Uint8Array(w * h), width: w, height: h });
    assert.match(emptyErr.msg.error, /no pixels/i);
    const unkErr = invoke(23, "bogus-op", {});
    assert.match(unkErr.msg.error, /Unknown refinement operation/);
  } finally {
    if (origSelf === undefined) delete globalThis.self;
    else globalThis.self = origSelf;
  }
});

test("World-Portal country-detail-map renders polygons, lakes, rivers, measurements, and hex terrain before and after texture load", async () => {
  const ops = [];
  const makeCtx = () => ({
    setTransform: (...a) => ops.push(["setTransform", ...a]),
    createLinearGradient: () => ({ addColorStop: () => {} }),
    fillRect: (...a) => ops.push(["fillRect", ...a]),
    fill: (...a) => ops.push(["fill", ...a]),
    stroke: (...a) => ops.push(["stroke", ...a]),
    save: () => ops.push(["save"]),
    restore: () => ops.push(["restore"]),
    clip: () => ops.push(["clip"]),
    beginPath: () => ops.push(["beginPath"]),
    moveTo: () => {},
    lineTo: () => {},
    closePath: () => {},
    fillText: (t) => ops.push(["fillText", t]),
    drawImage: () => ops.push(["drawImage"]),
    getImageData: (_x, _y, w, h) => ({ data: new Uint8ClampedArray(w * h * 4).fill(120) }),
    isPointInPath: (_path, x, y) => x > 100 && x < 300 && y > 80 && y < 220,
  });

  const saved = {
    document: globalThis.document,
    window: globalThis.window,
    Image: globalThis.Image,
    Path2D: globalThis.Path2D,
  };
  let imageLoadCb = null;
  globalThis.window = { devicePixelRatio: 1.5 };
  globalThis.Path2D = class FakePath2D {
    moveTo() {}
    lineTo() {}
    closePath() {}
  };
  globalThis.Image = class FakeImage {
    addEventListener(ev, fn) { if (ev === "load") imageLoadCb = fn; }
  };
  globalThis.document = {
    createElement: () => ({ width: 0, height: 0, getContext: () => makeCtx() }),
  };

  try {
    const { createCountryDetailMap } = await import(MAP_URL);
    const canvas = {
      width: 0,
      height: 0,
      getBoundingClientRect: () => ({ width: 400, height: 300 }),
      getContext: () => makeCtx(),
    };
    const state = { hexDensity: 32, hexStrength: 0.9, hexBorderStrength: 0.5, hexCohesion: 0.7, hexEdgeWidth: 0.08, landTintStrength: 0.4 };
    const map = createCountryDetailMap(canvas, state);
    assert.equal(map.revision, 0);

    const data = {
      polygons: [[[[0, 0], [20, 0], [20, 15], [0, 15], [0, 0]]]],
      lakes: [[[[5, 5], [7, 5], [7, 7], [5, 7], [5, 5]]]],
      rivers: [[[2, 2], [10, 8], [18, 12]]],
      stats: { eastWestSpanKm: 1800, northSouthSpanKm: 1200 },
    };

    // First render without loaded texture (uses fallback procedural terrainColor)
    map.render(data, { hexVisible: true, lakesVisible: true, riversVisible: true });
    assert.equal(canvas.width, 600);
    assert.equal(canvas.height, 450);
    assert.ok(ops.some((o) => o[0] === "fillText" && o[1].includes("km")));
    assert.ok(ops.some((o) => o[0] === "clip"));

    // Simulate NASA texture load -> revision increments, sampled texture branch exercises color blend
    assert.equal(typeof imageLoadCb, "function");
    imageLoadCb();
    assert.equal(map.revision, 1);

    ops.length = 0;
    map.render(data, { hexVisible: true, lakesVisible: false, riversVisible: false });
    assert.ok(ops.some((o) => o[0] === "clip"));

    // Render with hex disabled
    ops.length = 0;
    map.render(data, { hexVisible: false, lakesVisible: false, riversVisible: false });
    assert.equal(ops.some((o) => o[0] === "clip"), false);
  } finally {
    for (const [k, v] of Object.entries(saved)) {
      if (v === undefined) delete globalThis[k];
      else globalThis[k] = v;
    }
  }
});
