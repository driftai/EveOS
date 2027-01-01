'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function runExact(relPath, globals) {
    const abs = path.join(ROOT, relPath);
    const src = fs.readFileSync(abs, 'utf8');
    const ctx = vm.createContext({
        console: { log() {}, warn() {}, error() {} },
        URL, Blob, TextEncoder, TextDecoder, ArrayBuffer, Uint8Array, Float32Array,
        Promise, JSON, Math, Date, Map, Set, WeakMap, RegExp, Error, TypeError,
        Array, Object, String, Number, Boolean, CustomEvent: class { constructor(t, o) { this.type = t; this.detail = o?.detail; } },
        setTimeout, clearTimeout, setInterval, clearInterval, queueMicrotask,
        ...globals
    });
    vm.runInContext(src, ctx, { filename: abs });
    return ctx;
}

function makeFakeEl(tag = 'div') {
    const classes = new Set();
    const evs = new Map();
    return {
        tagName: tag.toUpperCase(), style: {}, dataset: {}, children: [], textContent: '', value: '', isConnected: true,
        classList: { add: (c) => classes.add(c), remove: (c) => classes.delete(c), contains: (c) => classes.has(c) },
        append(...xs) { this.children.push(...xs); },
        appendChild(c) { this.children.push(c); return c; },
        replaceChildren(...xs) { this.children = [...xs]; },
        setAttribute(k, v) { this[k] = v; },
        addEventListener(t, fn) { evs.set(t, fn); },
        click() { return evs.get('click')?.({ target: this }); },
        emit(t, ev) { return evs.get(t)?.(ev); }
    };
}

test('data-state.native-audio.js: stage, archive, terminal promotion & guard contracts', async () => {
    const wire = (v) => JSON.stringify(v);
    const digestWire = async (s) => 'dig:' + s.length;
    const origAudio = { durabilityRevision: 2, durabilityUpdatedAt: 100, music: [{ id: 'm1' }], portHotkeys: { a: 1 } };
    const incomingAudio = { durabilityRevision: 4, durabilityUpdatedAt: 200, music: [{ id: 'm1' }, { id: 'm2' }], portHotkeys: { a: 2 } };
    const origTopology = { savedAt: 150, count: 1, durabilityRevision: 2, durabilityUpdatedAt: 100 };
    const origFull = JSON.stringify(origAudio);
    const origPacked = JSON.stringify(origTopology);
    const origHotkeys = JSON.stringify({ savedAt: 160, map: { a: 1 } });

    const lsMap = new Map([['af_full', origFull], ['af_pack', origPacked], ['af_hk', origHotkeys]]);
    const ls = { getItem: (k) => (lsMap.has(k) ? lsMap.get(k) : null), setItem: (k, v) => lsMap.set(k, String(v)) };
    const guard = {
        countEntries: (a) => (a.music || []).length,
        captureStructure: (a, savedAt) => ({ savedAt, count: (a.music || []).length, durabilityRevision: a.durabilityRevision, durabilityUpdatedAt: a.durabilityUpdatedAt }),
        encodeLegacyStructure: (t) => JSON.stringify(t)
    };
    const hotkeys = { planDestinationWrite: (hk, savedAt) => JSON.stringify({ savedAt, map: hk }) };
    const record = { seal: { id: 'seal-1', generation: 'gen-1' }, recoveryDigest: 'rec-d', projectionDigest: 'proj-d', knowledgePlanDigest: 'kp-d' };
    const original = { eveV22Config: { audioflix: origAudio } };
    const projection = { eveV22Config: { theme: 'dark', audioflix: origAudio }, eveV22Links: [{ id: 'l1' }] };
    const journal = { id: 'j1' };
    const payload = {
        targetWire: 'tw-1',
        legacy: [['af_full', origFull], ['af_pack', origPacked], ['af_hk', origHotkeys]],
        indexed: [
            { key: 'idb_full', format: 1, revision: 2, updated: 100, count: 1, type: 'application/json', size: Buffer.byteLength(origFull), text: origFull },
            { key: 'idb_topo', format: 1, revision: 2, updated: 100, count: 1, type: 'application/json', size: Buffer.byteLength(origPacked), text: origPacked }
        ]
    };
    const idbStoreMap = new Map([
        ['eve.modular.transaction.pending.v1', journal],
        ['eve.modular.recovery.v1', record],
        ['eve.modular.selection.core.v1', { schema: 1, kind: 'native-core-staged', id: 'seal-1', recoveryDigest: 'rec-d', projectionDigest: 'proj-d' }],
        ['eve.modular.selection.knowledge.v1', { schema: 1, kind: 'native-knowledge-started', id: 'seal-1', recoveryDigest: 'rec-d', knowledgePlanDigest: 'kp-d', projectionDigest: 'proj-d' }],
        ['core_eveV22Links', projection.eveV22Links],
        ['core_eveV22Config', projection.eveV22Config],
        ['idb_full', { format: 1, revision: 2, updated: 100, count: 1, body: new Blob([origFull], { type: 'application/json' }) }],
        ['idb_topo', { format: 1, revision: 2, updated: 100, count: 1, body: new Blob([origPacked], { type: 'application/json' }) }]
    ]);
    const describeMirror = async (key, val) => {
        const text = await val.body.text();
        return { key, format: val.format, revision: val.revision, updated: val.updated, count: val.count, type: 'application/json', size: Buffer.byteLength(text), text };
    };
    const db = {
        isAvailable: () => true,
        hasKey: async (k) => idbStoreMap.has(k),
        get: async (k) => idbStoreMap.get(k),
        readSelectionCoreSnapshot: async () => {
            const snap = {};
            for (const [k, v] of idbStoreMap) snap[k] = { present: true, value: v };
            if (!snap['eve.modular.selection.audio.v1']) snap['eve.modular.selection.audio.v1'] = { present: false };
            return snap;
        },
        setIf: async (key, value, pred, opts = {}) => {
            if (!pred()) return false;
            for (const c of opts.companions || []) idbStoreMap.set(c.key, c.value);
            idbStoreMap.set(key, value);
            return true;
        }
    };
    const lease = { decision: 'stage-native-audio', recoveryDigest: 'rec-d' };
    const win = {
        __eveCoreStartupHold: { active: true },
        IDBStore: db, localStorage: ls,
        EveAudioflixStateRecovery: guard, EveAudioflixHotkeyJournal: hotkeys, EveAudioflixRecoveryMirror: {},
        EveCoreStorage: { previewReviewedTerminalCore: async () => ({ ok: true }) },
        EveDataStore: {
            _modularSync: { isReviewedSelectionLeaseCurrent: () => true },
            _nativeReservation: { strictWire: wire, recoveryLimit: 1000000, recoverySlot: 'eve.modular.recovery.v1' },
            inspectReviewedKnowledgeProgress: () => ({ progress: { destinationExact: true }, current: () => true })
        }
    };
    runExact('js/modules/features/data-state/data-state.native-audio.js', { window: win });
    const api = win.EveDataStore._nativeAudio;
    const baseReq = {
        db, record, payload, original, projection, plan: {}, audio: incomingAudio, journal,
        authority: { lease, current: () => true, verify: async () => true, verifyTerminal: async () => true, archive: false, promote: false },
        describeMirror, digestWire, held: (reason) => ({ ok: false, reason })
    };
    const staged = await api.stage(baseReq);
    assert.equal(staged.ok, true);
    assert.equal(staged.audioStaged, true);

    // Archive selection
    lease.decision = 'archive-native-selection';
    baseReq.authority.archive = true;
    const archived = await api.stage(baseReq);
    assert.equal(archived.ok, true);
    assert.equal(archived.archived, true);

    // Terminal promotion
    lease.decision = 'promote-native-terminal';
    baseReq.authority.promote = true;
    baseReq.authority.archiveDigest = archived.evidenceDigest;
    const promoted = await api.stage(baseReq);
    assert.equal(promoted.ok, true);
    assert.equal(promoted.terminalPromoted, true);
});

test('entry-manager.crud.js & library-storage.js contracts', async () => {
    // 1. entry-manager.crud.js
    const libs = { Comics: { dataType: 'graphicNovels', entries: [] }, Movies: { dataType: 'films', entries: [] } };
    let saves = 0, syncs = 0, removes = 0, renders = 0;
    const emWin = { EveLibrary: { ConnectionsAPI: { syncFromLibraryEntry: () => { syncs += 1; }, removeByLibraryEntries: () => { removes += 1; }, removeByLibraryEntry: () => { removes += 1; } } } };
    runExact('js/modules/features/library/entry-manager.crud.js', { window: emWin });
    let nextForm = { title: 'Dune', author: 'FH', status: 'Reading', chapter: '5', season: '1', episode: '2', rating: 9, apiRatings: { al: 9 }, apiRatingsProvided: true, tags: ['scifi'], imageUrl: 'https://x/i.jpg' };
    let seq = 0;
    const crud = emWin.EveLibrary.EntryManagerModules.createCrudHelpers(
        { State: { getCategoryLibrary: (c) => libs[c] }, Storage: { saveLibrary: () => { saves += 1; } }, Ratings: { createEmptySourceSignals: () => ({}), applyDerivedRatings: (e) => { e.derivedRatings = { avg: 9 }; } } },
        { getFormData: () => nextForm, generateUniqueId: () => 'e' + (++seq), getWorkspaceId: () => 'main' }
    );
    const e1 = crud.addEntry('Comics', () => { renders += 1; });
    assert.equal(e1.graphicChapter, '5');
    nextForm = { ...nextForm, title: 'Dune 2', chapter: '10' };
    crud.editEntry('Comics', e1.id, () => { renders += 1; });
    assert.equal(e1.title, 'Dune 2');
    assert.equal(crud.toggleFavorite('Comics', e1.id), true);
    const f1 = crud.addEntry('Movies');
    assert.equal(f1.season, '1');
    crud.editEntry('Movies', f1.id);
    crud.batchDelete('Comics', [e1.id]);
    assert.equal(crud.deleteEntry('Movies', f1.id), true);
    assert.ok(saves >= 6 && syncs >= 2 && removes >= 2 && renders >= 2);

    // 2. library-storage.js
    const stored = new Map();
    let allLibs = { SciFi: { entries: [{ id: '1', title: 'Foundation' }] } };
    const lsMap = new Map([['eveLibraryData', JSON.stringify(allLibs)]]);
    const stWin = {
        dispatchEvent() {},
        EveLibrary: {
            State: {
                getAllLibraries: () => allLibs,
                setAllLibraries: (d) => { allLibs = d; },
                getCategoryLibrary: (c) => allLibs[c] || { entries: [] },
                setCategoryLibrary: (c, d) => { allLibs[c] = d; },
                pruneEmptyTransientLibraries() {},
                previewReviewedLibraryBuckets: (raw) => ({ persistence: raw, pruned: 0 })
            },
            Ratings: { getSettings: () => ({}), applyDerivedRatings: (e) => { e.derivedRatings = { ok: true }; } },
            ConnectionsCore: { invalidateEntryIndex() {} }
        },
        EveCoreStorage: {
            saveJson: async (k, v) => { stored.set(k, v); return true; },
            loadJson: async (k, fb) => (stored.has(k) ? stored.get(k) : fb)
        }
    };
    class FakeFR { readAsText(f) { this.onload?.({ target: { result: f.text } }); } }
    runExact('js/modules/features/library/library-storage.js', {
        window: stWin,
        localStorage: { getItem: (k) => lsMap.get(k) || null, setItem: (k, v) => lsMap.set(k, v) },
        FileReader: FakeFR,
        document: { createElement: () => makeFakeEl('a') },
        URL: { createObjectURL: () => 'blob:1', revokeObjectURL() {} }
    });
    const storage = stWin.EveLibrary.Storage;
    await storage.loadLibrary();
    await storage.saveLibrary();
    assert.ok(storage.getBackups().length >= 1);
    assert.equal(storage.restoreBackup(0), true);
    assert.ok(storage.previewReviewedLibraryPersistence(allLibs, { mode: 'standard' }).persistence);
    storage.exportCategoryLibrary('SciFi');
    let importedOk = false;
    storage.importCategoryLibrary('SciFi', { text: JSON.stringify({ entries: [{ id: '2', title: 'Hyperion' }] }) }, (ok) => { importedOk = ok; });
    assert.equal(importedOk, true);
});

test('modular-state-sync.capture.worker.js & audioflix.spotify.engine-surface.js contracts', async () => {
    // 1. modular-state-sync.capture.worker.js
    const cwWin = {};
    runExact('js/modules/features/modular-state-sync/modular-state-sync.capture.worker.js', { window: cwWin });
    const factory = (workerSrc) => {
        const w = { onmessage: null, onerror: null, terminated: false, terminate() { this.terminated = true; } };
        const wSelf = { onmessage: null, postMessage: (data) => queueMicrotask(() => w.onmessage?.({ data })) };
        vm.runInNewContext(workerSrc, { self: wSelf, TextDecoder, ArrayBuffer, Uint8Array, Map, Set, JSON, Math, String, Number, Array, Object, TypeError, Error });
        w.postMessage = (data) => wSelf.onmessage?.({ data });
        return w;
    };
    const worker = cwWin.EveModularCaptureWorker.create({
        workerFactory: factory,
        codec: { hashParts: (parts) => 'inline:' + Object.keys(parts).length },
        TextEncoderCtor: TextEncoder
    });
    const h1 = await worker.hashParts(new Map([['links', JSON.stringify([{ id: 1, date: 'skip' }])], ['meta', JSON.stringify({ ok: true, n: 5, flag: false, empty: null })]]));
    const h2 = await worker.hashParts(new Map([['links', JSON.stringify([{ id: 1, date: 'changed' }])], ['meta', JSON.stringify({ ok: true, n: 5, flag: false, empty: null })]]));
    assert.equal(h1, h2);
    assert.match(h1, /^sections-v1:/);
    // Inline fallback when no WorkerCtor
    const inlineW = cwWin.EveModularCaptureWorker.create({ WorkerCtor: null, codec: { hashParts: () => 'inline-ok' } });
    assert.equal(await inlineW.hashParts(new Map([['a', '{}']])), 'inline-ok');
    worker.destroy();

    // 2. audioflix.spotify.engine-surface.js
    const hostEl = makeFakeEl('div');
    const statuses = [];
    const posted = [];
    let viewOpts = null;
    const spWin = {
        addEventListener() {}, removeEventListener() {},
        EveAudioflixSpotifyMedia: { fromItem: (i) => i?.spotifyUri ? { spotifyUri: i.spotifyUri } : null },
        EveAudioflixSpotifyRemote: { snapshot: () => ({ connected: true, base: 'http://127.0.0.1:8765', lastState: { managed: { presentation: 'hidden' }, engine: { status: 'Playing', currentTime: 12, duration: 180 } } }) },
        EveAudioflixSpotifyAnyBrowser: { snapshot: () => ({ active: true, item: { id: 's1', title: 'Track', volume: 0.5 }, playback: { paused: false, currentTime: 12, duration: 180, item: { id: 's1', title: 'Track', volume: 0.5, type: 'music' } } }) },
        EveAudioflix: { queueConnection: { snapshot: () => ({ entries: [{ id: 's1' }], currentIndex: 0 }), step() {}, jump() {} } },
        EveAudioflixAudio: { pause() {}, playItem() {}, seek() {}, updateItemVolume() {}, openInternalView: () => true },
        EveAudioflixState: { setItemVolume() {} },
        EveAudioflixVolumeTarget: { allows: () => true },
        EveAudioflixSpotifyManagement: {
            setPresentation: async () => ({ ok: true }),
            restart: async () => ({ serviceRestarted: true }),
            stopEngine: async () => ({ ok: true })
        },
        EveAudioflixProviderCaptureUi: { armManagedSpotify: async () => ({ message: 'Armed' }) },
        EveAudioflixInternalPlayer: {
            createController: (opts) => {
                viewOpts = opts;
                return { open: () => hostEl, close() {}, setStatus: (s) => statuses.push(s), setVisualVisible() {}, setQueue() {}, sync() {}, setVolume() {} };
            }
        }
    };
    runExact('js/modules/features/audioflix/audioflix.spotify.engine-surface.js', {
        window: spWin,
        document: {
            createElement: (t) => {
                const el = makeFakeEl(t);
                if (t === 'iframe') el.contentWindow = { postMessage: (m, o) => posted.push([m, o]) };
                return el;
            }
        }
    });
    const surf = spWin.EveAudioflixSpotifyEngineSurface;
    assert.equal(surf.show({ id: 's1', title: 'Track', spotifyUri: 'spotify:track:4cOdK2wGLETKBW3PvgPWqT' }), true);
    assert.ok(posted.length >= 1);
    // Click every presentation/capture/restart(x2)/stop button
    const buttons = hostEl.children[0].children.filter((c) => c.tagName === 'BUTTON');
    for (const b of buttons) {
        await b.click();
        if (b.textContent === 'Confirm restart') await b.click();
    }
    await viewOpts.onToggle();
    viewOpts.onSeek(30);
    viewOpts.onStep(1);
    viewOpts.onJump(0);
    viewOpts.onVolume(0.6);
    assert.ok(statuses.some((s) => /headless/i.test(s)));
    assert.ok(statuses.some((s) => /restarted/i.test(s)));
    surf.hide();
});
