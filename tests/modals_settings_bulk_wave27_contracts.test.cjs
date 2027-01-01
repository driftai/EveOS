const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const REPO = path.resolve(__dirname, "..");
const MODAL_SETTINGS = path.join(REPO, "js/modules/modals/modal-settings.js");
const MODAL_MODULAR_UI = path.join(REPO, "js/modules/modals/modal-settings.modular.ui.js");
const MODAL_BULK_UI = path.join(REPO, "js/modules/modals/modal-bulk.runtime.ui.js");

function makeEl(tag, id = "", attrs = {}) {
  const classes = new Set();
  const styleProps = new Map();
  const listeners = new Map();
  const el = {
    tagName: tag.toUpperCase(),
    id,
    value: "",
    checked: false,
    files: [],
    dataset: {},
    children: [],
    parentNode: null,
    textContent: "",
    innerHTML: "",
    attributes: { ...attrs },
    focused: false,
    clicked: 0,
    style: {
      display: "",
      zIndex: "",
      opacity: "",
      pointerEvents: "",
      borderColor: "",
      backgroundColor: "",
      colorScheme: "dark",
      setProperty(k, v) { styleProps.set(k, v); },
      getPropertyValue(k) { return styleProps.get(k) || ""; },
    },
    classList: {
      toggle(c, f) {
        if (f === undefined) { if (classes.has(c)) classes.delete(c); else classes.add(c); }
        else if (f) classes.add(c); else classes.delete(c);
        return classes.has(c);
      },
      contains(c) { return classes.has(c); },
      add(c) { classes.add(c); },
    },
    getAttribute(k) { return this.attributes[k] ?? null; },
    setAttribute(k, v) { this.attributes[k] = String(v); },
    appendChild(child) { child.parentNode = this; this.children.push(child); return child; },
    insertAdjacentHTML(_pos, html) { this.innerHTML += html; },
    focus() { this.focused = true; },
    click() { this.clicked += 1; },
    scrollIntoView() {},
    addEventListener(type, fn) { if (!listeners.has(type)) listeners.set(type, []); listeners.get(type).push(fn); },
    dispatch(type, ev = {}) {
      const e = { type, target: ev.target || this, preventDefault() {}, stopPropagation() {}, ...ev };
      for (const fn of listeners.get(type) || []) fn(e);
      if (typeof this["on" + type] === "function") this["on" + type](e);
    },
    querySelectorAll() { return []; },
    querySelector() { return null; },
    closest(sel) {
      if (sel === ".settings-section" && this.attributes["data-settings-section"]) return this;
      return this.parentNode?.closest?.(sel) || null;
    },
  };
  return el;
}

test("modal-settings and modal-settings.modular.ui hydrate, validate, persist, and toggle panels", async () => {
  const byId = new Map();
  const ids = [
    "settingsModal", "constellation-map-overlay", "bgUrl", "timerToggle", "weatherToggle",
    "scrollableCats", "ultraCollapseSidebar", "sidebarHidden", "userName", "accentColor",
    "searchEngineSelect", "searchModeSelect", "bookmarkClickBehaviorSelect", "backupSettingsMode",
    "modularSyncToggle", "modularSyncIntervalMs", "modularSyncConflictStrategy",
    "modularStorePathInput", "modularLayerScope", "modularLayerPathInput",
    "modularLayerWorkspaceSelect", "modularLayerCategorySelect", "modularLayerFolderSelect",
    "modularLayerBookmarkSelect", "bgColor", "cardColor", "popupColor", "customColorsArea",
    "settingsShortcutList", "showHiddenSidebarGroupsToggle", "showInactiveTabsToggle",
    "reducedMotionToggle", "hydrationCardMarkersToggle", "hydrationBookmarkMarkersToggle",
    "timerDurationMinutes", "startupViewModeSelect", "paginationChunkSize",
    "defaultAddLinkCategorySelect", "confirmBeforeSweepToggle", "backupReminderDays",
    "integrationsGoogleApiKey", "integrationsGoogleCx", "integrationsServerPort",
    "integrationsLightpandaPort", "integrationsCamofoxPort", "integrationsWikimediaPort",
    "integrationsPopupPort", "integrationsStatusTimeoutMs", "integrationsCorsProxyUrl",
    "integrationsCodetabsProxyUrl", "gemini-placeholder",
  ];
  for (const id of ids) {
    const tag = id.includes("Select") || id === "modularLayerScope" || id === "backupSettingsMode" || id === "modularSyncConflictStrategy" ? "select" : "input";
    byId.set(id, makeEl(tag, id));
  }
  const modal = byId.get("settingsModal");
  const selectField = makeEl("select", "s1");
  const optField = makeEl("option", "o1");
  const panelFull = makeEl("div", "pFull", { "data-backup-panel": "full" });
  const panelAudio = makeEl("div", "pAudio", { "data-backup-panel": "audioflix" });
  const secHeader = makeEl("button", "secH");
  const sec = makeEl("section", "sec1", { "data-settings-section": "general" });
  sec.querySelector = (s) => (s === ".settings-section-header" ? secHeader : null);
  sec.appendChild(secHeader);
  modal.querySelectorAll = (sel) => sel.includes("option") ? [optField] : [selectField];

  const radios = [Object.assign(makeEl("input"), { value: "dark" }), Object.assign(makeEl("input"), { value: "custom" })];
  const ls = new Map();
  const body = makeEl("body");
  const docEl = makeEl("html");
  docEl.dataset.nativeScheme = "light";
  const document = {
    body,
    documentElement: docEl,
    createElement: (t) => makeEl(t),
    getElementById: (id) => byId.get(id) || null,
    getElementsByName: (n) => (n === "themeMode" ? radios : []),
    querySelectorAll: (sel) => {
      if (sel.includes("data-backup-panel")) return [panelFull, panelAudio];
      if (sel.includes("data-settings-section")) return [sec];
      if (sel.includes("option")) return [optField];
      return [selectField];
    },
  };

  let saves = 0, applied = 0, closed = 0, bridgeRefreshed = 0, unidexOpened = 0, toasts = [];
  let isHttp = false;
  const config = {
    activeWorkspace: "main",
    workspaces: [{ id: "main", name: "Main" }, { id: "work", name: "Work" }],
    timerEnabled: true, weatherEnabled: false, accent: "#00d4ff", themeMode: "custom",
    backupSettingsMode: "all", modularStateSyncEnabled: true, modularStateSyncIntervalMs: 5000,
    modularStateConflictStrategy: "remote_wins", modularStateRootPath: "/data",
    defaultAddLinkCategory: "Archived",
  };
  const win = {
    EveOSConsolePanel: { refresh() {} },
    EveOS: { API: { CoreRuntime: { refreshBridgeConfig() { bridgeRefreshed += 1; } } } },
    EveDataTransfer: {
      getBookmarkFolderScopedKeys: () => ["main::Docs"],
      populateFolderSelect() {},
    },
    EveDataStore: {
      ModularSync: {
        getStorePath: async () => ({ ok: true, layerPath: "/srv/layer", status: { protocol: "v1" } }),
        setEnabled: () => false,
        setIntervalMs() {},
        setConflictStrategy() {},
      },
    },
    openUnidexView: () => { unidexOpened += 1; },
  };
  const sandbox = {
    window: win,
    document,
    config,
    localStorage: { getItem: (k) => ls.get(k) ?? null, setItem: (k, v) => ls.set(k, String(v)) },
    getComputedStyle: () => ({ getPropertyValue: (k) => (k === "--input-bg" ? "#fff" : "#111") }),
    saveConfig: () => { saves += 1; },
    applySettings: () => { applied += 1; },
    closeModals: () => { closed += 1; },
    renderDashboard() {},
    renderSidebar() {},
    updateTimeAndGreeting() {},
    fetchWeather() {},
    loadRatingSettingsInputs() {},
    refreshModularStorePathFromServer() {},
    invalidateModularStorePathRefresh() {},
    renderEditHistoryPanel() {},
    showToast: (m, t) => toasts.push([m, t]),
    getLiveLinks: () => [{ id: "l1", workspace: "main", category: "News", title: "A", url: "https://a" }],
    _isHttpSettingsContext: () => isHttp,
    clampNumber: (v, lo, hi) => Math.max(lo, Math.min(hi, Number(v) || lo)),
    timerRunning: false,
    timerSeconds: 0,
    updateTimerDisplay() {},
    FileReader: class { readAsDataURL(f) { this.onload({ target: { result: `data:${f.name}` } }); } },
    setTimeout: (fn) => { fn(); return 0; },
    console: { warn() {}, log() {} },
  };
  const ctx = vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(MODAL_MODULAR_UI, "utf8"), ctx, { filename: MODAL_MODULAR_UI });
  vm.runInContext(fs.readFileSync(MODAL_SETTINGS, "utf8"), ctx, { filename: MODAL_SETTINGS });

  ctx.openSettings();
  assert.equal(modal.style.display, "flex");
  assert.equal(modal.style.zIndex, "10020");
  assert.ok(byId.get("settingsShortcutList").innerHTML.includes("Shift+Enter"));
  assert.ok(byId.get("defaultAddLinkCategorySelect").innerHTML.includes("(other workspace)"));
  modal.dispatch("mousedown", { target: modal });
  assert.equal(closed, 1);

  // Preference setters & clamping
  byId.get("timerDurationMinutes").value = "999";
  ctx.saveSettingsTimerDuration();
  assert.equal(config.timerDurationSeconds, 180 * 60);
  byId.get("paginationChunkSize").value = "5";
  ctx.saveSettingsPaginationChunkSize();
  assert.equal(config.paginationChunkSize, 20);
  byId.get("startupViewModeSelect").value = "unidex";
  ctx.saveSettingsStartupViewMode();
  assert.equal(config.startupViewMode, "unidex");
  byId.get("reducedMotionToggle").checked = true;
  ctx.saveSettingsReducedMotion();
  assert.ok(body.classList.contains("reduced-motion"));
  ctx.saveSettingsHydrationMarkerVisibility();
  byId.get("integrationsServerPort").value = "8765";
  byId.get("integrationsStatusTimeoutMs").value = "500";
  ctx.saveSettingsIntegrationsBridges();
  assert.equal(config.bridges.serverPort, 8765);
  assert.equal(bridgeRefreshed, 1);
  ctx.saveSettingsIntegrationsGoogle();
  ctx.saveSettingsTheme("dark");
  assert.equal(byId.get("customColorsArea").style.pointerEvents, "none");
  ctx.saveSettingsBookmarkClickBehavior();
  ctx.saveSettingsFile({ files: [{ name: "big.png", size: 5e6 }] });
  assert.equal(toasts.at(-1)[0], "Too large");
  ctx.saveSettingsFile({ files: [{ name: "ok.png", size: 100 }] });
  assert.equal(config.background, "data:ok.png");

  // Modular UI: backup layout, collapsible sections, linked panel, HTTP path preview
  byId.get("backupSettingsMode").value = "audioflix";
  ctx.saveSettingsBackupMode();
  assert.equal(panelFull.style.display, "none");
  assert.equal(panelAudio.style.display, "block");
  win.toggleSettingsSection(secHeader);
  assert.ok(sec.classList.contains("is-collapsed"));
  assert.deepEqual(JSON.parse(ls.get("eveSettingsCollapsedSections")), ["general"]);
  win.openSettingsLinkedPanel("library");
  assert.equal(unidexOpened, 1);
  win.openSettingsLinkedPanel("nonexistent");
  assert.match(toasts.at(-1)[0], /isn't available/);
  ctx.saveSettingsModularSyncEnabled();
  ctx.saveSettingsModularSyncInterval();
  ctx.saveSettingsModularSyncConflictStrategy();
  byId.get("modularLayerScope").value = "bookmark";
  ctx.saveSettingsModularLayerScope();
  assert.equal(byId.get("modularLayerBookmarkSelect").style.display, "block");
  isHttp = true;
  const preview = await win.refreshModularLayerPathPreview();
  assert.equal(preview, "/srv/layer");
  assert.equal(ctx.getModularLayerScopeInputs().scope, "bookmark");
  assert.ok(saves > 5 && applied > 1);
});

test("modal-bulk.runtime.ui manages smart extract editors, tree/handle traversal, and drag/drop flows", async () => {
  const byId = new Map();
  for (const id of [
    "bulkSmartExtractCardsPanel", "bulkSmartExtractCardsList", "bulkCategory",
    "bulkModeUrl", "bulkModeName", "bulkModeFile", "bulkModeFolder", "bulkModeCard",
    "bulkFileInput", "bulkFileDropZone", "bulkSmartExtractCardPerFile",
    "bulkFolderInput", "bulkFolderDropZone", "bulkModal", "bulkText",
  ]) byId.set(id, makeEl("div", id));

  let uiUpdates = 0;
  const win = {
    EveBulkImport: {
      _api: {
        runtimeSharedReady: true,
        updateBulkModeUi() { uiUpdates += 1; },
      },
    },
  };
  const ctx = vm.createContext({
    window: win,
    document: { createElement: (t) => makeEl(t), getElementById: (id) => byId.get(id) || null },
    setTimeout: (fn) => { fn(); return 0; },
    console: { warn() {}, error() {} },
  });
  vm.runInContext(fs.readFileSync(MODAL_BULK_UI, "utf8"), ctx, { filename: MODAL_BULK_UI });
  const api = win.EveBulkImport._api;
  assert.equal(api.runtimeUiReady, true);

  const f1 = { name: "SciFi.txt", size: 10, lastModified: 1 };
  const f2 = { name: "Fantasy.txt", size: 20, lastModified: 2 };
  assert.equal(api.deriveSmartExtractCategoryTitle([f1]), "SciFi");
  assert.equal(api.deriveSmartExtractCategoryTitle([f1, f2]), "");
  api.maybeAutofillSmartExtractCategory([f1]);
  assert.equal(byId.get("bulkCategory").value, "SciFi");
  api.syncSmartExtractCardPerFileEditors([f1, f2]);
  assert.equal(byId.get("bulkSmartExtractCardsPanel").style.display, "flex");
  assert.equal(byId.get("bulkSmartExtractCardsList").children.length, 2);
  // Edit first row input and verify map updates
  const rowInput = byId.get("bulkSmartExtractCardsList").children[0].children[2];
  rowInput.oninput({ target: { value: "Custom SciFi" } });
  assert.equal(api.resolveSmartExtractCardTitle(f1, "Fallback"), "Custom SciFi");
  api.syncSmartExtractCardPerFileEditors([]);
  assert.equal(byId.get("bulkSmartExtractCardsPanel").style.display, "none");

  // Traversal: modern FileSystemHandle + legacy webkit FileSystemEntry
  const outHandle = [];
  const dirHandle = {
    kind: "directory", name: "root",
    async *entries() { yield ["a", { kind: "file", getFile: async () => ({ name: "a.txt" }) }]; },
  };
  await api.traverseHandle(dirHandle, "", outHandle);
  assert.equal(outHandle[0].customRelativePath, "root/a.txt");

  const outTree = [];
  let batch = 0;
  await api.traverseFileTree({
    isDirectory: true, name: "dir",
    createReader: () => ({
      readEntries(res) {
        if (batch++ === 0) res([{ isFile: true, name: "b.txt", file: (ok) => ok({ name: "b.txt" }) }]);
        else res([]);
      },
    }),
  }, "", outTree);
  assert.equal(outTree[0].customRelativePath, "dir/b.txt");

  // Open modal, drop folder via FileSystemHandle, and clear
  api.openBulkModal();
  assert.equal(byId.get("bulkModal").style.display, "flex");
  assert.equal(byId.get("bulkText").focused, true);
  byId.get("bulkFolderDropZone").dispatch("drop", {
    dataTransfer: { items: [{ kind: "directory", getAsFileSystemHandle: async () => dirHandle }] },
  });
  await new Promise((r) => setImmediate(r));
  assert.equal(api._accumulatedFolderFiles.length, 1);
  api.clearBulkInput();
  assert.equal(api._accumulatedFolderFiles.length, 0);
  assert.ok(uiUpdates >= 3);
});
