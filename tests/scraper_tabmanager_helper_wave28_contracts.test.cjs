const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const REPO = path.resolve(__dirname, "..");
const TM_UI = path.join(REPO, "js/modules/features/scraper/ui/tab-manager/components/tm-ui.js");
const MOD_HELPER = path.join(REPO, "js/modules/features/scraper/core/module-helper/module-helper.js");

function makeEl(tag, id = "", source = "") {
  const classes = new Set();
  return {
    tagName: tag.toUpperCase(),
    id,
    value: "grid",
    innerHTML: "",
    textContent: "",
    dataset: source ? { source } : {},
    style: { display: "" },
    children: [],
    classList: {
      toggle(c, f) { if (f) classes.add(c); else classes.delete(c); },
      contains: (c) => classes.has(c),
    },
    querySelector: (sel) => ({ id: sel }),
    appendChild(c) { this.children.push(c); return c; },
  };
}

test("Scraper TabManagerUI switches all tabs, runs fallback recovery, and emits layout/grouping events", () => {
  const byId = new Map();
  for (const id of [
    "wikipediaTab", "fandomTab", "apiTab", "globalOptions",
    "wikipediaManagement", "fandomManagement", "unidexManagement",
    "bookmarkIntelManagement", "apiManagement", "layoutSelect",
    "results", "resultCount", "initialLoading", "groupBySelect",
  ]) byId.set(id, makeEl("div", id));
  const toggleBtns = [makeEl("button", "b1", "wikipedia"), makeEl("button", "b2", "fandom")];
  const mainEl = makeEl("main", "main");
  const dispatched = [];
  let unidexRendered = 0, intelRendered = 0, apiRendered = 0, layoutUpdated = "", groupUpdated = "";
  let currentSource = "wikipedia", currentLayout = "grid";

  const win = {
    TabManagerState: {
      setCurrentSource: (s) => { currentSource = s; },
      getCurrentSource: () => currentSource,
      setCurrentLayout: (l) => { currentLayout = l; },
      getCurrentLayout: () => currentLayout,
    },
    EveOS: {
      API: {
        Manager: {
          isProviderSource: (s) => s === "jikan",
          renderUnidexPanelUI: () => { unidexRendered += 1; },
          renderScraperPanelUI: () => { apiRendered += 1; },
        },
      },
    },
    BookmarkIntelManager: { renderPanelUI: () => { intelRendered += 1; } },
    ResultDisplay: {
      updateLayout: (l) => { layoutUpdated = l; },
      updateGrouping: (g) => { groupUpdated = g; },
    },
    forceCompleteLoading() {},
  };
  const ctx = vm.createContext({
    window: win,
    TabManagerState: win.TabManagerState,
    ResultDisplay: win.ResultDisplay,
    CustomEvent: class { constructor(t, o) { this.type = t; this.detail = o?.detail; } },
    setTimeout: (fn) => { fn(); return 0; },
    document: {
      getElementById: (id) => byId.get(id) || null,
      querySelectorAll: (sel) => (sel === ".source-toggle-btn" ? toggleBtns : []),
      querySelector: (sel) => (sel === "main" ? mainEl : null),
      dispatchEvent: (ev) => dispatched.push(ev),
    },
    console: { error() {}, warn() {}, log() {} },
  });
  vm.runInContext(fs.readFileSync(TM_UI, "utf8"), ctx, { filename: TM_UI });

  // Invalid source rejected
  win.TabManagerUI.switchTab("bogus", false, false);
  assert.equal(currentSource, "wikipedia");

  // Silent switch updates state without touching UI
  win.TabManagerUI.switchTab("fandom", false, true);
  assert.equal(currentSource, "fandom");

  // Switch across all supported tab modes + registered API provider
  for (const src of ["wikipedia", "fandom", "unidex", "bookmark-intel", "api", "jikan"]) {
    win.TabManagerUI.switchTab(src, false, false);
    assert.equal(currentSource, src);
  }
  assert.equal(unidexRendered, 1);
  assert.equal(intelRendered, 1);
  assert.equal(apiRendered, 2);

  // Fallback switch across every branch
  for (const src of ["wikipedia", "unidex", "bookmark-intel", "jikan", "fandom"]) {
    win.TabManagerUI.runFallbackSwitch(src);
  }

  // Layout and groupBy handlers
  byId.get("groupBySelect").value = "domain";
  win.TabManagerUI.handleLayoutChange();
  win.TabManagerUI.handleGroupByChange();
  assert.equal(layoutUpdated, "grid");
  assert.equal(groupUpdated, "domain");
  assert.ok(dispatched.some((e) => e.type === "tabChanged") && dispatched.some((e) => e.type === "layoutChanged") && dispatched.some((e) => e.type === "groupingChanged"));
});

test("Scraper ModuleHelper configures, wraps, initializes, loads scripts, and delegates registry calls", () => {
  const registered = new Map();
  const appended = [];
  let forceReg = 0;
  const win = {
    ModuleRegistry: {
      _modules: {},
      register(name, mod) { registered.set(name, mod); this._modules[name] = { instance: mod, initialized: false }; },
    },
    ModuleLoader: { registerModule() {} },
    MHAjax: { init() {} },
    MHRegistry: { init() {}, forceRegisterAllModules: () => { forceReg += 1; return 2; }, getModuleNames: () => [...registered.keys()] },
  };
  const ctx = vm.createContext({
    window: win,
    ModuleLoader: win.ModuleLoader,
    MHAjax: win.MHAjax,
    MHRegistry: win.MHRegistry,
    document: {
      head: { appendChild: (s) => appended.push(s) },
      createElement: (t) => ({ tagName: t }),
    },
    setTimeout: (fn) => { fn(); return 0; },
    console: { log() {}, warn() {}, error() {} },
  });
  vm.runInContext(fs.readFileSync(MOD_HELPER, "utf8"), ctx, { filename: MOD_HELPER });

  assert.equal(win.ModuleHelper._initialized, true);
  assert.equal(forceReg, 1);

  const modA = ctx.configureModule("DemoA", {
    ping: (x) => x + 1,
    fail: () => { throw new Error("boom"); },
  });
  assert.equal(modA.ping(2), 3);
  assert.throws(() => modA.fail(), /boom/);
  assert.equal(win.ModuleHelper.isLoaded("DemoA"), true);
  assert.ok(win.ModuleHelper.initialize("DemoA"));
  assert.equal(win.ModuleRegistry._modules.DemoA.initialized, true);

  const modB = win.ModuleHelper.configureModule("DemoB", { ok: () => "yes" });
  assert.equal(modB.ok(), "yes");
  assert.ok(win.ModuleHelper.getModuleNames().includes("DemoB"));

  win.ModuleHelper.loadScript("a.js", () => {});
  assert.equal(appended[0].src, "a.js");
});
