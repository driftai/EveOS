'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { EventEmitter } = require('node:events');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function loadDirectRouteWithSpawn(spawnImpl, platformOverride = 'win32') {
  const full = path.join(ROOT, 'server_modules/audioflix_spotify_engine_direct_route.js');
  const mod = { exports: {} };
  const fakeProcess = {
    platform: platformOverride,
    env: { ...process.env },
  };
  const customRequire = (id) => {
    if (id === 'node:child_process') return { spawn: spawnImpl };
    return require(id);
  };
  const sandbox = {
    module: mod,
    exports: mod.exports,
    require: customRequire,
    __dirname: path.dirname(full),
    __filename: full,
    process: fakeProcess,
    setTimeout,
    clearTimeout,
    Promise, Error, RegExp, String, JSON, Object, Array,
  };
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(full, 'utf8'), sandbox, { filename: full });
  return mod.exports;
}

function makeFakeChild() {
  const proc = new EventEmitter();
  proc.exitCode = null;
  proc.stdout = new EventEmitter();
  proc.stderr = new EventEmitter();
  proc.stdinWrites = [];
  proc.stdin = {
    write: (s) => { proc.stdinWrites.push(s); },
    end: () => {},
  };
  proc.finish = (code = 0) => {
    proc.exitCode = code;
    proc.emit('exit', code);
  };
  return proc;
}

test('audioflix_spotify_engine_direct_route enforces guards and drives JSON worker protocol', async (t) => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'sp-direct-w38-'));
  const fakeBeta = path.join(tmpDir, 'msedge.exe');
  fs.writeFileSync(fakeBeta, 'stub');
  t.after(() => fs.rmSync(tmpDir, { recursive: true, force: true }));

  const spawned = [];
  const notes = [];
  const mod = loadDirectRouteWithSpawn(() => {
    const child = makeFakeChild();
    spawned.push(child);
    return child;
  }, 'win32');

  const route = mod.create({ profileDir: tmpDir, betaExecutable: fakeBeta, note: (k, v) => notes.push([k, v]) });
  assert.equal((await route.stop()).state, 'idle');
  await assert.rejects(() => route.start({ deviceId: 'bad' }), /sd:N/);

  const nonWin = loadDirectRouteWithSpawn(() => makeFakeChild(), 'linux')
    .create({ profileDir: tmpDir, betaExecutable: fakeBeta, note() {} });
  await assert.rejects(() => nonWin.start({ deviceId: 'sd:1' }), /requires Windows/);

  const missingBeta = mod.create({ profileDir: tmpDir, betaExecutable: path.join(tmpDir, 'missing.exe'), note() {} });
  await assert.rejects(() => missingBeta.start({ deviceId: 'sd:1' }), /Edge Beta is unavailable/);

  // Happy path: ready -> routed -> pending -> idempotent start -> stop via STOP\n.
  const startP = route.start({ sessionId: 's1', deviceId: 'sd:4', label: 'Cable' });
  const proc1 = spawned[0];
  proc1.stdout.emit('data', Buffer.from('not-json\n' + JSON.stringify({ kind: 'ready', endpoint: 'VB-Cable' }) + '\n'));
  const readyState = await startP;
  assert.equal(readyState.active, true);
  assert.equal(readyState.state, 'route-pending');
  assert.equal(readyState.label, 'VB-Cable');

  proc1.stdout.emit('data', Buffer.from(JSON.stringify({ kind: 'routed', sessionCount: 2, pids: [101] }) + '\n'));
  assert.equal(route.status().state, 'cable-routed');
  assert.equal(route.status().routeConfirmed, true);

  // Same endpoint reuses active route without spawning a second worker.
  const reused = await route.start({ sessionId: 's1', deviceId: 'sd:4' });
  assert.equal(reused.routeConfirmed, true);
  assert.equal(spawned.length, 1);

  proc1.stdout.emit('data', Buffer.from(JSON.stringify({ kind: 'pending' }) + '\n'));
  assert.equal(route.status().state, 'route-pending');
  proc1.stderr.emit('data', Buffer.from('ignored stderr'));

  const stopP = route.stop();
  proc1.finish(0);
  assert.equal((await stopP).state, 'idle');
  assert.ok(proc1.stdinWrites.includes('STOP\n'));

  // Worker protocol error rejects startup and logs note.
  const errStart = route.start({ deviceId: 'sd:7' });
  spawned[1].stdout.emit('data', Buffer.from(JSON.stringify({ kind: 'error', code: 'endpoint-busy' }) + '\n'));
  await assert.rejects(() => errStart, /endpoint-busy/);
  assert.ok(notes.some(([k, v]) => k === 'engine-native-route-error' && v === 'endpoint-busy'));
  spawned[1].finish(1);

  // Output overflow and unexpected process error reject cleanly.
  const ovStart = route.start({ deviceId: 'sd:8' });
  spawned[2].stdout.emit('data', Buffer.from('x'.repeat(17000)));
  await assert.rejects(() => ovStart, /overflow/);
  spawned[2].finish(1);

  const exitStart = route.start({ deviceId: 'sd:9' });
  spawned[3].emit('error', new Error('spawn ENOENT'));
  await assert.rejects(() => exitStart, /spawn ENOENT/);
});

test('WatchFusion setup-health renders status cards, refreshes, installs components, and listens to storage', async () => {
  function makeNode(tag = 'div') {
    const attrs = {}, listeners = {};
    const node = {
      tagName: tag.toUpperCase(),
      className: '', textContent: '', hidden: true, disabled: false, dataset: {}, children: [],
      setAttribute: (k, v) => { attrs[k] = String(v); },
      getAttribute: (k) => attrs[k] ?? null,
      append: (...items) => node.children.push(...items),
      replaceChildren: (...items) => { node.children = [...items]; },
      addEventListener: (ev, fn) => { listeners[ev] = fn; },
      emit: (ev, payload = {}) => listeners[ev]?.(payload),
    };
    return node;
  }

  const nodes = {
    setupHealthGrid: makeNode('div'),
    setupHealthSummary: makeNode('p'),
    setupInstallAllBtn: makeNode('button'),
    setupPanel: makeNode('section'),
    setupHealthBtn: makeNode('button'),
    setupCloseBtn: makeNode('button'),
    setupRefreshBtn: makeNode('button'),
  };
  const winListeners = {};
  const ls = new Map([['voxelvision.model-ready-v1', JSON.stringify({ m1: { readyAt: 1700000000000 } })]]);
  const statuses = [];
  const alerts = [];
  let statusResponse = {
    ok: true,
    canInstall: true,
    recommendedReady: false,
    components: {
      runtime: { label: 'Runtime', ready: true, message: 'OK', action: 'runtime' },
      nuvio: { label: 'Nuvio', ready: false, message: 'Missing', action: 'nuvio' },
      voxelvision: { label: 'Voxel', ready: null, message: 'Optional' },
      voxelYoutube: { label: 'YT', ready: false, message: 'Needs setup', action: 'voxelYoutube' },
      browserModels: { models: [{ key: 'm1', name: 'Model One' }, { key: 'm2', name: 'Model Two', optional: true }] },
    },
  };
  let installOk = true;

  const sandbox = {
    window: {
      addEventListener: (ev, fn) => { winListeners[ev] = fn; },
    },
    document: { createElement: (t) => makeNode(t) },
    localStorage: { getItem: (k) => ls.get(k) ?? null },
    $: (id) => nodes[id],
    apiUrl: (u) => `http://127.0.0.1:4123${u}`,
    setStatus: (s) => statuses.push(s),
    alert: (m) => alerts.push(m),
    fetch: async (url) => {
      if (url.includes('/api/setup/status')) {
        return { ok: statusResponse.ok, status: statusResponse.ok ? 200 : 503, json: async () => statusResponse };
      }
      if (url.includes('/api/setup/install')) {
        if (!installOk) return { ok: false, status: 500, json: async () => ({ error: 'disk full' }) };
        return { ok: true, status: 200, json: async () => ({ ...statusResponse, recommendedReady: true, message: 'Installed!' }) };
      }
      return { ok: false, status: 404, json: async () => ({}) };
    },
    Date, JSON, Boolean, String, Object, Array, Error, Promise,
  };
  const full = path.join(ROOT, 'tools/WatchFusion/public/client/setup-health.js');
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(full, 'utf8'), sandbox, { filename: full });

  const api = sandbox.window.watchFusionSetupHealth;
  api.open();
  await new Promise((r) => setImmediate(r));
  assert.equal(nodes.setupPanel.hidden, false);
  assert.equal(nodes.setupHealthGrid.children.length, 6);
  assert.equal(nodes.setupInstallAllBtn.hidden, false);
  assert.match(nodes.setupHealthSummary.textContent, /installed or repaired/);

  // Clicking a component install button invokes runSetupInstall and updates status.
  nodes.setupHealthGrid.emit('click', { target: { closest: () => ({ dataset: { setupInstall: 'nuvio' } }) } });
  await new Promise((r) => setImmediate(r));
  await new Promise((r) => setImmediate(r));
  assert.ok(statuses.includes('Installed!'));

  // Install error surfaces status and alert cleanly.
  installOk = false;
  await api.install('all');
  assert.ok(alerts.includes('disk full'));

  // Non-installable / installing / recommendedReady / fetch-error summary branches.
  statusResponse = { ok: true, canInstall: false, localRequest: true, components: {} };
  await api.refresh();
  assert.match(nodes.setupHealthSummary.textContent, /require Windows/);

  statusResponse = { ok: true, canInstall: false, localRequest: false, components: {} };
  await api.refresh();
  assert.match(nodes.setupHealthSummary.textContent, /host-machine only/);

  statusResponse = { ok: true, canInstall: true, installing: 'nuvio', components: {} };
  await api.refresh();
  assert.match(nodes.setupHealthSummary.textContent, /Installing nuvio/);

  statusResponse = { ok: false, error: 'backend down' };
  const errRes = await api.refresh();
  assert.equal(errRes.ok, false);

  winListeners.storage({ key: 'voxelvision.model-ready-v1' });
  nodes.setupCloseBtn.emit('click');
  assert.equal(nodes.setupPanel.hidden, true);
});
