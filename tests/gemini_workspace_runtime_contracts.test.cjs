'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const { chromium } = require('playwright');
const { ROOT } = require('./helpers/browser_vm_harness.cjs');

const control = 'js/modules/gemini/server_control/';
let browser;
test.before(async () => { browser = await chromium.launch({ args: ['--disable-gpu-shader-disk-cache'] }); });
test.after(async () => { await browser?.close(); });

async function fixture(t, body) {
    const page = await browser.newPage();
    t.after(() => page.close());
    page.setDefaultTimeout(3000);
    const errors = [];
    page.on('pageerror', err => errors.push(err.message));
    t.after(() => assert.deepEqual(errors, []));
    await page.route('**/*', route => route.fulfill({ contentType: 'text/html', body }));
    await page.goto('https://fixture.invalid/');
    await page.evaluate(() => {
        window.intervals = new Map();
        let id = 0;
        window.setInterval = (fn, ms) => { intervals.set(++id, { fn, ms }); return id; };
        window.clearInterval = key => intervals.delete(key);
        window.tick = ms => [...intervals.values()].filter(i => i.ms === ms).forEach(i => i.fn());
        window.messages = [];
        window.displayMessage = (...args) => messages.push(args);
        Object.defineProperty(navigator, 'clipboard', { value: { writeText: async v => { window.report = v; } } });
    });
    return page;
}

const load = (page, file) => page.addScriptTag({ path: path.join(ROOT, file) });

async function inspector(t) {
    const page = await fixture(t, '<main id="gemini-ui-root"></main>');
    await page.evaluate(() => {
        window.sent = [];
        window.socket = () => Object.assign(new EventTarget(), {
            readyState: 1,
            send(data) { sent.push(data); return 'queued'; }
        });
        window.webSocket = socket();
        window.polls = [];
        window.GeminiServerNetwork = {
            localCandidateBases: () => [location.origin],
            async fetchJson(url, options, ms) {
                polls.push([url, options, ms]);
                if (window.offline) throw new Error('unreachable');
                return { running: true, nested: { apiKey: 'status-fixture' } };
            }
        };
        window.EveOSControlPlane = { getState: () => ({ controllerAvailable: true, webRunning: true }) };
        window.GeminiServerControl = { getState: () => ({ serverState: 'Running', running: true }) };
        window.EveWorldBook = { client: { state: { message: 'Book <draft> & notes' } } };
    });
    await load(page, control + 'geminiServerInspector.js');
    await page.evaluate(() => {
        document.body.insertAdjacentHTML('beforeend', '<button data-gemini-server-inspector-toggle><i>show</i></button>');
        document.querySelector('button i').click();
    });
    return page;
}

test('inspector presents literal text and redacts API keys before rendering, copying or truncating', async t => {
    const page = await inspector(t);
    const snapshot = await page.evaluate(async () => {
        const api = GeminiServerInspector;
        const result = webSocket.send(JSON.stringify({ setup: { systemInstruction: 'private-fixture' }, apiKey: 'setup-fixture' }));
        webSocket.dispatchEvent(new MessageEvent('message', { data: JSON.stringify({ text: '  <em>hello</em>  &  bye ' }) }));
        api.record('out', { command: 'show <state>', apiKey: 'command-fixture', options: { apiKey: 'child-fixture' } });
        api.record('in', { event: 'progress', apiKey: 'long-fixture' + 'a'.repeat(900) });
        await api.copyReport();
        const events = [...document.querySelectorAll('.gemini-server-inspector-event')];
        return { result, sent: sent.length, report, messages, traffic: api.getTraffic(),
            panel: geminiServerInspectorPanel.textContent, titles: events.map(e => e.querySelector('strong').textContent),
            line: events[2].querySelector('p').textContent };
    });
    assert.equal(snapshot.result, 'queued');
    assert.equal(snapshot.sent, 1);
    assert.equal(snapshot.line, '<em>hello</em> & bye');
    assert.deepEqual(snapshot.titles, ['Event: progress', 'Command: show <state>', 'User text', 'Session setup']);
    assert.match(snapshot.panel, /Book <draft> & notes/);
    assert.deepEqual(snapshot.traffic.map(e => e.direction), ['out', 'in', 'out', 'in']);
    assert.doesNotMatch(JSON.stringify(snapshot), /-fixture/);
    assert.match(snapshot.report, /Controller ready: yes/);
    assert.match(snapshot.report, /\[redacted\]/);
    assert.match(snapshot.messages[0][0], /report copied/);
});

test('socket reattachment, live status and the three traffic windows stay bounded and independently clearable', async t => {
    const page = await inspector(t);
    const state = await page.evaluate(async () => {
        const api = GeminiServerInspector;
        window.webSocket = socket();
        tick(1000);
        tick(1000);
        for (const event of ['open', 'close', 'error']) webSocket.dispatchEvent(new Event(event));
        webSocket.send({ realtime_input: { media_chunks: [
            { mimeType: 'audio/pcm', data: 'sample' }, { mime_type: 'image/png', data: 'pixels' },
            { mimeType: 'text/plain', data: 'a   b' }, {}, {}, {}
        ] }, screen_share: { silent: true } });
        const initial = api.getTraffic();
        for (let i = 0; i < 65; i++) api.record('in', 'row-' + i);
        window.offline = true;
        await api.refresh();
        await api.copyReport();
        const cards = [...document.querySelectorAll('.gemini-server-inspector-card strong')].map(c => c.textContent);
        const visible = [...document.querySelectorAll('.gemini-server-inspector-event p')].map(c => c.textContent);
        const history = api.getTraffic();
        document.querySelector('[data-gemini-server-inspector-clear]').click();
        document.querySelector('[data-gemini-server-inspector-close]').click();
        const before = polls.length;
        tick(5000);
        window.dispatchEvent(new Event('eve:world-book-status'));
        return { initial, report, visible, history: history.map(e => e.detail), cards, last: polls.at(-1),
            hidden: geminiServerInspectorPanel.hidden, after: polls.length - before, remaining: api.getTraffic(),
            timers: [...intervals.values()].map(i => i.ms) };
    });
    assert.deepEqual(state.initial.map(e => e.title), ['Event: websocket-open', 'Event: websocket-close',
        'Event: websocket-error', 'Silent screen/context input']);
    assert.equal(state.initial.at(-1).detail, 'audio/pcm:audio, image/png:image, text/plain:a b, unknown:data, unknown:data, +1');
    assert.deepEqual(state.cards, ['Served', 'Ready', 'Running', 'Unknown', 'Open', 'Offline']);
    assert.deepEqual(state.last, ['http://127.0.0.1:9084/status', null, 900]);
    assert.match(state.report, /unreachable/);
    const rows = Array.from({ length: 64 }, (_, i) => 'row-' + (i + 1));
    assert.deepEqual(state.history, rows);
    assert.deepEqual(state.visible, rows.slice(-24).reverse());
    assert.deepEqual(state.report.match(/row-\d+/g), rows.slice(-16));
    assert.deepEqual([state.remaining, state.hidden, state.after, state.timers], [[], true, 0, [1000]]);
});

test('Ask mode keeps drafts offline, sends with the current surface and restores the dashboard on Escape', async t => {
    const page = await fixture(t, '<div class="header"><div class="search-container"><div class="search-wrapper">' +
        '<input id="search" placeholder="Filter"></div></div></div><div id="gemini-ui-root">' +
        '<div class="gemini-agentic-shell"></div></div>');
    await page.evaluate(() => {
        window.config = { activeWorkspace: 'Reading', geminiAskPanelCollapsed: true };
        window.actions = [];
        window.showToast = (_, kind) => actions.push(kind);
        window.saveConfig = opts => actions.push(opts.source);
        window.renderDashboard = () => actions.push('render');
    });
    await load(page, 'js/modules/features/gemini-ask-bar.js');
    const mode = await page.evaluate(() => {
        const api = EveGeminiAskBar;
        const input = document.querySelector('#search');
        input.addEventListener('input', () => actions.push('filter'));
        input.addEventListener('keydown', e => { if (e.key === 'Enter') actions.push('omnibox'); });
        geminiAskToggleBtn.click();
        const initial = [api.isActive(), input.placeholder, geminiAskToggleBtn.getAttribute('aria-pressed')];
        const panel = api.getPanel();
        panel.querySelector('.gemini-ask-panel-header').click();
        const shell = document.querySelector('.gemini-agentic-shell');
        const parent = shell.parentNode;
        api.getPanelBody().querySelector('.agent-space-tools-btn').click();
        const moved = document.querySelector('.agentic-popup-content .gemini-agentic-shell') === shell;
        document.querySelector('#agenticPopupCloseButton').click();
        window.EvePopoutChat = { toggleAgentSpace: () => actions.push('popout') };
        panel.querySelector('.agent-space-popout-btn').click();
        return { initial, moved, restored: shell.parentNode === parent && parent.id === 'gemini-ui-root',
            expanded: panel.querySelector('.gemini-ask-panel-collapse').getAttribute('aria-expanded'),
            collapsed: config.geminiAskPanelCollapsed };
    });
    assert.deepEqual(mode.initial, [true, 'Ask Gemini — viewing Tab "Reading"…', 'true']);
    assert.deepEqual([mode.moved, mode.restored, mode.expanded, mode.collapsed], [true, true, 'true', false]);
    const input = page.locator('#search');
    await input.fill('  Draft  ');
    await input.press('Enter');
    assert.equal(await input.inputValue(), '  Draft  ');
    const overview = await page.evaluate(() => {
        window.sendTextMessage = text => actions.push(['live', text]);
        window.scope = { scope: 'all', source: 'group-overview' };
        window.EveDataStore = { ModularSync: { getCurrentGeminiContextScope: () => scope,
            describeWorkspaceTabPath: id => 'sub tab ' + id } };
        const group = EveGeminiAskBar.describeSurface();
        scope.source = 'unidex';
        const all = EveGeminiAskBar.describeSurface();
        scope.label = 'Current group';
        tick(1000);
        return [group, all, document.getElementById('search').placeholder];
    });
    assert.deepEqual(overview, ['group tab (a group of tabs, not a single tab)', 'Unidex datapack overview',
        'Ask Gemini — viewing Current group…']);
    await input.press('Enter');
    assert.equal(await input.inputValue(), '');
    await page.evaluate(() => {
        window.scope = { scope: 'card', workspaceId: '2', categoryName: 'Ideas' };
        window.EveAudioflixState = { isTextBrainMode: () => true };
        window.EveGeminiMode2 = { relayUserUtterance: text => actions.push(['mode2', text]) };
    });
    await input.fill('Next');
    await input.press('Enter');
    await input.fill('cancel');
    await input.press('Escape');
    assert.equal(await input.inputValue(), '');
    assert.equal(await input.getAttribute('placeholder'), 'Filter');
    await input.fill('normal');
    assert.deepEqual(await page.evaluate(() => [actions, messages, intervals.size, EveGeminiAskBar.isActive()]), [
        ['gemini-ask-panel', 'popout', 'warning', ['live', '[User is viewing: Current group] Draft'], 'success',
            ['mode2', '[User is viewing: card "Ideas" in sub tab 2] Next'], 'success', 'render', 'filter'],
        [['YOU: Draft'], ['YOU: Next']], 0, false
    ]);
});

async function lifecycle(t) {
    const page = await fixture(t, '<div data-gemini-server-control><span data-gemini-server-status></span>' +
        '<button data-gemini-server-toggle><i class="material-icons"></i><span data-gemini-server-action-label></span></button></div>');
    await load(page, control + 'geminiServerControl.state.js');
    await page.evaluate(() => {
        window.calls = [];
        window.backend = { running: false };
        window.SocketGlobalState = { credentialRequired: true, sessionOwnershipTransferred: true };
        window.GeminiCredentialBridge = { sync: async (base, opts) => {
            calls.push(['sync', base, opts.force]);
            return { ok: true, configured: true };
        } };
        window.GeminiServerNetwork = {
            localCandidateBases: () => [location.origin],
            async fetchJson(url, options, timeout) {
                const cmd = url.split('/').at(-1);
                if (options) {
                    calls.push([cmd, options.method, timeout]);
                    backend.running = cmd === 'start';
                } else {
                    calls.push(['probe', url, timeout]);
                    if (window.lost) {
                        if (url.startsWith(location.origin)) throw new Error('controller unavailable');
                        return { status: 'running', websocketReady: false };
                    }
                }
                return { ...backend };
            }
        };
        GeminiServerControlRuntime.connectionApi = {
            reconcileClientConnection() {},
            bootWorkspaceForConnection: () => Promise.resolve(true),
            connectWhenWorkspaceReady() { GeminiServerControlRuntime.stateApi.state.connectionPhase = 'requested'; },
            disconnectClient() { calls.push(['disconnect']); }
        };
    });
    await load(page, control + 'geminiServerControl.js');
    return page;
}

test('lifecycle coalesces probes, persists manual stop and leaves passive sessions idle', async t => {
    const page = await lifecycle(t);
    const result = await page.evaluate(async () => {
        const api = GeminiServerControl;
        await api.refreshStatus();
        calls.length = 0;
        tick(5000);
        const idle = calls.length;
        const first = api.refreshStatus();
        const same = first === api.refreshStatus();
        await first;
        const start = await api.start();
        const online = document.querySelector('[data-gemini-server-status]').textContent;
        await api.start();
        const stop = await api.stop();
        const settled = calls.length;
        tick(5000);
        return { idle, same, start, online, stop, calls, extra: calls.length - settled,
            desired: localStorage.geminiServerDesiredState, manual: !!localStorage.geminiServerManualStopAt,
            reconnect: SocketGlobalState.autoReconnectEnabled, auth: window.__EVE_GEMINI_SESSION_AUTHORIZED,
            action: document.querySelector('[data-gemini-server-action-label]').textContent };
    });
    assert.deepEqual([result.idle, result.same, result.extra], [0, true, 0]);
    assert.deepEqual(result.calls[0], ['probe', 'https://fixture.invalid/api/gemini-server/status', 3000]);
    assert.deepEqual(result.calls.filter(([name]) => name !== 'probe'), [
        ['sync', 'https://fixture.invalid', true], ['start', 'POST', 5000], ['stop', 'POST', 5000], ['disconnect']
    ]);
    assert.deepEqual([result.online, result.start.running, result.start.busy, result.start.credentialsConfigured],
        ['Online', true, false, true]);
    assert.deepEqual([result.stop.running, result.desired, result.manual, result.auth, result.reconnect, result.action],
        [false, 'stopped', true, false, false, 'Start']);
});

test('recovery honors a missing websocket and disables the link only after a second host failure', async t => {
    const page = await lifecycle(t);
    const result = await page.evaluate(async () => {
        const api = GeminiServerControl;
        await api.refreshStatus();
        backend.running = true;
        api.setClientLink(true);
        await api.refreshStatus();
        backend.running = false;
        await api.refreshStatus();
        const recovered = api.getState();
        window.lost = true;
        const missed = await api.refreshStatus();
        const down = await api.refreshStatus();
        return { calls, recovered, missed, down, auth: window.__EVE_GEMINI_SESSION_AUTHORIZED,
            reconnect: SocketGlobalState.autoReconnectEnabled, transferred: SocketGlobalState.sessionOwnershipTransferred };
    });
    assert.deepEqual([result.recovered.running, result.recovered.recoveryAttempts], [true, 0]);
    assert.equal(result.calls.filter(([name]) => name === 'start').length, 1);
    assert.deepEqual([result.missed.serverState, result.missed.hostFailureCount, result.missed.desiredRunning],
        ['reconnecting', 1, true]);
    assert.deepEqual([result.down.serverState, result.down.hostRunning, result.down.desiredRunning, result.auth,
        result.reconnect, result.transferred], ['manual-stop', false, false, false, false, false]);
});
