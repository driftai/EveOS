/* EveOS IndexedDB Wrapper */
(function() {
    'use strict';

    const DB_NAME = 'EveOS_DataStore';
    const DB_VERSION = 1;
    const STORE_NAME = 'keyval';
    const TERMINAL_STAGE = 'eve.modular.selection.terminal.v1', ADMISSION = 'eve.modular.selection.admission.v1';
    const AUDIO_STAGE = 'eve.modular.selection.audio.v1';
    const STAGES = ['prepare','core','knowledge','audio'].map(k => 'eve.modular.selection.'+k+'.v1');
    const AUDIO_MIRROR = 'audioflix-recovery-v1:eveAudioflixFallbackState';
    const selectionArchive = key => typeof key === 'string' && /^eve\.modular\.transaction\.archive\.v1\.[a-f0-9]{32}$/.test(key);
    const legacyOwnerArchive = key => typeof key === 'string' && key.startsWith('eve.modular.selection.legacy-owner-archive.');
    const protectedArchive = key => selectionArchive(key) || legacyOwnerArchive(key) || key === ADMISSION;

    // Both startup and an admitted ordinary core write use the same journal policy.
    // A guarded write issues its put synchronously inside the readwrite transaction.
    function inspectSelectionJournal(s, finish) {
        const held = reason => finish({ ok: false, reason });
        const allowed = reason => finish({ ok: true, reason });
        const key = 'eve.modular.transaction.pending.v1';
        const terminal = s.count(TERMINAL_STAGE), admission = s.count(ADMISSION);
        const prepared = s.count('eve.modular.selection.prepare.v1'), coreStage = s.count('eve.modular.selection.core.v1');
        const knowledgeStage = s.count('eve.modular.selection.knowledge.v1'), audioStage = s.count(AUDIO_STAGE);
        const validId = id => typeof id === 'string' && /^[0-9a-f]{32}$/.test(id);
        const pending = r => {
            if (!r || r.schema !== 1 || !['save','restore','conflict'].includes(r.kind)
                || !validId(r.id) || Object.keys(r).length !== 5 || typeof r.expected !== 'string'
                || !/^v3:[0-9a-f]{64}:(?:absent|(?:0|[1-9][0-9]{0,17}):[0-9a-f]{64})$/.test(r.expected)
                || typeof r.wire !== 'string' || !r.wire.length || r.wire.length > 64 * 1024 * 1024) return false;
            try { const v = JSON.parse(r.wire); return !!v && typeof v === 'object' && !Array.isArray(v); } catch { return false; }
        };
        const count = s.count(key), read = s.get(key);
        read.onsuccess = () => {
            try {
                const v = read.result;
                if (terminal.result !== 0 || admission.result !== 0) return held('terminal-epoch-requires-admission');
                if (v?.kind !== 'selection' && [prepared,coreStage,knowledgeStage,audioStage].some(r => r.result !== 0)) return held('selection-preparation-retained');
                if (count.result === 0) return allowed('journal-absent');
                if (count.result !== 1 || v === undefined) return held('journal-unverified');
                if (v?.kind === 'selection') return held('selection-pending');
                if (pending(v)) return allowed('nonselection-recovery');
                if (v?.schema !== 1 || v.kind !== 'clear' || !validId(v.id) || Object.keys(v).length !== 3) return held('journal-unverified');
                const archiveKey = 'eve.modular.transaction.archive.v1.' + v.id;
                const ac = s.count(archiveKey), ar = s.get(archiveKey);
                ar.onsuccess = () => {
                    if (ac.result === 0) allowed('journal-clear');
                    else if (ac.result === 1 && pending(ar.result) && ar.result.id === v.id) allowed('nonselection-archive');
                    else held('selection-or-invalid-archive');
                };
            } catch { held('journal-unverified'); }
        };
    }

    function terminalAbsent(count) {
        if (count === 0) return true;
        window.__eveCoreStartupHold = {reason:'terminal-epoch-requires-admission'}; return false;
    }

    function inspectHeldBoundary(store, finish) {
        const terminal = store.count(TERMINAL_STAGE), admission = store.count(ADMISSION);
        admission.onsuccess = () => finish(terminalAbsent(terminal.result + admission.result));
    }

    function admitOrdinaryWrite(result) {
        if (window.__eveCoreStartupHold) return false;
        const fence = typeof localStorage !== 'undefined' && localStorage.getItem('eve.modular.transaction.v3-seen') === '1';
        if (result.ok !== true || (fence && result.reason === 'journal-absent')) {
            window.__eveCoreStartupHold = { reason: result.ok ? 'missing-fenced-journal' : result.reason };
            return false;
        }
        return true;
    }

    const IDBStore = {
        _db: null,
        _ready: null,
        _available: null,
        _lastError: null,
        init: function() {
            if (this._ready) return this._ready;
            if (typeof indexedDB === 'undefined') {
                this._available = false;
                this._lastError = new Error('IndexedDB not supported');
                return Promise.reject(new Error('IndexedDB not supported'));
            }
            this._ready = new Promise((resolve, reject) => {
                const request = indexedDB.open(DB_NAME, DB_VERSION);
                request.onupgradeneeded = (event) => {
                    const db = event.target.result;
                    if (!db.objectStoreNames.contains(STORE_NAME)) {
                        db.createObjectStore(STORE_NAME);
                    }
                };
                request.onsuccess = (event) => {
                    this._db = event.target.result;
                    this._available = true;
                    this._lastError = null;
                    resolve(this._db);
                };
                request.onerror = (event) => {
                    this._available = false;
                    this._lastError = event.target.error || new Error('IndexedDB init failed');
                    console.error('IndexedDB init error:', event.target.error);
                    reject(event.target.error);
                };
            });
            return this._ready;
        },
        get: async function(key) {
            try {
                const db = await this.init();
                return new Promise((resolve, reject) => {
                    const tx = db.transaction(STORE_NAME, 'readonly');
                    const store = tx.objectStore(STORE_NAME);
                    const req = store.get(key);
                    req.onsuccess = () => resolve(req.result);
                    req.onerror = () => reject(req.error);
                });
            } catch (error) {
                this._available = false;
                this._lastError = error;
                console.warn('IDBStore.get failed:', error);
                return undefined;
            }
        },

        hasKey: async function(key) {
            try {
                const db = await this.init();
                return await new Promise(resolve => {
                    const tx = db.transaction(STORE_NAME, 'readonly'), req = tx.objectStore(STORE_NAME).count(key);
                    tx.oncomplete = () => resolve(req.result === 1);
                    tx.onabort = tx.onerror = () => resolve(null);
                });
            } catch { return null; }
        },

        // Startup-only read witness. Never clear, archive or adopt here. The
        // matching archive and journal are observed in one readonly transaction.
        inspectSelectionStartup: async function() {
            try {
                const db = await this.init();
                return await new Promise(resolve => {
                    const tx = db.transaction(STORE_NAME, 'readonly');
                    let result = { ok: false, reason: 'journal-unverified' };
                    tx.oncomplete = () => resolve(result);
                    tx.onabort = tx.onerror = () => resolve({ ok: false, reason: 'journal-read-failed' });
                    inspectSelectionJournal(tx.objectStore(STORE_NAME), value => { result = value; });
                });
            } catch { return { ok: false, reason: 'journal-unavailable' }; }
        },

        // One readonly transaction distinguishes an absent key from a stored undefined value.
        readSelectionCoreSnapshot: async function(options = {}) {
            const keys = ['eve.modular.transaction.pending.v1', 'eve.modular.selection.prepare.v1', 'eve.modular.selection.core.v1',
                ...['eveV22Data', 'eveV22BookmarkFolders', 'eveV22QuickPins', 'eveV22ConstellationDetached',
                    'eveV22Config', 'eveLibraryData', 'eveLibraryConnections'].map(k => 'core_' + k)];
            if (options.terminalId !== undefined) {
                if (typeof options.terminalId !== 'string' || !/^[a-f0-9]{32}$/.test(options.terminalId)) return null;
                keys.push(TERMINAL_STAGE, 'eve.modular.transaction.archive.v1.' + options.terminalId);
            }
            if (options.includeKnowledge === true) keys.push('eve.modular.selection.knowledge.v1');
            if (options.includeAudio === true) keys.push(AUDIO_STAGE);
            if (options.includeMirrors === true) {
                keys.push(AUDIO_MIRROR, AUDIO_MIRROR + ':structure');
            }
            try {
                const db = await this.init();
                return await new Promise(resolve => {
                    const tx = db.transaction(STORE_NAME, 'readonly'), store = tx.objectStore(STORE_NAME);
                    const requests = keys.map(key => ({ key, count: store.count(key), read: store.get(key) }));
                    tx.onabort = tx.onerror = () => resolve(null);
                    tx.oncomplete = () => {
                        try {
                            if (requests.some(r => ![0, 1].includes(r.count.result) || (r.count.result === 0 && r.read.result !== undefined))) return resolve(null);
                            resolve(Object.fromEntries(requests.map(r => [r.key, r.count.result === 1 ? { present: true, value: r.read.result } : { present: false }])));
                        } catch { resolve(null); }
                    };
                });
            } catch { return null; }
        },

        set: async function(key, value, options = {}) {
            if (protectedArchive(key) || key === TERMINAL_STAGE) return false;
            const guarded = options.requireSelectionAdmission === true || options.ordinaryIntent !== undefined;
            try {
                const db = await this.init();
                return await new Promise((resolve, reject) => {
                    const tx = db.transaction(STORE_NAME, 'readwrite');
                    const store = tx.objectStore(STORE_NAME);
                    let written = false;
                    tx.oncomplete = () => resolve(written);
                    tx.onabort = () => reject(tx.error || new Error('IndexedDB write aborted'));
                    tx.onerror = () => reject(tx.error || new Error('IndexedDB write failed'));
                    const put = () => { store.put(value, key); written = true; };
                    if (!guarded) { inspectHeldBoundary(store, ok => { try { if (ok) put(); } catch (e) { tx.abort(); reject(e); } }); return; }
                    inspectSelectionJournal(store, result => {
                        try {
                            if (admitOrdinaryWrite(result) && (options.ordinaryIntent === undefined || window.EveStorageRuntime?.isOrdinaryWriteIntentCurrent?.(options.ordinaryIntent,key) === true)) put();
                        } catch (error) { tx.abort(); reject(error); }
                    });
                });
            } catch (error) {
                this._available = false;
                this._lastError = error;
                console.warn('IDBStore.set failed:', error);
                return false;
            }
        },

        // Compare, archive and commit in one strict transaction. Archive keys
        // are immutable; extra synchronous witnesses share the write transaction.
        setIf: async function(key, value, accept, options = {}) {
            try {
                const { backupKey, backupPrefix, backupLimit, witnesses: readWitnesses = [], companion, companions, requireSelectionAdmission = false, absentKeys = [], insertOnly = false, retainSelectionArchive = false, terminalLease, legacyOwnerLease } = options;
                // Multi-key writes require a new, insert-only primary checkpoint. The caller
                // supplies authority witnesses; this primitive does not confer authority.
                if (companions !== undefined && (companion !== undefined || insertOnly !== true || !Array.isArray(companions)
                    || !companions.length || companions.length > 16)) return false;
                const writes = companions === undefined ? (companion === undefined ? [] : [companion]) : companions;
                if (writes.some(w => !w || !Object.prototype.hasOwnProperty.call(w, 'value'))) return false;
                const witnesses = [...readWitnesses, ...writes];
                const blobKeys = new Set([AUDIO_MIRROR,AUDIO_MIRROR+':structure']);
                const blobWitnesses = witnesses.flatMap((w,i) => w?.acceptExactBlob === undefined ? [] : [{ witness:w,index:i }]);
                const promotion = key === TERMINAL_STAGE && window.EveIndexedDbSelectionPromotion?.prepare(
                    value, terminalLease, { insertOnly, backupKey, writes, requireSelectionAdmission,
                        absentKeys, witnesses, blobWitnesses, blobKeys, stages: STAGES });
                const legacyCurrent = legacyOwnerArchive(key) && window.EveIndexedDbSelectionPromotion?.prepareLegacyOwners(
                    key,value,legacyOwnerLease,{insertOnly,backupKey,writes,requireSelectionAdmission,absentKeys,witnesses,stages:STAGES});
                if (key === ADMISSION || backupKey === ADMISSION || (key === TERMINAL_STAGE && !promotion) || backupKey === TERMINAL_STAGE || legacyOwnerArchive(backupKey)
                    || (legacyOwnerArchive(key) && !legacyCurrent)
                    || selectionArchive(key) !== retainSelectionArchive
                    || writes.some(w => w.key === TERMINAL_STAGE || protectedArchive(w.key))) return false;
                if (retainSelectionArchive && (!insertOnly || backupKey || writes.length || value?.kind !== 'native-selection-archived'
                    || key.split('.').at(-1) !== value.id || !/^[a-f0-9]{64}$/.test(value.evidenceDigest))) return false;
                if (blobWitnesses.length && ((key !== AUDIO_STAGE && !retainSelectionArchive && !promotion) || !insertOnly || blobWitnesses.length !== 2
                    || blobWitnesses.some(({witness}) => !blobKeys.has(witness.key) || typeof witness.acceptExactBlob !== 'function'))) return false;
                if (!Array.isArray(absentKeys) || absentKeys.length > 32) return false;
                const keys = [key, ...witnesses.map(w => w.key), ...absentKeys, ...(backupKey ? [backupKey] : [])];
                if (keys.some(k => typeof k !== 'string' || !k) || new Set(keys).size !== keys.length
                    || typeof accept !== 'function' || witnesses.length > 32
                    || witnesses.some(w => typeof w.accept !== 'function')
                    || (backupPrefix !== undefined && (!backupKey || typeof backupPrefix !== 'string' || !backupPrefix
                        || !backupKey.startsWith(backupPrefix) || !Number.isSafeInteger(backupLimit) || backupLimit < 1))) return false;
                const db = await this.init();
                return await new Promise((resolve, reject) => {
                    const tx = db.transaction(STORE_NAME, 'readwrite', { durability: 'strict' });
                    const store = tx.objectStore(STORE_NAME);
                    const checkArchiveLimit = backupPrefix !== undefined || retainSelectionArchive;
                    let written = false, remaining = 1 + witnesses.length + absentKeys.length + Number(checkArchiveLimit) + 1, allowed = true;
                    let previous;
                    const observed = [];
                    tx.oncomplete = () => resolve(written);
                    tx.onabort = () => reject(tx.error || new Error('IndexedDB conditional write aborted'));
                    tx.onerror = () => reject(tx.error || new Error('IndexedDB conditional write failed'));
                    const accepted = () => (!requireSelectionAdmission || !window.__eveCoreStartupHold)
                        && (!promotion || promotion.current()) && (!legacyCurrent || legacyCurrent())
                        && accept(previous) === true && witnesses.every((w,i) => w.accept(observed[i]) === true);
                    const commit = () => {
                        try {
                            if (!accepted()) return;
                            if (backupKey) {
                                if (previous == null) return;
                                store.add(previous, backupKey); // constraint failure aborts the whole transaction
                            }
                            if (promotion) promotion.commit(store);
                            for (const w of writes) store.put(w.value, w.key);
                            if (insertOnly === true) store.add(value, key);
                            else store.put(value, key);
                            written = true;
                        } catch (error) { tx.abort(); reject(error); }
                    };
                    const ready = () => {
                        if (--remaining !== 0 || !allowed) return;
                        try {
                            if (blobWitnesses.length && !accepted()) return;
                            if (!blobWitnesses.length) { commit(); return; }
                            window.EveIndexedDbSelectionPromotion?.compareAudioBlobs(store,
                                blobWitnesses.map(({witness,index}) => () => witness.acceptExactBlob(observed[index])),commit);
                        } catch (error) { tx.abort(); reject(error); }
                    };
                    if (requireSelectionAdmission) inspectSelectionJournal(store, result => {
                        try { allowed = allowed && admitOrdinaryWrite(result); ready(); }
                        catch (error) { tx.abort(); reject(error); }
                    });
                    else inspectHeldBoundary(store, ok => { allowed = ok && allowed; ready(); });
                    const request = store.get(key);
                    request.onsuccess = () => { previous = request.result; ready(); };
                    witnesses.forEach((w, i) => {
                        const req = store.get(w.key);
                        req.onsuccess = () => { observed[i] = req.result; ready(); };
                    });
                    for (const k of absentKeys) {
                        const req = store.count(k);
                        req.onsuccess = () => { allowed = allowed && req.result === 0; ready(); };
                    }
                    if (checkArchiveLimit) {
                        const req = store.getAllKeys();
                        req.onsuccess = () => {
                            const counts = retainSelectionArchive ? selectionArchive : k => typeof k === 'string' && k.startsWith(backupPrefix);
                            allowed = allowed && req.result.filter(counts).length < (retainSelectionArchive ? 8 : backupLimit);
                            ready();
                        };
                    }
                });
            } catch (error) {
                this._lastError = error;
                console.warn('IDBStore.setIf failed:', error);
                return false;
            }
        },

        // Both recovery copies must be born together. Count detects even a stored null/undefined.
        insertPairIfAbsent: async function(first, second, accept, blockers = []) {
            try {
                const keys = [first.key, second.key, ...blockers, TERMINAL_STAGE, ADMISSION];
                if (keys.some(key => typeof key !== 'string' || !key) || protectedArchive(first.key) || protectedArchive(second.key)
                    || new Set(keys).size !== keys.length
                    || typeof accept !== 'function') return false;
                const db = await this.init();
                return await new Promise((resolve, reject) => {
                    const tx = db.transaction(STORE_NAME, 'readwrite', { durability: 'strict' });
                    const store = tx.objectStore(STORE_NAME);
                    let remaining = keys.length, absent = true, written = false;
                    tx.oncomplete = () => resolve(written);
                    tx.onabort = () => reject(tx.error || new Error('Pair insertion aborted'));
                    tx.onerror = () => reject(tx.error || new Error('Pair insertion failed'));
                    for (const key of keys) {
                        const req = store.count(key);
                        req.onsuccess = () => {
                            absent = ((key === TERMINAL_STAGE || key === ADMISSION) ? terminalAbsent(req.result) : req.result === 0) && absent;
                            if (--remaining !== 0 || !absent) return;
                            try {
                                if (accept() !== true) return;
                                store.add(first.value, first.key);
                                store.add(second.value, second.key);
                                written = true;
                            } catch (error) { tx.abort(); reject(error); }
                        };
                    }
                });
            } catch (error) {
                this._lastError = error;
                return false;
            }
        },

        remove: async function(key) {
            if (protectedArchive(key) || key === TERMINAL_STAGE) return false;
            try {
                const db = await this.init();
                return await new Promise((resolve, reject) => {
                    const tx = db.transaction(STORE_NAME, 'readwrite');
                    const store = tx.objectStore(STORE_NAME);
                    let removed = false;
                    inspectHeldBoundary(store, ok => { if (ok) { store.delete(key); removed = true; } });
                    tx.oncomplete = () => resolve(removed);
                    tx.onabort = () => reject(tx.error || new Error('IndexedDB removal aborted'));
                    tx.onerror = () => reject(tx.error || new Error('IndexedDB removal failed'));
                });
            } catch (error) {
                this._available = false;
                this._lastError = error;
                console.warn('IDBStore.remove failed:', error);
                return false;
            }
        },

        // Destructive wipe is not a recovery action. Check the journal and
        // retained archives in the SAME readwrite transaction as the clear.
        clear: async function() {
            try {
                if (window.__eveCoreStartupHold) return false;
                const db = await this.init();
                return await new Promise((resolve, reject) => {
                    const tx = db.transaction(STORE_NAME, 'readwrite', { durability: 'strict' });
                    const store = tx.objectStore(STORE_NAME), key = 'eve.modular.transaction.pending.v1';
                    let written = false;
                    tx.oncomplete = () => resolve(written);
                    tx.onabort = tx.onerror = () => reject(tx.error || new Error('IndexedDB clear failed'));
                    const keys = store.getAllKeys(), journal = store.get(key);
                    journal.onsuccess = () => {
                        try {
                            if (window.__eveCoreStartupHold || keys.result.some(k => typeof k === 'string' &&
                                (k.startsWith('eve.modular.transaction.archive.') || legacyOwnerArchive(k) || k.startsWith('dex-fixture:') || k === 'eve.modular.selection.prepare.v1' || k === 'eve.modular.selection.core.v1' || k === 'eve.modular.selection.knowledge.v1' || k === AUDIO_STAGE || k === TERMINAL_STAGE || k === ADMISSION))) return;
                            if (keys.result.includes(key)) {
                                const v = journal.result;
                                if (!v || v.schema !== 1 || v.kind !== 'clear' || Object.keys(v).length !== 3 ||
                                    typeof v.id !== 'string' || !/^[0-9a-f]{32}$/.test(v.id)) return;
                            } else if (typeof localStorage !== 'undefined' &&
                                localStorage.getItem('eve.modular.transaction.v3-seen') === '1') return;
                            store.clear();
                            written = true;
                        } catch (error) { tx.abort(); reject(error); }
                    };
                });
            } catch (error) {
                this._lastError = error;
                console.warn('IDBStore.clear failed:', error);
                return false;
            }
        },

        keys: async function() {
            try {
                const db = await this.init();
                return await new Promise((resolve, reject) => {
                    const tx = db.transaction(STORE_NAME, 'readonly');
                    const store = tx.objectStore(STORE_NAME);
                    const req = store.getAllKeys();
                    req.onsuccess = () => resolve(Array.isArray(req.result) ? req.result : []);
                    req.onerror = () => reject(req.error);
                });
            } catch (error) {
                this._available = false;
                this._lastError = error;
                console.warn('IDBStore.keys failed:', error);
                return [];
            }
        },

        isAvailable: function() {
            return this._available === true;
        },

        getStatus: function() {
            return {
                available: this._available === true,
                ready: !!this._ready,
                lastError: this._lastError ? String(this._lastError.message || this._lastError) : ''
            };
        }
    };

    // Auto-init to catch errors early
    IDBStore.init().catch(e => console.warn('IndexedDB early init skip:', e));

    window.IDBStore = IDBStore;
})();
