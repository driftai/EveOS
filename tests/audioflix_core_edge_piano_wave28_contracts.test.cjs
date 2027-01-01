const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const REPO = path.resolve(__dirname, "..");
const AUDIO_JS = path.join(REPO, "js/modules/features/audioflix/audioflix.audio.js");
const EDGE_JS = path.join(REPO, "js/modules/features/audioflix/audioflix.spotify.edge.js");
const PFIV_JS = path.join(REPO, "js/modules/features/audioflix/audioflix.piano.frontend.internal.js");

function makeNode(tag) {
  const listeners = new Map();
  const attrs = {};
  const node = {
    tagName: tag.toUpperCase(),
    className: "",
    textContent: "",
    innerHTML: "",
    title: "",
    hidden: false,
    disabled: false,
    draggable: false,
    isConnected: true,
    dataset: {},
    style: { cssText: "" },
    children: [],
    parentNode: null,
    append(...cs) { cs.forEach((c) => { c.parentNode = this; this.children.push(c); }); },
    prepend(c) { c.parentNode = this; this.children.unshift(c); },
    replaceChildren(...cs) { this.children = []; this.append(...cs); },
    remove() { if (this.parentNode) this.parentNode.children = this.parentNode.children.filter((c) => c !== this); },
    setAttribute(k, v) { attrs[k] = String(v); },
    getAttribute(k) { return attrs[k] ?? null; },
    contains(other) { return this === other || this.children.some((c) => c.contains?.(other)); },
    focus() { this.focused = true; },
    getBoundingClientRect: () => ({ top: 0, height: 40 }),
    addEventListener(t, fn) { if (!listeners.has(t)) listeners.set(t, []); listeners.get(t).push(fn); },
    dispatch(t, ev = {}) {
      const e = { type: t, target: ev.target || this, preventDefault() {}, stopPropagation() {}, ...ev };
      for (const fn of listeners.get(t) || []) fn(e);
    },
    querySelector(sel) {
      for (const c of this.children) {
        if (matchesSel(c, sel)) return c;
        const deep = c.querySelector?.(sel);
        if (deep) return deep;
      }
      return null;
    },
    closest(sel) {
      if (matchesSel(this, sel)) return this;
      return this.parentNode?.closest?.(sel) || null;
    },
  };
  return node;
}

function matchesSel(node, sel) {
  if (!node || !sel) return false;
  if (sel.startsWith(".")) return String(node.className || "").split(/\s+/).includes(sel.slice(1));
  const m = /^\[([^=\]]+)(?:="([^"]*)")?\]$/.exec(sel);
  if (m) {
    const attr = m[1];
    if (attr.startsWith("data-")) {
      const camel = attr.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
      return m[2] === undefined ? camel in node.dataset : String(node.dataset[camel]) === m[2];
    }
    return m[2] === undefined ? node.getAttribute(attr) != null : node.getAttribute(attr) === m[2];
  }
  return false;
}

test("audioflix.audio and audioflix.spotify.edge coordinate direct, native, URL, and Edge playback lifecycles", async () => {
  const events = [];
  let urlActive = false, urlPlaying = null, nativeSuppress = false, captureActive = false;
  const edgeRequests = [];

  class FakeAudio {
    constructor() {
      this.currentTime = 0; this.duration = 120; this.paused = true; this.volume = 1; this.playbackRate = 1; this.src = "";
      this._ls = new Map();
    }
    addEventListener(t, fn) { if (!this._ls.has(t)) this._ls.set(t, []); this._ls.get(t).push(fn); }
    emit(t) { for (const fn of this._ls.get(t) || []) fn(); }
    async play() { this.paused = false; this.emit("play"); }
    pause() { this.paused = true; this.emit("pause"); }
  }

  let nativeCtrl = null, nativeRuntimeRef = null;
  const stage = makeNode("div");
  const headerControls = makeNode("div");
  const tools = makeNode("div"); tools.className = "audioflix-provider-tools";
  const prevBtn = makeNode("button"); prevBtn.dataset.urlPlayerAction = "prev";
  const nextBtn = makeNode("button"); nextBtn.dataset.urlPlayerAction = "next";
  const rateSel = makeNode("select"); rateSel.className = "audioflix-provider-rate";
  stage.querySelector = (sel) => {
    if (sel === "header > div:last-child") return headerControls;
    if (sel === ".audioflix-provider-tools") return tools;
    if (sel === '[data-url-player-action="prev"]') return prevBtn;
    if (sel === '[data-url-player-action="next"]') return nextBtn;
    if (sel === ".audioflix-provider-rate") return rateSel;
    if (sel.includes("data-edge-queue-action")) return tools.children.find((c) => sel.includes(c.dataset.edgeQueueAction)) || null;
    return null;
  };
  const win = {
    dispatchEvent: (ev) => events.push(ev),
    addEventListener() {},
    EveAudioflixState: {
      ensure: () => ({ nativeOutputLabel: "CABLE", music: [{ id: "sp1", title: "Edge Song", url: "https://open.spotify.com/track/1234567890123456789012", duration: 180 }] }),
      normalizeVolume: (v, d) => (Number.isFinite(Number(v)) ? Number(v) : d),
      updateItem() {}, recordPlay() {}, setItemVolume() {},
    },
    EveAudioflixAudioCodec: { getDecodedBuffer: async () => ({ duration: 10 }), encodeBufferToBase64: () => "AA==" },
    EveAudioflixAudioWaveform: { createController: () => ({ attach() {}, attachPlayer() {}, start() {}, stop() {}, playBufferWaveform() {}, getContext: () => ({}) }) },
    EveAudioflixAudioOutput: {
      createController: () => ({
        applySink() {}, selectOutput() {}, listOutputs: async () => [], setOutputById: async () => true, unlockDeviceLabels: async () => true,
        tryNativePlayback: async () => false, browserOutputStatus: () => ({ activeSinkId: "default", hasSetSinkId: true, hasAudioContextSink: true, hasOutputPicker: false, hasEnumerate: true, secureContext: true }),
        resolvePlaybackSink: () => "default", routeBrowserStream: async () => "",
      }),
    },
    EveAudioflixAudioCapture: {
      createController: () => ({
        start: async () => { captureActive = true; return true; },
        stop: async () => { captureActive = false; return true; },
        isActive: () => captureActive,
      }),
    },
    EveAudioflixAudioNative: {
      createController: ({ runtime }) => {
        nativeRuntimeRef = runtime;
        return {
          nativeProgress() {},
          finishNative() {},
          startNativeBuffer: async (buf, _item, at) => {
            runtime.buffer = buf; runtime.mode = "sound"; runtime.pausedAt = at;
            nativeCtrl = { currentTime: () => at + 1, setVolume() {} };
            runtime.controller = nativeCtrl;
          },
          stopNativePlayback: async (keep) => {
            runtime.controller = null;
            if (!keep) { runtime.mode = ""; runtime.buffer = null; runtime.pausedAt = 0; }
          },
        };
      },
    },
    EveAudioflixAudioLayers: {
      createController: () => ({
        layerPlay: async () => true, projectExternalLayer() {}, stopItemLayers: () => [], stopAll: () => [],
        pauseAll() {}, resumeAll() {}, isPaused: () => false, hasLayers: () => false, updateVolume() {},
      }),
    },
    EveAudioflixUrlPlayback: {
      createController: () => ({
        isActive: () => urlActive, matches: (it) => String(it?.id || it) === String(urlPlaying?.id),
        shouldPreferBrowser: (it) => Boolean(it?.preferUrl),
        canHandle: () => true,
        play: async (it) => { urlActive = true; urlPlaying = it; },
        stop: async () => { urlActive = false; urlPlaying = null; },
        pause: async () => {}, seek: async () => true, setVolume() {}, setQueue() {}, setRate() {}, getRate: () => 1,
        getPlaybackState: () => ({ item: urlPlaying, currentTime: 5, duration: 90, paused: false, native: false }),
        presentExternal() {}, isInternalViewOpen: () => false, hideInternalView() {}, closeInternalView() {}, getAudioElement: () => null,
      }),
    },
    EveAudioflixPlaybackPolicy: {
      resolve: (it) => ({ spotifyMethod: it?.spotifyMethod || "auto", outputMode: "default" }),
      prepareItem: (it) => ({ item: { ...it }, policy: { spotifyMethod: it?.spotifyMethod || "auto", outputMode: "default" } }),
      policyOf: () => ({ outputMode: "default" }),
    },
    EveAudioflixSpotifyMedia: {
      ready: true,
      fromItem: (it) => (String(it?.url || "").includes("spotify.com/track/") ? { spotifyUri: "spotify:track:1234567890123456789012" } : null),
    },
    EveAudioflixSpotifyEdgeHandoff: { releaseIdleManagedEngineBeforeEmbed: async () => true },
    EveAudioflixInternalPlayer: {
      createController: () => ({
        open: () => makeNode("div"), setVisualVisible() {}, setStatus() {}, sync() {}, setQueue() {}, hide() {},
        getStage: () => stage,
      }),
    },
    EveAudioflixNative: {
      ready: true,
      shouldSuppressBrowserPlayback: () => nativeSuppress,
      setVoiceVolume() {}, clearVoices: async () => true, stopStream: async () => true,
      request: async (ep, opts) => {
        if (ep.endsWith("/status")) return { running: false };
        const body = JSON.parse(opts.body);
        edgeRequests.push(body.action);
        return { ok: true, running: true, status: "cable-routed", routeConfirmed: true, deviceName: "CABLE", mediaRevision: 1, identity: "spotify:track:1234567890123456789012", state: { paused: false, currentTime: 10, duration: 180, ended: false } };
      },
    },
    EveAudioflix: { queueConnection: { snapshot: () => ({ entries: [{ id: "sp1" }, { id: "sp2" }], currentIndex: 0, shuffle: false, loop: true }), action() {}, step() {}, jump() {} } },
  };
  const ctx = vm.createContext({
    window: win, document: { createElement: (t) => makeNode(t) },
    Audio: FakeAudio, CustomEvent: class { constructor(t, o) { this.type = t; this.detail = o?.detail; } },
    setInterval: () => 1, console: { warn() {}, info() {}, error() {} },
  });
  vm.runInContext(fs.readFileSync(AUDIO_JS, "utf8"), ctx, { filename: AUDIO_JS });
  vm.runInContext(fs.readFileSync(EDGE_JS, "utf8"), ctx, { filename: EDGE_JS });

  const audio = win.EveAudioflixAudio;
  assert.equal(audio.ready, true);
  assert.equal(audio.setPlaybackRate(10), 4);
  // Direct music playback -> seek -> pause -> resume -> volume -> ended
  await audio.playItem({ id: "m1", type: "music", title: "Track", url: "https://cdn.example/a.mp3", volume: 0.8 });
  assert.equal(await audio.seek(30), true);
  assert.equal(audio.getPlaybackState().currentTime, 30);
  audio.updateItemVolume("m1", 0.5);
  await audio.pause();
  await audio.resume();
  audio.getAudioElement().emit("ended");

  // Sound on native suppressed route -> pause -> seek -> stopAll
  nativeSuppress = true;
  await audio.playItem({ id: "s1", type: "sound", title: "Ding", url: "https://cdn.example/ding.wav" });
  assert.equal(audio.getPlaybackState().native, true);
  await audio.pause();
  await audio.seek(4);
  await audio.playSound({ id: "s2", url: "https://cdn.example/pop.wav" });
  await audio.stopItemLayers("s1");
  await audio.stopAll();
  nativeSuppress = false;

  // Spotify Official Embed lifecycle through audioflix.spotify.edge.js
  const spItem = { id: "sp1", type: "music", title: "Edge Song", url: "https://open.spotify.com/track/1234567890123456789012", spotifyMethod: "embed", volume: 0.9 };
  assert.equal(await audio.playItem(spItem), true);
  assert.equal(await audio.openInternalView(spItem), true);
  assert.equal(audio.isInternalViewOpen(), true);
  await audio.pause();
  await audio.resume();
  await audio.seek(42);
  audio.updateItemVolume("sp1", 0.4);
  await audio.stopAll();
  assert.ok(edgeRequests.includes("play") && edgeRequests.includes("pause") && edgeRequests.includes("resume") && edgeRequests.includes("seek") && edgeRequests.includes("volume") && edgeRequests.includes("stop"));
});

test("audioflix.piano.frontend.internal opens, renders queue, toggles view states, detaches, and dispatches commands", () => {
  const host = makeNode("div");
  const canvas = makeNode("div"); canvas.dataset.pianoFrontend = "";
  host.append(canvas);
  const commands = [];
  let subscriber = null;
  const detachedDoc = {
    open() {}, write() {}, close() {},
    _now: makeNode("strong"), _list: makeNode("div"),
    querySelector(sel) { return sel === "[data-now]" ? this._now : sel === "[data-list]" ? this._list : null; },
  };
  let docKeyCb = null;
  const win = {
    open: () => ({ closed: false, document: detachedDoc }),
    EveAudioflixPianoFrontend: { ready: true, mount() {}, handleAction: () => false },
    EveAudioflixPianoFrontendPorts: {
      ready: true,
      snapshot: () => ({ queue: { mode: "manual", cursor: 1, currentId: "q2", loop: true, items: [{ queueId: "q1", label: "First" }, { queueId: "q2", label: "Now" }, { queueId: "q3", label: "Next" }] } }),
      command: (cmd, data) => commands.push([cmd, data]),
      subscribe: (fn) => { subscriber = fn; },
    },
  };
  const ctx = vm.createContext({
    window: win,
    document: {
      activeElement: makeNode("button"),
      createElement: (t) => makeNode(t),
      addEventListener: (t, fn) => { if (t === "keydown") docKeyCb = fn; },
    },
  });
  // Make innerHTML populate the expected pfiv structure when overlay is created
  const origCreate = ctx.document.createElement;
  ctx.document.createElement = (t) => {
    const el = origCreate(t);
    Object.defineProperty(el, "innerHTML", {
      set(html) {
        this._html = html;
        if (html.includes("piano-pfiv-dialog")) {
          for (const action of ["minimize", "expand", "detach", "close", "play", "stop", "previous", "next", "shuffle", "clear"]) {
            const b = origCreate("button"); b.dataset.pfivAction = action; this.append(b);
          }
          for (const k of ["pfivNow", "pfivNext", "pfivStatus", "pfivList", "pfivNote"]) {
            const d = origCreate("div"); d.dataset[k] = ""; this.append(d);
          }
        }
      },
      get() { return this._html || ""; },
    });
    return el;
  };
  vm.runInContext(fs.readFileSync(PFIV_JS, "utf8"), ctx, { filename: PFIV_JS });

  win.EveAudioflixPianoFrontend.mount(host);
  assert.equal(win.EveAudioflixPianoFrontendInternal.open(), true);
  const overlay = canvas.querySelector(".piano-pfiv-overlay");
  assert.equal(overlay.querySelector("[data-pfiv-now]").textContent, "Now");
  assert.equal(overlay.querySelector("[data-pfiv-next]").textContent, "Next");
  // Trigger minimize, expand, detach, play, and Escape close
  for (const act of ["minimize", "minimize", "expand", "expand", "detach", "play", "next", "clear"]) {
    const btn = overlay.querySelector(`[data-pfiv-action="${act}"]`);
    overlay.dispatch("click", { target: btn });
  }
  assert.equal(detachedDoc._now.textContent, "Now");
  assert.ok(commands.some(([c]) => c === "queue:play") && commands.some(([c]) => c === "queue:clear"));
  // Subscription update with empty queue
  subscriber({ queue: { mode: "shuffle", cursor: 0, currentId: "", items: [] } });
  docKeyCb({ key: "Escape" });
  assert.equal(overlay.hidden, true);
});
