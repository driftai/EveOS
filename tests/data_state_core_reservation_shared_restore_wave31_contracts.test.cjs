'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function loadDataStateStack(extraWin = {}, extraGlobals = {}) {
    const win = {
        crypto: crypto.webcrypto,
        location: { protocol: 'http:' },
        ...extraWin
    };
    const ctx = vm.createContext({
        window: win,
        crypto: crypto.webcrypto,
        TextEncoder,
        TextDecoder,
        Blob,
        console: { warn: () => {}, log: () => {}, error: () => {} },
        ...extraGlobals
    });
    ctx.globalThis = ctx;
    for (const rel of [
        'js/modules/features/data-state/data-state.native-reservation.js',
        'js/modules/features/data-state/data-state.core.js',
        'js/modules/features/data-transfer/data-transfer.shared.restore.js'
    ]) {
        const abs = path.join(ROOT, rel);
        vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
    }
    return { ctx, win };
}

function sampleState() {
    return {
        metadata: { source: 'modular-state', version: 1 },
        bookmarks: {
            config: { activeWorkspace: 'ws1', workspaces: [{ id: 'ws1', name: 'Main' }] },
            links: [{ id: 'l1', title: 'One', url: 'https://example.test' }],
            folders: {},
            pins: [{ id: 'p1', targetType: 'bookmark', targetId: 'l1' }]
        },
        library: { categories: { 'ws1::Docs': { entries: [] } }, connections: [] },
        knowledge: { scopedStorage: {} },
        audioflix: { tracks: [], portHotkeys: {} }
    };
}

test('data-state.core: reviewedShape, projections, audioflix/store witnesses, applyReviewedState & preflight guards', async () => {
    const state = sampleState();
    const audioProposal = { tracks: [], portHotkeys: {}, durabilityRevision: 2, durabilityUpdatedAt: 100 };
    const localMap = new Map([
        ['eveAudioflixFallbackState', '{"durabilityRevision":1}'],
        ['eveAudioflixFallbackState:structure', '{"savedAt":100}'],
        ['eveAudioflixHotkeyAssignmentsV1', '{"savedAt":100}']
    ]);
    const ownerCore = {
        eveV22Data: state.bookmarks.links,
        eveV22BookmarkFolders: {},
        eveV22QuickPins: state.bookmarks.pins,
        eveV22ConstellationDetached: {},
        eveV22Config: { ...state.bookmarks.config, audioflix: audioProposal },
        eveLibraryData: state.library.categories,
        eveLibraryConnections: []
    };
    const cfgRef = { ...state.bookmarks.config, obsoleteKey: 1, audioflix: audioProposal };
    let appliedArg = null;
    let librariesStore = { 'ws1::Docs': { entries: [] }, 'ws1::Stale': { entries: [] } };

    const { win } = loadDataStateStack({
        localStorage: { getItem: (k) => localMap.get(k) ?? null, setItem: (k, v) => localMap.set(k, v), removeItem: (k) => localMap.delete(k) },
        EveDataStore: {
            captureReady: true, applyReady: true,
            acceptsStoreV1: (s) => !!s?.metadata,
            getConfig: () => cfgRef,
            applyState: (s) => { appliedArg = s; return true; },
            captureKnowledgePersistenceWitness: () => ({ keysVerified: 2, current: () => true })
        },
        EveAudioflixState: {
            ready: true,
            previewDatapackState: () => ({ ...audioProposal }),
            capturePersistenceWitness: () => 'tok-1',
            isPersistenceWitnessCurrent: (t) => t === 'tok-1'
        },
        EveAudioflixHotkeyJournal: { captureDestinationWitness: () => 'hk-1' },
        EveAudioflixRecoveryMirror: { verifyCombinedPersistence: async () => ({ ok: true, combinedOnly: true, keysVerified: 4, settlementAuthorized: false }) },
        EveAudioflixStateRecovery: { STRUCTURE_SUFFIX: ':structure' },
        EveCoreStorage: {
            _writeEpoch: 3,
            captureOwnerPersistence: () => JSON.parse(JSON.stringify(ownerCore)),
            verifyOwnerPersistence: async () => ({ ok: true, keysVerified: 7, passes: 2 })
        },
        EveLibrary: {
            Storage: {
                previewReviewedLibraryPersistence: (cats) => ({ persistence: cats }),
                getAllLibraries: () => librariesStore
            },
            State: {
                getAllLibraries: () => librariesStore,
                setAllLibraries: (v) => { librariesStore = v; },
                setCategoryLibrary: () => {}
            },
            ConnectionsCore: { previewReviewedConnections: (conns) => conns },
            ConnectionsAPI: { setAll: () => {} }
        },
        EveQuickPins: { _core: { normalizePins: (pins) => pins } },
        EveConstellationMap: { _detached: { previewReviewedDetachedStore: (c) => c } }
    }, {
        sanitizeLinksForStorage: (links) => links
    });

    const Store = win.EveDataStore.Store;
    assert.equal(Store.isReviewedSelectionShape(state), true);
    assert.equal(Store.isReviewedSelectionShape({ ...state, metadata: { source: 'other' } }), false);
    assert.deepEqual(Store.previewReviewedAudioflix(state), audioProposal);

    // Core & native projections succeed for valid empty detached chains and reject non-empty detached chains
    const coreProj = Store.previewReviewedCoreProjection(state, audioProposal, ownerCore);
    assert.equal(coreProj.eveV22Config.activeWorkspace, 'ws1');
    assert.equal(Store.previewReviewedCoreProjection(state, audioProposal, { eveV22ConstellationDetached: { c1: [] } }), null);
    const nativeProj = Store.previewReviewedNativeCoreProjection(state, audioProposal, ownerCore);
    assert.equal(nativeProj.eveV22QuickPins.length, 1);

    // Combined & store persistence witnesses succeed
    const verified = await Store.verifyReviewedStorePersistence(ownerCore, state.knowledge);
    assert.equal(verified.ok, true);
    assert.equal(verified.keysVerified, 14);
    assert.equal(verified.settlementAuthorized, false);

    // Gate wrappers refuse missing confirmation / invalid digest cleanly
    assert.equal((await Store.reserveReviewedNativeSelection({ decision: 'wrong' })).ok, false);
    assert.equal((await Store.stageReviewedNativeCore({ decision: 'stage-native-core', confirmed: true, recoveryDigest: 'short' })).ok, false);
    assert.equal((await Store.reconcileReviewedNativeCore({ decision: 'reconcile-native-core', confirmed: false })).ok, false);
    assert.equal((await Store.stageReviewedNativeKnowledge({ decision: 'stage-native-knowledge', confirmed: true, recoveryDigest: 'bad' })).ok, false);
    assert.equal((await Store.stageReviewedNativeAudio({})).ok, false);

    // applyReviewedState refuses while EveAudioflixState is present, then applies when cleared
    assert.equal(Store.applyReviewedState(state), false);
    win.EveAudioflixState = null;
    assert.equal(Store.applyReviewedState(state), true);
    assert.equal(appliedArg, state);
    assert.equal('obsoleteKey' in cfgRef, false);
    assert.deepEqual(Object.keys(librariesStore), ['ws1::Docs']);
});

test('data-state.native-reservation: strictWire, describeMirror, supportedDetachedCoreStage & inspect guards', async () => {
    const mirrorText = JSON.stringify({ durabilityRevision: 1 });
    const mirrorBlob = new Blob([mirrorText], { type: 'application/json' });
    const mirrorEnvelope = { format: 1, revision: 1, updated: 100, count: 0, body: mirrorBlob };
    const localMap = new Map([
        ['eveAudioflixFallbackState', mirrorText],
        ['eveAudioflixFallbackState:structure', '{"savedAt":100}'],
        ['eveAudioflixHotkeyAssignmentsV1', '{"savedAt":100}']
    ]);
    const idbData = new Map([
        ['audioflix-recovery-v1:eveAudioflixFallbackState', mirrorEnvelope],
        ['audioflix-recovery-v1:eveAudioflixFallbackState:structure', mirrorEnvelope]
    ]);
    const { win } = loadDataStateStack({
        localStorage: { getItem: (k) => localMap.get(k) ?? null },
        EveDataStore: { captureReady: true, applyReady: true },
        EveAudioflixStateRecovery: { STRUCTURE_SUFFIX: ':structure' },
        IDBStore: {
            isAvailable: () => true,
            get: async (k) => idbData.get(k),
            hasKey: async (k) => idbData.has(k),
            readSelectionCoreSnapshot: async () => null
        }
    });
    const res = win.EveDataStore._nativeReservation;
    assert.equal(res.strictWire({ b: 2, a: [1, true, null] }), '{"a":[1,true,null],"b":2}');
    assert.throws(() => res.strictWire({ bad: undefined }), /unsupported witness/);

    const desc = await res.describeMirror('audioflix-recovery-v1:eveAudioflixFallbackState', mirrorEnvelope);
    assert.equal(desc.text, mirrorText);
    await assert.rejects(() => res.describeMirror('k', { format: 2 }), /mirror envelope/);

    const cap = await res.captureReservationRecovery(win.IDBStore);
    assert.equal(cap.legacy.length, 3);
    assert.equal(cap.indexed.length, 2);
    assert.equal(await cap.verify(), true);
    assert.equal(cap.witnesses[0].accept(mirrorEnvelope), true);

    // supportedDetachedCoreStage: allows simple data keys & single canonical folder rename; blocks multi-rename
    const mkFolderState = (name) => ({
        eveV22Config: { workspaces: [{ id: 'ws1', subTabs: [{ id: 'ws2' }] }] },
        eveLibraryData: { 'ws1::Docs': { entries: [] } },
        eveV22BookmarkFolders: {
            'ws1::Docs': {
                nodes: [{ id: 'f1', name, parentId: null, order: 0, clickBehaviorMode: 'open', taskMode: 'off', createdAt: 't', updatedAt: 't' }],
                settings: { clickBehaviorMode: 'open' }
            }
        }
    });
    assert.equal(res.supportedDetachedCoreStage(['eveV22Data'], {}, {}, res.strictWire), true);
    assert.equal(res.supportedDetachedCoreStage(['eveV22BookmarkFolders'], mkFolderState('Old'), mkFolderState('New'), res.strictWire), true);
    assert.equal(res.supportedDetachedCoreStage(['eveV22BookmarkFolders'], mkFolderState('Old'), mkFolderState('Old'), res.strictWire), false);

    // inspect & inspectDetachedCoreStage fail closed when slot absent or id invalid
    assert.equal((await res.inspect(() => true)).reason, 'unsupported-reservation');
    assert.equal((await res.inspect(() => true, { includeCore: true })).reason, 'core-snapshot-unavailable');
    assert.equal((await res.inspectDetachedCoreStage('not-hex')).reason, 'detached-stage-other-boundary-held');
});

test('data-transfer.shared.restore: robustParseJson, detached intake/reserve/stage & persistRestoredState guards', async () => {
    const { win } = loadDataStateStack({
        EveDataStore: { captureReady: true, applyReady: true },
        EveStorageRuntime: { ownerWire: (v) => JSON.stringify(v), reviewedOwnerKeys: ['a', 'b', 'c', 'd', 'e', 'f', 'g'] }
    });
    const dt = win.EveDataTransfer;
    assert.equal(dt.sharedRestoreReady, true);
    assert.deepEqual(JSON.parse(JSON.stringify(dt.robustParseJson('{"a": 1, "b": [2, ], }'))), { a: 1, b: [2] });
    assert.equal(dt.robustParseJson(123), null);
    assert.throws(() => dt.robustParseJson('{not valid'));

    // Detached restore gates fail closed cleanly when owners/review missing
    assert.equal((await dt.inspectCanonicalPreparedRestore({}, 'v3:abc:absent')).reason, 'unsupported-detached-intake');
    assert.equal((await dt.reserveCanonicalPreparedRestore({}, 'v3:gen', { ok: false })).reason, 'exact-detached-review-required');
    assert.equal((await dt.inspectHeldCanonicalPreparedRestore('bad-id')).reason, 'held-detached-observation-unavailable');
    assert.equal((await dt.stageHeldCanonicalPreparedRestore({ decision: 'other' })).reason, 'detached-stage-authority-required');

    // persistRestoredState: held startup -> missing owners -> missing sync -> legacy success
    win.__eveCoreStartupHold = { reason: 'held' };
    assert.equal((await dt.persistRestoredState()).ok, false);
    win.__eveCoreStartupHold = null;
    assert.match((await dt.persistRestoredState()).error, /unavailable/);

    let savedData = 0, savedConfig = 0, synced = 0;
    win.saveData = async () => { savedData += 1; return true; };
    win.saveConfig = async () => { savedConfig += 1; return true; };
    win.EveDataStore.ModularSync = {
        getStoreOperationMode: async () => 'legacy',
        captureRestoreGeneration: () => '',
        syncNow: async () => { synced += 1; return { ok: true }; }
    };
    const res = await dt.persistRestoredState({ syncModular: false });
    assert.equal(res.ok, true);
    assert.equal(savedData, 1);
    assert.equal(savedConfig, 1);
    const resSync = await dt.persistRestoredState({ syncModular: true });
    assert.equal(resSync.ok, true);
    assert.equal(synced, 1);
});
