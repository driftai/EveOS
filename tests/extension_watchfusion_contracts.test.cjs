'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

test('extension/core catalog and protocol validate service entries, descriptors, and message envelopes', () => {
    const catalog = require(path.join(ROOT, 'extension/core/catalog.js'));
    const protocol = require(path.join(ROOT, 'extension/core/protocol.js'));

    assert.equal(catalog.services.length, 3);
    assert.ok(catalog.services.some((s) => s.id === 'eveos' && s.health.includes('/api/status')));
    assert.equal(catalog.candidate({ id: 'ext2', enabled: true, type: 'extension' }, 'self'), true);
    assert.equal(catalog.candidate({ id: 'self', enabled: true, type: 'extension' }, 'self'), false);
    assert.equal(catalog.candidate({ id: 'ext2', enabled: false, type: 'extension' }, 'self'), false);
    assert.equal(catalog.candidate({ id: 'app1', enabled: true, type: 'hosted_app' }, 'self'), false);
    assert.equal(catalog.descriptor({}), null);

    const desc = catalog.descriptor({
        id: 'nexus',
        name: 'Nexus',
        description: 'Bridge',
        capabilities: ['chat', 'observe'],
        actions: [
            { id: 'ping', label: 'Ping', description: 'Check', input: { kind: 'text', placeholder: 'Say hi' } },
            { id: 'badInput', input: { kind: 'file' } },
            { id: '  ' }
        ],
        dashboardUrl: 'http://127.0.0.1:9088/index.html',
        status: { connected: true }
    }, { id: 'ext-id', integration: 'included', moduleId: 'nexus-browser', version: '1.0.0' });
    assert.equal(desc.integration, 'included');
    assert.equal(desc.extensionId, 'ext-id');
    assert.equal(desc.actions.length, 2);
    assert.deepEqual(desc.actions[0].input, { kind: 'text', placeholder: 'Say hi' });
    assert.equal(desc.actions[1].input, null);
    assert.equal(desc.dashboardUrl, 'http://127.0.0.1:9088/index.html');

    // Non-localhost dashboardUrl is stripped.
    const unsafe = catalog.descriptor({ id: 'x', dashboardUrl: 'https://evil.example/a' });
    assert.equal(unsafe.dashboardUrl, '');
    assert.equal(unsafe.integration, 'standalone');

    const req = protocol.request(protocol.REQUESTS.INVOKE, { action: 'ping' });
    assert.equal(protocol.isRequest(req), true);
    assert.equal(protocol.isRequest(req, 'invoke'), true);
    assert.equal(protocol.isRequest(req, 'status'), false);
    assert.equal(protocol.isRequest({ channel: 'other', version: 1 }), false);
    const resp = protocol.response('invoke', { ok: 1 });
    assert.equal(protocol.isResponse(resp), true);
    assert.equal(protocol.isResponse({ ...resp, ok: false }), false);
});

test('watchfusion.mode-select renders exposure selector, syncs state, switches mode, and recovers on failure', async () => {
    const listeners = {};
    const fetchCalls = [];
    const timers = new Map();
    let timerId = 0;
    const flush = () => new Promise(resolve => setImmediate(resolve));
    let refreshed = 0;

    function makeNode(tag) {
        const node = {
            tagName: tag.toUpperCase(),
            className: '',
            dataset: {},
            attrs: {},
            children: [],
            value: '',
            textContent: '',
            disabled: false,
            title: '',
            _listeners: {},
            setAttribute(k, v) { this.attrs[k] = String(v); },
            append(child) { this.children.push(child); },
            insertBefore(child, ref) {
                const idx = this.children.indexOf(ref);
                if (idx >= 0) this.children.splice(idx, 0, child);
                else this.children.push(child);
            },
            addEventListener(ev, fn) { (this._listeners[ev] = this._listeners[ev] || []).push(fn); },
            querySelector(sel) {
                if (sel === '[data-wf-mode]') return this.children.find((c) => c.dataset?.wfMode === '1') || null;
                if (sel === '[data-wf-status]') return this.children.find((c) => c.dataset?.wfStatus === '1') || null;
                return null;
            }
        };
        return node;
    }

    const actions = makeNode('div');
    const badge = makeNode('span');
    badge.dataset.wfStatus = '1';
    actions.append(badge);
    const msgEl = makeNode('div');

    let nextModeResp = { ok: true, json: async () => ({ exposurePending: true, requestedExposureMode: 'lan', message: 'Switching to LAN' }) };
    let nextStatusResp = { ok: true, json: async () => ({ running: true, exposureMode: 'lan', message: 'Online LAN' }) };

    const sandbox = {
        window: {},
        document: {
            activeElement: null,
            createElement: makeNode,
            querySelector(sel) {
                if (sel === '#watchfusion-overlay .watchfusion-head-actions') return actions;
                if (sel === '#watchfusion-overlay [data-wf-message]') return msgEl;
                return null;
            }
        },
        AbortController,
        fetch: async (url, opts) => {
            fetchCalls.push({ url, opts });
            return url.includes('/mode') ? nextModeResp : nextStatusResp;
        },
        setTimeout(fn, delay) {
            timers.set(++timerId, { fn, delay });
            return timerId;
        },
        clearTimeout: id => timers.delete(id),
        addEventListener: (ev, fn) => { (listeners[ev] = listeners[ev] || []).push(fn); },
        EveOSLocalControl: { baseUrl: () => 'http://127.0.0.1:9082', ensure: async () => ({ ok: true }) },
        EveWatchFusion: {
            getState: () => ({ exposureMode: 'local', running: true }),
            refresh: async () => { refreshed += 1; }
        },
        Object, Number, String, Date, JSON, Promise, Error
    };
    sandbox.window = sandbox;
    vm.createContext(sandbox);
    const wfModePath = path.join(ROOT, 'js/modules/features/watchfusion/watchfusion.mode-select.js');
    vm.runInContext(
        fs.readFileSync(wfModePath, 'utf8'),
        sandbox,
        { filename: wfModePath }
    );

    // Sync creates selector with 3 modes and disables when controlPortCurrent === false.
    listeners['eve:watchfusion-status'][0]({ detail: { exposureMode: 'local', controlPortCurrent: false } });
    const select = actions.querySelector('[data-wf-mode]');
    assert.ok(select);
    assert.equal(select.children.length, 3);
    assert.equal(select.value, 'local');
    assert.equal(select.disabled, true);

    listeners['eve:watchfusion-status'][0]({ detail: { exposureMode: 'local', controlPortCurrent: true } });
    assert.equal(select.disabled, false);

    // Trigger mode switch -> POST /api/watchfusion/mode -> poll reaches LAN -> refreshes WatchFusion.
    select.value = 'lan';
    select._listeners.change[0]();
    await flush();
    assert.ok(fetchCalls.some((c) => c.url.endsWith('/api/watchfusion/mode')));
    assert.ok(fetchCalls.some((c) => c.url.endsWith('/api/watchfusion/status')));
    assert.equal(refreshed, 1);
    assert.equal(msgEl.textContent, 'Online LAN');
    assert.equal(select.disabled, false);

    // Failed mode switch unlocks selector and reports error.
    nextModeResp = { ok: false, status: 500, json: async () => ({ message: 'Mode denied' }) };
    select.value = 'cloudflare';
    select._listeners.change[0]();
    await flush();
    assert.equal(msgEl.textContent, 'Mode denied');
    assert.equal(select.disabled, false);
    assert.equal(select.value, 'local');
    assert.equal(timers.size, 0);

    // During a restart the previous endpoint may still report itself as running.
    nextModeResp = { ok: true, json: async () => ({ exposurePending: true, requestedExposureMode: 'cloudflare' }) };
    nextStatusResp = { ok: true, json: async () => ({ running: true, exposureMode: 'local' }) };
    fetchCalls.length = 0;
    select.value = 'cloudflare';
    select._listeners.change[0]();
    select._listeners.change[0]();
    await flush();
    assert.deepStrictEqual(fetchCalls.map(c => new URL(c.url).pathname), ['/api/watchfusion/mode', '/api/watchfusion/status']);
    assert.deepStrictEqual(JSON.parse(fetchCalls[0].opts.body), { mode: 'cloudflare' });
    assert.equal(select.disabled, true);
    assert.match(select.title, /Restarting WatchFusion in Remote mode/);
    assert.equal(refreshed, 1);
    assert.equal(timers.size, 1);
    const [retry] = timers.values();
    assert.equal(retry.delay, 1000);

    nextStatusResp = { ok: true, json: async () => ({ running: true, exposureMode: 'cloudflare' }) };
    await retry.fn();
    assert.equal(timers.size, 0);
    assert.equal(select.disabled, false);
    assert.equal(select.value, 'cloudflare');
    assert.equal(refreshed, 2);
    assert.match(msgEl.textContent, /online in Remote mode/);
});
