// --- STORAGE RUNTIME BACKEND ---
(function () {
    const runtime = window.EveStorageRuntime = window.EveStorageRuntime || {};
    if (runtime.backendReady) return;

    const cloneStoredValue = runtime.cloneStoredValue || function (value) { return value; };
    const smartCompress = runtime.smartCompress || function (value) {
        return typeof value === 'string' ? value : JSON.stringify(value);
    };
    const smartDecompress = runtime.smartDecompress || function (value, fallback) {
        return value == null ? fallback : value;
    };
    const idbPrefix = String(runtime.EVE_CORE_IDB_PREFIX || 'core_');
    const ownerKeys = runtime.reviewedOwnerKeys = Object.freeze(['eveV22Data','eveV22BookmarkFolders',
        'eveV22QuickPins','eveV22ConstellationDetached','eveV22Config','eveLibraryData','eveLibraryConnections']);

    const coreStorage = runtime.coreStorage || {
        _memoryFallback: Object.create(null),
        _writeQueue: Object.create(null),
        _writeEpoch: 0,
        _idbCheckPromise: null,
        _warnedBackends: new Set(),
        _status: {
            backend: 'pending',
            indexeddbAvailable: null,
            degraded: false,
            reason: ''
        }
    };

    // Bind queued work to the owner present when the operation starts.
    // Active generation credentials require explicit admission.
    let ordinaryIntents = new WeakMap();
    runtime.retireOrdinaryWriteIntents = () => { ordinaryIntents = new WeakMap(); };
    runtime.captureOrdinaryWriteIntent = function (key) {
        if (typeof key !== 'string' || !key || window.EveStorageRuntime !== runtime ||
            window.EveCoreStorage !== coreStorage || window.__eveCoreStartupHold || coreStorage._wipeBusy) return null;
        const intent = Object.freeze({});
        ordinaryIntents.set(intent,{key,db:window.IDBStore});
        return intent;
    };
    runtime.isOrdinaryWriteIntentCurrent = function (intent, key) {
        const captured = ordinaryIntents.get(intent);
        return typeof key === 'string' && captured?.key === key && captured.db === window.IDBStore && window.EveStorageRuntime === runtime &&
            window.EveCoreStorage === coreStorage && !window.__eveCoreStartupHold && !coreStorage._wipeBusy;
    };

    const preparedKeys = ownerKeys.slice(0, 5), preparedWrites = new WeakMap(), preparedJournal = 'eve.modular.transaction.pending.v1';
    runtime.prepareCorePersistence = async function(expected) {
        try {
            const mod = window.EveDataStore?._modularSync, db = window.IDBStore, epoch = ordinaryIntents, revision = mod?.state?.localStateEpoch;
            const captured = coreStorage.captureOwnerPersistence(), wire = runtime.ownerWire;
            if (!captured || !db?.isAvailable?.() || typeof wire !== 'function' || window.__eveCoreDataLoaded !== true) return null;
            const desired = new Map(preparedKeys.map(key => [key,wire(captured[key])])), used = new Set(), acknowledged = new Set();
            const current = () => ordinaryIntents === epoch && db === window.IDBStore
                && runtime === window.EveStorageRuntime && coreStorage === window.EveCoreStorage
                && mod === window.EveDataStore?._modularSync && mod.state.transactionGeneration === expected && mod.state.localStateEpoch === revision
                && !window.__eveCoreStartupHold && !coreStorage._wipeBusy && db.isAvailable();
            const unchanged = () => {
                try { const owner = current() && coreStorage.captureOwnerPersistence(); return !!owner && [...desired].every(([key,json]) => wire(owner[key]) === json); }
                catch { return false; }
            };
            if (preparedKeys.some(key => coreStorage._writeQueue[key] || Object.hasOwn(coreStorage._memoryFallback,key)
                || localStorage.getItem(key) !== null)) return null;
            const record = await mod?.prepareCoreRestoreIntent(expected,unchanged);
            if (!record) return null;
            const matches = row => row?.schema === 1 && row.kind === 'restore-prepared' && Object.keys(row).length === 5
                && row.id === record.id && row.expected === expected && row.wire === record.wire;
            const verify = async () => {
                const held = {ok:false,settlementAuthorized:false};
                try {
                    if (acknowledged.size !== desired.size || !unchanged()) return held;
                    const values = await db.readSelectionCoreSnapshot();
                    if (!unchanged() || !values?.[preparedJournal]?.present || !matches(values[preparedJournal].value)) return held;
                    for (const [key,json] of desired) {
                        const disk = values[coreStorage._idbKey(key)];
                        if (!disk?.present || wire(disk.value) !== json || coreStorage._writeQueue[key]
                            || Object.hasOwn(coreStorage._memoryFallback,key) || localStorage.getItem(key) !== null) return held;
                    }
                    const theme = coreStorage.getThemeBootConfig(JSON.parse(desired.get(runtime.EVE_CONFIG_KEY)));
                    if (localStorage.getItem(runtime.EVE_THEME_BOOT_KEY) !== smartCompress(theme)) return held;
                    return {ok:true,id:record.id,keysVerified:desired.size,settlementAuthorized:false};
                } catch { return held; }
            };
            return Object.freeze({id:record.id,verify,save:async key => {
                try {
                    if (!desired.has(key) || used.has(key) || !unchanged()) return false;
                    const json = desired.get(key), token = Object.freeze({});
                    used.add(key);
                    preparedWrites.set(token,{ db, matches, key:coreStorage._idbKey(key), json, unchanged, state:'issued' });
                    if (!await coreStorage.saveJson(key,JSON.parse(json),{preparedIntent:token})) return false;
                    acknowledged.add(key);
                    return true;
                } catch { return false; }
            }});
        } catch { return null; }
    };
    runtime.claimPreparedCoreWrite = (token,key,value,pending) => {
        const row = preparedWrites.get(token);
        if (!row || row.state !== 'issued' || key !== row.key || !row.unchanged() || !row.matches(pending)
            || runtime.ownerWire(value) !== row.json) return false;
        row.state = 'claimed';
        return () => {
            if (row.state !== 'claimed') return false;
            row.state = 'acknowledged';
            return true;
        };
    };
    runtime.finishPreparedCoreWrite = async (db,token,key) => {
        const row = preparedWrites.get(token);
        if (row?.state !== 'acknowledged' || row.db !== db || row.key !== key) return false;
        row.state = 'settled';
        const mirror = () => key !== coreStorage._idbKey(runtime.EVE_CONFIG_KEY) ||
            (localStorage.setItem(runtime.EVE_THEME_BOOT_KEY,smartCompress(coreStorage.getThemeBootConfig(JSON.parse(row.json)))),true);
        return withOrdinaryLocalGuard(mirror,{acknowledgedDb:db,mode:'shared',wait:true,preparedAck:async () => {
            const view = await db.readPair(preparedJournal,key);
            return row.unchanged() && view?.[preparedJournal]?.present && row.matches(view[preparedJournal].value)
                && view?.[key]?.present && runtime.ownerWire(view[key].value) === row.json;
        }});
    };
    async function withOrdinaryLocalGuard(task, { acknowledgedDb, mode = 'exclusive', wait = false, requireLock = false, intent, intentKey, preparedAck } = {}) {
        const intentCurrent = () => intent === undefined || runtime.isOrdinaryWriteIntentCurrent(intent, intentKey);
        const held = reason => { if (!window.__eveCoreStartupHold) window.__eveCoreStartupHold = {reason}; return false; };
        const fence = () => localStorage.getItem('eve.modular.transaction.v3-seen') === '1';
        const run = async () => {
            if (window.__eveCoreStartupHold || coreStorage._wipeBusy || !intentCurrent()) return false;
            const db = window.IDBStore, seen = fence();
            if (acknowledgedDb && acknowledgedDb !== db) return held('acknowledged-indexeddb-owner-changed');
            if (preparedAck) return await preparedAck() === true && !window.__eveCoreStartupHold && task();
            const legacyFile = !seen && location.protocol === 'file:' && typeof indexedDB === 'undefined';
            if (acknowledgedDb || (!legacyFile && (window.__eveCoreAdmissionObserved || seen || db?.isAvailable?.()))) {
                if (typeof db?.inspectSelectionStartup !== 'function') return held('fallback-admission-unavailable');
                let timer, result;
                try { result = await Promise.race([db.inspectSelectionStartup(), new Promise(resolve => {
                    timer = setTimeout(() => resolve({ok:false,reason:'fallback-admission-timeout'}),5000);
                })]); } finally { clearTimeout(timer); }
                if (result?.reason === 'restore-prepared') return false;
                if (db !== window.IDBStore || result?.ok !== true || ((seen || fence()) && result.reason === 'journal-absent'))
                    return held(result?.ok ? 'fallback-admission-changed' : result?.reason || 'fallback-admission-unverified');
            }
            if (window.__eveCoreStartupHold || coreStorage._wipeBusy || !intentCurrent() || (!seen && fence())) return false;
            return task();
        };
        try {
            if (typeof navigator !== 'undefined' && typeof navigator.locks?.request === 'function') {
                const controller = wait && typeof AbortController === 'function' ? new AbortController() : null;
                const timeout = controller ? setTimeout(() => controller.abort(),5000) : null;
                const options = wait ? {mode,...(controller ? {signal:controller.signal} : {})} : {mode,ifAvailable:true};
                try {
                    return await navigator.locks.request('eve.modular.selection-resolution.v1',options,lock=>{
                        clearTimeout(timeout);
                        return lock ? run() : false;
                    });
                } finally { clearTimeout(timeout); }
            }
            if (fence() || acknowledgedDb) return held('fallback-selection-lock-unavailable');
            return requireLock ? false : await run();
        } catch (error) { return error?.name === 'AbortError' ? false : held('fallback-admission-unverified'); }
    }
    runtime.withOrdinaryFallbackGuard = (task, intent, intentKey) => withOrdinaryLocalGuard(task, { intent, intentKey });
    runtime.withQueuedOrdinaryFallbackGuard = (task, requireLock = false) => withOrdinaryLocalGuard(task, { wait:true, requireLock });
    runtime.withOrdinaryLocalMirrorGuard = task => withOrdinaryLocalGuard(task, { mode:'shared' });

    // Raw pre-Store knowledge buckets have no authority after Store migration.
    const legacyKnowledgeKeys = new Set(['wikiCacheStore','wikiDataStore','wikiEntries','fandomDomains']);
    runtime.updateLegacyKnowledge = async function (key, update, physicalKey = key) {
        if (!legacyKnowledgeKeys.has(key) || typeof navigator === 'undefined' ||
            typeof navigator.locks?.request !== 'function' || typeof physicalKey !== 'string' ||
            (physicalKey !== key && !physicalKey.endsWith('_'+key))) return false;
        const intent = runtime.captureOrdinaryWriteIntent(physicalKey);
        const migrated = () => localStorage.getItem('eve.modular.transaction.v3-seen') === '1';
        if (!intent) return false;
        try {
            if (migrated()) return false;
            const previous = localStorage.getItem(physicalKey);
            const decoded = physicalKey === key ? previous : smartDecompress(previous,null);
            if (decoded === null && previous !== null) return false;
            const value = update(JSON.parse(decoded));
            if (value === undefined) return false;
            const next = physicalKey === key ? JSON.stringify(value) : smartCompress(value);
            if (next === undefined) return false;
            return await withOrdinaryLocalGuard(() => {
                if (migrated() || localStorage.getItem(physicalKey) !== previous) return false;
                if (next !== previous) localStorage.setItem(physicalKey,next);
                return true;
            },{intent,intentKey:physicalKey,wait:true});
        } catch (error) {
            console.warn('Legacy knowledge write held:',key,error);
            return false;
        }
    };
    runtime.withAcknowledgedLocalGuard = (db, task, intent, intentKey) => withOrdinaryLocalGuard(task, { acknowledgedDb:db, mode:'shared', wait:true, intent, intentKey });

    Object.assign(coreStorage, {
        // The legacy selection facade has no AudioFlix owner. Publish all seven
        // keys together after capturing their exact predecessor, under its private lease.
        flushReviewedLegacyOwners: async function (expected, pending, lease, stillCurrent) {
            const held = reason => ({ok:false,reason});
            const sync = window.EveDataStore?._modularSync, db = window.IDBStore;
            const wire = JSON.stringify(expected), journal = 'eve.modular.transaction.pending.v1';
            const pendingWire = JSON.stringify(pending), epoch = this._writeEpoch;
            const current = () => !window.EveAudioflixState && !this._wipeBusy
                && sync === window.EveDataStore?._modularSync && db === window.IDBStore && db?.isAvailable?.() === true
                && sync?.isReviewedSelectionLeaseCurrent?.(lease,pending.id,lease.generation) === true
                && this._writeEpoch === epoch && stillCurrent() === true
                && JSON.stringify(this.captureOwnerPersistence()) === wire
                && ownerKeys.every(key => !this._writeQueue[key] && !Object.hasOwn(this._memoryFallback,key)
                    && localStorage.getItem(key) === null);
            try {
                if (lease?.decision !== 'persist-legacy-reviewed-owners' || pending?.kind !== 'selection'
                    || typeof stillCurrent !== 'function' || !expected || Object.keys(expected).length !== ownerKeys.length
                    || !ownerKeys.every(key => Object.hasOwn(expected,key)) || !current()) return held('legacy-owner-lease-held');
                const prefix = 'eve.modular.selection.legacy-owner-archive.v1.', archiveKey = prefix+pending.id;
                const stages = ['prepare','core','knowledge','audio','terminal'].map(k => 'eve.modular.selection.'+k+'.v1');
                const keys = ownerKeys.map(key => this._idbKey(key));
                const [previous, archive, allKeys] = await Promise.all([
                    Promise.all(keys.map(key => db.get(key))), db.get(archiveKey), db.keys()
                ]);
                if (!current() || previous.some(value => value === undefined) || stages.some(key => allKeys.includes(key))) {
                    return held('legacy-owner-source-held');
                }
                const target = JSON.parse(wire);
                if (archive !== undefined) {
                    if (archive?.schema !== 1 || archive.id !== pending.id || archive.generation !== lease.generation
                        || archive.targetFingerprint !== pending.targetFingerprint) return held('legacy-owner-archive-held');
                } else {
                    if (allKeys.includes(archiveKey) || allKeys.filter(key => String(key).startsWith(prefix)).length >= 8) {
                        return held('legacy-owner-archive-capacity');
                    }
                    const copies = keys.map((key,index) => {
                        const original = JSON.stringify(previous[index]);
                        return { key, value:target[ownerKeys[index]], accept:value => JSON.stringify(value) === original };
                    });
                    const saved = await db.setIf(archiveKey, {schema:1,id:pending.id,generation:lease.generation,
                        targetFingerprint:pending.targetFingerprint,source:Object.fromEntries(ownerKeys.map((key,index) => [key,previous[index]]))},
                    value => value === undefined && current(), {
                        insertOnly:true, absentKeys:stages, companions:copies, legacyOwnerLease:lease,
                        witnesses:[{key:journal,accept:value => JSON.stringify(value) === pendingWire}]
                    });
                    if (!saved) return held('legacy-owner-transaction-held');
                }
                if (!current() || JSON.stringify(await db.get(journal)) !== pendingWire) return held('legacy-owner-journal-changed');
                const verified = await this.verifyOwnerPersistence(target);
                return verified.ok && current() ? verified : held('legacy-owner-readback-held');
            } catch { return held('legacy-owner-unavailable'); }
        },

        _finishAcknowledgedJson: function (storageKey, cleanupLocalKeys, mirrorLocalKey, mirrorValue, pruneRatio, stillCurrent) {
            this._setStatus({ backend:'indexeddb', indexeddbAvailable:true, degraded:false, reason:'' });
            // Status listeners and mirror quota recovery can run synchronously.
            if (stillCurrent && !stillCurrent()) return false;
            if (!stillCurrent) delete this._memoryFallback[storageKey];
            if (mirrorLocalKey) this._writeLocalJson(mirrorLocalKey, mirrorValue, pruneRatio);
            if (stillCurrent && !stillCurrent()) return false;
            if (stillCurrent) delete this._memoryFallback[storageKey];
            this._removeLocalKeys(cleanupLocalKeys.filter(key => key && key !== mirrorLocalKey));
            return true;
        },

        _idbKey: function (key) {
            return `${idbPrefix}${String(key || '').trim()}`;
        },

        _emitStatus: function () {
            window.dispatchEvent(new CustomEvent('eve:storage-backend', {
                detail: { ...this._status }
            }));
        },

        _setStatus: function (patch) {
            const nextStatus = {
                ...this._status,
                ...(patch && typeof patch === 'object' ? patch : {})
            };
            const changed = JSON.stringify(nextStatus) !== JSON.stringify(this._status);
            this._status = nextStatus;
            if (changed) {
                this._emitStatus();
            }
            return { ...this._status };
        },

        _warnFallback: function (backend, reason) {
            const warningKey = `${backend}:${reason || ''}`;
            if (this._warnedBackends.has(warningKey)) return;
            this._warnedBackends.add(warningKey);

            const message = backend === 'memory'
                ? 'Persistent storage is unavailable. Changes will only survive for this session.'
                : 'IndexedDB is unavailable. EveOS is using localStorage fallback mode.';

            console.warn(`Core Storage: ${message}`, reason || '');
            if (typeof window.showToast === 'function') {
                window.showToast(message, 'warning');
            }
        },

        canUseIndexedDb: async function () {
            if (window.IDBStore && typeof window.IDBStore.isAvailable === 'function' && window.IDBStore.isAvailable()) {
                this._setStatus({
                    backend: 'indexeddb',
                    indexeddbAvailable: true,
                    degraded: false,
                    reason: ''
                });
                return true;
            }

            if (this._status.indexeddbAvailable === false) {
                return false;
            }

            if (!window.IDBStore || typeof window.IDBStore.init !== 'function') {
                this._setStatus({
                    backend: 'localstorage',
                    indexeddbAvailable: false,
                    degraded: true,
                    reason: 'IndexedDB wrapper unavailable'
                });
                this._warnFallback('localstorage', 'IndexedDB wrapper unavailable');
                return false;
            }

            if (!this._idbCheckPromise) {
                this._idbCheckPromise = Promise.resolve()
                    .then(() => window.IDBStore.init())
                    .then(() => {
                        this._setStatus({
                            backend: 'indexeddb',
                            indexeddbAvailable: true,
                            degraded: false,
                            reason: ''
                        });
                        return true;
                    })
                    .catch((error) => {
                        this._setStatus({
                            backend: 'localstorage',
                            indexeddbAvailable: false,
                            degraded: true,
                            reason: String(error?.message || error || 'IndexedDB init failed')
                        });
                        this._warnFallback('localstorage', error?.message || error);
                        return false;
                    })
                    .finally(() => {
                        this._idbCheckPromise = null;
                    });
            }

            return await this._idbCheckPromise;
        },

        getStatus: function () {
            return { ...this._status };
        },

        _removeLocalKeys: function (keys) {
            if ((window.__eveCoreStartupHold || this._wipeBusy)) return false;
            (Array.isArray(keys) ? keys : []).forEach(function (key) {
                if (!key) return;
                try {
                    localStorage.removeItem(key);
                } catch (error) {
                    console.warn(`Core Storage: Failed to remove legacy key [${key}]`, error);
                }
            });
        },

        _writeLocalRaw: function (key, serializedValue, pruneRatio = 0.5) {
            if ((window.__eveCoreStartupHold || this._wipeBusy)) return false;
            try {
                localStorage.setItem(key, serializedValue);
                return true;
            } catch (error) {
                if (error && (error.name === 'QuotaExceededError' || error.name === 'NS_ERROR_DOM_QUOTA_REACHED' || error.code === 22)) {
                    console.warn(`Core Storage: Quota exceeded for [${key}]. Attempting emergency prune...`);
                    if (window.CCMaintenance && typeof window.CCMaintenance.emergencyPrune === 'function') {
                        if ((window.__eveCoreStartupHold || this._wipeBusy)) return false;
                        window.CCMaintenance.emergencyPrune(pruneRatio);
                        if ((window.__eveCoreStartupHold || this._wipeBusy)) return false;
                        try {
                            localStorage.setItem(key, serializedValue);
                            return true;
                        } catch (retryError) {
                            console.error(`Core Storage: Final localStorage write failure for [${key}]`, retryError);
                        }
                    }
                } else {
                    console.error(`Core Storage: Failed localStorage write for [${key}]`, error);
                }
                return false;
            }
        },

        _writeLocalJson: function (key, value, pruneRatio = 0.5) {
            return this._writeLocalRaw(key, smartCompress(value), pruneRatio);
        },

        _writeLocalText: function (key, value, pruneRatio = 0.1) {
            return this._writeLocalRaw(key, smartCompress(String(value || '')), pruneRatio);
        },

        _readLocalJson: function (key, defaultValue) {
            try {
                const raw = localStorage.getItem(key);
                if (raw == null) return cloneStoredValue(defaultValue);
                const decoded = smartDecompress(raw, null);
                if (decoded == null) return cloneStoredValue(defaultValue);
                return JSON.parse(decoded);
            } catch (error) {
                console.warn(`Core Storage: Failed to read local JSON key [${key}]`, error);
                return cloneStoredValue(defaultValue);
            }
        },

        _enqueueWrite: function (key, task) {
            const queueKey = String(key || 'core');
            const previous = this._writeQueue[queueKey] || Promise.resolve();
            this._writeEpoch += 1;
            const next = previous.catch(() => null).then(() => (window.__eveCoreStartupHold || this._wipeBusy) ? false : task());
            const clean = () => {
                if (this._writeQueue[queueKey] === settled) delete this._writeQueue[queueKey];
            };
            // The queue owns a non-rejecting completion witness; callers still
            // receive the original result/rejection. Compare the actual owner.
            const settled = next.then(clean, clean);
            this._writeQueue[queueKey] = settled;
            return next;
        }
    });

    runtime.coreStorage = coreStorage;
    runtime.backendReady = true;
    window.EveCoreStorage = coreStorage;
})();
