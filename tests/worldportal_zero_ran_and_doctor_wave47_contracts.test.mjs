import test from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { analyzeHeightmap, generateElevation } from "../tools/World-Book/tools/World-Portal/assets/js/heightmap/elevation-generator.js";
import { createCountryStatsPanel } from "../tools/World-Book/tools/World-Portal/assets/js/ui/country-stats-panel.js";
import { createGeographyPanel } from "../tools/World-Book/tools/World-Portal/assets/js/ui/geography-panel.js";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

function makeNode(id = "") {
  const listeners = new Map();
  const children = [];
  return {
    id,
    hidden: false,
    disabled: false,
    checked: false,
    value: "",
    textContent: "",
    innerHTML: "",
    className: "",
    type: "",
    children,
    appendChild(el) { children.push(el); return el; },
    replaceChildren(...els) { children.length = 0; children.push(...els); },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    dispatchEvent(ev) {
      for (const fn of [...(listeners.get(ev.type) || [])]) fn(ev);
      return true;
    },
    click() { this.dispatchEvent({ type: "click" }); },
  };
}

test("World Portal elevation-generator.js: deterministic coastal elevation and heightmap analysis", () => {
  const width = 16;
  const height = 8;
  const mask = new Uint8Array(width * height);
  // Build a centered island (cols 4..11, rows 2..5) surrounded by ocean.
  for (let y = 2; y <= 5; y += 1) {
    for (let x = 4; x <= 11; x += 1) mask[y * width + x] = 1;
  }
  const h1 = generateElevation(mask, width, height, { seed: 42, coastHeight: 18, inlandStrength: 110, roughness: 20 });
  const h2 = generateElevation(mask, width, height, { seed: 42, coastHeight: 18, inlandStrength: 110, roughness: 20 });
  assert.deepEqual(h1, h2);

  // Ocean pixels stay 0; inland peak exceeds coastline.
  const coastVal = h1[2 * width + 4];
  const inlandVal = h1[3 * width + 7];
  assert.equal(h1[0], 0);
  assert.ok(coastVal >= 1);
  assert.ok(inlandVal > coastVal);

  const stats = analyzeHeightmap(h1, mask);
  assert.equal(stats.minOceanGrayscale, 0);
  assert.equal(stats.oceanPixelsAboveZero, 0);
  assert.ok(stats.minLandElevation >= 1 && stats.maxElevation >= stats.minLandElevation);

  // Edge cases: ocean anomaly detected, all-land returns null minOceanGrayscale, all-ocean returns 0 minLandElevation.
  const corrupted = new Uint8Array(h1);
  corrupted[0] = 9;
  assert.equal(analyzeHeightmap(corrupted, mask).oceanPixelsAboveZero, 1);

  const allLand = new Uint8Array(4).fill(1);
  assert.equal(analyzeHeightmap(new Uint8Array([10, 20, 30, 40]), allLand).minOceanGrayscale, null);

  const allOcean = new Uint8Array(4);
  assert.equal(analyzeHeightmap(new Uint8Array([0, 0, 0, 0]), allOcean).minLandElevation, 0);
});

test("World Portal country-stats-panel.js & geography-panel.js: loading, metrics, detail open, filter, and close", () => {
  const prevDoc = globalThis.document;
  const prevWin = globalThis.window;
  const ids = new Map();
  for (const id of [
    "countryStatsPanel", "countryStatsTitle", "countryStatsSubtitle", "countryStatsMetrics",
    "countryStatsNote", "openCountryDetail", "closeCountryStats", "countryStatsToggle",
    "geographyPanel", "geographyTitle", "geographySummary", "countrySearch",
    "countryList", "clearGeographySelection",
  ]) ids.set(id, makeNode(id));

  const winEvents = [];
  globalThis.document = {
    getElementById: (id) => ids.get(id) || null,
    createElement: () => makeNode(),
  };
  globalThis.window = {
    dispatchEvent: (ev) => { winEvents.push(ev); return true; },
  };

  try {
    const state = { countryStatsVisible: false };
    const opened = [];
    const panel = createCountryStatsPanel({ state, onOpenDetail: (...a) => opened.push(a) });
    const country = { code: "JP", name: "Japan" };
    const ctx = { world: { name: "Earth" }, continent: { name: "Asia" } };

    panel.showLoading(country, ctx);
    assert.equal(state.countryStatsVisible, true);
    assert.equal(ids.get("countryStatsToggle").checked, true);
    assert.equal(ids.get("openCountryDetail").disabled, true);
    assert.equal(ids.get("countryStatsTitle").textContent, "Japan");

    const data = {
      stats: {
        areaRank: 61, worldLandSharePercent: 0.25, landAreaKm2: 377975,
        eastWestSpanKm: 1900, northSouthSpanKm: 2400, coastlineEstimateKm: 29751,
        mappedRiverSegments: 42, mappedRiverLengthKm: 3200, mappedLakePolygons: 8, mappedLakeAreaKm2: 1400,
      },
    };
    panel.show(country, data, ctx);
    assert.equal(ids.get("openCountryDetail").disabled, false);
    assert.match(ids.get("countryStatsMetrics").innerHTML, /377,975/);
    assert.equal(ids.get("countryStatsPanel").hidden, false);

    ids.get("openCountryDetail").click();
    assert.equal(opened.length, 1);
    assert.equal(opened[0][0].code, "JP");

    ids.get("closeCountryStats").click();
    assert.equal(state.countryStatsVisible, false);
    assert.equal(ids.get("countryStatsPanel").hidden, true);
    panel.clear();
    assert.equal(winEvents.length, 2);

    // GeographyPanel: filter, select, empty Antarctica copy, and clear.
    const picked = [];
    let cleared = 0;
    const geo = createGeographyPanel({ onCountrySelect: (c) => picked.push(c), onClear: () => { cleared += 1; } });
    geo.show({ name: "Earth" }, { name: "Asia" }, [{ name: "Japan" }, { name: "India" }]);
    assert.equal(ids.get("countryList").children.length, 2);
    ids.get("countrySearch").value = "jap";
    ids.get("countrySearch").dispatchEvent({ type: "input" });
    assert.equal(ids.get("countryList").children.length, 1);
    ids.get("countryList").children[0].click();
    assert.equal(picked[0].name, "Japan");

    geo.show({ name: "Earth" }, { name: "Antarctica" }, []);
    assert.match(ids.get("geographySummary").textContent, /no sovereign countries/);
    assert.equal(ids.get("countrySearch").hidden, true);
    ids.get("clearGeographySelection").click();
    assert.equal(cleared, 1);
    geo.hide();
    assert.equal(ids.get("geographyPanel").hidden, true);
  } finally {
    globalThis.document = prevDoc;
    globalThis.window = prevWin;
  }
});

test("tools/setup/eveos_doctor.mjs: bounded --skip-browser --runtime-only health contract", () => {
  const res = spawnSync(
    process.execPath,
    [path.join(ROOT, "tools", "setup", "eveos_doctor.mjs"), "--skip-browser", "--runtime-only"],
    { cwd: ROOT, encoding: "utf8", timeout: 25000, windowsHide: true },
  );
  const out = `${res.stdout || ""}\n${res.stderr || ""}`;
  assert.match(out, /Node\.js >=20 required/);
  assert.match(out, /Git is available/);
  assert.match(out, /Playwright Chromium runtime check skipped/);
  assert.match(out, /EVEOS_DOCTOR_(OK|FAILED)/);
});
