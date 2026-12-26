'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');

const ROOT = path.resolve(__dirname, '..');
const externalTools = require('../external-tools');
const { createHttpHandler } = require('../server-http');
const uiApi = require('../public/external-tools-ui');
const dexWorkspaceApi = require('../public/workspace-dex-state');

function listen(server) {
  return new Promise((resolve) => server.listen(0, '127.0.0.1', () => resolve(server.address().port)));
}

test('validateLoopbackToolUrl allows loopback http URLs and rejects remote or unsafe URLs', () => {
  assert.equal(externalTools.validateLoopbackToolUrl('http://127.0.0.1:9091/').ok, true);
  assert.equal(externalTools.validateLoopbackToolUrl('http://localhost:9095/panel').ok, true);
  assert.equal(externalTools.validateLoopbackToolUrl('https://127.0.0.1:9091/').ok, false);
  assert.equal(externalTools.validateLoopbackToolUrl('http://example.com:9091/').ok, false);
  assert.equal(externalTools.validateLoopbackToolUrl('http://user:pass@127.0.0.1:9091/').ok, false);
  assert.equal(externalTools.validateLoopbackToolUrl('javascript:alert(1)').ok, false);
  assert.equal(externalTools.validateLoopbackToolUrl('file:///etc/passwd').ok, false);
});

test('probeExternalTool sanitizes status payloads and never leaks private mission or token fields', async () => {
  const tool = externalTools.defaultExternalTools({ NOVAWATCH_PORT: '9091' })[0];
  assert.equal(tool.id, 'novawatch');
  assert.equal(tool.eyebrow, 'EVEOS / EXTERNAL TOOLS');
  assert.equal(tool.url, 'http://127.0.0.1:9091/');

  const probed = await externalTools.probeExternalTool(tool, {
    fetchImpl: async () => ({
      ok: true,
      status: 200,
      headers: { get: () => 'application/json; charset=utf-8' },
      json: async () => ({
        monitoring: true,
        targetLocked: true,
        state: 'responding',
        continuationMessage: 'SECRET_USER_PROMPT',
        token: 'a'.repeat(64),
        mission: 'PRIVATE_MISSION_TEXT'
      })
    })
  });
  const serialized = JSON.stringify(probed);
  assert.equal(probed.online, true);
  assert.equal(probed.monitoring, true);
  assert.equal(probed.targetLocked, true);
  assert.match(probed.summary, /Online · Monitoring \(target locked, responding\)/);
  assert.equal(serialized.includes('SECRET_USER_PROMPT'), false);
  assert.equal(serialized.includes('PRIVATE_MISSION_TEXT'), false);
  assert.equal(serialized.includes('a'.repeat(64)), false);

  const offline = await externalTools.probeExternalTool(tool, {
    fetchImpl: async () => { throw new Error('ECONNREFUSED'); }
  });
  assert.equal(offline.online, false);
  assert.match(offline.summary, /Offline · 127\.0\.0\.1:9091/);
});

test('server-http exposes loopback frame-src CSP and external-tools status/probe endpoints', async (t) => {
  const publicDir = path.join(ROOT, 'public');
  const handler = createHttpHandler({
    host: '127.0.0.1',
    port: 0,
    publicDir,
    diagnostics: () => ({ ok: true }),
    externalTools: {
      probe: async (tool) => ({
        ...tool,
        online: true,
        statusCode: 200,
        monitoring: false,
        targetLocked: false,
        summary: 'Online · Monitoring off'
      })
    }
  });
  const server = http.createServer(handler);
  const port = await listen(server);
  t.after(() => server.close());

  const home = await fetch(`http://127.0.0.1:${port}/`);
  assert.equal(home.status, 200);
  const csp = home.headers.get('content-security-policy') || '';
  assert.match(csp, /frame-src 'self' http:\/\/127\.0\.0\.1:\* http:\/\/localhost:\*/);
  assert.match(csp, /frame-ancestors http:\/\/127\.0\.0\.1:\* http:\/\/localhost:\* file:/);

  const statusRes = await fetch(`http://127.0.0.1:${port}/external-tools/status`);
  assert.equal(statusRes.status, 200);
  const statusData = await statusRes.json();
  assert.equal(statusData.ok, true);
  assert.equal(statusData.tools[0].id, 'novawatch');
  assert.equal(statusData.tools[0].online, true);

  const badProbe = await fetch(`http://127.0.0.1:${port}/external-tools/probe`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ url: 'https://example.com/' })
  });
  assert.equal(badProbe.status, 400);

  const goodProbe = await fetch(`http://127.0.0.1:${port}/external-tools/probe`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name: 'Local Tool', url: 'http://127.0.0.1:9099/' })
  });
  assert.equal(goodProbe.status, 200);
  const goodData = await goodProbe.json();
  assert.equal(goodData.ok, true);
  assert.equal(goodData.tool.online, true);
});

test('POST /external-tools/control manages built-in NovaWatch start/stop and respects 409 holds', async (t) => {
  let active = false, hold = false;
  const handler = createHttpHandler({
    host: '127.0.0.1',
    port: 0,
    publicDir: path.join(ROOT, 'public'),
    diagnostics: () => ({ ok: true }),
    externalTools: {
      probe: async (tool) => ({ ...tool, online: active, statusCode: active ? 200 : null, summary: active ? 'Online' : 'Offline' }),
      control: async (tool, action) => {
        if (action === 'start') { active = true; return { ok: true, statusCode: 200, tool: { ...tool, online: true, summary: 'Online' } }; }
        if (hold) return { ok: false, statusCode: 409, error: 'Restart held: active mission.' };
        active = false;
        return { ok: true, statusCode: 200, tool: { ...tool, online: false, summary: 'Offline' } };
      }
    }
  });
  const server = http.createServer(handler);
  const port = await listen(server);
  t.after(() => server.close());

  const post = (body) => fetch(`http://127.0.0.1:${port}/external-tools/control`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
  });

  assert.equal((await post({ id: 'unknown', action: 'start' })).status, 400);
  assert.equal((await post({ id: 'novawatch', action: 'restart' })).status, 400);
  const started = await post({ id: 'novawatch', action: 'start' });
  assert.equal(started.status, 200);
  assert.equal((await started.json()).tool.online, true);

  hold = true;
  const held = await post({ id: 'novawatch', action: 'stop' });
  assert.equal(held.status, 409);
  assert.match((await held.json()).error, /active mission/);

  hold = false;
  const stopped = await post({ id: 'novawatch', action: 'stop' });
  assert.equal(stopped.status, 200);
  assert.equal((await stopped.json()).tool.online, false);
});

test('Nexus Browser HTML, Dex mode, and handoff preserve the External Tools mode tab cleanly', () => {
  const html = fs.readFileSync(path.join(ROOT, 'public', 'index.html'), 'utf8');
  assert.match(html, /id="externalToolsTab"[^>]*>External Tools</);
  assert.match(html, /id="externalToolsPanel" hidden/);
  assert.match(html, /\/external-tools\.css/);
  assert.match(html, /\/external-tools-ui\.js/);

  const sanitized = uiApi.sanitizeCustomTools([
    { id: 'novawatch', name: 'Shadow', url: 'http://127.0.0.1:9999/' },
    { id: 'remote', name: 'Bad', url: 'https://evil.example/' },
    { id: 'local-1', name: 'Helper', url: 'http://localhost:9094/' }
  ]);
  assert.equal(sanitized.length, 1);
  assert.equal(sanitized[0].id, 'local-1');
  assert.equal(sanitized[0].url, 'http://localhost:9094/');

  const prevDoc = global.document;
  global.document = { body: { dataset: { bridgeMode: 'external' } } };
  try {
    let restoredMode = '';
    const workspace = dexWorkspaceApi.create({
      state: { rooms: [], activeRoomId: null },
      el: { dexPrompt: { value: '' }, dexTranscript: { scrollTop: 0 } },
      setMode: (mode) => { restoredMode = mode; },
      renderAll: () => {}
    });
    assert.equal(workspace.snapshot().mode, 'external');
    workspace.restore({ mode: 'external' });
    assert.equal(restoredMode, 'external');
  } finally {
    global.document = prevDoc;
  }
});
