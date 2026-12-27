'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const MSS = 'js/modules/features/modular-state-sync';

function loadLocalScope() {
    const sandbox = {
        window: {},
        console: { log() {}, warn() {}, error() {} },
        EveSidebarGroups: { getGroupRoots: (gid) => (gid === 'g1' ? [{ id: 'w1' }] : []) },
        Set, Map, Array, Object, String, Number, JSON
    };
    sandbox.window = sandbox;
    vm.createContext(sandbox);
    for (const f of [`${MSS}/modular-state-sync.api.context.local.shared.js`, `${MSS}/modular-state-sync.api.context.local.scope.js`]) {
        const full = path.join(ROOT, f);
        vm.runInContext(fs.readFileSync(full, 'utf8'), sandbox, { filename: full });
    }
    return sandbox.EveDataStore._modularSync.localContextScope;
}

function loadApiContext(opts = {}) {
    const sentWs = [];
    const brainCalls = [];
    const streamEvents = [];
    const displayMessages = [];
    let clipboardText = '';
    let syncCalls = 0;
    const queries = [];

    const sandbox = {
        window: {},
        WebSocket: { OPEN: 1 },
        URLSearchParams,
        navigator: opts.clipboard ? { clipboard: { async writeText(t) { clipboardText = t; } } } : {},
        displayMessage: (m) => displayMessages.push(m),
        setTimeout: (fn) => fn(),
        Date, Math, Promise, Array, Object, String, Number, JSON,
        console: { log() {}, warn() {}, error() {} }
    };
    sandbox.window = sandbox;
    if (opts.wsOpen) sandbox.webSocket = { readyState: 1, send: (raw) => sentWs.push(JSON.parse(raw)) };
    if (opts.waitForConnection) sandbox.waitForConnection = (cb) => cb();

    const ns = {
        sharedReady: true,
        engineReady: true,
        isHttpContext: () => opts.http !== false,
        getStore: () => ({}),
        hashState: () => 'h1',
        withOperationMonitor: (_, fn) => fn(),
        requestJson: async (q) => {
            queries.push(q);
            return opts.requestJson ? opts.requestJson(q) : { ok: true, payload: { ok: true, mode: 'summary', contextText: 'REMOTE_CTX', payload: {} } };
        },
        buildLocalGeminiContext: (mode, limit, options) => (
            opts.buildLocal ? opts.buildLocal(mode, limit, options) : { ok: true, mode, contextText: `LOCAL_${mode}`, payload: {} }
        ),
        recordDataStreamEvent: (ev) => streamEvents.push(ev),
        contextSyncApi: {
            syncNow: async () => { syncCalls += 1; return opts.syncResult || { ok: true }; },
            pullNow: async () => ({ ok: true }),
            normalizeBookmarkFilenames: (v) => v
        },
        contextScopeApi: {
            normalizeContextMode: (m) => (['full', 'deep', 'summary', 'brief'].includes(m) ? m : 'summary'),
            modeLimit: (_m, l) => Number(l) || 25,
            normalizeContextScope: (s) => s || 'workspace',
            getCurrentGeminiContextScope: () => opts.scope || { scope: 'card', workspaceId: 'w1', workspaceIds: ['w1'], categoryName: 'Read', label: 'Card Read' },
            describeWorkspaceTabPath: () => 'W1',
            getVisibleContextWorkspaceIds: () => ['w1'],
            isWorkspaceContextEligible: () => true
        },
        contextTransportApi: {
            LIVE_CONTEXT_CHUNK_CHARS: 100,
            LIVE_CONTEXT_CHUNK_DELAY_MS: 0,
            liveContextBudgetChars: () => opts.liveBudget || 15000,
            textBrainContextBudgetChars: () => opts.brainBudget || 15000,
            textBrainContextSlot: () => (opts.brainSlot ? { setEveContext: (m, mf) => { brainCalls.push({ m, mf }); return { chars: m.length }; } } : null),
            isTextBrainModeRequested: () => !!opts.brainRequested,
            waitForTextBrainContextSlot: async () => (opts.brainAfterWait ? { setEveContext: (m, mf) => { brainCalls.push({ m, mf }); return { chars: m.length }; } } : null),
            getRecentNexusTraces: (lim) => [{ lim }],
            buildNexusTraceContextBlock: (tr) => (tr.length ? `\n[TRACES:${tr[0].lim}]` : ''),
            prepareLiveContextMessage: (raw) => ({ message: raw, parts: opts.twoChunks ? [raw.slice(0, 5), raw.slice(5)] : [raw], truncated: false }),
            buildContextManifest: (_c, txt) => ({ scope: 'Read', scopeMode: 'card', chars: txt.length })
        }
    };
    sandbox.EveDataStore = { _modularSync: ns };
    vm.createContext(sandbox);
    const ctxPath = path.join(ROOT, `${MSS}/modular-state-sync.api.context.js`);
    vm.runInContext(fs.readFileSync(ctxPath, 'utf8'), sandbox, { filename: ctxPath });
    return { ns, sandbox, sentWs, brainCalls, streamEvents, displayMessages, queries, getClipboard: () => clipboardText, getSyncCalls: () => syncCalls };
}

test('localContextScope resolves nested workspace paths, group scopes, library indexes, and filtered state', () => {
    const scopeApi = loadLocalScope();
    const state = {
        metadata: { v: 1 },
        bookmarks: {
            config: {
                activeWorkspace: 'w1',
                groupOverviewId: 'g1',
                workspaces: [
                    { id: 'w0', name: 'EmptyRoot', subTabs: [] },
                    { id: 'w1', name: 'Parent', groupId: 'g1', subTabs: [{ id: 'w1c', name: 'Child', subTabs: [{ id: 'w1g', name: 'Grand' }] }] },
                    { id: 'w2', name: 'Other', groupId: 'g2', subTabs: [] }
                ]
            },
            links: [
                { id: 'l1', workspace: 'w1', category: 'Read' },
                { id: 'l2', workspace: 'w1c', category: 'Notes' },
                { id: 'l3', workspace: 'w2', category: 'Read' }
            ],
            folders: { 'w1::Read': { nodes: [] }, 'w2::Read': { nodes: [] } },
            pins: [{ targetId: 'l1' }]
        },
        library: {
            categories: { 'w1::Read': { entries: [{ id: 'e1', title: 'E1' }] }, 'w2::Read': { entries: [{ id: 'e2', title: 'E2' }] } },
            connections: [{ linkId: 'l1', entryId: 'e1', workspace: 'w1' }, { linkId: 'l3', entryId: 'e2', workspace: 'w2' }]
        },
        knowledge: { ok: true }
    };

    assert.equal(scopeApi.scopedKey('w1', 'Read'), 'w1::Read');
    assert.deepEqual(scopeApi.splitScopedKey('w1::Read'), { workspace: 'w1', category: 'Read' });
    assert.deepEqual(scopeApi.splitScopedKey('Bare'), { workspace: 'main', category: 'Bare' });
    assert.equal(scopeApi.findWorkspace('W1G', state.bookmarks.config.workspaces).name, 'Grand');
    assert.equal(scopeApi.getWorkspaceGroupId('w1', state.bookmarks.config.workspaces), 'g1');

    // Sibling after an empty root must still resolve its full nested path (no empty-array short-circuit).
    assert.deepEqual(scopeApi.workspacePath('w1g', state.bookmarks.config.workspaces).map((p) => p.id), ['w1', 'w1c', 'w1g']);
    assert.deepEqual(Array.from(scopeApi.collectAllWorkspaceIds(state.bookmarks.config.workspaces)).sort(), ['w0', 'w1', 'w1c', 'w1g', 'w2']);

    assert.equal(scopeApi.normalizeScope('datapack'), 'all');
    assert.equal(scopeApi.normalizeScope('category'), 'card');
    assert.equal(scopeApi.normalizeScope('group'), 'group');
    assert.equal(scopeApi.normalizeScope('other'), 'workspace');

    const grpScope = scopeApi.normalizeScopeOptions(state, { scope: 'group', workspaceId: 'w1' });
    assert.deepEqual(grpScope.workspaceIds.sort(), ['w1', 'w1c', 'w1g']);
    const tabOnly = scopeApi.normalizeScopeOptions(state, { scope: 'workspace', workspaceId: 'w1', source: 'manual-tab-current' });
    assert.deepEqual(tabOnly.workspaceIds, ['w1']);
    const meta = scopeApi.collectWorkspaceMeta(state.bookmarks.config, tabOnly);
    assert.deepEqual(meta.subTabsListedOnly.map((t) => t.id).sort(), ['w1c', 'w1g']);

    const cardScope = scopeApi.normalizeScopeOptions(state, { scope: 'card', workspaceId: 'w1', categoryName: 'Read' });
    assert.equal(scopeApi.categoryMatches('w1::Read', cardScope), true);
    assert.equal(scopeApi.categoryMatches('w1::Notes', cardScope), false);
    const filtered = scopeApi.filterStateForScope(state, cardScope);
    assert.deepEqual(filtered.bookmarks.links.map((l) => l.id), ['l1']);
    assert.deepEqual(Object.keys(filtered.library.categories), ['w1::Read']);
    assert.equal(filtered.library.connections.length, 1);

    const idx = scopeApi.buildLibraryIndexes(state.library.categories, state.library.connections);
    assert.equal(idx.linkToEntry.l1.title, 'E1');
});

test('api.context handles HTTP fetch, local fallback on failed sync, tier auto-degrade, Mode 2 brain, WS chunks, and clipboard', async () => {
    // 1. Failed sync forces local fallback + auto-degrades full -> brief when exceeding budget + sends 2 WS chunks.
    const ctx1 = loadApiContext({
        wsOpen: true, twoChunks: true, liveBudget: 12100, syncResult: { ok: false, error: 'disk busy' },
        buildLocal: (mode) => ({ ok: true, mode, contextText: mode === 'brief' ? 'TINY_OK' : 'X'.repeat(200), payload: {} })
    });
    const res1 = await ctx1.ns.sendContextToGemini('full', 20);
    assert.equal(res1.ok, true);
    assert.equal(res1.route, 'websocket');
    assert.equal(res1.mode, 'brief');
    assert.equal(res1.localFallback, true);
    assert.equal(res1.manifest.autoDegradedFrom, 'full');
    assert.equal(ctx1.queries.length, 0);
    assert.equal(ctx1.sentWs.length, 2);
    assert.match(ctx1.sentWs[0].realtime_input.media_chunks[0].data, /\[EveOS context chunk 1\/2\]/);
    assert.equal(ctx1.streamEvents.length, 1);
    assert.equal(await ctx1.sandbox.GeminiLiveLinkAgentic.replayLastContext(), true);

    // 2. Mode 2 Text Brain handoff & loading-wait refusal.
    const ctxWaitFail = loadApiContext({ brainRequested: true, brainSlot: false, brainAfterWait: false });
    const waitFail = await ctxWaitFail.ns.sendContextToGemini('summary', 10);
    assert.equal(waitFail.ok, false);
    assert.equal(waitFail.route, 'text-brain');

    const ctxBrain = loadApiContext({ brainSlot: true });
    const brainRes = await ctxBrain.ns.sendContextToGemini('summary', 10);
    assert.equal(brainRes.ok, true);
    assert.equal(brainRes.route, 'text-brain');
    assert.equal(ctxBrain.brainCalls.length, 1);
    assert.match(ctxBrain.queries[0], /categoryName=Read/);

    // 3. Queued WebSocket + clipboard fallback + unavailable failure.
    const ctxQueue = loadApiContext({ waitForConnection: true });
    assert.equal((await ctxQueue.ns.sendContextToGemini('summary', 10)).route, 'queued-websocket');

    const ctxClip = loadApiContext({ clipboard: true, http: false });
    const clipRes = await ctxClip.ns.sendContextToGemini('summary', 10);
    assert.equal(clipRes.copied, true);
    assert.equal(clipRes.route, 'clipboard');
    assert.match(ctxClip.getClipboard(), /LOCAL_summary/);

    const ctxFail = loadApiContext({ http: false, buildLocal: () => ({ ok: false, error: 'no local' }) });
    assert.equal((await ctxFail.ns.fetchGeminiContext('summary', 10)).ok, false);
});

test('contextScopeApi normalizes modes/scopes, filters inactive/hidden tabs, describes paths, and resolves active surfaces', () => {
    const cfg = {
        activeWorkspace: 'w1',
        viewMode: 'grid',
        sidebarGroups: [{ id: 'gVis', name: 'Visible', hidden: false }, { id: 'gHid', name: 'Hidden', hidden: true }],
        workspaces: [
            {
                id: 'w1', name: 'Root', groupId: 'gVis',
                subTabs: [
                    { id: 'w1a', name: 'SubA', subTabs: [{ id: 'w1a1', name: 'Deep', linkedTo: 'w2' }] },
                    { id: 'w1h', name: 'HiddenSub', inactive: true }
                ]
            },
            { id: 'w2', name: 'Target', groupId: 'gVis', subTabs: [] },
            { id: 'wHid', name: 'Secret', groupId: 'gHid', subTabs: [] }
        ]
    };
    const findNode = (nodes, id) => {
        for (const n of nodes || []) {
            if (n.id === id) return n;
            const nested = findNode(n.subTabs, id);
            if (nested) return nested;
        }
        return null;
    };
    const findParent = (nodes, id, parent = null) => {
        for (const n of nodes || []) {
            if (n.id === id) return parent;
            const nested = findParent(n.subTabs, id, n);
            if (nested) return nested;
        }
        return null;
    };
    const sandbox = {
        window: {},
        eveState: { config: cfg },
        EveWorkspaceHelpers: { findById: findNode, findParent },
        EveSidebarGroups: {
            getGroupRoots: (gid, c) => (c.workspaces || []).filter((w) => w.groupId === gid),
            findGroupById: (gid, c) => (c.sidebarGroups || []).find((g) => g.id === gid) || null
        },
        Set, Array, Object, String, Number, Math
    };
    sandbox.window = sandbox;
    vm.createContext(sandbox);
    const scopePath = path.join(ROOT, `${MSS}/modular-state-sync.api.context.scope.js`);
    vm.runInContext(fs.readFileSync(scopePath, 'utf8'), sandbox, { filename: scopePath });
    const api = sandbox.EveDataStore._modularSync.contextScopeApi;

    assert.equal(api.normalizeContextMode('json'), 'full');
    assert.equal(api.normalizeContextMode('complete'), 'full');
    assert.equal(api.normalizeContextMode('brief'), 'brief');
    assert.equal(api.normalizeContextMode('bogus'), 'summary');
    assert.equal(api.modeLimit('brief'), 10);
    assert.equal(api.modeLimit('full', 500), 200);
    assert.equal(api.modeLimit('brief', 1), 5);
    assert.equal(api.normalizeContextScope('datapack'), 'all');
    assert.equal(api.normalizeContextScope('category'), 'card');
    assert.equal(api.normalizeContextScope('group'), 'group');
    assert.equal(api.normalizeContextScope('other'), 'workspace');

    assert.deepEqual(api.getVisibleContextWorkspaceIds(), ['w1', 'w1a', 'w1a1', 'w2']);
    assert.equal(api.isWorkspaceContextEligible(cfg.workspaces[2], cfg), false);
    assert.match(api.describeWorkspaceTabPath('w1'), /root tab "Root".*inside group "Visible"/);
    assert.match(api.describeWorkspaceTabPath('w1a1'), /shortcut sub\^2 tab \(pointing to tab "Target"\) "Deep"/);
    assert.equal(api.describeWorkspaceTabPath('missing'), 'tab "missing"');

    // Search monitor workspace scope
    const sm = api.getCurrentGeminiContextScope();
    assert.equal(sm.source, 'search-monitor');
    assert.deepEqual(sm.workspaceIds, ['w1', 'w1a', 'w1a1']);

    // Unidex entries / cards / global scopes
    cfg.viewMode = 'unidex';
    cfg.unidexStage = 'entries';
    cfg.unidexSelectedWorkspaceId = 'w1';
    cfg.unidexSelectedCategory = 'Read';
    assert.equal(api.getCurrentGeminiContextScope().source, 'unidex-card');
    cfg.unidexStage = 'cards';
    assert.equal(api.getCurrentGeminiContextScope().source, 'unidex-workspace');
    cfg.unidexStage = 'tabs';
    assert.deepEqual(api.getCurrentGeminiContextScope().workspaceIds, ['w1', 'w1a', 'w1a1', 'w2']);

    // Group overview takes precedence
    cfg.groupOverviewId = 'gVis';
    const grp = api.getCurrentGeminiContextScope();
    assert.equal(grp.source, 'group-overview');
    assert.match(grp.label, /Group tab "Visible"/);
});

test('context keeps both ends of an unparseable reference and strips tracking from URLs', () => {
    const sandbox = vm.createContext({ window: {}, URL });
    const file = path.join(ROOT, MSS, 'modular-state-sync.api.context.local.shared.js');
    vm.runInContext(fs.readFileSync(file, 'utf8'), sandbox, { filename: file });
    const { compactUrl } = sandbox.window.EveDataStore._modularSync.localContextShared;
    assert.strictEqual(compactUrl('docs/' + 'x'.repeat(60) + '/end.txt', 24), 'docs/xxxxxxxx.../end.txt');
    assert.strictEqual(compactUrl('https://example.org/a?utm_source=test&id=5'), 'https://example.org/a?id=5');
    assert.strictEqual(compactUrl('data:text/plain,unused'), '');
});

test('text brain budget honors its own setting, clamps extremes and tolerates blocked storage', () => {
    const ns = { contextScopeApi: {} };
    const sandbox = vm.createContext({ window: { EveDataStore: { _modularSync: ns } } });
    const file = path.join(ROOT, MSS, 'modular-state-sync.api.context.transport.js');
    vm.runInContext(fs.readFileSync(file, 'utf8'), sandbox, { filename: file });
    for (const [value, expected] of [['72400', 72400], ['10', 20000], ['900000', 600000]]) {
        sandbox.window.localStorage = { getItem: key => key === 'geminiTextBrainContextCharBudget' ? value : null };
        assert.strictEqual(ns.contextTransportApi.textBrainContextBudgetChars(), expected);
    }
    sandbox.window.localStorage = { getItem() { throw new Error('blocked'); } };
    assert.strictEqual(ns.contextTransportApi.textBrainContextBudgetChars(), 200000);
});
