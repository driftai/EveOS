import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import vm from 'node:vm';
import { registerHooks } from 'node:module';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

function runVm(rel, globals = {}) {
  const abs = path.join(ROOT, rel);
  const ctx = vm.createContext({
    console, URL, URLSearchParams, Date, Math, Set, Map, Promise, Error, Object, Array, Number, String, RegExp, JSON,
    AbortController, ...globals
  });
  ctx.globalThis = ctx;
  if (!ctx.window) ctx.window = ctx;
  vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
  return ctx;
}

function makeNode(tag = 'div', id = '') {
  const attrs = new Map();
  const listeners = new Map();
  const classes = new Set();
  const node = {
    tagName: tag.toUpperCase(),
    id,
    className: '',
    textContent: '',
    innerText: '',
    innerHTML: '',
    value: '',
    hidden: false,
    disabled: false,
    scrollLeft: 0,
    scrollWidth: 400,
    clientWidth: 160,
    scrollTop: 0,
    dataset: {},
    style: {},
    children: [],
    parentNode: null,
    classList: {
      add: (...c) => c.forEach((x) => classes.add(x)),
      remove: (...c) => c.forEach((x) => classes.delete(x)),
      toggle: (c, f) => { const on = f === undefined ? !classes.has(c) : !!f; on ? classes.add(c) : classes.delete(c); return on; },
      contains: (c) => classes.has(c),
    },
    setAttribute(k, v) { attrs.set(k, String(v)); },
    getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
    append(...xs) { xs.forEach((x) => { if (x && typeof x === 'object') { x.parentNode = node; node.children.push(x); } }); },
    appendChild(x) { this.append(x); return x; },
    scrollBy({ left = 0 }) { this.scrollLeft += left; },
    addEventListener(t, fn) { if (!listeners.has(t)) listeners.set(t, []); listeners.get(t).push(fn); },
    dispatch(t, ev = {}) { for (const fn of listeners.get(t) || []) fn({ target: node, preventDefault() {}, stopPropagation() {}, stopImmediatePropagation() {}, ...ev }); },
    contains(t) { return t === node || this.children.some((c) => c.contains?.(t)); },
    closest(sel) {
      let cur = node;
      while (cur) {
        if (sel.startsWith('.') && (cur.classList.contains(sel.slice(1)) || cur.className.split(/\s+/).includes(sel.slice(1)))) return cur;
        cur = cur.parentNode;
      }
      return null;
    },
    getBoundingClientRect() { return this._rect || { left: 0, top: 0, right: 100, bottom: 50, width: 100, height: 50 }; },
    querySelectorAll(sel) {
      const out = [];
      const walk = (n) => {
        for (const c of n.children || []) {
          if (sel.startsWith('.') && (c.classList.contains(sel.slice(1)) || c.className.split(/\s+/).includes(sel.slice(1)))) out.push(c);
          walk(c);
        }
      };
      walk(node);
      return out;
    }
  };
  return node;
}

test('WatchFusion native-room.js: shell lifecycle, fullscreen, routing & invalid room guard', async () => {
  const shell = makeNode('div', 'shell');
  const frame = makeNode('iframe', 'roomFrame');
  const status = makeNode('div', 'status');
  const exitBtn = makeNode('button', 'fallbackExit');
  const docListeners = new Map();
  let fsEl = null;
  let refreshed = 0;
  const childWin = {
    location: { origin: 'http://127.0.0.1:8769', pathname: '/watch/ROOM42', search: '?wf-runtime=1' },
    WatchFusionRoomBuild: 'wf-rc123456',
    watchFusionYoutubeLayout: { refresh: () => { refreshed += 1; } }
  };
  frame.contentWindow = childWin;
  shell.requestFullscreen = async () => { fsEl = shell; docListeners.get('fullscreenchange')?.(); };
  const doc = {
    get fullscreenElement() { return fsEl; },
    fullscreenEnabled: true,
    exitFullscreen: async () => { fsEl = null; docListeners.get('fullscreenchange')?.(); },
    getElementById: (id) => ({ shell, roomFrame: frame, status, fallbackExit: exitBtn }[id] || null),
    addEventListener: (t, fn) => docListeners.set(t, fn)
  };
  const replaced = [];
  const win = {
    location: { href: 'http://127.0.0.1:8769/native-room.html?room=room42', origin: 'http://127.0.0.1:8769' },
    history: { state: {}, replaceState: (_s, _t, u) => replaced.push(u) }
  };
  win.top = win;
  runVm('tools/WatchFusion/public/native-room.js', { window: win, document: doc, location: win.location, history: win.history });
  const api = win.WatchFusionNativeRoomShell;
  assert.equal(api.version, 1);
  assert.equal(api.state({}), null);
  assert.equal(api.request(childWin), true);
  await new Promise((r) => setImmediate(r));
  assert.equal(api.state(childWin).native, true);
  api.layout(childWin, true);
  assert.equal(api.evidence().layoutReady, true);
  frame.dispatch('load');
  assert.equal(api.evidence().childLoads, 1);
  assert.ok(refreshed >= 1);
  assert.equal(api.route(childWin, 'NEXT99'), true);
  assert.equal(api.exit(childWin), true);
  await new Promise((r) => setImmediate(r));
  assert.equal(api.state(childWin).native, false);

  // Invalid room token rejects cleanly
  const badStatus = makeNode('div', 'status');
  const winBad = { location: { href: 'http://127.0.0.1:8769/native-room.html?room=!!', origin: 'http://127.0.0.1:8769' } };
  winBad.top = winBad;
  runVm('tools/WatchFusion/public/native-room.js', {
    window: winBad, location: winBad.location,
    document: { getElementById: (id) => id === 'status' ? badStatus : makeNode('div', id), addEventListener() {} }
  });
  assert.match(badStatus.textContent, /Invalid WatchFusion room/);
});

test('WatchFusion nuvio-routes.js: full HTTP route matrix via registerHooks', async () => {
  const tmpDist = fs.mkdtempSync(path.join(os.tmpdir(), 'w33-nuvio-'));
  fs.writeFileSync(path.join(tmpDist, 'index.html'), '<html>ok</html>', 'utf8');
  fs.writeFileSync(path.join(tmpDist, 'youtube-proxy.html'), '<html>yt</html>', 'utf8');
  let built = true;
  const hooks = registerHooks({
    resolve(specifier, ctx, next) {
      if (ctx.parentURL?.endsWith('/nuvio-routes.js')) {
        if (specifier === './config.js') return { url: 'w33-nuvio:config', shortCircuit: true };
        if (specifier === './nuvio-config.js') return { url: 'w33-nuvio:nuvio-config', shortCircuit: true };
        if (specifier === './nuvio-proxy.js') return { url: 'w33-nuvio:proxy', shortCircuit: true };
        if (specifier === './nuvio-plugin-proxy.js') return { url: 'w33-nuvio:plugin', shortCircuit: true };
      }
      return next(specifier, ctx);
    },
    load(url, ctx, next) {
      if (url === 'w33-nuvio:config') return { format: 'module', shortCircuit: true, source: `export const NUVIO_DIST = ${JSON.stringify(tmpDist)};` };
      if (url === 'w33-nuvio:nuvio-config') return {
        format: 'module', shortCircuit: true,
        source: `export const isNuvioBuilt = () => globalThis.__w33NuvioBuilt;
export const generateNuvioEnvScript = async () => 'window.NUVIO_ENV={};';
export const hardenNuvioYoutubeProxyHtml = (h) => h + '<!--hard-->';
export const mergedNuvioConfig = async () => ({ merged: { NUVIO_SUPABASE_URL: 'https://s.test', NUVIO_SUPABASE_ANON_KEY: 'k', TV_LOGIN_WEB_BASE_URL: 'https://tv.test' }, keySource: 'env' });`
      };
      if (url === 'w33-nuvio:proxy') return { format: 'module', shortCircuit: true, source: `export const handleNuvioAddonProxy = (_r, res, t) => { res.writeHead(200); res.end(t); return true; };` };
      if (url === 'w33-nuvio:plugin') return { format: 'module', shortCircuit: true, source: `export const handleNuvioPluginFetch = (_r, res) => { res.writeHead(200); res.end('ok'); return true; };` };
      return next(url, ctx);
    }
  });
  globalThis.__w33NuvioBuilt = true;
  try {
    const mod = await import('../tools/WatchFusion/src/server/nuvio-routes.js');
    const mkRes = () => {
      const r = { status: 0, headers: {}, chunks: [], writeHead(c, h = {}) { this.status = c; this.headers = h; }, end(b) { if (b) this.chunks.push(Buffer.from(b)); }, emit() {}, on() {}, once() {}, write(b) { this.chunks.push(Buffer.from(b)); } };
      return r;
    };
    const localReq = (method = 'GET') => ({ method, headers: { host: '127.0.0.1:8769' }, socket: { remoteAddress: '127.0.0.1' } });
    const remoteReq = (method = 'GET') => ({ method, headers: { host: '10.0.0.5:8769' }, socket: { remoteAddress: '10.0.0.5' } });
    const call = async (req, p) => { const res = mkRes(); const handled = await mod.handleNuvioRoute(req, res, p.split('?')[0], new URL('http://127.0.0.1' + p)); return { handled, res }; };

    assert.equal(mod.isContainedPath(tmpDist, path.join(tmpDist, 'index.html')), true);
    assert.equal(mod.isContainedPath(tmpDist, path.resolve(tmpDist, '..', 'escape.txt')), false);
    assert.equal((await call(localReq(), '/__nuvio__/entry')).res.status, 200);
    globalThis.__w33NuvioBuilt = false;
    assert.equal((await call(localReq(), '/__nuvio__/entry')).res.status, 200);
    assert.equal((await call(localReq(), '/nuvio')).res.status, 404);
    globalThis.__w33NuvioBuilt = true;
    assert.equal((await call(localReq(), '/nuvio')).res.status, 302);
    assert.equal((await call(localReq('POST'), '/nuvio')).res.status, 405);
    assert.equal((await call(localReq(), '/__nuvio__/env.js')).res.status, 200);
    assert.equal((await call(localReq(), '/__nuvio__/diagnostics')).res.status, 200);
    assert.equal((await call(remoteReq(), '/__nuvio__/diagnostics')).res.status, 403);
    assert.equal((await call(localReq('HEAD'), '/__nuvio__/youtube-proxy.html')).res.status, 200);
    assert.equal((await call(localReq('POST'), '/__nuvio__/youtube-proxy.html')).res.status, 405);
    assert.equal((await call(localReq('OPTIONS'), '/__nuvio__/plugin-fetch')).res.status, 204);
    assert.equal((await call(localReq('POST'), '/__nuvio__/plugin-fetch')).res.status, 200);
    assert.equal((await call(remoteReq('POST'), '/__nuvio__/plugin-fetch')).res.status, 403);
    assert.equal((await call(localReq('OPTIONS'), '/__nuvio__/addon-proxy')).res.status, 204);
    assert.equal((await call(localReq(), '/__nuvio__/addon-proxy')).res.status, 400);
    assert.equal((await call(localReq(), '/__nuvio__/addon-proxy?url=https://a.test')).res.status, 200);
    assert.equal((await call(localReq('HEAD'), '/nuvio/dist/index.html')).res.status, 200);
    assert.equal((await call(localReq(), '/nuvio/dist/%E0%A4%A')).res.status, 400);
    assert.equal((await call(localReq(), '/nuvio/dist/../secret')).res.status, 403);
    assert.equal((await call(localReq(), '/nuvio/dist/missing.js')).res.status, 404);
    assert.equal((await call(localReq(), '/other')).handled, false);
  } finally {
    hooks.deregister();
    delete globalThis.__w33NuvioBuilt;
    fs.rmSync(tmpDist, { recursive: true, force: true });
  }
});

test('WatchFusion nuvio-external-mouse-bridge, World-Portal view, server monitor & emoji-picker', async () => {
  // 1. nuvio-external-mouse-bridge.js
  const docEv = new Map();
  const root = makeNode('div', 'playerUiRoot');
  const btn = makeNode('button', 'playBtn'); btn.className = 'focusable player-control-btn';
  btn._rect = { left: 10, top: 10, right: 60, bottom: 40, width: 50, height: 30 };
  root.append(btn);
  const pauseOverlay = makeNode('div', 'playerPauseOverlay');
  pauseOverlay._rect = { left: 0, top: 0, right: 200, bottom: 100, width: 200, height: 100 };
  const head = makeNode('head');
  const calls = { wake: 0, move: 0, click: 0, resume: 0 };
  const mDoc = {
    head, documentElement: makeNode('html'),
    createElement: (t) => makeNode(t),
    getElementById: (id) => ({ playerUiRoot: root, playerPauseOverlay: pauseOverlay }[id] || null),
    querySelector: () => null,
    contains: (n) => n === root || n === btn || n === pauseOverlay,
    addEventListener: (t, fn) => docEv.set(t, fn)
  };
  const mWin = {
    PointerEvent: function () {},
    __NUVIO_BROWSER_POINTER__: true,
    __WATCHFUSION_NUVIO_POINTER_API__: {
      version: 6,
      wake: () => { calls.wake += 1; },
      move: () => { calls.move += 1; },
      click: () => { calls.click += 1; },
      resumePauseOverlay: () => { calls.resume += 1; return true; }
    },
    getComputedStyle: () => ({ display: 'block', visibility: 'visible', opacity: '1' })
  };
  runVm('tools/WatchFusion/public/client/nuvio-external-mouse-bridge.js', { window: mWin, document: mDoc });
  docEv.get('pointermove')({ target: root, clientX: 25, clientY: 20, isTrusted: true });
  docEv.get('click')({ target: pauseOverlay, clientX: 25, clientY: 20, isTrusted: true, preventDefault() {}, stopPropagation() {}, stopImmediatePropagation() {} });
  pauseOverlay.classList.add('hidden');
  docEv.get('click')({ target: root, clientX: 25, clientY: 20, isTrusted: true });
  docEv.get('click')({ target: root, clientX: 25, clientY: 20, isTrusted: false });
  const st = mWin.watchFusionExternalNuvioMouse.status();
  assert.equal(st.forwardedMoves, 1);
  assert.equal(st.retargetedMoves, 1);
  assert.equal(st.pauseOverlayClicks, 1);
  assert.equal(st.forwardedClicks, 1);

  // 2. world-portal-view.js
  const wpNodes = new Map();
  for (const id of ['world-portal-view', 'world-portal-frame', 'world-portal-status', 'world-portal-server-btn',
    'world-portal-btn', 'world-portal-back-btn', 'world-portal-refresh-btn', 'world-portal-context-btn',
    'world-portal-detach-btn', 'world-portal-offline-start-btn', 'entry-name', 'entry-path', 'entry-kind', 'entry-status', 'entry-notes']) {
    wpNodes.set(id, makeNode('div', id));
  }
  const posted = [];
  wpNodes.get('world-portal-frame').contentWindow = { postMessage: (m) => posted.push(m) };
  wpNodes.get('entry-name').value = 'Map 1';
  const wpBody = makeNode('body');
  const wpWinListeners = new Map();
  let fetchStep = 0;
  const popupWin = {
    closed: false, focused: false,
    location: { url: '', replace(u) { this.url = u; } },
    focus() { this.focused = true; },
    document: { body: makeNode('body'), createElement: (t) => makeNode(t) }
  };
  let openShouldBlock = true;
  runVm('tools/World-Book/app/assets/js/world-portal-view.js', {
    document: { body: wpBody, getElementById: (id) => wpNodes.get(id) || null },
    location: { search: '?view=world-portal' },
    setInterval: () => 1, clearInterval: () => {},
    setTimeout: (fn) => { fn(); return 1; }, clearTimeout: () => {},
    open: () => openShouldBlock ? null : popupWin,
    addEventListener: (t, fn) => wpWinListeners.set(t, fn),
    fetch: async (url) => {
      fetchStep += 1;
      if (url === '/api/world-portal/status' && fetchStep === 1) return { ok: false, status: 404, json: async () => ({}) };
      if (url.endsWith('/api/world-book/status')) return { ok: true, status: 200, json: async () => ({ controllerAvailable: true, running: true }) };
      if (url.endsWith('/api/world-book/stop') || url.endsWith('/api/world-book/start')) return { ok: true, status: 200, json: async () => ({ ok: true }) };
      if (url === '/api/world-portal/status') return { ok: true, status: 200, json: async () => ({ service: 'world-portal-controller', running: true, url: 'http://127.0.0.1:8771' }) };
      if (url === '/api/world-portal/stop') return { ok: true, status: 200, json: async () => ({ running: false }) };
      if (url === '/api/world-portal/start') return { ok: true, status: 200, json: async () => ({ running: true, url: 'http://127.0.0.1:8771' }) };
      return { ok: false, status: 500, json: async () => ({}) };
    }
  });
  await new Promise((r) => setTimeout(r, 15));
  assert.match(wpNodes.get('world-portal-frame').getAttribute('src'), /embedded=world-book/);
  wpWinListeners.get('message')({ data: { type: 'world-portal:ready' } });
  assert.equal(posted.length, 1);
  wpNodes.get('world-portal-detach-btn').dispatch('click');
  assert.match(wpNodes.get('world-portal-status').textContent, /Window blocked/);
  openShouldBlock = false;
  wpNodes.get('world-portal-detach-btn').dispatch('click');
  await new Promise((r) => setImmediate(r));
  assert.equal(popupWin.location.url, 'http://127.0.0.1:8771');
  wpNodes.get('world-portal-server-btn').dispatch('click');
  await new Promise((r) => setImmediate(r));
  wpNodes.get('world-portal-back-btn').dispatch('click');
  assert.equal(wpNodes.get('world-portal-view').hidden, true);

  // 3. monitor_status_check.js & monitor_commands.js
  const monWin = {
    location: { protocol: 'http:', hostname: '127.0.0.1', origin: 'http://127.0.0.1:8765' },
    MonitorState: {
      CONTROL_URL: 'http://127.0.0.1:9082', STATUS_URL: 'http://127.0.0.1:9080/status', WS_URL: 'ws://127.0.0.1:9080',
      EVEOS_URL: 'http://127.0.0.1:8765', REQUEST_TIMEOUT: 500, CHECK_INTERVAL: 1000, isCheckingStatus: false, lastCheckTime: 0,
      serverStates: { control: { running: false }, gemini: { running: false }, web: { running: false } }
    },
    MonitorUI: { rendered: [], msgs: [], renderSnapshot(s) { this.rendered.push(s); }, setBusy() {}, displayMessage(m) { this.msgs.push(m); } },
    setTimeout: (fn) => { fn(); return 1; }, clearTimeout: () => {},
    open: () => {}
  };
  const monCtx = runVm('server/server_monitor_files/js/monitor_commands.js', {
    window: monWin,
    fetch: async () => ({ ok: true, status: 200, json: async () => ({ ok: true }) })
  });
  vm.runInContext(fs.readFileSync(path.join(ROOT, 'server/server_monitor_files/js/monitor_checker_modules/monitor_status_check.js'), 'utf8'),
    Object.assign(monCtx, { WebSocket: class { constructor() { queueMicrotask(() => this.onopen?.()); } close() {} } }),
    { filename: path.join(ROOT, 'server/server_monitor_files/js/monitor_checker_modules/monitor_status_check.js') });
  const snap = await monWin.checkServerStatus();
  assert.equal(snap.control, true);
  assert.equal(snap.gemini, true);
  await monWin.MonitorCommands.toggleGemini({});
  await monWin.MonitorCommands.restartGemini({});
  monWin.MonitorCommands.openEveOS();
  assert.ok(monWin.MonitorUI.msgs.length >= 2);

  // 4. js/modules/modals/emoji-picker.js
  const tabsEl = makeNode('div', 'emoji-tabs');
  const gridEl = makeNode('div', 'emoji-grid');
  const contEl = makeNode('div', 'emoji-picker-container');
  const targetInput = makeNode('input', 'iconInput');
  const leftArrow = makeNode('button'); const rightArrow = makeNode('button');
  const epCtx = runVm('js/modules/modals/emoji-picker.js', {
    document: {
      createElement: (t) => makeNode(t),
      getElementById: (id) => ({ 'emoji-tabs': tabsEl, 'emoji-grid': gridEl, 'emoji-picker-container': contEl, iconInput: targetInput }[id] || null),
      querySelector: (s) => s === '.emoji-tabs-arrow-left' ? leftArrow : s === '.emoji-tabs-arrow-right' ? rightArrow : null
    },
    addEventListener: () => {},
    requestAnimationFrame: (fn) => fn()
  });
  epCtx.openEmojiPicker('iconInput');
  assert.equal(contEl.style.display, 'flex');
  tabsEl.dispatch('wheel', { deltaY: 40, deltaX: 0 });
  epCtx.scrollEmojiTabs(1);
  tabsEl.children[1].onclick();
  gridEl.children[0].onclick();
  assert.ok(targetInput.value.length > 0);
  assert.equal(contEl.style.display, 'none');
});
