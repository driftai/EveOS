'use strict';
// Behavioural contracts for core and Modular State Sync lines the DEX
// usefulness sample showed no existing check would notice if removed.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const MS = 'js/modules/features/modular-state-sync/';
const plain = value => JSON.parse(JSON.stringify(value));

function loadFile(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

function context(extra = {}) {
    const ctx = vm.createContext({
        console: { warn() {}, log() {}, info() {}, error() {} },
        setTimeout, clearTimeout, addEventListener() {}, removeEventListener() {}, ...extra
    });
    ctx.window = ctx;
    return ctx;
}

test('core storage forces a save when the state cannot be signed', () => {
    const warnings = [];
    const ctx = context({ console: { warn: message => warnings.push(message) } });
    loadFile(ctx, 'js/modules/core/storage.delta.js');
    assert.equal(ctx.buildStateSignature({ a: 1 }), '{"a":1}');
    const loop = {};
    loop.self = loop;
    const first = ctx.buildStateSignature(loop);
    assert.match(first, /^unstable:\d+:/);
    assert.notEqual(ctx.buildStateSignature(loop), first);
    assert.equal(warnings.length, 2);
    assert.match(warnings[0], /forcing save/);
});

test('the performance monitor records when each operation last ran', () => {
    const ctx = context({ performance: { now: () => 0 } });
    loadFile(ctx, 'js/modules/core/performance-monitor.js');
    const monitor = ctx.EvePerformanceMonitor;
    monitor.recordOperation('save', 12);
    monitor.recordOperation('save', 30);
    const bucket = monitor.getStats().operationsByName.save;
    assert.deepEqual([bucket.count, bucket.totalMs, bucket.maxMs, bucket.lastMs], [2, 42, 30, 30]);
    assert.ok(bucket.lastAt > 0);
});

test('renaming a category moves its prefixed config entries and reports the change', () => {
    const ctx = context();
    loadFile(ctx, 'js/modules/core/categories.shared.js');
    const cfg = { folderStates: { 'main::Books': 1, 'main::Books::f1': 2, 'main::Other': 3 } };
    assert.equal(ctx.moveScopedPrefixObjectConfig(cfg, 'folderStates', 'main::Books', 'main::Novels'), true);
    assert.deepEqual(plain(cfg.folderStates), { 'main::Novels': 1, 'main::Novels::f1': 2, 'main::Other': 3 });
    assert.equal(ctx.moveScopedPrefixObjectConfig(cfg, 'folderStates', 'main::Gone', 'main::New'), false);
});

function localContext() {
    const ctx = context({ EveDataStore: { _modularSync: { localContextShared: {
        text: (value, fallback = '') => (value == null || String(value).trim() === '' ? fallback : String(value).trim()),
        compactText: value => String(value || ''), asArray: value => (Array.isArray(value) ? value : []),
        clone: (value, fallback) => (value === undefined ? fallback : JSON.parse(JSON.stringify(value)))
    } } } });
    return ctx;
}

test('workspace lookup finds nested tabs and returns null when missing', () => {
    const ctx = localContext();
    loadFile(ctx, MS + 'modular-state-sync.api.context.local.scope.js');
    const { findWorkspace } = ctx.EveDataStore._modularSync.localContextScope;
    const tree = [{ id: 'main', subTabs: [{ id: 'Child' }] }];
    assert.equal(findWorkspace('child', tree).id, 'Child');
    assert.strictEqual(findWorkspace('missing', tree), null);
});

test('local Nexus context refuses to load without its shared helpers', () => {
    const ctx = context({ EveDataStore: { _modularSync: {} } });
    assert.throws(() => loadFile(ctx, MS + 'modular-state-sync.api.context.local.nexus.js'), /Local Nexus context dependencies missing/);
});

test('reviewed selection owner actions are published for the sync engine', () => {
    const ctx = context({ EveDataStore: { _modularSync: {} } });
    loadFile(ctx, MS + 'modular-state-sync.selection-owners.js');
    assert.equal(typeof ctx.EveDataStore._modularSync.createReviewedSelectionOwnerActions, 'function');
});

test('the sync engine initializes only once', async () => {
    let defaults = 0;
    const ns = {
        sharedReady: true, engineSyncReady: true, constants: {}, state: {},
        ensureConfigDefaults: () => { defaults += 1; }, isHttpContext: () => false
    };
    const ctx = context({ EveDataStore: { _modularSync: ns } });
    loadFile(ctx, MS + 'modular-state-sync.engine.runtime.js');
    await ns.init();
    await ns.init();
    assert.equal(defaults, 1);
    assert.equal(ns.state.initialized, true);
});
