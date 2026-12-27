const test = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function loadFile(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

test('dashboard navigation keys cancel scroll preservation only outside editing controls', () => {
    const events = {};
    const document = { addEventListener: (type, handler) => { events[type] = handler; } };
    const ctx = vm.createContext({ document, window: { addEventListener() {} } });
    loadFile(ctx, 'js/modules/ui/dashboard.runtime.js');
    ctx._scrollSave = 125;
    for (const activeElement of [{ tagName: 'INPUT' }, { tagName: 'SELECT' }, { isContentEditable: true }]) {
        document.activeElement = activeElement;
        events.keydown({ key: 'PageDown' });
    }
    document.activeElement = null;
    events.keydown({ key: 'Enter' });
    assert.equal(ctx.hasDashboardScrollPreservation(), true);
    assert.equal(ctx.window._dashboardScrollActivitySeq, 0);
    events.keydown({ key: 'PageDown' });
    assert.equal(ctx.hasDashboardScrollPreservation(), false);
    assert.equal(ctx.window._dashboardScrollActivitySeq, 1);
});

test('sidebar drag state distinguishes groups from workspaces and clears after a drop', () => {
    const ctx = vm.createContext({ window: {}, config: {} });
    loadFile(ctx, 'js/modules/ui/sidebar.runtime.view-state.js');
    loadFile(ctx, 'js/modules/ui/sidebar.runtime.shared.js');
    const bar = { classList: { add() {}, remove() {} }, querySelectorAll: () => [] };
    const drag = ctx.window.EveSidebarRuntime.createRenderContext(bar);
    drag.setDragState('group', ' group-1 ');
    assert.equal(drag.getDraggedGroupId(), 'group-1');
    assert.equal(drag.getDraggedWorkspaceId(), '');
    drag.setDragState('workspace', 'ws-1');
    assert.equal(drag.getDraggedGroupId(), '');
    assert.equal(drag.getDraggedWorkspaceId(), 'ws-1');
    drag.clearDragState();
    assert.equal(drag.getDraggedWorkspaceId(), '');
    assert.equal(drag.getDraggedGroupId(), '');
});

test('Gemini control reports the initial backend status while the page stays passive', async () => {
    const requests = [], events = [];
    const location = { protocol: 'http:', origin: 'http://localhost:8765' };
    const window = {
        location, addEventListener() {}, setInterval() {},
        dispatchEvent: event => events.push(event),
        GeminiServerNetwork: {
            localCandidateBases: () => [location.origin],
            fetchJson: async (url, options) => {
                requests.push([url, options]);
                return { running: true, state: 'running' };
            }
        }
    };
    const document = { readyState: 'complete', addEventListener() {}, querySelectorAll: () => [] };
    const ctx = vm.createContext({ window, document, location, CustomEvent });
    for (const suffix of ['.state', '.connection', '']) {
        loadFile(ctx, 'js/modules/gemini/server_control/geminiServerControl' + suffix + '.js');
    }
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(requests, [[location.origin + '/api/gemini-server/status', null]]);
    const state = window.GeminiServerControl.getState();
    assert.equal(state.running, true);
    assert.equal(state.desiredRunning, false);
    assert.equal(state.connectionPhase, 'passive');
    assert.equal(events.at(-1).type, 'eve:gemini-server-status');
    assert.equal(events.at(-1).detail.connectionPhase, 'passive');
});

test('startup paints the dashboard before scheduling suggestions and favicon warmup', async () => {
    const tasks = new Map(), events = [];
    const ctx = vm.createContext({
        window: { EveFaviconCache: { warmup: opts => events.push(opts.reason) } },
        location: { protocol: 'file:' }, localStorage: { getItem: () => null },
        document: { getElementById: () => null }, config: {}, getCoreStorage: () => null,
        markCoreStateClean() {}, markConfigClean() {},
        renderSidebar: () => events.push('sidebar'), renderDashboard: () => events.push('dashboard'),
        updateSuggestions: () => events.push('suggestions'),
        setTimeout: (fn, ms) => tasks.set(ms, fn)
    });
    loadFile(ctx, 'js/modules/core/storage.load.js');
    const started = ctx.loadData();
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(events, ['sidebar']);
    tasks.get(0)();
    assert.equal(await started, true);
    assert.deepEqual(events, ['sidebar', 'dashboard']);
    assert.equal(ctx.window.__eveCoreDataLoaded, true);
    assert.equal(ctx.window._eveStartupBookmarkPaintActive, true);
    tasks.get(100)();
    assert.deepEqual(events, ['sidebar', 'dashboard', 'suggestions', 'startup']);
    tasks.get(9000)();
    assert.equal(ctx.window._eveStartupBookmarkPaintActive, false);
});

test('eveos-port-registry resolves ports, entries, fallback, and formatted URLs', () => {
    const ctx = vm.createContext({ window: {} });
    loadFile(ctx, 'js/modules/core/eveos-port-registry.js');
    const reg = ctx.window.EveOSPortRegistry;
    assert.equal(reg.get('EVEOS_WEB_PORT'), 8765);
    assert.equal(reg.get('NEXUS_BROWSER_PORT'), 9088);
    assert.equal(reg.get('UNKNOWN_PORT', 4242), 4242);
    assert.equal(reg.get('UNKNOWN_PORT'), 0);
    assert.ok(reg.entries().some((e) => e.name === 'WATCHFUSION_PORT' && e.port === 9087));
    assert.equal(reg.url('EVEOS_WEB_PORT'), 'http://127.0.0.1:8765');
    assert.equal(reg.url('GEMINI_WS_PORT', { protocol: 'ws:', host: 'localhost' }), 'ws://localhost:9085');
    assert.equal(reg.url('UNKNOWN_PORT'), null);
});

test('eveos-resume queues deferred feature opens, dispatches wake/resume events, and throttles signals', () => {
    const dispatched = [];
    const listeners = {};
    const timers = [];
    let loadedDeferred = 0;
    let now = 1000;
    const windowObj = {
        __loadDeferredScriptsNow: () => { loadedDeferred += 1; },
        setTimeout: (fn) => { timers.push(fn); return timers.length; },
        dispatchEvent: (ev) => dispatched.push(ev),
        addEventListener: (type, fn) => { (listeners[`w:${type}`] = listeners[`w:${type}`] || []).push(fn); },
    };
    const doc = {
        visibilityState: 'visible',
        wasDiscarded: false,
        addEventListener: (type, fn) => { (listeners[`d:${type}`] = listeners[`d:${type}`] || []).push(fn); },
    };
    const ctx = vm.createContext({
        window: windowObj,
        document: doc,
        CustomEvent: function CustomEvent(type, init) { this.type = type; this.detail = init?.detail; },
        Date: { now: () => now },
        console: { warn() {} },
    });
    loadFile(ctx, 'js/modules/core/eveos-resume.js');
    const resume = ctx.window.EveOSResume;

    // Opening before registration queues open and fires wake event.
    assert.equal(resume.open('vault', { id: 7 }), false);
    assert.equal(loadedDeferred, 1);
    assert.equal(dispatched[0].type, 'eve:feature-wake');
    assert.equal(dispatched[0].detail.name, 'vault');

    // Registering invokes resume and flushes queued open via timer.
    const seen = [];
    const unreg = resume.register('vault', {
        resume: (d) => seen.push(['resume', d.reason]),
        open: (d) => seen.push(['open', d.id]),
    });
    assert.deepEqual(seen[0], ['resume', 'register']);
    timers.shift()();
    assert.deepEqual(seen[1], ['open', 7]);

    // Direct open now succeeds immediately.
    assert.equal(resume.open('vault', { id: 9 }), true);
    assert.deepEqual(seen[2], ['open', 9]);

    // Signal fires once and throttles within 180ms; hidden suppresses signal.
    resume.signal('online');
    resume.signal('visible');
    assert.equal(seen.filter((s) => s[0] === 'resume').length, 2);
    now += 300;
    doc.visibilityState = 'hidden';
    resume.signal('visible');
    assert.equal(seen.filter((s) => s[0] === 'resume').length, 2);
    doc.visibilityState = 'visible';
    listeners['w:pageshow'][0]({ persisted: true });
    assert.deepEqual(seen.at(-1), ['resume', 'page-cache']);
    unreg();
});

test('storage.runtime.shared handles compression, ownerWire canonical JSON, knowledge batch checks, and mirrors', () => {
    const store = new Map();
    const localStorage = {
        get length() { return store.size; },
        key: (i) => Array.from(store.keys())[i] ?? null,
        getItem: (k) => (store.has(k) ? store.get(k) : null),
        setItem: (k, v) => store.set(k, String(v)),
    };
    const windowObj = {
        StorageManager: {
            KEYS: { wiki: 'wiki', fandom: 'fandom' },
            isManagedKnowledgeKey: (k) => k.endsWith('_wiki') || k.endsWith('_fandom'),
        },
        EveDataStore: {
            parseKnowledgeStorageKey: (k) => {
                const idx = String(k || '').lastIndexOf('_');
                return idx > 0 ? { contextKey: k.slice(0, idx), fieldKey: k.slice(idx + 1) } : null;
            },
        },
    };
    const ctx = vm.createContext({
        window: windowObj,
        localStorage,
        LZString: {
            compressToUTF16: (s) => `CMP(${s.length}):` + s.slice(0, 20),
            decompressFromUTF16: (s) => (s.startsWith('OK:') ? s.slice(3) : null),
        },
        console: { log() {}, warn() {}, error() {} },
    });
    loadFile(ctx, 'js/modules/core/storage.runtime.shared.js');
    const rt = ctx.window.EveStorageRuntime;
    assert.equal(rt.sharedReady, true);

    // Small payload stays plain JSON; large payload compresses with _LZ_ prefix.
    assert.equal(rt.smartCompress({ a: 1 }), '{"a":1}');
    const big = { text: 'x'.repeat(2000) };
    assert.match(rt.smartCompress(big), /^_LZ_/);
    assert.equal(rt.smartDecompress('_LZ_OK:{"a":1}'), '{"a":1}');
    assert.equal(rt.smartDecompress('_LZ_BAD', 'fallback'), 'fallback');
    const orig = { k: [1, 2] };
    const cloned = rt.cloneStoredValue(orig);
    assert.notEqual(cloned, orig);
    assert.deepEqual(JSON.parse(JSON.stringify(cloned)), { k: [1, 2] });

    // ownerWire produces deterministic sorted-key JSON and rejects non-finite numbers.
    assert.equal(rt.ownerWire({ b: 2, a: [true, null, 'hi'] }), '{"a":[true,null,"hi"],"b":2}');
    assert.throws(() => rt.ownerWire({ bad: NaN }), /invalid-value/);

    // Knowledge import batch validation & mirror checks.
    assert.equal(rt.prepareKnowledgeImportBatch([]), null);
    assert.equal(rt.prepareKnowledgeImportBatch([{ key: 'anime_wiki', remove: true, value: 1 }]), null);
    const validBatch = rt.prepareKnowledgeImportBatch([
        { key: 'anime_wiki', value: { ok: 1 }, before: null },
        { key: 'anime_fandom', value: { ok: 2 }, before: null },
    ]);
    assert.equal(validBatch.length, 2);
    // Compared or removing batches must cover one explicit, non-global scope completely.
    const pair = (a, b) => [{ key: a, value: 1, before: null }, { key: b, value: 2, before: null }];
    assert.equal(rt.prepareKnowledgeImportBatch([{ key: 'anime_wiki', value: 1, before: null }]), null, 'partial compared bucket');
    assert.equal(rt.prepareKnowledgeImportBatch(pair('global_wiki', 'global_fandom')), null, 'global scope');
    assert.equal(rt.prepareKnowledgeImportBatch(pair('anime_wiki', 'manga_fandom')), null, 'mixed scopes');
    assert.equal(rt.prepareKnowledgeImportBatch([{ key: 'Bad Scope_wiki', remove: true }]), null, 'unsafe scope name');
    assert.equal(rt.prepareKnowledgeImportBatch([{ key: 'anime_wiki', remove: true }]).length, 1, 'scoped removal is allowed');
    assert.equal(rt.prepareKnowledgeImportBatch([{ key: 'anime_wiki', value: 1 }, { key: 'anime_wiki', value: 2 }]), null, 'duplicate keys');
    assert.equal(rt.matchesScopedKnowledgeMirrors(validBatch), true);
    localStorage.setItem('anime_wiki', JSON.stringify({ ok: 1 }));
    assert.equal(rt.matchesScopedKnowledgeMirrors(validBatch), false);
    assert.equal(rt.matchesKnowledgeImportMirror('anime_wiki', { ok: 1 }), true);
    assert.equal(rt.matchesKnowledgeImportMirror('anime_wiki', { ok: 1 }, true), false);
});

test('workspace-metadata-guard captures valid snapshots, blocks suspicious shrinks, and manages datapack slots', async () => {
    const ls = new Map();
    const idb = new Map();
    const localStorage = {
        getItem: (k) => (ls.has(k) ? ls.get(k) : null),
        setItem: (k, v) => ls.set(k, String(v)),
    };
    const windowObj = {
        location: { protocol: 'http:', host: '127.0.0.1:8765', pathname: '/EveOS.html' },
        __eveCoreDataLoaded: true,
        __eveCoreDataLoading: false,
        __eveCoreStartupHold: false,
        eveState: {
            links: [{ id: '1', workspace: 'main' }, { id: '2', workspace: 'w1' }, { id: '3', workspace: 'w2' }, { id: '4', workspace: 'w3' }],
            config: {
                workspaces: [
                    { id: 'main', name: 'Main', subTabs: [] },
                    { id: 'w1', name: 'One', groupId: 'g1', subTabs: [] },
                    { id: 'w2', name: 'Two', groupId: 'g1', subTabs: [] },
                    { id: 'w3', name: 'Three', subTabs: [] },
                ],
                sidebarGroups: [{ id: 'g1', name: 'Core' }],
                sidebarManualOrder: { root: ['main'], parents: {} },
            },
        },
        crypto: {
            subtle: crypto.webcrypto.subtle,
            randomUUID: () => crypto.randomUUID(),
        },
        EveCoreStorage: { _idbKey: (k) => 'core_' + k },
        EveStorageRuntime: {
            captureOrdinaryWriteIntent: (k) => ({ k, epoch: 1 }),
            isOrdinaryWriteIntentCurrent: () => true,
            withAcknowledgedLocalGuard: async (_db, fn) => fn(),
        },
        IDBStore: {
            isAvailable: () => true,
            setIf: async (key, val, pred, opts) => {
                if (!pred(idb.get(key))) return false;
                idb.set(key, JSON.parse(JSON.stringify(val)));
                if (opts?.companion) idb.set(opts.companion.key, JSON.parse(JSON.stringify(opts.companion.value)));
                return true;
            },
            readPair: async (k1, k2) => ({ [k1]: { value: idb.get(k1) }, [k2]: { value: idb.get(k2) } }),
        },
    };
    const ctx = vm.createContext({
        window: windowObj,
        localStorage,
        navigator: { locks: { request: async (_n, _o, fn) => fn({ name: _n }) } },
        TextEncoder,
        Uint8Array,
        console: { warn() {} },
        Date,
    });
    loadFile(ctx, 'js/modules/core/workspace-metadata-guard.js');
    const guard = ctx.window.EveWorkspaceMetadataGuard;

    assert.equal(await guard.capture(windowObj.eveState.config, 'save-1'), true);
    assert.equal(guard.status().workspaceNodes, 4);
    assert.equal(guard.currentSnapshot().workspaceCount, 4);
    assert.equal((await guard.inspectSettlement()).status, 'current');

    const savedLinks = windowObj.eveState.links;
    const savedSnapshot = guard.currentSnapshot();
    const savedBytes = JSON.stringify([[...ls], [...idb]]);
    for (const unavailable of [undefined, new Set(savedLinks)]) {
        windowObj.eveState.links = unavailable;
        assert.equal(await guard.capture(windowObj.eveState.config, 'incomplete-bookmarks'), false);
        assert.match(guard.status().lastBlocked, /Invalid or incomplete/);
        assert.deepEqual(guard.currentSnapshot(), savedSnapshot);
        assert.equal(JSON.stringify([[...ls], [...idb]]), savedBytes);
    }
    windowObj.eveState.links = savedLinks;

    // A bookmark pointing at a workspace the config does not define is incomplete coverage, never captured.
    windowObj.eveState.links.push({ id: '5', workspace: 'ghost' });
    assert.equal(await guard.capture(windowObj.eveState.config, 'orphan-link'), false);
    assert.match(guard.status().lastBlocked, /Invalid or incomplete/);
    windowObj.eveState.links.pop();
    // A group reference with no defined group is rejected the same way.
    const badGroup = { ...windowObj.eveState.config, workspaces: [...windowObj.eveState.config.workspaces, { id: 'w4', name: 'Four', groupId: 'missing', subTabs: [] }] };
    assert.equal(await guard.capture(badGroup, 'orphan-group'), false);
    assert.equal(guard.currentSnapshot().workspaceCount, 4);

    // Suspicious shrink (dropping 3 of 4 workspaces and groups) must be blocked.
    windowObj.eveState.links = [{ id: '1', workspace: 'main' }];
    const shrunk = { workspaces: [{ id: 'main', name: 'Main', subTabs: [] }], sidebarGroups: [] };
    assert.equal(await guard.capture(shrunk, 'bad-reset'), false);
    assert.match(guard.status().lastBlocked, /Suspicious shrink/);

    // Adopting a new datapack slot works and switching back via selectSlot succeeds.
    windowObj.eveState.config = shrunk;
    const adopted = await guard.adoptCurrent('Minimal Pack');
    assert.equal(adopted.label, 'Minimal Pack');
    assert.equal(guard.slots().length, 2);
    const switched = await guard.selectSlot('default');
    assert.equal(switched.slotId, 'default');
});

test('modal-bulk.runtime.shared parses URL/name blobs, runs batches, and updates mode UI', async () => {
    const toasts = [];
    const mkEl = (extra = {}) => Object.assign({
        checked: false, value: '', textContent: '', innerHTML: '', placeholder: '',
        style: {}, files: [], selectionStart: 0, selectionEnd: 0,
        focus() {}, appendChild() {},
    }, extra);
    const els = {
        bulkModeName: mkEl({ checked: false }),
        bulkModeCard: mkEl({ checked: false }),
        bulkModeFolder: mkEl({ checked: false }),
        bulkModeFile: mkEl({ checked: false }),
        bulkSmartExtractCardPerFile: mkEl({ checked: false }),
        bulkText: mkEl({ value: 'https://a.test/1, https://b.test/2.' }),
        bulkModeHint: mkEl(),
        bulkAutoLineBreakBtn: mkEl(),
        bulkTextToolsHint: mkEl(),
        bulkCategoryWrapper: mkEl(),
    };
    const ctx = vm.createContext({
        window: { EveBulkImport: {} },
        document: { getElementById: (id) => els[id] || null, createElement: () => mkEl() },
        showToast: (msg, level) => toasts.push({ msg, level }),
    });
    loadFile(ctx, 'js/modules/modals/modal-bulk.runtime.shared.js');
    const api = ctx.window.EveBulkImport._api;

    assert.equal(api.getBulkMode(), 'url');
    assert.equal(api.getSmartExtractImportMode(), 'single-card');
    api.updateBulkModeUi();
    assert.match(els.bulkModeHint.textContent, /URL mode/);

    assert.equal(api.splitBulkUrlsToLines('https://a.test/1, https://b.test/2.').rewritten, 'https://a.test/1\nhttps://b.test/2');
    assert.equal(api.maybeNormalizeBulkUrlBlob('https://a.test/1; https://b.test/2'), 'https://a.test/1\nhttps://b.test/2');
    assert.equal(api.maybeNormalizeBulkUrlBlob('Notes https://a.test/1 https://b.test/2'), 'Notes https://a.test/1 https://b.test/2');
    assert.equal(api.splitBulkNamesToLines('Alpha • Beta; Gamma').rewritten, 'Alpha\nBeta\nGamma');
    assert.equal(api.splitBulkNamesToLines('One, Two, Three').count, 3);

    api.autoFormatBulkText();
    assert.equal(els.bulkText.value, 'https://a.test/1\nhttps://b.test/2');
    assert.equal(toasts[0].level, 'success');

    els.bulkModeName.checked = true;
    els.bulkText.value = '1. First 2. Second';
    api.updateBulkModeUi();
    api.autoFormatBulkText();
    assert.equal(els.bulkText.value, '1. First\n2. Second');

    const out = [];
    await api.runBatched([1, 2, 3, 4, 5], async (v) => out.push(v * 2), 2);
    assert.deepEqual(out, [2, 4, 6, 8, 10]);
});
