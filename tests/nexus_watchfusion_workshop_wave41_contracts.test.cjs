'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { WebSocketServer } = require('ws');

const ROOT = path.resolve(__dirname, '..');

function runFileInVm(relPath, sandbox) {
  const full = path.join(ROOT, relPath);
  const code = fs.readFileSync(full, 'utf8');
  sandbox.globalThis = sandbox;
  sandbox.window = sandbox;
  sandbox.self = sandbox;
  sandbox.console = { log() {}, warn() {}, error() {}, group() {}, groupEnd() {} };
  vm.createContext(sandbox);
  vm.runInContext(code, sandbox, { filename: full });
  return sandbox;
}

function makeEl(tag = 'DIV', opts = {}) {
  const attrs = { ...(opts.attrs || {}) };
  const listeners = {};
  const classes = new Set((opts.className || '').split(/\s+/).filter(Boolean));
  const el = {
    nodeType: 1, tagName: tag.toUpperCase(), id: opts.id || '', value: opts.value || '',
    type: opts.type || '', hidden: false, disabled: false, textContent: opts.textContent || '',
    innerText: opts.innerText ?? opts.textContent ?? '', innerHTML: '', src: '',
    style: {}, dataset: { ...(opts.dataset || {}) }, children: [], childNodes: [], parentElement: null, parentNode: null,
    get className() { return [...classes].join(' '); },
    set className(v) { classes.clear(); String(v || '').split(/\s+/).filter(Boolean).forEach((c) => classes.add(c)); },
    classList: {
      add: (c) => classes.add(c),
      remove: (c) => classes.delete(c),
      contains: (c) => classes.has(c),
      toggle: (c, f) => (f === undefined ? (classes.has(c) ? classes.delete(c) : classes.add(c)) : (f ? classes.add(c) : classes.delete(c))),
    },
    getAttribute: (k) => (k === 'class' ? el.className : (k in attrs ? attrs[k] : null)),
    setAttribute: (k, v) => { attrs[k] = String(v); },
    removeAttribute: (k) => { delete attrs[k]; },
    addEventListener: (e, fn) => { (listeners[e] ||= []).push(fn); },
    dispatchEvent: (e) => { (listeners[e.type] || []).forEach((fn) => fn(e)); return true; },
    click: () => { el.onclick?.({ stopPropagation() {}, preventDefault() {}, target: el }); (listeners.click || []).forEach((fn) => fn({ target: el, preventDefault() {}, stopPropagation() {} })); },
    focus: () => { el._focused = true; },
    append: (...items) => { items.forEach((c) => { if (c && typeof c === 'object') { c.parentElement = el; c.parentNode = el; el.children.push(c); el.childNodes.push(c); } }); },
    appendChild: (c) => { el.append(c); return c; },
    replaceChildren: (...items) => { el.children = []; el.childNodes = []; el.append(...items); },
    remove: () => { el._removed = true; },
    getBoundingClientRect: () => ({ x: 0, y: 0, width: 100, height: 40, right: 100, bottom: 40 }),
    querySelectorAll: (sel) => {
      const out = [];
      const walk = (n) => {
        for (const c of n.children || []) {
          if (c.matches?.(sel)) out.push(c);
          walk(c);
        }
      };
      walk(el);
      return out;
    },
    querySelector: (sel) => el.querySelectorAll(sel)[0] || null,
    matches: (sel) => String(sel).split(',').some((s) => {
      const t = s.trim();
      if (t.startsWith('.')) return classes.has(t.slice(1));
      if (t.startsWith('#')) return el.id === t.slice(1);
      if (t.startsWith('[data-window=')) return attrs['data-window'] === t.match(/"([^"]+)"/)?.[1];
      if (t.startsWith('[')) { const m = t.match(/^\[([^=\]]+)(?:="([^"]*)")?\]$/); return m ? (m[2] === undefined ? m[1] in attrs : attrs[m[1]] === m[2]) : false; }
      return t.toUpperCase() === el.tagName;
    }),
    closest: (sel) => { let cur = el; while (cur) { if (cur.matches?.(sel)) return cur; cur = cur.parentElement; } return null; },
    contains: (other) => { let cur = other; while (cur) { if (cur === el) return true; cur = cur.parentElement; } return false; },
    cloneNode: () => {
      const copy = makeEl(el.tagName, { id: el.id, className: el.className, textContent: el.textContent, attrs });
      copy.childNodes = el.childNodes.map((c) => (c.nodeType === 3 ? { nodeType: 3, nodeValue: c.nodeValue } : c.cloneNode(true)));
      copy.children = copy.childNodes.filter((c) => c.nodeType === 1);
      copy.children.forEach((c) => { c.parentElement = copy; c.parentNode = copy; });
      return copy;
    },
    compareDocumentPosition: () => 4,
  };
  return el;
}

test('Nexus app-origin-live-probe enforces target, validates exact/--contains, and sends busy recovery', async () => {
  const wss = new WebSocketServer({ host: '127.0.0.1', port: 0 });
  const storage = require('../tools/Nexus-Browser/scripts/terminal-relay-storage');
  const origSel = storage.readTargetSelection, origArgv = process.argv.slice(), origPort = process.env.NEXUS_BROWSER_PORT;
  const probePath = require.resolve('../tools/Nexus-Browser/scripts/app-origin-live-probe');
  let mode = 'exact';
  wss.on('connection', (ws) => {
    ws.on('message', (raw) => {
      const msg = JSON.parse(String(raw));
      if (msg.type === 'select_app_target') ws.send(JSON.stringify({ type: 'app_target_selected', targetId: msg.targetId }));
      if (msg.type === 'send_prompt') {
        ws.send(JSON.stringify({ type: 'prompt_accepted', requestId: msg.requestId }));
        ws.send(JSON.stringify({ type: 'response_partial', requestId: msg.requestId, text: 'par' }));
        if (mode === 'error') ws.send(JSON.stringify({ type: 'error', requestId: msg.requestId, code: 'BUSY_FAIL', message: 'down' }));
        else if (mode === 'contains') ws.send(JSON.stringify({ type: 'response_final', requestId: msg.requestId, text: 'ALPHA and BETA' }));
        else if (mode === 'exact') ws.send(JSON.stringify({ type: 'response_final', requestId: msg.requestId, text: 'MARK_OK' }));
      }
      if (msg.type === 'recover_app_target_busy') {
        ws.send(JSON.stringify({ type: 'app_target_busy_recovery', requestId: msg.requestId, recovered: true, reason: 'nudged' }));
        ws.send(JSON.stringify({ type: 'response_final', requestId: msg.requestId, text: 'RECOVERED_OK' }));
      }
    });
  });
  try {
    await new Promise((r) => wss.once('listening', r));
    process.env.NEXUS_BROWSER_PORT = String(wss.address().port);
    delete require.cache[probePath];
    const probe = require(probePath);
    storage.readTargetSelection = () => ({ target: { id: 'x', providerId: 'other' } });
    await assert.rejects(() => probe.run(), (e) => e.code === 'APP_ORIGIN_LIVE_TARGET_REQUIRED');
    storage.readTargetSelection = () => ({ target: { id: 'cgpt-1', providerId: 'chatgpt-desktop' } });
    process.argv = ['node', 'probe', '--expect', 'MARK_OK', '--recover-after-ms', '0'];
    assert.equal(probe.option('--expect', 'x'), 'MARK_OK');
    const r1 = await probe.run(); assert.equal(r1.ok, true); assert.deepEqual(r1.partialLengths, [3]);
    mode = 'contains'; process.argv = ['node', 'probe', '--contains', 'ALPHA|BETA', '--recover-after-ms', '0'];
    assert.equal((await probe.run()).ok, true);
    mode = 'recover'; process.argv = ['node', 'probe', '--expect', 'RECOVERED_OK', '--recover-after-ms', '20'];
    const r3 = await probe.run(); assert.equal(r3.ok, true); assert.equal(r3.recoverySent, true); assert.equal(r3.recovery.recovered, true);
    mode = 'error'; process.argv = ['node', 'probe', '--expect', 'NEVER', '--recover-after-ms', '0'];
    await assert.rejects(() => probe.run(), (e) => e.code === 'BUSY_FAIL');
  } finally {
    storage.readTargetSelection = origSel; process.argv = origArgv;
    if (origPort === undefined) delete process.env.NEXUS_BROWSER_PORT; else process.env.NEXUS_BROWSER_PORT = origPort;
    delete require.cache[probePath];
    for (const client of wss.clients) client.terminate();
    await new Promise((r) => wss.close(r));
  }
});

test('Nexus hark-answer filters timestamps/user nodes, strips toolbars, and preserves list structure', () => {
  const hark = require('../tools/Nexus-Browser/extension/content/hark-answer');
  assert.equal(hark.normalized('a\u00a0b \n  c\n\n\n\nd'), 'a b\nc\n\nd');

  const userNode = makeEl('div', { attrs: { 'data-message-author-role': 'user' }, textContent: 'My prompt' });
  const tsNode = makeEl('div', { attrs: { 'data-message-author-role': 'assistant' }, textContent: '11:28 PM' });
  const formWrap = makeEl('form');
  const inForm = makeEl('div', { attrs: { 'data-message-author-role': 'assistant' }, textContent: 'ignored' });
  formWrap.append(inForm);

  const asst = makeEl('div', { attrs: { 'data-message-author-role': 'assistant' }, textContent: 'Reply body' });
  const p = makeEl('p'); p.childNodes.push({ nodeType: 3, nodeValue: 'Hello' }, makeEl('br'), { nodeType: 3, nodeValue: 'World' });
  const ol = makeEl('ol');
  const li1 = makeEl('li'); li1.childNodes.push({ nodeType: 3, nodeValue: 'First' });
  const li2 = makeEl('li'); li2.childNodes.push({ nodeType: 3, nodeValue: 'Second' });
  ol.append(li1, li2);
  const ul = makeEl('ul');
  const li3 = makeEl('li'); li3.childNodes.push({ nodeType: 3, nodeValue: 'Bullet' });
  ul.append(li3);
  const copyBtn = makeEl('button', { textContent: 'Copy' });
  asst.append(p, ol, ul, copyBtn);

  assert.equal(hark.excluded(userNode), true);
  assert.equal(hark.excluded(tsNode), true);
  assert.equal(hark.excluded(inForm), true);
  assert.equal(hark.excluded(asst), false);

  const doc = {
    querySelectorAll: (sel) => (sel.includes('data-message-author-role="assistant"') ? [tsNode, asst] : []),
  };
  const found = hark.assistantNodes(doc);
  assert.equal(found.length, 1);
  const txt = hark.assistantText(found[0]);
  assert.match(txt, /Hello\nWorld/);
  assert.match(txt, /1\. First/);
  assert.match(txt, /2\. Second/);
  assert.match(txt, /• Bullet/);
  assert.equal(hark.getTurnAssistantText([asst, asst], 1).includes('First'), true);
  assert.equal(hark.getTurnAssistantText([], 0), '');

  const fallbackArticle = makeEl('article', { className: 'prose', textContent: 'Fallback reply' });
  fallbackArticle.childNodes.push({ nodeType: 3, nodeValue: 'Fallback reply' });
  const fallbackDoc = {
    querySelectorAll: (sel) => (sel === 'article' ? [fallbackArticle] : []),
  };
  assert.equal(hark.assistantNodes(fallbackDoc).length, 1);
});

test('Nexus public UI modules: codex-quota-ui, detached-state, activity-code-renderer', async () => {
  // 1) codex-quota-ui.js
  const root = makeEl('div', { id: 'nexusCodexQuota' });
  const statusEl = makeEl('div', { attrs: { 'data-quota-status': '' } });
  const mkRow = (w) => {
    const r = makeEl('div', { attrs: { 'data-window': w } });
    r.append(makeEl('progress'), makeEl('span', { attrs: { 'data-remaining': '' } }), makeEl('span', { attrs: { 'data-reset': '' } }));
    return r;
  };
  const r5 = mkRow('fiveHour'), rw = mkRow('weekly'), refreshBtn = makeEl('button', { attrs: { 'data-quota-refresh': '' } });
  root.append(statusEl, r5, rw, refreshBtn);
  let fetchMode = 0, intervalFn = null;
  const payloads = [
    { ok: true, json: async () => ({ state: 'AVAILABLE', incomplete: false, fiveHour: { remainingPercent: 4, resetAt: Date.now() + 3660000 }, weekly: { remainingPercent: 50 } }) },
    { ok: true, json: async () => ({ state: 'AVAILABLE', incomplete: true, fiveHour: null, weekly: { remainingPercent: 20 } }) },
    { ok: false },
  ];
  runFileInVm('tools/Nexus-Browser/public/codex-quota-ui.js', {
    document: { hidden: false, getElementById: (id) => (id === 'nexusCodexQuota' ? root : null) },
    fetch: async () => payloads[fetchMode++],
    AbortSignal: { timeout: () => ({}) },
    setInterval: (fn) => { intervalFn = fn; return 1; },
    Date, Math,
  });
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(root.dataset.quotaLevel, 'low');
  assert.equal(statusEl.textContent, 'Codex account usage');
  refreshBtn.click();
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(statusEl.textContent, 'Partial live quota — missing window');
  assert.equal(root.dataset.quotaLevel, 'normal');
  intervalFn();
  await new Promise((r) => setTimeout(r, 10));
  assert.match(statusEl.textContent, /Quota unavailable/);

  // 2) detached-state.js
  const posted = [], relinquished = [], winListeners = {};
  let closedWin = false, cleared = false;
  const body = makeEl('body');
  const detSb = {
    URLSearchParams, Date,
    location: { search: '?eveosDetached=1', href: 'http://127.0.0.1:9001/?eveosDetached=1' },
    document: { documentElement: { dataset: {} }, title: 'Nexus', body, createElement: (t) => makeEl(t) },
    opener: { closed: false, postMessage: (msg) => posted.push(msg) },
    close: () => { closedWin = true; },
    setInterval: (fn) => { fn(); return 7; },
    clearInterval: () => { cleared = true; },
    setTimeout: (fn) => { fn(); return 1; },
    addEventListener: (e, fn) => { (winListeners[e] ||= []).push(fn); },
    BrowserAiBridgeWorkspaceHandoff: {
      snapshotNow: (r) => ({ reason: r }),
      relinquish: (r) => relinquished.push(r),
    },
  };
  runFileInVm('tools/Nexus-Browser/public/detached-state.js', detSb);
  assert.equal(detSb.document.documentElement.dataset.eveosDetached, 'true');
  assert.match(detSb.document.title, /Detached/);
  winListeners.pageshow[0]();
  winListeners.visibilitychange[0]();
  winListeners.beforeunload[0]();
  assert.equal(cleared, true);
  assert.equal(relinquished.includes('detached-close'), true);
  body.children[0].click();
  body.children[0].click(); // idempotent reattach guard
  assert.equal(closedWin, true);
  assert.ok(posted.some((m) => m.state === 'reattach'));

  // 3) activity-code-renderer.js
  const actBody = makeEl('body');
  const thought = makeEl('div', { className: 'activity-thought-text', textContent: 'Intro\n```js\nconst x = 1;\n```\nOutput\n```\nDone\n```' });
  actBody.append(thought);
  let mutCb = null;
  const actSb = {
    document: {
      readyState: 'complete', body: actBody,
      createElement: (t) => makeEl(t),
      querySelectorAll: (s) => actBody.querySelectorAll(s),
    },
    MutationObserver: class { constructor(cb) { mutCb = cb; } observe() {} },
  };
  runFileInVm('tools/Nexus-Browser/public/activity-code-renderer.js', actSb);
  assert.equal(thought.dataset.activityCodeRendered, '1');
  assert.equal(thought.children.some((c) => c.className === 'activity-code-block'), true);
  assert.equal(thought.children.some((c) => c.className === 'activity-code-output-label'), true);
  const late = makeEl('div', { className: 'activity-thought-text', textContent: '```\ncode\n```' });
  mutCb([{ addedNodes: [late] }]);
  assert.equal(late.dataset.activityCodeRendered, '1');
});

test('WatchFusion client modules: room-link-restore, host-input-fix, youtube-playback-mode', async () => {
  // 1) room-link-restore.js
  const store = new Map();
  const restoreSb = {
    sessionStorage: { getItem: (k) => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, v), removeItem: (k) => store.delete(k) },
    AbortController, setTimeout, clearTimeout,
    fetch: async (url) => {
      if (url.includes('403')) return { status: 403, ok: false };
      if (url.includes('500')) return { status: 500, ok: false };
      return { status: 200, ok: true, json: async () => ({ ok: true }) };
    },
  };
  runFileInVm('tools/WatchFusion/public/client/room-link-restore.js', restoreSb);
  const api = restoreSb.WatchFusionHostLinkRestore;
  const scope = { room: 'ROOM_1', member: '11111111-1111-1111-1111-111111111111', publicId: '22222222-2222-2222-2222-222222222222', host: true, linked: true, active: false };
  const link = { id: '33333333-3333-3333-3333-333333333333', publisherToken: 'a'.repeat(48), roomId: 'ROOM_1' };
  assert.equal(api.remember({ ...scope, host: false }, link), false);
  assert.equal(api.remember(scope, link), true);
  assert.deepEqual({ ...(await api.verify('http://127.0.0.1/403', { room: 'ROOM_1', member: scope.member, publisherToken: link.publisherToken })) }, { denied: true });
  assert.deepEqual({ ...(await api.verify('http://127.0.0.1/500', { room: 'ROOM_1', member: scope.member, publisherToken: link.publisherToken })) }, { ok: false });
  assert.deepEqual({ ...(await api.verify('http://127.0.0.1/ok', { room: 'ROOM_1', member: scope.member, publisherToken: link.publisherToken })) }, { ok: true });
  const adopted = [];
  assert.equal(await api.reclaim({ scope: () => scope, verify: async () => ({ ok: true, publisherToken: 'b'.repeat(48) }), adopt: (x) => adopted.push(x) }), true);
  assert.equal(adopted[0].publisherToken, link.publisherToken);
  assert.equal(await api.revalidate({ scope: () => ({ ...scope, active: true }), activeLink: () => link, verify: async () => ({ ok: true }) }), true);
  assert.equal(await api.reclaim({ scope: () => scope, verify: async () => ({ denied: true }), adopt: () => {} }), false);
  assert.equal(store.size, 0);

  // 2) watchfusion-host-input-fix.js
  const els = Object.fromEntries(['mediaStage', 'playerHost', 'nuvioFrame', 'nuvioToolbar', 'player', 'sourceModeLabel', 'syncStatus', 'findMediaPanel', 'sourceInput', 'shortcutNuvioBtn', 'shortcutVoxelVisionBtn', 'resolveTabBtn'].map((id) => [id, makeEl('div', { id, className: 'source-tab' })]));
  const fixSb = {
    document: { getElementById: (id) => els[id] || null, querySelectorAll: () => [els.shortcutNuvioBtn, els.resolveTabBtn] },
    openNuvioBrowserMode: () => { throw Error('nuvio boom'); },
    openVoxelVisionMode: () => { throw Error('vv boom'); },
  };
  runFileInVm('tools/WatchFusion/public/client/watchfusion-host-input-fix.js', fixSb);
  els.shortcutNuvioBtn.click();
  assert.equal(els.nuvioFrame.src, '/nuvio/dist/index.html');
  assert.equal(els.sourceModeLabel.textContent, 'Nuvio');
  els.shortcutVoxelVisionBtn.click();
  assert.equal(els.syncStatus.textContent, 'vv boom');
  els.resolveTabBtn.click();
  assert.equal(els.sourceModeLabel.textContent, 'Ready');

  // 3) youtube-playback-mode.js
  const yEls = Object.fromEntries(['youtubePlaybackMode', 'youtubeEmbedModeBtn', 'youtubeDirectModeBtn', 'youtubePlaybackModeHint'].map((id) => [id, makeEl('button', { id })]));
  const commands = [], statuses = [];
  const ytSb = {
    $: (id) => yEls[id] || null,
    state: { source: { kind: 'media', originalUrl: 'https://youtu.be/dQw4w9WgXcQ' }, playback: { position: 12, paused: false } },
    roomId: 'R1', isHost: () => true,
    mediaVideo: { currentTime: 15, paused: false },
    ytPlayer: { getCurrentTime: () => 22, getPlayerState: () => 1, seekTo() {}, playVideo() {}, pauseVideo() {} },
    YT: { PlayerState: { PLAYING: 1 } },
    loadYoutubeInput: async () => true,
    waitForPlayerCued: async () => {},
    command: async (a, b) => commands.push({ a, b }),
    setStatus: (s) => statuses.push(s),
    watchFusionYoutubeStability: { stabilize: async () => true },
  };
  runFileInVm('tools/WatchFusion/public/client/youtube-playback-mode.js', ytSb);
  const ym = ytSb.watchFusionYoutubePlaybackMode;
  assert.equal(ym.mode(), 'direct');
  ym.render();
  assert.equal(yEls.youtubeDirectModeBtn.disabled, true);
  assert.equal(await ym.switchToEmbed(), true);
  assert.equal(commands[0].a, 'play');
  ytSb.state.source.kind = 'youtube';
  ym.render();
  assert.equal(await ym.switchToDirect(), true);
});

test('Matrix Workshop slideshow runtime and WatchFusion video-present helpers contracts', async () => {
  // 1) matrix-workshop.runtime.slideshow.js
  const sEls = Object.fromEntries(['slideshowBg', 'slideshowBar', 'slideshowFileInput', 'slThumbs', 'slCounter', 'slPlayPause', 'slPrev', 'slNext', 'slShuffle', 'slSlower', 'slFaster', 'slSpeedLabel'].map((id) => [id, makeEl('div', { id })]));
  const tab = makeEl('div', { className: 'slideshow-toggle-tab' });
  sEls.slideshowBar.append(tab);
  let initCalled = false, tickFn = null;
  const sSb = {
    Math, Promise, Array,
    document: {
      getElementById: (id) => sEls[id] || null,
      createElement: (t) => (t === 'canvas' ? { width: 0, height: 0, getContext: () => ({ drawImage() {} }), toDataURL: () => 'data:image/jpeg;base64,X' } : makeEl(t)),
      querySelectorAll: () => sEls.slThumbs.children,
    },
    Image: class { set src(_v) { this.width = 4000; this.height = 2000; this.onload?.(); } },
    FileReader: class { readAsDataURL(f) { this.onload?.({ target: { result: 'data:raw/' + f.name } }); } },
    setInterval: (fn) => { tickFn = fn; return 9; },
    clearInterval: () => {},
    initializeColumns: () => { initCalled = true; },
  };
  runFileInVm('tools/workshop/matrix-workshop.runtime.slideshow.js', sSb);
  assert.equal(initCalled, true);
  sEls.slideshowFileInput.dispatchEvent({ type: 'change', target: { files: [{ type: 'text/plain', name: 'skip' }, { type: 'image/png', name: 'a' }, { type: 'image/png', name: 'b' }] } });
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(sEls.slCounter.textContent, '1/2');
  sEls.slPlayPause.click();
  tickFn();
  sEls.slShuffle.click();
  tickFn();
  sEls.slSlower.click();
  sEls.slFaster.click();
  sEls.slPrev.click();
  sEls.slNext.click();
  sEls.slPlayPause.click();
  sSb.updateSlideshowOpacity(60);
  assert.equal(sEls.slideshowBg.style.opacity, 0.6);
  sSb.toggleSlideshowBar();
  sSb.toggleSlideshowBar();
  sSb.toggleSlideshowBar();
  sSb.toggleSlideshow(true);
  assert.equal(sEls.slideshowBar.style.display, 'block');
  sSb.toggleSlideshow(false);
  assert.equal(sEls.slideshowBar.style.display, 'none');

  // 2) smoke-eveos-video-present-helpers.cjs
  const vh = require('../tools/WatchFusion/scripts/smoke-eveos-video-present-helpers.cjs');
  assert.equal(vh.formatTime(65), '1:05');
  assert.equal(vh.formatTime(3661), '1:01:01');
  assert.equal(vh.summarizeIntervals([]).count, 0);
  const iv = vh.summarizeIntervals([10, 60, 120]);
  assert.equal(iv.over50Ms, 2);
  assert.equal(iv.over100Ms, 1);
  const analysis = vh.analyzeSamples([
    { mode: 'direct', paused: false, readyState: 3, currentTime: 1.0, stateName: 'PLAYING' },
    { mode: 'direct', paused: false, readyState: 3, currentTime: 1.01, stateName: 'BUFFERING' },
    { mode: 'youtube-embed', state: 1, currentTime: 2.5, stateName: 'PLAYING' },
  ]);
  assert.equal(analysis.activePairs, 2);
  assert.equal(analysis.stalledPairs, 1);
  assert.equal(analysis.bufferingSamples, 1);

  const mockFrame = {
    evaluate: async (fn) => {
      const s = String(fn);
      if (s.includes('__wfInnerPresentDiag={')) return;
      if (s.includes('elapsedPlaybackSec')) return { raf: [16], frames: [16], events: [], longTasks: [], samples: [{ currentTime: 1 }, { currentTime: 3 }], elapsedPlaybackSec: 2, start: { currentTime: 1 }, end: { currentTime: 3 } };
      if (s.includes('mediaStage')) return { viewport: { width: 1280, height: 720 } };
      return { mode: 'direct', ready: true, currentTime: 1, duration: 10, paused: false, ended: false, stateName: 'PLAYING' };
    },
  };
  const mockPage = {
    evaluate: async (fn) => (String(fn).includes('__wfOuterPresentDiag||') ? { raf: [16], longTasks: [] } : { viewport: { width: 1280, height: 720 } }),
  };
  const playable = await vh.waitForPlayable(mockFrame, 500, () => {});
  assert.equal(playable.mode, 'direct');
  assert.equal((await vh.outerLayoutSnapshot(mockPage)).viewport.width, 1280);
  assert.equal((await vh.innerLayoutSnapshot(mockFrame)).viewport.width, 1280);
  await vh.installDiagnostics(mockPage, mockFrame);
  const collected = await vh.collectDiagnostics(mockPage, mockFrame);
  assert.equal(collected.inner.elapsedPlaybackSec, 2);
});
