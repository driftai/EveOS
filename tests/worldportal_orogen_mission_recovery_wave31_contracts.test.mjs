'use strict';

import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

function makeElement(tag = 'div', id = '') {
  const listeners = new Map();
  const classes = new Set();
  const attrs = new Map();
  let _innerHTML = '';
  const el = {
    tagName: tag.toUpperCase(), id, className: '', textContent: '', value: '',
    get innerHTML() { return _innerHTML; },
    set innerHTML(html) {
      _innerHTML = String(html ?? '');
      el.children = [];
      for (const m of _innerHTML.matchAll(/<([a-z0-9-]+)([^>]*)>/gi)) {
        const attrsStr = m[2] || '';
        const idM = attrsStr.match(/\bid="([^"]+)"/i);
        const clsM = attrsStr.match(/\bclass="([^"]+)"/i);
        if (idM || clsM) {
          const child = makeElement(m[1], idM ? idM[1] : '');
          if (clsM) { child.className = clsM[1]; clsM[1].split(/\s+/).forEach((c) => c && child.classList.add(c)); }
          el.appendChild(child);
        }
      }
    },
    hidden: false, disabled: false, checked: false, files: [], dataset: {}, style: {},
    children: [], parentNode: null, options: [],
    classList: {
      add: (...c) => c.forEach((x) => classes.add(x)),
      remove: (...c) => c.forEach((x) => classes.delete(x)),
      toggle: (x, force) => (force === undefined ? (classes.has(x) ? classes.delete(x) : classes.add(x)) : (force ? classes.add(x) : classes.delete(x))),
      contains: (x) => classes.has(x)
    },
    setAttribute: (k, v) => attrs.set(k, String(v)),
    getAttribute: (k) => attrs.get(k) ?? null,
    appendChild(child) { child.parentNode = el; el.children.push(child); return child; },
    append(...nodes) { for (const n of nodes) el.appendChild(n); },
    replaceChildren(...nodes) { el.children = []; el.append(...nodes); },
    remove() { if (el.parentNode) el.parentNode.children = el.parentNode.children.filter((c) => c !== el); el.parentNode = null; },
    addEventListener(type, fn) { if (!listeners.has(type)) listeners.set(type, []); listeners.get(type).push(fn); },
    removeEventListener(type, fn) { if (listeners.has(type)) listeners.set(type, listeners.get(type).filter((f) => f !== fn)); },
    dispatchEvent(evt) {
      const e = typeof evt === 'string' ? { type: evt, target: el } : { target: el, ...evt };
      for (const fn of listeners.get(e.type) || []) fn(e);
      return true;
    },
    click() { el._clicked = (el._clicked || 0) + 1; return el.dispatchEvent({ type: 'click', target: el }); },
    showModal() { el._open = true; },
    close() { el._open = false; },
    querySelectorAll(sel) {
      const out = [];
      const tags = sel.split(',').map((s) => s.trim().toUpperCase());
      const walk = (node) => {
        for (const c of node.children || []) {
          if (tags.includes(c.tagName)) out.push(c);
          walk(c);
        }
      };
      walk(el);
      return out;
    },
    querySelector(sel) {
      if (sel.startsWith('#')) return byIdInTree(el, sel.slice(1));
      if (sel.startsWith('.')) {
        const cls = sel.slice(1);
        const queue = [...el.children];
        while (queue.length) {
          const cur = queue.shift();
          if (cur.className.split(/\s+/).includes(cls) || cur.classList.contains(cls)) return cur;
          queue.push(...(cur.children || []));
        }
      }
      return null;
    }
  };
  return el;
}

function byIdInTree(root, id) {
  for (const c of root.children || []) {
    if (c.id === id) return c;
    const hit = byIdInTree(c, id);
    if (hit) return hit;
  }
  return null;
}

function installFakeDom() {
  const byId = new Map();
  const winListeners = new Map();
  const body = makeElement('body');
  const prevDoc = globalThis.document;
  const prevWin = globalThis.window;
  const prevCE = globalThis.CustomEvent;
  const prevBlob = globalThis.Blob;

  const doc = {
    body,
    createElement(tag) { return makeElement(tag); },
    getElementById(id) { return byId.get(id) || byIdInTree(body, id) || null; },
    register(id, tag = 'div') { const e = makeElement(tag, id); byId.set(id, e); body.appendChild(e); return e; }
  };
  const win = {
    addEventListener(type, fn) { if (!winListeners.has(type)) winListeners.set(type, []); winListeners.get(type).push(fn); },
    removeEventListener(type, fn) { if (winListeners.has(type)) winListeners.set(type, winListeners.get(type).filter((f) => f !== fn)); },
    dispatchEvent(evt) { for (const fn of winListeners.get(evt.type) || []) fn(evt); return true; }
  };
  globalThis.document = doc;
  globalThis.window = win;
  globalThis.CustomEvent = class CustomEvent { constructor(type, init = {}) { this.type = type; this.detail = init.detail; } };
  return {
    doc, win,
    restore() {
      globalThis.document = prevDoc;
      globalThis.window = prevWin;
      globalThis.CustomEvent = prevCE;
      globalThis.Blob = prevBlob;
    }
  };
}

test('world-portal orogen-handoff-controller: send, sync revision, importReturned, receiveForgeHeightmap & guards', async () => {
  const { createOrogenHandoffController } = await import(
    '../tools/World-Book/tools/World-Portal/assets/js/outer/orogen-handoff-controller.js'
  );
  const { createLayerRecord, ensureLayerAssets } = await import(
    '../tools/World-Book/tools/World-Portal/assets/js/world/world-layer-store.js'
  );
  const addLayer = (rec, opts) => { const l = createLayerRecord(opts); ensureLayerAssets(rec).layers.push(l); return l; };

  const blob = new Blob([new Uint8Array([1, 2, 3, 4])], { type: 'image/png' });
  const record = { id: 'w-1', name: 'Aethelgard', metadata: {}, surface: {} };
  const maskLayer = addLayer(record, { id: 'mask-1', name: 'Mask', type: 'binary-land-mask', width: 64, height: 32, blob });
  const hmLayer = addLayer(record, { id: 'hm-1', name: 'HM', type: 'procedural-heightmap', width: 64, height: 32, blob });
  addLayer(record, { id: 'hm-final', name: 'Final HM', type: 'orogen-land-heightmap', width: 64, height: 32, blob });

  const tool = { id: 'orogen', name: 'World Orogen', commit: 'a'.repeat(40), entry: '/orogen/', available: true };
  let syncing = true;
  let frameCtx = null;
  let frameReloads = 0;
  let generation = 1;
  const statuses = [], openedTools = [], stages = [], downloads = [], flushes = [], openedPorts = [];
  const view = { downloadFiles: { checked: true }, sentFile: { textContent: '' } };

  const ctrl = createOrogenHandoffController({
    portal: { activeWorldId: 'w-1', getActiveRecord: () => record },
    orogenLab: {
      async exportInputSet(opts) {
        opts.assertCurrent();
        return { finalHeightmapLayerId: 'hm-final', files: { heightmap: { filename: 'aethelgard.png', sha256: 'abc', width: 64, height: 32 } } };
      },
      async finalizeInput() {
        return { generatedOutputLayerIds: { heightmapLayerId: 'hm-final' }, files: { heightmap: { filename: 'aethelgard-fin.png' } } };
      },
      async importSessionFiles(files, opts) {
        assert.equal(opts.expectedWorldId, 'w-1');
        assert.equal(opts.isWorldCurrent('w-1'), true);
        return { session: { id: 'sess-1' }, layers: [{ id: 'ret-1' }] };
      }
    },
    autosave: { async flush(msg) { flushes.push(msg); } },
    sync: {
      isSyncing: () => syncing,
      getFrameContext: () => frameCtx,
      async enable(_b, meta) {
        frameCtx = { worldKey: meta.worldKey, handoffId: meta.handoffId, revision: 7 };
        return { syncing: true, syncToken: 'tok-1', worldKey: meta.worldKey, handoffId: meta.handoffId, toolId: tool.id, sourceCommit: tool.commit, revision: 7 };
      }
    },
    frame: { getState: () => ({ attached: true }), reload: () => { frameReloads += 1; } },
    view,
    getTool: () => tool,
    getPair: () => ({ ready: true, mask: maskLayer, heightmap: hmLayer }),
    downloadJson: (data, fname) => downloads.push({ data, fname }),
    setStatus: (s) => statuses.push(s),
    onBusyChange: () => {},
    openTool: (entry) => openedTools.push(entry),
    markStage: (s) => stages.push(s),
    openPort: (id) => openedPorts.push(id),
    getWorldGeneration: () => generation
  });

  // 1. Send with sync + download
  const sent = await ctrl.send();
  assert.ok(sent && sent.handoff.handoffId);
  assert.equal(view.sentFile.textContent, 'aethelgard.png');
  assert.equal(frameReloads, 1);
  assert.equal(downloads.length, 1);
  assert.equal(downloads[0].fname, 'aethelgard.orogen-handoff.json');
  assert.equal(openedTools[0], '/orogen/');
  assert.equal(stages[0], 'work');
  assert.equal(ctrl.getBlob('w-1'), blob);
  assert.ok(ctrl.getHandoff('w-1'));

  // 2. bindCurrentRevision updates persisted handoff revision
  frameCtx = { worldKey: 'w-1', handoffId: sent.handoff.handoffId, revision: 9 };
  const rebound = await ctrl.bindCurrentRevision('w-1', generation);
  assert.equal(rebound.bridge.worldRevision, 9);

  // 3. importReturned binds provenance and imports session files
  const imported = await ctrl.importReturned([{ name: 'out.png' }]);
  assert.equal(imported.session.id, 'sess-1');
  assert.match(statuses.at(-1), /Imported 1 file/);

  // 4. Send without sync (finalizeInput path)
  syncing = false;
  const sentNoSync = await ctrl.send({ openTab: true, download: false });
  assert.ok(sentNoSync);
  assert.match(statuses.at(-1), /World sync is off/);

  // 5. receiveForgeHeightmap validates world mismatch & succeeds on match
  await assert.rejects(() => ctrl.receiveForgeHeightmap({ worldId: 'other', blob, width: 64, height: 32 }), /different world/);
  const forgeRes = await ctrl.receiveForgeHeightmap({ worldId: 'w-1', blob, width: 64, height: 32, settings: { seed: 4 } });
  assert.equal(forgeRes.synced, true);
  assert.equal(openedPorts[0], 'orogen');
  assert.equal(ctrl.isBusy(), false);
  assert.ok(ensureLayerAssets(record).orogen.handoffs.length >= 2);
});

test('world-portal refinement-mission-controller: lifecycle create, export, import, eve plan, candidate & rollback', async () => {
  const dom = installFakeDom();
  try {
    dom.doc.register('openRefinementMission', 'button');
    dom.doc.register('refinementMissionSummary', 'div');

    const { createRefinementMissionMode } = await import(
      '../tools/World-Book/tools/World-Portal/assets/js/mission/refinement-mission-controller.js'
    );
    const { createLayerRecord, ensureLayerAssets } = await import('../tools/World-Book/tools/World-Portal/assets/js/world/world-layer-store.js');
    const addLayer = (rec, opts) => { const l = createLayerRecord(opts); ensureLayerAssets(rec).layers.push(l); return l; };
    const { WORLD_PORTAL_STATE_EVENT } = await import('../tools/World-Book/tools/World-Portal/assets/js/world/world-events.js');
    const blob = new Blob([new Uint8Array([9, 8, 7])], { type: 'image/png' });
    const record = { id: 'w-m1', name: 'Terra Nova', builtin: false, metadata: {}, surface: {} };
    addLayer(record, { id: 'm-1', name: 'Canonical Mask', type: 'binary-land-mask', width: 32, height: 16, blob });
    addLayer(record, { id: 'h-1', name: 'Canonical HM', type: 'procedural-heightmap', width: 32, height: 16, blob });
    addLayer(record, { id: 'v-1', name: 'Visual', type: 'visual-map', width: 32, height: 16, blob });
    const assets = ensureLayerAssets(record);
    assets.canonical = { maskLayerId: 'm-1', heightmapLayerId: 'h-1', visualLayerId: 'v-1' };

    const flushes = [], schedules = [];
    let validatedPlan = false, eveOpened = 0, surfaceUpdates = 0, selectedCands = [];
    const mode = createRefinementMissionMode({
      portal: {
        activeWorldId: 'w-m1', getActiveRecord: () => record,
        getActiveWorld: () => ({ id: 'w-m1', name: 'Terra Nova', builtin: false }),
        getActiveSurface: () => ({ textureBlob: record.surface.textureBlob })
      },
      sceneApi: { async setWorldSurface() { surfaceUpdates += 1; } },
      autosave: { async flush(m) { flushes.push(m); }, schedule(m) { schedules.push(m); } },
      heightmapForge: { open() {} },
      orogenLab: {
        engine: {
          async analyze() { return { relief: 120, maximumElevation: 240 }; },
          async compareAnalysis() { return { intersectionOverUnion: 0.91, pixelAgreement: 0.95, correlation: 0.94, meanAbsoluteError: 1.5 }; }
        },
        open() {}, selectLayers() {},
        async exportInputSet() {
          return { generatedOutputLayerIds: { maskLayerId: 'm-1', heightmapLayerId: 'h-1' }, files: { mask: { sha256: 'ms', width: 32, height: 16 }, heightmap: { sha256: 'hs', width: 32, height: 16 } } };
        },
        async importSessionFiles(files, opts) {
          const retMask = addLayer(record, { id: 'ret-m', name: 'mask', type: 'orogen-land-mask', width: 32, height: 16, blob, sessionId: 's-1', role: 'land-mask' });
          const session = { id: 's-1', name: opts.name, status: 'imported', layerIds: ['ret-m'] };
          assets.analysisSessions.push(session);
          return { session, layers: [retMask] };
        }
      },
      eveGuided: {
        setAccuracy() {}, open() { eveOpened += 1; }, hasValidatedPlan: () => validatedPlan,
        async exportContext() { return { manifest: { contextHash: 'ctx-1', exportedAt: '2026-01-01T00:00:00Z', accuracyProfile: 'balanced' } }; },
        async applyPlan() { return { paused: false }; }
      },
      missionOrchestrator: { async selectCandidate(payload) { selectedCands.push(payload); } }
    });

    mode.open();
    const created = await mode.createMission();
    assert.ok(created && created.id);
    const exp = await mode.exportBaseline();
    assert.ok(exp.files.mask.sha256 === 'ms');

    // Import Orogen results & ask Eve
    const imp = await mode.importResults([{ name: 'run1_land_mask.png' }]);
    assert.equal(imp.length, 1);
    const eveRes = await mode.askEve();
    assert.equal(eveRes.manifest.contextHash, 'ctx-1');

    // Dispatch Eve plan lifecycle events
    dom.win.dispatchEvent(new CustomEvent(WORLD_PORTAL_STATE_EVENT, {
      detail: { key: 'evePlanReviewed', validation: { valid: true, requiresConfirmation: false }, plan: { title: 'Tune Coast', summary: 'Refine' } }
    }));
    dom.win.dispatchEvent(new CustomEvent(WORLD_PORTAL_STATE_EVENT, {
      detail: { key: 'evePlanPaused', result: { pendingDecision: { id: 'dec-1' } } }
    }));
    dom.win.dispatchEvent(new CustomEvent(WORLD_PORTAL_STATE_EVENT, {
      detail: { key: 'evePlanApplied', execution: { id: 'exec-1' } }
    }));
    assert.ok(mode.getActiveMission().latestExecution.id === 'exec-1');
    assert.ok(schedules.length >= 3);
    assert.ok(flushes.length >= 4);
    mode.close();
  } finally {
    dom.restore();
  }
});

test('world-book app recovery.js: portable snapshot, full backup, ZIP inspect/restore & JSON import flows', async () => {
  const byId = new Map();
  const body = makeElement('body');
  const ids = [
    'export-btn', 'import-btn', 'import-input', 'recovery-center-dialog', 'portable-snapshot-btn',
    'full-recovery-btn', 'choose-recovery-zip-btn', 'recovery-zip-input', 'recovery-inspection-status',
    'recovery-restore-panel', 'recovery-restore-summary', 'recovery-restore-mode', 'recovery-destination-path',
    'recovery-destination-row', 'recovery-conflict-policy', 'recovery-conflict-row',
    'confirm-recovery-restore-btn', 'json-import-dialog', 'json-import-summary', 'json-import-mode',
    'confirm-json-import-btn'
  ];
  for (const id of ids) {
    const el = makeElement(id.includes('btn') ? 'button' : 'div', id);
    byId.set(id, el);
  }
  byId.get('recovery-restore-mode').value = 'everything';
  byId.get('recovery-conflict-policy').value = 'rename';

  const statuses = [], alerts = [], downloads = [];
  let reloaded = 0, saved = 0;
  const win = {
    alert: (m) => alerts.push(m),
    confirm: () => true,
    WorldBook: {
      escapeHTML: (s) => String(s ?? ''),
      AppBridge: {
        setStatus: (s) => statuses.push(s),
        saveStateNow: async () => { saved += 1; },
        reloadAfterRestore: async () => { reloaded += 1; }
      },
      API: {
        exportSnapshot: async () => ({ blob: new Blob(['snap']), filename: 'snap.json' }),
        exportRecoveryBackup: async () => ({ blob: new Blob(['zip']), filename: 'rec.zip' }),
        inspectRecoveryBackup: async (file) => {
          if (file.fail) throw new Error('corrupt zip');
          return {
            uploadId: 'up-1',
            inspection: {
              integrityOk: !file.badIntegrity,
              verifiedFiles: 12,
              skipped: file.skipped || [],
              failures: file.badIntegrity ? ['bad sha'] : [],
              project: { title: 'Atlas' },
              createdAt: '2026-01-01T00:00:00Z',
              workspace: { fileCount: 12, totalBytes: 4096 },
              originalWorkspacePath: 'C:/Worlds/Atlas/'
            }
          };
        },
        restoreRecoveryBackup: async (req) => ({ message: 'Restored ok', destinationPath: req.destinationPath }),
        importSnapshot: async (_json, mode) => ({ message: `Imported ${mode}` })
      }
    }
  };
  const doc = {
    body,
    getElementById: (id) => byId.get(id) || null,
    createElement: (tag) => {
      const e = makeElement(tag);
      e.click = () => downloads.push({ href: e.href, download: e.download });
      return e;
    }
  };
  const abs = path.join(ROOT, 'tools/World-Book/app/assets/js/recovery.js');
  const ctx = vm.createContext({
    window: win, document: doc,
    URL: { createObjectURL: () => 'blob:mock', revokeObjectURL: () => {} },
    setTimeout: (fn) => { fn(); return 1; },
    clearTimeout: () => {}
  });
  ctx.globalThis = ctx;
  vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });

  // Open dialog + portable + full backup
  byId.get('export-btn').click();
  assert.equal(byId.get('recovery-center-dialog')._open, true);
  byId.get('portable-snapshot-btn').click();
  await new Promise((r) => setImmediate(r));
  byId.get('full-recovery-btn').click();
  await new Promise((r) => setImmediate(r));
  assert.equal(saved, 2);
  assert.equal(downloads.length, 2);

  // Inspect valid ZIP + restore
  byId.get('recovery-zip-input').files = [{ name: 'ok.zip' }];
  byId.get('recovery-zip-input').dispatchEvent('change');
  await new Promise((r) => setImmediate(r));
  assert.equal(byId.get('recovery-restore-panel').hidden, false);
  assert.match(byId.get('recovery-destination-path').value, /Atlas-Recovered-/);
  byId.get('confirm-recovery-restore-btn').click();
  await new Promise((r) => setImmediate(r));
  assert.equal(reloaded, 1);

  // Inspect bad integrity + failure paths + mode toggle
  byId.get('recovery-restore-mode').value = 'worldbook';
  byId.get('recovery-restore-mode').dispatchEvent('change');
  assert.equal(byId.get('recovery-destination-row').hidden, true);
  byId.get('recovery-zip-input').files = [{ name: 'bad.zip', badIntegrity: true }];
  byId.get('recovery-zip-input').dispatchEvent('change');
  await new Promise((r) => setImmediate(r));
  assert.equal(byId.get('recovery-restore-panel').hidden, true);
  byId.get('recovery-zip-input').files = [{ name: 'err.zip', fail: true }];
  byId.get('recovery-zip-input').dispatchEvent('change');
  await new Promise((r) => setImmediate(r));
  assert.match(byId.get('recovery-inspection-status').textContent, /corrupt zip/);

  // JSON import full-snapshot + unknown rejection
  byId.get('import-input').files = [{ text: async () => JSON.stringify({ physicalSnapshot: {}, worldBookState: { project: { title: 'Atlas' } } }) }];
  byId.get('import-input').dispatchEvent('change');
  await new Promise((r) => setImmediate(r));
  assert.equal(byId.get('json-import-dialog')._open, true);
  byId.get('json-import-mode').value = 'archive';
  byId.get('confirm-json-import-btn').click();
  await new Promise((r) => setImmediate(r));
  assert.equal(reloaded, 2);

  byId.get('import-input').files = [{ text: async () => JSON.stringify({ bogus: 1 }) }];
  byId.get('import-input').dispatchEvent('change');
  await new Promise((r) => setImmediate(r));
  assert.ok(alerts.some((m) => /Unrecognized World Book JSON/.test(m)));
});
