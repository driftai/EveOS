import test from 'node:test';
import assert from 'node:assert/strict';
import EventEmitter from 'node:events';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  ROOT,
  PORTS,
  SEARCH_MONITOR_SERVICES,
  requestJson,
  controlHealth,
  configureHeadedServices,
  serviceStatus,
  directIdentity,
  waitForService,
  startService,
  stopService,
  tloStatus,
  ensureLocalModelRuntime,
  waitForTloReady,
  runtimeSession,
  writeRuntimeSession,
  clearRuntimeSession,
  runtimeSnapshot,
  gitHead,
  writeSnapshot,
} from '../tools/runtime/search-monitor-runtime.shared.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));

function makeMockHttpRequest(routes) {
  return function mockRequest(options, cb) {
    const req = new EventEmitter();
    let bodyText = '';
    req.setTimeout = () => req;
    req.destroy = (err) => { req.emit('error', err || new Error('destroyed')); };
    req.write = (chunk) => { bodyText += String(chunk); };
    req.end = () => {
      setImmediate(() => {
        const key = `${options.method || 'GET'} :${options.port}${options.path}`;
        const handler = routes(key, options, bodyText ? JSON.parse(bodyText) : null);
        if (handler instanceof Error) {
          req.emit('error', handler);
          return;
        }
        const res = new EventEmitter();
        res.statusCode = handler.status ?? 200;
        cb(res);
        const raw = typeof handler.body === 'string' ? handler.body : JSON.stringify(handler.body ?? {});
        res.emit('data', Buffer.from(raw, 'utf8'));
        res.emit('end');
      });
    };
    return req;
  };
}

test('search-monitor-runtime.shared: requestJson over real loopback HTTP server', async () => {
  const server = http.createServer((req, res) => {
    if (req.url === '/slow') {
      setTimeout(() => { res.writeHead(200); res.end('{}'); }, 300);
      return;
    }
    if (req.url === '/bad-json') {
      res.writeHead(200, { 'Content-Type': 'text/plain' });
      res.end('not-json');
      return;
    }
    const chunks = [];
    req.on('data', (c) => chunks.push(c));
    req.on('end', () => {
      const body = chunks.length ? JSON.parse(Buffer.concat(chunks).toString('utf8')) : null;
      if (req.url === '/fail') {
        res.writeHead(500, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ ok: false, message: 'boom' }));
        return;
      }
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ ok: true, method: req.method, echo: body }));
    });
  });

  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  const { port } = server.address();
  try {
    const getRes = await requestJson(`http://127.0.0.1:${port}/ping`);
    assert.equal(getRes.ok, true);
    assert.equal(getRes.payload.method, 'GET');

    const postRes = await requestJson(`http://127.0.0.1:${port}/echo`, { method: 'POST', body: { a: 1 } });
    assert.equal(postRes.ok, true);
    assert.deepEqual(postRes.payload.echo, { a: 1 });

    const failRes = await requestJson(`http://127.0.0.1:${port}/fail`);
    assert.equal(failRes.ok, false);
    assert.equal(failRes.status, 500);

    const badJson = await requestJson(`http://127.0.0.1:${port}/bad-json`);
    assert.equal(badJson.payload, null);
    assert.equal(badJson.text, 'not-json');

    await assert.rejects(
      () => requestJson(`http://127.0.0.1:${port}/slow`, { timeoutMs: 40 }),
      /timed out/,
    );
  } finally {
    await new Promise((r) => server.close(r));
  }
});

test('search-monitor-runtime.shared: control plane, services, TLO readiness and runtimeSnapshot contracts', async () => {
  const origRequest = http.request;
  let webRunning = false;
  let runtimeReady = false;
  let tloReady = false;
  let envForced = false;
  let defaultHeadless = true;
  const serviceOverrides = new Map();

  http.request = makeMockHttpRequest((_key, opts, body) => {
    const p = opts.path;
    const port = Number(opts.port);
    if (port === PORTS.GEMINI_CONTROL_PORT) {
      if (p === '/api/control-plane/health') return { body: { ok: true, service: 'eveos-control-plane' } };
      if (p === '/api/control-plane/consoles') {
        if (body?.service === 'default') defaultHeadless = !!body.headless;
        if (body?.service && body.service !== 'default') serviceOverrides.set(body.service, { key: body.service, overridden: true, headless: !!body.headless });
        return {
          body: {
            ok: true,
            default: defaultHeadless,
            envForced,
            services: [...serviceOverrides.values()],
          },
        };
      }
      if (p.startsWith('/api/eveos-server/status')) return { body: { running: webRunning, state: webRunning ? 'running' : 'stopped' } };
      if (p.startsWith('/api/eveos-server/start')) { webRunning = true; return { body: { ok: true, state: 'starting' } }; }
      if (p.startsWith('/api/eveos-server/stop-web')) { webRunning = false; return { body: { ok: true } }; }
      if (p === '/api/local-moe/status') return { body: { running: true, state: 'running' } };
      if (p === '/api/nexus-browser/status') return { body: { running: false, state: 'conflict', message: 'external owner' } };
      if (p === '/api/gemini-server/status') return { body: { running: true, statusReady: true, websocketReady: true } };
    }
    if (port === PORTS.EVEOS_WEB_PORT) {
      if (p === '/api/status') return { body: { ok: true, service: 'eveos-local-server' } };
      if (p.startsWith('/api/eve-state/modular/tlo/status')) return { body: { ok: true, canChat: tloReady, state: tloReady ? 'ready' : 'loading' } };
    }
    if (port === PORTS.LOCAL_MOE_HARNESS_PORT) {
      if (p === '/openapi.json') return { body: { info: { title: 'Local MoE Harness' } } };
      if (p === '/api/status') return { body: { runtime: { ready: runtimeReady }, runtime_lifecycle: { startup_stage: runtimeReady ? 'ready' : 'starting' } } };
      if (p === '/api/runtime/start') { runtimeReady = true; return { body: { ok: true, lifecycle: { startup_stage: 'ready' } } }; }
      if (p === '/api/runtime/status') return { body: { ready: runtimeReady } };
    }
    if (port === PORTS.NEXUS_BROWSER_PORT) {
      if (p === '/health') return { body: { ok: true, service: 'eveos-nexus-browser' } };
      if (p === '/diagnostics') return { body: { ok: true, connected: false } };
    }
    return { status: 404, body: { ok: false } };
  });

  try {
    assert.ok(SEARCH_MONITOR_SERVICES.web && PORTS.EVEOS_WEB_PORT > 0);
    assert.equal((await controlHealth()).service, 'eveos-control-plane');

    const prefs = await configureHeadedServices(['web', 'gemini']);
    assert.equal(prefs.default, false);
    await assert.rejects(() => configureHeadedServices(['unknown']), /Unknown Search Monitor service/);
    envForced = true;
    await assert.rejects(() => configureHeadedServices(['web']), /EVEOS_HEADLESS is forcing hidden/);
    envForced = false;

    await assert.rejects(() => serviceStatus('missing'), /Unknown Search Monitor service/);
    assert.equal((await directIdentity('web')).ready, true);
    assert.equal((await directIdentity('localMoe')).ready, true);
    assert.equal((await directIdentity('nexusBrowser')).ready, true);
    assert.equal((await directIdentity('gemini')).ready, true);
    assert.equal((await directIdentity('other')).ready, false);

    // startService, waitForService, already-running, conflict, stopService
    const started = await startService('web', 2000);
    assert.equal(started.started, true);
    const already = await startService('web', 2000);
    assert.equal(already.started, false);
    await assert.rejects(() => startService('nexusBrowser', 2000), /conflict/);
    const stopped = await stopService('web', 2000);
    assert.equal(stopped.stopped, true);
    const alreadyStopped = await stopService('web', 2000);
    assert.equal(alreadyStopped.stopped, false);
    assert.ok(await waitForService('gemini', 2000));

    // ensureLocalModelRuntime + waitForTloReady + tloStatus
    const rt = await ensureLocalModelRuntime(2000);
    assert.equal(rt.ok, true);
    tloReady = true;
    assert.equal((await tloStatus()).canChat, true);
    const readyTlo = await waitForTloReady(3000);
    assert.equal(readyTlo.state, 'ready');

    // runtimeSnapshot brief + full + gitHead
    const brief = await runtimeSnapshot({}, { brief: true });
    assert.ok(brief.control && brief.services.web);
    const full = await runtimeSnapshot({ tag: 'wave29' });
    assert.equal(full.tag, 'wave29');
    assert.match(gitHead(), /^[0-9a-f]{40}$/);
  } finally {
    http.request = origRequest;
  }
});

test('search-monitor-runtime.shared: runtimeSession and writeSnapshot roundtrip with cleanup', () => {
  const sessionPath = path.join(ROOT, 'data', 'runtime', 'search-monitor-runtime-session.json');
  const lastSnapPath = path.join(ROOT, 'data', 'runtime', 'smoke-results', 'LAST-SEARCH-MONITOR-RUNTIME.json');
  const prevSession = fs.existsSync(sessionPath) ? fs.readFileSync(sessionPath, 'utf8') : null;
  const prevLastSnap = fs.existsSync(lastSnapPath) ? fs.readFileSync(lastSnapPath, 'utf8') : null;
  let writtenSnap = null;
  try {
    writeRuntimeSession({ wave: 29, ok: true });
    assert.equal(runtimeSession().wave, 29);
    clearRuntimeSession();
    assert.deepEqual(runtimeSession(), {});

    writtenSnap = writeSnapshot({ probe: 'wave29' }, 'wave29-contract-tmp');
    assert.ok(writtenSnap.json.includes('wave29-contract-tmp'));
    assert.ok(fs.existsSync(path.join(ROOT, writtenSnap.json)));
  } finally {
    if (prevSession !== null) fs.writeFileSync(sessionPath, prevSession, 'utf8');
    else clearRuntimeSession();
    if (writtenSnap?.json) {
      try { fs.unlinkSync(path.join(ROOT, writtenSnap.json)); } catch (_) {}
    }
    if (prevLastSnap !== null) fs.writeFileSync(lastSnapPath, prevLastSnap, 'utf8');
    else { try { fs.unlinkSync(lastSnapPath); } catch (_) {} }
  }
  assert.ok(HERE.length > 0);
});
