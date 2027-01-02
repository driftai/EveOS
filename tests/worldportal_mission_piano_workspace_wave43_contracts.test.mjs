import test from 'node:test';
import assert from 'node:assert/strict';

import { createMissionOrchestrator } from '../tools/World-Book/tools/World-Portal/assets/js/mission/eve-mission-orchestrator.js';
import { setupSheetWorkspace } from '../tools/Piano-Auto-Player/web/sheet_workspace.js';

test('World Portal eve-mission-orchestrator full mission lifecycle, passes, candidates, rollback, and next-input export', async () => {
  const mkBlob = () => new Blob(['img'], { type: 'image/png' });
  const record = {
    id: 'w1',
    surface: { textureBlob: mkBlob(), width: 64, height: 32 },
    assets: {
      canonical: { visualLayerId: 'vis-1', maskLayerId: 'mask-1', heightmapLayerId: 'hm-1' },
      analysisSessions: [{ id: 'sess-1', outputLayerIds: ['mask-2', 'hm-2', 'vis-2', 'clim-1'] }],
      layers: [
        { id: 'vis-1', name: 'V1', type: 'satellite', status: 'canonical', isCanonical: true, width: 64, height: 32, blob: mkBlob() },
        { id: 'mask-1', name: 'M1', type: 'binary-land-mask', status: 'canonical', isCanonical: true, width: 64, height: 32 },
        { id: 'hm-1', name: 'H1', type: 'procedural-heightmap', status: 'canonical', isCanonical: true, width: 64, height: 32 },
        { id: 'mask-2', name: 'M2', type: 'orogen-land-mask', status: 'imported', width: 64, height: 32 },
        { id: 'hm-2', name: 'H2', type: 'orogen-land-heightmap', status: 'imported', width: 64, height: 32 },
        { id: 'vis-2', name: 'V2', type: 'terrain', status: 'imported', width: 64, height: 32 },
        { id: 'clim-1', name: 'C1', type: 'climate', status: 'imported', width: 64, height: 32 },
      ],
    },
  };
  let builtin = true, flushes = 0, surfaceUpdates = 0, candSeq = 0;
  const orch = createMissionOrchestrator({
    portal: {
      getActiveRecord: () => record,
      getActiveWorld: () => ({ id: 'w1', name: 'Gaia', builtin }),
      getActiveSurface: () => record.surface,
    },
    autosave: { flush: async () => { flushes += 1; } },
    sceneApi: { setWorldSurface: async () => { surfaceUpdates += 1; } },
    orogenLab: {
      commands: {
        buildEvidenceNextPass: async ({ settings }) => {
          candSeq += 1;
          const mId = `cand-m-${candSeq}`, hId = `cand-h-${candSeq}`;
          record.assets.layers.push(
            { id: mId, name: mId, type: 'orogen-land-mask', status: 'generated', width: 64, height: 32 },
            { id: hId, name: hId, type: 'orogen-land-heightmap', status: 'generated', width: 64, height: 32 },
          );
          return { generatedMaskLayerId: mId, generatedHeightmapLayerId: hId, refinementPassId: `rp-${candSeq}`, settings };
        },
      },
      engine: {
        compareMaskRasters: async () => ({ landRatioDelta: 0.01, coastlineIoU: 0.94 }),
        compareHeightRasters: async () => ({ rmsDelta: 0.02, peakRetention: 0.95 }),
      },
      finalizeInput: async ({ maskLayerId, heightmapLayerId }) => ({
        finalMaskLayerId: maskLayerId, finalHeightmapLayerId: heightmapLayerId,
        width: 64, height: 32, settings: { coastFloor: 18 }, validation: { ok: true },
      }),
      exportInputSet: async ({ heightmapLayerId }) => ({
        generatedOutputLayerIds: { heightmapLayerId },
      }),
    },
  });

  // Refuses built-in Earth without allowBuiltin
  await assert.rejects(() => orch.ensure({ name: 'Test' }), /built-in Earth/);
  builtin = false;

  const ensured = await orch.ensure({ name: 'Coastline Mission', idempotencyKey: 'k1', baseline: { visualLayerId: 'vis-1', maskLayerId: 'mask-1', heightmapLayerId: 'hm-1' } });
  assert.equal(ensured.created, true);
  assert.equal(orch.getActiveMission().id, ensured.missionId);

  const attached = await orch.attachBaseline({ visualLayerId: 'vis-1', maskLayerId: 'mask-1', heightmapLayerId: 'hm-1' });
  assert.equal(attached.baseline.maskLayerId, 'mask-1');
  await orch.setAccuracy({ profile: 'high' });
  await orch.setActive({ missionId: ensured.missionId });
  const pass = await orch.startPass({ name: 'Pass 2' });
  assert.ok(pass.passId);
  await orch.attachOrogenSession({ sessionId: 'sess-1' });
  await orch.setStage({ stage: 'eve-context-ready' });
  await orch.advance({});
  await orch.saveCheckpoint({ reason: 'Manual cp' });
  await assert.rejects(() => orch.setStage({ stage: 'invalid-stage' }), /Unknown mission stage/);
  await assert.rejects(() => orch.attachOrogenSession({ sessionId: 'nope' }), /unavailable/);

  const prereq = await orch.repairPrerequisites({ apply: false });
  assert.equal(typeof prereq.confirmationRequired, 'boolean');
  await orch.repairPrerequisites({ apply: true });

  // Build, compare, select, promote candidates
  const built = await orch.buildCandidates({ sessionId: 'sess-1', styles: ['hybrid'] });
  assert.equal(built.pauseForReview, true);
  assert.equal(built.candidateIds.length, 1);
  await orch.compareCandidates({ candidateSetId: built.candidateSetId });

  // prepareNextOrogenInput pauses if no candidate selected yet
  const paused = await orch.prepareNextOrogenInput({ missionId: ensured.missionId });
  assert.equal(paused.pauseForReview, true);

  await orch.selectCandidate({ candidateId: built.candidateIds[0] });
  const dry = await orch.prepareNextOrogenInput({ missionId: ensured.missionId, dryRun: true });
  assert.equal(dry.dryRun, true);
  const prepared = await orch.prepareNextOrogenInput({ missionId: ensured.missionId, export: true });
  assert.ok(prepared.finalMaskLayerId && prepared.exportManifestId);

  await orch.promoteCandidate({ candidateId: built.candidateIds[0] });
  await orch.completePass({ reason: 'Done pass' });
  const rolled = await orch.rollback({});
  assert.ok(rolled.checkpointId);
  assert.ok(flushes >= 10 && surfaceUpdates >= 1);
});

test('Piano Auto Player sheet_workspace history, staging inbox, storage sync, and quota handling', async () => {
  const ls = new Map();
  const winListeners = {};
  const dispatched = [];
  const mkNode = (tag = 'div', opts = {}) => {
    const listeners = {};
    const attrs = { ...(opts.attrs || {}) };
    const classes = new Set((opts.className || '').split(/\s+/).filter(Boolean));
    const el = {
      tagName: tag.toUpperCase(), id: opts.id || '', value: '', textContent: opts.textContent || '',
      innerHTML: '', rel: '', href: '', type: '', disabled: false, open: false,
      dataset: {}, children: [], parentElement: null,
      get className() { return [...classes].join(' '); },
      set className(v) { classes.clear(); String(v || '').split(/\s+/).filter(Boolean).forEach((c) => classes.add(c)); },
      classList: { add: (c) => classes.add(c), contains: (c) => classes.has(c) },
      addEventListener: (e, fn) => { (listeners[e] ||= []).push(fn); },
      emit: (e, ev = {}) => (listeners[e] || []).forEach((fn) => fn({ target: el, ...ev })),
      click: () => el.emit('click'),
      append: (...items) => { items.forEach((c) => { if (c && typeof c === 'object') { c.parentElement = el; el.children.push(c); } }); },
      replaceChildren: (...items) => { el.children = []; el.append(...items); },
      insertBefore: (n, ref) => { n.parentElement = el; const i = el.children.indexOf(ref); if (i >= 0) el.children.splice(i, 0, n); else el.children.push(n); },
      insertAdjacentElement: (_pos, n) => { el.parentElement?.append(n); },
      matches: (sel) => {
        if (sel.startsWith('.')) return classes.has(sel.slice(1));
        if (sel.startsWith('[')) { const k = sel.slice(1, -1); return k in attrs; }
        return sel.toUpperCase() === el.tagName;
      },
      querySelectorAll: (sel) => { const out = []; const w = (n) => { for (const c of n.children) { if (c.matches(sel)) out.push(c); w(c); } }; w(el); return out; },
      querySelector: (sel) => el.querySelectorAll(sel)[0] || null,
    };
    Object.defineProperty(el, 'innerHTML', {
      get() { return el._html || ''; },
      set(v) {
        el._html = String(v);
        if (el._html.includes('data-workspace-back')) {
          const flow = mkNode('div', { className: 'sheet-workspace-flow' });
          const cur = mkNode('strong', { attrs: { 'data-workspace-current': '' } });
          const back = mkNode('button', { attrs: { 'data-workspace-back': '' } });
          const sel = mkNode('select', { attrs: { 'data-workspace-history': '' } });
          const pos = mkNode('span', { attrs: { 'data-workspace-position': '' } });
          const fwd = mkNode('button', { attrs: { 'data-workspace-forward': '' } });
          const stDetails = mkNode('details', { className: 'sheet-workspace-staging' });
          const stCount = mkNode('b', { attrs: { 'data-workspace-staging-count': '' } });
          const stHost = mkNode('div', { attrs: { 'data-workspace-staging': '' } });
          stDetails.append(stCount, stHost);
          el.append(flow, cur, back, sel, pos, fwd, stDetails);
        }
      },
    });
    return el;
  };

  const head = mkNode('head');
  const hero = mkNode('div', { className: 'hero-grid' });
  const controls = mkNode('div', { className: 'controls-panel' });
  const player = mkNode('div', { className: 'player-panel' });
  const phead = mkNode('div', { className: 'panel-head' });
  player.append(phead);
  hero.append(controls, player);
  const searchResults = mkNode('div', { id: 'searchResults' });
  const impBtn = mkNode('button', { textContent: 'Import' });
  searchResults.append(impBtn);

  const origDoc = globalThis.document, origWin = globalThis.window, origLs = globalThis.localStorage, origMO = globalThis.MutationObserver, origCE = globalThis.CustomEvent;
  let throwQuota = false;
  globalThis.localStorage = {
    getItem: (k) => (ls.has(k) ? ls.get(k) : null),
    setItem: (k, v) => { if (throwQuota) throw Error('QuotaExceeded'); ls.set(k, v); },
  };
  globalThis.MutationObserver = class { observe() {} };
  globalThis.CustomEvent = class { constructor(type, opts) { this.type = type; this.detail = opts?.detail; } };
  globalThis.document = {
    head,
    getElementById: (id) => (id === 'searchResults' ? searchResults : null),
    querySelector: (sel) => (sel === '.player-panel' ? player : sel === '.controls-panel' ? controls : null),
    createElement: (t) => mkNode(t),
  };
  globalThis.window = {
    addEventListener: (e, fn) => { (winListeners[e] ||= []).push(fn); },
    dispatchEvent: (e) => dispatched.push(e.type),
  };

  try {
    let currentSong = null;
    const loaded = [], toasts = [];
    const ws = setupSheetWorkspace({
      onLoad: async (song) => { currentSong = song; loaded.push(song.title); },
      getCurrent: () => currentSong,
      toast: (msg, kind) => toasts.push(`${kind}:${msg}`),
    });
    assert.equal(impBtn.textContent, 'Stage');
    assert.equal(ws.stage({ title: '' }), null);

    const s1 = ws.stage({ title: 'Song 1', artist: 'A1', sheet: 'C D E' }, { provider_name: 'Finder' });
    const s2 = ws.stage({ title: 'Song 2', performance: [{ t: 0, note: 'C4' }], duration_ms: 500 });
    assert.equal(ws.countStaged(), 2);

    await ws.loadStaged(s1);
    assert.equal(ws.countStaged(), 1);
    await ws.load({ title: 'Direct Song', sheet: 'G A B' });
    assert.equal(ws.snapshot().history.length, 2);

    // Back / forward / loadHistory / discardStaged
    const snap = ws.snapshot();
    await ws.loadHistory(snap.history[0].id);
    assert.equal(ws.snapshot().cursor, 0);
    await assert.rejects(() => ws.loadHistory('missing'), /no longer available/);
    ws.discardStaged(s2);
    assert.equal(ws.countStaged(), 0);
    assert.throws(() => ws.discardStaged('missing'), /no longer available/);

    // Storage sync & quota warning
    winListeners.storage[0]({ key: 'piano_sheet_workspace_cache_v1' });
    throwQuota = true;
    ws.stage({ title: 'Quota Song', sheet: 'C' });
    assert.ok(toasts.some((t) => t.startsWith('error:Auto Player history is full')));
    assert.ok(dispatched.includes('piano:workspace-staged'));
  } finally {
    globalThis.document = origDoc;
    globalThis.window = origWin;
    globalThis.localStorage = origLs;
    globalThis.MutationObserver = origMO;
    globalThis.CustomEvent = origCE;
  }
});
