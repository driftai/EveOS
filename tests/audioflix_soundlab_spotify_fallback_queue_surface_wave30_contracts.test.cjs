'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

test('audioflix.soundlab.ui.events: inputs, changes, midi, presets, locks, auto, and actions', async () => {
  const code = fs.readFileSync(path.join(ROOT, 'js/modules/features/audioflix/audioflix.soundlab.ui.events.js'), 'utf8');
  const calls = [];
  const stateObj = {
    config: { bpm: 120, scale: 'C', lockedParams: { bpm: false }, autoParams: { bpm: false } },
    prompts: [{ id: 'p1', text: 'ambient', weight: 1, color: '#fff', cc: 1, locked: false }],
    recordingName: 'rec1',
  };
  let recordingActive = false;

  const outputEl = { textContent: '' };
  const presetNameEl = { value: 'My Scene' };
  const presetSelEl = { value: 'preset-1' };
  const presetFileEl = { clicked: 0, click() { this.clicked += 1; } };
  const rootEl = {
    querySelector(sel) {
      if (sel.includes('data-sf-prompt-weight') || sel.includes('data-sf-output')) return outputEl;
      if (sel === '[data-sf-preset-name]') return presetNameEl;
      if (sel === '[data-sf-preset-select]') return presetSelEl;
      if (sel === '[data-sf-field="preset-file"]') return presetFileEl;
      return null;
    },
  };
  const knobProps = {};
  const makeTarget = (extra = {}) => ({
    value: '', type: 'range', min: '0', max: '200', checked: false, dataset: {},
    closest(sel) {
      if (sel === '[data-audioflix-soundlab]') return rootEl;
      if (sel === '.sonic-forge-knob-shell') return { style: { setProperty: (k, v) => { knobProps[k] = v; } } };
      return null;
    },
    ...extra,
  });

  const windowObj = {
    EveAudioflixSoundLabState: {
      ensure: () => stateObj,
      update: (patch, reason) => { calls.push(['update', reason]); Object.assign(stateObj, patch); return stateObj; },
      updatePrompt: (id, patch) => { calls.push(['updatePrompt', id, patch]); Object.assign(stateObj.prompts[0], patch); },
      addPrompt: () => calls.push('addPrompt'),
      removePrompt: (id) => calls.push(['rmPrompt', id]),
      lockableParamKeys: () => ['bpm'],
      savePreset: (n) => calls.push(['savePreset', n]),
      loadPreset: (id) => { calls.push(['loadPreset', id]); return stateObj; },
      removePreset: (id) => calls.push(['rmPreset', id]),
    },
    EveAudioflixSoundLabEngine: {
      rebaseDrift: (d) => calls.push(['rebase', d.kind]),
      queueSteering: (o) => calls.push(['steer', !!o?.resetContext]),
      applySteering: async () => calls.push('applySteer'),
      applyScene: () => calls.push('applyScene'),
      setMasterVolume: (v, p) => calls.push(['vol', v, p]),
      connect: async () => calls.push('connect'),
      disconnect: async () => calls.push('disconnect'),
      play: async () => calls.push('play'),
      pause: async () => calls.push('pause'),
      stop: async () => calls.push('stop'),
      resetContext: () => calls.push('reset'),
    },
    EveAudioflixSoundLabMidi: {
      setEnabled: async (v) => { if (!v) throw new Error('midi off err'); calls.push(['midi', v]); },
      selectInput: async (v) => calls.push(['midiIn', v]),
    },
    EveAudioflixSoundLabPresets: {
      importFile: async (f) => calls.push(['import', f?.name]),
      exportScenes: () => calls.push('export'),
    },
    EveAudioflixSoundLabReferenceScenes: { promptDjStarter: () => ({ activePresetId: 'dj' }) },
    EveAudioflixSoundLabRecording: {
      getStatus: () => ({ recording: recordingActive }),
      start: async () => { recordingActive = true; calls.push('recStart'); },
      stop: async () => { recordingActive = false; calls.push('recStop'); },
      download: (n) => calls.push(['recDl', n]),
      addToLibrary: async () => calls.push('recLib'),
    },
    EveAudioflix: { render: () => calls.push('render') },
  };
  const ctx = { window: windowObj, CSS: { escape: (s) => String(s) }, Number, Math, Object, String, Date };
  vm.runInNewContext(code, ctx, { filename: 'audioflix.soundlab.ui.events.js' });

  const ev = windowObj.EveAudioflixSoundLabUiEvents;
  assert.equal(ev.handleInput(makeTarget({ dataset: { sfField: 'prompt-weight', sfPrompt: 'p1' }, value: '1.5' })), true);
  assert.equal(ev.handleInput(makeTarget({ dataset: { sfField: 'config', sfConfig: 'bpm' }, value: '140' })), true);
  assert.equal(ev.handleInput(makeTarget({ dataset: { sfField: 'master-volume' }, value: '0.7' })), true);
  assert.equal(ev.handleInput(makeTarget({ dataset: { sfField: 'prompt-text' } })), true);

  await ev.handleChange(makeTarget({ dataset: { sfField: 'prompt-text', sfPrompt: 'p1' }, value: 'chill' }));
  await ev.handleChange(makeTarget({ dataset: { sfField: 'prompt-color', sfPrompt: 'p1' }, value: '#00f' }));
  await ev.handleChange(makeTarget({ dataset: { sfField: 'prompt-cc', sfPrompt: 'p1' }, value: '7' }));
  await ev.handleChange(makeTarget({ dataset: { sfField: 'visualizer-mode' }, value: 'bars' }));
  await ev.handleChange(makeTarget({ dataset: { sfField: 'master-volume' }, value: '0.8' }));
  await ev.handleChange(makeTarget({ dataset: { sfField: 'recording-name' }, value: 'take2' }));
  await ev.handleChange(makeTarget({ dataset: { sfField: 'recording-dir' }, value: 'C:\\rec' }));
  await ev.handleChange(makeTarget({ dataset: { sfField: 'midi-enabled' }, checked: true }));
  const badMidi = makeTarget({ dataset: { sfField: 'midi-enabled' }, checked: false });
  await ev.handleChange(badMidi);
  assert.equal(badMidi.checked, false);
  await ev.handleChange(makeTarget({ dataset: { sfField: 'midi-input' }, value: 'in1' }));
  const fileEl = makeTarget({ dataset: { sfField: 'preset-file' }, files: [{ name: 's.json' }], value: 'x' });
  await ev.handleChange(fileEl);
  assert.equal(fileEl.value, '');

  const actions = [
    ['soundlab-connect'], ['soundlab-disconnect'], ['soundlab-play'], ['soundlab-pause'],
    ['soundlab-stop'], ['soundlab-reset'], ['soundlab-add-prompt'],
    ['soundlab-control-view', { sfView: 'knobs' }], ['soundlab-prompt-view', { sfView: 'focus' }],
    ['soundlab-toggle-auto', { sfAuto: 'bpm' }], ['soundlab-toggle-lock', { sfLock: 'bpm' }],
    ['soundlab-toggle-prompt-lock', { sfPrompt: 'p1' }], ['soundlab-promptdj-starter'],
    ['soundlab-remove-prompt', { sfPrompt: 'p1' }], ['soundlab-save-preset'],
    ['soundlab-load-preset'], ['soundlab-remove-preset'], ['soundlab-export-presets'],
    ['soundlab-import-presets'], ['soundlab-toggle-record'], ['soundlab-toggle-record'],
    ['soundlab-download-recording'], ['soundlab-save-recording'],
  ];
  for (const [afAction, extra] of actions) {
    await ev.handleAction(makeTarget({ dataset: { afAction, ...(extra || {}) } }));
  }
  assert.equal(presetFileEl.clicked, 1);
  assert.ok(calls.includes('recStart') && calls.includes('recStop'));
});

test('audioflix.spotify.fallback, edge.queue & engine-surface contracts', async () => {
  const fbCode = fs.readFileSync(path.join(ROOT, 'js/modules/features/audioflix/audioflix.spotify.fallback.js'), 'utf8');
  const eqCode = fs.readFileSync(path.join(ROOT, 'js/modules/features/audioflix/audioflix.spotify.edge.queue.js'), 'utf8');
  const esCode = fs.readFileSync(path.join(ROOT, 'js/modules/features/audioflix/audioflix.spotify.engine-surface.js'), 'utf8');

  // 1. Spotify fallback
  const tracks = [{ id: 't1', title: 'Track 1', sourceProvider: 'spotify', url: 'https://open.spotify.com/track/123', folder: 'F1', localizations: [] }];
  let nativeShouldFail = true;
  const fbUpdates = [];
  const fbWin = {
    showToast() {},
    EveAudioflixState: {
      ensure: () => ({ music: tracks }),
      updateItem: (_k, id, patch) => { fbUpdates.push([id, patch]); Object.assign(tracks[0], patch); },
      flush: () => {},
    },
    EveAudioflixNative: {
      localizeTrack: async (tr, _dir, opts) => {
        if (nativeShouldFail) return { ok: false, error: 'drm' };
        return { ok: true, filePath: 'C:\\music\\t1.mp3', resolver: opts.method, matchedUrl: 'https://yt.test/1' };
      },
    },
    EveAudioflixLocalize: {
      collectScope: () => tracks,
      localizeCandidates: () => tracks,
      recalibrateScopePath: async () => {},
      effectiveLocalPath: (t) => t.localizations[0]?.path || '',
      localizeScope: async () => {
        await fbWin.EveAudioflixNative.localizeTrack(tracks[0], 'C:\\music', {});
        return { ok: false, done: 0, failed: 1, total: 1, targetDir: 'C:\\music', lastError: 'drm' };
      },
    },
    EveAudioflixUiForms: { create: () => () => 'base' },
    EveAudioflixUiActionsLocalize: { create: () => async () => false },
    EveAudioflixUiLocalize: { create: () => ({ renderLocalizeForm: () => '<form></form>', renderSongLocalizations: () => '<div>base</div>' }) },
  };
  vm.runInNewContext(fbCode, { window: fbWin, FormData: class { constructor(f) { this.m = f._data; } get(k) { return this.m[k]; } }, Array, Object, String, Number, Math, Date, Set });

  const stdRes = await fbWin.EveAudioflixLocalize.localizeScope('folder', 'F1', 'C:\\music');
  assert.equal(stdRes.fallbackEligible, 1);
  assert.equal(fbWin.EveAudioflixLocalize.getSpotifyRecovery().failures.length, 1);
  const ui = fbWin.EveAudioflixUiLocalize.create({ esc: (s) => String(s), getLocalizeFormOpen: () => ({ scope: 'folder', key: 'F1' }) });
  assert.match(ui.renderLocalizeForm(), /Spotify recovery available/);

  nativeShouldFail = false;
  const actCtx = { playbackStatus: '', rerender() {}, localizeFormOpen: {} };
  const handleAct = fbWin.EveAudioflixUiActionsLocalize.create(actCtx);
  await handleAct({}, 'retry-spotify-fallback');
  assert.equal(fbWin.EveAudioflixLocalize.getSpotifyRecovery(), null);
  assert.match(ui.renderSongLocalizations(tracks[0]), /Independent-source localization/);
  await handleAct({ closest: () => ({ dataset: { afScope: 'folder', afKey: 'F1' }, _data: { targetDir: 'C:\\music', mode: 'link', mediaFormat: 'audio' } }) }, 'localize-spotify-fallback-scope');
  await handleAct({}, 'dismiss-spotify-recovery');

  // 2. Spotify Edge Queue
  const eqListeners = new Map();
  const sStore = new Map();
  const eqRequests = [];
  const beacons = [];
  let qSnap = { isPlaying: true, playbackRunId: 7, currentIndex: 0, entries: [{ id: 't1' }, { id: 't2' }] };
  const eqTracks = [
    { id: 't1', url: 'https://open.spotify.com/track/1' },
    { id: 't2', url: 'https://open.spotify.com/track/2' },
  ];
  const eqWin = {
    addEventListener(t, fn) { if (!eqListeners.has(t)) eqListeners.set(t, []); eqListeners.get(t).push(fn); },
    EveAudioflix: { queueConnection: { snapshot: () => qSnap, adoptManagedSpotify: () => true } },
    EveAudioflixState: { ensure: () => ({ music: eqTracks, nativeBridgeBase: 'http://127.0.0.1:8765' }), updateItem() {} },
    EveAudioflixPlaybackPolicy: { resolve: () => ({ spotifyMethod: 'embed' }) },
    EveAudioflixSpotifyMedia: { fromItem: (t) => ({ spotifyUri: 'spotify:track:' + t.id }) },
    EveAudioflixSpotifyEdge: { snapshot: () => ({ active: true }), adoptQueueReceipt() {} },
    EveAudioflixLibraryNext: { setHealth() {} },
    EveAudioflixNative: {
      request: async (url, init) => {
        eqRequests.push([url, init.body ? JSON.parse(init.body) : null]);
        if (url.endsWith('/status')) return { running: true, identity: 'spotify:track:t1', mediaRevision: 3 };
        return { ok: true, bridgeReached: true, queueLease: { leaseId: 'L1', runId: 7, state: 'active', index: 0, itemId: 't1' } };
      },
    },
  };
  const eqCtx = {
    window: eqWin,
    document: { visibilityState: 'visible' },
    sessionStorage: { getItem: (k) => sStore.get(k) ?? null, setItem: (k, v) => sStore.set(k, v), removeItem: (k) => sStore.delete(k) },
    navigator: { sendBeacon: (u, b) => beacons.push([u, b]) },
    crypto: { getRandomValues: (a) => a.fill(0xab) },
    fetch: async () => ({ ok: true }),
    Blob, Uint8Array, Set, Map, Array, Object, String, Number, JSON, Date,
    setInterval: () => 1, queueMicrotask: (fn) => fn(), console: { info() {}, warn() {} },
  };
  vm.runInNewContext(eqCode, eqCtx, { filename: 'audioflix.spotify.edge.queue.js' });
  const eq = eqWin.EveAudioflixSpotifyEdgeQueue;
  assert.equal(await eq.claimPageOwner({ running: true, mediaRevision: 3, identity: 'spotify:track:t1' }), true);
  assert.equal(await eq.arm(), true);
  assert.equal(eq.isDelegated(), true);
  assert.equal(eq.reconcile({
    edgeQueue: {
      leaseId: 'L1', runId: 7, state: 'active', index: 1, itemId: 't2',
      failures: [{ itemId: 't1', revision: 1, kind: 'provider-track-unavailable', reason: 'geo' }],
    },
  }), true);
  for (const fn of eqListeners.get('pagehide') || []) fn();
  assert.equal(beacons.length, 1);

  // 3. Spotify Engine Surface
  const esListeners = new Map();
  const createdBtns = [];
  const hostEl = { children: [], classList: { add() {}, remove() {} }, replaceChildren() { this.children = []; }, appendChild(c) { this.children.push(c); return c; } };
  const esStatus = [];
  const esWin = {
    addEventListener(t, fn) { if (!esListeners.has(t)) esListeners.set(t, []); esListeners.get(t).push(fn); },
    EveAudioflixSpotifyMedia: { fromItem: (it) => (it?.spotify ? { spotifyUri: it.spotify } : null) },
    EveAudioflixSpotifyRemote: { snapshot: () => ({ connected: true, base: 'http://127.0.0.1:8765', lastState: { managed: { presentation: 'hidden' }, engine: { status: 'Playing' } } }) },
    EveAudioflixSpotifyAnyBrowser: { ready: true, snapshot: () => ({ active: true, item: { id: 's1', spotify: 'spotify:track:1', title: 'S1' }, playback: { paused: false, currentTime: 5, duration: 100 } }) },
    EveAudioflixSpotifyManagement: {
      setPresentation: async () => ({ ok: true }),
      restart: async () => ({ serviceRestarted: true }),
      stopEngine: async () => ({ ok: true }),
    },
    EveAudioflixProviderCaptureUi: { armManagedSpotify: async () => ({ message: 'armed' }) },
    EveAudioflixInternalPlayer: {
      createController: () => ({
        open: () => hostEl,
        setStatus: (m) => esStatus.push(m),
        setVisualVisible() {}, setQueue() {}, sync() {}, setVolume() {}, hide() {}, isOpen: () => true,
      }),
    },
    EveAudioflixAudio: {
      ready: true,
      openInternalView: async () => 'legacy',
      hideInternalView() {},
      playItem: async () => true,
      pause: async () => true,
      seek() {},
      updateItemVolume() {},
    },
    EveAudioflixPlaybackPolicy: { resolve: () => ({ spotifyMethod: 'managed' }) },
    EveAudioflix: { queueConnection: { snapshot: () => ({ entries: [], currentIndex: -1 }) } },
  };
  const esCtx = {
    window: esWin,
    document: {
      createElement(tag) {
        const el = {
          tagName: tag.toUpperCase(), style: {}, dataset: {}, isConnected: true, children: [],
          contentWindow: { postMessage() {} },
          setAttribute() {}, append(...items) { this.children.push(...items); },
          addEventListener(t, fn) { if (t === 'click') this._click = fn; },
          remove() {},
        };
        if (tag === 'button') createdBtns.push(el);
        return el;
      },
    },
    URL, Object, String, Number, Array, Boolean, setTimeout: () => 1,
  };
  vm.runInNewContext(esCode, esCtx, { filename: 'audioflix.spotify.engine-surface.js' });
  await esWin.EveAudioflixAudio.openInternalView({ id: 's1', spotify: 'spotify:track:1', title: 'S1' });
  assert.equal(esWin.EveAudioflixSpotifyEngineSurface.snapshot().open, true);
  // Click presentation, capture, restart (2 clicks confirm), and stop buttons
  for (const b of createdBtns) await b._click?.();
  const restartBtn = createdBtns.find((b) => b.textContent === 'Confirm restart');
  if (restartBtn) await restartBtn._click();
  assert.ok(esStatus.some((m) => /restarted and is idle/.test(m)));
  esWin.EveAudioflixSpotifyEngineSurface.hide();
});
