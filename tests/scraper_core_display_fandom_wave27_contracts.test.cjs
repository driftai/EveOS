const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const REPO = path.resolve(__dirname, "..");
const SCRAPER = path.join(REPO, "js/modules/features/scraper");

function makeEl(tag, id = "") {
  const listeners = new Map();
  const classes = new Set();
  let _html = "";
  return {
    tagName: tag.toUpperCase(),
    id,
    className: "",
    get innerHTML() { return _html; },
    set innerHTML(v) { _html = String(v); if (!_html) this.children = []; },
    textContent: "",
    value: "",
    title: "",
    href: "",
    target: "",
    rel: "",
    style: { display: "" },
    children: [],
    classList: {
      add: (c) => classes.add(c),
      remove: (c) => classes.delete(c),
      contains: (c) => classes.has(c),
    },
    appendChild(c) { this.children.push(c); return c; },
    addEventListener(t, fn) { if (!listeners.has(t)) listeners.set(t, []); listeners.get(t).push(fn); },
    dispatch(t, ev = {}) { for (const fn of listeners.get(t) || []) fn(ev); },
  };
}

function runScript(relPath, sandbox) {
  const full = path.join(SCRAPER, relPath);
  const ctx = vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(full, "utf8"), ctx, { filename: full });
  return ctx;
}

test("Scraper GlobalFixCore, DPLogger, and SearchDisplay exercise stubs, registry scanning, and display states", async () => {
  // GlobalFixCore: creates stubs when absent, wires EventBus, discovers Wikipedia
  const docListeners = new Map();
  const win = {
    WikipediaDiscovery: { discover: (q, cb) => cb([{ title: `Wiki:${q}` }]) },
  };
  const doc = { addEventListener: (t, fn) => docListeners.set(t, fn) };
  runScript("core/global-fix-components/core.js", {
    window: win, document: doc, WikipediaDiscovery: win.WikipediaDiscovery,
    console: { log() {}, warn() {}, error() {} },
  });
  assert.equal(win.GlobalFixCore.applyGlobalFixes(), true);
  assert.equal(win.EventBus._isStub, true);
  const received = [];
  const cb = (d) => received.push(d);
  win.EventBus.subscribe("ping", cb);
  win.EventBus.publish("ping", 42);
  win.EventBus.unsubscribe("ping", cb);
  win.EventBus.emit("ping", 99);
  assert.deepEqual(received, [42]);
  win.localStorage.setItem("k", "v");
  assert.equal(win.localStorage.getItem("k"), "v");
  win.localStorage.removeItem("k");
  assert.equal(win.localStorage.getItem("k"), null);
  assert.equal(doc.querySelectorAll("div").length, 0);
  win.GlobalFixCore.init();
  docListeners.get("moduleRegistered")({ detail: { moduleName: "TestMod" } });
  win.GlobalFixCore.applyFixes();
  const wikiRes = await win.GlobalFixCore.discoverWikipedia("earth");
  assert.equal(wikiRes[0].title, "Wiki:earth");

  // DPLogger: ModuleRegistry path + window scan fallback path
  const logEl = makeEl("div", "log");
  const dpWin = {
    currentSource: "wikipedia",
    TabManager: { version: "1.0", _initialized: true, init() {} },
    SearchManager: { version: "2.0", init() {} },
    HelperModule: { name: "HelperModule" },
    ModuleRegistry: {
      getAllModules: () => ({
        Alpha: { version: "1.1", initialized: true, instance: { init() {} } },
        Beta: { version: "1.2", initialized: false, instance: { init() {} } },
        Gamma: { version: "1.3", instance: {} },
      }),
    },
  };
  runScript("ui/debug-panel/components/dp-logger.js", {
    window: dpWin, ModuleRegistry: dpWin.ModuleRegistry, console: { log() {} },
  });
  assert.equal(dpWin.DPLogger.init(), true);
  dpWin.DPLogger.refreshErrorLog(logEl);
  assert.ok(logEl.innerHTML.includes("Source: Registry") && logEl.innerHTML.includes("Initialized") && logEl.innerHTML.includes("Ready (Stateless)"));
  dpWin.ModuleRegistry.getAllModules = () => ({});
  dpWin.DPLogger.refreshErrorLog(logEl);
  assert.ok(logEl.innerHTML.includes("Source: Window Scan (Direct)") && logEl.innerHTML.includes("TabManager"));

  // SearchDisplay: results, no results, error with retry, and basic results
  const container = makeEl("div", "discovery-results-container");
  const retryBtn = makeEl("button", "retry-search");
  let retried = 0;
  const sdWin = { ModuleRegistry: { register() {} } };
  runScript("search/shared/search-display.js", {
    window: sdWin, URL, console: { log() {} },
    document: {
      createElement: (t) => makeEl(t),
      getElementById: (id) => (id === "discovery-results-container" ? container : id === "retry-search" ? retryBtn : null),
    },
  });
  sdWin.SearchDisplay.init();
  sdWin.SearchDisplay.displaySearchResults(
    [{ name: "Test Wiki", url: "https://test.fandom.com/wiki/A", description: "Desc" }],
    "hero", "direct"
  );
  assert.equal(container.children.length, 2);
  sdWin.SearchDisplay.displayNoResults("hero", "offline");
  assert.ok(container.innerHTML.includes("No Results Found"));
  sdWin.SearchDisplay.displayError("hero", new Error("boom"), "discovery-results-container", () => { retried += 1; });
  retryBtn.dispatch("click");
  assert.equal(retried, 1);
  sdWin.SearchDisplay.displayBasicResults([{ title: "Basic", url: "https://x.test", domain: "x.test" }], "discovery-results-container", "q");
  assert.equal(container.children[0].textContent, 'Search results for "q"');
});

test("Scraper FandomAPI, LoadData, FandomDomainsOperations, VLContent, and BrowserEmulator proxy strategy", async () => {
  // FandomAPI: popular -> recent -> HTML scrape fallback + empty error
  const faWin = { ModuleRegistry: { register() {} } };
  let fetchImpl = async () => ({ ok: false });
  runScript("api/fandom-api.js", {
    window: faWin, fetch: (...a) => fetchImpl(...a), console: { log() {}, error() {} },
  });
  faWin.FandomAPI.init();
  await assert.rejects(() => faWin.FandomAPI.getWikiArticles(""), /No domain/);
  fetchImpl = async (u) => {
    if (u.includes("wkpoppages")) return { ok: true, json: async () => ({ query: { wkpoppages: [{ id: 1, title: "Hero", url: "/wiki/Hero" }] } }) };
    return { ok: false };
  };
  const pop = await faWin.FandomAPI.getWikiArticles("demo.fandom.com");
  assert.equal(pop[0].type, "popular");
  fetchImpl = async (u) => {
    if (u.includes("recentchanges")) return { ok: true, json: async () => ({ query: { recentchanges: [{ pageid: 2, title: "New Page", type: "new" }] } }) };
    return { ok: false };
  };
  const rec = await faWin.FandomAPI.getWikiArticles("demo.fandom.com");
  assert.equal(rec[0].type, "recent");
  fetchImpl = async (u) => {
    if (!u.includes("api.php")) return { ok: true, text: async () => '<a href="/wiki/Special:All">S</a><a href="/wiki/Dragon">Dragon</a>' };
    return { ok: false };
  };
  const scraped = await faWin.FandomAPI.getWikiArticles("demo.fandom.com");
  assert.equal(scraped[0].title, "Dragon");

  // LoadData: showCache (fallback DOM + CacheManager) and clearData (custom modal confirm & cancel)
  const popup = makeEl("div", "dataPopup");
  const content = makeEl("div", "dataPopupContent");
  const titleEl = makeEl("h2", "dataPopupTitle");
  const iframe = makeEl("iframe", "dataPopupFrame");
  const ls = new Map([["wikiDataStore", JSON.stringify({ searchResults: { a: [] }, lastUpdate: 1000 })], ["wikiCacheStore", JSON.stringify({ w: 1 })]]);
  let reloaded = 0, toasts = [];
  const ldWin = {
    location: { reload() { reloaded += 1; } },
    LoadUI: {
      _showToast: (m) => toasts.push(m),
      _showConfirmModal: (_t, _m, onOk, onCancel) => { onCancel(); onOk(); },
    },
  };
  runScript("core/html-loader-components/load-data.js", {
    window: ldWin, LoadUI: ldWin.LoadUI,
    localStorage: { getItem: (k) => ls.get(k) ?? null, clear: () => ls.clear() },
    document: { getElementById: (id) => ({ dataPopup: popup, dataPopupContent: content, dataPopupTitle: titleEl, dataPopupFrame: iframe }[id] || null) },
    setTimeout: (fn) => { fn(); return 0; },
    alert() {}, confirm: () => true, console: { log() {}, error() {} },
  });
  ldWin.LoadData.showCache();
  assert.equal(popup.style.display, "block");
  assert.ok(content.innerHTML.includes("1 domains cached"));
  ldWin.LoadData.clearData();
  assert.equal(ls.size, 0);
  assert.equal(reloaded, 1);

  // FandomDomainsOperations: add, duplicate reject, remove
  const alerts = [];
  let domains = [];
  const fdWin = { WikiManager: { renderFandomDomainList() {}, updateDiscoveryButtonStatus() {} } };
  runScript("wiki/fandom-domains/fandom-domains-components/fd-operations.js", {
    window: fdWin, WikiManager: fdWin.WikiManager, URL,
    document: { getElementById: () => null },
    alert: (m) => alerts.push(m),
    setTimeout: (fn) => { fn(); return 0; },
    console: { log() {}, warn() {}, error() {} },
  });
  fdWin.FandomDomainsOperations.init();
  const added = await fdWin.FandomDomainsOperations.addDomain("https://my-wiki.fandom.com/wiki/Home", "", null, () => domains, async (d) => { domains = d; return true; }, () => {});
  assert.equal(added.domain, "my-wiki.fandom.com");
  assert.equal(await fdWin.FandomDomainsOperations.addDomain("my-wiki.fandom.com", "", null, () => domains, async () => true), null);
  assert.ok(alerts.some((a) => a.includes("already in your list")));
  await fdWin.FandomDomainsOperations.removeDomain("my-wiki.fandom.com", () => domains, async (d) => { domains = d; return true; });
  assert.equal(domains.length, 0);

  // VLContent: cached + live + fandom formatted title + snippet highlight
  const vlWin = { DOMUtils: { addResultSnippetToggle() {}, renderResultCategories() {} } };
  runScript("ui/view-list/components/vl-content.js", {
    window: vlWin, document: { createElement: (t) => makeEl(t) },
  });
  const card = vlWin.VLContent.create(
    { contentType: "Wiki", fromCache: false, entryDataFromCache: true, domain: "star-wars.fandom.com", verified: true, isTextMatch: true, snippet: "A galaxy far away" },
    { highlightQuery: true, query: "galaxy" },
    { highlightQueryTerms: (txt, q) => txt.replace(q, `<mark>${q}</mark>`) }
  );
  assert.equal(card.children.length, 6);

  // BrowserEmulator proxy strategy: skips failed>=3, records success, falls back on failure
  const beLs = new Map();
  const beWin = {
    localStorage: { setItem: (k, v) => beLs.set(k, v) },
    CORSProxyManager: { getRecommendedProxy: async () => "https://rec.proxy/?u=" },
    BrowserEmulator: {
      _jsRenderProxies: ["local://skip", "https://bad.proxy/", "https://good.proxy/?url="],
      _proxyStats: { successful: [], failed: { "https://bad.proxy/": 3 }, lastSuccessful: null },
      _config: { storeSuccessfulProxies: true },
    },
  };
  let proxyFetch = async (u) => {
    if (u.startsWith("https://rec.proxy/")) return { ok: false, status: 502 };
    return { ok: true, status: 200, text: async () => "<html><body>" + "x".repeat(120) + "</body></html>" };
  };
  runScript("utils/browser-emulator/proxy-strategy.js", {
    window: beWin, localStorage: beWin.localStorage, CORSProxyManager: beWin.CORSProxyManager,
    fetch: (...a) => proxyFetch(...a), AbortController, setTimeout, clearTimeout,
    console: { log() {}, warn() {}, error() {} },
  });
  const rendered = await beWin.BrowserEmulator._tryRenderProxies("https://example.org", "k1", { maxProxyRetries: 4, proxyTimeout: 500, requestDelay: 0 });
  assert.equal(rendered.method, "proxy:https://good.proxy/?url=");
  assert.equal(beWin.BrowserEmulator._proxyStats.lastSuccessful, "https://good.proxy/?url=");
});
