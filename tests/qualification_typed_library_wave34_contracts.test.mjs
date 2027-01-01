import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { registerHooks } from 'node:module';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const RESULTS_DIR = path.join(ROOT, 'data/runtime/smoke-results');

function snapshotResultEntries() {
  return new Set(fs.existsSync(RESULTS_DIR) ? fs.readdirSync(RESULTS_DIR) : []);
}

function cleanupNewResultEntries(before) {
  if (!fs.existsSync(RESULTS_DIR)) return;
  for (const name of fs.readdirSync(RESULTS_DIR)) {
    if (!before.has(name)) {
      fs.rmSync(path.join(RESULTS_DIR, name), { recursive: true, force: true });
    }
  }
}

test('audioflix_typed_media_acceptance.mjs: full seek-assisted HTTP+file qualification flow via mocked Playwright', async () => {
  const beforeFiles = snapshotResultEntries();
  const prevArgv = process.argv;
  const prevExit = process.exitCode;
  const prevFetch = globalThis.fetch;
  const origLog = console.log;
  const origErr = console.error;
  const logs = [];

  const epId = '1111111111111111111111';
  const trId = '4cOdK2wGLETKBW3PvgPWqT';
  let helperState = {
    paused: false, currentTime: 10, duration: 120, generation: 1,
    mediaType: 'episode', spotifyId: epId, spotifyUri: `spotify:episode:${epId}`,
    playingCount: 1, desiredVolume: 0.04, lastAppliedAt: 1000, itemIndex: 0, runId: 1,
    events: [], lastVolume: null, tick: 0
  };
  let pageState = { ids: [], group: '' };

  globalThis.__w34TypedBridge = {
    getHelperStatus() {
      helperState.tick += 1;
      if (!helperState.paused) helperState.currentTime += 2;
      return {
        ok: true, helperReachable: true, sessionPresent: true, authState: 'signed-in',
        state: helperState.paused ? 'paused' : 'playing',
        playingCount: helperState.paused ? 0 : 1,
        mediaUris: helperState.paused ? [] : [helperState.spotifyUri],
        desiredVolume: helperState.desiredVolume, lastAppliedAt: helperState.lastAppliedAt,
        transport: {
          spotifyUri: helperState.spotifyUri, mediaType: helperState.mediaType, spotifyId: helperState.spotifyId,
          paused: helperState.paused, currentTime: helperState.currentTime, duration: helperState.duration,
          generation: helperState.generation
        }
      };
    },
    mkPage() {
      return {
        _closed: false, isClosed() { return this._closed; },
        on() {}, goto: async () => {}, bringToFront: async () => {}, waitForFunction: async () => {},
        locator: () => ({ click: async () => {}, count: async () => 1 }),
        evaluate: async (fn, arg) => {
          const s = String(fn);
          if (s.includes('isolated-typed-media-fixture')) {
            pageState.ids = arg.ids; pageState.group = arg.group;
            helperState = {
              paused: false, currentTime: 10, duration: 120, generation: 1,
              mediaType: 'episode', spotifyId: epId, spotifyUri: `spotify:episode:${epId}`,
              playingCount: 1, desiredVolume: 0.02, lastAppliedAt: 1000, itemIndex: 0, runId: 1,
              events: [], lastVolume: null, tick: 0
            };
            return undefined;
          }
          if (s.includes('__eveTypedMediaProbe') && s.includes('originalSend')) return undefined;
          if (s.includes('updateItemVolume')) {
            helperState.desiredVolume = arg.gain;
            helperState.lastAppliedAt += 100;
            helperState.lastVolume = {
              payload: { spotifyUri: helperState.spotifyUri, mediaType: helperState.mediaType, spotifyId: helperState.spotifyId },
              ok: true,
              result: { ok: true, volume: arg.gain, reached: 1, held: true, playingVolumes: [arg.gain] }
            };
            return arg.gain;
          }
          if (s.includes('EveAudioflixAudio.pause()')) { helperState.paused = true; return undefined; }
          if (s.includes('EveAudioflixAudio.playItem')) { helperState.paused = false; return undefined; }
          if (s.includes('EveAudioflixAudio.seek(5)')) { helperState.currentTime = 5; return undefined; }
          if (s.includes('duration - 3')) {
            helperState.events.push({ itemId: pageState.ids[0], spotifyId: epId, spotifyUri: `spotify:episode:${epId}`, mediaType: 'episode', generation: 1, completionId: 'cmp-1', run: 1, visibility: 'visible' });
            helperState.itemIndex = 1; helperState.runId = 2; helperState.generation = 2;
            helperState.mediaType = 'track'; helperState.spotifyId = trId; helperState.spotifyUri = `spotify:track:${trId}`;
            helperState.currentTime = 10; helperState.lastVolume = null;
            return undefined;
          }
          if (s.includes('stop-music-group')) return undefined;
          if (s.includes('queueViewOpen')) {
            return {
              queue: { groupName: pageState.group, entries: pageState.ids.map((id) => ({ id })), currentIndex: helperState.itemIndex, isPlaying: !helperState.paused, playbackRunId: helperState.runId },
              active: true, itemId: pageState.ids[helperState.itemIndex],
              playback: { paused: helperState.paused, currentTime: helperState.currentTime, duration: helperState.duration },
              engine: { spotifyUri: helperState.spotifyUri, mediaType: helperState.mediaType, spotifyId: helperState.spotifyId, generation: helperState.generation },
              isOwner: true, ownerEpoch: 1, engineEpoch: 1,
              volume: { inFlight: 0, pending: 0 }, observation: { watchJobs: 1 },
              queueViewOpen: false, events: helperState.events, lastVolume: helperState.lastVolume
            };
          }
          return undefined;
        }
      };
    }
  };

  const hooks = registerHooks({
    resolve(specifier, ctx, next) {
      if (ctx.parentURL?.includes('/audioflix_typed_media_acceptance.mjs')) {
        if (specifier === 'playwright') return { url: 'w34-tm:pw', shortCircuit: true };
        if (specifier === '../smoke/audioflix_spotify_long_queue_live_support.mjs') return { url: 'w34-tm:lq', shortCircuit: true };
        if (specifier === '../smoke/audioflix_spotify_live_isolation.shared.js') return { url: 'w34-tm:iso', shortCircuit: true };
        if (specifier === './audioflix_file_pairing.shared.mjs') return { url: 'w34-tm:pair', shortCircuit: true };
        if (specifier === './audioflix_typed_natural.shared.mjs') return { url: 'w34-tm:nat', shortCircuit: true };
        if (specifier === '../smoke/audioflix_spotify_long_queue_natural.mjs') return { url: 'w34-tm:settle', shortCircuit: true };
      }
      return next(specifier, ctx);
    },
    load(url, ctx, next) {
      if (url === 'w34-tm:pw') return { format: 'module', shortCircuit: true, source: 'export const chromium = { launch: async () => ({ newContext: async () => ({ newPage: async () => globalThis.__w34TypedBridge.mkPage(), close: async () => {} }), close: async () => {} }) };' };
      if (url === 'w34-tm:lq') return { format: 'module', shortCircuit: true, source: 'export const createLongQueueHarness = () => ({ validateUrls(){}, ensureManagedEngine: async () => ({ status: { authState: "signed-in" }, startedBySmoke: false }), waitForControllerHydration: async () => {}, disposeControllerProbe: async () => {}, assertFixtureQueue(){}, jsonRequest: async () => globalThis.__w34TypedBridge.getHelperStatus() });' };
      if (url === 'w34-tm:iso') return { format: 'module', shortCircuit: true, source: 'export const validateBackendUrls = () => {}; export const installBackendWriteBarrier = async () => ({ proveBlocked: async () => {}, summary: () => ({ blocked: 0 }) }); export const readBackendAudioflixSnapshot = async (fn) => { await fn(); return { hash: "same" }; }; export const assertBackendAudioflixUnchanged = () => {};' };
      if (url === 'w34-tm:pair') return { format: 'module', shortCircuit: true, source: 'export const approveOwnFileSession = async () => ({ paired: true });' };
      if (url === 'w34-tm:nat') return { format: 'module', shortCircuit: true, source: 'export const qualifyTypedNaturalSequence = async () => ({ naturalCompletionClaimed: true }); export const typedEntrypoints = (base, fileUrl) => [base + "/EveOS.html", fileUrl];' };
      if (url === 'w34-tm:settle') return { format: 'module', shortCircuit: true, source: 'export const settleNaturalProbe = async () => ({ settled: true });' };
      return next(url, ctx);
    }
  });

  globalThis.fetch = async () => ({ ok: true, status: 200, json: async () => ({ ok: true, state: { audioflix: { music: [] } } }) });
  console.log = (...a) => logs.push(a.join(' '));
  console.error = (...a) => logs.push('ERR:' + a.join(' '));
  try {
    process.argv = ['node', 'audioflix_typed_media_acceptance.mjs', '--take-over', `--episode=spotify:episode:${epId}`, `--track=${trId}`];
    process.exitCode = 0;
    await import('../tools/qualification/audioflix_typed_media_acceptance.mjs?w34=run');
    for (let i = 0; i < 120 && !logs.some((l) => l.includes('AUDIOFLIX_TYPED_MEDIA_ACCEPTANCE_')); i++) {
      await new Promise((r) => setTimeout(r, 20));
    }
    assert.ok(logs.some((l) => l.includes('AUDIOFLIX_TYPED_MEDIA_ACCEPTANCE_OK')), logs.join('\n'));
  } finally {
    delete globalThis.__w34TypedBridge;
    hooks.deregister();
    globalThis.fetch = prevFetch;
    console.log = origLog;
    console.error = origErr;
    process.argv = prevArgv;
    process.exitCode = prevExit;
    cleanupNewResultEntries(beforeFiles);
  }
});

test('audioflix_library_local_acceptance.mjs: real + soak qualification flow via mocked Playwright', async () => {
  const beforeFiles = snapshotResultEntries();
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'w34-lib-'));
  const backupFile = path.join(tmpDir, 'music-backup.json');
  fs.writeFileSync(backupFile, JSON.stringify({
    data: {
      music: [{ id: 'm1', title: 'Track One', folder: 'Synth', url: 'https://cdn.test/1.mp3', volume: 0.5, duration: 120 }],
      musicGroups: ['Synth'], musicFolders: ['Synth']
    }
  }));
  const prevArgv = process.argv;
  const prevExit = process.exitCode;
  const prevFetch = globalThis.fetch;
  const origLog = console.log;
  const origErr = console.error;
  const logs = [];

  globalThis.__w34LibBridge = {
    mkContext() {
      let expanded = false;
      let searchVal = '';
      const mkLoc = (sel) => ({
        click: async () => { if (sel.includes('group-title')) expanded = !expanded; },
        fill: async (v) => { searchVal = v; },
        inputValue: async () => searchVal,
        focus: async () => {},
        scrollIntoViewIfNeeded: async () => {},
        waitFor: async () => {},
        boundingBox: async () => ({ x: 10, y: 10, width: 100, height: 20 }),
        count: async () => (sel.includes('item-card') ? (expanded ? 1 : 0) : 1),
        first: () => mkLoc(sel), last: () => mkLoc(sel), locator: (s) => mkLoc(s),
        textContent: async () => '1 of 1 tracks', getAttribute: async () => 'm1', evaluate: async () => {}
      });
      return {
        route: async () => {}, routeWebSocket: async () => {}, addInitScript: async () => {}, close: async () => {},
        newCDPSession: async () => ({ send: async () => ({ nodes: 10, usedSize: 100 }), detach: async () => {} }),
        newPage: async () => ({
          _closed: false, isClosed() { return this._closed; },
          on() {}, goto: async () => {}, waitForFunction: async () => {}, waitForSelector: async () => {},
          waitForTimeout: async () => {}, keyboard: { press: async () => {} },
          mouse: { move: async () => {}, down: async () => {}, up: async () => {} },
          locator: (sel) => mkLoc(sel), screenshot: async () => {}, content: async () => '<html></html>',
          evaluate: async (fn) => {
            const s = String(fn);
            if (s.includes('eventBusScript')) return { eventBusKeys: ['subscribe'], subscribe: 'function', lexicalSubscribe: 'function', isStub: false, isEmergency: false, eventBusScript: [] };
            if (s.includes('__libraryWindowErrors') && !s.includes('loadingIndicator')) return [];
            if (s.includes('loadingIndicator')) return { expanded: false, error: false, message: '', errors: [] };
            if (s.includes('replaceState')) return { installMs: 1, music: 1, groups: 1, folders: 1 };
            if (s.includes('musicPortConnections')) return { music: [['m1', 'Synth', undefined, undefined, undefined]], folders: ['Synth'], groups: ['Synth'], parents: {}, map: {}, playlists: [], ports: [], bindings: {} };
            if (s.includes('largestGroupCount')) return { id: 'm1', group: 'Synth', count: 1, volume: 0.5, query: 'Track One', largestGroupCount: 1 };
            if (s.includes('sameNode')) return { sameNode: true, focus: true, liveVolume: 0.5, stateVolume: 0.5, sliderVolume: 0.5, scrollDelta: 0 };
            if (s.includes('__libraryLongTasks')) return [];
            return undefined;
          }
        })
      };
    }
  };

  const hooks = registerHooks({
    resolve(specifier, ctx, next) {
      if (ctx.parentURL?.includes('/audioflix_library_local_acceptance.mjs')) {
        if (specifier === 'playwright') return { url: 'w34-ll:pw', shortCircuit: true };
        if (specifier === '../smoke/audioflix_spotify_live_isolation.shared.js') return { url: 'w34-ll:iso', shortCircuit: true };
        if (specifier === './audioflix_library_soak.mjs') return { url: 'w34-ll:soak', shortCircuit: true };
        if (specifier === './audioflix_source_identity.mjs') return { url: 'w34-ll:src', shortCircuit: true };
        if (specifier === './audioflix_library_synthetic_audio.mjs') return { url: 'w34-ll:syn', shortCircuit: true };
        if (specifier === './audioflix_library_environment.mjs') return { url: 'w34-ll:env', shortCircuit: true };
      }
      return next(specifier, ctx);
    },
    load(url, ctx, next) {
      if (url === 'w34-ll:pw') return { format: 'module', shortCircuit: true, source: 'export const chromium = { launch: async () => ({ newContext: async () => globalThis.__w34LibBridge.mkContext(), close: async () => {} }) };' };
      if (url === 'w34-ll:iso') return { format: 'module', shortCircuit: true, source: 'export const installBackendWriteBarrier = async () => ({ proveBlocked: async () => {}, summary: () => ({ allowedPlaybackCount: 0 }) }); export const readBackendAudioflixSnapshot = async (fn) => { await fn(); return { h: 1 }; }; export const assertBackendAudioflixUnchanged = () => {};' };
      if (url === 'w34-ll:soak') return { format: 'module', shortCircuit: true, source: 'export const installLibrarySoakInstrumentation = () => {}; export const attachSoakConsole = () => ({}); export const runLibrarySoak = async (_r, o) => ({ label: o.label, budgetPassed: true }); export const scaleSoakFixture = (n) => ({ music: [{ id: "s0", title: "S", folder: "F" }], musicGroups: [], musicFolders: [] });' };
      if (url === 'w34-ll:src') return { format: 'module', shortCircuit: true, source: 'export const verifyQualificationSource = async () => ({ ok: true }); export const attachBrowserSourceIdentity = () => ({ verifyLoaded: async () => ({ unobservedFiles: [] }) });' };
      if (url === 'w34-ll:syn') return { format: 'module', shortCircuit: true, source: 'export const installSyntheticAudioFixtureBridge = () => {};' };
      if (url === 'w34-ll:env') return { format: 'module', shortCircuit: true, source: 'export const captureQualificationEnvironment = () => ({}); export const captureQualificationBrowser = async () => {}; export const qualificationLaunchOptions = () => ({}); export const qualificationContextOptions = () => ({}); export const recordQualificationCohort = () => {};' };
      return next(url, ctx);
    }
  });

  globalThis.fetch = async () => ({ ok: true, status: 200, json: async () => ({ ok: true, state: {} }) });
  console.log = (...a) => logs.push(a.join(' '));
  console.error = (...a) => logs.push('ERR:' + a.join(' '));
  try {
    process.argv = ['node', 'audioflix_library_local_acceptance.mjs', '--source', backupFile, '--entrypoint=http', '--skip-scale', '--soak', '--soak-iterations=2'];
    process.exitCode = 0;
    await import('../tools/qualification/audioflix_library_local_acceptance.mjs?w34=run');
    assert.ok(logs.some((l) => l.includes('AUDIOFLIX_LIBRARY_LOCAL_ACCEPTANCE_OK')), logs.join('\n'));
  } finally {
    delete globalThis.__w34LibBridge;
    hooks.deregister();
    globalThis.fetch = prevFetch;
    console.log = origLog;
    console.error = origErr;
    process.argv = prevArgv;
    process.exitCode = prevExit;
    cleanupNewResultEntries(beforeFiles);
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});
