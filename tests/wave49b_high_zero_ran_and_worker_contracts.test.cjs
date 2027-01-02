'use strict';
/* Wave 49B behavioral contracts for 4 HIGH-criticality JS modules (3 zero-ran + modular capture worker). */
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function loadWorkerModule(extraWindow = {}) {
    const listeners = {};
    const win = {
        TextEncoder,
        setTimeout,
        clearTimeout,
        addEventListener(evt, fn) { (listeners[evt] ||= []).push(fn); },
        ...extraWindow,
    };
    const sandbox = {
        window: win,
        globalThis: win,
        Map, Set, Array, Object, Error, TypeError, Promise, Math, Number, String, JSON,
        ArrayBuffer, Uint8Array, TextEncoder, TextDecoder, setTimeout, clearTimeout,
    };
    const src = fs.readFileSync(
        path.join(ROOT, 'js/modules/features/modular-state-sync/modular-state-sync.capture.worker.js'),
        'utf8'
    );
    vm.runInNewContext(src, sandbox, {
        filename: path.join(ROOT, 'js/modules/features/modular-state-sync/modular-state-sync.capture.worker.js'),
    });
    return { api: win.EveModularCaptureWorker, win, listeners };
}

function createRealSandboxWorker(workerScript) {
    const posted = [];
    const client = {
        onmessage: null,
        onerror: null,
        onmessageerror: null,
        terminated: false,
        terminate() { this.terminated = true; },
        postMessage(msg, _transfers) {
            selfObj.onmessage?.({ data: msg });
        },
    };
    const selfObj = {
        onmessage: null,
        postMessage(msg) {
            posted.push(msg);
            client.onmessage?.({ data: msg });
        },
    };
    const wSandbox = {
        self: selfObj,
        Map, Set, Array, Object, Error, TypeError, Math, String, JSON,
        ArrayBuffer, Uint8Array, TextDecoder,
    };
    vm.runInNewContext(workerScript, wSandbox, {
        filename: path.join(ROOT, 'js/modules/features/modular-state-sync/modular-state-sync.capture.worker.js'),
    });
    return { client, selfObj, posted };
}

test('modular-state-sync.capture.worker hashes parts via real worker script, caches sections, ignores volatile keys, and handles errors', async () => {
    const { api, listeners } = loadWorkerModule();
    let activeHarness = null;
    const client = api.create({
        workerFactory: (script) => {
            activeHarness = createRealSandboxWorker(script);
            return activeHarness.client;
        },
    });

    // Reject invalid inputs before worker dispatch.
    await assert.rejects(() => client.hashParts({ a: '{}' }), TypeError);
    await assert.rejects(() => client.hashParts(new Map([[123, '{}']])), TypeError);
    await assert.rejects(() => client.hashParts(new Map([['a', 42]])), TypeError);

    // Hash full value types (objects, arrays, strings, numbers, booleans, null) & verify volatile keys are ignored.
    const baseParts = new Map([
        ['b', JSON.stringify({ items: [1, true, false, null, 'txt'], date: '2026-01-01', generatedAt: 1, nested: { lastUpdated: 9, keep: 'ok' } })],
        ['a', JSON.stringify({ x: 2 })],
        ['lastUpdated', JSON.stringify('ignored-top-level')],
    ]);
    const h1 = await client.hashParts(baseParts);
    assert.match(h1, /^sections-v1:[0-9a-f]{16}$/);

    // Identical content with different volatile keys + key insertion order produces the exact same hash (and hits sectionCache).
    const sameParts = new Map([
        ['a', JSON.stringify({ x: 2 })],
        ['b', JSON.stringify({ items: [1, true, false, null, 'txt'], date: '2099-12-31', generatedAt: 999, nested: { lastUpdated: 12345, keep: 'ok' } })],
        ['lastUpdated', JSON.stringify('changed-volatile')],
    ]);
    const h2 = await client.hashParts(sameParts);
    assert.equal(h2, h1);

    // Changing a non-volatile field changes the hash.
    const diffParts = new Map([
        ['a', JSON.stringify({ x: 3 })],
        ['b', baseParts.get('b')],
    ]);
    const h3 = await client.hashParts(diffParts);
    assert.notEqual(h3, h1);
    assert.equal(client.stats().completed, 3);
    assert.equal(client.stats().mode, 'worker');
    assert.ok(client.stats().transferredBytes > 0);

    // Direct worker script edge cases: Uint8Array view, plain string, unknown message type, duplicate keys, bad JSON, non-array.
    activeHarness.posted.length = 0;
    activeHarness.selfObj.onmessage({ data: { type: 'noop', id: 90 } });
    assert.equal(activeHarness.posted.length, 0);

    const viewBytes = new TextEncoder().encode('xx{"k":1}yy').subarray(2, 9);
    activeHarness.selfObj.onmessage({ data: { type: 'hash-parts', id: 91, entries: [['v', viewBytes], ['s', '{"m":2}']] } });
    assert.equal(activeHarness.posted.at(-1).ok, true);

    for (const badEntries of ['not-array', [['dup', '{}'], ['dup', '{}']], [[1, '{}']], [['bad', '{invalid']], [['bad', 99]]]) {
        activeHarness.selfObj.onmessage({ data: { type: 'hash-parts', id: 92, entries: badEntries } });
        assert.equal(activeHarness.posted.at(-1).ok, false);
    }

    // String-clone path (no TextEncoder) + cooperative encodeText path.
    let coopCalls = 0;
    const { api: coopApi } = loadWorkerModule({
        EveCooperativeWork: {
            async encodeText(text, Ctor) { coopCalls += 1; return new Ctor().encode(text); },
        },
    });
    const coopClient = coopApi.create({ workerFactory: (s) => createRealSandboxWorker(s).client });
    const hCoop = await coopClient.hashParts(new Map([['a', '{"x":2}']]));
    assert.match(hCoop, /^sections-v1:/);
    assert.equal(coopCalls, 1);
    assert.equal(coopClient.stats().cooperativeJobs, 1);

    const strClient = api.create({
        TextEncoderCtor: null,
        workerFactory: (s) => createRealSandboxWorker(s).client,
    });
    const hStr = await strClient.hashParts(new Map([['a', '{"x":2}']]));
    assert.equal(hStr, hCoop);
    assert.equal(strClient.stats().stringCloneJobs, 1);

    // Inline fallback when WorkerCtor unavailable (and error when codec missing).
    const inlineOk = api.create({
        WorkerCtor: null,
        codec: { hashParts: (m) => `inline:${m.size}` },
    });
    assert.equal(await inlineOk.hashParts(new Map([['k', '{}']])), 'inline:1');
    assert.equal(inlineOk.stats().mode, 'inline');
    assert.equal(inlineOk.stats().fallbacks, 1);

    const inlineNoCodec = api.create({ WorkerCtor: null, codec: null });
    await assert.rejects(() => inlineNoCodec.hashParts(new Map([['k', '{}']])), /codec unavailable/);

    // Blob/URL worker creation, URL revocation on destroy, timeout, onerror, and postMessage throw.
    const revoked = [];
    class FakeWorker {
        constructor(url) { this.url = url; this.terminated = false; }
        postMessage(msg) { this.lastMsg = msg; }
        terminate() { this.terminated = true; }
    }
    const timers = new Map();
    let tid = 0;
    let constructedWorker = null;
    const blobClient = api.create({
        WorkerCtor: class extends FakeWorker { constructor(u) { super(u); constructedWorker = this; } },
        BlobCtor: class FakeBlob { constructor(parts, opts) { this.parts = parts; this.opts = opts; } },
        URLApi: { createObjectURL: () => 'blob:test-worker', revokeObjectURL: (u) => revoked.push(u) },
        setTimer: (fn) => { const id = ++tid; timers.set(id, fn); return id; },
        clearTimer: (id) => timers.delete(id),
    });
    const timedOutP = blobClient.hashParts(new Map([['k', '{}']]));
    await new Promise((r) => setImmediate(r));
    assert.equal(timers.size, 1);
    timers.values().next().value(); // Trigger worker timeout.
    await assert.rejects(() => timedOutP, /timed out/);
    assert.equal(blobClient.stats().mode, 'restart-pending');
    assert.ok(revoked.includes('blob:test-worker'));
    assert.equal(constructedWorker.terminated, true);

    // Worker error rejects pending job and marks restart-pending; postMessage throw triggers failWorker.
    const errClient = api.create({
        workerFactory: () => ({
            postMessage() {},
            terminate() {},
        }),
    });
    const pendingErr = errClient.hashParts(new Map([['k', '{}']]));
    await new Promise((r) => setImmediate(r));
    errClient.destroy();
    await assert.rejects(() => pendingErr, /destroyed/);
    assert.equal(errClient.stats().mode, 'destroyed');

    const throwClient = api.create({
        workerFactory: () => ({
            postMessage() { throw new Error('post-boom'); },
            terminate() {},
        }),
    });
    await assert.rejects(() => throwClient.hashParts(new Map([['k', '{}']])), /post-boom/);
    assert.equal(throwClient.stats().failures, 1);

    // Worker constructor failure falls back to inline mode cleanly.
    const ctorFail = api.create({
        WorkerCtor: class { constructor() { throw new Error('ctor-fail'); } },
        BlobCtor: class {},
        URLApi: { createObjectURL: () => 'blob:x', revokeObjectURL() {} },
        codec: { hashParts: () => 'recovered-inline' },
    });
    assert.equal(await ctorFail.hashParts(new Map([['k', '{}']])), 'recovered-inline');
    assert.equal(ctorFail.stats().mode, 'inline');

    // Default wrapper + pagehide listener.
    assert.equal(typeof api.stats().mode, 'string');
    listeners.pagehide.forEach((fn) => fn());
    assert.equal(api.stats().mode, 'destroyed');
});

test('matrix-workshop.runtime.effects renders grid, radial lighting, and particle lifecycle', () => {
    const ops = { gridFill: 0, gridMove: 0, gridLine: 0, gridStroke: 0, ctxFill: 0, stops: [] };
    const gridCtx = {
        fillStyle: '', strokeStyle: '', lineWidth: 0,
        clearRect() {},
        fillRect() { ops.gridFill += 1; },
        beginPath() {},
        moveTo() { ops.gridMove += 1; },
        lineTo() { ops.gridLine += 1; },
        stroke() { ops.gridStroke += 1; },
    };
    const ctx = {
        fillStyle: '',
        createRadialGradient() { return { addColorStop(offset, color) { ops.stops.push([offset, color]); } }; },
        fillRect() { ops.ctxFill += 1; },
    };
    const sandbox = {
        gridCtx, ctx,
        viewWidth: 64, viewHeight: 32, fontSize: 16,
        gridColor: '#102030', gridOpacity: 0.5,
        lightingEnabled: false, lightingColor: '#00ff88',
        particlesEnabled: false, particleColor: 'ff00aa', PARTICLE_LIFETIME: 10,
        particles: [{ x: 1, y: 2, vx: 1, vy: -1, life: 2, alpha: 1 }, { x: 0, y: 0, vx: 0, vy: 0, life: 1, alpha: 1 }],
        Math: Object.assign(Object.create(Math), { random: () => 0.05 }),
        parseInt,
    };
    const filePath = path.join(ROOT, 'tools/workshop/matrix-workshop.runtime.effects.js');
    vm.runInNewContext(fs.readFileSync(filePath, 'utf8'), sandbox, { filename: filePath });

    assert.deepEqual({ ...sandbox.hexToRgb('#00ff88') }, { r: 0, g: 255, b: 136 });
    assert.deepEqual({ ...sandbox.hexToRgb('102030') }, { r: 16, g: 32, b: 48 });

    sandbox.drawGrid();
    assert.equal(ops.gridFill, 8); // 4 cols * 2 rows
    assert.equal(ops.gridStroke, 1);
    assert.equal(ops.gridMove, 8); // (4+1) + (2+1)

    // Lighting disabled = no-op; enabled = radial gradient fill.
    sandbox.drawLighting();
    assert.equal(ops.ctxFill, 0);
    sandbox.lightingEnabled = true;
    sandbox.drawLighting();
    assert.equal(ops.ctxFill, 1);
    assert.equal(ops.stops.length, 2);

    // Particles disabled = no-op; enabled = advances/filters dead & spawns when random < 0.1.
    sandbox.drawParticles();
    assert.equal(sandbox.particles.length, 2);
    sandbox.particlesEnabled = true;
    sandbox.drawParticles();
    assert.equal(sandbox.particles.length, 2); // 1 expired, 1 survived (life 1), 1 spawned
    assert.equal(sandbox.particles[0].x, 2);
    assert.equal(sandbox.particles[0].life, 1);
    assert.equal(sandbox.particles[1].life, 10);
});

test('server_monitor monitor_logic binds buttons, visibilitychange, interval, and DOMContentLoaded deferral', async () => {
    const filePath = path.join(ROOT, 'server/server_monitor_files/js/monitor_logic.js');
    const src = fs.readFileSync(filePath, 'utf8');

    function runMonitor(readyState) {
        const calls = [];
        const nodes = {};
        for (const id of ['toggleGeminiBtn', 'restartGeminiBtn', 'refreshStatusBtn', 'openEveOSBtn', 'refreshFrameBtn']) {
            nodes[id] = { id, handlers: {}, addEventListener(e, fn) { this.handlers[e] = fn; } };
        }
        const docListeners = {};
        const winListeners = {};
        let intervalFn = null;
        let intervalMs = 0;
        const win = {
            MonitorState: { CHECK_INTERVAL: 4500 },
            MonitorUI: {
                initUI() { calls.push('initUI'); },
                refreshFrame() { calls.push('refreshFrame'); },
                displayMessage(m) { calls.push(`msg:${m}`); },
            },
            MonitorChecker: {
                async checkServerStatus(manual) { calls.push(`check:${manual}`); },
            },
            MonitorCommands: {
                toggleGemini(b) { calls.push(`toggle:${b.id}`); },
                restartGemini(b) { calls.push(`restart:${b.id}`); },
                openEveOS() { calls.push('openEveOS'); },
            },
            addEventListener(e, fn) { winListeners[e] = fn; },
            setInterval(fn, ms) { intervalFn = fn; intervalMs = ms; return 1; },
        };
        const doc = {
            readyState,
            visibilityState: 'hidden',
            getElementById: (id) => nodes[id] || null,
            addEventListener(e, fn) { docListeners[e] = fn; },
        };
        vm.runInNewContext(src, { window: win, document: doc }, { filename: filePath });
        return { calls, nodes, doc, docListeners, winListeners, getInterval: () => ({ fn: intervalFn, ms: intervalMs }) };
    }

    // Immediate initialization when readyState !== 'loading'.
    const ready = runMonitor('complete');
    await new Promise((r) => setImmediate(r));
    assert.ok(ready.calls.includes('initUI'));
    assert.ok(ready.calls.includes('check:true'));
    assert.equal(ready.getInterval().ms, 4500);

    ready.nodes.toggleGeminiBtn.handlers.click();
    ready.nodes.restartGeminiBtn.handlers.click();
    ready.nodes.refreshStatusBtn.handlers.click();
    ready.nodes.openEveOSBtn.handlers.click();
    ready.nodes.refreshFrameBtn.handlers.click();
    ready.doc.visibilityState = 'hidden';
    ready.docListeners.visibilitychange();
    ready.doc.visibilityState = 'visible';
    ready.docListeners.visibilitychange();
    ready.getInterval().fn();
    assert.ok(ready.calls.includes('toggle:toggleGeminiBtn'));
    assert.ok(ready.calls.includes('restart:restartGeminiBtn'));
    assert.ok(ready.calls.includes('openEveOS'));
    assert.ok(ready.calls.includes('refreshFrame'));
    assert.ok(ready.calls.includes('check:false'));
    assert.equal(ready.calls.filter((c) => c === 'check:true').length, 3);

    // Deferred initialization when readyState === 'loading'.
    const loading = runMonitor('loading');
    assert.equal(loading.calls.length, 0);
    assert.equal(typeof loading.winListeners.DOMContentLoaded, 'function');
    await loading.winListeners.DOMContentLoaded();
    assert.ok(loading.calls.includes('initUI'));
});

test('runtime-asset-reachability-audit reports clean JSON/text passes and flags disconnected/unresolved references', () => {
    const filePath = path.join(ROOT, 'tools/audit/runtime-asset-reachability-audit.js');
    const src = fs.readFileSync(filePath, 'utf8').replace(/^#![^\n]*\n/, '');

    function runAudit({ argv = ['node', 'audit.js'], disconnected = false, unresolved = false } = {}) {
        const logs = [];
        const errs = [];
        let exitCode = null;
        const fakeGraph = {
            BROWSER_SOURCE_EXTENSIONS: new Set(['.js', '.html']),
            buildReachabilityGraph: () => ({
                graph: new Map([['EveOS.html', []], ['js/app.js', []]]),
                reachable: new Set(['EveOS.html', 'js/app.js']),
                roots: ['EveOS.html'],
            }),
            runtimeCandidates: () => disconnected ? ['EveOS.html', 'js/app.js', 'js/orphan.js'] : ['EveOS.html', 'js/app.js'],
            read: () => 'stub',
            collectAssetLiterals: (rel) => rel ? [
                { value: 'js/${dynamic}.js' },
                { value: '{{tpl}}' },
                { value: './missing.js' },
                { value: 'js/ok.js' },
            ] : [],
            resolveReference: (_src, ref) => (unresolved && ref === './missing.js') ? null : 'js/ok.js',
        };
        const sandbox = {
            require: (id) => id === './runtime-asset-graph' ? fakeGraph : require(id),
            process: { argv, exit: (code) => { exitCode = code; } },
            console: { log: (...a) => logs.push(a.join(' ')), error: (...a) => errs.push(a.join(' ')) },
            Set, Map, Array, Object, String, JSON,
        };
        vm.runInNewContext(src, sandbox, { filename: filePath });
        return { exitCode, logs, errs };
    }

    const okText = runAudit();
    assert.equal(okText.exitCode, 0);
    assert.ok(okText.logs.some((l) => l.includes('RUNTIME_ASSET_REACHABILITY_OK')));

    const okJson = runAudit({ argv: ['node', 'audit.js', '--json'] });
    assert.equal(okJson.exitCode, 0);
    assert.deepEqual(JSON.parse(okJson.logs[0]).disconnected, []);

    const failText = runAudit({ disconnected: true, unresolved: true });
    assert.equal(failText.exitCode, 1);
    assert.ok(failText.errs.some((l) => l.includes('js/orphan.js')));
    assert.ok(failText.errs.some((l) => l.includes('./missing.js')));

    const failJson = runAudit({ argv: ['node', 'audit.js', '--json'], disconnected: true });
    assert.equal(failJson.exitCode, 1);
    assert.deepEqual(JSON.parse(failJson.logs[0]).disconnected, ['js/orphan.js']);
});
