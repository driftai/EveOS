// --- STORAGE RUNTIME IO ---
(function () {
    const runtime = window.EveStorageRuntime = window.EveStorageRuntime || {};
    if (runtime.ioReady) return;

    const coreStorage = runtime.coreStorage;
    if (!coreStorage) return;

    const cloneStoredValue = runtime.cloneStoredValue || function (value) { return value; };
    const themeBootKey = String(runtime.EVE_THEME_BOOT_KEY || 'eveV22ThemeBoot');

    function hasStoredContent(value) {
        if (Array.isArray(value)) return value.length > 0;
        if (value && typeof value === 'object') return Object.keys(value).length > 0;
        return value !== undefined && value !== null && String(value || '').trim() !== '';
    }

    function readFirstLegacyJson(legacyKeys, defaultValue) {
        for (const key of legacyKeys) {
            if (!key) continue;
            try {
                const raw = localStorage.getItem(key);
                if (raw === null) continue;
                const decoded = runtime.smartDecompress(raw, null);
                if (typeof decoded === 'string') return {key, raw, value:JSON.parse(decoded)};
            } catch { /* Unreadable or malformed copies must not become migration inputs. */ }
        }
        return {value:cloneStoredValue(defaultValue)};
    }

    // Migrate only the observed predecessor. A refused compare never writes
    // to the fallback or retires its source. Unread alternative copies stay put.
    function migrateLegacyRecord(storage, storageKey, legacy, db, predecessor, options = {}) {
        const physical = storage._idbKey(storageKey), intent = runtime.captureOrdinaryWriteIntent(physical);
        const current = () => window.IDBStore === db && runtime.isOrdinaryWriteIntentCurrent(intent,physical)
            && localStorage.getItem(legacy.key) === legacy.raw;
        const same = value => value === undefined || predecessor === undefined
            ? value === predecessor : ownerWire(value) === ownerWire(predecessor);
        return storage._enqueueWrite(storageKey, async () => {
            if (window.__eveCoreStartupAdmissionRequired && !window.__eveCoreDataLoaded
                && (typeof window.EveCoreStartupAdmission !== 'function' || !await window.EveCoreStartupAdmission())) return false;
            if (!current() || !await db.setIf(physical,legacy.value,value=>current()&&same(value),
                {requireSelectionAdmission:true})) return false;
            return runtime.withAcknowledgedLocalGuard(db, () => current() && storage._finishAcknowledgedJson(
                storageKey,[legacy.key],options.mirrorLocalKey,options.mirrorValue,options.mirrorPruneRatio || 0.1,current),intent,physical);
        }).catch(() => false);
    }

    // Exact JSON structure, with ordered arrays and unordered object keys.
    // Reject unsupported values rather than silently dropping them.
    function ownerWire(value) {
        if (value === null || typeof value === 'string' || typeof value === 'boolean') return JSON.stringify(value);
        if (typeof value === 'number' && Number.isFinite(value)) return JSON.stringify(value);
        if (Array.isArray(value)) {
            if (Object.keys(value).length !== value.length || Array.from(value.keys()).some(i => !Object.hasOwn(value, i))) throw Error('invalid-array');
            return '[' + value.map(ownerWire).join(',') + ']';
        }
        if (value && Object.prototype.toString.call(value) === '[object Object]') {
            return '{' + Object.keys(value).sort().map(k => JSON.stringify(k) + ':' + ownerWire(value[k])).join(',') + '}';
        }
        throw Error('invalid-value');
    }
    const ownerKeys = runtime.reviewedOwnerKeys;

    Object.assign(coreStorage, {
        saveJson: async function (key, value, options = {}) {
            const storageKey = String(key || '').trim();
            if (!storageKey || window.__eveCoreStartupHold || this._wipeBusy) return false;

            const cleanupLocalKeys = Array.isArray(options.cleanupLocalKeys) && options.cleanupLocalKeys.length
                ? options.cleanupLocalKeys.slice()
                : [options.localFallbackKey || storageKey];
            const mirrorLocalKey = String(options.mirrorLocalKey || '').trim() || null;
            const mirrorValue = cloneStoredValue(options.mirrorValue);
            const localFallbackKey = String(options.localFallbackKey || storageKey).trim();

            const intentKey = this._idbKey(storageKey), intent = Object.prototype.hasOwnProperty.call(options, 'ordinaryIntent')
                ? options.ordinaryIntent : runtime.captureOrdinaryWriteIntent(intentKey);
            if (!runtime.isOrdinaryWriteIntentCurrent(intent, intentKey)) return false;
            // skipClone is the existing detached-owner contract; other callers snapshot at enqueue.
            const clonedValue = options.skipClone ? value : cloneStoredValue(value);
            return await this._enqueueWrite(storageKey, async () => {
                if (!runtime.isOrdinaryWriteIntentCurrent(intent, intentKey)) return false;
                // Critical scripts may request migration before the loader reaches admission.
                if (window.__eveCoreStartupAdmissionRequired && !window.__eveCoreDataLoaded
                    && (typeof window.EveCoreStartupAdmission !== 'function' || !await window.EveCoreStartupAdmission())) return false;
                const canUseIdb = await this.canUseIndexedDb();
                if (window.__eveCoreStartupHold) return false;

                if (canUseIdb) {
                    try {
                        const db = window.IDBStore;
                        const saved = await db.set(intentKey, clonedValue, { requireSelectionAdmission: typeof db.inspectSelectionStartup === 'function' || window.__eveCoreAdmissionObserved === true, ordinaryIntent:intent });
                        if (saved !== false) {
                            return await runtime.withAcknowledgedLocalGuard(db, () => this._finishAcknowledgedJson(
                                storageKey, cleanupLocalKeys, mirrorLocalKey, mirrorValue, options.mirrorPruneRatio || 0.1), intent, intentKey);
                        }
                    } catch (error) {
                        this._setStatus({
                            backend: 'localstorage',
                            indexeddbAvailable: false,
                            degraded: true,
                            reason: String(error?.message || error || 'IndexedDB write failed')
                        });
                        this._warnFallback('localstorage', error?.message || error);
                    }
                }

                if (window.__eveCoreStartupHold) return false;
                return await runtime.withOrdinaryFallbackGuard(() => {
                    const wroteFallback = this._writeLocalJson(localFallbackKey, clonedValue, options.localPruneRatio || 0.5);
                    if (mirrorLocalKey && mirrorLocalKey !== localFallbackKey) {
                        this._writeLocalJson(mirrorLocalKey, mirrorValue, options.mirrorPruneRatio || 0.1);
                    }

                    if (wroteFallback) {
                        this._setStatus({
                            backend: 'localstorage',
                            indexeddbAvailable: false,
                            degraded: true,
                            reason: this._status.reason || 'IndexedDB unavailable'
                        });
                        this._warnFallback('localstorage', this._status.reason);
                        return true;
                    }

                    if (window.__eveCoreStartupHold) return false;
                    this._memoryFallback[storageKey] = clonedValue;
                    this._setStatus({
                        backend: 'memory',
                        indexeddbAvailable: false,
                        degraded: true,
                        reason: 'Persistent storage unavailable'
                    });
                    this._warnFallback('memory', 'Persistent storage unavailable');
                    return false;
                }, intent, intentKey);
            });
        },

        // A read-only witness for a caller-supplied complete owner snapshot.
        // Never migrate, write, flush, or infer success from fallback reads.
        // This is not a cross-tab write lock or an atomic Store settlement.
        verifyOwnerPersistence: async function (expected) {
            const held = reason => ({ ok: false, reason });
            try {
                if (!expected || Object.keys(expected).length !== ownerKeys.length ||
                    !ownerKeys.every(k => Object.hasOwn(expected, k))) return held('incomplete-owner-snapshot');
                const wires = ownerKeys.map(k => ownerWire(expected[k]));
                const epoch = this._writeEpoch;
                const available = () => window.IDBStore?.isAvailable?.() === true &&
                    this._status.backend === 'indexeddb' && this._status.degraded === false;
                const quiet = () => epoch === this._writeEpoch && ownerKeys.every(k => !this._writeQueue[k]);
                const noFallback = () => ownerKeys.every(k => !Object.hasOwn(this._memoryFallback,k) && localStorage.getItem(k) === null);
                if (!available()) return held('indexeddb-unavailable');
                if (!quiet()) return held('owner-write-pending');
                if (!noFallback()) return held('owner-fallback-present');
                // Two raw passes detect observable readback divergence. A local
                // enqueue during the interval invalidates the witness even if
                // the final bytes happen to match. Nonparticipating tabs remain
                // outside this guarantee.
                for (let pass = 0; pass < 2; pass++) {
                    const values = await Promise.all(ownerKeys.map(k => window.IDBStore.get(this._idbKey(k))));
                    if (!available() || !quiet() || !noFallback()) return held('owner-witness-changed');
                    if (values.some((v,i) => v === undefined || ownerWire(v) !== wires[i])) return held('owner-readback-mismatch');
                }
                return { ok: true, keysVerified: ownerKeys.length, passes: 2 };
            } catch { return held('owner-witness-unavailable'); }
        },

        // Capture the actual owner projection, not values read from storage.
        // This is a detached seven-key witness, not a complete Store export.
        captureOwnerPersistence: function () {
            try {
                const core = buildCoreStateSnapshot(), lib = window.EveLibrary;
                const value = { eveV22Data: core.links, eveV22BookmarkFolders: core.bookmarkFolders,
                    eveV22QuickPins: core.quickPins, eveV22ConstellationDetached: core.constellationDetachedChains,
                    eveV22Config: durableConfigSnapshot(config || {}), eveLibraryData: lib.State.getAllLibraries(),
                    eveLibraryConnections: lib.ConnectionsCore.getAll() };
                return JSON.parse(ownerWire(value));
            } catch { return null; }
        },

        // Flush existing owners rather than writing around their queues. Never
        // apply, infer a target, retry automatically, or clear a recovery record.
        flushOwnerPersistence: async function (expected) {
            const held = reason => ({ ok: false, reason });
            try {
                if (!expected || Object.keys(expected).length !== ownerKeys.length ||
                    !ownerKeys.every(k => Object.hasOwn(expected, k))) return held('incomplete-owner-snapshot');
                const wire = ownerWire(expected), sealed = JSON.parse(wire);
                const same = () => ownerWire(this.captureOwnerPersistence()) === wire;
                const lib = window.EveLibrary;
                if (this._ownerFlushBusy || !same() || this._status.backend !== 'indexeddb' ||
                    this._status.degraded !== false || window.IDBStore?.isAvailable?.() !== true ||
                    typeof saveData !== 'function' || typeof saveConfig !== 'function' ||
                    typeof lib?.Storage?.saveLibrary !== 'function' ||
                    typeof lib?.ConnectionsCore?.saveConnections !== 'function') return held('owner-flush-precondition');
                this._ownerFlushBusy = true;
                try {
                    const actions = [() => saveData({ immediate: true, skipRender: true, skipSuggestions: true,
                        source: 'reviewed-owner-flush', meta: { skipEditHistory: true } }),
                        () => saveConfig({ immediate: true, source: 'reviewed-owner-flush', meta: { skipEditHistory: true } }),
                        () => lib.Storage.saveLibrary({ skipBackup: true }),
                        () => lib.ConnectionsCore.saveConnections({ immediate: true })];
                    const results = await Promise.allSettled(actions.map(async action => action()));
                    if (results.some(r => r.status !== 'fulfilled' || r.value !== true)) return held('owner-flush-unacknowledged');
                    if (!same() || _saveDataTimer || _saveConfigTimer) return held('owner-live-state-changed');
                    const witness = await this.verifyOwnerPersistence(sealed);
                    if (witness.ok !== true || !same() || _saveDataTimer || _saveConfigTimer) return held('owner-flush-unverified');
                    return { ok: true, keysVerified: 7, passes: 2, requiresSettlement: true };
                } finally { this._ownerFlushBusy = false; }
            } catch { return held('owner-flush-unavailable'); }
        },

        // Read-only prospective hydration; never consult legacy or memory fallbacks.
        previewReviewedTerminalCore: async function(expected) {
            return typeof runtime.inspectTerminalCore === 'function'
                ? runtime.inspectTerminalCore(expected, ownerWire)
                : {ok:false,reason:'terminal-inspector-unavailable',writeAuthorized:false,settlementAuthorized:false};
        },

        loadJson: async function (key, defaultValue, options = {}) {
            const storageKey = String(key || '').trim();
            if (!storageKey) return cloneStoredValue(defaultValue);
            const legacyKeys = Array.isArray(options.legacyKeys) && options.legacyKeys.length
                ? options.legacyKeys.slice()
                : [options.localFallbackKey || storageKey];

            if (Object.prototype.hasOwnProperty.call(this._memoryFallback, storageKey)) {
                return cloneStoredValue(this._memoryFallback[storageKey]);
            }

            const canUseIdb = await this.canUseIndexedDb();
            let db, predecessor;
            if (canUseIdb) {
                try {
                    const owner = window.IDBStore;
                    predecessor = await owner.get(this._idbKey(storageKey));
                    db = owner;
                    if (predecessor !== undefined && !(options.preferNonEmptyLegacy && !hasStoredContent(predecessor)))
                        return cloneStoredValue(predecessor);
                } catch (error) {
                    this._setStatus({
                        backend: 'localstorage',
                        indexeddbAvailable: false,
                        degraded: true,
                        reason: String(error?.message || error || 'IndexedDB read failed')
                    });
                    this._warnFallback('localstorage', error?.message || error);
                }
            }

            const legacy = readFirstLegacyJson(legacyKeys, defaultValue);
            if (predecessor !== undefined && !(legacy.key && hasStoredContent(legacy.value)))
                return cloneStoredValue(predecessor);
            if (legacy.key) {
                if (db && options.migrateLegacy !== false) {
                    void migrateLegacyRecord(this,storageKey,legacy,db,predecessor,options);
                } else if (!canUseIdb) {
                    this._setStatus({
                        backend: 'localstorage',
                        indexeddbAvailable: false,
                        degraded: true,
                        reason: this._status.reason || 'IndexedDB unavailable'
                    });
                }
            }
            return cloneStoredValue(legacy.value);
        },

        saveText: async function (key, value, options = {}) {
            const storageKey = String(key || '').trim();
            if (!storageKey || window.__eveCoreStartupHold || this._wipeBusy) return false;

            const intentKey = this._idbKey(storageKey), intent = Object.hasOwn(options,'ordinaryIntent')
                ? options.ordinaryIntent : runtime.captureOrdinaryWriteIntent(intentKey);
            if (!runtime.isOrdinaryWriteIntentCurrent(intent,intentKey)) return false;
            const textValue = String(value || ''), localFallbackKey = String(options.localFallbackKey || storageKey).trim();
            return await this._enqueueWrite(storageKey, async () => {
                if (!runtime.isOrdinaryWriteIntentCurrent(intent, intentKey)) return false;
                // Critical scripts may request migration before the loader reaches admission.
                if (window.__eveCoreStartupAdmissionRequired && !window.__eveCoreDataLoaded
                    && (typeof window.EveCoreStartupAdmission !== 'function' || !await window.EveCoreStartupAdmission())) return false;
                const canUseIdb = await this.canUseIndexedDb();
                if (window.__eveCoreStartupHold) return false;

                if (canUseIdb) {
                    try {
                        const db = window.IDBStore;
                        const saved = await db.set(intentKey, textValue, { requireSelectionAdmission: typeof db.inspectSelectionStartup === 'function' || window.__eveCoreAdmissionObserved === true, ordinaryIntent:intent });
                        if (saved !== false) {
                            return await runtime.withAcknowledgedLocalGuard(db, () => {
                                delete this._memoryFallback[storageKey];
                                this._removeLocalKeys([localFallbackKey]);
                                return true;
                            }, intent, intentKey);
                        }
                    } catch (error) {
                        this._setStatus({
                            backend: 'localstorage',
                            indexeddbAvailable: false,
                            degraded: true,
                            reason: String(error?.message || error || 'IndexedDB write failed')
                        });
                        this._warnFallback('localstorage', error?.message || error);
                    }
                }

                if (window.__eveCoreStartupHold) return false;
                return await runtime.withOrdinaryFallbackGuard(() => {
                    if (this._writeLocalText(localFallbackKey, textValue, options.localPruneRatio || 0.1)) {
                        this._setStatus({
                            backend: 'localstorage',
                            indexeddbAvailable: false,
                            degraded: true,
                            reason: this._status.reason || 'IndexedDB unavailable'
                        });
                        this._warnFallback('localstorage', this._status.reason);
                        return true;
                    }

                    if (window.__eveCoreStartupHold) return false;
                    this._memoryFallback[storageKey] = textValue;
                    this._setStatus({
                        backend: 'memory',
                        indexeddbAvailable: false,
                        degraded: true,
                        reason: 'Persistent storage unavailable'
                    });
                    this._warnFallback('memory', 'Persistent storage unavailable');
                    return false;
                }, intent, intentKey);
            });
        },

        loadText: async function (key, defaultValue = '', options = {}) {
            const storageKey = String(key || '').trim();
            const fallback = String(defaultValue || '');
            if (!storageKey) return fallback;

            if (Object.prototype.hasOwnProperty.call(this._memoryFallback, storageKey)) {
                return String(this._memoryFallback[storageKey] || '');
            }

            const canUseIdb = await this.canUseIndexedDb();
            let db;
            if (canUseIdb) {
                try {
                    const owner = window.IDBStore;
                    const value = await owner.get(this._idbKey(storageKey));
                    if (value !== undefined) {
                        return String(value || '');
                    }
                    db = owner;
                } catch (error) {
                    this._setStatus({
                        backend: 'localstorage',
                        indexeddbAvailable: false,
                        degraded: true,
                        reason: String(error?.message || error || 'IndexedDB read failed')
                    });
                    this._warnFallback('localstorage', error?.message || error);
                }
            }

            const legacyKey = String(options.localFallbackKey || storageKey).trim();
            try {
                const raw = localStorage.getItem(legacyKey);
                if (raw === null) return fallback;
                const value = runtime.smartDecompress(raw, null);
                if (typeof value !== 'string') return fallback;
                if (db && options.migrateLegacy !== false) {
                    void migrateLegacyRecord(this,storageKey,{key:legacyKey,raw,value},db,undefined);
                } else if (!canUseIdb) {
                    this._setStatus({
                        backend: 'localstorage',
                        indexeddbAvailable: false,
                        degraded: true,
                        reason: this._status.reason || 'IndexedDB unavailable'
                    });
                }
                return value;
            } catch { return fallback; }
        },

        getThemeBootConfig: function (nextConfig) {
            const configValue = nextConfig && typeof nextConfig === 'object' ? nextConfig : {};
            return {
                theme: configValue.theme || 'dark',
                accent: configValue.accent || '',
                background: configValue.background || '',
                bgColor: configValue.bgColor || '',
                cardColor: configValue.cardColor || '',
                popupColor: configValue.popupColor || ''
            };
        },

        syncThemeBootConfig: function (nextConfig) {
            const mirror = this.getThemeBootConfig(nextConfig), intent = runtime.captureOrdinaryWriteIntent(themeBootKey);
            return runtime.withOrdinaryFallbackGuard(() => this._writeLocalJson(themeBootKey, mirror, 0.05), intent, themeBootKey);
        },

        clearAll: async function () {
            if (window.__eveCoreStartupHold || this._wipeBusy || Object.keys(this._writeQueue).length) return false;
            const db = window.IDBStore;
            const current = () => window.IDBStore === db && window.EveCoreStorage === this && window.EveStorageRuntime === runtime && !window.__eveCoreStartupHold;
            this._wipeBusy = true;
            try {
                if (typeof window.EveCoreStartupAdmission !== 'function' || !await window.EveCoreStartupAdmission()
                    || !current() || Object.keys(this._writeQueue).length) return false;
                if (location.protocol === 'file:' && typeof indexedDB === 'undefined') {
                    // Admission already verified the unfenced legacy-only case.
                } else if (typeof db?.clear !== 'function' || !await db.clear()) return false;
                runtime.retireOrdinaryWriteIntents();
                if (!current()) return false;
                this._writeEpoch += 1;
                this._memoryFallback = Object.create(null);
                return true;
            } catch (error) {
                console.warn('Core Storage: Failed to clear IndexedDB store', error);
                return false;
            } finally { this._wipeBusy = false; }
        }
    });

    runtime.ioReady = true;
    window.EveCoreStorage = coreStorage;
})();
