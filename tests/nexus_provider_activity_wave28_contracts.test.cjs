const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");
const vm = require("node:vm");

const REPO = path.resolve(__dirname, "..");
const { createMachineSpacesProviderControl } = require(path.join(REPO, "tools/Nexus-Browser/machine-spaces/provider-control.js"));
const { createCapabilityGrant } = require(path.join(REPO, "tools/Nexus-Browser/machine-spaces/capability-grant.js"));
const ACTIVITY_SEARCH = path.join(REPO, "tools/Nexus-Browser/extension/content/activity-search.js");

test("Nexus provider-control routes all filesystem actions, terminal actions, approvals, conflicts, and errors", () => {
  const nowMs = Date.UTC(2027, 0, 1, 12, 0, 0);
  const fileGrant = createCapabilityGrant({
    repoRoot: REPO, targetId: "t1", ownerId: "owner-1",
    capabilities: [
      "files.list", "files.stat", "files.read", "files.search",
      "files.create", "files.write", "files.patch", "files.move", "files.delete",
    ],
    mode: "persistent", now: () => nowMs,
  });
  const state = {
    rooms: [{
      id: "r1",
      spaces: [{
        id: "s1", name: "Main", resourceIds: ["t1"],
        fileGrants: [fileGrant], fileRequests: [], requests: [], grant: null,
      }],
    }],
  };
  let grantReturn = null;
  const results = [];
  const ctrl = createMachineSpacesProviderControl({
    getState: () => state,
    broker: { target: (id) => (id === "t1" ? { id: "t1", title: "Shell", type: "pty", busy: false, cwd: REPO } : null) },
    approvals: {
      prepare: ({ requestId, command }) => ({ requestId, approvalId: "ap1", commandDigest: "dig", commandSummary: command }),
      peek: () => ({ command: "echo hi" }),
    },
    spool: { page: (id) => ({ outputId: id, text: "out", nextOffset: null }) },
    resolveRoomSpace: (room) => room.spaces[0],
    grantRecord: () => grantReturn,
    saveState: (s) => s,
    broadcastState() {},
    watchers: [{}],
    sendRoomSnapshot() {},
    execute: async () => {},
    saveRequest() {},
    publicRequest: (r) => ({ requestId: r.requestId, state: r.state }),
    machineError: (code, msg) => Object.assign(new Error(msg), { code }),
    now: () => nowMs,
    filesystem: {
      repoRootResolver: (cwd) => cwd,
      broker: {
        list: () => ({ path: ".", entries: ["a.js"] }),
        tree: () => ({ path: ".", entries: ["a.js", "b.js"] }),
        stat: () => ({ path: "a.js", type: "file" }),
        read: () => ({ path: "a.js", bytes: 12, content: "hello" }),
        search: () => ({ scannedFiles: 1, results: [{ path: "a.js" }] }),
        navStatus: () => ({ ok: true }),
        navSearch: () => ({ examined: 3, results: ["a.js"] }),
        create: (_r, p) => ({ path: p }),
        write: (_r, p) => ({ path: p, bytes: 5 }),
        patch: (_r, p) => ({ path: p }),
        move: (_r, s, d) => ({ source: s, destination: d }),
        remove: (_r, p) => ({ path: p }),
      },
    },
  });

  const origin = { roomId: "r1", executorMemberId: "m1", executorName: "Astro", agentMessageId: "msg1" };
  const call = (command, requestId, opts = {}) => {
    results.length = 0;
    ctrl.route(
      { source: "dex", command, requestId, ws: {}, origin: opts.noOrigin ? null : origin, boundRoomId: opts.boundRoomId ?? "r1" },
      { sendResult: (_t, r) => results.push(r), commitOriginReceipt: () => ({ ok: true }) }
    );
    return results[0];
  };

  assert.equal(ctrl.owns("files_read"), true);
  assert.equal(ctrl.owns("unknown_op"), false);

  // Filesystem grants + every file action + idempotent replay + conflict
  assert.equal(call({ action: "files_grants" }, "fg1").ok, true);
  for (const [idx, cmd] of [
    { action: "files_list", path: "." },
    { action: "files_tree", path: "." },
    { action: "files_stat", path: "a.js" },
    { action: "files_read", path: "a.js" },
    { action: "files_search", query: "hi", path: "." },
    { action: "nav_status" },
    { action: "nav_search", query: "a" },
    { action: "files_create", path: "c.js", content: "1" },
    { action: "files_write", path: "c.js", content: "2", expectedSha256: "x" },
    { action: "files_patch", path: "c.js", before: "2", after: "3", expectedSha256: "x" },
    { action: "files_move", source: "c.js", destination: "d.js", expectedSha256: "x" },
    { action: "files_delete", path: "d.js", expectedSha256: "x" },
  ].entries()) {
    const r = call({ ...cmd, terminal: "t1" }, `req-f-${idx}`);
    assert.equal(r.ok, true, `${cmd.action} failed: ${r.message}`);
  }
  assert.equal(call({ action: "files_status", requestId: "req-f-0" }, "fs1").data.state, "completed");
  // Idempotent replay with same digest & conflict with different digest
  assert.match(call({ action: "files_list", path: ".", terminal: "t1" }, "req-f-0").message, /already exists/);
  assert.equal(call({ action: "files_stat", path: "other.js", terminal: "t1" }, "req-f-0").code, "MACHINE_REQUEST_ID_CONFLICT");

  // Terminal targets, exec (approval-required & auto-granted), status, output
  assert.equal(call({ action: "terminal_targets" }, "tt1").data.targets.length, 1);
  assert.equal(call({ action: "terminal_exec", terminal: "t1", command: "echo hi" }, "te1").data.request.state, "approval-required");
  assert.equal(call({ action: "terminal_status", requestId: "te1" }, "ts1").data.state, "approval-required");
  grantReturn = { command: "pwd", commandSummary: "pwd", commandDigest: "d2", grantId: "g1", approvalMode: "auto", approvedByMemberId: "m0", approvedByName: "Drift", risk: "low", createdAt: nowMs };
  assert.equal(call({ action: "terminal_exec", terminal: "t1", command: "pwd" }, "te2").data.request.state, "queued");
  assert.equal(call({ action: "terminal_output", outputId: "o1" }, "to1").data.text, "out");
  assert.equal(call({ action: "terminal_exec", terminal: "t1", command: "pwd" }, "te3", { noOrigin: true }).code, "MACHINE_ORIGIN_REQUIRED");
});

test("Nexus activity-search clicks marker, locates search panel, scrolls/parses results, and closes cleanly", async () => {
  const events = [];
  class FakeElement {
    constructor(tag, text = "", attrs = {}) {
      this.tagName = tag;
      this.innerText = text;
      this.textContent = text;
      this.attrs = { ...attrs };
      this.href = attrs.href || "";
      this.title = attrs.title || "";
      this.children = [];
      this.parentElement = null;
      this.scrollTop = 0;
      this.scrollHeight = 100;
      this.clientHeight = 100;
    }
    append(c) { c.parentElement = this; this.children.push(c); return c; }
    getAttribute(k) { return this.attrs[k] ?? null; }
    getBoundingClientRect() { return { width: 400, height: 320 }; }
    matches(sel) { return sel.includes(this.tagName.toLowerCase()) || (sel.includes("button") && this.tagName === "BUTTON"); }
    contains(other) { return this === other || this.children.some((c) => c.contains(other)); }
    dispatchEvent(ev) { events.push(ev.type); }
    click() { this.onClick?.(); }
    querySelectorAll(sel) {
      const out = [];
      const walk = (n) => {
        for (const c of n.children) {
          if (
            (sel.includes("a[href]") && c.tagName === "A" && c.href) ||
            (sel.includes("article") && c.tagName === "ARTICLE") ||
            (sel.includes("button") && c.tagName === "BUTTON") ||
            sel === "*"
          ) out.push(c);
          walk(c);
        }
      };
      walk(this);
      return out;
    }
    querySelector(sel) {
      if (sel.includes("h1")) return this.children.find((c) => c.tagName === "H3") || null;
      return null;
    }
  }

  let panelOpen = false;
  const marker = new FakeElement("BUTTON", "3 web pages found");
  marker.onClick = () => { panelOpen = true; };

  const panel = new FakeElement("DIV", "Search results (2)");
  panel.scrollHeight = 500; panel.clientHeight = 200;
  const card1 = new FakeElement("ARTICLE", "Example Guide\nexample.org\nDetailed guide about topic");
  card1.append(new FakeElement("H3", "Example Guide"));
  card1.append(new FakeElement("A", "Example Guide", { href: "https://example.org/guide" }));
  const card2 = new FakeElement("ARTICLE", "Second Source\ndocs.dev\nExtra reference snippet here");
  card2.append(new FakeElement("A", "Second Source", { href: "https://docs.dev/ref" }));
  const closeBtn = new FakeElement("BUTTON", "×", { "aria-label": "Close" });
  let closed = false;
  closeBtn.onClick = () => { closed = true; panelOpen = false; };
  panel.append(card1); panel.append(card2); panel.append(closeBtn);

  const document = {
    body: new FakeElement("BODY"),
    contains: () => true,
    dispatchEvent: (ev) => events.push(ev.type),
    querySelectorAll: (sel) => (panelOpen && sel.includes("dialog") ? [panel] : []),
  };
  const win = {};
  const ctx = vm.createContext({
    window: win, document, Element: FakeElement, URL,
    location: { href: "https://chat.deepseek.com/" },
    MouseEvent: class { constructor(t) { this.type = t; } },
    KeyboardEvent: class { constructor(t) { this.type = t; } },
    getComputedStyle: () => ({ cursor: "pointer", overflowY: "auto" }),
    setTimeout: (fn) => { fn(); return 0; },
  });
  ctx.globalThis = ctx;
  vm.runInContext(fs.readFileSync(ACTIVITY_SEARCH, "utf8"), ctx, { filename: ACTIVITY_SEARCH });

  const bridge = ctx.BrowserAiBridgeActivitySearch.createSearchBridge({
    visible: () => true,
    compactText: (s) => String(s || "").replace(/\s+/g, " ").trim(),
    markerCandidates: () => [{ type: "search", node: marker, label: "3 web pages", count: 2 }],
    searchHandles: new Map([["req1", [{ node: marker, label: "Found", count: 2 }]]]),
  });

  const res = await bridge.getSearchResults("req1", 0);
  assert.equal(res.ok, true);
  assert.equal(res.results.length, 2);
  assert.equal(res.results[0].domain, "example.org");
  assert.equal(closed, true);
  assert.equal(panel.scrollTop, 0);
});
