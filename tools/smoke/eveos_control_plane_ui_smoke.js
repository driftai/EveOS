#!/usr/bin/env node
'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');
const assert = require('node:assert/strict');

const ROOT = path.resolve(__dirname, '..', '..');
const localControlSource = fs.readFileSync(
    path.join(ROOT, 'js', 'modules', 'core', 'eveos-local-control.js'),
    'utf8'
);
const source = fs.readFileSync(
    path.join(ROOT, 'js', 'modules', 'gemini', 'server_control', 'eveosControlPlane.js'),
    'utf8'
);
const shellSource = fs.readFileSync(
    path.join(ROOT, 'js', 'modules', 'gemini', 'gemini-init.js'),
    'utf8'
) + fs.readFileSync(
    path.join(ROOT, 'js', 'modules', 'gemini', 'search_monitor', 'searchMonitorAiHome.js'),
    'utf8'
) + fs.readFileSync(
    path.join(ROOT, 'js', 'modules', 'gemini', 'search_monitor', 'searchMonitorAiHome.markup.js'),
    'utf8'
);

let webRunning = false;
let directRunning = false;
let controlPlaneReachable = true;
const events = [];
const seenUrls = [];
const statusNode = { textContent: '' };
const labelNode = { textContent: '' };
const iconNode = { textContent: '' };
const buttonNode = {
    disabled: false,
    dataset: {},
    classList: { toggle() {} },
    addEventListener() {},
    setAttribute() {},
    querySelector(selector) {
        if (selector === '[data-eveos-control-action-label]') return labelNode;
        if (selector === '.material-icons') return iconNode;
        return null;
    }
};
const openNode = { hidden: true, dataset: {}, addEventListener() {} };
const controlNode = {
    dataset: {},
    title: '',
    parentElement: {
        querySelector(selector) {
            return selector === '[data-eveos-control-open]' ? openNode : null;
        }
    },
    querySelector(selector) {
        if (selector === '[data-eveos-control-status]') return statusNode;
        if (selector === '[data-eveos-control-toggle]') return buttonNode;
        return null;
    }
};

const lifecycleCalls = [];
let simulateLifecycleError = false;

async function fetchJson(url, options, timeoutMs) {
    seenUrls.push(url);
    if (!controlPlaneReachable && url.includes('/api/control-plane/')) {
        throw new Error('simulated control plane offline');
    }
    if (url.includes('/api/control-plane/health')) {
        return {
            ok: true, service: 'eveos-control-plane', controllerAvailable: true,
            running: true, state: 'running', port: 9082
        };
    }
    if (url.includes('/api/control-plane/status')) {
        const targetPort = url.includes('port=3000') ? 3000 : 8765;
        return {
            ok: true,
            service: 'eveos-control-plane',
            controllerAvailable: true,
            web: {
                ok: true,
                running: webRunning,
                desiredRunning: webRunning,
                state: webRunning ? 'running' : 'stopped',
                port: targetPort,
                url: `http://127.0.0.1:${targetPort}/EveOS.html`,
                message: webRunning ? 'EveOS localhost is online.' : 'EveOS localhost is stopped.'
            }
        };
    }
    if (/^http:\/\/(?:localhost|127\.0\.0\.1|192\.168\.1\.209|127-0-0-1\.sslip\.io):3000\/api\/status$/.test(url)) {
        if (!directRunning) throw new Error(`${url} offline`);
        return {
            ok: true,
            service: 'eveos-local-server',
            port: 3000,
            url: 'http://127.0.0.1:3000/EveOS.html'
        };
    }
    if (url === 'http://127.0.0.1:8765/api/status') {
        throw new Error('canonical localhost offline');
    }
    if (url.includes('/api/eveos-server/start') && options?.method === 'POST') {
        if (!url.includes('port=3000')) throw new Error(`start lost active port: ${url}`);
        lifecycleCalls.push({ op: 'start', timeoutMs, url });
        webRunning = true;
        return {
            ok: true, running: true, desiredRunning: true, state: 'running', port: 3000,
            url: 'http://127.0.0.1:3000/EveOS.html', message: 'EveOS localhost started.'
        };
    }
    if (url.includes('/api/eveos-server/stop') && options?.method === 'POST') {
        if (!url.includes('port=3000')) throw new Error(`stop lost active port: ${url}`);
        lifecycleCalls.push({ op: 'stop', timeoutMs, url });
        if (simulateLifecycleError) {
            throw new Error('simulated stop network failure');
        }
        webRunning = false;
        return {
            ok: true, running: false, desiredRunning: false, state: 'stopped', port: 3000,
            url: 'http://127.0.0.1:3000/EveOS.html', message: 'EveOS localhost stopped.'
        };
    }
    throw new Error(`Unexpected URL: ${url}`);
}

class CustomEventMock {
    constructor(type, options) {
        this.type = type;
        this.detail = options?.detail;
    }
}

const documentMock = {
    readyState: 'complete',
    visibilityState: 'visible',
    documentElement: {},
    body: { appendChild() {} },
    querySelectorAll(selector) {
        if (selector === '[data-eveos-control-plane]') return [controlNode];
        if (selector === '[data-eveos-control-toggle]') return [buttonNode];
        if (selector === '[data-eveos-control-open]') return [openNode];
        return [];
    },
    getElementById(id) { return id === 'gemini-ui-root' ? {} : null; },
    createElement() { return { style: {}, setAttribute() {}, click() {}, remove() {} }; },
    addEventListener() {}
};

const windowMock = {
    location: {
        protocol: 'file:', hostname: '', port: '', origin: 'null'
    },
    config: { bridges: { localControlPort: 9082, geminiControlPort: 9082 } },
    GeminiServerNetwork: { fetchJson },
    setTimeout,
    clearTimeout,
    setInterval() { return 1; },
    clearInterval() {},
    dispatchEvent(event) { events.push(event); },
    open() {}
};

const context = {
    window: windowMock,
    document: documentMock,
    MutationObserver: class { observe() {} },
    CustomEvent: CustomEventMock,
    AbortController,
    URL,
    fetch,
    console
};

function setPageOrigin(origin) {
    const parsed = new URL(origin);
    windowMock.location.protocol = parsed.protocol;
    windowMock.location.hostname = parsed.hostname;
    windowMock.location.port = parsed.port;
    windowMock.location.origin = parsed.origin;
}

function setFileMode() {
    windowMock.location.protocol = 'file:';
    windowMock.location.hostname = '';
    windowMock.location.port = '';
    windowMock.location.origin = 'null';
}

vm.runInNewContext(localControlSource, context, { filename: 'eveos-local-control.js' });
vm.runInNewContext(source, context, { filename: 'eveosControlPlane.js' });

(async () => {
    // Early file:// bootstrap may not have hydrated config or the port registry.
    // Both World Book and Control Plane consume this shared local-control base URL.
    const savedConfig = windowMock.config;
    windowMock.config = { bridges: {} };
    assert.equal(windowMock.EveOSLocalControl.port(), 9082, 'missing port config must use safe fallback');
    windowMock.EveOSPortRegistry = { get: () => 0 };
    assert.equal(windowMock.EveOSLocalControl.baseUrl(), 'http://127.0.0.1:9082',
        'zero registry value must never generate localhost:0');
    windowMock.config = { bridges: { localControlPort: -1, geminiControlPort: 9130 } };
    assert.equal(windowMock.EveOSLocalControl.port(), 9130, 'valid secondary override must win');
    windowMock.config = { bridges: { localControlPort: 9000, geminiControlPort: 9130 } };
    assert.equal(windowMock.EveOSLocalControl.port(), 9000, 'valid primary override must win');
    windowMock.config = { bridges: { localControlPort: 70000, geminiControlPort: 0 } };
    assert.equal(windowMock.EveOSLocalControl.port(), 9082, 'out-of-range port must fall back');
    windowMock.config = { bridges: {} };
    const beforeHealth = seenUrls.length;
    await windowMock.EveOSLocalControl.health();
    const healthRequests = seenUrls.slice(beforeHealth);
    assert.ok(healthRequests.includes('http://127.0.0.1:9082/api/control-plane/health'),
        'health probe must target fallback port 9082 regardless of concurrent status polls');
    assert.ok(!healthRequests.some(url => /^http:\/\/127\.0\.0\.1:0\//.test(url)),
        'early bootstrap must never request blocked localhost port 0');
    windowMock.config = savedConfig;
    delete windowMock.EveOSPortRegistry;

    await windowMock.EveOSControlPlane.refreshStatus();
    if (statusNode.textContent !== 'Localhost Off' || labelNode.textContent !== 'Start') {
        throw new Error(`file-mode stopped UI mismatch: ${statusNode.textContent}/${labelNode.textContent}`);
    }

    directRunning = true;
    await windowMock.EveOSControlPlane.refreshStatus();
    let fileState = windowMock.EveOSControlPlane.getState();
    if (statusNode.textContent !== 'Online' || labelNode.textContent !== 'Stop') {
        throw new Error(`file:// did not discover localhost:3000: ${statusNode.textContent}/${labelNode.textContent}`);
    }
    if (fileState.currentPagePort !== 0 || fileState.currentWebPort !== 3000) {
        throw new Error(`file:// port memory mismatch: page=${fileState.currentPagePort} web=${fileState.currentWebPort}`);
    }

    directRunning = false;
    await windowMock.EveOSControlPlane.stop();
    if (statusNode.textContent !== 'Localhost Off' || labelNode.textContent !== 'Start') {
        throw new Error(`file-mode stop mismatch: ${statusNode.textContent}/${labelNode.textContent}`);
    }
    await windowMock.EveOSControlPlane.start();
    if (statusNode.textContent !== 'Online' || labelNode.textContent !== 'Stop') {
        throw new Error(`file-mode restart mismatch: ${statusNode.textContent}/${labelNode.textContent}`);
    }

    // FS23: concurrent observers share transport, never settled health or another port.
    const originalFetchJson = windowMock.GeminiServerNetwork.fetchJson;
    const requests = [];
    windowMock.GeminiServerNetwork.fetchJson = (url, options, timeoutMs) => new Promise((resolve, reject) => {
        requests.push({ url, options, timeoutMs, resolve, reject });
    });
    const control = windowMock.EveOSLocalControl;
    const first = control.watchFusionStatus();
    const shared = control.watchFusionStatus();
    assert.equal(requests.length, 1, 'same endpoint must issue one in-flight status read');
    assert.equal(requests[0].timeoutMs, 6000);
    assert.equal(new URL(requests[0].url).pathname, '/api/watchfusion/status');
    assert.notEqual(requests[0].options.method, 'POST', 'status transport must remain a read');
    windowMock.config.bridges.localControlPort = 9130;
    const otherPort = control.watchFusionStatus();
    assert.equal(requests.length, 2, 'different control origins never share status');
    assert.equal(new URL(requests[1].url).port, '9130');
    const failed = Promise.allSettled([first, shared]);
    requests[0].reject(new Error('fixture control offline'));
    requests[1].resolve({ running: false });
    assert.ok((await failed).every(result => result.status === 'rejected'));
    assert.equal((await otherPort).running, false);
    windowMock.config.bridges.localControlPort = 9082;
    const recovered = control.watchFusionStatus();
    assert.equal(requests.length, 3, 'a failed request cannot poison later recovery');
    requests[2].resolve({ running: true });
    assert.equal((await recovered).running, true);
    const rechecked = control.watchFusionStatus();
    assert.equal(requests.length, 4, 'settled success is never reused');
    requests[3].resolve({ running: false });
    assert.equal((await rechecked).running, false);
    requests.length = 0;
    const priorStatuses = Promise.all([control.status(4000), control.status(4000), control.status(1200)]);
    const wrongService = Promise.all([control.health(), control.health()]);
    assert.equal(requests.length, 3, 'only matching URL and timeout share a pending read');
    assert.deepEqual(requests.map(r => r.timeoutMs), [4000, 1200, 1000]);
    windowMock.config.bridges.localControlPort = 9130;
    const newStatus = control.status(4000);
    assert.equal(requests.length, 4, 'an origin change starts a separate status read');
    const payload = { service: 'eveos-control-plane', controllerAvailable: true };
    for (const request of requests.slice(0, 2)) request.resolve(payload);
    requests[2].resolve({ service: 'unrelated-loopback-service', controllerAvailable: true });
    requests[3].resolve(payload);
    await assert.rejects(wrongService, /different service/);
    assert.ok((await priorStatuses).every(x => x.baseUrl === 'http://127.0.0.1:9082'), 'retain requested origin');
    assert.equal((await newStatus).baseUrl, 'http://127.0.0.1:9130');
    windowMock.config.bridges.localControlPort = 9082;
    const freshReads = Promise.all([control.health(), control.status(4000)]);
    assert.equal(requests.length, 6, 'neither settled success nor failed identity may suppress real recovery reads');
    for (const request of requests.slice(4)) request.resolve(payload);
    await freshReads;
    windowMock.GeminiServerNetwork.fetchJson = originalFetchJson;

    setPageOrigin('http://localhost:3000');
    await windowMock.EveOSControlPlane.refreshStatus();
    if (statusNode.textContent !== 'Online' || windowMock.EveOSControlPlane.getState().currentWebPort !== 3000) {
        throw new Error('localhost EveOS page did not preserve its active web port');
    }

    setPageOrigin('http://192.168.1.209:3000');
    await windowMock.EveOSControlPlane.refreshStatus();
    if (statusNode.textContent !== 'Online' || windowMock.EveOSControlPlane.getState().currentWebPort !== 3000) {
        throw new Error('LAN EveOS page did not preserve its active web port');
    }

    setPageOrigin('http://127-0-0-1.sslip.io:3000');
    await windowMock.EveOSControlPlane.refreshStatus();
    if (statusNode.textContent !== 'Online' || windowMock.EveOSControlPlane.getState().currentWebPort !== 3000) {
        throw new Error('sslip EveOS page did not preserve its active web port');
    }

    setPageOrigin('http://localhost:3000');
    await windowMock.EveOSControlPlane.stop();
    if (statusNode.textContent !== 'Localhost Off' || labelNode.textContent !== 'Start') {
        throw new Error(`stopped-after-stop UI mismatch: ${statusNode.textContent}/${labelNode.textContent}`);
    }

    directRunning = true;
    for (const origin of [
        'http://localhost:3000',
        'http://192.168.1.209:3000',
        'http://127-0-0-1.sslip.io:3000'
    ]) {
        setPageOrigin(origin);
        await windowMock.EveOSControlPlane.refreshStatus();
        if (statusNode.textContent !== 'Online' || labelNode.textContent !== 'Stop') {
            throw new Error(`direct ${origin} was not detected: ${statusNode.textContent}/${labelNode.textContent}`);
        }
    }
    directRunning = false;

    setFileMode();
    if (windowMock.EveOSControlPlane.getState().currentPagePort !== 0) {
        throw new Error('file:// unexpectedly reported an HTTP page port');
    }

    for (const fragment of [
        '/api/control-plane/status?port=3000',
        '/api/eveos-server/start?port=3000',
        '/api/eveos-server/stop?port=3000',
        'http://127.0.0.1:3000/api/status',
        'http://localhost:3000/api/status',
        'http://192.168.1.209:3000/api/status',
        'http://127-0-0-1.sslip.io:3000/api/status'
    ]) {
        if (!seenUrls.some((url) => url.includes(fragment))) {
            throw new Error(`missing active-port request: ${fragment}`);
        }
    }

    if (!events.some((event) => event.type === 'eve:eveos-control-plane-status')) {
        throw new Error('control-plane status event was not published');
    }
    if (!events.some((event) => event.type === 'eve:eveos-global-stop'
        && event.detail?.source === 'search-monitor')) {
        throw new Error('Global Stop did not publish the managed-workspace teardown event');
    }
    if (!shellSource.includes('data-eveos-control-plane')) {
        throw new Error('Search Monitor shell is not wired to EveOS local control');
    }
    const shellControl = shellSource.match(/<div class="gemini-server-control"[^>]*>/)?.[0] || '';
    if (shellControl.includes('data-gemini-server-control')) {
        throw new Error('Search Monitor top control is still coupled to Gemini lifecycle');
    }
    if (!source.includes('record.addedNodes')) {
        throw new Error('control binding observer is not scoped to newly added lifecycle controls');
    }
    if (!source.includes('EveOSLocalControl.ensure')) {
        throw new Error('Search Monitor does not use the shared local-control cold start');
    }
    if (!source.includes('MAIN_WEB_BASE')) {
        throw new Error('file:// direct fallback does not know the main launcher port');
    }
    if (!source.includes('currentPagePort')) {
        throw new Error('control-plane state does not distinguish file:// from the active web port');
    }
    if (!source.includes('START_TIMEOUT_MS = 7000')) {
        throw new Error('START_TIMEOUT_MS constant not found in source');
    }
    if (!source.includes('STOP_TIMEOUT_MS = 30000')) {
        throw new Error('STOP_TIMEOUT_MS constant not found in source');
    }
    const startCall = lifecycleCalls.find((call) => call.op === 'start');
    if (startCall?.timeoutMs !== 7000) {
        throw new Error(`Start lifecycle request did not use START_TIMEOUT_MS (7000): got ${startCall?.timeoutMs}`);
    }
    const stopCall = lifecycleCalls.find((call) => call.op === 'stop');
    if (stopCall?.timeoutMs !== 30000) {
        throw new Error(`Stop lifecycle request did not use STOP_TIMEOUT_MS (30000): got ${stopCall?.timeoutMs}`);
    }

    // Verify lifecycle error handling contract preserves state and clears busy
    simulateLifecycleError = true;
    await windowMock.EveOSControlPlane.stop();
    simulateLifecycleError = false;
    const errorState = windowMock.EveOSControlPlane.getState();
    if (errorState.serverState !== 'error' || !errorState.message.includes('simulated stop network failure')) {
        throw new Error(`Lifecycle error handling contract failed: state=${errorState.serverState}, msg=${errorState.message}`);
    }
    if (errorState.busy) {
        throw new Error('Lifecycle error handling left control plane in busy state');
    }

    controlPlaneReachable = false;
    const bootstrapBefore = windowMock.EveOSLocalControl.getBootstrapAttemptedAt();
    let manualStartError = null;
    try {
        await windowMock.EveOSLocalControl.ensure({ probeTimeoutMs: 10, statusTimeoutMs: 10, timeoutMs: 25 });
    } catch (error) {
        manualStartError = error;
    } finally {
        controlPlaneReachable = true;
    }
    if (manualStartError?.code !== 'EVEOS_LOCAL_CONTROL_MANUAL_START_REQUIRED') {
        throw new Error(`automatic ensure did not preserve manual-off Local Control: ${manualStartError?.code || manualStartError?.message}`);
    }
    if (windowMock.EveOSLocalControl.getBootstrapAttemptedAt() !== bootstrapBefore) {
        throw new Error('automatic ensure invoked the file-mode Local Control launcher');
    }
    // A launch that succeeds on the first health probe must still consume its one-shot grant.
    windowMock.EveOSLocalControl.requestLaunch();
    await windowMock.EveOSLocalControl.ensure();
    controlPlaneReachable = false;
    await assert.rejects(windowMock.EveOSLocalControl.ensure({ timeoutMs: 1 }),
        { code: 'EVEOS_LOCAL_CONTROL_MANUAL_START_REQUIRED' });
    controlPlaneReachable = true;

    console.log('EVEOS_CONTROL_PLANE_UI_SMOKE_OK');
})().catch((error) => {
    console.error(error);
    process.exitCode = 1;
});
