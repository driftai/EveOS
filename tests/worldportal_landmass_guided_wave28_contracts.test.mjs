import test from "node:test";
import assert from "node:assert/strict";
import path from "node:path";
import { pathToFileURL } from "node:url";

const REPO = path.resolve(import.meta.dirname, "..");
const LANDMASS_URL = pathToFileURL(path.join(REPO, "tools/World-Book/tools/World-Portal/assets/js/ui/landmass-panel.js")).href;
const GUIDED_URL = pathToFileURL(path.join(REPO, "tools/World-Book/tools/World-Portal/assets/js/eve/eve-guided-controller.js")).href;

function makeEl(tag, id = "") {
  const listeners = new Map();
  const classes = new Set();
  const attrs = {};
  const bySelector = new Map();
  const el = {
    tagName: tag.toUpperCase(),
    id,
    className: "",
    textContent: "",
    value: "balanced",
    checked: true,
    hidden: false,
    disabled: false,
    files: [],
    children: [],
    _bySelector: bySelector,
    classList: { toggle(c, f) { if (f) classes.add(c); else classes.delete(c); }, contains: (c) => classes.has(c) },
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return attrs[k] ?? null; },
    append(...cs) { cs.forEach((c) => this.children.push(c)); },
    appendChild(c) { this.children.push(c); return c; },
    replaceChildren(...cs) { this.children = [...cs]; },
    addEventListener(t, fn) { if (!listeners.has(t)) listeners.set(t, []); listeners.get(t).push(fn); },
    removeEventListener(t, fn) { if (listeners.has(t)) listeners.set(t, listeners.get(t).filter((x) => x !== fn)); },
    dispatch(t, ev = {}) { const e = { type: t, target: ev.target || this, ...ev }; for (const fn of listeners.get(t) || []) fn(e); },
    querySelector(sel) { return bySelector.get(sel) || null; },
  };
  return el;
}

test("World-Portal landmass-panel selects masks, measures landmasses, handles radius edits, and cleans up", async () => {
  const saved = { window: globalThis.window, document: globalThis.document, CustomEvent: globalThis.CustomEvent };
  const winListeners = new Map();
  const byId = new Map();
  for (const id of ["planetRadiusKm", "measureLandmasses", "landmassSummary", "landmassList", "landmassNote"]) {
    byId.set(id, makeEl("div", id));
  }
  byId.get("planetRadiusKm").value = "6371";

  globalThis.CustomEvent = class { constructor(t, o) { this.type = t; this.detail = o?.detail; } };
  globalThis.window = {
    addEventListener: (t, fn) => { if (!winListeners.has(t)) winListeners.set(t, []); winListeners.get(t).push(fn); },
    removeEventListener: (t, fn) => { if (winListeners.has(t)) winListeners.set(t, winListeners.get(t).filter((x) => x !== fn)); },
    dispatchEvent: (ev) => { for (const fn of winListeners.get(ev.type) || []) fn(ev); },
  };
  globalThis.document = {
    createElement: (t) => makeEl(t),
    getElementById: (id) => byId.get(id) || null,
  };

  try {
    const mod = await import(LANDMASS_URL);
    assert.equal(mod.isOrogenReturnedMask({ type: "orogen-land-mask" }), true);
    assert.equal(mod.isOrogenReturnedMask({ sourceTool: "World Orogen" }), true);
    assert.equal(mod.isOrogenReturnedMask({ sourceTool: "Forge" }), false);
    assert.match(mod.formatLayerProvenance({ sourceTool: "Orogen", sourceVersion: "1.0" }), /Orogen · version 1\.0/);
    assert.equal(mod.formatLayerProvenance(null), "source unavailable");

    const record = {
      id: "w1", name: "Terra",
      assets: {
        layers: [
          { id: "m1", name: "Returned Mask", type: "orogen-land-mask", sourceTool: "Orogen", width: 200, height: 100, updatedAt: "2027-01-01T00:00:00Z" },
        ],
        canonical: { maskLayerId: "m1" },
      },
    };
    const sel = mod.selectMeasurableMask(record);
    assert.equal(sel.kind, "orogen-return");
    assert.equal(sel.canonical, true);

    let autosaved = 0;
    const state = { planetRadiusKm: 6371 };
    const panel = mod.createLandmassPanel({
      portal: { activeWorldId: "w1", getActiveRecord: () => record },
      state,
      autosave: { schedule: () => { autosaved += 1; } },
      orogenLab: {
        engine: {
          analyze: async () => ({
            width: 200, height: 100, landmassCount: 2, significantLandmassCount: 1, tinyIslandCount: 1,
            landCoverage: 0.3, weightedLandArea: 0.3,
            largestComponents: [
              { id: 1, pixelCount: 4000, weightedArea: 2800, tiny: false, bbox: { minX: 40, maxX: 120, minY: 20, maxY: 60 }, crossesAntimeridian: false, centroid: { latitude: 15, longitude: 0 } },
              { id: 2, pixelCount: 50, weightedArea: 40, tiny: true, bbox: { minX: 0, maxX: 199, minY: 45, maxY: 50 }, crossesAntimeridian: true, longitudeSpanDegrees: 10, centroid: { latitude: 3.5, longitude: 179 } },
              { id: 3, pixelCount: 25, weightedArea: 20, tiny: true, bbox: { minX: 0, maxX: 199, minY: 60, maxY: 65 }, crossesAntimeridian: true, centroid: { latitude: -10, longitude: 180 } },
            ],
          }),
        },
      },
    });
    assert.match(byId.get("landmassNote").textContent, /ready to measure/);
    const measured = await panel.measure();
    assert.equal(measured.available, true);
    assert.equal(autosaved, 1);
    assert.equal(byId.get("landmassList").hidden, false);
    assert.ok(byId.get("landmassSummary").children.length >= 5);

    byId.get("planetRadiusKm").value = "7000";
    byId.get("planetRadiusKm").dispatch("change");
    assert.equal(state.planetRadiusKm, 7000);
    panel.destroy();
  } finally {
    for (const [k, v] of Object.entries(saved)) {
      if (v === undefined) delete globalThis[k]; else globalThis[k] = v;
    }
  }
});

test("World-Portal eve-guided-controller opens, reviews plans, applies commands, pauses/resumes, and exports input", async () => {
  const saved = { window: globalThis.window, document: globalThis.document, CustomEvent: globalThis.CustomEvent };
  const winListeners = new Map();
  const openBtn = makeEl("button", "openEveGuided");
  const summaryEl = makeEl("p", "eveGuidedSummary");
  const body = makeEl("body");

  globalThis.CustomEvent = class { constructor(t, o) { this.type = t; this.detail = o?.detail; } };
  globalThis.window = {
    confirm: () => true,
    addEventListener: (t, fn) => { if (!winListeners.has(t)) winListeners.set(t, []); winListeners.get(t).push(fn); },
    dispatchEvent: (ev) => { for (const fn of winListeners.get(ev.type) || []) fn(ev); },
  };
  globalThis.document = {
    body,
    getElementById: (id) => (id === "openEveGuided" ? openBtn : id === "eveGuidedSummary" ? summaryEl : null),
    createElement: (t) => {
      const el = makeEl(t);
      Object.defineProperty(el, "innerHTML", {
        set(html) {
          this._html = html;
          if (html.includes("eveGuidedTitle")) {
            el._bySelector.set(".eve-guided__close", makeEl("button"));
            for (const id of [
              "eveGuidedWorld", "eveIncludeFullAssets", "eveIncludeAgentSkill",
              "eveContextAccuracy", "eveContextAccuracyDescription", "eveExportContext",
              "evePlanFile", "eveReviewPlan", "eveApplyPlan", "eveBuildOrogenInput",
              "copyAgentInstructions", "copyCompactAgentInstructions", "copyModelStarterPrompt",
              "downloadAgentSkill", "downloadAgentSkillMarkdown", "downloadAgentSkillJson",
              "downloadSkillContext", "eveGuidedReview", "eveGuidedStatus",
            ]) {
              el._bySelector.set(`#${id}`, makeEl("div", id));
            }
          }
        },
        get() { return this._html || ""; },
      });
      return el;
    },
  };

  try {
    const { createEveGuidedMode } = await import(GUIDED_URL);
    const record = {
      id: "world-1",
      name: "Aethel",
      assets: { layers: [{ id: "L1", name: "Coast Mask", type: "mask" }], analysisSessions: [], eveBridge: { executions: [] } },
    };
    let exportedInput = 0, flushes = 0;
    const ctrl = createEveGuidedMode({
      portal: {
        activeWorldId: "world-1",
        getActiveRecord: () => record,
        getActiveWorld: () => ({ id: "world-1", name: "Aethel" }),
      },
      state: {},
      autosave: { flush: async () => { flushes += 1; } },
      heightmapForge: { getSettings: () => ({}), applySettings() {} },
      orogenLab: {
        engine: {},
        getContextState: () => ({}),
        exportInputSet: async () => { exportedInput += 1; },
      },
      missionOrchestrator: {},
      sceneApi: {},
    });

    ctrl.open();
    ctrl.setAccuracy("high");
    assert.ok(ctrl.getBridgeState().summary.includes("Aethel"));

    // Review missing file -> error status; invalid JSON -> error status; invalid plan -> rejected
    await ctrl.reviewPlanFile(null);
    await ctrl.reviewPlanFile({ text: async () => "{bad" });
    assert.equal(ctrl.hasValidatedPlan(), false);
    await ctrl.reviewPlanFile({ text: async () => JSON.stringify({ schema: "world-portal-agent-plan", version: 1, worldId: "world-1", title: "Empty", commands: [] }) });
    assert.equal(ctrl.hasValidatedPlan(), false);

    // Build selected Orogen input
    await ctrl.buildInput();
    assert.equal(exportedInput, 1);

    // Paused execution state renders paused summary & can resume cleanly
    record.assets.eveBridge.pendingExecution = {
      plan: { id: "p1", title: "Resume Test", commands: [] },
      commandIndex: 0,
      results: [],
      execution: { id: "ex1", steps: [] },
      pendingDecision: { prompt: "Confirm choice" },
    };
    ctrl.updateSummary();
    assert.equal(ctrl.hasValidatedPlan(), true);
    const applied = await ctrl.applyPlan();
    assert.equal(applied.paused, false);
    assert.ok(flushes >= 1);
    ctrl.close();
  } finally {
    for (const [k, v] of Object.entries(saved)) {
      if (v === undefined) delete globalThis[k]; else globalThis[k] = v;
    }
  }
});
