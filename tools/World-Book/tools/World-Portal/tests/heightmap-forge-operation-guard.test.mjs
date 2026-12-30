import test from "node:test";
import assert from "node:assert/strict";

import {
  createHeightmapOperationGuard, isHeightmapOperationCancelled,
} from "../assets/js/heightmap/heightmap-forge-operation-guard.js";

test("Forge operation guard rejects an A to B to A world race", () => {
  let worldId = "world-a";
  let sourceRevision = 1;
  const guard = createHeightmapOperationGuard({
    getWorldId: () => worldId,
    getSourceRevision: () => sourceRevision,
  });
  const oldA = guard.begin("send", worldId);
  worldId = "world-b";
  guard.advanceWorld();
  worldId = "world-a";
  guard.advanceWorld();
  assert.equal(guard.isCurrent(oldA), false);
  assert.throws(() => guard.assertCurrent(oldA), isHeightmapOperationCancelled);
});

test("Forge operation guard rejects superseded work and a reloaded source", () => {
  let worldId = "world-a";
  let sourceRevision = 4;
  const guard = createHeightmapOperationGuard({
    getWorldId: () => worldId,
    getSourceRevision: () => sourceRevision,
  });
  const firstPreview = guard.begin("preview", worldId);
  const secondPreview = guard.begin("preview", worldId);
  assert.equal(guard.isCurrent(firstPreview), false);
  assert.equal(guard.isCurrent(secondPreview), true);
  const pendingSave = guard.begin("save", worldId);
  sourceRevision += 1;
  assert.equal(guard.isCurrent(pendingSave), false);
});
test("Forge worker rejects failed transfers, restarts after a crash, and remains closed after disposal", async () => {
  const previous = globalThis.Worker;
  const workers = [];
  let failConstructor = true, failFirstPost = true;
  class FakeWorker {
    constructor() {
      if (failConstructor) { failConstructor = false; throw new Error("worker unavailable"); }
      this.listeners = new Map(); this.terminated = false;
      this.failPost = failFirstPost; failFirstPost = false; workers.push(this);
    }
    addEventListener(type, cb) { this.listeners.set(type, cb); }
    postMessage(message) { this.last = message; if (this.failPost) throw new Error("clone failed"); }
    emit(type, event) { this.listeners.get(type)?.(event); }
    terminate() { this.terminated = true; }
  }
  globalThis.Worker = FakeWorker;
  try {
    const { createHeightmapWorkerClient } = await import("../assets/js/heightmap/heightmap-worker-client.js");
    const client = createHeightmapWorkerClient();
    let progress = 0;
    const payload = () => ({ rgba: new Uint8ClampedArray([0,0,0,255]), width: 1, height: 1, settings: {}, onProgress: () => progress++ });
    assert.equal(workers.length, 0, "boot should not create the optional worker");
    await assert.rejects(client.process(payload()), /worker unavailable/);
    await assert.rejects(client.process(payload()), /clone failed/);
    workers[0].emit("message", { data: { type: "progress", id: workers[0].last.id } });
    assert.equal(progress, 0, "failed post must release its request");
    workers[0].failPost = false;
    const inflight = client.process(payload());
    workers[0].emit("error", { message: "worker crashed" });
    await assert.rejects(inflight, /worker crashed/);
    assert.equal(workers[0].terminated, true);
    const recovered = client.process(payload());
    assert.equal(workers.length, 2);
    const id = workers[1].last.id;
    workers[0].emit("message", { data: { type: "result", id, value: "stale" } });
    workers[1].emit("message", { data: { type: "result", id, value: "current" } });
    assert.equal((await recovered).value, "current");
    const undecodable = client.process(payload());
    workers[1].emit("messageerror", {});
    await assert.rejects(undecodable, /decode/i);
    const closing = client.process(payload());
    client.dispose();
    await assert.rejects(closing, /closed/);
    await assert.rejects(client.process(payload()), /closed/);
    assert.equal(workers.length, 3);
  } finally {
    globalThis.Worker = previous;
  }
});
test("Refinement worker preserves caller buffers and rejects pending work on disposal", async () => {
  const previous = globalThis.Worker;
  const workers = [];
  class FakeWorker {
    constructor() { this.listeners = new Map(); workers.push(this); }
    addEventListener(type, cb) { this.listeners.set(type, cb); }
    postMessage(message, transfers) { this.last = message; this.transfers = transfers; }
    emit(type, event) { if (this.listeners.has(type)) this.listeners.get(type)(event); else this["on"+type]?.(event); }
    terminate() { this.terminated = true; }
  }
  globalThis.Worker = FakeWorker;
  try {
    const { createRefinementWorker } = await import("../assets/js/refinement/refinement-worker-client.js");
    const client = createRefinementWorker();
    const source = new Uint8Array([1,2,3]);
    const pending = client.run("analyze-mask", { gray: source });
    const worker = workers[0];
    assert.notEqual(worker.last.payload.gray, source);
    assert.deepEqual(worker.last.payload.gray, source);
    assert.equal(worker.transfers[0], worker.last.payload.gray.buffer);
    worker.emit("message", { data: { id: worker.last.id, result: { land: 3 } } });
    assert.deepEqual(await pending, { land: 3 });
    const closing = client.run("analyze-mask", {gray:source});
    const closedResult = closing.then(() => "resolved", e => e.message);
    client.dispose();
    assert.match(await Promise.race([closedResult, new Promise(r => setImmediate(() => r("hung")))]), /closed/i);
    await assert.rejects(client.run("analyze-mask", {gray:source}), /closed/i);
    assert.equal(workers.length, 1);
  } finally { globalThis.Worker = previous; }
});

test("Refinement raster cache follows immutable blob identity and does not revive cleared work", async () => {
  const oldBitmap = globalThis.createImageBitmap, oldDocument = globalThis.document;
  const blobA = new Blob(["A"]), blobB = new Blob(["B"]), blobC = new Blob(["C"]);
  const releases = [], calls = [];
  globalThis.createImageBitmap = blob => {
    calls.push(blob);
    return new Promise(resolve => releases.push(() => resolve({ width: 1, height: 1, value: blob === blobA ? 10 : blob === blobB ? 90 : 180, close() {} })));
  };
  globalThis.document = {createElement() {
    let value = 0;
    return {getContext: () => ({
      drawImage(bitmap) { value = bitmap.value; },
      getImageData() { return {data: new Uint8ClampedArray([value,value,value,255])}; },
    })};
  }};
  try {
    const {createOrogenRefinementEngine} = await import("../assets/js/refinement/orogen-refinement-engine.js");
    const engine = createOrogenRefinementEngine();
    const layer = blob => ({id: "same-layer-id", width: 1, height: 1, blob});
    const old = engine.load(layer(blobA));
    engine.clearCache();
    releases.shift()();
    assert.equal((await old).gray[0], 10);
    const current = engine.load(layer(blobB));
    assert.equal(calls.length, 2, "same ID in another world must decode its own raster");
    releases.shift()();
    assert.equal((await current).gray[0], 90);
    assert.equal((await engine.load(layer(blobB))).gray[0], 90);
    assert.equal(calls.length, 2, "same immutable blob and dimensions should be reused");
    const replacement = engine.load(layer(blobC));
    assert.equal(calls.length, 3, "replacement under the same ID must decode new bytes");
    releases.shift()();
    assert.equal((await replacement).gray[0], 180);
    engine.clearCache();
    const reloaded = engine.load(layer(blobC));
    assert.equal(calls.length, 4, "cleared raster must be decoded again");
    releases.shift()();
    assert.equal((await reloaded).gray[0], 180);
    const pendingBeforeClear = engine.load(layer(blobA), 2, 2);
    engine.clearCache();
    releases.shift()();
    await pendingBeforeClear;
    const afterClear = engine.load(layer(blobA), 2, 2);
    assert.equal(calls.length, 6, "late completion must not repopulate the new cache, even for the same blob");
    releases.shift()();
    await afterClear;
    engine.dispose();
  } finally {
    globalThis.createImageBitmap = oldBitmap;
    globalThis.document = oldDocument;
  }
});
