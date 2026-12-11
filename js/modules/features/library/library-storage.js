/**
 * Library Storage Module for Eve OS
 * Handles localStorage persistence and backup management
 * Adapted from MegaBase storage-manager.js
 */
window.EveLibrary = window.EveLibrary || {};

(function () {
    const State = window.EveLibrary.State;
    const Ratings = window.EveLibrary.Ratings;
    const STORAGE_KEY = 'eveLibraryData';
    const BACKUP_KEY = 'eveLibraryBackups';
    const maxBackups = 5;

    let backups = [];
    let libraryStateRevision = 0;
    let libraryLoadGeneration = 0;
    let libraryHydrated = false;
    let libraryLoadPromise = null;
    let backupLoads = 0, backupLoadEpoch = 0;

    function getCoreStorage() {
        return window.EveCoreStorage || window.EveStorageRuntime?.coreStorage || null;
    }

    function readLegacyJson(key, fallback) {
        try {
            const stored = localStorage.getItem(key);
            if (!stored) return fallback;
            return JSON.parse(stored);
        } catch (error) {
            return fallback;
        }
    }

    async function persistJson(key, value, options = {}) {
        if (window.__eveCoreStartupHold) return false;
        const storage = getCoreStorage();
        if (storage && typeof storage.saveJson === 'function') {
            return storage.saveJson(key, value, {
                localFallbackKey: key,
                cleanupLocalKeys: [key],
                ...options
            }).catch((error) => {
                console.error(`Failed to persist ${key}:`, error);
                return false;
            });
        }

        if (options.preparedIntent !== undefined) return false;
        try {
            const serialized = JSON.stringify(value);
            const write = () => { localStorage.setItem(key, serialized); return true; };
            const guard = window.EveStorageRuntime?.withOrdinaryLocalMirrorGuard;
            if (guard) return await guard(write);
            if (window.__eveCoreAdmissionObserved || window.IDBStore?.isAvailable?.()) return false;
            return localStorage.getItem('eve.modular.transaction.v3-seen') !== '1' && write();
        } catch (error) {
            console.error(`Failed to persist ${key}:`, error);
            return false;
        }
    }

    function hydrateJson(key, fallback, applyValue) {
        const storage = getCoreStorage();
        if (!storage || typeof storage.loadJson !== 'function') {
            return Promise.resolve(fallback);
        }

        return storage.loadJson(key, fallback, { legacyKeys: [key] })
            .then((value) => {
                if (typeof applyValue === 'function') {
                    applyValue(value);
                }
                return value;
            })
            .catch((error) => {
                console.error(`Failed to hydrate ${key}:`, error);
                return fallback;
            });
    }

    function migrateLibraryDataStructure(rawData, ratingOptions) {
        if (!rawData || typeof rawData !== 'object') return {};
        const migrated = JSON.parse(JSON.stringify(rawData));
        Object.values(migrated).forEach(category => {
            if (!category || typeof category !== 'object') return;
            if (!Array.isArray(category.entries)) category.entries = [];
            category.entries.forEach(entry => {
                if (!entry || typeof entry !== 'object') return;
                if (Ratings?.applyDerivedRatings) {
                    Ratings.applyDerivedRatings(entry, ratingOptions);
                } else {
                    entry.apiRatings = entry.apiRatings || {};
                    entry.derivedRatings = entry.derivedRatings || {};
                }
            });
        });
        return migrated;
    }

    // Detached persistence proposal using the reviewed destination's rating settings.
    // Never fall back to the current config or the legacy ratings shim for review.
    function previewReviewedLibraryPersistence(raw, destinationConfig) {
        try {
            if (!destinationConfig || typeof destinationConfig !== 'object' || Array.isArray(destinationConfig)
                || typeof Ratings?.applyDerivedRatings !== 'function' || typeof Ratings?.getSettings !== 'function'
                || window.EveLibrary.Ratings !== Ratings) return null;
            const configWire = JSON.stringify(destinationConfig, (key, value) => {
                if (['__proto__', 'prototype', 'constructor'].includes(key) || value === undefined
                    || ['function', 'symbol', 'bigint'].includes(typeof value)
                    || (typeof value === 'number' && !Number.isFinite(value))) throw Error('invalid destination config');
                return value;
            });
            const cfg = JSON.parse(configWire);
            const proposal = State.previewReviewedLibraryBuckets(raw);
            if (!proposal) return null;
            const persistence = migrateLibraryDataStructure(proposal.persistence, { settings: Ratings.getSettings(cfg) });
            return { persistence, pruned: proposal.pruned };
        } catch { return null; }
    }

    function applyLibraryData(rawData) {
        const data = migrateLibraryDataStructure(rawData);
        State.setAllLibraries(data);
        // Invalidate entry index after library data changes
        if (window.EveLibrary.ConnectionsCore?.invalidateEntryIndex) {
            window.EveLibrary.ConnectionsCore.invalidateEntryIndex();
        }
        return data;
    }

    function loadLibrary(options = {}) {
        const opts = options && typeof options === 'object' ? options : {};
        if (opts.initialOnly && (libraryHydrated || libraryStateRevision > 0)) {
            return Promise.resolve(State.getAllLibraries());
        }
        if (!opts.force && libraryLoadPromise) return libraryLoadPromise;

        const loadGeneration = ++libraryLoadGeneration;
        const revisionAtStart = libraryStateRevision;
        const legacyData = readLegacyJson(STORAGE_KEY, {});
        if (legacyData && typeof legacyData === 'object') {
            try {
                applyLibraryData(legacyData);
            } catch (e) {
                console.error('Failed to load legacy library data:', e);
            }
        }
        const loadPromise = hydrateJson(STORAGE_KEY, legacyData, (persistedData) => {
            if (loadGeneration !== libraryLoadGeneration || revisionAtStart !== libraryStateRevision) return;
            if (!persistedData || typeof persistedData !== 'object') return;
            applyLibraryData(persistedData);
        }).then(() => State.getAllLibraries()).finally(() => {
            libraryHydrated = true;
            if (libraryLoadPromise === loadPromise) libraryLoadPromise = null;
        });
        libraryLoadPromise = loadPromise;
        void loadBackups();
        return loadPromise;
    }

    function saveLibrary(options = {}) {
        if (window.__eveCoreStartupHold) return Promise.resolve(false);
        libraryStateRevision += 1;
        if (typeof State.pruneEmptyTransientLibraries === 'function') {
            State.pruneEmptyTransientLibraries();
        }
        const data = migrateLibraryDataStructure(State.getAllLibraries());
        State.setAllLibraries(data);
        // Invalidate entry index after library data changes
        if (window.EveLibrary.ConnectionsCore?.invalidateEntryIndex) {
            window.EveLibrary.ConnectionsCore.invalidateEntryIndex();
        }
        window.dispatchEvent(new CustomEvent('eve:state-mutated', { detail: { source: 'library-save' } }));
        const persisted = persistJson(STORAGE_KEY, data);
        if (!options.skipBackup) createBackup(data);
        return persisted;
    }

    function loadBackups() {
        const legacyBackups = readLegacyJson(BACKUP_KEY, []);
        backups = Array.isArray(legacyBackups) ? legacyBackups : [];
        backupLoads++; backupLoadEpoch++;
        return hydrateJson(BACKUP_KEY, backups, (persistedBackups) => {
            backups = Array.isArray(persistedBackups) ? persistedBackups : [];
        }).finally(() => { backupLoads--; });
    }

    function saveBackups() {
        return persistJson(BACKUP_KEY, backups);
    }

    function createBackup(sourceData) {
        if (window.__eveCoreStartupHold) return;
        const backup = {
            timestamp: new Date().toISOString(),
            data: JSON.stringify(sourceData || State.getAllLibraries())
        };
        backups.push(backup);
        if (backups.length > maxBackups) {
            backups.shift();
        }
        void saveBackups();
    }

    function getBackups() { return backups; }

    function restoreBackup(index) {
        if (window.__eveCoreStartupHold) return false;
        const backup = backups[index];
        if (backup) {
            try {
                const data = JSON.parse(backup.data);
                State.setAllLibraries(data);
                saveLibrary();
                return true;
            } catch (e) {
                console.error('Failed to restore backup:', e);
                return false;
            }
        }
        return false;
    }

    function exportCategoryLibrary(categoryName) {
        const lib = State.getCategoryLibrary(categoryName);
        const dataStr = JSON.stringify(lib, null, 2);
        const blob = new Blob([dataStr], { type: 'application/json' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `library-${categoryName.replace(/[^a-zA-Z0-9]/g, '_')}.json`;
        a.click();
        URL.revokeObjectURL(url);
    }

    function importCategoryLibrary(categoryName, file, callback) {
        if (window.__eveCoreStartupHold) { if (callback) callback(false, "Recovery held"); return; }
        if (!file) return;
        const reader = new FileReader();
        reader.onload = function (evt) {
            if (window.__eveCoreStartupHold) { if (callback) callback(false, "Recovery held"); return; }
            try {
                let data = JSON.parse(evt.target.result);

                // Handle Legacy Format: Array wrapper
                if (Array.isArray(data) && data.length > 0 && (data[0].graphicNovels || data[0].films || data[0].novels)) {
                    data = data[0];
                }

                // Handle Legacy Format: Global Object with type keys (graphicNovels, films, novels)
                // We need to decide which entries to import based on the current Category's dataType
                const currentLib = State.getCategoryLibrary(categoryName);
                const targetType = currentLib.dataType || 'graphicNovels';

                if (!data.entries && (data.graphicNovels || data.films || data.novels)) {
                    // It's a legacy file. Extract the relevant section.
                    const legacyEntries = data[targetType];

                    if (!legacyEntries) {
                        throw new Error(`Legacy file does not contain data for type: ${targetType}`);
                    }

                    // Convert legacy entries to new format if needed (currently compatible, just ensure ID)
                    const convertedEntries = legacyEntries.map(e => ({
                        ...e,
                        id: e.id || Date.now() + Math.random().toString(36).substr(2, 9),
                        // Legacy used 'readStatus' boolean, new uses 'status' string. 
                        // If status is missing but readStatus exists, map it? 
                        // The user's snippet has "status": "Reading", so it seems compatible.
                        favorite: e.favorite || false
                    }));

                    data = {
                        dataType: targetType,
                        entries: convertedEntries
                    };
                }

                // Standard Format Check
                if (typeof data !== 'object' || !Array.isArray(data.entries)) {
                    throw new Error('Invalid library data structure. Expected { entries: [] } or valid legacy format.');
                }

                // Merge or Replace? 
                // The prompt implies "import", which usually might mean Replace or Merge. 
                // The current implementation was replace (SetCategoryLibrary).
                // Let's stick to Replace for "Import Library" matching standard behavior, 
                // OR arguably "Add to library". 
                // MegaBase implementation: "State.setLibrary(newData)" -> Replace.


                State.setCategoryLibrary(categoryName, data);
                saveLibrary();
                if (window.EveLibrary.UI && typeof window.EveLibrary.UI.refreshLibrary === 'function') {
                    window.EveLibrary.UI.refreshLibrary(categoryName);
                }
                if (callback) callback(true);
            } catch (error) {
                console.error('Import error:', error);
                if (callback) callback(false, error.message);
            }
        };
        reader.readAsText(file);
    }

    // Observe pending loads and their generations without hydrating or cancelling.
    function captureTerminalLibraryQuiet() {
        const owner = window.EveLibrary.Storage, rev = libraryStateRevision, gen = libraryLoadGeneration, epoch = backupLoadEpoch;
        const current = () => window.EveLibrary.Storage === owner && window.EveLibrary.State === State
            && !libraryLoadPromise && backupLoads === 0 && libraryStateRevision === rev
            && libraryLoadGeneration === gen && backupLoadEpoch === epoch;
        return current() ? current : null;
    }

    // Prepared restore has no permission to normalize live state, emit a save,
    // create backups, or enroll Connections. Only a canonical source may enter.
    function capturePreparedLibraryPersistence() {
        const quiet = captureTerminalLibraryQuiet(), dbOwner = getCoreStorage();
        const runtime = window.EveStorageRuntime, wire = runtime?.ownerWire;
        if (!quiet || !dbOwner || typeof wire !== 'function') return null;
        try {
            const raw = State.getAllLibraries(), config = window.eveState?.config;
            const reviewed = previewReviewedLibraryPersistence(raw,config);
            if (!reviewed || reviewed.pruned.length !== 0 || wire(raw) !== wire(reviewed.persistence)) return null;
            const json = wire(reviewed.persistence);
            const current = () => {
                try { return quiet() && getCoreStorage() === dbOwner && window.EveStorageRuntime === runtime
                    && window.EveLibrary.Ratings === Ratings && wire(State.getAllLibraries()) === json; }
                catch { return false; }
            };
            return Object.freeze({key:STORAGE_KEY,json,current,persist:token => current()
                ? persistJson(STORAGE_KEY,JSON.parse(json),{preparedIntent:token}) : Promise.resolve(false)});
        } catch { return null; }
    }

    window.EveLibrary.Storage = {
        captureTerminalLibraryQuiet,
        capturePreparedLibraryPersistence,
        loadLibrary,
        saveLibrary,
        previewReviewedLibraryPersistence,
        getBackups,
        restoreBackup,
        exportCategoryLibrary,
        importCategoryLibrary
    };
})();
