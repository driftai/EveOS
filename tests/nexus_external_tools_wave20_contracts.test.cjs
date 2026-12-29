'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { makeMiniEl } = require('./helpers/mini_dom_harness.cjs');
const extTools = require('../tools/Nexus-Browser/public/external-tools-ui.js');

function makeStorage(initial = null) {
    const map = new Map();
    if (initial !== null) map.set(extTools.STORAGE_KEY, initial);
    return {
        getItem: (k) => (map.has(k) ? map.get(k) : null),
        setItem: (k, v) => map.set(k, String(v)),
        _map: map,
    };
}

function makeDoc(mode = 'external') {
    const body = makeMiniEl('body');
    body.dataset.bridgeMode = mode;
    const panel = makeMiniEl('section', 'externalToolsPanel');
    body.appendChild(panel);
    const doc = {
        body, hidden: false,
        createElement: (tag) => {
            const node = makeMiniEl(tag);
            if (tag === 'form') node.reset = () => { for (const inp of node.querySelectorAll('input')) inp.value = ''; };
            return node;
        },
        getElementById: (id) => (id === 'externalToolsPanel' ? panel : body.querySelector('#' + id)),
    };
    return { doc, panel, body };
}

test('validateLoopbackUrl and sanitizeCustomTools enforce strict loopback-only hygiene', () => {
    assert.equal(extTools.validateLoopbackUrl('').ok, false);
    assert.equal(extTools.validateLoopbackUrl('not a url').ok, false);
    assert.equal(extTools.validateLoopbackUrl('https://127.0.0.1:9091/').ok, false);
    assert.equal(extTools.validateLoopbackUrl('http://user:pass@127.0.0.1:9091/').ok, false);
    assert.equal(extTools.validateLoopbackUrl('http://example.com:9091/').ok, false);

    const ok = extTools.validateLoopbackUrl('http://127.0.0.1:9092/panel');
    assert.equal(ok.ok, true);
    assert.equal(ok.url, 'http://127.0.0.1:9092/panel');
    assert.equal(extTools.validateLoopbackUrl('http://localhost:8080/').ok, true);

    const clean = extTools.sanitizeCustomTools([
        null,
        { id: 'novawatch', url: 'http://127.0.0.1:9999/' }, // reserved built-in id blocked
        { id: 'bad', url: 'http://evil.invalid/' },
        { id: 't1', name: 'Companion', url: 'http://127.0.0.1:9093/', healthPath: '//evil' },
        { id: 't1', name: 'Duplicate', url: 'http://127.0.0.1:9094/' },
        { url: 'http://localhost:9095/', healthPath: '/health' },
    ]);
    assert.equal(clean.length, 2);
    assert.equal(clean[0].id, 't1');
    assert.equal(clean[0].healthPath, '/');
    assert.equal(clean[1].id, 'custom-2');
    assert.equal(clean[1].healthPath, '/health');
    assert.equal(clean[1].builtIn, false);
});

test('createController manages status probes, start/stop power control, custom tool CRUD, and frame controls', async (t) => {
    const { doc, panel, body } = makeDoc('external');
    let ctrl = null;
    t.after(() => { body.dataset.bridgeMode = 'chat'; ctrl?.syncPolling(); });
    const storage = makeStorage(JSON.stringify([
        { id: 'custom-one', name: 'Metrics', url: 'http://127.0.0.1:9191/', healthPath: '/health' },
    ]));
    const calls = [];
    let builtInOnline = false;
    let failStatus = false;

    const fetchImpl = async (url, init = {}) => {
        calls.push({ url, method: init.method || 'GET', body: init.body ? JSON.parse(init.body) : null });
        if (url === '/external-tools/status') {
            if (failStatus) throw new Error('network down');
            return {
                ok: true,
                json: async () => ({
                    tools: [{
                        id: 'novawatch', name: 'NovaWatch', eyebrow: 'EVEOS / EXTERNAL TOOLS',
                        description: 'Watcher', url: 'http://127.0.0.1:9091/',
                        builtIn: true, manageable: true, online: builtInOnline,
                        summary: builtInOnline ? 'Online · 127.0.0.1:9091' : 'Offline',
                    }],
                }),
            };
        }
        if (url === '/external-tools/probe') {
            return { ok: true, json: async () => ({ tool: { online: true, summary: 'Healthy' } }) };
        }
        if (url === '/external-tools/control') {
            const payload = JSON.parse(init.body);
            if (payload.action === 'start') {
                builtInOnline = true;
                return {
                    ok: true,
                    json: async () => ({
                        tool: {
                            id: 'novawatch', name: 'NovaWatch', url: 'http://127.0.0.1:9091/',
                            builtIn: true, manageable: true, online: true, summary: 'Online',
                        },
                    }),
                };
            }
            builtInOnline = false;
            return {
                ok: true,
                json: async () => ({
                    tool: {
                        id: 'novawatch', name: 'NovaWatch', url: 'http://127.0.0.1:9091/',
                        builtIn: true, manageable: true, online: false, summary: 'Stopped',
                    },
                }),
            };
        }
        return { ok: false, json: async () => ({ error: 'unknown' }) };
    };

    ctrl = extTools.createController({ doc, fetchImpl, storage });
    assert.ok(ctrl);
    await new Promise((r) => setTimeout(r, 15));

    // Built-in offline initially shows offline notice + Start button; custom tool probed online.
    const frame = doc.getElementById('externalToolFrame');
    const offline = doc.getElementById('externalToolOfflineNotice');
    const powerBtn = doc.getElementById('externalToolPower');
    assert.equal(frame.hidden, true);
    assert.equal(offline.hidden, false);
    assert.equal(powerBtn.textContent, 'Start');
    assert.equal(ctrl.state.custom[0].online, true);

    // Start built-in tool -> mounts frame; Stop -> clears frameSrc to about:blank.
    doc.getElementById('externalToolStartOffline').click();
    await new Promise((r) => setTimeout(r, 15));
    assert.equal(frame.hidden, false);
    assert.equal(frame.src, 'http://127.0.0.1:9091/');
    assert.equal(powerBtn.textContent, 'Stop');

    powerBtn.click();
    await new Promise((r) => setTimeout(r, 15));
    assert.equal(frame.src, 'about:blank');
    assert.equal(ctrl.state.frameSrc, '');

    // Tall view + reload + load-anyway buttons
    const tallBtn = doc.getElementById('externalToolTallToggle');
    tallBtn.click();
    assert.equal(ctrl.state.tall, true);
    assert.equal(tallBtn.textContent, 'Standard height');
    doc.getElementById('externalToolReload').click();
    await new Promise((r) => setTimeout(r, 30));
    assert.equal(frame.src, 'http://127.0.0.1:9091/');

    // Add custom tool form validation & save
    doc.getElementById('externalToolsAddToggle').click();
    const form = doc.getElementById('externalToolsAddForm');
    assert.equal(form.hidden, false);
    const nameInput = doc.getElementById('externalToolNameInput');
    const urlInput = doc.getElementById('externalToolUrlInput');
    const descInput = doc.getElementById('externalToolDescInput');

    urlInput.value = 'https://remote.example/';
    nameInput.value = 'Bad';
    form.dispatch('submit');
    assert.match(form.querySelector('.ext-tools__form-msg').textContent, /Only local http/);

    urlInput.value = 'http://127.0.0.1:9292/';
    nameInput.value = '   ';
    form.dispatch('submit');
    assert.match(form.querySelector('.ext-tools__form-msg').textContent, /Enter a tool name/);

    nameInput.value = 'My Local UI';
    descInput.value = 'Helper dashboard';
    form.dispatch('submit');
    await new Promise((r) => setTimeout(r, 15));
    assert.equal(form.hidden, true);
    assert.equal(ctrl.state.custom.length, 2);
    assert.equal(doc.getElementById('externalToolActiveName').textContent, 'My Local UI');
    assert.equal(doc.getElementById('externalToolRemove').hidden, false);

    // Remove newly added custom tool restores selection to built-in
    doc.getElementById('externalToolRemove').click();
    assert.equal(ctrl.state.custom.length, 1);
    assert.equal(ctrl.state.selectedId, 'novawatch');

    // Switch pill to custom-one, then hide panel via syncPolling to clear timer
    const customPill = doc.getElementById('externalToolsList').querySelector('[data-external-tool-id="custom-one"]');
    customPill.click();
    assert.equal(ctrl.state.selectedId, 'custom-one');
    await new Promise((r) => setTimeout(r, 15));

    // Status fetch failure marks null built-in offline cleanly
    ctrl.state.builtIn[0].online = null;
    failStatus = true;
    await ctrl.refreshStatuses();
    assert.equal(ctrl.state.builtIn[0].online, false);

    body.dataset.bridgeMode = 'chat';
    ctrl.syncPolling();
    assert.equal(ctrl.state.pollTimer, null);
    assert.equal(extTools.createController({ doc: { getElementById: () => null } }), null);
});
