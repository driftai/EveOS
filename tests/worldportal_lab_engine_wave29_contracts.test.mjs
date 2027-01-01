import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..");

function makeDomNode(tag = "div") {
  const listeners = new Map();
  const classes = new Set();
  const node = {
    tagName: tag.toUpperCase(),
    className: "",
    textContent: "",
    value: "",
    checked: false,
    selected: false,
    children: [],
    options: [],
    selectedOptions: [],
    width: 0,
    height: 0,
    classList: {
      add(c) { classes.add(c); },
      remove(c) { classes.delete(c); },
      toggle(c, f) { if (f === undefined ? !classes.has(c) : f) classes.add(c); else classes.delete(c); },
      contains(c) { return classes.has(c); },
    },
    append(...items) { this.children.push(...items); },
    appendChild(item) { this.children.push(item); return item; },
    replaceChildren(...items) {
      this.children = [...items];
      this.options = items;
      this.selectedOptions = items.filter((i) => i.selected);
    },
    addEventListener(type, fn) { if (!listeners.has(type)) listeners.set(type, []); listeners.get(type).push(fn); },
    async click() { for (const fn of listeners.get("click") || []) await fn({ target: node }); },
    async change() { for (const fn of listeners.get("change") || []) await fn({ target: node }); },
    clickSync() {},
    remove() {},
    getContext() {
      const ops = [];
      return {
        ops,
        globalAlpha: 1,
        fillStyle: "",
        clearRect(...a) { ops.push(["clearRect", a]); },
        putImageData(img, x, y) { this._lastImg = img; ops.push(["putImageData", x, y]); },
        getImageData: () => ({ data: new Uint8ClampedArray(node.width * node.height * 4) }),
        drawImage(...a) { ops.push(["drawImage", a.length]); },
        save() { ops.push(["save"]); },
        restore() { ops.push(["restore"]); },
        beginPath() { ops.push(["beginPath"]); },
        rect(...a) { ops.push(["rect", a]); },
        clip() { ops.push(["clip"]); },
        fillRect(...a) { ops.push(["fillRect", a]); },
      };
    },
    toBlob(cb) { cb(new Blob([new Uint8Array([1, 2, 3, 4])], { type: "image/png" })); },
  };
  return node;
}

async function makeFakeWorkerClass() {
  const maskMod = await import("../tools/World-Book/tools/World-Portal/assets/js/refinement/mask-intelligence.js");
  const rasterMod = await import("../tools/World-Book/tools/World-Portal/assets/js/refinement/raster-intelligence.js");
  const coreMod = await import("../tools/World-Book/tools/World-Portal/assets/js/refinement/evidence-assimilation-core.js");
  const workerPath = path.join(ROOT, "tools/World-Book/tools/World-Portal/assets/js/refinement/refinement-worker.js");
  const workerSrc = fs.readFileSync(workerPath, "utf8")
    .replace(/^import\s+[\s\S]*?from\s+["'][^"']+["'];?\s*$/gm, "");

  return class FakeWorker {
    constructor() {
      this._listeners = new Map();
      const selfScope = {
        onmessage: null,
        postMessage: (data) => {
          queueMicrotask(() => {
            for (const fn of this._listeners.get("message") || []) fn({ data });
          });
        },
      };
      const ctx = {
        self: selfScope,
        ...maskMod,
        ...rasterMod,
        ...coreMod,
        Uint8Array, Uint8ClampedArray, Uint16Array, Int32Array, Float32Array, Float64Array,
        Math, Number, Array, Object, Map, Set, String, Error,
      };
      vm.runInNewContext(workerSrc, ctx, { filename: "refinement-worker.js" });
      this._self = selfScope;
    }
    addEventListener(type, fn) { if (!this._listeners.has(type)) this._listeners.set(type, []); this._listeners.get(type).push(fn); }
    postMessage(msg) { this._self.onmessage?.({ data: msg }); }
    terminate() { this.terminated = true; }
  };
}

async function installBrowserGlobals(rgbaByBlob) {
  const prev = {
    window: globalThis.window,
    document: globalThis.document,
    Worker: globalThis.Worker,
    ImageData: globalThis.ImageData,
    createImageBitmap: globalThis.createImageBitmap,
    navigator: globalThis.navigator,
    URL: globalThis.URL,
    fetch: globalThis.fetch,
  };
  const downloads = [];
  const copied = [];
  let clipboardFail = false;

  globalThis.window = { setTimeout: () => 0 };
  globalThis.fetch = async (url) => {
    const filePath = typeof url === "string" && url.startsWith("file://")
      ? fileURLToPath(url)
      : (url instanceof URL && url.protocol === "file:" ? fileURLToPath(url) : null);
    if (filePath && fs.existsSync(filePath)) {
      const text = fs.readFileSync(filePath, "utf8");
      return { ok: true, status: 200, text: async () => text, arrayBuffer: async () => Buffer.from(text) };
    }
    return { ok: false, status: 404, text: async () => "" };
  };
  globalThis.ImageData = class FakeImageData {
    constructor(a, b, c) {
      if (a instanceof Uint8ClampedArray) { this.data = a; this.width = b; this.height = c; }
      else { this.width = a; this.height = b; this.data = new Uint8ClampedArray(a * b * 4); }
    }
  };
  globalThis.Worker = await makeFakeWorkerClass();
  globalThis.createImageBitmap = async (blob) => {
    const entry = rgbaByBlob.get(blob) || { width: 6, height: 6, rgba: new Uint8ClampedArray(6 * 6 * 4) };
    return { width: entry.width, height: entry.height, _rgba: entry.rgba, close() {} };
  };
  globalThis.document = {
    body: makeDomNode("body"),
    createElement(tag) {
      const n = makeDomNode(tag);
      if (tag === "canvas") {
        let drawn = null;
        n.getContext = () => ({
          clearRect() {},
          putImageData(img) { drawn = img.data; },
          drawImage(src) { if (src?._rgba) drawn = src._rgba; },
          getImageData: (_x, _y, w, h) => ({ data: drawn && drawn.length === w * h * 4 ? new Uint8ClampedArray(drawn) : new Uint8ClampedArray(w * h * 4) }),
          save() {}, restore() {}, beginPath() {}, rect() {}, clip() {}, fillRect() {},
        });
      }
      if (tag === "a") {
        n.click = () => downloads.push(n.download);
      }
      return n;
    },
  };
  Object.defineProperty(globalThis, "navigator", {
    configurable: true,
    value: {
      clipboard: {
        async writeText(txt) {
          if (clipboardFail) throw new Error("no clipboard");
          copied.push(txt);
        },
      },
    },
  });
  globalThis.URL.createObjectURL = () => "blob:fake";
  globalThis.URL.revokeObjectURL = () => {};

  return {
    downloads,
    copied,
    setClipboardFail(v) { clipboardFail = v; },
    restore() {
      globalThis.window = prev.window;
      globalThis.document = prev.document;
      globalThis.Worker = prev.Worker;
      globalThis.ImageData = prev.ImageData;
      globalThis.createImageBitmap = prev.createImageBitmap;
      Object.defineProperty(globalThis, "navigator", { configurable: true, value: prev.navigator });
      globalThis.URL = prev.URL;
      globalThis.fetch = prev.fetch;
    },
  };
}

function makeRasterBlob(rgbaByBlob, w, h, fillFn) {
  const rgba = new Uint8ClampedArray(w * h * 4);
  for (let y = 0; y < h; y += 1) {
    for (let x = 0; x < w; x += 1) {
      const [r, g, b, a] = fillFn(x, y);
      const i = (y * w + x) * 4;
      rgba[i] = r; rgba[i + 1] = g; rgba[i + 2] = b; rgba[i + 3] = a;
    }
  }
  const blob = new Blob([rgba], { type: "image/png" });
  rgbaByBlob.set(blob, { width: w, height: h, rgba });
  return blob;
}

test("orogen-refinement-engine: full raster ops (analyze, compare, renderCompare, masks, heightmaps, visual, zones, blobs)", async () => {
  const rgbaByBlob = new Map();
  const env = await installBrowserGlobals(rgbaByBlob);
  try {
    const { createOrogenRefinementEngine } = await import("../tools/World-Book/tools/World-Portal/assets/js/refinement/orogen-refinement-engine.js");
    const engine = createOrogenRefinementEngine();

    const maskA = { id: "m1", type: "binary-land-mask", blob: makeRasterBlob(rgbaByBlob, 8, 8, (x, y) => (x >= 1 && x <= 6 && y >= 1 && y <= 6 ? [255, 255, 255, 255] : [0, 0, 0, 255])) };
    const maskB = { id: "m2", type: "orogen-land-mask", blob: makeRasterBlob(rgbaByBlob, 8, 8, (x, y) => (x >= 2 && x <= 6 && y >= 2 && y <= 6 ? [255, 255, 255, 255] : [0, 0, 0, 255])) };
    const heightA = { id: "h1", type: "procedural-heightmap", blob: makeRasterBlob(rgbaByBlob, 8, 8, (x, y) => { const v = (x + y) * 16; return [v, v, v, 255]; }) };
    const heightB = { id: "h2", type: "orogen-land-heightmap", blob: makeRasterBlob(rgbaByBlob, 8, 8, (x, y) => { const v = Math.min(255, (x * 20) + 40); return [v, v, v, 255]; }) };
    const climate = { id: "v1", type: "climate", blob: makeRasterBlob(rgbaByBlob, 8, 8, (x) => (x < 4 ? [30, 140, 220, 255] : [200, 160, 60, 255])) };
    const visualA = { id: "va", type: "visual-map", blob: makeRasterBlob(rgbaByBlob, 8, 8, (x) => (x < 4 ? [40, 120, 200, 255] : [190, 150, 70, 255])) };
    const visualB = { id: "v2", type: "visual-map", blob: makeRasterBlob(rgbaByBlob, 8, 8, () => [80, 180, 90, 255]) };

    await assert.rejects(() => engine.load({}), /no image data/);
    const loaded1 = await engine.load(maskA);
    const loaded2 = await engine.load(maskA);
    assert.equal(loaded1, loaded2);

    const aMask = await engine.analyze(maskA, 4);
    assert.ok((aMask.landPixelCount ?? aMask.landPixels ?? aMask.foregroundPixels ?? 0) > 0);
    const aHeight = await engine.analyze(heightA);
    assert.ok(Number.isFinite(aHeight.maximumElevation ?? aHeight.max ?? aHeight.meanElevation ?? 0));
    const aClimate = await engine.analyze(climate);
    assert.match(aClimate.note, /no legend was supplied/);
    const aVisual = await engine.analyze(visualB);
    assert.equal(aVisual.note, "Visual raster intelligence");

    assert.equal(await engine.compareAnalysis(maskA, heightA), null);
    assert.equal(await engine.compareAnalysis(null, maskA), null);
    assert.ok(await engine.compareAnalysis(maskA, maskB));
    assert.ok(await engine.compareAnalysis(heightA, heightB));
    assert.ok(await engine.compareAnalysis(visualA, visualB));

    const canvas = makeDomNode("canvas");
    await engine.renderCompare(canvas, maskA, null);
    await engine.renderCompare(canvas, maskA, maskB, "difference", 0.5);
    await engine.renderCompare(canvas, maskA, maskB, "side-by-side", 0.5);
    await engine.renderCompare(canvas, maskA, maskB, "swipe", 0.4);
    await engine.renderCompare(canvas, maskA, maskB, "blend", 0.6);

    const merged = await engine.mergeMasks(maskA, maskB, "union", 4);
    assert.equal(merged.type, "repaired-mask");
    const conf = await engine.confidence(maskA, maskB);
    assert.equal(conf.type, "confidence-map");
    await assert.rejects(() => engine.consensus([maskA], 1), /at least two mask/);
    const cons = await engine.consensus([maskA, maskB], 2, 4);
    assert.equal(cons.type, "repaired-mask");

    const blended = await engine.blendHeightmaps(heightA, heightB, { maskLayer: maskA, weightB: 0.4, detailStrength: 0.2, contrast: 1.1, smoothing: 1 });
    assert.equal(blended.type, "composite-heightmap");
    await assert.rejects(() => engine.medianHeightmaps([heightA]), /at least two heightmap/);
    const med = await engine.medianHeightmaps([heightA, heightB], maskA);
    assert.equal(med.type, "composite-heightmap");

    await assert.rejects(() => engine.compositeVisual(climate, visualB, null), /canonical coastline/);
    const comp = await engine.compositeVisual(climate, visualB, maskA, 0.8);
    assert.equal(comp.type, "visual-map");

    await assert.rejects(() => engine.buildFeatureMask(null, []), /canonical coastline/);
    const feat = await engine.buildFeatureMask(maskA, [{ layer: maskB, weight: 1 }], { minimumIslandArea: 2 });
    assert.equal(feat.type, "repaired-mask");

    await assert.rejects(() => engine.assimilateHeightEvidence(null, [], maskA), /source heightmap/);
    await assert.rejects(() => engine.assimilateHeightEvidence(heightA, [], null), /coastline mask/);
    const assim = await engine.assimilateHeightEvidence(heightA, [{ layer: heightB, weight: 1 }], maskA, { detailStrength: 0.3 });
    assert.equal(assim.type, "composite-heightmap");

    const clipped = await engine.clipHeightmapToMask(heightA, maskA, { coastFloor: 5 });
    assert.equal(clipped.type, "composite-heightmap");
    const climMeta = await engine.extractClimateMetadata(climate, maskA);
    assert.ok(climMeta);
    const zones = await engine.buildEnvironmentalZones(climate, maskA, { zoneCount: 4 });
    assert.equal(zones.type, "classified-regions");

    assert.ok(await engine.resultToBlob(zones));
    assert.ok(await engine.resultToBlob(merged));
    engine.drawResult(canvas, zones);
    engine.drawResult(canvas, merged);
    engine.clearCache();
    engine.dispose();
  } finally {
    env.restore();
  }
});

test("lab-intelligence-controller: build, overview filter/sort, copy/download/zip actions and clipboard fallback", async () => {
  const rgbaByBlob = new Map();
  const env = await installBrowserGlobals(rgbaByBlob);
  try {
    const { createOrogenRefinementEngine } = await import("../tools/World-Book/tools/World-Portal/assets/js/refinement/orogen-refinement-engine.js");
    const { createLabIntelligenceController } = await import("../tools/World-Book/tools/World-Portal/assets/js/refinement/lab-intelligence-controller.js");
    const engine = createOrogenRefinementEngine();

    const maskBlob = makeRasterBlob(rgbaByBlob, 6, 6, (x, y) => (x > 0 && x < 5 && y > 0 && y < 5 ? [255, 255, 255, 255] : [0, 0, 0, 255]));
    const maskBlob2 = makeRasterBlob(rgbaByBlob, 6, 6, (x, y) => (x > 1 && x < 5 && y > 1 && y < 5 ? [255, 255, 255, 255] : [0, 0, 0, 255]));
    const hBlob = makeRasterBlob(rgbaByBlob, 6, 6, (x) => [x * 40, x * 40, x * 40, 255]);
    const vBlob = makeRasterBlob(rgbaByBlob, 6, 6, () => [60, 120, 200, 255]);

    const record = {
      id: "world-1",
      name: "Aethelgard",
      assets: {
        canonical: { maskLayerId: "L1", heightLayerId: "L3", visualLayerId: "L4" },
        layers: [
          { id: "L1", name: "Coast A", type: "binary-land-mask", sessionId: "S1", width: 6, height: 6, status: "ready", blob: maskBlob, evidence: { trust: { coastline: 0.9 } } },
          { id: "L2", name: "Coast B", type: "orogen-land-mask", sessionId: "S1", width: 6, height: 6, status: "ready", blob: maskBlob2, candidate: { candidateStyle: "hybrid", selected: true }, anomalyFlags: ["tiny"] },
          { id: "L3", name: "Elev A", type: "procedural-heightmap", sessionId: "S1", width: 6, height: 6, status: "ready", blob: hBlob },
          { id: "L4", name: "Map A", type: "visual-map", sessionId: "S1", width: 6, height: 6, status: "ready", blob: vBlob },
        ],
        analysisSessions: [{ id: "S1", name: "Session 1" }],
        refinementPasses: [],
        exportAudits: [{ status: "passed", at: "2027-01-01" }],
      },
    };

    const view = {
      intelligencePanel: makeDomNode("section"),
      intelligenceLayers: makeDomNode("select"),
      intelligenceCounts: makeDomNode("span"),
      intelligenceCopyFormat: Object.assign(makeDomNode("select"), { value: "pretty" }),
      intelligenceMode: Object.assign(makeDomNode("select"), { value: "standard" }),
      intelligenceFilter: Object.assign(makeDomNode("select"), { value: "all" }),
      intelligenceSort: Object.assign(makeDomNode("select"), { value: "name" }),
      intelligenceOverview: makeDomNode("div"),
      intelligenceSummary: makeDomNode("div"),
      intelligenceFull: Object.assign(makeDomNode("input"), { checked: false }),
      buildIntelligence: makeDomNode("button"),
      copyBriefing: makeDomNode("button"),
      copyAllIntelligence: makeDomNode("button"),
      copySessionIntelligence: makeDomNode("button"),
      copySelectedIntelligence: makeDomNode("button"),
      copyMissionIntelligence: makeDomNode("button"),
      copyCandidateIntelligence: makeDomNode("button"),
      copyComparisonMatrix: makeDomNode("button"),
      copyExportAudit: makeDomNode("button"),
      downloadBriefing: makeDomNode("button"),
      downloadAllIntelligence: makeDomNode("button"),
      downloadExportAudit: makeDomNode("button"),
      downloadIntelligenceZip: makeDomNode("button"),
      sendIntelligenceToEve: makeDomNode("button"),
    };

    const statuses = [];
    const autosaves = [];
    const controller = createLabIntelligenceController({
      portal: { getActiveRecord: () => record },
      view,
      engine,
      autosave: { schedule: (m) => autosaves.push(m) },
      setStatus: (m, err) => statuses.push({ m, err: !!err }),
      getActiveSessionId: () => "S1",
    });

    await view.buildIntelligence.click();
    assert.ok(autosaves.includes("Lab intelligence refreshed"));
    assert.ok(view.intelligenceOverview.children.length > 0);

    // Filter & sort variations
    for (const f of ["mask", "heightmap", "visual", "canonical", "candidate", "anomaly", "all"]) {
      view.intelligenceFilter.value = f;
      await view.intelligenceFilter.change();
    }
    for (const s of ["trust", "land", "components", "status", "name"]) {
      view.intelligenceSort.value = s;
      await view.intelligenceSort.change();
    }

    // Error paths when nothing selected
    await view.copySelectedIntelligence.click();
    await view.copyComparisonMatrix.click();
    assert.ok(statuses.some((s) => s.err && /Select/.test(s.m)));

    // Select 2 compatible mask layers
    view.intelligenceLayers.selectedOptions = [{ value: "L1" }, { value: "L2" }];
    view.intelligenceCopyFormat.value = "markdown";
    await view.copySelectedIntelligence.click();
    await view.copyComparisonMatrix.click();
    view.intelligenceCopyFormat.value = "compact";
    await view.copyAllIntelligence.click();
    await view.copySessionIntelligence.click();
    await view.copyCandidateIntelligence.click();
    await view.copyMissionIntelligence.click();
    await view.copyExportAudit.click();
    await view.copyBriefing.click();
    assert.ok(env.copied.length >= 6);

    // Clipboard failure falls back to downloadBlob
    env.setClipboardFail(true);
    await view.copyExportAudit.click();
    assert.ok(statuses.some((s) => /downloaded instead/.test(s.m)));

    // Downloads & ZIP
    await view.downloadBriefing.click();
    await view.downloadAllIntelligence.click();
    await view.downloadExportAudit.click();
    await view.downloadIntelligenceZip.click();
    assert.ok(env.downloads.some((f) => f.endsWith(".zip")));

    controller.refresh();
    await view.intelligenceMode.change();
    controller.clearCache();
    engine.dispose();
  } finally {
    env.restore();
  }
});
