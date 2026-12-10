/**
 * Unified State Store Capture Clone Helpers
 */
window.EveDataStore = window.EveDataStore || {};
window.EveDataStore.CaptureModules = window.EveDataStore.CaptureModules || {};

(function () {
    window.EveDataStore.CaptureModules.createCaptureCloneHelpers = function createCaptureCloneHelpers() {
        const VERSION = 1;
        const KNOWLEDGE_STORAGE_KEYS = Object.freeze([
            'fandomDomains',
            'wikiEntries',
            'wikiCategories',
            'wikiDataStore',
            'wikiCacheStore',
            'apiSearchCachePool',
            'apiSearchPrefs'
        ]);

        function getLibraryStateModule() {
            return window.EveLibrary?.State;
        }

        function getLibraryStorageModule() {
            return window.EveLibrary?.Storage;
        }

        function getLinks() {
            if (typeof window.getLiveLinks === 'function') return window.getLiveLinks();
            return window.eveState?.links || window.links || [];
        }

        function getBookmarkFolders() {
            return window.eveState?.bookmarkFolders || window.bookmarkFolders || {};
        }

        function getQuickPins() {
            return window.eveState?.quickPins || window.quickPins || [];
        }

        function getConfig() {
            if (window.eveState?.config) return window.eveState.config;
            if (typeof config !== 'undefined') return config;
            return window.config || {};
        }

        function cloneLinks() {
            return getLinks().map(entry => ({ ...entry }));
        }

        function cloneConfig() {
            const current = getConfig();
            const cloned = { ...current };
            // Audioflix is captured once as a first-class top-level section below. Keeping a
            // second copy here bloats every backup and can make precedence ambiguous on restore.
            delete cloned.audioflix;
            return cloned;
        }

        // Audioflix (soundboard ports, groups, hotkeys, exposure, volumes) lives at
        // config.audioflix. Capture it as a first-class top-level key so it survives backups,
        // exports, and the various extraction paths instead of riding incidentally on config.
        function cloneAudioflix() {
            try {
                const cfg = getConfig();
                if (!cfg?.audioflix) return null;
                const audioflix = window.EveAudioflixState?.durableSnapshot?.(cfg.audioflix);
                return audioflix || JSON.parse(JSON.stringify(cfg.audioflix));
            } catch (error) {
                return null;
            }
        }

        function structureFromAudioflixCapture(audioflix) {
            return audioflix ? window.EveAudioflixStateRecovery?.captureStructure?.(audioflix) || null : null;
        }

        function cloneAudioflixStructure() {
            return structureFromAudioflixCapture(cloneAudioflix());
        }

        function cloneBookmarkFolders() {
            try {
                return JSON.parse(JSON.stringify(getBookmarkFolders() || {}));
            } catch (error) {
                return {};
            }
        }

        function cloneQuickPins() {
            try {
                return JSON.parse(JSON.stringify(getQuickPins() || []));
            } catch (error) {
                return [];
            }
        }

        function cloneLibraries() {
            const stateModule = getLibraryStateModule();
            if (!stateModule) return {};
            try {
                return JSON.parse(JSON.stringify(stateModule.getAllLibraries()));
            } catch (error) {
                return {};
            }
        }

        function cloneConnections() {
            const apiConnections = window.EveLibrary?.ConnectionsAPI?.getAll?.();
            const connections = Array.isArray(apiConnections) ? apiConnections : (window.EveLibrary?.Connections || []);
            return connections.map(entry => ({ ...entry }));
        }

        function normalizeKnowledgeContextKey(value) {
            const normalized = String(value || '').trim().toLowerCase().replace(/\s+/g, '_');
            return normalized || '__global__';
        }

        function parseKnowledgeStorageKey(storageKey) {
            const rawKey = String(storageKey || '').trim();
            if (!rawKey) return null;

            for (const fieldKey of KNOWLEDGE_STORAGE_KEYS) {
                if (rawKey === fieldKey) {
                    return { contextKey: '__global__', fieldKey };
                }

                const suffix = `_${fieldKey}`;
                if (!rawKey.endsWith(suffix)) continue;

                let contextKey = rawKey.slice(0, -suffix.length);
                if (!contextKey) {
                    return { contextKey: '__global__', fieldKey };
                }

                if ((fieldKey === 'apiSearchCachePool' || fieldKey === 'apiSearchPrefs') && contextKey.startsWith('api_')) {
                    contextKey = contextKey.slice(4);
                }

                return {
                    contextKey: normalizeKnowledgeContextKey(contextKey),
                    fieldKey
                };
            }

            return null;
        }

        function cloneValue(value, fallbackValue) {
            try {
                return JSON.parse(JSON.stringify(value));
            } catch (error) {
                return fallbackValue;
            }
        }

        function cloneKnowledgeState() {
            const scopedStorage = {};
            if (typeof localStorage === 'undefined' || typeof localStorage.length !== 'number') {
                return { scopedStorage };
            }

            for (let index = 0; index < localStorage.length; index += 1) {
                const storageKey = localStorage.key(index);
                const parsed = parseKnowledgeStorageKey(storageKey);
                if (!parsed) continue;

                try {
                    const rawValue = localStorage.getItem(storageKey);
                    if (rawValue == null) continue;
                    const parsedValue = JSON.parse(rawValue);
                    const contextKey = normalizeKnowledgeContextKey(parsed.contextKey);
                    if (!scopedStorage[contextKey]) scopedStorage[contextKey] = {};
                    scopedStorage[contextKey][parsed.fieldKey] = cloneValue(parsedValue, parsedValue);
                } catch (error) {
                    console.warn('[EveDataStore] Skipping invalid knowledge storage key during capture:', storageKey, error);
                }
            }

            return { scopedStorage };
        }

        // Strict review witness: ordinary backups may tolerate malformed keys,
        // but reviewed replacement must not silently omit or merge them.
        function captureKnowledgePersistenceWitness(expected) {
            try {
                const storage = window.localStorage;
                const canonical = value => {
                    if (Array.isArray(value)) return value.map(canonical);
                    if (value && typeof value === 'object') return Object.fromEntries(Object.keys(value).sort().map(k => [k, canonical(value[k])]));
                    return value;
                };
                const encode = value => JSON.stringify(canonical(value));
                if (!expected || typeof expected !== 'object' || Array.isArray(expected) || Object.keys(expected).length !== 1
                    || !expected.scopedStorage || typeof expected.scopedStorage !== 'object' || Array.isArray(expected.scopedStorage)) return null;
                const target = encode(expected);
                function scan() {
                    const buckets = Object.create(null), raw = [], seen = new Set();
                    const length = storage.length;
                    if (!Number.isSafeInteger(length) || length < 0) throw Error('storage unavailable');
                    for (let i = 0; i < length; i++) {
                        const key = storage.key(i);
                        if (typeof key !== 'string' || seen.has(key)) throw Error('storage key drift');
                        seen.add(key);
                        const parsed = parseKnowledgeStorageKey(key);
                        if (!parsed) continue;
                        const { contextKey, fieldKey } = parsed;
                        if (['__proto__', 'constructor', 'prototype'].includes(contextKey)) throw Error('ambiguous context');
                        const bucket = buckets[contextKey] ||= Object.create(null);
                        if (Object.prototype.hasOwnProperty.call(bucket, fieldKey)) throw Error('ambiguous knowledge alias');
                        const value = storage.getItem(key);
                        if (typeof value !== 'string') throw Error('missing storage value');
                        bucket[fieldKey] = JSON.parse(value);
                        raw.push([key, value]);
                    }
                    if (storage.length !== length || encode({ scopedStorage: buckets }) !== target) throw Error('knowledge mismatch');
                    return JSON.stringify(raw.sort((a,b) => a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
                }
                const sealed = scan();
                const current = () => {
                    try { return window.localStorage === storage && encode(expected) === target && scan() === sealed && scan() === sealed; }
                    catch { return false; }
                };
                return current() ? Object.freeze({ current, keysVerified: JSON.parse(sealed).length }) : null;
            } catch { return null; }
        }

        // Exact, detached knowledge replacement plan. Never grants authority or writes.
        function planReviewedKnowledgeReplacement(source, target) {
            try {
                const object = v => v !== null && typeof v === 'object' && !Array.isArray(v);
                const own = (v, k) => Object.prototype.hasOwnProperty.call(v, k);
                const witness = captureKnowledgePersistenceWitness(source);
                if (!witness || !object(target) || Object.keys(target).length !== 1 || !own(target, 'scopedStorage') || !object(target.scopedStorage)) return null;
                const storage = window.localStorage, before = [], after = [], seen = new Set();
                for (let i = 0; i < storage.length; i++) {
                    const key = storage.key(i);
                    if (parseKnowledgeStorageKey(key)) before.push([key, storage.getItem(key)]);
                }
                for (const [context, bucket] of Object.entries(target.scopedStorage)) {
                    if (!object(bucket) || !Object.keys(bucket).length || context !== normalizeKnowledgeContextKey(context) || ['__proto__','constructor','prototype'].includes(context)) return null;
                    for (const [field, value] of Object.entries(bucket)) {
                        if (!KNOWLEDGE_STORAGE_KEYS.includes(field)) return null;
                        const special = field === 'apiSearchCachePool' || field === 'apiSearchPrefs';
                        const key = context === '__global__' ? field : `${special ? 'api_' : ''}${context}_${field}`;
                        const parsed = parseKnowledgeStorageKey(key), raw = JSON.stringify(value);
                        if (parsed?.contextKey !== context || parsed?.fieldKey !== field || seen.has(key) || typeof raw !== 'string') return null;
                        seen.add(key); after.push([key, raw]);
                    }
                }
                const sort = entries => entries.sort((a,b) => a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0);
                if (!witness.current()) return null;
                return JSON.parse(JSON.stringify({ before: sort(before), after: sort(after) }));
            } catch { return null; }
        }

        // Interpret exact raw bytes from the sealed plan. A mixed state can be
        // classified for recovery but is not by itself proof of a staged write.
        function inspectReviewedKnowledgeProgress(plan) {
            const held = reason => ({ ok: false, reason });
            try {
                if (!plan || Object.keys(plan).sort().join(',') !== 'after,before') return held('invalid-plan');
                const parseRows = rows => {
                    if (!Array.isArray(rows)) throw Error('missing rows');
                    const values = new Map(), identities = new Set();
                    for (const row of rows) {
                        if (!Array.isArray(row) || row.length !== 2 || typeof row[0] !== 'string'
                            || typeof row[1] !== 'string' || values.has(row[0])) throw Error('invalid row');
                        const parsed = parseKnowledgeStorageKey(row[0]);
                        if (!parsed || ['__proto__','constructor','prototype'].includes(parsed.contextKey)) throw Error('unowned row');
                        const identity = JSON.stringify([parsed.contextKey,parsed.fieldKey]);
                        if (identities.has(identity)) throw Error('ambiguous alias');
                        JSON.parse(row[1]);
                        identities.add(identity);
                        values.set(row[0],row[1]);
                    }
                    return values;
                };
                const before = parseRows(plan.before), after = parseRows(plan.after);
                const keys = new Set([...before.keys(), ...after.keys()]);
                const layout = new Set();
                for (const key of keys) {
                    const {contextKey,fieldKey} = parseKnowledgeStorageKey(key);
                    const identity = JSON.stringify([contextKey,fieldKey]);
                    if (layout.has(identity)) return held('knowledge-key-remap-held');
                    layout.add(identity);
                }
                const storage = window.localStorage;
                function scan() {
                    const observed = [];
                    const length = storage.length;
                    if (!Number.isSafeInteger(length) || length < 0) throw Error('storage unavailable');
                    for (let i=0; i<length; i++) {
                        const key = storage.key(i);
                        if (typeof key !== 'string') throw Error('storage enumeration changed');
                        if (parseKnowledgeStorageKey(key)) observed.push([key,storage.getItem(key)]);
                    }
                    if (length !== storage.length) throw Error('storage enumeration changed');
                    return [...parseRows(observed)].sort(([a],[b]) => a<b ? -1 : a>b ? 1 : 0);
                }
                const first = scan(), observedRows = new Map(first), wire = JSON.stringify(first);
                const current = () => {
                    try { return window.localStorage === storage && JSON.stringify(scan()) === wire; }
                    catch { return false; }
                };
                if (!current()) return held('knowledge-changed');
                if (first.some(([key]) => !keys.has(key))) return held('foreign-knowledge-key');
                let remainingPuts = 0, remainingDeletes = 0, appliedPuts = 0, appliedDeletes = 0;
                for (const key of keys) {
                    const source = before.get(key), target = after.get(key), observed = observedRows.get(key);
                    if (observed !== source && observed !== target) return held('foreign-knowledge-value');
                    if (source === target) continue;
                    if (target === undefined) {
                        if (observed === target) appliedDeletes++;
                        else remainingDeletes++;
                    } else if (observed === target) appliedPuts++;
                    else remainingPuts++;
                }
                if (remainingPuts && appliedDeletes) return held('knowledge-delete-before-target-write');
                const sourceExact = appliedPuts === 0 && appliedDeletes === 0;
                const destinationExact = remainingPuts === 0 && remainingDeletes === 0;
                const progress = Object.freeze({ sourceExact, destinationExact, appliedPuts, appliedDeletes,
                    remainingPuts, remainingDeletes, keysVerified:observedRows.size });
                return Object.freeze({ ok:true, progress, current });
            } catch { return held('unverified-knowledge-progress'); }
        }

        function filterKnowledgeState(knowledgeState, contexts) {
            const normalizedContexts = new Set(
                (Array.isArray(contexts) ? contexts : [contexts])
                    .map((value) => normalizeKnowledgeContextKey(value))
                    .filter(Boolean)
            );
            const scopedStorage = {};
            const sourceBuckets = knowledgeState?.scopedStorage && typeof knowledgeState.scopedStorage === 'object'
                ? knowledgeState.scopedStorage
                : {};

            Object.entries(sourceBuckets).forEach(([contextKey, bucket]) => {
                const normalizedContext = normalizeKnowledgeContextKey(contextKey);
                if (!normalizedContexts.has(normalizedContext)) return;
                scopedStorage[normalizedContext] = cloneValue(bucket, {});
            });

            return { scopedStorage };
        }

        function captureSections(audioflix) {
            const snapshot = {
                metadata: {
                    version: VERSION,
                    date: new Date().toISOString(),
                    generator: 'EveOS Unified Backup'
                },
                bookmarks: {
                    links: cloneLinks(),
                    config: cloneConfig(),
                    folders: cloneBookmarkFolders(),
                    pins: cloneQuickPins()
                },
                library: {
                    categories: cloneLibraries(),
                    connections: cloneConnections()
                },
                knowledge: cloneKnowledgeState(),
                audioflix
            };
            return snapshot;
        }

        function captureState() {
            const snapshot = captureSections(cloneAudioflix());
            // Derive both backup sections from one detached committed-state capture. A second
            // live capture is unnecessary work and could describe a different revision.
            snapshot.audioflixStructure = structureFromAudioflixCapture(snapshot.audioflix);
            return snapshot;
        }

        // Explicit Store-v2 representation capture. Ordinary backups and sync keep
        // their current contract; this read-only option cannot authorize selection.
        function captureStateSections({ includeDetachedConstellation = false } = {}) {
            const source = getConfig()?.audioflix;
            const projection = window.EveAudioflixState?.durableProjectionForSerialization;
            const audioflix = source && typeof projection === 'function' ? projection(source) : cloneAudioflix();
            // All sources are sealed synchronously; no live aliases escape to the async audit.
            const snapshot = captureSections(audioflix);
            if (includeDetachedConstellation === true) {
                const owner = window.EveConstellationMap?._detached;
                const chains = owner?.previewReviewedDetachedStore?.(window.constellationDetachedChains);
                if (!chains || window.EveConstellationMap?._detached !== owner)
                    throw new Error('Detached Constellation representation held');
                snapshot.metadata.version = 2;
                snapshot.constellationDetachedChains = chains;
            }
            return new Map(Object.entries(snapshot).map(([key, value]) => [key, JSON.stringify(value)]));
        }

        return {
            getLibraryStateModule,
            getLibraryStorageModule,
            getLinks,
            getBookmarkFolders,
            getConfig,
            cloneLinks,
            cloneConfig,
            cloneBookmarkFolders,
            cloneQuickPins,
            cloneConnections,
            KNOWLEDGE_STORAGE_KEYS,
            normalizeKnowledgeContextKey,
            parseKnowledgeStorageKey,
            cloneKnowledgeState,
            captureKnowledgePersistenceWitness,
            planReviewedKnowledgeReplacement,
            inspectReviewedKnowledgeProgress,
            filterKnowledgeState,
            cloneAudioflix,
            cloneAudioflixStructure,
            captureState,
            captureStateSections
        };
    };
})();
