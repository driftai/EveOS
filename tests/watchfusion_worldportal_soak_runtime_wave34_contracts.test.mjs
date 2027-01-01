import test from 'node:test';
import assert from 'node:assert/strict';
import { registerHooks } from 'node:module';

test('WatchFusion media-resolver.js: URL classification, normalization & full resolveMediaPage', async () => {
  const hooks = registerHooks({
    resolve(specifier, ctx, next) {
      if (ctx.parentURL?.endsWith('/media-resolver.js')) {
        if (specifier === 'playwright') return { url: 'w34-mr:playwright', shortCircuit: true };
        if (specifier === './public-url.js') return { url: 'w34-mr:puburl', shortCircuit: true };
      }
      return next(specifier, ctx);
    },
    load(url, ctx, next) {
      if (url === 'w34-mr:puburl') {
        return { format: 'module', shortCircuit: true, source: 'export const isPublicHttpUrl = async (u) => u.hostname !== "127.0.0.1";' };
      }
      if (url === 'w34-mr:playwright') {
        return {
          format: 'module', shortCircuit: true,
          source: `export const chromium = {
            launch: async () => ({
              newContext: async () => ({
                newPage: async () => {
                  const ev = new Map();
                  let routeFn = null;
                  const mkLoc = () => ({
                    first: () => mkLoc(),
                    filter: () => mkLoc(),
                    count: async () => 1,
                    click: async () => {
                      ev.get('response')?.({
                        url: () => 'https://cdn.example.com/kiwi/1080p/master.m3u8',
                        headers: () => ({ 'content-type': 'application/x-mpegurl' }),
                        request: () => ({ url: () => 'https://cdn.example.com/kiwi/1080p/master.m3u8', resourceType: () => 'xhr' })
                      });
                    }
                  });
                  return {
                    route: async (_p, fn) => { routeFn = fn; },
                    on: (t, fn) => ev.set(t, fn),
                    goto: async () => {
                      await routeFn?.({ request: () => ({ url: () => 'https://stream.example.com/watch' }), continue: async () => {}, abort: async () => {} });
                      await routeFn?.({ request: () => ({ url: () => 'http://127.0.0.1/secret' }), continue: async () => {}, abort: async () => {} });
                      ev.get('request')?.({ url: () => 'https://cdn.example.com/video-720p.mp4', resourceType: () => 'media' });
                      ev.get('request')?.({ url: () => 'https://cdn.example.com/en.vtt', resourceType: () => 'texttrack' });
                    },
                    waitForLoadState: async () => {},
                    waitForTimeout: async () => {},
                    locator: () => mkLoc(),
                    evaluate: async () => ({
                      title: 'Anime Ep 1', text: 'Watch',
                      activeProvider: 'Kiwi', activeLanguage: 'Sub',
                      buttons: [
                        { text: 'Kiwi', server: 'kiwi', active: true },
                        { text: 'Dub', audio: 'dub', active: false },
                        { text: 'Mirror 2', active: false }
                      ],
                      tracks: [{ file: 'https://cdn.example.com/sub.vtt', label: 'English' }],
                      media: ['https://cdn.example.com/direct.mp4']
                    })
                  };
                }
              }),
              close: async () => {}
            })
          };`
        };
      }
      return next(url, ctx);
    }
  });
  try {
    const mod = await import('../tools/WatchFusion/src/server/media-resolver.js');
    assert.equal(mod.classifyMediaUrl('https://cdn.example.com/a.m3u8').kind, 'hls');
    assert.equal(mod.classifyMediaUrl('https://cdn.example.com/a.mp4').kind, 'file');
    assert.equal(mod.classifyMediaUrl('https://cdn.example.com/page').kind, 'page');
    assert.equal(mod.classifyMediaUrl('ftp://bad.test/a.mp4'), null);
    const norm = mod.normalizeCapturedMedia('https://s1.example.com/1080p/stream.m3u8', { label: 'Kiwi 1080p Dub', server: 'be' });
    assert.equal(norm.server, 'bee');
    assert.equal(norm.audio, 'dub');
    assert.equal(norm.quality, '1080p');

    const res = await mod.resolveMediaPage('https://stream.example.com/watch', { timeoutMs: 5000, maxResults: 10 });
    assert.equal(res.ok, true);
    assert.ok(res.results.length >= 2);
  } finally {
    hooks.deregister();
  }
});

test('World-Portal eve-command-dispatcher.js: full capability routing matrix & guards', async () => {
  const { createEveCommandDispatcher } = await import('../tools/World-Book/tools/World-Portal/assets/js/eve/eve-command-dispatcher.js');
  const blob = new Blob([new Uint8Array([1, 2, 3])], { type: 'image/png' });
  const record = {
    id: 'w1', surface: {},
    assets: {
      canonical: {},
      layers: [
        { id: 'L-vis', name: 'Vis', type: 'visual-map', status: 'generated', width: 8, height: 8, blob, filename: 'v.png' },
        { id: 'L-mask', name: 'Mask', type: 'binary-land-mask', status: 'ready', metadata: { generatedOutput: true } },
        { id: 'L-h', name: 'Elev', type: 'procedural-heightmap', status: 'ready' }
      ]
    }
  };
  const calls = [];
  const mk = (k) => async (arg) => { calls.push([k, arg]); return { ok: true, k }; };
  const dispatcher = createEveCommandDispatcher({
    portal: { getActiveRecord: () => record, getActiveSurface: () => record.surface },
    autosave: { flush: mk('flush') },
    sceneApi: { setWorldSurface: mk('setSurface') },
    heightmapForge: { open: mk('forge.open'), applyParameters: mk('forge.apply'), regenerateMask: mk('forge.mask'), regenerateElevation: mk('forge.elev') },
    orogenLab: {
      open: () => calls.push(['lab.open']),
      selectLayers: mk('lab.select'),
      finalizeInput: mk('lab.finalize'),
      exportInputSet: mk('lab.export'),
      commands: {
        buildFeatureMask: mk('ev.feat'), assimilateEvidenceHeightmaps: mk('ev.assim'),
        clipHeightmapEvidence: mk('ev.clip'), extractClimateMetadata: mk('ev.clim'),
        buildEnvironmentalZones: mk('ev.zones'), buildEvidenceNextPass: mk('ev.next'),
        mergeMasks: mk('ref.merge'), consensusMasks: mk('ref.cons'),
        fuseHeightmaps: mk('ref.fuse'), synthesizeVisual: mk('ref.vis'), createPass: mk('ref.pass')
      }
    },
    missionOrchestrator: Object.fromEntries([
      'buildCandidates', 'compareCandidates', 'selectCandidate', 'promoteCandidate',
      'ensure', 'create', 'attachBaseline', 'setActive', 'setAccuracy', 'startPass',
      'attachOrogenSession', 'setStage', 'advance', 'saveCheckpoint', 'rollback',
      'completePass', 'repairPrerequisites', 'prepareNextOrogenInput'
    ].map((m) => [m, mk('m.' + m)]))
  });

  await dispatcher.execute('heightmapForge.setParameters', {}, { oceanReferenceColor: '#001122', oceanTolerance: 10, connectedOcean: true, islandRemovalThreshold: 5, holeFillingThreshold: 3, coastSmoothing: 2, coastFloor: 0.1, inlandElevation: 0.8, coastalFalloff: 1.5, terrainRoughness: 0.4, outputResolution: 1024, normalizationMode: 'fit' });
  await dispatcher.execute('heightmapForge.regenerateMask');
  await dispatcher.execute('heightmapForge.regenerateElevation');
  await dispatcher.execute('evidence.setLayerTrust', { layerId: 'L-mask' }, { status: 'trusted', trust: { coastline: 0.9 }, notes: 'ok' });
  for (const cap of [
    'evidence.buildFeatureMask', 'evidence.assimilateHeightmaps', 'evidence.clipHeightmapToCanonicalMask',
    'evidence.extractClimateMetadata', 'evidence.buildEnvironmentalZones', 'evidence.buildNextPass', 'evidence.buildCandidates',
    'refinement.selectLayers', 'refinement.mergeMasks', 'refinement.generateConsensusMask', 'refinement.fuseHeightmaps',
    'refinement.synthesizeVisualMap', 'refinement.createPass', 'refinement.compareCandidates', 'refinement.selectCandidate', 'refinement.promoteCandidate',
    'mission.ensure', 'mission.create', 'mission.attachBaseline', 'mission.setActive', 'mission.setAccuracyProfile',
    'mission.startPass', 'mission.attachOrogenSession', 'mission.setStage', 'mission.advance', 'mission.saveCheckpoint',
    'mission.returnToPreviousAcceptedPass', 'mission.completePass', 'mission.repairPrerequisites', 'mission.prepareNextOrogenInput',
    'orogen.finalizeInput', 'orogen.exportInputBundle', 'world.saveCheckpoint'
  ]) {
    await dispatcher.execute(cap, { layerAId: 'L-mask', layerBId: 'L-h' }, { reason: 'cp' }, { planId: 'p1' });
  }
  await dispatcher.execute('layers.markProvisional', { layerId: 'L-h' });
  await dispatcher.execute('layers.promoteGeneratedOutput', { layerId: 'L-vis' });
  await dispatcher.execute('layers.setCanonicalMask', { layerId: 'L-mask' });
  await dispatcher.execute('layers.setCanonicalHeightmap', { layerId: 'L-h' });
  await dispatcher.execute('layers.setCanonicalVisual', { layerId: 'L-vis' });
  await assert.rejects(() => dispatcher.execute('layers.markProvisional', { layerId: 'L-vis' }), /canonical/);
  await assert.rejects(() => dispatcher.execute('layers.promoteGeneratedOutput', { layerId: 'L-h' }), /not a generated output/);
  await assert.rejects(() => dispatcher.execute('unknown.cap'), /not implemented/);
  assert.ok(calls.length >= 35);
});

test('audioflix_library_soak_resources.mjs: instrumentation, sampling, growth, longtasks & budgets', async () => {
  const mod = await import('../tools/qualification/audioflix_library_soak_resources.mjs');
  const winEv = new Map();
  const docEv = new Map();
  let perfCb = null;
  let rafQueue = [];
  const prev = { window: globalThis.window, document: globalThis.document, requestAnimationFrame: globalThis.requestAnimationFrame };

  class FakeObs {
    constructor(cb) { this.cb = cb; }
    observe() {}
    disconnect() {}
  }
  class FakePerfObs extends FakeObs {
    constructor(cb) { super(cb); perfCb = cb; }
  }
  globalThis.window = {
    addEventListener: (t, fn) => winEv.set(t, fn),
    setTimeout: (fn) => { fn(); return 1; },
    clearTimeout: () => {},
    setInterval: () => 2,
    clearInterval: () => {},
    MutationObserver: FakeObs,
    PerformanceObserver: FakePerfObs
  };
  globalThis.document = { addEventListener: (t, fn) => docEv.set(t, fn) };
  globalThis.requestAnimationFrame = (fn) => { rafQueue.push(fn); return 1; };
  try {
    mod.installLibrarySoakInstrumentation();
    const soak = globalThis.window.__librarySoak;
    soak.phase('search');
    soak.segment('measured');
    assert.throws(() => soak.segment('invalid'), /Unknown soak/);
    const tId = globalThis.window.setTimeout(() => {}, 10);
    globalThis.window.clearTimeout(tId);
    const mo = new globalThis.window.MutationObserver(() => {});
    mo.observe({});
    mo.disconnect();

    winEv.get('error')({ type: 'error', target: { tagName: 'IMG', src: 'https://x/a.png' } });
    winEv.get('unhandledrejection')({ type: 'unhandledrejection', reason: new Error('rej') });
    docEv.get('click')({ type: 'click', target: { classList: { contains: () => false }, closest: () => ({ dataset: { afAction: 'open', afId: '1', afType: 'music' } }) } });
    while (rafQueue.length) { const q = rafQueue.splice(0); q.forEach((fn) => fn()); }
    await soak.settleResponses();

    soak.measureSelf('volume-drag-pointer', () => 42);
    perfCb?.({ getEntries: () => [{ startTime: 0, duration: 75, attribution: [{ name: 'self' }] }] });
    const snap = soak.snapshot();
    assert.equal(snap.errorCount, 1);
    assert.equal(snap.resourceErrors.length, 1);
    assert.equal(snap.longTaskCount, 1);
    assert.equal(soak.drainLongTasks().length, 1);

    const sample = await mod.sampleSoakResources(
      { evaluate: async (fn) => (String(fn).includes('requestAnimationFrame') ? undefined : { instrumentation: snap, mountedCards: 5, modularCapture: {}, diagnostics: {} }) },
      { send: async (m) => (m === 'Memory.getDOMCounters' ? { nodes: 100, jsEventListeners: 10 } : m === 'Runtime.getHeapUsage' ? { usedSize: 1024 } : {}) },
      'batch-1'
    );
    const growth = mod.resourceGrowth([sample, { ...sample, dom: { nodes: 110, jsEventListeners: 12 }, heap: { usedSize: 2048 } }]);
    assert.equal(growth.nodesDelta, 10);
    const sum = mod.summarizeSoakLongTasks([{ segment: 'measured', phase: 'drag', duration: 60, self: ['volume-drag-pointer'] }, { segment: 'warmup', phase: 'boot', duration: 20, self: [] }]);
    assert.equal(sum.selfLongTaskAttribution['volume-drag-pointer'].max, 60);
    const fails = mod.evaluateSoakBudgets({ 'search-input': { p95: 200 }, 'group-expand-pointer': { p95: 600 } }, { click: { p95: 150 } }, {}, true, { boot: { p95: 120 } }, sum.selfLongTaskAttribution);
    assert.equal(fails.length, 5);
  } finally {
    if (prev.window === undefined) delete globalThis.window; else globalThis.window = prev.window;
    if (prev.document === undefined) delete globalThis.document; else globalThis.document = prev.document;
    if (prev.requestAnimationFrame === undefined) delete globalThis.requestAnimationFrame; else globalThis.requestAnimationFrame = prev.requestAnimationFrame;
  }
});

test('tools/runtime/search-monitor-runtime.mjs: help, plan, status, start, stop, qualify & failure scope', async () => {
  const logs = [];
  const errs = [];
  const origLog = console.log;
  const origErr = console.error;
  const prevArgv = process.argv;
  const prevExit = process.exitCode;
  const prevNpm = process.env.npm_execpath;
  let spawnExit = 0;

  const hooks = registerHooks({
    resolve(specifier, ctx, next) {
      if (ctx.parentURL?.includes('/search-monitor-runtime.mjs')) {
        if (specifier === './search-monitor-runtime.shared.mjs') return { url: 'w34-smr:shared', shortCircuit: true };
        if (specifier === 'node:child_process') return { url: 'w34-smr:cp', shortCircuit: true };
      }
      return next(specifier, ctx);
    },
    load(url, ctx, next) {
      if (url === 'w34-smr:cp') {
        return { format: 'module', shortCircuit: true, source: 'export const spawnSync = () => ({ status: globalThis.__w34SmrExit || 0 });' };
      }
      if (url === 'w34-smr:shared') {
        return {
          format: 'module', shortCircuit: true,
          source: `let sess = { startedServices: ['web', 'localMoe'] };
export const ROOT = process.cwd();
export const PORTS = { LOCAL_MOE_HARNESS_PORT: 8770 };
export const SEARCH_MONITOR_SERVICES = {
  web: { label: 'EveOS Web', port: 8765 },
  localMoe: { label: 'Local MoE', port: 8770, runtimePort: 8771 },
  nexusBrowser: { label: 'Nexus Browser', port: 8768, websocketPort: 8769 },
  gemini: { label: 'Gemini', port: 9085 }
};
export const clearRuntimeSession = () => { sess = { startedServices: [] }; };
export const configureHeadedServices = async () => {};
export const ensureControlPlane = async () => ({ started: false });
export const ensureLocalModelRuntime = async () => {};
export const gitHead = () => 'abc123';
export const requestJson = async () => ({ ok: true, payload: {} });
export const runtimeSession = () => sess;
export const runtimeSnapshot = async (extra = {}) => ({
  head: 'abc123', control: { service: 'eveos-control-plane' },
  services: {
    web: { status: { running: true, state: 'running', owned: true }, identity: { ready: true } },
    localMoe: { status: { running: true, state: 'running', owned: true }, identity: { ready: true } },
    nexusBrowser: { status: { running: true, state: 'running', extensionConnected: true, onlineTargets: 1 }, identity: { ready: true } },
    gemini: { status: { running: false, state: 'stopped' }, identity: { ready: false } }
  },
  localMoe: { runtime: { ready: globalThis.__w34SmrExit === 0 } },
  tlo: { state: 'ready', canChat: globalThis.__w34SmrExit === 0, agent: { activeModelId: 'tlo-1' } },
  logs: { 'Local-MoE-Harness/logs/run.log': ['line1'], 'eveos-web.log': ['line2'] },
  ...extra
});
export const serviceStatus = async () => ({ running: true, state: 'running' });
export const startService = async (_n, _t, cb) => { cb?.({ running: false, state: 'stopped' }); return { started: true, status: { state: 'running' } }; };
export const stopService = async () => ({ status: { state: 'stopped' } });
export const waitForTloReady = async () => ({ agent: { activeModelId: 'tlo-1' } });
export const writeRuntimeSession = (s) => { sess = s; };
export const writeSnapshot = () => ({ json: 'snap.json', last: 'last.json' });`
        };
      }
      return next(url, ctx);
    }
  });
  console.log = (...a) => logs.push(a.join(' '));
  console.error = (...a) => errs.push(a.join(' '));
  process.env.npm_execpath = 'npm-cli.js';
  try {
    for (const [tag, argv, exitVal] of [
      ['help', ['help'], 0],
      ['plan', ['plan', '--gemini'], 0],
      ['status', ['status', '--brief'], 0],
      ['start', ['start', '--no-model-wait'], 0],
      ['restart', ['restart'], 0],
      ['ext', ['extension-reload'], 0],
      ['qual-ok', ['qualify'], 0],
      ['qual-fail', ['qualify'], 1],
      ['stop', ['stop', '--all'], 0],
    ]) {
      globalThis.__w34SmrExit = exitVal;
      process.argv = ['node', 'search-monitor-runtime.mjs', ...argv];
      process.exitCode = 0;
      await import(`../tools/runtime/search-monitor-runtime.mjs?w34=${tag}`);
      await new Promise((r) => setTimeout(r, 10));
    }
    assert.ok(logs.some((l) => l.includes('SEARCH_MONITOR_RUNTIME_PLAN')));
    assert.ok(logs.some((l) => l.includes('SEARCH_MONITOR_RUNTIME_QUALIFIED')));
    assert.ok(errs.some((l) => l.includes('SEARCH_MONITOR_FAILURE_SCOPE BEGIN')));
  } finally {
    delete globalThis.__w34SmrExit;
    console.log = origLog;
    console.error = origErr;
    process.argv = prevArgv;
    process.exitCode = prevExit;
    if (prevNpm === undefined) delete process.env.npm_execpath; else process.env.npm_execpath = prevNpm;
    hooks.deregister();
  }
});
