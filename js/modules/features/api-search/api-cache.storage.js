window.EveOS = window.EveOS || {};
window.EveOS.API = window.EveOS.API || {};

(function (api) {
    const rt = api.CacheRuntime = api.CacheRuntime || {};
    if (rt.storageReady || !rt.sharedReady) return;

    function storageManager() {
        const manager = window.StorageManager;
        return manager && typeof manager.setCategoryContext === 'function' ? manager : null;
    }

    // The existing heavy-delete API captures its context synchronously before awaiting IDB.
    // Restore immediately so an unrelated async operation or category switch cannot be overwritten.
    function deleteHeavyScoped(manager, key, category) {
        const previous = manager.categoryContext;
        manager.setCategoryContext(category);
        try {
            return manager.deleteHeavyData(key);
        } finally {
            manager.setCategoryContext(previous);
        }
    }

    async function loadScopedValue(key, defaultValue, categoryName) {
        const manager = storageManager();
        const normalizedCategory = rt.normalizeCategoryName(categoryName);
        const fullKey = manager && typeof manager._getPrefixedKey === 'function'
            ? manager._getPrefixedKey(key, normalizedCategory)
            : `${normalizedCategory}_${key}`;

        if (manager && typeof manager.loadHeavyData === 'function' && key === rt.CACHE_KEY) {
            const value = await manager.loadHeavyData(key, defaultValue, normalizedCategory);
            if (value !== undefined && value !== null && value !== defaultValue) {
                console.log(`API Cache: Loaded [${fullKey}] from IDB`);
                return value;
            }
        }

        if (manager && typeof manager.loadData === 'function') {
            const value = manager.loadData(key, undefined, normalizedCategory);
            if (value) {
                console.log(`API Cache: Loaded [${fullKey}] from StorageManager`);
                return value;
            }
        }

        try {
            const raw = localStorage.getItem(fullKey);
            if (raw) {
                console.log(`API Cache: Loaded [${fullKey}] from localStorage fallback`);
                return JSON.parse(raw);
            }
        } catch (error) {
            console.warn(`API Cache: Failed to load [${fullKey}] from localStorage`, error);
        }

        return defaultValue;
    }

    async function saveScopedValue(key, value, categoryName) {
        const manager = storageManager();
        const normalizedCategory = rt.normalizeCategoryName(categoryName);
        const fullKey = manager && typeof manager._getPrefixedKey === 'function'
            ? manager._getPrefixedKey(key, normalizedCategory)
            : `${normalizedCategory}_${key}`;

        if (manager && typeof manager.saveHeavyData === 'function' && key === rt.CACHE_KEY) {
            const ok = await manager.saveHeavyData(key, value, normalizedCategory);
            if (ok) console.log(`API Cache: Saved [${fullKey}] to IDB`);
            return ok;
        }

        if (manager && typeof manager.saveData === 'function') {
            const ok = manager.saveData(key, value, normalizedCategory);
            if (ok) console.log(`API Cache: Saved [${fullKey}] to StorageManager`);
            return ok;
        }

        console.warn(`API Cache: No storage manager available to save [${key}]. Falling back to localStorage.`);
        try {
            localStorage.setItem(fullKey, JSON.stringify(value));
            return true;
        } catch (error) {
            console.warn(`API Cache: Failed to save [${fullKey}] to localStorage`, error);
            return false;
        }
    }

    async function deleteScopedValue(key, categoryName) {
        const manager = storageManager();
        const normalizedCategory = rt.normalizeCategoryName(categoryName);
        if (manager && typeof manager.deleteHeavyData === 'function' && key === rt.CACHE_KEY) {
            return await deleteHeavyScoped(manager, key, normalizedCategory);
        }
        if (manager && typeof manager.deleteData === 'function') {
            return manager.deleteData(key, normalizedCategory);
        }

        try {
            localStorage.removeItem(rt.fallbackStorageKey(key, normalizedCategory));
            return true;
        } catch (error) {
            console.warn('API Cache: Failed to delete scoped value', key, error);
            return false;
        }
    }

    const clearingPools = new Map();

    async function loadPool(categoryName) {
        const normalized = rt.normalizeCategoryName(categoryName);
        const clearing = clearingPools.get(normalized);
        if (clearing) {
            await clearing;
            return loadPool(normalized);
        }
        if (rt._memoryPools[normalized]) {
            const pool = rt._memoryPools[normalized];
            rt.prunePool(pool);
            return pool;
        }

        if (!rt._poolLoadPromises[normalized]) {
            const ownedLoad = loadScopedValue(rt.CACHE_KEY, { queries: {}, order: [] }, normalized)
                .then(function (raw) {
                    // A clear may have detached this read while its storage request was pending.
                    if (rt._poolLoadPromises[normalized] !== ownedLoad) return loadPool(normalized);
                    const pool = rt.ensurePoolShape(raw);
                    rt.prunePool(pool);
                    rt._memoryPools[normalized] = pool;
                    return pool;
                })
                .finally(function () {
                    if (rt._poolLoadPromises[normalized] === ownedLoad) delete rt._poolLoadPromises[normalized];
                });
            rt._poolLoadPromises[normalized] = ownedLoad;
        }

        return await rt._poolLoadPromises[normalized];
    }

    async function ensurePoolLoaded(categoryName) {
        if (!categoryName) return;
        const normalized = rt.normalizeCategoryName(categoryName);
        if (rt._memoryPools[normalized]) return rt._memoryPools[normalized];
        return await loadPool(categoryName);
    }

    async function savePool(pool, categoryName) {
        const normalized = rt.normalizeCategoryName(categoryName);
        const nextPool = rt.prunePool(rt.ensurePoolShape(pool));
        rt._memoryPools[normalized] = nextPool;
        return await saveScopedValue(rt.CACHE_KEY, nextPool, categoryName);
    }

    async function loadPrefs(categoryName) {
        const stored = await loadScopedValue(rt.PREFS_KEY, {}, categoryName);
        return {
            liveResults: stored?.liveResults === true,
            hybridResults: stored?.hybridResults !== false,
            ttlMs: Number(stored?.ttlMs) > 0 ? Number(stored.ttlMs) : rt.DEFAULT_TTL_MS,
            openMode: stored?.openMode === 'newtab' ? 'newtab' : 'popup'
        };
    }

    async function savePrefs(nextPrefs, categoryName) {
        const normalizedCategory = rt.normalizeCategoryName(categoryName);
        const previousWrite = rt._prefsWrites[normalizedCategory] || Promise.resolve();
        const nextWrite = previousWrite
            .catch(function () { return null; })
            .then(async function () {
                const currentPrefs = await loadPrefs(categoryName);
                const incomingPrefs = nextPrefs && typeof nextPrefs === 'object' ? { ...nextPrefs } : {};
                if (typeof incomingPrefs.hybridSearch === 'boolean' && typeof incomingPrefs.hybridResults !== 'boolean') {
                    incomingPrefs.hybridResults = incomingPrefs.hybridSearch;
                }
                const merged = {
                    ...currentPrefs,
                    ...incomingPrefs
                };
                if (!(Number(merged.ttlMs) > 0)) {
                    merged.ttlMs = rt.DEFAULT_TTL_MS;
                }
                merged.liveResults = merged.liveResults === true;
                merged.hybridResults = merged.hybridResults !== false;
                merged.openMode = merged.openMode === 'newtab' ? 'newtab' : 'popup';
                await saveScopedValue(rt.PREFS_KEY, merged, categoryName);
                return merged;
            });

        const ownedWrite = nextWrite.finally(function () {
            if (rt._prefsWrites[normalizedCategory] === ownedWrite) {
                delete rt._prefsWrites[normalizedCategory];
            }
        });
        rt._prefsWrites[normalizedCategory] = ownedWrite;
        return await ownedWrite;
    }

    async function clearAll(categoryName) {
        const normalized = rt.normalizeCategoryName(categoryName);
        if (clearingPools.has(normalized)) return clearingPools.get(normalized);
        delete rt._memoryPools[normalized];
        delete rt._poolLoadPromises[normalized];
        const ownedClear = (async function () {
            await deleteScopedValue(rt.CACHE_KEY, normalized);
            await deleteScopedValue(rt.PREFS_KEY, normalized);
            return true;
        })().finally(function () {
            if (clearingPools.get(normalized) === ownedClear) clearingPools.delete(normalized);
        });
        clearingPools.set(normalized, ownedClear);
        return ownedClear;
    }

    Object.assign(rt, {
        loadScopedValue,
        saveScopedValue,
        deleteScopedValue,
        loadPool,
        ensurePoolLoaded,
        savePool,
        loadPrefs,
        savePrefs,
        clearAll
    });

    rt.storageReady = true;
})(window.EveOS.API);
