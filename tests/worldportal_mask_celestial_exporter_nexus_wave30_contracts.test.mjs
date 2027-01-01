import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';

import { buildLandMask, cleanLandMask, analyzeLandMask } from '../tools/World-Book/tools/World-Portal/assets/js/heightmap/mask-processor.js';
import { createCelestialManager } from '../tools/World-Book/tools/World-Portal/assets/js/ui/celestial-manager.js';
import { createEveContextBundle } from '../tools/World-Book/tools/World-Portal/assets/js/eve/eve-context-exporter.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, '..');
const require = createRequire(import.meta.url);
const taskRunner = require(path.join(ROOT, 'tools/Nexus-Browser/scripts/task-completion-runner.js'));

function makeNode(tag = 'div', id = '') {
  const ls = new Map();
  return {
    tagName: tag.toUpperCase(), id, className: '', textContent: '', value: '', checked: false,
    disabled: false, hidden: false, dataset: {}, style: {}, children: [],
    setAttribute() {},
    append(...items) { this.children.push(...items); },
    appendChild(c) { this.children.push(c); return c; },
    replaceChildren(...items) { this.children = [...items]; },
    insertAdjacentElement(_p, el) { return el; },
    remove() {},
    select() {},
    addEventListener(t, fn) { if (!ls.has(t)) ls.set(t, []); ls.get(t).push(fn); },
    dispatchEvent(ev) { for (const fn of ls.get(ev.type) || []) fn(ev); },
    async fire(t, ev = {}) { for (const fn of ls.get(t) || []) await fn({ target: this, ...ev }); },
  };
}

test('world-portal mask-processor: buildLandMask, cleanLandMask (islands, largest, holes, smooth), analyzeLandMask', () => {
  const w = 10, h = 10;
  const rgba = new Uint8ClampedArray(w * h * 4);
  for (let y = 0; y < h; y += 1) {
    for (let x = 0; x < w; x += 1) {
      const i = (y * w + x) * 4;
      const inContinent = x >= 2 && x <= 7 && y >= 2 && y <= 7 && !(x === 4 && y === 4);
      const isTinyIsland = x === 0 && y === 5;
      if (inContinent || isTinyIsland) {
        rgba[i] = 100; rgba[i + 1] = 170; rgba[i + 2] = 60; rgba[i + 3] = 255;
      } else {
        rgba[i] = 0; rgba[i + 1] = 80; rgba[i + 2] = 130; rgba[i + 3] = 255;
      }
    }
  }

  const mask = buildLandMask(rgba, w, h, { oceanColor: [0, 80, 130], tolerance: 15, sampleX: 0, sampleY: 0 });
  const rawStats = analyzeLandMask(mask, w, h, 5);
  assert.equal(rawStats.landmassCount, 2);
  assert.equal(rawStats.tinyIslandCount, 1);

  const inverted = buildLandMask(rgba, w, h, { oceanColor: [0, 80, 130], tolerance: 15, connectedOnly: false, invertMask: true });
  assert.ok(analyzeLandMask(inverted, w, h).landPixels > 50);

  // Clean removes tiny island, keeps largest, fills 1-pixel interior lake, smooths 1 pass
  const cleaned = cleanLandMask(mask, w, h, { minimumIslandArea: 2, keepLargestLandmass: true, maximumHoleArea: 4, smoothPasses: 1 });
  const cleanStats = analyzeLandMask(cleaned, w, h, 5);
  assert.equal(cleanStats.landmassCount, 1);
  assert.equal(cleanStats.tinyIslandCount, 0);
  assert.equal(cleaned[4 * w + 4], 1);
});

test('world-portal celestial-manager: add, edit, select, remove, world-switch event and destroy', () => {
  const prev = { window: globalThis.window, document: globalThis.document, CustomEvent: globalThis.CustomEvent };
  const winListeners = new Map();
  const els = new Map();
  for (const id of [
    'celestialBodySelect', 'celestialKind', 'celestialName', 'celestialRadius',
    'celestialOrbitRadius', 'celestialOrbitSpeed', 'celestialInclination',
    'celestialColor', 'celestialVisible', 'addCelestialBody', 'removeCelestialBody', 'celestialSummary',
  ]) els.set(id, makeNode('input', id));
  els.get('celestialKind').value = 'ring';

  globalThis.CustomEvent = class { constructor(type, init = {}) { this.type = type; this.detail = init.detail; } };
  globalThis.window = {
    addEventListener(t, fn) { if (!winListeners.has(t)) winListeners.set(t, []); winListeners.get(t).push(fn); },
    removeEventListener(t, fn) { if (winListeners.has(t)) winListeners.set(t, winListeners.get(t).filter((x) => x !== fn)); },
    dispatchEvent(ev) { for (const fn of winListeners.get(ev.type) || []) fn(ev); },
  };
  globalThis.document = {
    getElementById: (id) => els.get(id) || null,
    createElement: (tag) => makeNode(tag),
  };

  try {
    const world = { id: 'w1', metadata: { celestialBodies: [] } };
    const applied = [];
    const autosaves = [];
    const mgr = createCelestialManager({
      portal: { activeWorldId: 'w1', getActiveRecord: () => world, getActiveWorld: () => world },
      sceneApi: { setCelestialBodies: (b) => applied.push(b.length) },
      autosave: { schedule: (r) => autosaves.push(r) },
    });

    // Add a ring body, edit its properties, select it, switch world, remove it
    const initialCount = world.metadata.celestialBodies.length;
    els.get('celestialKind').value = 'ring';
    els.get('addCelestialBody').fire('click');
    assert.equal(world.metadata.celestialBodies.length, initialCount + 1);
    assert.match(els.get('celestialSummary').textContent, /1 ring system/);

    els.get('celestialName').value = 'Saturn Ring';
    els.get('celestialRadius').value = '1.8';
    els.get('celestialName').fire('change');
    assert.equal(world.metadata.celestialBodies.at(-1).name, 'Saturn Ring');

    els.get('celestialBodySelect').value = world.metadata.celestialBodies.at(-1).id;
    els.get('celestialBodySelect').fire('change');

    for (const fn of winListeners.get('world-portal-state-change') || []) fn({ detail: { key: 'activeWorldId' } });
    els.get('removeCelestialBody').fire('click');
    assert.equal(world.metadata.celestialBodies.length, initialCount);
    mgr.destroy();
    assert.ok(autosaves.includes('Orbital object added') && autosaves.includes('Orbital object removed'));
  } finally {
    globalThis.window = prev.window;
    globalThis.document = prev.document;
    globalThis.CustomEvent = prev.CustomEvent;
  }
});

test('world-portal eve-context-exporter: createEveContextBundle builds validated agent-ready ZIP', async () => {
  const prev = { document: globalThis.document, createImageBitmap: globalThis.createImageBitmap, fetch: globalThis.fetch };
  const fakeBlob = new Blob([new Uint8Array(4 * 4 * 4).fill(200)], { type: 'image/png' });
  globalThis.createImageBitmap = async () => ({ width: 4, height: 4, close() {} });
  globalThis.document = {
    createElement() {
      return {
        width: 4, height: 4,
        getContext: () => ({ drawImage() {}, getImageData: () => ({ data: new Uint8ClampedArray(4 * 4 * 4) }) }),
        toBlob: (cb) => cb(new Blob([new Uint8Array([1, 2, 3])], { type: 'image/png' })),
      };
    },
  };
  globalThis.fetch = async (url) => {
    const p = typeof url === 'string' && url.startsWith('file://') ? fileURLToPath(url) : (url instanceof URL && url.protocol === 'file:' ? fileURLToPath(url) : null);
    if (p && fs.existsSync(p)) {
      const text = fs.readFileSync(p, 'utf8');
      return { ok: true, status: 200, text: async () => text, arrayBuffer: async () => Buffer.from(text) };
    }
    return { ok: false, status: 404, text: async () => '' };
  };

  try {
    const record = {
      id: 'world-w30', name: 'Terra Nova', builtin: false, schemaVersion: 6,
      surface: { textureName: 'base.png', width: 4, height: 4, projection: 'equirectangular' },
      metadata: { continents: [{ id: 'c1' }], countriesByContinent: { c1: [{ code: 'AA' }] }, countryRecords: {}, celestialBodies: [] },
      assets: {
        canonical: { visualLayerId: 'L1', maskLayerId: 'L2' },
        layers: [
          { id: 'L1', name: 'Visual', type: 'visual-map', width: 4, height: 4, blob: fakeBlob, filename: 'v.png', mimeType: 'image/png', byteSize: 64, checksum: 'c1' },
          { id: 'L2', name: 'Mask', type: 'binary-land-mask', width: 4, height: 4, blob: fakeBlob, filename: 'm.png', mimeType: 'image/png', byteSize: 64, checksum: 'c2' },
        ],
        analysisSessions: [{ id: 'S1', name: 'Run 1' }],
        refinementPasses: [],
      },
    };
    const mission = { id: 'M1', name: 'Coast Pass', stage: 'review', baseline: { visualLayerId: 'L1', maskLayerId: 'L2' }, importedSessionIds: ['S1'] };
    const progressMarks = [];
    const res = await createEveContextBundle({
      record, state: { zoom: 1 },
      engine: { analyze: async () => ({ landPixels: 8, width: 4, height: 4 }) },
      includeFullResolution: true, includeAgentSkill: true, accuracyProfileId: 'balanced',
      mission, selectedLayerIds: ['L1'],
      onProgress: (p, l) => progressMarks.push([p, l]),
    });
    assert.equal(res.manifest.packageValidation.valid, true);
    assert.ok(res.entries >= 15);
    assert.ok(res.blob.size > 0);
    assert.ok(progressMarks.length > 0);
  } finally {
    globalThis.document = prev.document;
    globalThis.createImageBitmap = prev.createImageBitmap;
    globalThis.fetch = prev.fetch;
  }
});

test('nexus terminal-relay-ui & task-completion-runner contracts', async () => {
  // 1. terminal-relay-ui.js
  const uiCode = fs.readFileSync(path.join(ROOT, 'tools/Nexus-Browser/public/terminal-relay-ui.js'), 'utf8');
  const docListeners = new Map();
  const nodes = {
    '#terminalRelayPanel': makeNode('section', 'terminalRelayPanel'),
    '#terminalRelayStatus': makeNode('div', 'terminalRelayStatus'),
    '#appTargetStatus': makeNode('div', 'appTargetStatus'),
    '#targetClassSelect': makeNode('select', 'targetClassSelect'),
    '#terminalRelayRefresh': makeNode('button', 'terminalRelayRefresh'),
    '#terminalRelayProvider': makeNode('span', 'terminalRelayProvider'),
    '#terminalRelayLastRun': makeNode('span', 'terminalRelayLastRun'),
    '#terminalRelayLastRelay': makeNode('span', 'terminalRelayLastRelay'),
    '#terminalRelayLastPath': makeNode('span', 'terminalRelayLastPath'),
  };
  const cmdBtn = makeNode('button');
  cmdBtn.dataset.terminalCommand = 'standard';
  nodes['#terminalRelayPanel'].querySelectorAll = () => [cmdBtn];
  let traceNode = null;
  let snapshot = {
    available: true,
    branch: 'eve/nexus-machine-spaces',
    counts: { pass: 3, fail: 0 },
    relay: { status: 'OK' },
    progress: {
      active: true, targetClassId: 'app-origin', targetId: 't1', providerName: 'ChatGPT',
      step: 2, totalSteps: 5, label: 'Waiting', etaKind: 'estimate', etaMs: 120000,
      startedAt: new Date(Date.now() - 65000).toISOString(), replyChars: 42, detail: 'streaming',
    },
  };
  const copied = [];

  const ctx = {
    document: {
      body: makeNode('body'),
      querySelector: (sel) => (sel === '#terminalRelayTrace' ? traceNode : nodes[sel] || null),
      createElement: (tag) => {
        const el = makeNode(tag);
        if (tag === 'div') traceNode = el;
        return el;
      },
      execCommand: () => true,
      addEventListener(t, fn) { if (!docListeners.has(t)) docListeners.set(t, []); docListeners.get(t).push(fn); },
    },
    navigator: { clipboard: { writeText: async (txt) => copied.push(txt) } },
    fetch: async () => ({ ok: true, json: async () => snapshot }),
    MutationObserver: class { observe() {} },
    Event: class { constructor(type) { this.type = type; } },
    Date, Math, Number, String, setTimeout: () => 1, setInterval: () => 2,
  };
  vm.runInNewContext(uiCode, ctx, { filename: 'terminal-relay-ui.js' });
  for (const fn of docListeners.get('DOMContentLoaded') || []) fn();
  await new Promise((r) => setTimeout(r, 15));
  assert.equal(nodes['#terminalRelayPanel'].dataset.ready, 'true');
  assert.match(traceNode.textContent, /\[2\/5\] Waiting/);
  await cmdBtn.fire('click');
  assert.equal(copied[0], 'npm run relay:dev');

  snapshot = { available: false, progress: { active: false, status: 'COMPLETE', etaKind: 'provider', updatedAt: new Date().toISOString() } };
  await nodes['#terminalRelayRefresh'].fire('click');
  await new Promise((r) => setTimeout(r, 15));
  assert.equal(nodes['#terminalRelayLastRun'].textContent, 'Never');

  // 2. task-completion-runner.js pure & isolated contracts
  const parsed = taskRunner.options(['start', '--agy-pid', '42', '--room', 'r1']);
  assert.equal(parsed.mode, 'start');
  assert.equal(parsed.opts['agy-pid'], '42');
  assert.throws(() => taskRunner.options(['start', 'bad']), /Expected --name/);
  assert.equal(taskRunner.source({ 'agy-pid': '42' }).targetId, 'local:antigravity-existing:42');
  assert.throws(() => taskRunner.source({ 'agy-pid': '0' }), /Require --agy-pid/);
  assert.throws(() => taskRunner.exactSource({}), /Require exact --room/);
  assert.throws(() => taskRunner.exactSource({ room: 'r', requester: 'u', sha: 'short', branch: 'b' }), /Require --sha/);
  assert.ok(taskRunner.stageCommand(taskRunner.STAGES[0]).cmd);
  const resDoc = taskRunner.signedResult({ id: 'j1', taskId: 't1', expectedHead: 'a'.repeat(40), token: 'tok' }, 'success', [], 'ok');
  assert.equal(resDoc.logs.length, taskRunner.STAGES.length);
  await assert.rejects(() => taskRunner.main(['unknown']), /Usage:/);

  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'tcr-w30-'));
  try {
    const stg = await taskRunner.runStage({ name: 'noop', args: ['-v'], cwd: tmpDir, file: 'noop.log' }, tmpDir);
    assert.equal(stg.name, 'noop');
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});
