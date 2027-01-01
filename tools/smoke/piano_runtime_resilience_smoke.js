const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

const ROOT = path.resolve(__dirname, '..', '..');
const clientPath = path.join(ROOT, 'js', 'modules', 'features', 'audioflix', 'audioflix.piano.client.js');
const uiPath = path.join(ROOT, 'js', 'modules', 'features', 'audioflix', 'audioflix.piano.ui.js');
const appPath = path.join(ROOT, 'tools', 'Piano-Auto-Player', 'web', 'app.js');
const progressPath = path.join(ROOT, 'tools', 'Piano-Auto-Player', 'web', 'sheet_progress.js');
const scrollPath = path.join(ROOT, 'tools', 'Piano-Auto-Player', 'web', 'playback_scroll_restore.js');
const bridgePath = path.join(ROOT, 'tools', 'Piano-Auto-Player', 'web', 'eveos-host-bridge.js');
const serverPath = path.join(ROOT, 'tools', 'Piano-Auto-Player', 'app', 'server.py');
const launcherPath = path.join(ROOT, 'tools', 'Piano-Auto-Player', 'start.bat');
const resumePath = path.join(ROOT, 'js', 'modules', 'core', 'eveos-resume.js');
const audioUiPath = path.join(ROOT, 'js', 'modules', 'features', 'audioflix', 'audioflix.ui.js');

async function main() {
  const client = fs.readFileSync(clientPath, 'utf8');
  const ui = fs.readFileSync(uiPath, 'utf8');
  const app = fs.readFileSync(appPath, 'utf8');
  const progress = fs.readFileSync(progressPath, 'utf8');
  const scrollRestore = fs.readFileSync(scrollPath, 'utf8');
  const bridge = fs.readFileSync(bridgePath, 'utf8');
  const server = fs.readFileSync(serverPath, 'utf8');
  const launcher = fs.readFileSync(launcherPath, 'utf8');
  const resume = fs.readFileSync(resumePath, 'utf8');
  const audioUi = fs.readFileSync(audioUiPath, 'utf8');
  assert(client.includes('TRANSIENT_OUTAGE_GRACE_MS') && client.includes("phase: 'reconnecting'"), 'host client must preserve a running Piano frame across a transient outage');
  assert(!ui.includes("{ once: true }"), 'host context bridge must survive legitimate iframe reloads');
  assert(app.includes('statusPollDelay()'), 'Piano status polling must use the adaptive cadence');
  assert(!progress.includes('fetch("/api/status"'), 'Sheet Progress must consume the shared status event instead of polling independently');
  assert(server.includes('urlparse(self.path).path == "/api/status"'), 'successful status heartbeats must be excluded from routine server logging');
  assert(server.includes('except (ConnectionError, OSError):'), 'aborted static-file clients must not emit server tracebacks');
  assert(!resume.includes("addEventListener('focus'"), 'ordinary native-window focus must not masquerade as a lifecycle resume');
  assert(!/resume:\s*\(\)\s*=>[^\n]*rerender\(\)/.test(audioUi), 'Audioflix resume must preserve mounted tool frames');
  assert(audioUi.includes('if (!refreshMountedTool()) rerender();'), 'late Audioflix loading must preserve an already-mounted Piano workspace');
  assert((audioUi.match(/if \(!refreshMountedTool\(\)\) rerender\(\);/g) || []).length >= 2, 'Audioflix state refreshes must preserve mounted tool workspaces');
  assert(!launcher.includes('start "" "http://127.0.0.1:8771"'), 'localhost boot must not open a standalone Piano browser');
  assert(!launcher.includes('-OpenBrowser'), 'shared Piano boot must leave opening/detaching under explicit user control');
  assert(app.includes('playbackScroll.onStatus(status.status, previousStatus)'), 'playback start must restore the pre-load viewport only after authoritative playing status');
  assert(scrollRestore.includes('piano:preserve-playback-scroll') && scrollRestore.includes('status !== "playing"'), 'queue viewport restoration must be bounded to a real playing transition');
  assert(bridge.includes('piano:eveos-reattach-request') && bridge.includes("eveosDetached") && ui.includes("event.source === detachedWindow"), 'detached Piano must offer an exact-window reattach path back into EveOS');
  assert(bridge.includes('MODULE_RETRY_DELAYS') && bridge.includes("addEventListener('piano:eveos-context', loadWorkspaceModules)"), 'preserved Piano frames must retry missing queue/progress modules after a transient service interruption');
  assert(ui.includes("await refresh({ reloadWorkspace: true") && ui.includes("target.postMessage({ type: 'eveos:piano-refresh' }"), 'EveOS Piano Refresh must reload the active embedded or detached workspace');
  assert(ui.includes("EveAudioflixPianoFrontend?.invalidate?.()") && ui.includes("EveAudioflixPianoFrontendPorts?.invalidate?.()"), 'Backend Refresh must invalidate every shared Frontend projection before reloading the one Piano workspace');
  assert(bridge.includes("payload.type === 'eveos:piano-refresh'") && bridge.includes('event.source !== eveHost') && bridge.includes('window.location.reload()'), 'Piano refresh messages must come from the exact EveOS host window before reloading');

  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage();
    await page.route('**/*', route => route.request().url() === 'http://127.0.0.1:8765/'
      ? route.fulfill({ contentType: 'text/html', body: '<!doctype html><html><body></body></html>' })
      : route.abort());
    await page.goto('http://127.0.0.1:8765/');
    await page.addScriptTag({ path: resumePath });
    const resumeSignals = await page.evaluate(async () => {
      const reasons = [];
      window.addEventListener('eve:app-resume', event => reasons.push(event.detail?.reason));
      window.dispatchEvent(new Event('focus'));
      await new Promise(resolve => setTimeout(resolve, 220));
      const focusCount = reasons.length;
      window.dispatchEvent(new Event('online'));
      await new Promise(resolve => setTimeout(resolve, 220));
      return { focusCount, reasons };
    });
    assert(resumeSignals.focusCount === 0, 'window focus alone must not trigger application recovery');
    assert(resumeSignals.reasons.includes('online'), 'real connectivity recovery must still signal resume');
    await page.evaluate(() => {
      window.config = { bridges: { pianoPlayerPort: 8771, localControlPort: 9082 } };
      window.EveOSLocalControl = { baseUrl: () => 'http://127.0.0.1:9082' };
      window.__pianoOnline = true;
      window.fetch = async (url) => {
        window.__pianoRequests = [...(window.__pianoRequests || []), String(url)];
        if (!window.__pianoOnline) throw new TypeError('synthetic disconnect');
        if (String(url).includes(':9082/api/status')) return new Response(JSON.stringify({
          ok: true, service: 'eveos-control-plane'
        }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        if (String(url).includes('/api/piano-player/status')) return new Response(JSON.stringify({
          running: true, state: 'running', url: 'http://127.0.0.1:8771/', localUrl: 'http://127.0.0.1:8771/', appVersion: 'test'
        }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        if (String(url).includes(':8771/api/status')) return new Response(JSON.stringify({
          ok: true, service: 'piano-auto-player', appVersion: 'test'
        }), { status: 200, headers: { 'Content-Type': 'application/json' } });
        throw new TypeError('synthetic unavailable endpoint');
      };
    });
    await page.addScriptTag({ path: clientPath });
    const online = await page.evaluate(() => window.EveAudioflixPiano.refresh());
    assert(online.running === true && online.phase === 'running', 'online fixture must establish the running baseline');
    assert(await page.evaluate(() => !window.__pianoRequests.some(url => url.includes(':8765/api/piano-player/status'))),
      'a web server origin must not receive lifecycle-controller requests');
    const transient = await page.evaluate(async () => {
      window.__pianoOnline = false;
      return window.EveAudioflixPiano.refresh();
    });
    assert(transient.running === true && transient.phase === 'reconnecting', 'one connection miss must keep the existing workspace alive');
    const expired = await page.evaluate(async () => {
      const realNow = Date.now;
      const future = realNow() + 13_000;
      Date.now = () => future;
      try { return await window.EveAudioflixPiano.refresh(); } finally { Date.now = realNow; }
    });
    assert(expired.running === false && expired.phase === 'unavailable', 'a sustained outage must still converge to stopped');
    const result = await checkLifecycle(page);
    assert(result.refreshSafe, 'a late refresh must not overwrite a newer stopped status');
    assert(result.stopSafe, 'a pending launch poll must not revive Piano after Stop');
    assert(result.writes.map(row => row[0]).join(',') === ['launch', 'stop', 'setup', 'setup']
      .map(op => '/api/piano-player/' + op).join(','), 'busy starts must be coalesced');
    assert(result.writes.every(([, method, body]) => method === 'POST' && body === '{}'), 'lifecycle writes must use JSON POST');
    assert(result.setup && result.error === 'fixture setup failed' && !result.busy, 'setup failures must release busy state');
    assert(result.local.running && result.local.directAvailable && !result.local.controllerAvailable &&
      result.local.appVersion === 'standalone', 'standalone availability requires a branded Piano identity');
    assert(result.publicState.phase === 'shared' && result.publicState.url === 'https://piano.fixture.invalid/' &&
      !result.publicState.directAvailable, 'a shared-only workspace uses its advertised URL');
    await page.addScriptTag({ path: uiPath });
    const engine = await page.evaluate(async () => {
      const ui = window.EveAudioflixPianoUi;
      window.EveAudioflixState = { getSnapshot: () => ({ nativeBridgeEnabled: true, nativeOutputId: 'sd:fixture' }) };
      window.EveAudioflixPianoNative = { ready: true, snapshot: () => ({ sessionId: 'active' }) };
      const active = ui.engineChoice();
      const blocked = await ui.chooseEngine(false);
      window.EveAudioflixPianoNative.snapshot = () => ({});
      const changed = await ui.chooseEngine(false);
      const selected = ui.engineChoice().selected;
      const toggled = await ui.handleAction({ dataset: { afAction: 'piano-native-mode-toggle' } });
      return { active, blocked, changed, selected, toggled, after: ui.engineChoice().selected };
    });
    assert(engine.active.attached && engine.active.available && !engine.blocked.ok, 'attached native session must keep its engine');
    assert(engine.changed.ok && engine.selected === 'browser', 'a stopped session permits browser playback');
    assert(engine.toggled.handled && engine.after === 'server', 'native mode toggle must restore server preference');
  } finally {
    await browser.close();
  }
  console.log('PIANO_RUNTIME_RESILIENCE_SMOKE_OK tests=35');
}

async function checkLifecycle(page) {
  return page.evaluate(async () => {
    const api = window.EveAudioflixPiano;
    const changes = [], writes = [];
    window.addEventListener('eve:audioflix-piano-status', e => changes.push(e.detail.phase));
    const controller = 'http://127.0.0.1:9082';
    const reply = (data, status = 200) => new Response(JSON.stringify(data), { status });
    const running = { running: true, state: 'running', appVersion: 'first' };
    const stopped = { running: false, state: 'stopped' };
    let blockNext, pending, available = true, standalone = false, shared = false, setupFails = false;
    function hold() {
      let release;
      const held = new Promise(resolve => { release = resolve; });
      const started = new Promise(resolve => { blockNext = () => { resolve(); return held; }; });
      return { started, release: () => release({ ok: true, json: async () => running }) };
    }
    window.fetch = async (url, opts) => {
      const { origin, pathname } = new URL(url);
      if (origin === controller && available) {
        if (pathname === '/api/status') return reply({ ok: true, service: 'eveos-control-plane' });
        if (pathname === '/api/piano-player/status') {
          if (blockNext) {
            const start = blockNext;
            blockNext = null;
            return start();
          }
          return reply(stopped);
        }
        writes.push([pathname, opts.method, opts.body]);
        if (pathname.endsWith('/stop')) return reply(stopped);
        if (pathname.endsWith('/setup')) return setupFails
          ? reply({ message: 'fixture setup failed' }, 503) : reply({ ...stopped, setupAvailable: true });
        if (pathname.endsWith('/launch')) {
          pending = hold();
          return reply({ ...stopped, launchPrompt: true });
        }
      }
      if (standalone && origin === 'http://127.0.0.1:8771')
        return reply({ service: 'piano-auto-player', ok: true, appVersion: 'standalone' });
      if (shared && origin === location.origin)
        return reply({ service: 'eveos-local-server', exposures: { piano: {
          active: true, mode: 'lan', publicUrl: 'https://piano.fixture.invalid/'
        } } });
      throw Error('offline');
    };
    const old = hold();
    const first = api.refresh();
    await old.started;
    await api.refresh();
    const beforeLate = changes.length;
    old.release();
    const late = await first;
    const refreshSafe = !late.running && !api.state.running && changes.length === beforeLate;

    const starting = api.start();
    await api.start();
    await starting;
    await pending.started;
    await api.stop();
    const afterStop = changes.length;
    pending.release();
    await new Promise(resolve => setTimeout(resolve, 0));
    const stopSafe = !api.state.running && api.state.phase === 'stopped' && changes.length === afterStop;
    const setup = await api.setup();
    setupFails = true;
    const failure = await api.setup();
    available = false;
    standalone = true;
    const local = await api.refresh();
    standalone = false;
    shared = true;
    const publicState = await api.refresh();
    return { refreshSafe, stopSafe, writes, setup: setup.setupAvailable,
      error: failure.message, busy: api.state.busy, local, publicState };
  });
}

function assert(condition, message) {
  if (!condition) throw new Error(message);
}

main().catch(error => {
  console.error(`PIANO_RUNTIME_RESILIENCE_SMOKE_FAIL ${error.message}`);
  process.exitCode = 1;
});
