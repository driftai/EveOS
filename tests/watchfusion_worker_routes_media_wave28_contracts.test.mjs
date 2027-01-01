import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { Readable } from "node:stream";
import { pathToFileURL } from "node:url";

const REPO = path.resolve(import.meta.dirname, "..");
const WORKER_JS = path.join(REPO, "tools/WatchFusion/browser-extension/worker.js");
const LIVE_PEER_JS = path.join(REPO, "tools/WatchFusion/browser-extension/live-peer.js");
const SETUP_ROUTES_URL = pathToFileURL(path.join(REPO, "tools/WatchFusion/src/server/setup-routes.js")).href;
const MEDIA_RESOLVER_URL = pathToFileURL(path.join(REPO, "tools/WatchFusion/src/server/media-resolver.js")).href;

test("WatchFusion worker.js links tab, mutes, samples, handles clock/receipts/controls, silences, and stops cleanly", async () => {
  const sessionStore = new Map();
  let messageListener = null, removedListener = null, updatedListener = null;
  let mutedState = false;
  const sentFrames = [];
  const sentPeer = [];
  let peerCtorOpts = null;

  const chrome = {
    runtime: {
      id: "ext-wf-1",
      getManifest: () => ({ version: "1.0.0" }),
      getURL: (p) => `chrome-extension://ext-wf-1/${p}`,
      onMessage: { addListener: (fn) => { messageListener = fn; } },
    },
    storage: {
      session: {
        get: async (keys) => {
          const list = Array.isArray(keys) ? keys : [keys];
          const out = {};
          for (const k of list) if (sessionStore.has(k)) out[k] = sessionStore.get(k);
          return out;
        },
        set: async (obj) => { for (const [k, v] of Object.entries(obj)) sessionStore.set(k, v); },
        remove: async (keys) => { for (const k of (Array.isArray(keys) ? keys : [keys])) sessionStore.delete(k); },
      },
    },
    tabs: {
      query: async () => [{ id: 42, url: "https://www.youtube.com/watch?v=dQw4w9WgXcQ", mutedInfo: { muted: mutedState } }],
      get: async (id) => ({ id, url: "https://www.youtube.com/watch?v=dQw4w9WgXcQ", mutedInfo: { muted: mutedState } }),
      update: async (_id, patch) => { if (typeof patch.muted === "boolean") mutedState = patch.muted; return { mutedInfo: { muted: mutedState } }; },
      sendMessage: async (_id, msg, opts) => {
        sentFrames.push({ msg, opts });
        if (msg.type === "source-player-silence") return { silencedMedia: 1 };
        if (msg.type === "source-control") return { outcome: "accepted", target: "next-v", index: 2 };
        return { ok: true };
      },
      onRemoved: { addListener: (fn) => { removedListener = fn; } },
      onUpdated: { addListener: (fn) => { updatedListener = fn; } },
    },
    scripting: {
      executeScript: async () => [{ frameId: 0 }],
    },
  };

  class FakeLivePeer {
    constructor(opts) {
      peerCtorOpts = opts;
      this.closed = false;
      this.socket = { readyState: 1, bufferedAmount: 0, close() { this.readyState = 3; } };
      queueMicrotask(() => opts.onReady?.());
    }
    send(payload) { sentPeer.push(payload); return true; }
    stop() { this.closed = true; }
  }

  let intervalCb = null;
  const ctx = vm.createContext({
    chrome,
    crypto: globalThis.crypto,
    URL,
    Date,
    importScripts(file) {
      if (file === "live-peer.js") ctx.WatchFusionLivePeer = FakeLivePeer;
    },
    setInterval: (fn) => { intervalCb = fn; return 1; },
    clearInterval() {},
    setTimeout: (fn) => { fn(); return 1; },
    console: { warn() {}, log() {}, error() {} },
  });
  ctx.globalThis = ctx;
  vm.runInContext(fs.readFileSync(WORKER_JS, "utf8"), ctx, { filename: WORKER_JS });

  const pairUrl = "http://127.0.0.1:8788/#live=12345678-1234-1234-1234-1234567890ab." + "a".repeat(48);
  assert.throws(() => ctx.WatchFusionMediaLink.pairing("ftp://bad"), /HTTP/);
  assert.throws(() => ctx.WatchFusionMediaLink.pairing("http://127.0.0.1/#bad"), /pairing link/);

  const sendMsg = (msg, sender = { id: "ext-wf-1" }) => new Promise((resolve) => messageListener({ to: "worker", ...msg }, sender, resolve));
  const preview = await sendMsg({ type: "preview-pairing", pairing: pairUrl });
  assert.equal(preview.ok, true);

  const started = await sendMsg({ type: "start-pairing", pairing: pairUrl, tabId: 42 });
  assert.equal(started.ok, true);
  assert.equal(mutedState, true);
  await new Promise((r) => setImmediate(r));

  // Clock calibration (3 samples) + valid sample + delivery receipt + control forwarding
  const now = Date.now();
  for (let i = 0; i < 3; i += 1) {
    peerCtorOpts.onClock({ sentAt: now - 10, receivedAt: now - 5, serverTime: now - 4 }, now);
  }
  const gen = sentFrames.find((f) => f.msg.type === "probe-start").msg.generation;
  const sampleResp = await sendMsg({
    type: "sample",
    generation: gen,
    topFrame: true,
    hasMedia: true,
    score: 100,
    metadata: { sampledAt: Date.now(), pageUrl: "https://www.youtube.com/watch?v=dQw4w9WgXcQ", title: "Demo" },
  }, { id: "ext-wf-1", frameId: 0, tab: { id: 42, url: "https://www.youtube.com/watch?v=dQw4w9WgXcQ", mutedInfo: { muted: true } } });
  assert.equal(sampleResp.ok, true);
  assert.ok(sentPeer.some((p) => p.type === "metadata"));

  // Receipt handling + control navigation forwarding
  peerCtorOpts.onStatus("wf-source-receipt|1|accepted");
  await peerCtorOpts.onControl("next", 1);
  assert.ok(sentPeer.some((p) => p.type === "navigation-result" && p.outcome === "accepted"));

  // Refresh probes skipped when top probe is healthy
  const ref = await sendMsg({ type: "refresh-probes" }, { id: "ext-wf-1", tab: { id: 42, url: "https://www.youtube.com/watch?v=dQw4w9WgXcQ" } });
  assert.equal(ref.skipped, true);

  // Silence + status + tab update + stop
  const sil = await sendMsg({ type: "source-player-silence", tabId: 42, enabled: true });
  assert.equal(sil.silencedMedia, 1);
  const st = await sendMsg({ type: "status", verifyMute: true });
  assert.equal(st.linked, true);
  await updatedListener(42, { mutedInfo: { muted: false } });
  if (intervalCb) intervalCb();
  const stopped = await sendMsg({ type: "stop" });
  assert.equal(stopped.ok, true);
  await removedListener(42);
});

test("WatchFusion setup-routes and media-resolver validate local access, setup status, and URL classification", async () => {
  const { handleSetupRoute } = await import(SETUP_ROUTES_URL);
  const { classifyMediaUrl, normalizeCapturedMedia } = await import(MEDIA_RESOLVER_URL);

  // Media resolver URL classification & normalization
  assert.equal(classifyMediaUrl("not-a-url"), null);
  assert.equal(classifyMediaUrl("ftp://example.com/v.mp4"), null);
  assert.equal(classifyMediaUrl("https://user:pass@example.com/v.mp4"), null);
  assert.equal(classifyMediaUrl("https://cdn.example.com/master.m3u8").kind, "hls");
  assert.equal(classifyMediaUrl("https://cdn.example.com/clip.mp4").kind, "file");
  assert.equal(classifyMediaUrl("https://example.com/watch/1").kind, "page");
  assert.equal(normalizeCapturedMedia("https://example.com/watch/1"), null);
  const cap = normalizeCapturedMedia("https://s1.example.com/stream/1080p/master.m3u8", {
    label: "English Dub 1080p",
    server: "be",
    title: "Ep 1",
    referer: "https://example.com/",
  });
  assert.equal(cap.type, "hls");
  assert.equal(cap.server, "bee");
  assert.equal(cap.audio, "dub");
  assert.equal(cap.quality, "1080p");

  // Setup routes: non-setup ignored, remote blocked 403, local GET status 200, invalid POST install 400, unknown 404
  const makeReq = (method, url, remoteAddress = "127.0.0.1", bodyObj = null) => {
    const req = Readable.from(bodyObj !== null ? [Buffer.from(JSON.stringify(bodyObj))] : []);
    req.method = method;
    req.url = url;
    req.headers = { host: "127.0.0.1:8788" };
    req.socket = { remoteAddress };
    return req;
  };
  const makeRes = () => ({
    statusCode: 0, headers: {}, body: "", headersSent: false,
    writeHead(c, h) { this.statusCode = c; this.headers = h || {}; this.headersSent = true; },
    end(b = "") { this.body = String(b); },
  });

  assert.equal(await handleSetupRoute(makeReq("GET", "/api/other"), makeRes(), ["api", "other"]), false);

  const resRemote = makeRes();
  await handleSetupRoute(makeReq("GET", "/api/setup/status", "192.168.1.50"), resRemote, ["api", "setup", "status"]);
  assert.equal(resRemote.statusCode, 403);

  const resStatus = makeRes();
  await handleSetupRoute(makeReq("GET", "/api/setup/status"), resStatus, ["api", "setup", "status"]);
  assert.equal(resStatus.statusCode, 200);
  assert.equal(JSON.parse(resStatus.body).service, "watchfusion-setup");

  const resBadInstall = makeRes();
  await handleSetupRoute(makeReq("POST", "/api/setup/install", "127.0.0.1", { component: "bogus" }), resBadInstall, ["api", "setup", "install"]);
  assert.equal(resBadInstall.statusCode, 400);

  const res404 = makeRes();
  await handleSetupRoute(makeReq("GET", "/api/setup/missing"), res404, ["api", "setup", "missing"]);
  assert.equal(res404.statusCode, 404);
});
