import test from "node:test";
import assert from "node:assert/strict";

class MiniClassList {
  constructor(initial = "") {
    this.set = new Set(String(initial).split(/\s+/).filter(Boolean));
  }
  add(...names) { names.forEach((n) => n && this.set.add(n)); }
  remove(...names) { names.forEach((n) => this.set.delete(n)); }
  contains(name) { return this.set.has(name); }
  toggle(name, force) {
    const on = force === undefined ? !this.set.has(name) : !!force;
    if (on) this.set.add(name); else this.set.delete(name);
    return on;
  }
}

class MiniEl {
  constructor(tag = "div") {
    this.tagName = String(tag).toUpperCase();
    this.id = "";
    this.children = [];
    this.parentNode = null;
    this.attributes = new Map();
    this.dataset = {};
    this.style = {};
    this.listeners = new Map();
    this.classList = new MiniClassList();
    this.textContent = "";
    this.value = "";
    this.checked = false;
    this.disabled = false;
    this.hidden = false;
    this.inert = false;
    this.files = [];
    this.clicked = 0;
    this._innerHTML = "";
  }
  get className() { return [...this.classList.set].join(" "); }
  set className(val) { this.classList = new MiniClassList(val); }
  get innerHTML() { return this._innerHTML; }
  set innerHTML(html) {
    this._innerHTML = String(html || "");
    this.children = [];
    const re = /<([a-zA-Z0-9-]+)([^>]*)>/g;
    let m;
    while ((m = re.exec(this._innerHTML))) {
      const child = new MiniEl(m[1]);
      const attrs = m[2] || "";
      const idM = attrs.match(/\bid="([^"]+)"/);
      const clsM = attrs.match(/\bclass="([^"]+)"/);
      if (idM) child.id = idM[1];
      if (clsM) child.className = clsM[1];
      if (/\bchecked\b/.test(attrs)) child.checked = true;
      if (/\bdisabled\b/.test(attrs)) child.disabled = true;
      if (/\bhidden\b/.test(attrs)) child.hidden = true;
      this.appendChild(child);
    }
  }
  setAttribute(k, v) { this.attributes.set(k, String(v)); }
  getAttribute(k) { return this.attributes.get(k) ?? null; }
  appendChild(el) {
    if (el.parentNode) el.remove();
    el.parentNode = this;
    this.children.push(el);
    return el;
  }
  append(...els) { els.forEach((el) => this.appendChild(el)); }
  replaceChildren(...els) {
    this.children.forEach((c) => { c.parentNode = null; });
    this.children = [];
    els.forEach((el) => this.appendChild(el));
  }
  remove() {
    if (!this.parentNode) return;
    this.parentNode.children = this.parentNode.children.filter((c) => c !== this);
    this.parentNode = null;
  }
  addEventListener(type, fn) {
    if (!this.listeners.has(type)) this.listeners.set(type, []);
    this.listeners.get(type).push(fn);
  }
  removeEventListener(type, fn) {
    if (!this.listeners.has(type)) return;
    this.listeners.set(type, this.listeners.get(type).filter((f) => f !== fn));
  }
  dispatchEvent(ev) {
    const list = this.listeners.get(ev.type) || [];
    for (const fn of [...list]) fn(ev);
    return true;
  }
  click() {
    this.clicked += 1;
    this.dispatchEvent({ type: "click", target: this });
  }
  _walk(out = []) {
    for (const c of this.children) { out.push(c); c._walk(out); }
    return out;
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  querySelectorAll(sel) {
    const parts = sel.split(",").map((s) => s.trim()).filter(Boolean);
    return this._walk().filter((el) => parts.some((p) => {
      if (p.startsWith("#")) return el.id === p.slice(1);
      if (p.startsWith(".")) return el.classList.contains(p.slice(1));
      return el.tagName === p.toUpperCase();
    }));
  }
}

function installDomEnv() {
  const prevDoc = globalThis.document;
  const prevWin = globalThis.window;
  const prevFetch = globalThis.fetch;
  const body = new MiniEl("body");
  const ids = new Map();
  for (const id of [
    "openRefinementMission", "refinementMissionSummary", "viewport",
    "outerToolsPanel", "outerToolList", "outerToolCount", "outerToolSummary",
  ]) {
    const el = new MiniEl("div");
    el.id = id;
    body.appendChild(el);
    ids.set(id, el);
  }
  const winListeners = new Map();
  const dispatched = [];
  const doc = {
    body,
    createElement: (tag) => new MiniEl(tag),
    getElementById: (id) => ids.get(id) || body.querySelector(`#${id}`),
  };
  const win = {
    location: { href: "http://127.0.0.1:4173/", origin: "http://127.0.0.1:4173" },
    addEventListener: (t, fn) => { if (!winListeners.has(t)) winListeners.set(t, []); winListeners.get(t).push(fn); },
    removeEventListener: (t, fn) => { winListeners.set(t, (winListeners.get(t) || []).filter((f) => f !== fn)); },
    dispatchEvent: (ev) => {
      dispatched.push(ev);
      for (const fn of [...(winListeners.get(ev.type) || [])]) fn(ev);
      return true;
    },
    requestIdleCallback: (fn) => fn(),
    setTimeout,
    clearTimeout,
    open: () => null,
  };
  globalThis.document = doc;
  globalThis.window = win;
  return {
    doc, win, dispatched, ids,
    restore() {
      globalThis.document = prevDoc;
      globalThis.window = prevWin;
      globalThis.fetch = prevFetch;
    },
  };
}

function makeWorldRecord(id = "world-1", name = "Aerth") {
  return {
    id,
    name,
    surface: { textureBlob: null, width: 64, height: 32 },
    assets: {
      layers: [
        { id: "v1", name: "Visual 1", role: "visual", type: "visual-surface", width: 64, height: 32, blob: { size: 10 }, sessionId: null, metadata: {} },
        { id: "m1", name: "Mask 1", role: "mask", type: "binary-land-mask", width: 64, height: 32, blob: { size: 10 }, sessionId: null, metadata: {} },
        { id: "h1", name: "Height 1", role: "heightmap", type: "procedural-heightmap", width: 64, height: 32, blob: { size: 10 }, sessionId: null, metadata: {} },
      ],
      canonical: { visualLayerId: "v1", maskLayerId: "m1", heightmapLayerId: "h1" },
      analysisSessions: [],
      orogen: {},
    },
  };
}

test("World Portal refinement-mission-controller: create, export, import, Eve flow, candidates, and rollback", async () => {
  const env = installDomEnv();
  try {
    const { createRefinementMissionMode } = await import("../tools/World-Book/tools/World-Portal/assets/js/mission/refinement-mission-controller.js");
    const { WORLD_PORTAL_STATE_EVENT } = await import("../tools/World-Book/tools/World-Portal/assets/js/world/world-events.js");

    const rec = makeWorldRecord();
    let isBuiltin = true;
    const flushes = [];
    const labCalls = [];
    let validatedPlan = false;
    let planPaused = true;

    const portal = {
      activeWorldId: rec.id,
      getActiveRecord: () => rec,
      getActiveWorld: () => ({ id: rec.id, name: rec.name, builtin: isBuiltin }),
      getActiveSurface: () => rec.surface,
    };
    const sceneApi = { setWorldSurface: async () => {} };
    const autosave = { flush: async (r) => flushes.push(r), schedule: (r) => flushes.push(r) };
    const heightmapForge = { open: () => labCalls.push("forge-open") };
    const orogenLab = {
      engine: {
        analyze: async (layer) => ({ relief: 40, maximumElevation: 120, anomalyFlags: layer.role === "mask" ? ["minor-edge"] : [] }),
        compareAnalysis: async (a) => (a.role === "mask"
          ? { intersectionOverUnion: 0.91, pixelAgreement: 0.95 }
          : { correlation: 0.94, meanAbsoluteError: 1.5 }),
      },
      open: () => labCalls.push("lab-open"),
      selectLayers: (arg) => labCalls.push(["selectLayers", arg]),
      exportInputSet: async (opts) => ({
        generatedOutputLayerIds: { maskLayerId: "m1", heightmapLayerId: "h1" },
        files: { mask: { sha256: "aaa", width: 64, height: 32 }, heightmap: { sha256: "bbb", width: 64, height: 32 } },
        opts,
      }),
      importSessionFiles: async (files, meta) => {
        const maskLayer = { id: "ret-m1", name: "Returned Mask", role: "mask", type: "orogen-land-mask", width: 32, height: 16, sessionId: "sess-1", metadata: { role: "mask" } };
        const hLayer = { id: "ret-h1", name: "Returned Height", role: "heightmap", type: "orogen-land-heightmap", width: 32, height: 16, sessionId: "sess-1", metadata: { role: "heightmap" } };
        rec.assets.layers.push(maskLayer, hLayer);
        const session = { id: "sess-1", name: meta.name, layerIds: ["ret-m1", "ret-h1"], status: "imported" };
        rec.assets.analysisSessions.push(session);
        return { session, layers: [maskLayer, hLayer] };
      },
    };
    const eveGuided = {
      open: () => labCalls.push("eve-open"),
      setAccuracy: (p) => labCalls.push(["accuracy", p]),
      exportContext: async () => ({ manifest: { contextHash: "h123", exportedAt: "2027-01-01T00:00:00Z", accuracyProfile: "balanced" } }),
      hasValidatedPlan: () => validatedPlan,
      applyPlan: async () => (planPaused ? { paused: true } : { paused: false }),
    };
    const missionOrchestrator = { selectCandidate: async (arg) => labCalls.push(["selectCandidate", arg]) };

    const mode = createRefinementMissionMode({ portal, sceneApi, autosave, heightmapForge, orogenLab, eveGuided, missionOrchestrator });
    mode.open();
    await assert.rejects(() => mode.createMission(), /Export Earth as a custom world/);

    isBuiltin = false;
    const created = await mode.createMission();
    assert.ok(created.id);
    assert.equal(mode.getActiveMission().id, created.id);

    // Export baseline -> awaiting-orogen.
    const exp = await mode.exportBaseline();
    assert.equal(exp.generatedOutputLayerIds.maskLayerId, "m1");
    assert.equal(mode.getActiveMission().stage, "awaiting-orogen");

    // Import results with dimension mismatch under strictMatching adds anomaly.
    await assert.rejects(() => mode.importResults([]), /Choose the Orogen result images/);
    const imported = await mode.importResults([
      { name: "run1_land_mask.png" },
      { name: "run1_land_heightmap.png" },
    ]);
    assert.equal(imported.length, 1);
    assert.equal(mode.getActiveMission().stage, "results-imported");
    assert.ok(mode.getActiveMission().latestComparison.anomalies.some((a) => /dimensions/i.test(a.issue)));

    // Export Eve context + review/pause/apply events + candidate preview/selection.
    const ctx = await mode.askEve();
    assert.equal(ctx.manifest.contextHash, "h123");
    assert.equal(mode.getActiveMission().stage, "eve-context-ready");

    env.win.dispatchEvent(new CustomEvent(WORLD_PORTAL_STATE_EVENT, {
      detail: { key: "evePlanReviewed", plan: { title: "Plan A", summary: "Fix coast" }, validation: { valid: true, requiresConfirmation: false } },
    }));
    assert.equal(mode.getActiveMission().stage, "eve-plan-ready");

    // Primary click applies validated Eve plan -> pauses for review, then resumes & completes.
    const primary = env.doc.getElementById("missionPrimaryAction");
    primary.click(); // unvalidated -> opens Eve
    await new Promise((r) => setTimeout(r, 10));
    validatedPlan = true;
    primary.click(); // paused -> review-required
    await new Promise((r) => setTimeout(r, 10));
    assert.equal(mode.getActiveMission().stage, "review-required");

    // Populate candidate set and exercise preview + select + resume apply.
    created.candidateSets = [{
      candidates: [{
        id: "cand-1", label: "Hybrid Candidate", status: "provisional",
        maskLayerId: "m1", heightmapLayerId: "h1", settings: { coastFloor: 0.05 },
        summary: { landPixels: 500, componentCount: 2, recoveredCoastlinePixels: 20, preservedCompanionIslands: 1, rejectedRemoteComponents: 0, minimumElevation: 0, maximumElevation: 100, supportAgreement: true, orogenReady: true },
      }],
    }];
    created.selectedCandidateId = "cand-1";
    mode.refresh();
    env.doc.getElementById("missionPreviewCandidate").click();
    env.doc.getElementById("missionSelectCandidate").click();
    await new Promise((r) => setTimeout(r, 10));
    assert.ok(labCalls.some((c) => Array.isArray(c) && c[0] === "selectCandidate"));

    // Eve plan applied event + rollback to previous checkpoint.
    env.win.dispatchEvent(new CustomEvent(WORLD_PORTAL_STATE_EVENT, {
      detail: { key: "evePlanPaused", result: { pendingDecision: { kind: "choose" } } },
    }));
    env.win.dispatchEvent(new CustomEvent(WORLD_PORTAL_STATE_EVENT, {
      detail: { key: "evePlanApplied", execution: { id: "exec-1" } },
    }));
    assert.equal(mode.getActiveMission().stage, "next-input-ready");

    env.doc.getElementById("missionReturnCheckpoint").click();
    await new Promise((r) => setTimeout(r, 20));
    assert.match(env.doc.getElementById("missionStatus").textContent, /Returned to checkpoint/);

    // UI controls and close.
    env.doc.getElementById("missionAccuracy").value = "high";
    env.doc.getElementById("missionAccuracy").dispatchEvent({ type: "change" });
    env.doc.getElementById("missionIncludeFull").checked = true;
    env.doc.getElementById("missionIncludeFull").dispatchEvent({ type: "change" });
    env.doc.getElementById("missionStrictMatching").checked = false;
    env.doc.getElementById("missionStrictMatching").dispatchEvent({ type: "change" });
    env.doc.getElementById("missionOpenForge").click();
    env.doc.getElementById("missionOpenLab").click();
    env.doc.getElementById("missionOpenEve").click();
    mode.close();
    assert.equal(env.doc.body.querySelector(".mission-overlay").hidden, true);
  } finally {
    env.restore();
  }
});

test("World Portal outer-tool-port-controller: registry, open, overrides, sync toggle, world switch, and destroy", async () => {
  const env = installDomEnv();
  try {
    const toolManifest = {
      tools: [{
        id: "orogen", name: "World Orogen", kind: "outer-tool", available: true,
        entry: "outer/orogen/import.html", generator: "outer/orogen/index.html",
        path: "outer/orogen", commit: "abcdef1234567890", commitShort: "abcdef1", license: "MIT",
      }],
    };
    let syncEnabled = false;
    let syncHandoffId = null;
    globalThis.fetch = async (url, init = {}) => {
      const s = String(url);
      if (s.includes("/api/outer-tools/registry") || s.includes("outer-tools.json")) {
        return { ok: true, status: 200, json: async () => toolManifest };
      }
      if (s.includes("/api/outer-tools/orogen/sync")) {
        if (init.method === "POST") {
          syncEnabled = true;
          syncHandoffId = "h-1";
        } else if (init.method === "DELETE") {
          syncEnabled = false;
          syncHandoffId = null;
        }
        return {
          ok: true, status: 200,
          json: async () => ({
            ok: true, supported: true, syncing: syncEnabled,
            worldKey: "world-1", worldName: "Aerth", handoffId: syncHandoffId,
            toolId: "orogen", sourceCommit: "abcdef1234567890",
            reason: syncEnabled ? "World sync active." : "World sync off.",
          }),
        };
      }
      if (s.includes("update")) {
        return { ok: true, status: 200, json: async () => ({ ok: true, upToDate: true, reason: "Up to date." }) };
      }
      return { ok: true, status: 200, json: async () => ({ ok: true }) };
    };

    const { createOuterToolPort } = await import("../tools/World-Book/tools/World-Portal/assets/js/outer/outer-tool-port-controller.js");
    const { WORLD_PORTAL_STATE_EVENT } = await import("../tools/World-Book/tools/World-Portal/assets/js/world/world-events.js");

    const rec = makeWorldRecord();
    const portal = {
      activeWorldId: rec.id,
      getActiveRecord: () => rec,
      getActiveWorld: () => ({ id: rec.id, name: rec.name }),
    };
    const orogenLab = {
      exportInputSet: async () => ({
        blob: new Blob(["png"]),
        handoffId: "h-1",
        files: { heightmap: { filename: "aerth_heightmap.png", blob: new Blob(["h"]) } },
      }),
      importSessionFiles: async () => ({ session: { id: "s1" }, layers: [] }),
    };
    const autosave = { flush: async () => {}, schedule: () => {} };
    const sceneApi = { getCameraState: () => ({}), setCameraState: () => {} };

    const port = createOuterToolPort({ portal, orogenLab, autosave, sceneApi });
    await new Promise((r) => setTimeout(r, 30));
    assert.equal(port.getTools().length, 1);

    // Open unavailable tool prints hint; open valid tool attaches frame and renders provenance.
    port.open("missing-tool");
    assert.match(env.doc.getElementById("outerPortStatus").textContent, /Outer tool|initialize|checkout|available/i);
    port.open("orogen");
    assert.equal(env.doc.getElementById("outerPortTitle").textContent, "World Orogen");
    assert.match(env.doc.getElementById("outerPortPairState").textContent, /Ready to send/);

    // Layer select override + return files preview + generator/import view toggles + popOut + update check.
    const maskSel = env.doc.getElementById("outerPortMask");
    maskSel.value = "m1";
    maskSel.dispatchEvent({ type: "change" });
    const hSel = env.doc.getElementById("outerPortHeightmap");
    hSel.value = "h1";
    hSel.dispatchEvent({ type: "change" });
    const retFiles = env.doc.getElementById("outerPortReturnFiles");
    retFiles.files = [{ name: "aerth_land_mask.png" }, { name: "notes.txt" }];
    retFiles.dispatchEvent({ type: "change" });
    assert.equal(env.doc.getElementById("outerPortRolePreview").children.length, 2);

    env.doc.getElementById("outerPortOpenGenerator").click();
    env.doc.getElementById("outerPortReopen").click();
    env.doc.getElementById("outerPortPopOut").click();
    assert.match(env.doc.getElementById("outerPortStatus").textContent, /blocked|separate tab/i);
    env.doc.getElementById("outerPortReloadTool").click();
    env.doc.getElementById("outerPortCheckUpdate").click();
    await new Promise((r) => setTimeout(r, 30));

    // Mirror Planet button without synced frame context reports reason cleanly.
    env.doc.getElementById("outerPortMirrorPlanet").click();
    await new Promise((r) => setTimeout(r, 20));

    // World switch event clears selection and reloads frame context.
    env.win.dispatchEvent(new CustomEvent(WORLD_PORTAL_STATE_EVENT, { detail: { key: "activeWorldId" } }));
    await new Promise((r) => setTimeout(r, 20));

    // Refresh registry & close & destroy clean up cleanly.
    await port.refresh();
    port.close();
    port.destroy();
    assert.equal(env.doc.getElementById("outerToolPortOverlay"), null);
  } finally {
    env.restore();
  }
});
