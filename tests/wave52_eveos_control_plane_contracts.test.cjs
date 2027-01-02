'use strict';
/* Wave 52 HIGH behavioral contracts for js/modules/gemini/server_control/eveosControlPlane.js. */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const CONTROL_FILE = path.join(ROOT, 'js/modules/gemini/server_control/eveosControlPlane.js');
const CONTROL_SRC = fs.readFileSync(CONTROL_FILE, 'utf8');

class FakeElement {
    constructor(tag = 'div', attrs = {}) {
        this.tag = tag;
        this.dataset = {};
        this.attrs = { ...attrs };
        this.classes = new Set();
        this.classList = {
            toggle: (c, force) => { if (force) this.classes.add(c); else this.classes.delete(c); },
        };
        this.listeners = {};
        this.textContent = '';
        this.title = '';
        this.hidden = false;
        this.disabled = false;
        this.parentElement = null;
        this._children = {};
    }
    setAttribute(k, v) { this.attrs[k] = String(v); }
    addEventListener(e, fn) { (this.listeners[e] ||= []).push(fn); }
    async click() { for (const fn of this.listeners.click || []) await fn(); }
    querySelector(sel) { return this._children[sel] || null; }
    matches(sel) { return sel.split(',').some((s) => this.attrs[s.trim().replace(/^\[|\]$/g, '')] !== undefined); }
}

function buildHarness({ readyState = 'complete', locationUrl = 'http://127.0.0.1:8765/EveOS.html', fetchHandler, localControl } = {}) {
    const statusEl = new FakeElement('span');
    const labelEl = new FakeElement('span');
    const iconEl = new FakeElement('span');
    const toggleBtn = new FakeElement('button', { 'data-eveos-control-toggle': '' });
    toggleBtn._children = { '[data-eveos-control-action-label]': labelEl, '.material-icons': iconEl };
    const openBtn = new FakeElement('button', { 'data-eveos-control-open': '' });
    const wrapper = new FakeElement('div');
    wrapper._children = { '[data-eveos-control-open]': openBtn };
    const control = new FakeElement('div', { 'data-eveos-control-plane': '' });
    control.parentElement = wrapper;
    control._children = { '[data-eveos-control-status]': statusEl, '[data-eveos-control-toggle]': toggleBtn };

    const events = [];
    const openedUrls = [];
    const intervals = [];
    const docListeners = {};
    let observerCb = null;

    const parsedLoc = new URL(locationUrl);
    const win = {
        location: { protocol: parsedLoc.protocol, origin: parsedLoc.origin, port: parsedLoc.port },
        config: { bridges: { localControlPort: 9082 } },
        EveOSLocalControl: localControl || null,
        setTimeout: (fn, _ms) => { const t = setTimeout(fn, 0); t.unref?.(); return t; },
        clearTimeout: (id) => clearTimeout(id),
        setInterval: (fn, ms) => { intervals.push({ fn, ms }); return intervals.length; },
        dispatchEvent: (ev) => { events.push({ type: ev.type, detail: ev.detail }); return true; },
        open: (url, target, features) => { openedUrls.push({ url, target, features }); },
    };
    const doc = {
        readyState,
        visibilityState: 'visible',
        documentElement: new FakeElement('html'),
        getElementById: (id) => (id === 'gemini-ui-root' ? {} : null),
        addEventListener: (e, fn) => { (docListeners[e] ||= []).push(fn); },
        querySelectorAll: (sel) => {
            if (sel === '[data-eveos-control-plane]') return [control];
            if (sel === '[data-eveos-control-toggle]') return [toggleBtn];
            if (sel === '[data-eveos-control-open]') return [openBtn];
            return [];
        },
    };
    class FakeCustomEvent {
        constructor(type, init = {}) { this.type = type; this.detail = init.detail; }
    }
    class FakeMutationObserver {
        constructor(cb) { observerCb = cb; }
        observe() {}
    }
    const sandbox = {
        window: win, document: doc, Element: FakeElement, CustomEvent: FakeCustomEvent,
        MutationObserver: FakeMutationObserver, AbortController, URL, Set, Array, Number, String, Boolean, Promise, Date, Error,
        fetch: async (url, opts) => {
            const out = await fetchHandler(url, opts);
            return {
                ok: out.ok !== false,
                status: out.status || (out.ok === false ? 500 : 200),
                async json() { return out.body ?? out; },
            };
        },
    };
    vm.runInNewContext(CONTROL_SRC, sandbox, { filename: CONTROL_FILE });
    return {
        api: win.EveOSControlPlane, win, doc, control, statusEl, labelEl, iconEl, toggleBtn, openBtn,
        events, openedUrls, intervals, docListeners, triggerMutation: (nodes) => observerCb?.([{ addedNodes: nodes }]),
    };
}

test('EveOSControlPlane refreshes control-plane status, falls back to direct web probe, and renders states', async () => {
    let phase = 'online';
    const h = buildHarness({
        fetchHandler: async (url) => {
            if (url.includes('/api/control-plane/status')) {
                if (phase === 'online') {
                    return { body: { service: 'eveos-control-plane', controllerAvailable: true, web: { running: true, state: 'running', url: 'http://127.0.0.1:8765/EveOS.html', port: 8765, message: 'OK' } } };
                }
                if (phase === 'blocked') {
                    return { body: { service: 'eveos-control-plane', controllerAvailable: true, web: { running: false, state: 'blocked', message: 'Busy' } } };
                }
                if (phase === 'wrong-service') {
                    return { body: { service: 'foreign', controllerAvailable: false } };
                }
                return { ok: false, status: 503, body: { message: 'down' } };
            }
            if (url.includes('/api/status')) {
                if (phase === 'wrong-service') return { body: { ok: true, service: 'eveos-local-server', url: 'http://127.0.0.1:8765/EveOS.html' } };
                throw new Error('offline');
            }
            return { ok: false, status: 404, body: {} };
        },
    });
    await new Promise((r) => setTimeout(r, 15));
    assert.equal(h.api.getState().webRunning, true);
    assert.equal(h.statusEl.textContent, 'Online');
    assert.equal(h.labelEl.textContent, 'Stop');
    assert.equal(h.openBtn.hidden, false);

    // Open button opens active webUrl with noopener.
    await h.openBtn.click();
    assert.equal(h.openedUrls[0].url, 'http://127.0.0.1:8765/EveOS.html');
    assert.equal(h.openedUrls[0].features, 'noopener');

    // Port blocked state from control plane.
    phase = 'blocked';
    await h.api.refreshStatus();
    assert.equal(h.statusEl.textContent, 'Port Blocked');
    assert.equal(h.labelEl.textContent, 'Start');
    assert.equal(h.openBtn.hidden, true);

    // Control plane returns wrong service -> direct web fallback still detects localhost online.
    phase = 'wrong-service';
    await h.api.refreshStatus();
    assert.equal(h.api.getState().controllerAvailable, false);
    assert.equal(h.api.getState().webRunning, true);
    assert.match(h.api.getState().message, /Enable local control/);

    // Both control plane and direct web offline -> Setup state.
    phase = 'down';
    await h.api.refreshStatus();
    assert.equal(h.statusEl.textContent, 'Setup');
    assert.equal(h.labelEl.textContent, 'Enable');
    assert.equal(h.api.getState().serverState, 'unavailable');

    // MutationObserver & interval poll trigger cleanly.
    h.triggerMutation([new FakeElement('button', { 'data-eveos-control-toggle': '' })]);
    assert.equal(h.intervals.length, 1);
    h.intervals[0].fn();
});

test('EveOSControlPlane handles ensureController, start/stop polling, global-stop event, and errors', async () => {
    let statusCalls = 0;
    let launchRequested = 0;
    let ensureShouldFail = false;
    let postMode = 'poll-ready';
    const h = buildHarness({
        readyState: 'loading',
        locationUrl: 'file:///C:/EveOS.html',
        localControl: {
            baseUrl: () => 'http://127.0.0.1:9082',
            requestLaunch: () => { launchRequested += 1; },
            getBootstrapAttemptedAt: () => 12345,
            ensure: async ({ onProgress }) => {
                if (ensureShouldFail) throw new Error('bridge denied');
                await onProgress?.();
                return { baseUrl: 'http://127.0.0.1:9082', web: { running: false, state: 'stopped', port: 8765 } };
            },
        },
        fetchHandler: async (url, opts) => {
            if (url.includes('/api/control-plane/status')) {
                statusCalls += 1;
                if (statusCalls <= 2) throw new Error('not up yet');
                return {
                    body: {
                        service: 'eveos-control-plane', controllerAvailable: true,
                        web: { running: postMode !== 'stopped', state: postMode !== 'stopped' ? 'running' : 'stopped', port: 8765 },
                    },
                };
            }
            if (url.includes('/api/eveos-server/start')) {
                assert.equal(opts.method, 'POST');
                if (postMode === 'post-fail') return { ok: false, status: 500, body: { message: 'start boom' } };
                return { body: { running: false, state: 'starting', port: 8765 } }; // Forces waitForWeb() poll.
            }
            if (url.includes('/api/eveos-server/stop')) {
                postMode = 'stopped';
                return { body: { running: false, state: 'stopped', port: 8765 } };
            }
            throw new Error('offline');
        },
    });
    // DOMContentLoaded defers init until fired.
    assert.equal(h.docListeners.DOMContentLoaded.length, 1);
    h.docListeners.DOMContentLoaded[0]();
    await new Promise((r) => setTimeout(r, 15));

    // ensureController failure path sets error state.
    ensureShouldFail = true;
    const failedEnsure = await h.api.start();
    assert.equal(failedEnsure.serverState, 'error');
    assert.match(failedEnsure.message, /bridge denied/);

    // Toggle click requests launch, ensures controller, POSTs /start, and polls via waitForWeb until running.
    ensureShouldFail = false;
    await h.toggleBtn.click();
    assert.equal(launchRequested, 1);
    assert.equal(h.api.getState().webRunning, true);
    assert.equal(h.api.getState().bootstrapAttemptedAt, 12345);

    // Stop emits eve:eveos-global-stop and transitions cleanly to stopped.
    const stopped = await h.api.stop();
    assert.equal(stopped.webRunning, false);
    assert.ok(h.events.some((e) => e.type === 'eve:eveos-global-stop'));

    // POST error transitions to error state cleanly.
    postMode = 'post-fail';
    const errRes = await h.api.toggle();
    assert.equal(errRes.serverState, 'error');
    assert.match(errRes.message, /start boom/);
});
