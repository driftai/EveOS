import test from "node:test";
import assert from "node:assert/strict";
import path from "node:path";
import { pathToFileURL } from "node:url";

const REPO = path.resolve(import.meta.dirname, "..");
const PREVIEW_URL = pathToFileURL(path.join(REPO, "tools/Piano-Auto-Player/web/internal_preview.js")).href;
const BULK_URL = pathToFileURL(path.join(REPO, "tools/Piano-Auto-Player/web/bulk_conversion.js")).href;

function makeEl(tag, id = "") {
  const listeners = new Map();
  const classes = new Set();
  const attrs = {};
  const el = {
    tagName: tag.toUpperCase(),
    id,
    className: "",
    textContent: "",
    innerHTML: "",
    value: "",
    title: "",
    hidden: false,
    disabled: false,
    checked: false,
    dataset: {},
    files: [],
    children: [],
    parentElement: null,
    classList: { toggle(c, f) { if (f) classes.add(c); else classes.delete(c); }, contains: (c) => classes.has(c) },
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return attrs[k] ?? null; },
    append(...cs) { cs.forEach((c) => { c.parentElement = this; this.children.push(c); }); },
    appendChild(c) { c.parentElement = this; this.children.push(c); return c; },
    before() {},
    remove() { if (this.parentElement) this.parentElement.children = this.parentElement.children.filter((c) => c !== this); },
    focus() {},
    click() { this.clicked = (this.clicked || 0) + 1; },
    showModal() { this.opened = true; },
    insertAdjacentElement(_p, n) { this.siblings = this.siblings || []; this.siblings.push(n); return n; },
    addEventListener(t, fn) { if (!listeners.has(t)) listeners.set(t, []); listeners.get(t).push(fn); },
    dispatchEvent(ev) { for (const fn of listeners.get(ev.type) || []) fn(ev); },
    dispatch(t, ev = {}) { const e = { type: t, target: ev.target || this, preventDefault() {}, ...ev }; for (const fn of listeners.get(t) || []) fn(e); },
    querySelectorAll() { return []; },
    querySelector(sel) {
      for (const c of this.children) {
        if ((sel === "[data-bulk-state]" && "bulkState" in c.dataset) || (sel === "[data-bulk-spinner]" && "bulkSpinner" in c.dataset)) return c;
        const d = c.querySelector?.(sel);
        if (d) return d;
      }
      return null;
    },
  };
  return el;
}

test("Piano InternalPreviewPlayer and ServerOwnedPreview manage browser & server-owned lifecycles", async () => {
  const saved = {
    window: globalThis.window, document: globalThis.document,
    localStorage: globalThis.localStorage, Event: globalThis.Event,
  };
  const winListeners = new Map();
  const docListeners = new Map();
  const nativeCalls = [];
  let timers = [];

  const internalCb = makeEl("input", "internalPlay");
  const label = makeEl("label"); label.append(internalCb);
  const byId = new Map([["internalPlay", internalCb]]);
  const body = makeEl("body");

  globalThis.Event = class { constructor(t) { this.type = t; } };
  globalThis.localStorage = { getItem: () => null, setItem() {} };
  globalThis.window = {
    parent: null, opener: null,
    setTimeout: (fn) => { const id = timers.length + 1; timers.push({ id, fn, cleared: false }); return id; },
    clearTimeout: (id) => { const t = timers.find((x) => x.id === id); if (t) t.cleared = true; },
    addEventListener: (t, fn) => { if (!winListeners.has(t)) winListeners.set(t, []); winListeners.get(t).push(fn); },
    PianoEveOS: {
      getContext: () => ({ pianoNative: { available: true, preferred: false }, outputRoute: "CABLE" }),
      native: async (action, payload) => {
        nativeCalls.push([action, payload]);
        if (action === "attach") return { state: "idle" };
        if (action === "status") return { state: "complete", currentTime: 2, duration: 2, totalEvents: 2, currentIndex: 2 };
        return { state: action === "pause" && payload.paused ? "paused" : "playing", sessionId: "s1", currentTime: 0.5, duration: 2, totalEvents: 2, currentIndex: 1 };
      },
    },
  };
  globalThis.document = {
    hidden: false, body, head: makeEl("head"),
    createElement: (t) => {
      const el = makeEl(t);
      if (t === "input") Object.defineProperty(el, "id", { set(v) { this._id = v; byId.set(v, this); }, get() { return this._id || ""; } });
      return el;
    },
    getElementById: (id) => byId.get(id) || null,
    querySelector: () => null,
    addEventListener: (t, fn) => { if (!docListeners.has(t)) docListeners.set(t, []); docListeners.get(t).push(fn); },
  };

  try {
    const { InternalPreviewPlayer } = await import(PREVIEW_URL);
    const scheduled = [];
    const output = {
      sound: { soundId: "acoustic_grand", ensure: () => null },
      unlock: async () => true,
      setSound() {}, prepareSound: async () => true, soundLabel: () => "Grand",
      allOff() {},
      audioTime: () => 1.0,
      highlightToken() {}, unhighlightToken() {},
      highlightMidi() {}, unhighlightMidi() {},
      scheduleMidi: (m, id) => scheduled.push(["midi", m, id]),
      scheduleToken: (k, id) => scheduled.push(["tok", k, id]),
    };

    const player = new InternalPreviewPlayer(makeEl("div"), output);
    const timeline = {
      duration_ms: 500, total_events: 3,
      events: [
        { event_index: 1, at_ms: 0, duration_ms: 20, key: "a" },
        { event_index: 2, at_ms: 100, duration_ms: 20, midi_notes: [60, 64] },
        { event_index: 3, at_ms: 200, duration_ms: 20, note_spans: [{ midi: 67, offset_ms: 0, duration_ms: 20 }] },
      ],
    };

    assert.throws(() => player.start({ events: [] }), /no playable events/);
    player.start(timeline, 1, 0);
    assert.equal(player.status().status, "playing");
    assert.ok(scheduled.length >= 3);
    player._fireDue();
    assert.equal(player.togglePause(), true);
    assert.equal(player.status().status, "paused");
    assert.equal(player.seek(2), 2);
    assert.equal(player.togglePause(), false);
    const stopRes = player.stop();
    assert.equal(stopRes.ok, true);
    assert.equal(stopRes.resume_event, 2);
    player.reset();

    // Server-owned native preview branch
    player.native.control.checked = true;
    player.start(timeline, 1, 0);
    await new Promise((r) => setImmediate(r));
    assert.ok(nativeCalls.some(([a]) => a === "start"));
    player.native.adoptQueuedSession({ sessionId: "q9", state: "playing", currentIndex: 1, totalEvents: 3, currentTime: 0.1, duration: 2 }, timeline);
    assert.equal(player.status().server_owned, true);
    player.togglePause();
    player.seek(2);
    player.stop();
    assert.ok(nativeCalls.some(([a]) => a === "stop"));
  } finally {
    for (const [k, v] of Object.entries(saved)) {
      if (v === undefined) delete globalThis[k]; else globalThis[k] = v;
    }
  }
});

test("Piano setupBulkConversion queues URLs, classifies ready/review/error/blocked states, and clears finished", async () => {
  const saved = { window: globalThis.window, document: globalThis.document, fetch: globalThis.fetch };
  const winListeners = new Map();
  const byId = new Map();
  const bodyEl = makeEl("div");
  const singleForm = makeEl("form", "youtubePianoForm");
  const msgEl = makeEl("div", "youtubePianoMessage");
  byId.set("youtubePianoForm", singleForm);
  byId.set("youtubePianoMessage", msgEl);
  for (const id of ["bulkConversionMode", "bulkConversionUrls", "bulkConversionFile", "bulkFileBtn", "bulkQueueBtn", "bulkClearFinishedBtn", "bulkQueueSummary", "bulkConversionQueue"]) {
    byId.set(id, makeEl("div", id));
  }

  let depsReady = true;
  globalThis.fetch = async () => ({
    ok: true,
    json: async () => (depsReady ? { ready: true } : { ready: false, venv: false, ffmpeg: false }),
  });
  globalThis.window = {
    addEventListener: (t, fn) => { if (!winListeners.has(t)) winListeners.set(t, []); winListeners.get(t).push(fn); },
  };
  globalThis.document = {
    createElement: (t) => makeEl(t),
    querySelector: (sel) => (sel === ".media-conversion-body" ? bodyEl : null),
    getElementById: (id) => byId.get(id) || null,
  };

  try {
    const { setupBulkConversion } = await import(BULK_URL);
    const bulk = setupBulkConversion({
      youtubePiano: {
        transcribe: async (url) => {
          if (url.includes("ok")) {
            msgEl.textContent = "Loaded from the submitted source (YouTube)";
            for (const fn of winListeners.get("piano:workspace-staged") || []) fn();
          } else if (url.includes("rev")) {
            msgEl.textContent = "Choose the matching recording below";
          } else {
            throw new Error("network boom");
          }
        },
      },
      workspace: {},
    });

    byId.get("bulkConversionMode").checked = true;
    byId.get("bulkConversionMode").dispatch("change");
    assert.equal(singleForm.hidden, true);

    bulk.enqueue("https://youtu.be/ok1,https://youtu.be/rev2 https://youtu.be/err3");
    await new Promise((r) => setTimeout(r, 20));
    assert.deepEqual(bulk.jobs.map((j) => j.state), ["ready", "review", "error"]);

    // Clear finished empties all 3
    byId.get("bulkClearFinishedBtn").dispatch("click");
    assert.equal(bulk.jobs.length, 0);

    // Blocked dependency check marks queued jobs as error
    depsReady = false;
    bulk.enqueue(["https://youtu.be/blocked"]);
    await new Promise((r) => setTimeout(r, 20));
    assert.equal(bulk.jobs[0].state, "error");
    assert.match(bulk.jobs[0].message, /Blocked/);
  } finally {
    for (const [k, v] of Object.entries(saved)) {
      if (v === undefined) delete globalThis[k]; else globalThis[k] = v;
    }
  }
});
