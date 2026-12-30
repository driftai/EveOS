'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const sourcePath = path.join(__dirname, '../../js/modules/features/modular-state-sync/modular-state-sync.engine.runtime.js');
const source = fs.readFileSync(sourcePath, 'utf8');

test('automatic sync starts once after an accepted Core retry', async () => {
    const listeners = new Map();
    const calls = [];
    const state = {};
    const ns = {
        sharedReady: true, engineSyncReady: true, state, constants: {},
        ensureConfigDefaults() {}, isHttpContext: () => true, isEnabled: () => true,
        bootstrap: async () => { calls.push('bootstrap'); },
        syncCycle: async () => { calls.push('sync'); },
        getIntervalMs: () => 1000
    };
    const window = {
        EveDataStore: { _modularSync: ns },
        __eveCoreDataLoaded: false,
        __eveWaitForCoreData: async () => false,
        addEventListener(name, callback) {
            assert.equal(listeners.has(name), false, 'duplicate listener: ' + name);
            listeners.set(name, callback);
        },
        removeEventListener(name, callback) {
            if (listeners.get(name) === callback) listeners.delete(name);
        }
    };
    vm.runInNewContext(source, {
        window, Date, console: { log() {}, warn() {} },
        setInterval() { calls.push('poll'); return 1; }, clearInterval() {},
        setTimeout() { throw new Error('unexpected startup timer'); }, clearTimeout() {}
    }, {filename:sourcePath});
    await ns.init();
    assert.deepEqual(calls, [], 'refusal must not start bootstrap, sync or polling');
    const name = 'eve:core-data-loaded';
    await listeners.get(name)({ detail: { ok: false } });
    assert.deepEqual(calls, [], 'another refusal keeps the listener pending');
    window.__eveCoreDataLoaded = true;
    await listeners.get(name)({ detail: { ok: true } });
    assert.deepEqual(calls, ['bootstrap', 'sync', 'poll']);
    assert.equal(listeners.has(name), false);
    assert.equal(listeners.has('eve:state-mutated'), true);
    await ns.init();
    assert.deepEqual(calls, ['bootstrap', 'sync', 'poll']);
});
