const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const REPO = path.resolve(__dirname, "..");
const TREE_JS = path.join(REPO, "tools/World-Book/app/assets/js/tree.js");
const INT_UI_JS = path.join(REPO, "tools/World-Book/app/assets/js/integration/ui.js");

function makeEl(tag, id = "") {
  const classes = new Set();
  const listeners = new Map();
  const attrs = {};
  let _html = "";
  const el = {
    tagName: tag.toUpperCase(),
    id,
    className: "",
    textContent: "",
    get innerHTML() { return _html; },
    set innerHTML(v) { _html = String(v); if (!_html) this.children = []; },
    value: "",
    title: "",
    hidden: false,
    disabled: false,
    draggable: false,
    dataset: {},
    files: [],
    children: [],
    opened: false,
    closed: false,
    clicked: 0,
    classList: {
      add(...cs) { cs.forEach((c) => classes.add(c)); },
      remove(...cs) { cs.forEach((c) => classes.delete(c)); },
      contains(c) { return classes.has(c); },
    },
    setAttribute(k, v) { attrs[k] = String(v); },
    appendChild(c) { this.children.push(c); return c; },
    append(...cs) { cs.forEach((c) => this.children.push(c)); },
    contains(other) { return this === other || this.children.some((c) => c.contains?.(other)); },
    getBoundingClientRect: () => ({ top: 0, height: 100 }),
    showModal() { this.opened = true; },
    close() { this.closed = true; },
    click() { this.clicked += 1; },
    addEventListener(t, fn) { if (!listeners.has(t)) listeners.set(t, []); listeners.get(t).push(fn); },
    dispatch(t, ev = {}) {
      const e = { type: t, preventDefault() {}, stopPropagation() {}, dataTransfer: { effectAllowed: "", dropEffect: "", setData() {}, getData: () => "" }, ...ev };
      for (const fn of listeners.get(t) || []) fn(e);
      return e;
    },
  };
  return el;
}

test("World-Book Tree renders physical, virtual (with drag/drop), and snapshot trees", () => {
  const win = { WorldBook: {} };
  const ctx = vm.createContext({
    window: win,
    document: { createElement: (t) => makeEl(t) },
  });
  vm.runInContext(fs.readFileSync(TREE_JS, "utf8"), ctx, { filename: TREE_JS });
  const Tree = win.WorldBook.Tree;

  // Physical tree: open folder + loading folder + readable docx file
  const panel = makeEl("div");
  const events = [];
  Tree.renderPhysical({
    kind: "folder", name: "Root", relativePath: "", open: true,
    children: [
      { kind: "folder", name: "Loading", relativePath: "load", open: true, loading: true },
      { kind: "file", name: "Doc.docx", relativePath: "Doc.docx", extension: ".docx", readable: true },
    ],
  }, panel, "physical:Doc.docx", {
    onToggle: (n) => events.push(["toggle", n.name]),
    onSelect: (n) => events.push(["select", n.name]),
  });
  const rootLi = panel.children[0].children[0];
  rootLi.children[0].children[0].dispatch("click"); // toggle Root
  rootLi.children[0].children[1].dispatch("click"); // select Root
  assert.deepEqual(events, [["toggle", "Root"], ["select", "Root"]]);

  // Virtual tree: folder + reference + smart-collection + dragstart/dragover/dragleave/drop
  const drops = [];
  let dragged = null;
  Tree.renderVirtual({
    id: "root", name: "World", type: "folder", open: true,
    children: [
      { id: "c1", name: "Chapter", type: "folder", open: false, status: "canon", children: [] },
      { id: "r1", name: "Ref", type: "entry", nodeRole: "reference", status: "draft" },
      { id: "s1", name: "Smart", type: "entry", nodeRole: "smart-collection", status: "draft" },
    ],
  }, panel, "virtual:c1", {
    onToggle() {},
    onSelect() {},
    statusLabel: (s) => s.toUpperCase(),
    draggedId: () => dragged,
    onDragStart: (n) => { dragged = n.id; },
    onDragEnd: () => { dragged = null; },
    onDrop: (src, tgt, pos) => drops.push([src, tgt.id, pos]),
  });
  const vChildren = panel.children[0].children[0].children[1].children;
  const c1Row = vChildren[0].children[0];
  const r1Row = vChildren[1].children[0];
  c1Row.dispatch("dragstart");
  assert.equal(dragged, "c1");
  r1Row.dispatch("dragover", { clientY: 10 }); // top -> before
  assert.ok(r1Row.classList.contains("drop-before"));
  r1Row.dispatch("dragleave", { relatedTarget: null });
  assert.equal(r1Row.classList.contains("drop-before"), false);
  r1Row.dispatch("drop", { clientY: 90 }); // bottom -> after
  assert.deepEqual(drops, [["c1", "r1", "after"]]);
  c1Row.dispatch("dragend");

  // Imports tree: empty + populated snapshot with nested folder
  Tree.renderImports([], panel, "", {});
  assert.ok(panel.innerHTML.includes("Imported snapshots"));
  let rerenders = 0;
  Tree.renderImports([{
    id: "imp1", name: "Pack", open: true, entryCount: 2,
    tree: { children: [{ kind: "folder", name: "Arcs", relativePath: "Arcs", open: true, children: [{ kind: "file", name: "a.md", relativePath: "Arcs/a.md" }] }] },
  }], panel, "snapshot:imp1:Arcs/a.md", {
    onToggleImport() {},
    onSelectImport() {},
    onSelectSnapshot() {},
    onRender() { rerenders += 1; },
  });
  const snapFolderRow = panel.children[0].children[0].children[1].children[0].children[0];
  snapFolderRow.children[0].dispatch("click");
  assert.equal(rerenders, 1);
});

test("World-Book Integration UI previews, validates, loads, copies guide/template, and applies rollback safely", async () => {
  const byId = new Map();
  for (const id of [
    "integration-btn", "integration-dialog", "integration-load-file-btn", "integration-paste-btn",
    "integration-template-btn", "integration-guide-btn", "integration-copy-guide-btn",
    "integration-guide-panel", "integration-guide-content", "integration-clear-btn",
    "integration-file-input", "integration-payload", "integration-preview-btn",
    "integration-preview-status", "integration-plan-panel", "integration-plan-title",
    "integration-plan-summary", "integration-plan-count", "integration-plan-messages",
    "integration-plan-list", "integration-history-count", "integration-history-list",
    "integration-apply-btn",
  ]) byId.set(id, makeEl("div", id));
  byId.get("integration-guide-panel").hidden = true;

  const alerts = [], statuses = [], savedStates = [];
  let clipAllow = true;
  const win = {
    alert: (m) => alerts.push(m),
    confirm: () => true,
    WorldBook: {
      nowISO: () => "2027-01-01T00:00:00Z",
      AppBridge: {
        getState: () => ({ integrations: { applied: [{ id: "old", title: "Old", revision: 1, changeCount: 2, operationCount: 2, appliedAt: "2026-01-01T00:00:00Z" }] } }),
        setStatus: (s) => statuses.push(s),
        saveStateNow: async () => {},
        reloadAfterRestore: async () => {},
      },
      API: {
        createStateRollback: async () => ({ rollback: { name: "rb-1.json" } }),
        saveState: async (st) => savedStates.push(st),
      },
      Integration: {
        Guide: { text: "GUIDE BODY" },
        Planner: {
          template: () => ({ schema: 1 }),
          plan: (_state, text) => {
            if (text === "bad") throw new Error("Invalid JSON");
            return {
              injection: { id: "inj1", title: "Lore Pack", revision: 2, author: "Eve" },
              operationCount: 1,
              warnings: [],
              changes: [{ kind: "create-entry", path: "Arcs/Hero", detail: "Add entry" }],
              nextState: { integrations: { applied: [{}] } },
            };
          },
        },
      },
    },
  };
  const ctx = vm.createContext({
    window: win,
    document: { createElement: (t) => makeEl(t), getElementById: (id) => byId.get(id) || null },
    navigator: {
      clipboard: {
        readText: async () => { if (!clipAllow) throw new Error("denied"); return '{"ok":1}'; },
        writeText: async () => { if (!clipAllow) throw new Error("denied"); },
      },
    },
    console: { error() {} },
  });
  vm.runInContext(fs.readFileSync(INT_UI_JS, "utf8"), ctx, { filename: INT_UI_JS });

  // Open dialog -> renders history
  byId.get("integration-btn").dispatch("click");
  assert.equal(byId.get("integration-dialog").opened, true);
  assert.equal(byId.get("integration-history-count").textContent, "1 applied");

  // Toggle guide + copy guide & template (success + clipboard fallback)
  byId.get("integration-guide-btn").dispatch("click");
  assert.equal(byId.get("integration-guide-panel").hidden, false);
  byId.get("integration-copy-guide-btn").dispatch("click");
  byId.get("integration-template-btn").dispatch("click");
  await new Promise((r) => setImmediate(r));
  assert.equal(byId.get("integration-preview-status").textContent, "Template copied");

  clipAllow = false;
  byId.get("integration-template-btn").dispatch("click");
  await new Promise((r) => setImmediate(r));
  assert.equal(byId.get("integration-preview-status").textContent, "Template placed in the editor");

  // Preview invalid payload -> error state
  byId.get("integration-payload").value = "bad";
  byId.get("integration-preview-btn").dispatch("click");
  assert.equal(byId.get("integration-plan-count").textContent, "Invalid");

  // Load oversized file rejected; valid file accepted -> preview -> apply
  byId.get("integration-file-input").files = [{ name: "huge.json", size: 25 * 1024 * 1024 }];
  byId.get("integration-file-input").dispatch("change");
  assert.match(alerts.at(-1), /limited to 20 MB/);

  byId.get("integration-file-input").files = [{ name: "good.json", size: 20, text: async () => '{"good":true}' }];
  byId.get("integration-file-input").dispatch("change");
  await new Promise((r) => setImmediate(r));
  byId.get("integration-preview-btn").dispatch("click");
  assert.equal(byId.get("integration-apply-btn").disabled, false);

  byId.get("integration-apply-btn").dispatch("click");
  await new Promise((r) => setImmediate(r));
  assert.equal(savedStates.length, 1);
  assert.equal(byId.get("integration-dialog").closed, true);
  assert.match(alerts.at(-1), /rb-1\.json/);
});
