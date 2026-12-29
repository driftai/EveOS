'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { makeMiniEl } = require('./helpers/mini_dom_harness.cjs');

const WF_HOST = path.resolve(__dirname, '../js/modules/features/watchfusion/watchfusion.js');

function loadWatchFusionHost(overrides = {}) {
    const body = makeMiniEl('body');
    const topBtn = makeMiniEl('button', '', { className: 'topbar-watchfusion-btn' });
    body.appendChild(topBtn);
    const winListeners = Object.create(null);
    const docListeners = Object.create(null);
    const dispatched = [];
    const openedPopups = [];

    const ctx = {
        console: { log() {}, warn() {}, error() {} },
        URL, Number, Boolean, String, Object, Array, Date, Math, JSON, Error, Promise, AbortController,
        CustomEvent: class { constructor(type, init = {}) { this.type = type; this.detail = init.detail; } },
        crypto: { randomUUID: () => 'wf-req-1' },
        screen: { availWidth: 1600, availHeight: 900 },
        setTimeout: (fn) => { fn(); return 1; },
        clearTimeout() {},
        setInterval: () => 1,
        clearInterval() {},
        document: {
            body,
            createElement: (tag) => makeMiniEl(tag),
            querySelectorAll: (sel) => body.querySelectorAll(sel),
            addEventListener: (t, fn) => { (docListeners[t] = docListeners[t] || []).push(fn); },
        },
        addEventListener: (t, fn) => { (winListeners[t] = winListeners[t] || []).push(fn); },
        dispatchEvent: (ev) => { dispatched.push(ev); return true; },
        open: (href, name, features) => {
            const win = { href, name, features, closed: false, focused: 0, focus() { this.focused += 1; } };
            openedPopups.push(win);
            return overrides.blockPopup ? null : win;
        },
        EveOSPortRegistry: { get: (_name, fb) => fb || 4100 },
        EveOSLocalControl: {
            baseUrl: () => 'http://127.0.0.1:9082',
            ensure: async ({ onProgress } = {}) => { onProgress?.({ controllerAvailable: true }); return true; },
            watchFusionStatus: async () => overrides.controlStatus?.() ?? {
                ok: true, running: false, state: 'stopped', setupRequired: false, installed: true,
                dependenciesReady: true, exposureMode: 'local',
                components: {
                    core: { label: 'Core', ready: true, installed: true, message: 'Ready' },
                    nuvio: { label: 'Nuvio', liveVerified: true, message: 'Live' },
                },
            },
        },
        EveWatchFusionRuntimeSensor: {
            matchesControlStatus: (s) => s?.stalePort !== true,
            configureExposure() {},
            heartbeatState: () => ({ embedded: false, detached: false }),
            isCanonical: (o) => String(o || '').includes('sslip'),
            isCandidateOrigin: (o) => String(o || '').includes('127.0.0.1'),
            hasCanonical: () => false,
            runtimeUrl: (s) => (s?.running ? new URL('http://127.0.0.1:4100/') : null),
            workspaceUrl: (s, opts) => (s?.running ? new URL(`http://127.0.0.1:4100/${opts?.detached ? '?detached=1' : ''}`) : null),
            probe: async () => overrides.directProbe?.() ?? null,
        },
        fetch: async (url, init = {}) => overrides.fetchImpl
            ? overrides.fetchImpl(url, init)
            : { ok: true, status: 200, json: async () => ({ ok: true, running: url.endsWith('/start'), state: url.endsWith('/start') ? 'running' : 'stopped' }) },
        ...overrides,
    };
    ctx.window = ctx;
    vm.createContext(ctx);
    vm.runInContext(fs.readFileSync(WF_HOST, 'utf8'), ctx, { filename: WF_HOST });
    return { api: ctx.EveWatchFusion, ctx, body, topBtn, winListeners, docListeners, dispatched, openedPopups };
}

test('EveWatchFusion host shell opens, reconciles direct/control status, starts, stops, detaches, and sets up core', async () => {
    let running = false;
    let setupRequired = true;
    const fetchCalls = [];
    const env = loadWatchFusionHost({
        controlStatus: () => ({
            ok: true, running, state: running ? 'running' : 'stopped',
            setupRequired, setupAvailable: true, installed: true, dependenciesReady: !setupRequired,
            exposureMode: 'lan',
            components: {
                core: { label: 'Core', ready: !setupRequired, installed: !setupRequired, message: 'Core msg' },
                nuvio: { label: 'Nuvio', liveVerified: running, message: 'Nuvio msg' },
            },
        }),
        directProbe: () => (running ? { port: 4100, url: 'http://127.0.0.1:4100/', origin: 'http://127.0.0.1:4100' } : null),
        fetchImpl: async (url, init) => {
            fetchCalls.push({ url, method: init.method });
            if (url.endsWith('/setup')) {
                setupRequired = false;
                return { ok: true, status: 200, json: async () => ({ ok: true, running: false, setupRequired: false, installed: true }) };
            }
            if (url.endsWith('/start')) {
                running = true;
                return { ok: true, status: 200, json: async () => ({ ok: true, running: true, state: 'running' }) };
            }
            if (url.endsWith('/stop')) {
                running = false;
                return { ok: true, status: 200, json: async () => ({ ok: true, running: false, state: 'stopped' }) };
            }
            return { ok: false, status: 500, json: async () => ({ error: 'bad' }) };
        },
    });

    const { api, body, topBtn, docListeners, winListeners, openedPopups } = env;
    api.prepareOpen();
    await api.open();
    const overlay = body.querySelector('#watchfusion-overlay');
    assert.equal(overlay.hidden, false);
    assert.equal(topBtn.getAttribute('aria-expanded'), 'true');
    assert.equal(overlay.querySelector('[data-wf-status]').textContent, 'Setup needed');

    // Setup core clears setupRequired
    await api.setupCore();
    assert.equal(fetchCalls.some((c) => c.url.endsWith('/setup')), true);

    // Start WatchFusion mounts embedded iframe + allows detach
    await api.start();
    assert.equal(api.getState().running, true);
    const frame = overlay.querySelector('.watchfusion-frame');
    assert.equal(frame.hidden, false);
    assert.equal(frame.src, 'http://127.0.0.1:4100/');

    // Detach opens popup, updates indicator, and closes overlay; second detach focuses existing popup
    const win = api.detach();
    assert.ok(win);
    assert.equal(openedPopups.length, 1);
    assert.equal(topBtn.dataset.detached, '1');
    assert.equal(overlay.hidden, true);
    assert.equal(api.detach(), win);
    assert.equal(win.focused, 2);

    // Presence event updates detached badge, Escape closes open overlay, stop clears frame
    await api.open();
    winListeners['eve:watchfusion-presence'][0]({ detail: { detached: false } });
    assert.equal(topBtn.dataset.detached, '0');
    await api.stop();
    assert.equal(api.getState().running, false);
    assert.equal(frame.src, 'about:blank');

    docListeners.keydown[0]({ key: 'Escape' });
    assert.equal(overlay.hidden, true);
});
