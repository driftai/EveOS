import test from 'node:test';
import assert from 'node:assert/strict';
import module from 'node:module';

// Virtual module overrides for browser-coupled Piano web sub-modules and search-monitor shared runtime.
const apiCalls = [];
const sharedCalls = [];
const sharedState = {
  session: { startedServices: ['web', 'localMoe'] },
  failStage: '',
  serviceRunning: true,
  modelReady: true,
  tloCanChat: true
};
globalThis.__wave32ApiCalls = apiCalls;
globalThis.__wave32SharedCalls = sharedCalls;
globalThis.__wave32SharedState = sharedState;

const PIANO_API_STUB = `
const calls = globalThis.__wave32ApiCalls;
export const api = {
  parse: async (sheet) => { calls.push(['parse', sheet]); return { events: 4, notes: 6, chords: 1, pauses: 1 }; },
  preview: async () => ({ events: [{ key: 'a', at_ms: 0, duration_ms: 50 }] }),
  previewPerformance: async () => ({ events: [{ key: 'a', at_ms: 0, duration_ms: 50 }] }),
  play: async (p) => { calls.push(['play', p.title]); return { ok: true }; },
  playPerformance: async (p) => { calls.push(['playPerformance', p.title]); return { ok: true }; },
  pause: async () => ({ paused: true }),
  stop: async () => ({ resume_event: 2 }),
  seek: async (idx) => ({ event_index: idx }),
  status: async () => ({ status: 'playing', current_index: 2, total_events: 4, current_token: 'a', message: 'Playing' }),
  windows: async () => ({ windows: [{ hwnd: 101, title: 'Roblox Piano' }] }),
  providers: async () => ({ providers: [{ id: 'p1', name: 'Sheets' }] }),
  search: async (q) => ({ results: [{ title: 'Nocturne', provider: 'p1', provider_name: 'Sheets', url: 'https://example.test/s1', video_url: 'https://youtu.be/abc' }], errors: {} }),
  importSheet: async () => ({ title: 'Nocturne', sheet: 'a b c', recommended_interval_ms: 120 }),
  saveSong: async (s) => { calls.push(['saveSong', s.title]); return { song: { id: 'song-1', ...s } }; },
  songs: async () => ({ songs: [{ id: 'song-1', title: 'Saved Piece', sheet: 'a b', source: 'manual' }] }),
  deleteSong: async (id) => { calls.push(['deleteSong', id]); return { ok: true }; }
};
`;

const PIANO_HELPERS_STUB = `
export class PerformanceRecorder {
  constructor(cb) { this.cb = cb; this.events = []; this.recording = false; }
  start() { this.recording = true; this.cb(this.snapshot()); }
  stop() { this.recording = false; const s = this.snapshot(); this.cb(s); return s; }
  load(ev) { this.events = ev; }
  clear() { this.events = []; this.cb(this.snapshot()); }
  snapshot() { return { recording: this.recording, events: this.events, duration_ms: 500 }; }
}
export function bindPhysicalPiano() {}
export function setupPianoControls() { return { prepareSound: async () => {} }; }
export class InternalPreviewPlayer {
  constructor() { this.native = { enabled: () => false }; }
  async unlock() {}
  start() {}
  reset() {}
  togglePause() { return true; }
  stop() { return { resume_event: 2 }; }
  seek(v) { return v; }
  status() { return { status: 'playing', current_index: 2, total_events: 4, current_token: 'c', message: 'Internal' }; }
}
export function actionButton(label, cls, fn) { const b = document.createElement('button'); b.textContent = label; b.className = cls; b.addEventListener('click', fn); return b; }
export function escapeHtml(v) { return String(v ?? ''); }
export function formatTime(ms) { return Math.round((ms || 0) / 1000) + 's'; }
export function resultNode(_tpl, title, sub, actions) { const d = document.createElement('div'); d.textContent = title + ' ' + sub; for (const a of actions || []) d.append(a); return d; }
export function setupYoutubePiano() { return { transcribe() {}, showDiagnostics() {} }; }
export function setupLibraryTransfer() { return { exportSong() {} }; }
export function setupSheetWorkspace({ onLoad }) { return { stage: (s, r) => onLoad(s, r), load: (s, r) => onLoad(s, r) }; }
export function setupBulkConversion() {}
export function setupPlaybackScrollRestore() { return { onStatus() {} }; }
export function setupPianoPlaybackOverrides() { return { changeInternalMode() {}, applySongSettings() {} }; }
export function setupNativeQueuePresentation() {}
export function setupPianoFrontendAppBridge(bridge) { globalThis.__wave32PianoBridge = bridge; return { restoreTargetWindow: () => null, persistTargetWindow: () => {} }; }
`;

const SHARED_RUNTIME_STUB = `
const st = globalThis.__wave32SharedState;
const log = globalThis.__wave32SharedCalls;
export const ROOT = process.cwd();
export const PORTS = { LOCAL_MOE_HARNESS_PORT: 18080 };
export const SEARCH_MONITOR_SERVICES = {
  web: { label: 'EveOS Web', port: 8765 },
  localMoe: { label: 'Local MoE', port: 8091, runtimePort: 18080 },
  nexusBrowser: { label: 'Nexus Browser', port: 9088, websocketPort: 9089 },
  gemini: { label: 'Gemini Backend', port: 8767 }
};
export function clearRuntimeSession() { st.session = { startedServices: [] }; log.push('clearSession'); }
export async function configureHeadedServices(w) { log.push(['configure', w]); }
export async function ensureControlPlane() { return { started: false }; }
export async function ensureLocalModelRuntime() { log.push('ensureLocalModel'); }
export function gitHead() { return 'deadbeef'; }
export async function requestJson(url) { log.push(['requestJson', url]); return { ok: true, payload: {} }; }
export function runtimeSession() { return st.session; }
export async function runtimeSnapshot(extra = {}) {
  return {
    head: 'deadbeef', control: { service: 'eveos-control-plane' },
    services: {
      web: { status: { running: st.serviceRunning, state: st.serviceRunning ? 'running' : 'stopped', owned: true }, identity: { ready: st.serviceRunning } },
      localMoe: { status: { running: true, state: 'running', owned: true }, identity: { ready: true } },
      nexusBrowser: { status: { running: true, state: 'running', owned: true, extensionConnected: true, onlineTargets: 1, localTargets: 1, dexRooms: 1 }, identity: { ready: true } }
    },
    localMoe: { runtime: { ready: st.modelReady } },
    tlo: { state: 'ready', canChat: st.tloCanChat, agent: { activeModelId: 'tlo-1' } },
    logs: { 'Local-MoE-Harness/logs/out.log': ['line1'], 'eveos-web.log': ['line2'] },
    ...extra
  };
}
export async function serviceStatus(n) { return { running: true, state: 'running', name: n }; }
export async function startService(n, _t, cb) { cb?.({ running: false, state: 'stopped' }); log.push(['start', n]); return { started: true, status: { running: true, state: 'running' } }; }
export async function stopService(n) { log.push(['stop', n]); return { status: { running: false, state: 'stopped' } }; }
export async function waitForTloReady() { return { agent: { activeModelId: 'tlo-1' } }; }
export function writeRuntimeSession(s) { st.session = s; log.push('writeSession'); }
export function writeSnapshot(_s, label) { log.push(['writeSnapshot', label]); return { json: 'snap.json', last: 'last.json' }; }
`;

const PIANO_MOCK_FILES = new Set([
  './piano_frontend_app_bridge.js', './piano.js', './piano_controls.js', './internal_preview.js',
  './ui_helpers.js', './youtube_piano.js', './library_transfer.js', './sheet_workspace.js',
  './bulk_conversion.js', './playback_scroll_restore.js', './piano_playback_overrides.js', './piano_queue_presentation.js'
]);

const hooks = module.registerHooks({
  resolve(specifier, context, nextResolve) {
    if (context.parentURL?.includes('/tools/Piano-Auto-Player/web/app.js')) {
      if (specifier === './api.js') return { url: 'virtual:piano-api', shortCircuit: true };
      if (PIANO_MOCK_FILES.has(specifier)) return { url: `virtual:piano-helper:${specifier}`, shortCircuit: true };
    }
    if (context.parentURL?.includes('/tools/runtime/search-monitor-runtime.mjs') && specifier === './search-monitor-runtime.shared.mjs') {
      return { url: 'virtual:search-monitor-shared', shortCircuit: true };
    }
    return nextResolve(specifier, context);
  },
  load(url, context, nextLoad) {
    if (url === 'virtual:piano-api') return { format: 'module', source: PIANO_API_STUB, shortCircuit: true };
    if (url.startsWith('virtual:piano-helper:')) return { format: 'module', source: PIANO_HELPERS_STUB, shortCircuit: true };
    if (url === 'virtual:search-monitor-shared') return { format: 'module', source: SHARED_RUNTIME_STUB, shortCircuit: true };
    return nextLoad(url, context);
  }
});
test.after(() => hooks.deregister());

test('Piano-Auto-Player/web/app.js: sliders, search, import, save, seek, record, playback & frontendBridge', async () => {
  const prev = { doc: globalThis.document, win: globalThis.window, confirm: globalThis.confirm, ce: globalThis.CustomEvent, st: globalThis.setTimeout };
  const byId = new Map();
  const makeEl = (id = '') => {
    const listeners = new Map();
    const classes = new Set();
    const el = {
      id, value: '', textContent: '', innerHTML: '', checked: false, disabled: false, min: '25', max: '500',
      dataset: {}, style: {}, children: [], options: [], selectedOptions: [{ dataset: { title: 'Roblox' }, textContent: 'Roblox' }],
      classList: { toggle: (c, f) => (f ? classes.add(c) : classes.delete(c)), contains: (c) => classes.has(c) },
      append(...n) { el.children.push(...n); },
      addEventListener(t, fn) { if (!listeners.has(t)) listeners.set(t, []); listeners.get(t).push(fn); },
      emit(t, e = {}) { for (const fn of listeners.get(t) || []) fn(e); },
      click() { el.emit('click'); },
      querySelectorAll: () => [{ value: 'p1', checked: true }]
    };
    return el;
  };
  const ids = [
    'titleInput', 'sheetInput', 'sheetStats', 'playBtn', 'pauseBtn', 'stopBtn', 'saveSongBtn', 'dryRun', 'internalPlay',
    'pianoLayout', 'pianoSound', 'pianoSoundStatus', 'autoFocus', 'inputMode', 'windowSelect', 'refreshWindowsBtn',
    'intervalRange', 'intervalValue', 'holdRange', 'holdValue', 'adaptiveHold', 'gateRange', 'gateValue',
    'blackLeadRange', 'blackLeadValue', 'chordSpreadRange', 'chordSpreadValue', 'countdownRange', 'countdownValue',
    'globalSpeedRange', 'globalSpeedValue', 'statusChip', 'statusText', 'progressBar', 'progressText', 'currentToken',
    'eventSeekRange', 'eventSeekInput', 'eventSeekTotal', 'seekGoBtn', 'seekStartBtn', 'seekEndBtn', 'searchForm',
    'searchInput', 'searchMessage', 'searchResults', 'providerFilters', 'youtubePianoForm', 'youtubePianoUrl',
    'youtubePianoMessage', 'youtubePianoBtn', 'libraryList', 'refreshLibraryBtn', 'resultTemplate', 'practicePiano',
    'recordBtn', 'recordStopBtn', 'replayRecordingBtn', 'clearRecordingBtn', 'saveRecordingBtn', 'recordState',
    'recordStats', 'pianoVisualMeta', 'exportLibraryBtn', 'importLibraryBtn', 'importLibraryInput'
  ];
  for (const id of ids) byId.set(id, makeEl(id));
  byId.get('titleInput').value = 'Prelude';
  byId.get('sheetInput').value = 'a b c d';
  byId.get('intervalRange').value = '110';
  byId.get('holdRange').value = '40';
  byId.get('gateRange').value = '80';
  byId.get('blackLeadRange').value = '5';
  byId.get('chordSpreadRange').value = '10';
  byId.get('countdownRange').value = '1';
  byId.get('globalSpeedRange').value = '1';
  byId.get('inputMode').value = 'foreground';
  byId.get('pianoLayout').value = '61';

  try {
    globalThis.CustomEvent = class { constructor(t, i) { this.type = t; this.detail = i?.detail; } };
    globalThis.confirm = () => true;
    globalThis.setTimeout = () => 1; // avoid infinite pollStatus timers
    globalThis.document = {
      hidden: false,
      getElementById: (id) => byId.get(id) || makeEl(id),
      createElement: () => makeEl(),
      querySelectorAll: () => []
    };
    globalThis.window = { dispatchEvent() {}, addEventListener() {}, scrollTo() {}, open() {} };

    await import('../tools/Piano-Auto-Player/web/app.js');
    await new Promise((r) => setImmediate(r));

    const bridge = globalThis.__wave32PianoBridge;
    assert.ok(bridge);
    assert.equal(byId.get('intervalValue').textContent, '110 ms');

    // Playback controls, seek, search, save, record & bridge methods
    byId.get('playBtn').click();
    await new Promise((r) => setImmediate(r));
    byId.get('pauseBtn').click();
    await new Promise((r) => setImmediate(r));
    byId.get('stopBtn').click();
    await new Promise((r) => setImmediate(r));
    byId.get('seekEndBtn').click();
    byId.get('seekStartBtn').click();

    byId.get('searchInput').value = 'Nocturne';
    byId.get('searchForm').emit('submit', { preventDefault() {} });
    await new Promise((r) => setImmediate(r));
    assert.match(byId.get('searchMessage').textContent, /1 result/);

    byId.get('saveSongBtn').click();
    await new Promise((r) => setImmediate(r));
    byId.get('recordBtn').click();
    byId.get('recordStopBtn').click();
    byId.get('replayRecordingBtn').click();
    byId.get('clearRecordingBtn').click();

    bridge.setSpeed(1.5);
    assert.equal(bridge.speed(), 1.5);
    await bridge.play({ id: 'song-1', title: 'Saved Piece', sheet: 'a b', source: 'manual' });
    assert.ok(apiCalls.some(([k]) => k === 'play'));
    assert.ok(apiCalls.some(([k]) => k === 'saveSong'));
  } finally {
    globalThis.document = prev.doc; globalThis.window = prev.win;
    globalThis.confirm = prev.confirm; globalThis.CustomEvent = prev.ce; globalThis.setTimeout = prev.st;
  }
});

test('tools/runtime/search-monitor-runtime.mjs: plan, status, start, stop & restart orchestration', async () => {
  const origArgv = process.argv.slice();
  const origExit = process.exitCode;
  const origLog = console.log;
  const logs = [];
  console.log = (...a) => logs.push(a.join(' '));
  try {
    for (const [tag, cliArgs] of [
      ['help', ['help']],
      ['plan', ['plan', '--gemini']],
      ['status', ['status', '--brief']],
      ['start', ['start', '--no-model-wait']],
      ['stop', ['stop']],
      ['restart', ['restart', '--no-model-wait']]
    ]) {
      process.argv = [origArgv[0], 'search-monitor-runtime.mjs', ...cliArgs];
      await import(`../tools/runtime/search-monitor-runtime.mjs?case=${tag}`);
      await new Promise((r) => setImmediate(r));
    }
    assert.ok(logs.some((l) => l.includes('SEARCH_MONITOR_RUNTIME_PLAN')));
    assert.ok(logs.some((l) => l.includes('SEARCH_MONITOR_RUNTIME_STATUS')));
    assert.ok(logs.some((l) => l.includes('SEARCH_MONITOR_RUNTIME_START')));
    assert.ok(logs.some((l) => l.includes('SEARCH_MONITOR_RUNTIME_STOP')));
    assert.ok(sharedCalls.some((c) => Array.isArray(c) && c[0] === 'start'));
    assert.ok(sharedCalls.some((c) => Array.isArray(c) && c[0] === 'stop'));
  } finally {
    process.argv = origArgv;
    process.exitCode = origExit;
    console.log = origLog;
  }
});
