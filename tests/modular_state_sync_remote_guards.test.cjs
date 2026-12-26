'use strict';
// Remote-apply guards in modular-state-sync.engine.sync.js: a smaller or empty
// remote never silently replaces a larger local library, and the explicit
// restore paths (allowDestructiveRemoteApply / allowEmptyRemoteApply) still apply.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const ENGINE_SYNC = path.join(ROOT, 'js/modules/features/modular-state-sync/modular-state-sync.engine.sync.js');

const links = (n) => Array.from({ length: n }, (_, i) => ({ title: `t${i}`, url: `https://e.test/${i}`, category: 'C' }));
const welcome = { title: 'Welcome', url: '#', category: 'Start' };

function loadEngine({ localLinks = [], localMusic = 0, remoteState, store = {} }) {
    const applied = [];
    const state = {};
    const ns = {
        sharedReady: true,
        constants: {},
        state,
        isHttpContext: () => true,
        isEnabled: () => true,
        inspectTransactionRecovery: async () => ({ ok: true, pending: null }),
        hasTransactionJournalFence: () => false,
        getStore: () => ({ applyState: (s) => { applied.push(s); return true; }, ...store }),
        requestJson: async () => ({ ok: true, payload: { ok: true, status: { signature: 'sig-remote' }, state: remoteState } }),
        captureStatePayload: () => ({ hash: 'local-hash' }),
        hashState: () => 'remote-hash',
        invalidateLocalStateHash() {},
        refreshUiAfterRemoteApply() {}
    };
    const sandbox = {
        console: { log() {}, warn() {}, error() {} },
        setTimeout, Date, Math, Promise, Array, Object, String, Number, JSON,
        links: localLinks,
        EveAudioflixState: { ensure: () => ({ music: Array.from({ length: localMusic }, (_, i) => ({ id: i })) }) },
        EveDataStore: { _modularSync: ns }
    };
    sandbox.window = sandbox;
    vm.createContext(sandbox);
    vm.runInContext(fs.readFileSync(ENGINE_SYNC, 'utf8'), sandbox, { filename: ENGINE_SYNC });
    return { ns, state, applied };
}

test('a much smaller remote is held, not applied over a larger local library', async () => {
    const remote = { links: links(10) };
    const { ns, state, applied } = loadEngine({ localLinks: links(40), remoteState: remote });
    assert.strictEqual(await ns.pullRemoteState(true), false);
    assert.strictEqual(applied.length, 0);
    assert.strictEqual(state.rejectedRemoteReason, 'destructive-shrink');
    assert.strictEqual(state.rejectedRemoteSignature, 'sig-remote');
});

test('an explicit destructive restore applies the smaller remote', async () => {
    const remote = { links: links(10) };
    const { ns, state, applied } = loadEngine({ localLinks: links(40), remoteState: remote });
    assert.strictEqual(await ns.pullRemoteState(true, '', { allowDestructiveRemoteApply: true }), true);
    assert.deepStrictEqual(applied, [remote]);
    assert.strictEqual(state.rejectedRemoteReason, undefined);
    assert.strictEqual(state.remoteSignature, 'sig-remote');
    assert.strictEqual(state.lastSyncedLocalHash, 'local-hash');
});

test('an empty remote (welcome link only) is held unless the caller allows it', async () => {
    const remote = { bookmarks: { links: [welcome] } };
    const held = loadEngine({ localLinks: links(3), remoteState: remote });
    assert.strictEqual(await held.ns.pullRemoteState(true), false);
    assert.strictEqual(held.state.rejectedRemoteReason, 'empty-remote');
    assert.strictEqual(held.applied.length, 0);

    for (const option of ['allowEmptyRemoteApply', 'allowDestructiveRemoteApply']) {
        const allowed = loadEngine({ localLinks: links(3), remoteState: remote });
        assert.strictEqual(await allowed.ns.pullRemoteState(true, '', { [option]: true }), true, option);
        assert.deepStrictEqual(allowed.applied, [remote], option);
    }
});

test('shrink thresholds: small libraries and modest shrinks still sync', async () => {
    const small = loadEngine({ localLinks: links(24), remoteState: { links: links(2) } });
    assert.strictEqual(await small.ns.pullRemoteState(true), true, 'under 25 local links is never held');
    const modest = loadEngine({ localLinks: links(40), remoteState: { links: links(31) } });
    assert.strictEqual(await modest.ns.pullRemoteState(true), true, 'fewer than 10 missing is not destructive');
    const half = loadEngine({ localLinks: links(40), remoteState: { links: links(20) } });
    assert.strictEqual(await half.ns.pullRemoteState(true), true, 'exactly half is not below the 0.5 ratio');
});

test('a shrinking remote Audioflix library is held; the explicit restore applies it', async () => {
    const remote = { links: links(40), audioflix: { music: Array.from({ length: 5 }, (_, i) => ({ id: i })) } };
    const held = loadEngine({ localLinks: links(40), localMusic: 30, remoteState: remote });
    assert.strictEqual(await held.ns.pullRemoteState(true), false);
    assert.strictEqual(held.state.rejectedRemoteReason, 'destructive-audioflix-shrink');
    const allowed = loadEngine({ localLinks: links(40), localMusic: 30, remoteState: remote });
    assert.strictEqual(await allowed.ns.pullRemoteState(true, '', { allowDestructiveRemoteApply: true }), true);
    assert.deepStrictEqual(allowed.applied, [remote]);
    const smallLibrary = loadEngine({ localLinks: links(40), localMusic: 24, remoteState: remote });
    assert.strictEqual(await smallLibrary.ns.pullRemoteState(true), true, 'under 25 local tracks is never held');
});
