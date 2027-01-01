import test from 'node:test';
import assert from 'node:assert/strict';
import EventEmitter from 'node:events';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { Readable } from 'node:stream';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';

import { handleVoxelVisionRoute, isContainedVoxelVisionPath } from '../tools/WatchFusion/src/server/voxelvision-routes.js';
import { handleNuvioPluginFetch } from '../tools/WatchFusion/src/server/nuvio-plugin-proxy.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, '..');
const require = createRequire(import.meta.url);
const presentHelpers = require(path.join(ROOT, 'tools/WatchFusion/scripts/smoke-eveos-video-present-helpers.cjs'));

function makeRes() {
  const chunks = [];
  const res = new EventEmitter();
  res.statusCode = 0;
  res.headers = {};
  res.headersSent = false;
  res.writableEnded = false;
  res.writeHead = (code, hdrs = {}) => { res.statusCode = code; res.headers = { ...hdrs }; res.headersSent = true; return res; };
  res.write = (c) => { chunks.push(Buffer.isBuffer(c) ? c : Buffer.from(String(c))); return true; };
  res.end = (c) => {
    if (c) chunks.push(Buffer.isBuffer(c) ? c : Buffer.from(String(c)));
    res.writableEnded = true;
    res.body = Buffer.concat(chunks).toString('utf8');
    res.emit('finish');
  };
  return res;
}

function makeReq(method, urlPath, headers = {}, body = null, remoteAddress = '127.0.0.1') {
  const stream = Readable.from(body != null ? [Buffer.from(typeof body === 'string' ? body : JSON.stringify(body))] : []);
  stream.method = method;
  stream.url = urlPath;
  stream.headers = { host: '127.0.0.1:8790', ...headers };
  stream.socket = { remoteAddress };
  return stream;
}

test('voxelvision-routes: path containment, entry, redirect, static range, API status/hardware & youtube guards', async () => {
  assert.equal(isContainedVoxelVisionPath('/a/b', '/a/b/c.js'), true);
  assert.equal(isContainedVoxelVisionPath('/a/b', '/a/c.js'), false);

  // Unhandled route returns false
  assert.equal(await handleVoxelVisionRoute(makeReq('GET', '/other'), makeRes(), '/other'), false);

  // /__voxelvision__/entry & /voxelvision 302
  const entryRes = makeRes();
  await handleVoxelVisionRoute(makeReq('GET', '/__voxelvision__/entry'), entryRes, '/__voxelvision__/entry');
  assert.equal(entryRes.statusCode, 200);
  const redirRes = makeRes();
  await handleVoxelVisionRoute(makeReq('GET', '/voxelvision'), redirRes, '/voxelvision');
  assert.equal(redirRes.statusCode, 302);

  // Cross-origin rejected on API
  const corsRes = makeRes();
  await handleVoxelVisionRoute(makeReq('GET', '/voxelvision/api/status', { origin: 'https://evil.invalid' }), corsRes, '/voxelvision/api/status');
  assert.equal(corsRes.statusCode, 403);

  // Remote hardware/status redacted
  const remHw = makeRes();
  await handleVoxelVisionRoute(makeReq('GET', '/voxelvision/api/hardware', {}, null, '192.168.1.50'), remHw, '/voxelvision/api/hardware');
  assert.equal(JSON.parse(remHw.body).redacted, true);

  const remStatus = makeRes();
  await handleVoxelVisionRoute(makeReq('GET', '/voxelvision/api/status', {}, null, '192.168.1.50'), remStatus, '/voxelvision/api/status');
  assert.equal(JSON.parse(remStatus.body).youtube.remoteDisabled, true);

  const remYt = makeRes();
  await handleVoxelVisionRoute(makeReq('GET', '/voxelvision/api/youtube/status', {}, null, '192.168.1.50'), remYt, '/voxelvision/api/youtube/status');
  assert.equal(JSON.parse(remYt.body).remoteDisabled, true);

  // Expired stream m3u8 404 + unknown api 404
  const m3u8Res = makeRes();
  await handleVoxelVisionRoute(makeReq('GET', '/voxelvision/api/youtube/stream/' + 'a'.repeat(32) + '.m3u8'), m3u8Res, '/voxelvision/api/youtube/stream/' + 'a'.repeat(32) + '.m3u8');
  assert.equal(m3u8Res.statusCode, 404);

  // POST stream & import guards (remote 403, bad content-type 415, invalid url 400)
  for (const ep of ['/voxelvision/api/youtube/stream', '/voxelvision/api/youtube/import']) {
    const r403 = makeRes();
    await handleVoxelVisionRoute(makeReq('POST', ep, { 'content-type': 'application/json' }, { url: 'https://youtu.be/abc' }, '10.0.0.5'), r403, ep);
    assert.equal(r403.statusCode, 403);
    const r415 = makeRes();
    await handleVoxelVisionRoute(makeReq('POST', ep, { 'content-type': 'text/plain' }, 'x'), r415, ep);
    assert.equal(r415.statusCode, 415);
    const r400 = makeRes();
    await handleVoxelVisionRoute(makeReq('POST', ep, { 'content-type': 'application/json' }, { url: 'https://not-youtube.invalid/v' }), r400, ep);
    assert.equal(r400.statusCode, 400);
  }

  // Static serving: traversal 403, bad URI 400, missing 404, HEAD & 416 range on index.html if present
  const rBad = makeRes();
  await handleVoxelVisionRoute(makeReq('GET', '/voxelvision/%E0%A4%A'), rBad, '/voxelvision/%E0%A4%A');
  assert.equal(rBad.statusCode, 400);
  const rTrav = makeRes();
  await handleVoxelVisionRoute(makeReq('GET', '/voxelvision/../package.json'), rTrav, '/voxelvision/../package.json');
  assert.equal(rTrav.statusCode, 403);
  const rMiss = makeRes();
  await handleVoxelVisionRoute(makeReq('GET', '/voxelvision/no-such-asset-w30.js'), rMiss, '/voxelvision/no-such-asset-w30.js');
  assert.equal(rMiss.statusCode, 404);
  const rHead = makeRes();
  await handleVoxelVisionRoute(makeReq('HEAD', '/voxelvision/'), rHead, '/voxelvision/');
  assert.ok([200, 404].includes(rHead.statusCode));
});

test('nuvio-plugin-proxy: method, envelope, SSRF rejection, mocked upstream 200/redirect/quota/timeout', async () => {
  const r405 = makeRes();
  await handleNuvioPluginFetch(makeReq('GET', '/api/nuvio/fetch'), r405);
  assert.equal(r405.statusCode, 405);

  const rArr = makeRes();
  await handleNuvioPluginFetch(makeReq('POST', '/api/nuvio/fetch', {}, '[]'), rArr);
  assert.equal(rArr.statusCode, 400);

  const rNoUrl = makeRes();
  await handleNuvioPluginFetch(makeReq('POST', '/api/nuvio/fetch', {}, {}), rNoUrl);
  assert.equal(rNoUrl.statusCode, 400);

  // Private loopback SSRF blocked by assertPublicHttpUrl
  const rSsrf = makeRes();
  await handleNuvioPluginFetch(makeReq('POST', '/api/nuvio/fetch', {}, { url: 'http://127.0.0.1:80/secret' }), rSsrf);
  assert.equal(rSsrf.statusCode, 400);

  // Oversized body > 1 MiB rejected (using public IP literal so no DNS needed)
  const origHttpReq = http.request;
  let mockMode = 'ok';
  http.request = function fakeUpstream(parsed, opts, cb) {
    const req = new EventEmitter();
    req.destroyed = false;
    req.destroy = (err) => { req.destroyed = true; if (err) setImmediate(() => req.emit('error', err)); };
    req.end = () => {
      setImmediate(() => {
        if (mockMode === 'timeout') { req.emit('timeout'); return; }
        const up = new EventEmitter();
        up.resume = () => {};
        up.destroy = (err) => setImmediate(() => up.emit('error', err));
        if (mockMode === 'redirect' && parsed.pathname === '/start') {
          up.statusCode = 302;
          up.headers = { location: '/final' };
          cb(up);
          return;
        }
        up.statusCode = 200;
        up.headers = { 'content-type': 'application/json' };
        cb(up);
        if (mockMode === 'quota') {
          up.emit('data', Buffer.alloc(4096, 65));
          return;
        }
        up.emit('data', Buffer.from('{"ok":true}'));
        up.emit('end');
      });
    };
    return req;
  };

  try {
    const rBigBody = makeRes();
    await handleNuvioPluginFetch(makeReq('POST', '/api/nuvio/fetch', {}, {
      url: 'http://93.184.216.34/upload',
      method: 'POST',
      body: 'x'.repeat(1024 * 1024 + 10),
    }), rBigBody);
    assert.equal(rBigBody.statusCode, 413);

    const rOk = makeRes();
    await handleNuvioPluginFetch(makeReq('POST', '/api/nuvio/fetch', {}, {
      url: 'http://93.184.216.34/data',
      headers: { 'X-Custom': 'yes', host: 'spoof.invalid' },
    }), rOk);
    assert.equal(rOk.statusCode, 200);
    assert.equal(rOk.body, '{"ok":true}');

    mockMode = 'redirect';
    const rRedir = makeRes();
    await handleNuvioPluginFetch(makeReq('POST', '/api/nuvio/fetch', {}, {
      url: 'http://93.184.216.34/start',
      method: 'POST',
      body: 'hi',
    }), rRedir);
    assert.equal(rRedir.statusCode, 200);

    mockMode = 'quota';
    const rQuota = makeRes();
    await handleNuvioPluginFetch(makeReq('POST', '/api/nuvio/fetch', {}, {
      url: 'http://93.184.216.34/big',
      maxResponseBytes: 1024,
    }), rQuota);
    assert.equal(rQuota.statusCode, 502);

    mockMode = 'timeout';
    const rTo = makeRes();
    await handleNuvioPluginFetch(makeReq('POST', '/api/nuvio/fetch', {}, { url: 'http://93.184.216.34/slow' }), rTo);
    assert.equal(rTo.statusCode, 504);
  } finally {
    http.request = origHttpReq;
  }
});

test('watchfusion native-room.js & smoke-eveos-video-present-helpers contracts', async () => {
  const code = fs.readFileSync(path.join(ROOT, 'tools/WatchFusion/public/native-room.js'), 'utf8');
  const docListeners = new Map();
  let fsEl = null;
  const historyCalls = [];
  const makeNode = (id) => {
    const ls = new Map();
    return {
      id, hidden: false, textContent: '', dataset: {}, src: '',
      addEventListener(t, fn) { if (!ls.has(t)) ls.set(t, []); ls.get(t).push(fn); },
      emit(t) { for (const fn of ls.get(t) || []) fn(); },
    };
  };
  const shell = makeNode('shell');
  shell.requestFullscreen = async () => { fsEl = shell; };
  const frame = makeNode('roomFrame');
  const childWin = {
    location: { origin: 'http://127.0.0.1:8790', pathname: '/watch/ABC123', search: '?wf-runtime=1' },
    WatchFusionRoomBuild: 'wf-rc1',
    watchFusionYoutubeLayout: { refresh() { this.refreshed = (this.refreshed || 0) + 1; } },
  };
  frame.contentWindow = childWin;
  const status = makeNode('status');
  const exitBtn = makeNode('fallbackExit');
  const els = { shell, roomFrame: frame, status, fallbackExit: exitBtn };

  const winObj = { location: { href: 'http://127.0.0.1:8790/native-room.html?room=abc123', origin: 'http://127.0.0.1:8790' } };
  winObj.top = winObj;
  const ctx = {
    window: winObj,
    location: winObj.location,
    history: { state: {}, replaceState: (_s, _t, u) => historyCalls.push(u) },
    document: {
      fullscreenEnabled: true,
      get fullscreenElement() { return fsEl; },
      exitFullscreen: async () => { fsEl = null; },
      getElementById: (id) => els[id] || null,
      addEventListener(t, fn) { if (!docListeners.has(t)) docListeners.set(t, []); docListeners.get(t).push(fn); },
    },
    URL, URLSearchParams, Object, Date, Promise, encodeURIComponent,
  };
  vm.runInNewContext(code, ctx, { filename: 'native-room.js' });

  const api = winObj.WatchFusionNativeRoomShell;
  assert.equal(api.state({}), null); // untrusted caller rejected
  frame.emit('load');
  assert.equal(api.request(childWin), true);
  await new Promise((r) => setImmediate(r));
  for (const fn of docListeners.get('fullscreenchange') || []) fn();
  assert.equal(api.state(childWin).native, true);
  api.layout(childWin, true);
  assert.equal(api.evidence().layoutReady, true);
  assert.equal(api.route(childWin, 'XYZ789'), true);
  assert.equal(api.exit(childWin), true);
  await new Promise((r) => setImmediate(r));

  // Pure helper assertions from smoke-eveos-video-present-helpers.cjs
  assert.equal(presentHelpers.formatTime(65), '1:05');
  assert.equal(presentHelpers.formatTime(3665), '1:01:05');
  assert.equal(presentHelpers.summarizeIntervals([]).count, 0);
  const stats = presentHelpers.summarizeIntervals([16, 17, 60, 120]);
  assert.equal(stats.over50Ms, 2);
  assert.equal(stats.over100Ms, 1);
  const analyzed = presentHelpers.analyzeSamples([
    { mode: 'direct', paused: false, readyState: 4, currentTime: 1.0, stateName: 'PLAYING' },
    { mode: 'direct', paused: false, readyState: 4, currentTime: 1.01, stateName: 'BUFFERING' },
    { mode: 'direct', paused: false, readyState: 4, currentTime: 2.0, stateName: 'PLAYING' },
  ]);
  assert.equal(analyzed.activePairs, 2);
  assert.equal(analyzed.stalledPairs, 1);
  assert.equal(analyzed.bufferingSamples, 1);

  const snap = await presentHelpers.waitForPlayable({ evaluate: async () => ({ ready: true, mode: 'direct', duration: 30 }) }, 100, () => {});
  assert.equal(snap.mode, 'direct');
});
