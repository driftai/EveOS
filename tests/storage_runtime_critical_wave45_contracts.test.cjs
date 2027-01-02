'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function makeStorageEnv() {
    const store = new Map();
    const idb = new Map();
    const events = [];
    const toasts = [];
    let idbAvailable = true;
    let idbInitFail = null;
    let idbSetFail = null;
    let idbGetFail = null;
    let idbClearOk = true;
    let inspectResult = { ok: true, reason: 'clear' };
    let quotaFails = 0;
    let pruned = [];

    const localStorage = {
        get length() { return store.size; },
        key: (i) => Array.from(store.keys())[i] ?? null,
        getItem: (k) => (store.has(k) ? store.get(k) : null),
        setItem: (k, v) => {
            if (quotaFails > 0) {
                quotaFails -= 1;
                const err = new Error('quota');
                err.name = 'QuotaExceededError';
                throw err;
            }
            store.set(String(k), String(v));
        },
        removeItem: (k) => { store.delete(String(k)); }
    };

    const IDBStore = {
        isAvailable: () => idbAvailable,
        init: async () => {
            if (idbInitFail) throw idbInitFail;
            idbAvailable = true;
        },
        get: async (k) => {
            if (idbGetFail) throw idbGetFail;
            return idb.get(k);
        },
        set: async (k, v) => {
            if (idbSetFail) throw idbSetFail;
            idb.set(k, v);
            return true;
        },
        setIf: async (k, v, pred, opts = {}) => {
            const cur = idb.get(k);
            if (!pred(cur)) return false;
            if (opts.companions) {
                for (const c of opts.companions) {
                    if (!c.accept(idb.get(c.key))) return false;
                }
                for (const c of opts.companions) idb.set(c.key, c.value);
            }
            idb.set(k, v);
            return true;
        },
        keys: async () => Array.from(idb.keys()),
        clear: async () => { if (!idbClearOk) return false; idb.clear(); return true; },
        inspectSelectionStartup: async () => inspectResult,
        readPair: async (a, b) => ({
            [a]: idb.has(a) ? { present: true, value: idb.get(a) } : { present: false },
            [b]: idb.has(b) ? { present: true, value: idb.get(b) } : { present: false }
        }),
        readSelectionCoreSnapshot: async () => {
            const out = {};
            for (const [k, v] of idb.entries()) out[k] = { present: true, value: v };
            for (const s of ['prepare', 'core', 'knowledge', 'audio']) {
                const k = 'eve.modular.selection.' + s + '.v1';
                if (!out[k]) out[k] = { present: false };
            }
            return out;
        }
    };

    const LZString = {
        compressToUTF16: (s) => 'C:' + s.slice(0, 12),
        decompressFromUTF16: (s) => (s.startsWith('C:') ? JSON.stringify({ restored: true, tag: s.slice(2) }) : null)
    };

    let liveOwner = null;
    let savedOps = [];
    const windowObj = {
        IDBStore,
        crypto: crypto.webcrypto,
        showToast: (m, t) => toasts.push([m, t]),
        dispatchEvent: (ev) => events.push(ev),
        CCMaintenance: { emergencyPrune: (ratio) => pruned.push(ratio) },
        EveCoreStartupAdmission: async () => true,
        __eveCoreDataLoaded: true,
        __eveCoreStartupHold: false,
        StorageManager: {
            KEYS: { CACHE: 'cache', DATA: 'data' },
            isManagedKnowledgeKey: (k) => k.endsWith('_cache') || k.endsWith('_data')
        },
        EveDataStore: {
            _nativeReservation: { strictWire: (v) => JSON.stringify(v) },
            parseKnowledgeStorageKey: (k) => {
                const idx = String(k || '').lastIndexOf('_');
                return idx > 0 ? { contextKey: k.slice(0, idx), fieldKey: k.slice(idx + 1) } : null;
            },
            _modularSync: {
                state: { transactionGeneration: 7, localStateEpoch: 3 },
                isReviewedSelectionLeaseCurrent: () => true,
                prepareCoreRestoreIntent: async (expected, check) => (check() ? { id: 'p-1', expected, wire: 'w-1' } : null)
            }
        },
        EveLibrary: {
            State: { getAllLibraries: () => liveOwner.eveLibraryData },
            Storage: {
                saveLibrary: async () => { savedOps.push('lib'); return true; },
                capturePreparedLibraryPersistence: () => ({
                    key: 'eveLibraryData',
                    json: JSON.stringify(liveOwner.eveLibraryData),
                    current: () => true,
                    persist: async (token) => windowObj.EveCoreStorage.saveJson('eveLibraryData', liveOwner.eveLibraryData, { preparedIntent: token })
                })
            },
            ConnectionsCore: {
                getAll: () => liveOwner.eveLibraryConnections,
                saveConnections: async () => { savedOps.push('conn'); return true; },
                capturePreparedConnectionPersistence: () => ({
                    key: 'eveLibraryConnections',
                    json: JSON.stringify(liveOwner.eveLibraryConnections),
                    current: () => true,
                    persist: async (token) => windowObj.EveCoreStorage.saveJson('eveLibraryConnections', liveOwner.eveLibraryConnections, { preparedIntent: token })
                })
            }
        }
    };

    const sandbox = {
        window: windowObj,
        localStorage,
        LZString,
        CustomEvent,
        TextEncoder,
        Uint8Array,
        AbortController,
        location: { protocol: 'http:' },
        navigator: { locks: { request: async (_name, _opts, cb) => cb({ name: _name }) } },
        console: { log() {}, warn() {}, error() {} },
        setTimeout, clearTimeout, Promise, Object, Array, Set, WeakMap, Map, JSON, String, Number, Math, Error,
        config: { themeMode: 'dark', accent: '#123' },
        _saveDataTimer: null,
        _saveConfigTimer: null,
        buildCoreStateSnapshot: () => ({
            links: liveOwner.eveV22Data,
            bookmarkFolders: liveOwner.eveV22BookmarkFolders,
            quickPins: liveOwner.eveV22QuickPins,
            constellationDetachedChains: liveOwner.eveV22ConstellationDetached
        }),
        durableConfigSnapshot: () => liveOwner.eveV22Config,
        saveData: async () => { savedOps.push('data'); return true; },
        saveConfig: async () => { savedOps.push('cfg'); return true; }
    };

    const ctx = vm.createContext(sandbox);
    for (const rel of [
        'js/modules/core/storage.runtime.shared.js',
        'js/modules/core/storage.runtime.backend.js',
        'js/modules/core/storage.runtime.io.js'
    ]) {
        const abs = path.join(ROOT, rel);
        vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
    }

    return {
        window: windowObj, runtime: windowObj.EveStorageRuntime, core: windowObj.EveCoreStorage,
        store, idb, events, toasts, pruned, savedOps,
        setLiveOwner: (v) => { liveOwner = v; },
        setFlags: (f) => {
            if ('idbAvailable' in f) idbAvailable = f.idbAvailable;
            if ('idbInitFail' in f) idbInitFail = f.idbInitFail;
            if ('idbSetFail' in f) idbSetFail = f.idbSetFail;
            if ('idbGetFail' in f) idbGetFail = f.idbGetFail;
            if ('idbClearOk' in f) idbClearOk = f.idbClearOk;
            if ('inspectResult' in f) inspectResult = f.inspectResult;
            if ('quotaFails' in f) quotaFails = f.quotaFails;
        }
    };
}

test('storage.runtime.shared: compression, ownerWire, knowledge batches, terminal core, and prepared restore', async () => {
    const env = makeStorageEnv();
    const { runtime, core, store, idb } = env;

    // Compression / decompression & cloning.
    const big = { payload: 'x'.repeat(1500) };
    const packed = runtime.smartCompress(big);
    assert.ok(packed.startsWith('_LZ_'));
    assert.ok(JSON.parse(runtime.smartDecompress(packed)).restored);
    assert.equal(runtime.smartDecompress('plain'), 'plain');
    assert.deepEqual(runtime.cloneStoredValue({ a: 1 }), { a: 1 });
    const cyc = {}; cyc.self = cyc;
    assert.equal(runtime.cloneStoredValue(cyc), cyc);

    // Canonical ownerWire rejects sparse arrays and NaN.
    assert.equal(runtime.ownerWire({ b: 2, a: [1, true, null] }), '{"a":[1,true,null],"b":2}');
    const sparse = []; sparse[2] = 1;
    assert.throws(() => runtime.ownerWire(sparse), /invalid-array/);
    assert.throws(() => runtime.ownerWire(NaN), /invalid-value/);

    // Knowledge import batch validation & predecessor inspection.
    assert.equal(runtime.prepareKnowledgeImportBatch([]), null);
    assert.equal(runtime.prepareKnowledgeImportBatch([{ key: 'global_cache', remove: true }]), null);
    const batch = runtime.prepareKnowledgeImportBatch([
        { key: 'ws1_cache', value: { a: 1 }, before: null },
        { key: 'ws1_data', remove: true, before: '{"old":1}' }
    ]);
    assert.equal(batch.length, 2);
    assert.equal(runtime.matchesScopedKnowledgeMirrors(batch), true);
    store.set('ws1_cache', JSON.stringify({ a: 1 }));
    assert.equal(runtime.matchesScopedKnowledgeMirrors(batch), false);
    assert.equal(runtime.matchesKnowledgeImportMirror('ws1_cache', { a: 1 }, false), true);
    assert.equal(runtime.matchesKnowledgeImportMirror('ws1_cache', { a: 1 }, true), false);
    store.delete('ws1_cache');

    let modeSeen = null;
    const fakeStore = {
        count: (k) => ({ result: k === 'ws1_data' ? 1 : 0 }),
        get: (k) => {
            const req = { result: k === 'ws1_data' ? { old: 1 } : undefined, onsuccess: null };
            setImmediate(() => req.onsuccess && req.onsuccess());
            return req;
        }
    };
    await new Promise((resolve) => runtime.inspectKnowledgeBatchPredecessor(fakeStore, batch, (m) => { modeSeen = m; resolve(); }));
    assert.equal(modeSeen, 'before');

    // inspectTerminalCore full verified path + invalid proof path.
    assert.equal((await core.previewReviewedTerminalCore({ id: 'bad' })).reason, 'terminal-proof-invalid');
    const id = '0123456789abcdef0123456789abcdef';
    const ownerSnap = {
        eveV22Data: [{ id: 'l1' }], eveV22BookmarkFolders: {}, eveV22QuickPins: [],
        eveV22ConstellationDetached: [], eveV22Config: { themeMode: 'dark' },
        eveLibraryData: { g: [] }, eveLibraryConnections: []
    };
    env.setLiveOwner(ownerSnap);
    const sha = (v) => crypto.createHash('sha256').update(runtime.ownerWire(v)).digest('hex');
    const archiveBody = { schema: 1, kind: 'native-selection-archived', id };
    const archiveDigest = sha(archiveBody);
    const coreDigest = sha(ownerSnap);
    for (const [k, v] of Object.entries(ownerSnap)) idb.set('core_' + k, v);
    idb.set('eve.modular.selection.terminal.v1', { schema: 1, kind: 'native-selection-terminal', id, epoch: 2, archiveDigest, coreDigest });
    idb.set('eve.modular.transaction.pending.v1', { schema: 1, kind: 'clear', id });
    idb.set('eve.modular.transaction.archive.v1.' + id, { ...archiveBody, evidenceDigest: archiveDigest });
    const term = await core.previewReviewedTerminalCore({ id, epoch: 2, archiveDigest, coreDigest });
    assert.equal(term.ok, true);
    assert.equal(term.requiresReconciliation, true);

    // Prepared restore persistence + claim + finish + verify.
    idb.set('eve.modular.transaction.pending.v1', { schema: 1, kind: 'restore-prepared', id: 'p-1', expected: 7, wire: 'w-1' });
    const op = await runtime.prepareCorePersistence(7, { library: true, connections: true });
    assert.ok(op && op.id === 'p-1');
    const origSet = env.window.IDBStore.set;
    env.window.IDBStore.set = async (k, v, opts) => {
        if (opts?.preparedIntent) {
            const ack = runtime.claimPreparedCoreWrite(opts.preparedIntent, k, v, idb.get('eve.modular.transaction.pending.v1'));
            assert.equal(typeof ack, 'function');
            idb.set(k, v);
            assert.equal(ack(), true);
            return true;
        }
        return origSet(k, v, opts);
    };
    for (const k of runtime.reviewedOwnerKeys.slice(0, 5)) assert.equal(await op.save(k), true);
    assert.equal((await op.verify()).ok, true);
    assert.equal(await op.saveLibrary(), true);
    assert.equal((await op.verifyLibrary()).ok, true);
    assert.equal(await op.saveConnections(), true);
    assert.equal((await op.verifyConnections()).ok, true);
    env.window.IDBStore.set = origSet;
});

test('storage.runtime.backend & io: save/load fallbacks, quota prune, owner verify/flush, legacy flush, and clearAll', async () => {
    const env = makeStorageEnv();
    const { runtime, core, store, idb, pruned, savedOps } = env;
    const ownerSnap = {
        eveV22Data: [{ id: 'a' }], eveV22BookmarkFolders: {}, eveV22QuickPins: [],
        eveV22ConstellationDetached: [], eveV22Config: { themeMode: 'light', accent: '#abc' },
        eveLibraryData: { cat: [] }, eveLibraryConnections: []
    };
    env.setLiveOwner(ownerSnap);

    // Ordinary saveJson + mirror + cleanup + loadJson + theme boot config.
    store.set('oldKey', '{"x":1}');
    assert.equal(await core.saveJson('k1', { v: 1 }, { cleanupLocalKeys: ['oldKey'], mirrorLocalKey: 'm1', mirrorValue: { m: 1 } }), true);
    assert.equal(store.has('oldKey'), false);
    assert.deepEqual(JSON.parse(store.get('m1')), { m: 1 });
    assert.deepEqual(await core.loadJson('k1', {}), { v: 1 });
    assert.equal(await core.syncThemeBootConfig({ themeMode: 'light', accent: '#abc' }), true);
    assert.equal(core._readLocalJson('eveV22ThemeBoot', {}).theme, 'light');

    // Legacy JSON migration & preferNonEmptyLegacy.
    idb.set('core_mig', []);
    store.set('mig', JSON.stringify([{ id: 'fromLegacy' }]));
    const loadedMig = await core.loadJson('mig', [], { preferNonEmptyLegacy: true });
    assert.deepEqual(loadedMig, [{ id: 'fromLegacy' }]);
    await new Promise((r) => setTimeout(r, 15));
    assert.deepEqual(idb.get('core_mig'), [{ id: 'fromLegacy' }]);

    // saveText / loadText + IDB error -> localStorage fallback -> quota prune -> memory fallback.
    assert.equal(await core.saveText('t1', 'hello'), true);
    assert.equal(await core.loadText('t1', ''), 'hello');
    env.setFlags({ idbSetFail: new Error('disk full'), quotaFails: 1 });
    assert.equal(await core.saveJson('fb1', { ok: 1 }), true);
    assert.deepEqual(pruned, [0.5]);
    assert.equal(core.getStatus().backend, 'localstorage');
    env.setFlags({ idbAvailable: false, quotaFails: 5 });
    assert.equal(await core.saveText('mem1', 'inmem'), false);
    assert.equal(core.getStatus().backend, 'memory');
    assert.equal(await core.loadText('mem1', ''), 'inmem');

    // Recover IDB, verify & flush 7 reviewed owners + legacy reviewed owners + updateLegacyKnowledge + clearAll.
    delete core._memoryFallback.mem1;
    store.clear();
    env.setFlags({ idbAvailable: true, idbSetFail: null, quotaFails: 0 });
    await core.canUseIndexedDb();
    for (const [k, v] of Object.entries(ownerSnap)) idb.set('core_' + k, v);
    const verified = await core.verifyOwnerPersistence(ownerSnap);
    assert.equal(verified.ok, true);
    const flushed = await core.flushOwnerPersistence(ownerSnap);
    assert.equal(flushed.ok, true);
    assert.deepEqual(savedOps, ['data', 'cfg', 'lib', 'conn']);

    const canonicalSnap = core.captureOwnerPersistence();
    const pending = { id: 'sel-1', kind: 'selection', targetFingerprint: 'fp-1' };
    const lease = { decision: 'persist-legacy-reviewed-owners', generation: 2 };
    idb.set('eve.modular.transaction.pending.v1', pending);
    const legFlush = await core.flushReviewedLegacyOwners(canonicalSnap, pending, lease, () => true);
    assert.equal(legFlush.ok, true);

    store.set('wikiCacheStore', JSON.stringify({ n: 1 }));
    assert.equal(await runtime.updateLegacyKnowledge('wikiCacheStore', (v) => ({ n: v.n + 1 })), true);
    assert.equal(JSON.parse(store.get('wikiCacheStore')).n, 2);

    assert.equal(await core.clearAll(), true);
    assert.equal(idb.size, 0);
});
