import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';

import { createServer } from '../tools/WatchFusion/server.js';
import {
  resolveSemanticSelector,
  resolveSemanticSelectors,
  resolvePlanSelectors,
  semanticSelectorManifest,
} from '../tools/World-Book/tools/World-Portal/assets/js/eve/eve-semantic-selectors.js';
import { createEvidenceAssimilationController } from '../tools/World-Book/tools/World-Portal/assets/js/refinement/evidence-assimilation-controller.js';
import { approvalWriteAllowed, approveOwnFileSession } from '../tools/qualification/audioflix_file_pairing.shared.mjs';
import {
  typedEntrypoints,
  validateTypedCompletion,
  assertTypedResources,
  awaitTypedNaturalEnd,
  qualifyTypedNaturalSequence,
} from '../tools/qualification/audioflix_typed_natural.shared.mjs';

function req(port, method, path, headers = {}, body = null) {
  return new Promise((resolve, reject) => {
    const r = http.request({ host: '127.0.0.1', port, method, path, agent: false, headers: { Connection: 'close', ...headers } }, (res) => {
      let data = ''; res.on('data', (c) => { data += c; }); res.on('end', () => resolve({ status: res.statusCode, headers: res.headers, body: data }));
    });
    r.on('error', reject); if (body) r.write(body); r.end();
  });
}

test('WatchFusion createServer: CORS, canonical redirects, loopback health, maintenance-ready guards, 404/413', async () => {
  const server = createServer();
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  const { port } = server.address();
  try {
    const opt = await req(port, 'OPTIONS', '/api/health', { Host: `127.0.0.1:${port}` });
    assert.equal(opt.status, 204); assert.equal(opt.headers['referrer-policy'], 'strict-origin-when-cross-origin');
    assert.equal(JSON.parse((await req(port, 'GET', '/api/health', { Host: `127.0.0.1:${port}` })).body).ok, true);
    assert.equal((await req(port, 'GET', '/api/network-info', { Host: `127.0.0.1:${port}` })).status, 200);
    assert.equal((await req(port, 'GET', '/api/setup/status', { Host: `127.0.0.1:${port}` })).status, 200);
    const redirLocal = await req(port, 'GET', '/room?x=1', { Host: `localhost:${port}`, Accept: 'text/html' });
    assert.equal(redirLocal.status, 302); assert.match(redirLocal.headers.location, /127\.0\.0\.1.*\/room\?x=1$/);
    assert.equal((await req(port, 'GET', '/', { Host: `127-0-0-1.sslip.io:${port}`, Accept: 'text/html' })).status, 302);
    assert.equal((await req(port, 'GET', '/?eveos=1', { Host: `localhost:${port}`, Accept: 'text/html' })).status, 200);
    assert.equal((await req(port, 'GET', '/api/rooms/ABC/maintenance-ready', { Host: `127.0.0.1:${port}` })).status, 403);
    assert.equal((await req(port, 'POST', '/api/rooms/ABC/maintenance-ready', { Host: `127.0.0.1:${port}`, 'Sec-Fetch-Site': 'cross-site', 'Content-Type': 'application/json' }, '{}')).status, 403);
    assert.equal((await req(port, 'POST', '/api/rooms/ABC/maintenance-ready', { Host: `127.0.0.1:${port}`, Origin: 'https://evil.example', 'Content-Type': 'application/json' }, '{}')).status, 403);
    assert.equal((await req(port, 'POST', '/api/rooms/ABC/maintenance-ready', { Host: `127.0.0.1:${port}`, Origin: `http://127.0.0.1:${port}`, 'x-member-id': 'm1', 'Content-Type': 'application/json' }, '{}')).status, 409);
    assert.equal((await req(port, 'POST', '/api/rooms/ABC/maintenance-ready', { Host: `127.0.0.1:${port}`, Origin: `http://127.0.0.1:${port}`, 'Content-Type': 'application/json' }, 'x'.repeat(2048))).status, 413);
    assert.equal((await req(port, 'POST', '/api/not-a-real-route', { Host: `127.0.0.1:${port}` }, '{}')).status, 404);
  } finally {
    server.closeAllConnections?.();
    await new Promise((resolve) => server.close(resolve));
  }
});

test('World Portal semantic selectors resolve roles, ordering, ambiguity, and nested plan trees', () => {
  const manifest = semanticSelectorManifest();
  assert.equal(manifest.protocol, 'world-portal-semantic-selectors');
  assert.ok(manifest.roles.includes('current-canonical-mask'));

  const record = {
    assets: {
      canonical: { visualLayerId: 'vis-1', maskLayerId: 'mask-1', heightmapLayerId: 'hm-1' },
      analysisSessions: [
        { id: 'sess-old', createdAt: '2026-01-01T00:00:00Z' },
        { id: 'sess-new', createdAt: '2026-05-01T00:00:00Z' },
      ],
      layers: [
        { id: 'vis-1', name: 'Canon Vis', type: 'satellite', status: 'canonical', createdAt: '2026-01-01T00:00:00Z',
          evidenceProfile: { status: 'trusted', trust: { visual: 0.9, coastline: 0.2, height: 0.2, climate: 0.1 } } },
        { id: 'mask-1', name: 'Canon Mask', type: 'binary-land-mask', status: 'canonical', createdAt: '2026-01-02T00:00:00Z',
          evidenceProfile: { status: 'trusted', trust: { coastline: 0.6 } }, analysis: { landPixels: 500 } },
        { id: 'mask-gen', name: 'Gen Mask', type: 'orogen-land-mask', status: 'generated', sessionId: 'sess-new',
          createdAt: '2026-04-01T00:00:00Z', metadata: { generatedOutput: true, missionId: 'm1', missionPassId: 'p1' },
          evidenceProfile: { status: 'trusted', trust: { coastline: 0.95 } }, analysis: { landPixels: 900 } },
        { id: 'hm-1', name: 'Canon HM', type: 'procedural-heightmap', status: 'canonical', createdAt: '2026-01-03T00:00:00Z',
          evidenceProfile: { status: 'trusted', trust: { height: 0.4 } }, byteSize: 200 },
        { id: 'hm-oro', name: 'Orogen HM', type: 'orogen-land-heightmap', status: 'generated', sessionId: 'sess-new',
          createdAt: '2026-05-02T00:00:00Z', metadata: { generatedOutput: true, missionId: 'm1', evidenceProfile: { status: 'anomalous-useful', trust: { height: 0.88 } } }, passId: 'p1', byteSize: 800 },
        { id: 'clim-1', name: 'Climate', type: 'climate', status: 'imported', createdAt: '2026-02-01T00:00:00Z',
          evidenceProfile: { status: 'trusted', trust: { climate: 0.7 } } },
      ],
    },
  };
  const mission = { id: 'm1', status: 'active', activePassId: 'p1', importedSessionIds: ['sess-new'], passes: [{ id: 'p1' }] };

  assert.throws(() => resolveSemanticSelector(record, null), /must be an object/);
  assert.equal(resolveSemanticSelector(record, { semantic: 'current-canonical-visual' }).value, 'vis-1');
  assert.equal(resolveSemanticSelector(record, { semantic: 'current-canonical-mask' }).value, 'mask-1');
  assert.equal(resolveSemanticSelector(record, { semantic: 'current-canonical-heightmap' }).value, 'hm-1');
  assert.equal(resolveSemanticSelector(record, { semantic: 'latest-orogen-session' }).value, 'sess-new');
  assert.equal(resolveSemanticSelector(record, { semantic: 'active-mission' }, { mission }).value, 'm1');
  assert.equal(resolveSemanticSelector(record, { semantic: 'latest-generated-mask' }).value, 'mask-gen');
  assert.equal(resolveSemanticSelector(record, { semantic: 'latest-generated-heightmap' }).value, 'hm-oro');
  assert.equal(resolveSemanticSelector(record, { semantic: 'latest-orogen-land-mask' }).value, 'mask-gen');
  assert.equal(resolveSemanticSelector(record, { semantic: 'latest-orogen-land-heightmap' }).value, 'hm-oro');
  assert.equal(resolveSemanticSelector(record, { semantic: 'highest-coastline-trust-mask', trustField: 'coastline' }).value, 'mask-gen');
  assert.equal(resolveSemanticSelector(record, { semantic: 'highest-elevation-trust-heightmap', trustField: 'height' }).value, 'hm-oro');
  assert.equal(resolveSemanticSelector(record, { semantic: 'highest-visual-trust-satellite', trustField: 'visual' }).value, 'vis-1');
  assert.equal(resolveSemanticSelector(record, { semantic: 'anomalous-useful-elevation' }).value, 'hm-oro');
  assert.deepEqual(
    resolveSemanticSelector(record, { semantic: 'active-mission-pass-layers', limit: 5 }, { mission }).ids.sort(),
    ['hm-oro', 'mask-gen']
  );
  assert.equal(resolveSemanticSelector(record, { role: 'climate' }).value, 'clim-1');
  assert.equal(resolveSemanticSelector(record, { role: 'satellite', status: ['canonical'] }).value, 'vis-1');
  assert.equal(resolveSemanticSelector(record, { domain: 'mask', order: 'oldest' }).value, 'mask-1');
  assert.equal(resolveSemanticSelector(record, { domain: 'mask', order: 'largest' }).value, 'mask-gen');
  assert.equal(resolveSemanticSelector(record, { domain: 'heightmap', order: 'lowest-trust', trustField: 'height' }).value, 'hm-1');
  assert.equal(resolveSemanticSelector(record, { type: 'orogen-land-mask', sessionId: 'sess-new', missionId: 'm1', missionPassId: 'p1' }).value, 'mask-gen');

  assert.throws(() => resolveSemanticSelector(record, { domain: 'mask', order: 'none' }), /ambiguous/);
  assert.throws(() => resolveSemanticSelector(record, { type: 'nonexistent' }), /found no match/);

  const { resolvedPlan, resolutions } = resolvePlanSelectors({
    maskId: { selector: { semantic: 'current-canonical-mask' } },
    layerIds: { selector: { semantic: 'active-mission-pass-layers', limit: 2 } },
    steps: [{ target: { selector: { semantic: 'latest-orogen-land-heightmap' } } }],
    literal: 42,
  }, { record, mission });
  assert.equal(resolvedPlan.maskId, 'mask-1');
  assert.equal(Array.isArray(resolvedPlan.layerIds), true);
  assert.equal(resolvedPlan.steps[0].target, 'hm-oro');
  assert.equal(resolvedPlan.literal, 42);
  assert.equal(resolutions.length, 3);
  assert.equal(resolveSemanticSelectors('plain', { record }), 'plain');
});

test('World Portal evidence assimilation controller handles presets, profile save, mask/height/climate/visual/nextPass', async () => {
  const mkEl = (value = '') => {
    const listeners = {};
    return {
      value, textContent: '',
      addEventListener(e, fn) { (listeners[e] ||= []).push(fn); },
      async trigger(e) { for (const fn of listeners[e] || []) await fn(); },
    };
  };
  const view = {
    compareA: mkEl('m1'), compareB: mkEl('m2'), coastlineMask: mkEl('m1'),
    evidenceStyle: mkEl('hybrid'), evidenceScope: mkEl('layer-b'),
    evidenceCoastlineExpansion: mkEl('8'), evidenceIslandDistance: mkEl('48'),
    evidenceIslandArea: mkEl('20'), evidenceSupport: mkEl('0.45'),
    evidenceHeightInfluence: mkEl('0.58'), evidenceDetailStrength: mkEl('0.75'),
    evidenceRidgeRetention: mkEl('0.85'), evidenceValleyRetention: mkEl('0.65'),
    evidenceSmoothing: mkEl('1'), evidenceContrast: mkEl('1.06'),
    evidencePresetNote: mkEl(''), evidenceStatus: mkEl('trusted'),
    evidenceCoastlineTrust: mkEl('0.8'), evidenceHeightTrust: mkEl('0.7'),
    evidenceVisualTrust: mkEl('0.6'), evidenceClimateTrust: mkEl('0.5'),
    saveEvidenceProfile: mkEl(), buildFeatureMask: mkEl(), buildEvidenceHeightmap: mkEl(),
    clipEvidenceHeightmap: mkEl(), extractClimateEvidence: mkEl(), buildEnvironmentalZones: mkEl(),
    buildLandOnlyVisual: mkEl(), buildEvidenceNextPass: mkEl(),
  };
  const record = {
    assets: {
      canonical: { maskLayerId: 'm1', heightmapLayerId: 'h1', visualLayerId: 'v1' },
      layers: [
        { id: 'm1', name: 'CanonMask', type: 'binary-land-mask', status: 'canonical', evidenceProfile: { status: 'trusted', trust: { coastline: 0.8 } } },
        { id: 'm2', name: 'EvMask', type: 'orogen-land-mask', status: 'imported', sessionId: 's1', evidenceProfile: { status: 'trusted', trust: { coastline: 0.9 } } },
        { id: 'h1', name: 'CanonHM', type: 'procedural-heightmap', status: 'canonical', evidenceProfile: { status: 'trusted', trust: { height: 0.8 } } },
        { id: 'h2', name: 'EvHM', type: 'orogen-land-heightmap', status: 'imported', sessionId: 's1', evidenceProfile: { status: 'trusted', trust: { height: 0.85 } } },
        { id: 'c1', name: 'Clim', type: 'climate', status: 'imported', evidenceProfile: { status: 'trusted', trust: { climate: 0.7 } } },
        { id: 'v1', name: 'CanonVis', type: 'satellite', status: 'canonical', evidenceProfile: { status: 'trusted', trust: { visual: 0.9 } } },
        { id: 'v2', name: 'EvVis', type: 'satellite', status: 'imported', evidenceProfile: { status: 'trusted', trust: { visual: 0.6 } } },
      ],
    },
  };
  const tasks = [], candidates = [], statuses = [];
  let refreshed = 0, compared = 0, flushed = 0;
  const ctrl = createEvidenceAssimilationController({
    portal: { getActiveRecord: () => record, getActiveWorld: () => ({ name: 'Aethel' }) },
    view,
    engine: {
      buildFeatureMask: async (c, ev) => ({ kind: 'mask', n: ev.length }),
      assimilateHeightEvidence: async (s, ev) => ({ kind: 'hm', n: ev.length }),
      clipHeightmapToMask: async () => ({ kind: 'clip' }),
      extractClimateMetadata: async () => ({ bands: 3 }),
      buildEnvironmentalZones: async () => ({ zones: 10 }),
    },
    commands: {
      synthesizeVisual: async (p) => ({ generatedVisualLayerId: 'vis-gen', p }),
      buildEvidenceNextPass: async () => ({ generatedMaskLayerId: 'm2', generatedHeightmapLayerId: 'h2', refinementPassId: 'pass-9' }),
    },
    autosave: { flush: async () => { flushed += 1; } },
    runTask: async (label, fn) => { tasks.push(label); return await fn(); },
    setCandidate: (res, name, ids, op) => candidates.push({ res, name, ids, op }),
    setStatus: (s) => statuses.push(s),
    getActiveSessionId: () => 's1',
    refreshLab: () => { refreshed += 1; },
    renderComparison: async () => { compared += 1; },
  });
  assert.equal(ctrl.getContextState().selectedEvidenceLayerId, 'm2');

  await view.saveEvidenceProfile.trigger('click');
  assert.equal(flushed, 1);
  await view.buildFeatureMask.trigger('click');
  assert.equal(candidates.at(-1).op, 'evidence-feature-mask');

  view.compareB.value = 'h2';
  await view.compareB.trigger('change');
  await view.buildEvidenceHeightmap.trigger('click');
  await view.clipEvidenceHeightmap.trigger('click');
  assert.equal(candidates.at(-1).op, 'clip-height-evidence');

  view.compareB.value = 'c1';
  await view.extractClimateEvidence.trigger('click');
  assert.equal(record.assets.layers[4].metadata.climateEvidence.bands, 3);
  await view.buildEnvironmentalZones.trigger('click');
  assert.equal(candidates.at(-1).op, 'environmental-zone-extraction');

  view.compareB.value = 'v2';
  await view.buildLandOnlyVisual.trigger('click');
  assert.match(statuses.at(-1), /vis-gen/);

  view.evidenceScope.value = 'session';
  const nextRes = await ctrl.buildNextPass();
  assert.equal(nextRes.refinementPassId, 'pass-9');
  assert.equal(compared, 1);
  assert.ok(refreshed >= 4);
});

test('AudioFlix own-file pairing approvalWriteAllowed and approveOwnFileSession fail-closed guards', async () => {
  const pairId = 'pair_1234567890abcdef';
  const base = 'http://127.0.0.1:8765';
  const approveUrl = `${base}/api/audioflix/spotify-client/approve`;
  assert.equal(approvalWriteAllowed('POST', approveUrl, { pairId, csrf: 'tok1' }, {
    base, pairId, armed: true, codeMatched: true, approvalPosts: 0,
  }), true);
  assert.equal(approvalWriteAllowed('GET', approveUrl, { pairId, csrf: 'tok1' }, {
    base, pairId, armed: true, codeMatched: true, approvalPosts: 0,
  }), false);
  assert.equal(approvalWriteAllowed('POST', approveUrl, { pairId, csrf: 'tok1', extra: 1 }, {
    base, pairId, armed: true, codeMatched: true, approvalPosts: 0,
  }), false);
  assert.equal(approvalWriteAllowed('POST', approveUrl, { pairId, csrf: 'tok1' }, {
    base: 'https://evil.example', pairId, armed: true, codeMatched: true, approvalPosts: 0,
  }), false);
  assert.equal(approvalWriteAllowed('POST', approveUrl, { pairId, csrf: 'tok1' }, {
    base, pairId, armed: true, codeMatched: true, approvalPosts: 1,
  }), false);

  await assert.rejects(() => approveOwnFileSession({
    browser: {}, page: { url: () => 'file:///C:/EveOS.html' }, base: 'https://example.com', helperIdle: async () => true,
  }), /trusted loopback base/);

  await assert.rejects(() => approveOwnFileSession({
    browser: {}, page: { url: () => 'http://127.0.0.1:8765/EveOS.html' }, base, helperIdle: async () => true,
  }), /local file tab/);

  let connected = false, routeHandler = null, audited = null, closed = false;
  const approvalUrl = `${base}/api/audioflix/spotify-approval?pair=${pairId}`;
  const approvalPage = {
    goto: async () => {},
    bringToFront: async () => {},
    locator: () => ({
      waitFor: async () => {},
      count: async () => 1,
      scrollIntoViewIfNeeded: async () => {},
      evaluate: async () => ({ x: 10, y: 10, width: 80, height: 30, visible: true, hit: true, enabled: true }),
    }),
    evaluate: async (fn, arg) => {
      if (typeof arg === 'string') {
        let fulfilled = null;
        await routeHandler({
          request: () => ({ method: () => 'POST', url: () => arg, postDataJSON: () => ({ isolationProbe: true }) }),
          fallback: async () => { throw Error('should not fallback'); },
          fulfill: async (r) => { fulfilled = r; },
        });
        return { status: fulfilled.status, blockedBy: JSON.parse(fulfilled.body).blockedBy };
      }
      return { url: approvalUrl, code: '123456', visible: true, enabled: true };
    },
    mouse: {
      move: async () => {},
      click: async () => {
        let fellBack = false;
        await routeHandler({
          request: () => ({ method: () => 'POST', url: () => approveUrl, postDataJSON: () => ({ pairId, csrf: 'c1' }) }),
          fallback: async () => { fellBack = true; connected = true; },
          fulfill: async () => { throw Error('should not block valid approval'); },
        });
        assert.equal(fellBack, true);
      },
    },
  };
  let fileCalls = 0;
  const page = {
    url: () => 'file:///C:/EveOS.html',
    bringToFront: async () => {},
    evaluate: async () => {
      fileCalls += 1;
      if (fileCalls === 1) return { code: '123456', url: approvalUrl, connected: false };
      if (fileCalls === 2) return { code: '123456', url: approvalUrl, required: true, connected: false };
      return connected;
    },
  };
  const browser = {
    newContext: async () => ({
      route: async (_pat, h) => { routeHandler = h; },
      newPage: async () => approvalPage,
      close: async () => { closed = true; },
    }),
  };
  const out = await approveOwnFileSession({
    browser, page, base, helperIdle: async () => true, audit: (_p, label) => { audited = label; },
  });
  assert.equal(out.codeMatched, true);
  assert.equal(out.approvalPosts, 1);
  assert.equal(out.deniedWrites, 1);
  assert.equal(audited, 'trusted-approval');
  assert.equal(closed, true);

  // Redaction of ephemeral pair/token secrets on navigation error
  const failBrowser = {
    newContext: async () => ({
      route: async () => {},
      newPage: async () => ({ goto: async () => { throw Error(`nav failed ${approvalUrl}&csrf=secret99`); } }),
      close: async () => {},
    }),
  };
  fileCalls = 0;
  await assert.rejects(() => approveOwnFileSession({
    browser: failBrowser, page, base, helperIdle: async () => true,
  }), (err) => {
    assert.match(err.message, /pair=\[redacted\]/);
    assert.match(err.message, /csrf=\[redacted\]/);
    assert.doesNotMatch(err.message, new RegExp(pairId));
    return true;
  });
});

test('AudioFlix typed natural completion helpers validate boundaries and handoff races', async () => {
  assert.deepEqual(typedEntrypoints('http://127.0.0.1:8765', 'file:///EveOS.html', 'both'), [
    'http://127.0.0.1:8765/EveOS.html', 'file:///EveOS.html',
  ]);
  assert.deepEqual(typedEntrypoints('http://127.0.0.1:8765', 'file:///EveOS.html', 'http'), ['http://127.0.0.1:8765/EveOS.html']);
  assert.deepEqual(typedEntrypoints('http://127.0.0.1:8765', 'file:///EveOS.html', 'file'), ['file:///EveOS.html']);
  assert.throws(() => typedEntrypoints('http://127.0.0.1:8765', 'file:///EveOS.html', 'bad'));

  const episode = { spotifyId: 'ep1', spotifyUri: 'spotify:episode:ep1', mediaType: 'episode' };
  const track = { spotifyId: 'tr1', spotifyUri: 'spotify:track:tr1', mediaType: 'track' };
  const zeroObs = { watchJobs: 0, watchRequests: 0, progressRequests: 0, retryTimers: 0, progressTimers: 0, recoveryRequests: 0, recoveryTimers: 0 };
  validateTypedCompletion(episode, { spotifyUri: episode.spotifyUri, mediaType: 'episode' });
  assert.throws(() => validateTypedCompletion(episode, { spotifyUri: track.spotifyUri, mediaType: 'episode' }));
  assertTypedResources(zeroObs, { inFlight: 0, pending: 0 }, true);
  assert.throws(() => assertTypedResources(zeroObs, { inFlight: 1, pending: 0 }, true));

  const origNow = Date.now, origSetTimeout = globalThis.setTimeout;
  let fakeNow = 1_700_000_000_000;
  Date.now = () => fakeNow;
  globalThis.setTimeout = (fn) => { fakeNow += 36000; return origSetTimeout(fn, 0); };
  try {
    let stage = 0, sampleStep = 0;
    const endedEvents = [];
    const makeInitial = (run, gen, dur = 70) => ({
      current: { ownerEpoch: 1, engineEpoch: 1, engine: { generation: gen }, queue: { playbackRunId: run }, playback: { duration: dur } },
    });
    const H = {
      pollNode: async (fn) => { const r = await fn(); if (!r.ok) throw Error(r.reason); return r; },
      jsonRequest: async () => {
        const curMedia = stage === 0 ? episode : track;
        const curGen = stage + 1;
        sampleStep += 1;
        if (sampleStep === 1) return { authState: 'signed-in', transport: { spotifyUri: curMedia.spotifyUri, mediaType: curMedia.mediaType, generation: curGen, currentTime: 2 } };
        if (sampleStep === 2) return { authState: 'signed-in', transport: { spotifyUri: curMedia.spotifyUri, mediaType: curMedia.mediaType, generation: curGen, currentTime: 35 } };
        if (stage === 0 && sampleStep >= 4) return { authState: 'signed-in', transport: { spotifyUri: track.spotifyUri, mediaType: 'track', generation: 2, currentTime: 1 } };
        return { authState: 'signed-in', transport: { spotifyUri: curMedia.spotifyUri, mediaType: curMedia.mediaType, generation: curGen, currentTime: 69 } };
      },
    };
    const cover = { isClosed: () => false, setContent: async () => {}, bringToFront: async () => {}, close: async () => {} };
    const context = {
      newPage: async () => cover,
      newCDPSession: async () => ({
        send: async (m) => (m === 'Browser.getWindowForTarget' ? { windowId: 1 }
          : m === 'Target.getTargetInfo' ? { targetInfo: { targetId: 't-cover' } }
            : { bounds: { windowState: 'minimized' } }),
        detach: async () => {},
      }),
    };
    const page = {
      context: () => context,
      evaluate: async (fn, arg) => {
        const src = String(fn);
        if (src.includes('repeat-one')) return stage === 1;
        if (src.includes('stop-music-group')) return 0;
        if (src.includes('play-music-group')) return 1;
        if (src.includes('visibilityState') && !src.includes('nativeGetter') && !src.includes('queueConnection')) return 'hidden';
        if (src.includes('nativeGetter')) return { visibility: 'hidden', focus: false, ownVisibility: false, nativeGetter: true, visibleViolations: 0, events: [] };
        if (arg && arg.itemId) {
          const ev = { itemId: arg.itemId, run: arg.run, generation: arg.generation, spotifyId: episode.spotifyId, spotifyUri: episode.spotifyUri, mediaType: 'episode', completionId: 'c1', visibility: 'hidden', currentTime: 70, duration: 70, at: 70 };
          endedEvents.push(ev); return ev;
        }
        const curGen = stage + 1, curRun = stage + 1, curMedia = stage === 0 ? episode : track, curItem = stage === 0 ? 'i1' : 'i2';
        const evs = (stage > 0 && sampleStep >= 3) ? [{ itemId: curItem, run: curRun, generation: curGen, spotifyId: curMedia.spotifyId, spotifyUri: curMedia.spotifyUri, mediaType: curMedia.mediaType, completionId: 'c' + curGen, visibility: 'hidden', currentTime: 70, duration: 70, at: 70 }] : [];
        if (evs.length) endedEvents.push(evs[0]);
        return {
          visibility: 'hidden', visibleViolations: 0, queue: { playbackRunId: curRun, isPlaying: true },
          relay: { isOwner: true, ownerEpoch: 1, engineEpoch: 1 }, events: evs,
          volume: { inFlight: 0, pending: 0 }, observation: zeroObs,
        };
      },
    };
    const seq = await qualifyTypedNaturalSequence({
      page, context, H, ids: ['i1', 'i2'], episode, track, initial: makeInitial(1, 1),
      ready: async () => { stage += 1; sampleStep = 0; return makeInitial(stage + 1, stage + 1); },
      volume: async () => ({ ok: true }),
      snapshot: async () => ({ queue: { isPlaying: false }, events: endedEvents }),
      checkpoint: () => {},
    });
    assert.equal(seq.naturalCompletionClaimed, true);
    assert.equal(seq.episode.proof.ended.status, 'Ended');
    assert.equal(seq.trackRepeatOn.proof.ended.status, 'Ended');
    assert.equal(seq.trackRepeatOff.proof.ended.status, 'Ended');
  } finally {
    Date.now = origNow;
    globalThis.setTimeout = origSetTimeout;
  }
});
