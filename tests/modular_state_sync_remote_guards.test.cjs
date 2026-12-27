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

function syncModules(names, { ns = {}, ...window } = {}) {
    window.EveDataStore = { _modularSync: ns };
    const ctx = vm.createContext({ window, console });
    for (const name of names) {
        const filename = path.join(path.dirname(ENGINE_SYNC), 'modular-state-sync.' + name + '.js');
        vm.runInContext(fs.readFileSync(filename, 'utf8'), ctx, { filename });
    }
    return { ns, window };
}

test('a clear journal still blocks sync while selection data is held or unreadable', async () => {
    let held = '', available = true;
    const IDBStore = {
        isAvailable: () => available, get: async () => undefined, setIf: assert.fail,
        hasKey: async key => key === held
    };
    const { ns } = syncModules(['api.context.sync'], { IDBStore });
    assert.strictEqual(await ns.transactionJournalReady(), true);
    for (const slot of ['terminal', 'admission', 'prepare', 'core', 'knowledge', 'audio']) {
        held = 'eve.modular.selection.' + slot + '.v1';
        assert.strictEqual(await ns.transactionJournalReady(), false, slot);
    }
    held = '';
    available = false;
    assert.strictEqual(await ns.transactionJournalReady(), false);
    available = true;
    IDBStore.hasKey = async () => undefined;
    assert.strictEqual(await ns.transactionJournalReady(), false);
});

test('reviewed selection lease rejects overlap and expires as soon as ownership ends', async () => {
    const { ns } = syncModules(['shared'], {
        EveModularCaptureCache: { create: () => ({}) },
        navigator: { locks: { request: async (name, options, take) => take({ name }) } }
    });
    const lease = ns.createReviewedSelectionLease(() => 'held');
    let old;
    const result = await lease.run({ id: 'r', generation: 3 }, async ticket => {
        old = ticket;
        assert.strictEqual(lease.current(ticket, 'r', 3), true);
        assert.strictEqual(lease.current(ticket, 'r', 4), false);
        assert.strictEqual(await lease.beforeJournal(assert.fail), 'held');
        return 'done';
    });
    assert.strictEqual(result, 'done');
    assert.strictEqual(lease.current(old, 'r', 3), false);
    assert.strictEqual(await lease.beforeJournal(held => held()), true);
    assert.strictEqual(ns.state.transactionBusy, false);
});

test('full capture refuses an incomplete section set before yielding or assembling a snapshot', async () => {
    const { window } = syncModules(['capture.full']);
    const parts = new Map(['metadata', 'bookmarks', 'library', 'audioflix'].map(key => [key, '{}']));
    let checkpoints = 0;
    const prepare = () => window.EveModularCaptureFull.prepare({
        store: { captureStateSections: () => parts }, captureStructure: () => null,
        checkpoint: async () => { checkpoints++; return true; }, measure: (_, run) => run()
    });
    await assert.rejects(prepare(), /Incomplete owned capture sections/);
    assert.strictEqual(checkpoints, 0);
    parts.set('knowledge', '{"saved":true}');
    const snapshot = await prepare();
    assert.deepStrictEqual(JSON.parse(snapshot.json).knowledge, { saved: true });
});

test('layer backup checks compatibility before sending a scoped monitored request', async () => {
    const sent = [];
    let allowed = false;
    const { ns } = syncModules(['api.store'], { ns: {
        sharedReady: true, engineReady: true, state: {}, isHttpContext: () => true,
        guardLegacyOperation: async () => allowed,
        withOperationMonitor: (run, options) => { sent.push(options.kind); return run(); },
        requestJson: async (route, options) => {
            sent.push([route, options.method, JSON.parse(options.body)]);
            return { ok: true, payload: { ok: true, layer: 'folder', destinationPath: 'D:/copy' } };
        }
    } });
    const options = { layer: 'FOLDER', workspaceId: 'w', categoryName: 'Docs', folderId: 'f', destinationPath: ' D:/copy ' };
    assert.strictEqual((await ns.backupLayer(options)).ok, false);
    assert.deepStrictEqual(sent, []);
    allowed = true;
    const receipt = await ns.backupLayer(options);
    assert.strictEqual(receipt.destinationPath, 'D:/copy');
    assert.deepStrictEqual(sent, ['backup', ['/api/eve-state/modular/backup-layer', 'POST', {
        ...options, layer: 'folder', destinationPath: 'D:/copy', bookmarkId: '', overwrite: false
    }]]);
});
