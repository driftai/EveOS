const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const REPO = path.resolve(__dirname, "..");
const SIDEBAR_ITEM = path.join(REPO, "js/modules/ui/sidebar.runtime.workspace.item.js");
const RENDER_BLOBS = path.join(REPO, "js/modules/features/constellation-map/constellation-map.render.blobs.js");
const WEBGL_SHADERS = path.join(REPO, "js/modules/features/constellation-map/constellation-map.fx.effects.webgl.shaders.js");

function makeNode(tag) {
  const classes = new Set();
  const attrs = {};
  const listeners = new Map();
  return {
    tagName: tag.toUpperCase(),
    className: "",
    textContent: "",
    title: "",
    hidden: false,
    draggable: false,
    dataset: {},
    children: [],
    style: { setProperty() {} },
    get childElementCount() { return this.children.length; },
    classList: {
      add(...cs) { cs.forEach((c) => classes.add(c)); },
      remove(...cs) { cs.forEach((c) => classes.delete(c)); },
      toggle(c, f) { if (f) classes.add(c); else classes.delete(c); },
      contains(c) { return classes.has(c); },
    },
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return attrs[k]; },
    removeAttribute(k) { delete attrs[k]; },
    appendChild(c) { this.children.push(c); return c; },
    replaceChildren(...cs) { this.children = cs; },
    prepend(c) { this.children.unshift(c); },
    addEventListener(t, fn) { if (!listeners.has(t)) listeners.set(t, []); listeners.get(t).push(fn); },
    dispatch(t, ev = {}) { for (const fn of listeners.get(t) || []) fn(ev); },
    getBoundingClientRect: () => ({ left: 0, top: 0, right: 20, width: 200, height: 32 }),
    closest: (sel) => (sel === ".ws-toggle" && classes.has("ws-toggle") ? true : null),
  };
}

test("sidebar.runtime.workspace.item renders hierarchy, toggle, drops, click guards, and unidex exit", () => {
  const sidebarEl = makeNode("aside");
  sidebarEl.classList.add("is-expanded");
  const container = makeNode("div");
  const switched = [], movedCards = [], childRenders = [], popouts = [];
  const config = { activeWorkspace: "ws1", viewMode: "unidex", collapsedTabs: ["ws1"], groupOverviewId: "" };
  const win = {
    EveSidebarRuntime: {
      isFrequentWorkspace: (w) => w.id === "ws1",
      isHoverRevealActive: () => true,
      invalidateHoverRevealPreview() {},
      registerWorkspaceItemElement() {},
      appendFrequentWorkspaceBadge() {},
      attachNestedWorkspacePointerDrag() {},
    },
    UnidexView: { resetSelection() {} },
    moveCategoryCardToWorkspace: (...args) => movedCards.push(args),
  };
  const ctxObj = vm.createContext({
    window: win,
    config,
    Element: Object,
    document: {
      createElement: (t) => makeNode(t),
      createDocumentFragment: () => makeNode("frag"),
      getElementById: (id) => (id === "sidebar" ? sidebarEl : null),
    },
    saveConfig() {},
    switchWorkspace: (id, opts) => switched.push([id, opts]),
    showWsContext() {},
    showWsPopout: (_e, w) => popouts.push(w.id),
    hideWsPopout() {},
  });
  vm.runInContext(fs.readFileSync(SIDEBAR_ITEM, "utf8"), ctxObj, { filename: SIDEBAR_ITEM });
  assert.equal(win.EveSidebarRuntime.workspaceItemReady, true);

  const renderItem = win.EveSidebarRuntime.createWorkspaceItemRenderer({
    renderParentEntries: (_c, parentId) => childRenders.push(parentId),
  });
  let hovered = "", dragWs = "", dragGroup = "";
  const rctx = {
    groupsApi: { getGroupsForParent: () => [] },
    isWorkspaceEffectivelyInactive: (w) => !!w.inactive,
    shouldShowInactiveTabs: () => false,
    shouldShowDatapackBadges: () => true,
    getWorkspaceSummary: () => ({ bookmarkCount: 7, localIssueCount: 2 }),
    getDraggedWorkspaceId: () => dragWs,
    getDraggedGroupId: () => dragGroup,
    canDropGroupIntoWorkspace: () => !!dragGroup,
    getHoveredWorkspaceTarget: () => hovered,
    setHoveredWorkspaceTarget: (v) => { hovered = v; },
    getVisibleParentEntries: () => [],
    moveWorkspaceToParentContext: (id, target) => id !== target,
    moveGroupToParentContext: () => true,
    saveAndRefresh() {},
  };

  // Inactive skipped when hidden
  renderItem(rctx, { id: "off", name: "Off", inactive: true }, container, 0);
  assert.equal(container.children.length, 0);

  // Active workspace with subtabs, collapsed -> expand via toggle -> click switches and exits unidex
  const ws = { id: "ws1", name: "Main", subTabs: [{ id: "sub1" }], hiddenInParent: true };
  renderItem(rctx, ws, container, 1, { groupPreview: true, groupPreviewBaseDepth: 1, groupColor: "#f0f" });
  const wrapper = container.children[0];
  const item = wrapper.children[0];
  const toggleBtn = item.children[0];
  toggleBtn.onclick({ preventDefault() {}, stopPropagation() {} });
  assert.deepEqual(childRenders, ["ws1"]);
  assert.deepEqual(config.collapsedTabs, []);

  // Category card drop
  item.ondrop({
    preventDefault() {}, stopPropagation() {},
    dataTransfer: {
      types: ["application/x-eve-category-card"],
      getData: () => JSON.stringify({ type: "category-card", workspaceId: "ws2", categoryName: "News" }),
    },
  });
  assert.equal(movedCards.length, 1);
  assert.equal(movedCards[0][2], "ws1");

  // Workspace dragover/drop + group drop + pointer drop
  dragWs = "ws2";
  item.ondragover({ preventDefault() {}, dataTransfer: {} });
  assert.equal(hovered, "ws1");
  item.ondragleave();
  assert.equal(hovered, "");
  assert.equal(item.__eveSidebarApplyPointerDrop("ws2"), true);
  assert.equal(item.__eveSidebarApplyPointerDrop("ws1"), false);
  dragWs = ""; dragGroup = "grp1";
  item.ondrop({ preventDefault() {}, stopPropagation() {}, dataTransfer: { getData: () => "" } });

  // Normal click exits unidex and calls switchWorkspace
  item.onmousedown({ button: 0 });
  item.onclick({ preventDefault() {}, stopPropagation() {}, target: item, clientX: 80 });
  assert.equal(config.viewMode, "grid");
  assert.equal(switched.length, 1);
  assert.equal(switched[0][0], "ws1");
  assert.equal(switched[0][1].forceRender, true);
  item.dispatch("mouseenter", {});
  assert.deepEqual(popouts, ["ws1"]);
});

test("constellation-map.render.blobs builds onion/direct groups, convex hull, and layered passes", () => {
  const nodes = [
    { id: "ws", kind: "workspace", x: 0, y: 0, radius: 24, data: {} },
    { id: "cat", kind: "category", x: 80, y: 10, radius: 18, data: { anchorNodeId: "ws" } },
    { id: "fld", kind: "folder", x: 140, y: 60, radius: 14, data: { anchorNodeId: "cat", depth: 1 } },
    { id: "lnk", kind: "link", x: 180, y: 100, radius: 8, data: { anchorNodeId: "fld", depth: 2 } },
  ];
  let mode = "onion", enabled = true, layered = true, rootShells = true;
  const win = {
    EveConstellationMap: {
      _shared: {
        state: { nodes, transform: { scale: 1.2 } },
        text: (v, d) => (v == null ? d : String(v)),
        clamp: (v, lo, hi) => Math.max(lo, Math.min(hi, v)),
        ensureBlobControls() {},
        isBlobVisualsEnabled: () => enabled,
        isBlobRootShellsEnabled: () => rootShells,
        isBlobLayeredEnabled: () => layered,
        getBlobMode: () => mode,
        getBlobTuningValue: (k) => ({ padding: 20, bridgeWidth: 0.7, rootScale: 1.2, opacity: 1, outline: 1, layerGap: 5 }[k]),
        getMapThemeRgba: (k, a) => `rgba(${k},${a.toFixed(2)})`,
      },
    },
  };
  const ctx = vm.createContext({ window: win });
  vm.runInContext(fs.readFileSync(RENDER_BLOBS, "utf8"), ctx, { filename: RENDER_BLOBS });

  const ops = [];
  const canvasCtx = {
    save: () => ops.push("save"),
    restore: () => ops.push("restore"),
    beginPath: () => ops.push("beginPath"),
    closePath: () => ops.push("closePath"),
    moveTo: () => {},
    lineTo: () => {},
    quadraticCurveTo: () => ops.push("quad"),
    arc: () => ops.push("arc"),
    fill: () => ops.push("fill"),
    stroke: () => ops.push("stroke"),
    setLineDash: () => {},
  };

  win.EveConstellationMap._renderBlobs.drawBlobLayers(canvasCtx);
  assert.ok(ops.filter((o) => o === "quad").length > 10);
  assert.ok(ops.filter((o) => o === "fill").length === 9); // 3 groups * 3 layered passes

  // Direct mode, unlayered, no root shells -> only folder group (1 pass)
  ops.length = 0; mode = "direct"; layered = false; rootShells = false;
  win.EveConstellationMap._renderBlobs.drawBlobLayers(canvasCtx);
  assert.equal(ops.filter((o) => o === "fill").length, 1);

  // Disabled -> no-op
  ops.length = 0; enabled = false;
  win.EveConstellationMap._renderBlobs.drawBlobLayers(canvasCtx);
  assert.equal(ops.length, 0);
});

test("constellation-map CosmicSunEffect compiles shaders, draws frames, and runs cleanups on dispose", () => {
  const glOps = [];
  let compileOk = true, linkOk = true;
  const fakeGl = {
    VERTEX_SHADER: 1, FRAGMENT_SHADER: 2, COMPILE_STATUS: 3, LINK_STATUS: 4,
    ARRAY_BUFFER: 5, STATIC_DRAW: 6, FLOAT: 7, TRIANGLES: 8,
    viewport: () => glOps.push("viewport"),
    createShader: (t) => ({ t }),
    deleteShader: () => glOps.push("deleteShader"),
    shaderSource() {},
    compileShader() {},
    getShaderParameter: () => compileOk,
    createProgram: () => ({}),
    deleteProgram: () => glOps.push("deleteProgram"),
    useProgram() {},
    attachShader() {},
    linkProgram() {},
    getProgramParameter: () => linkOk,
    createBuffer: () => ({}),
    deleteBuffer: () => glOps.push("deleteBuffer"),
    bindBuffer() {},
    bufferData() {},
    getAttribLocation: () => 0,
    enableVertexAttribArray() {},
    vertexAttribPointer() {},
    getUniformLocation: (_p, n) => n,
    uniform2f() {},
    uniform1f() {},
    drawArrays: () => glOps.push("drawArrays"),
  };
  class BaseEffect {
    init() { this.running = true; this.cleanups = []; this.pointer = { x: 0.5, y: 0.5 }; }
    bindPointer() {}
    addCleanup(fn) { this.cleanups.push(fn); }
    getFxValue() { return 1; }
    updatePointerIdle() {}
    dispose() { this.running = false; for (const fn of this.cleanups) fn(); }
  }
  const win = {
    innerWidth: 800, innerHeight: 600, devicePixelRatio: 2,
    addEventListener() {}, removeEventListener() {},
    EveConstellationMap: { _fxBase: { BaseEffect, ThreeSceneEffect: BaseEffect, NOISE_GLSL: "" } },
  };
  const canvas = makeNode("canvas");
  canvas.getContext = () => fakeGl;
  const container = makeNode("div");
  const ctx = vm.createContext({
    window: win,
    document: { createElement: () => canvas },
    performance: { now: () => 1000 },
    requestAnimationFrame: () => 1,
    Float32Array,
  });
  vm.runInContext(fs.readFileSync(WEBGL_SHADERS, "utf8"), ctx, { filename: WEBGL_SHADERS });

  const effect = new win.EveConstellationMap._fxWebGlShaders.CosmicSunEffect();
  effect.init(container);
  assert.ok(glOps.includes("drawArrays"));
  effect.dispose();
  assert.ok(glOps.includes("deleteShader") && glOps.includes("deleteProgram") && glOps.includes("deleteBuffer"));

  // Compile failure disposes cleanly without drawing
  glOps.length = 0; compileOk = false;
  const bad = new win.EveConstellationMap._fxWebGlShaders.CosmicSunEffect();
  bad.init(container);
  assert.equal(glOps.includes("drawArrays"), false);
  assert.equal(bad.running, false);
});
