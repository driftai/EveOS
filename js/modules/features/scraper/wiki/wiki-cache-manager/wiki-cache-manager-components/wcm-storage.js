/**
 * Wiki Cache Manager Storage Component
 * Handles cache clearing and storage management operations.
 */
const WikiCacheManagerStorage = {};

/**
 * Initialize the module
 */
WikiCacheManagerStorage.init = function () {
    console.log('WikiCacheManagerStorage initialized');
};

async function clearLegacyCache(key, label, update, render) {
    const saved = await window.EveStorageRuntime?.updateLegacyKnowledge?.(key,update);
    const manager = window.WikiManager;
    if (!saved) {
        manager?._notify?.(`Could not clear ${label}. Please try again.`,'error');
        return false;
    }
    manager?._notify?.(`Cleared ${label}.`,'success');
    manager?.refreshCacheStores?.();
    if (render === 'renderFandomDomainList' && typeof window.updateFandomDomainList === 'function') {
        window.updateFandomDomainList();
    } else {
        manager?.[render]?.(true);
    }
    return true;
}

WikiCacheManagerStorage.clearFandomCache = function (domain) {
    if (typeof window.CacheManager?.clearFandomCache === 'function') return CacheManager.clearFandomCache(domain);
    if (!confirm(`Are you sure you want to clear the cache for ${domain}?`)) return false;
    return clearLegacyCache('wikiDataStore',`cache for ${domain}`,stored => {
        const store = stored ?? {searchResults:{}};
        if (store.searchResults) delete store.searchResults[domain];
        return store;
    },'renderFandomDomainList');
};

WikiCacheManagerStorage.clearWikiCache = function (title) {
    if (typeof window.CacheManager?.clearWikiCache === 'function') return CacheManager.clearWikiCache(title);
    if (!confirm(`Are you sure you want to clear the cache for "${title}"?`)) return false;
    return clearLegacyCache('wikiCacheStore',`cache for "${title}"`,stored => {
        const store = stored ?? {};
        delete store[title];
        if (store.entryResults) delete store.entryResults[title];
        return store;
    },'renderWikiEntryList');
};

WikiCacheManagerStorage.clearAllFandomCaches = function () {
    if (typeof window.CacheManager?.clearAllFandomCaches === 'function') return CacheManager.clearAllFandomCaches();
    return clearLegacyCache('wikiDataStore','all Fandom caches',
        stored => ({...stored,searchResults:{}}),'renderFandomDomainList');
};

WikiCacheManagerStorage.clearAllWikiCaches = function () {
    if (typeof window.CacheManager?.clearAllWikiCaches === 'function') return CacheManager.clearAllWikiCaches();
    return clearLegacyCache('wikiCacheStore','all Wikipedia caches',() => ({}),'renderWikiEntryList');
};

window.WikiCacheManagerStorage = WikiCacheManagerStorage;
