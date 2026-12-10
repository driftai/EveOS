/**
 * Storage Manager Module (Facade)
 * Handles all localStorage operations
 * 
 * Delegates to:
 * - SMWiki: Wiki-specific storage operations
 * 
 * @version 1.1.0-facade
 */
const StorageManager = {
    categoryContext: null
};

StorageManager.version = '1.1.0-facade';

/**
 * Storage keys used in localStorage
 */
StorageManager.KEYS = {
    FANDOM_DOMAINS: 'fandomDomains',
    WIKI_ENTRIES: 'wikiEntries',
    WIKI_CATEGORIES: 'wikiCategories',
    WIKI_DATA_STORE: 'wikiDataStore',
    WIKI_CACHE_STORE: 'wikiCacheStore'
};

/**
 * Set the current category context for storage
 */
StorageManager._contextPrefix = function (context) {
    return String(context == null ? 'global' : context).toLowerCase().replace(/\s+/g, '_');
};

StorageManager.setCategoryContext = function (context) {
    // Assign unconditionally when the value differs at all: getScopedStorageValue compares the
    // context case-SENSITIVELY, so normalising what we store here would silently move it onto its
    // manual-prefix branch. Only the logging is suppressed.
    const changed = this._contextPrefix(this.categoryContext) !== this._contextPrefix(context);
    if (context !== this.categoryContext) this.categoryContext = context;
    // Scoped reads/writes push a context and pop it back around every single cache operation, so a
    // single search logged this hundreds of times -- enough console traffic to visibly slow the page
    // and bury every other message. Only a real change of storage prefix is worth a line.
    if (changed) console.log(`StorageManager: Context set to [${context}]`);
};

/**
 * Get the prefixed key based on current context
 */
StorageManager._getPrefixedKey = function (key, contextOverride = null) {
    const context = contextOverride || this.categoryContext || 'global';
    const normalized = context.toLowerCase().replace(/\s+/g, '_');
    return `${normalized}_${key}`;
};

StorageManager.isManagedKnowledgeKey = function (physicalKey) {
    const field = physicalKey.slice(physicalKey.lastIndexOf('_') + 1);
    const fields = window.EveDataStore?.KNOWLEDGE_STORAGE_KEYS;
    return fields ? fields.includes(field) : Object.values(StorageManager.KEYS).includes(field)
        || field === 'apiSearchCachePool' || field === 'apiSearchPrefs';
};

StorageManager._emitCacheMutation = function (action, key, context = null, backend = 'localstorage') {
    if (typeof window.dispatchEvent !== 'function' || typeof CustomEvent !== 'function') return;
    const sourceKey = String(key || '').trim();
    window.dispatchEvent(new CustomEvent('eve:cache-mutated', {
        detail: {
            action: String(action || '').trim() || 'write',
            key: sourceKey,
            context: context || this.categoryContext || null,
            prefixedKey: this._getPrefixedKey(sourceKey, context),
            backend: backend,
            at: Date.now()
        }
    }));
};

StorageManager.getCacheHygieneReport = function (keys = []) {
    const trackedKeys = new Set((Array.isArray(keys) ? keys : []).map(function (key) {
        return String(key || '').trim();
    }).filter(Boolean));
    const buckets = {};
    try {
        for (let i = 0; i < localStorage.length; i += 1) {
            const storageKey = localStorage.key(i);
            if (!storageKey) continue;
            const suffix = storageKey.includes('_') ? storageKey.slice(storageKey.lastIndexOf('_') + 1) : storageKey;
            if (trackedKeys.size && !trackedKeys.has(suffix)) continue;
            if (!buckets[suffix]) buckets[suffix] = [];
            buckets[suffix].push(storageKey);
        }
    } catch (error) {
        console.warn('StorageManager: Failed to build cache hygiene report.', error);
    }
    return {
        trackedKeys: Array.from(trackedKeys),
        buckets
    };
};

/**
 * Initialize the storage manager
 */
StorageManager.init = function () {
    console.log('Initializing StorageManager');
    // Ensure LZString is available globally if needed, but we check per call
    try {
        localStorage.setItem('sm_test', 'test');
        localStorage.removeItem('sm_test');
        
        // Restore last context from storage if available
        const lastContext = localStorage.getItem('eve_current_category_context');
        if (lastContext) {
            this.categoryContext = lastContext;
            window.currentCategoryCtx = lastContext;
            console.log(`StorageManager: Restored last context [${lastContext}]`);
        }
    } catch (e) {
        console.error('LocalStorage is not available:', e);
    }

    if (window.SMWiki && typeof SMWiki.init === 'function') {
        SMWiki.init();
        SMWiki._initialized = true;
    }

    this._initialized = true;
    return this;
};

// Core operations
StorageManager.get = function (key, defaultValue) {
    return this.loadData(key, defaultValue);
};

StorageManager.set = function (key, value) {
    return this.saveData(key, value);
};

StorageManager.remove = function (key) {
    return this.deleteData(key);
};

/**
 * [NEW] Smart Compression Helpers
 */
StorageManager._smartCompress = function (data) {
    if (typeof LZString === 'undefined' || !data) return typeof data === 'string' ? data : JSON.stringify(data);
    const json = typeof data === 'string' ? data : JSON.stringify(data);
    if (json.length < 1024) return json;
    try {
        const compressed = LZString.compressToUTF16(json);
        const packed = '_LZ_' + compressed;
        
        if (packed.length < json.length) {
            const savings = Math.round((1 - packed.length / json.length) * 100);
            console.log(`Storage: Compressed [${savings}% saved] from ${(json.length / 1024).toFixed(1)}KB to ${(packed.length / 1024).toFixed(1)}KB.`);
            return packed;
        }
    } catch (e) {
        console.warn('StorageManager: Compression failed:', e);
        return json;
    }
    return json;
};

StorageManager._smartDecompress = function (str, fallback = null) {
    if (typeof str !== 'string' || !str || !str.startsWith('_LZ_')) return str;
    if (typeof LZString === 'undefined') {
        console.warn('StorageManager: LZString missing during decompression attempt.');
        return fallback;
    }
    try {
        const decompressed = LZString.decompressFromUTF16(str.slice(4));
        return decompressed || fallback;
    } catch (e) {
        console.warn('StorageManager: Decompression failed:', e);
        return fallback;
    }
};

StorageManager.saveData = function (key, data, context = null) {
    const prefixedKey = this._getPrefixedKey(key, context);
    const stringifiedData = this._smartCompress(data);
    
    try {
        localStorage.setItem(prefixedKey, stringifiedData);
        this._emitCacheMutation('write', key, context, 'localstorage');
        return true;
    } catch (error) {
        if (error.name === 'QuotaExceededError' || error.name === 'NS_ERROR_DOM_QUOTA_REACHED' || error.code === 22) {
            console.warn(`StorageManager: Quota exceeded for ${prefixedKey}. Attempting emergency prune and retry...`);
            
            if (window.CCMaintenance && typeof CCMaintenance.emergencyPrune === 'function') {
                window.CCMaintenance.emergencyPrune(0.5); // Clear 50%
                
                // Retry once
                try {
                    localStorage.setItem(prefixedKey, stringifiedData);
                    console.log(`StorageManager: Successfully saved ${prefixedKey} after emergency prune.`);
                    this._emitCacheMutation('write', key, context, 'localstorage');
                    return true;
                } catch (retryError) {
                    console.error(`StorageManager: Final save failure after prune for ${prefixedKey}:`, retryError);
                }
            }
        }
        
        console.error(`Error saving data to localStorage (${prefixedKey}):`, error);
        return false;
    }
};

/** Wait briefly for the deferred IndexedDB wrapper. */
StorageManager._waitForIndexedDb = async function () {
    if (!window.IDBStore) {
        await new Promise(function (resolve) {
            let elapsed = 0;
            const timer = setInterval(function () {
                elapsed += 50;
                if (window.IDBStore || elapsed >= 5000) {
                    clearInterval(timer);
                    resolve();
                }
            }, 50);
        });
    }
    return window.IDBStore;
};

// Managed knowledge writes keep the original owner through delayed startup,
// the durable transaction, and settlement of the local predecessor.
StorageManager._mutateHeavyData = async function(key, data, context, removal) {
    context = context || this.categoryContext || 'global';
    const prefixedKey = this._getPrefixedKey(key, context);
    const managed = this.isManagedKnowledgeKey(prefixedKey);
    const originalRuntime = window.EveStorageRuntime;
    try {
        const intent = managed ? originalRuntime?.captureOrdinaryWriteIntent?.(prefixedKey) : undefined;
        if (managed && !intent) return false;
        if (managed && !removal && data !== undefined) {
            data = typeof structuredClone === 'function' ? structuredClone(data) : JSON.parse(JSON.stringify(data));
        }
        const options = intent ? {ordinaryIntent:intent} : undefined;
        const previous = localStorage.getItem(prefixedKey);
        const db = await this._waitForIndexedDb();
        const runtime = window.EveStorageRuntime;
        if (managed && (runtime !== originalRuntime || !runtime.isOrdinaryWriteIntentCurrent(intent,prefixedKey))) return false;
        if (!db) return await runtime?.withOrdinaryFallbackGuard?.(() => {
            if (window.IDBStore || localStorage.getItem(prefixedKey) !== previous) return false;
            return removal ? this.deleteData(key,context) : this.saveData(key,data,context);
        },intent,prefixedKey) === true;
        const committed = removal ? await db.remove(prefixedKey,options) : await db.set(prefixedKey,data,options);
        if (committed !== true) return false;
        return await runtime?.withAcknowledgedLocalGuard?.(db, () => {
            if (localStorage.getItem(prefixedKey) !== previous) return false;
            if (removal) return this.deleteData(key,context,{backend:'indexeddb'});
            localStorage.removeItem(prefixedKey);
            this._emitCacheMutation('write',key,context,'indexeddb');
            return true;
        },intent,prefixedKey) === true;
    } catch (error) {
        console.warn(`StorageManager (IDB): Save held for ${key}`, error);
        return false;
    }
};

StorageManager.saveHeavyData = function(key,data,context = null) {
    return this._mutateHeavyData(key,data,context,false);
};

/** Load heavy data, retaining the scoped context across deferred startup. */
StorageManager.loadHeavyData = async function(key, defaultValue, context = null) {
    context = context || this.categoryContext || 'global';
    const db = await this._waitForIndexedDb();
    if (db) {
        try {
            const val = await db.get(this._getPrefixedKey(key, context));
            if (val !== undefined) return val;
        } catch (e) {
            console.warn(`StorageManager (IDB): Load failed for ${key}, falling back`, e);
        }
    }
    return this.loadData(key, defaultValue, context);
};

// Aliases for consistent async interface
StorageManager.loadDataAsync = StorageManager.loadHeavyData;
StorageManager.saveDataAsync = StorageManager.saveHeavyData;


/**
 * Delete heavy data from IndexedDB asynchronously
 */
StorageManager.deleteHeavyData = function(key) {
    return this._mutateHeavyData(key,undefined,null,true);
};

/**
 * Get internal storage statistics
 * @returns {object} - Statistics about localStorage usage
 */
StorageManager.getStats = function () {
    let totalSize = 0;
    let items = 0;
    for (let i = 0; i < localStorage.length; i++) {
        const key = localStorage.key(i);
        const val = localStorage.getItem(key);
        if (key && val) {
            totalSize += (key.length + val.length);
            items++;
        }
    }
    const usedMB = (totalSize / (1024 * 1024)).toFixed(2);
    console.log(`Storage Stats: ${items} items, ${usedMB}MB / 5.00MB used.`);
    return { items, usedBytes: totalSize, usedMB };
};

StorageManager.loadData = function (key, defaultValue, context = null) {
    const prefixedKey = this._getPrefixedKey(key, context);
    try {
        const raw = localStorage.getItem(prefixedKey);
        const data = this._smartDecompress(raw, null);
        
        // If we have a compressed prefix but no data/library, fail over to defaultValue
        if (data === null) return defaultValue;
        
        try {
            return JSON.parse(data);
        } catch (parseError) {
            console.error(`Error parsing JSON for ${prefixedKey}:`, parseError);
            return defaultValue;
        }
    } catch (error) {
        console.error(`Error loading data from localStorage (${prefixedKey}):`, error);
        return defaultValue;
    }
};

StorageManager.deleteData = function (key, context = null, options = {}) {
    const prefixedKey = this._getPrefixedKey(key, context);
    try {
        localStorage.removeItem(prefixedKey);
        this._emitCacheMutation('delete', key, context, options.backend || 'localstorage');
        return true;
    } catch (error) {
        console.error(`Error deleting data from localStorage (${prefixedKey}):`, error);
        return false;
    }
};

StorageManager.hasData = function (key) {
    const prefixedKey = this._getPrefixedKey(key);
    return localStorage.getItem(prefixedKey) !== null;
};

StorageManager.clearAllData = async function () {
    const context = this.categoryContext, runtime = window.EveStorageRuntime;
    const current = () => !!context && this.categoryContext === context && window.StorageManager === this
        && window.EveStorageRuntime === runtime && !window.__eveCoreStartupHold;
    if (!current() || typeof runtime?.withQueuedOrdinaryFallbackGuard !== 'function') return false;
    const fields = new Set([...Object.values(this.KEYS), 'apiSearchCachePool', 'apiSearchPrefs']);
    try {
        const keys = [...fields].flatMap(field => {
            const key = this._getPrefixedKey(field, context);
            return field === 'apiSearchCachePool' || field === 'apiSearchPrefs' ? [key, 'api_' + key] : [key];
        });
        const confirmed = keys.map(key => localStorage.getItem(key));
        return await runtime.withQueuedOrdinaryFallbackGuard(() => {
            if (!current() || keys.some((key,index) => localStorage.getItem(key) !== confirmed[index])) return false;
            for (const key of keys) localStorage.removeItem(key);
            this._emitCacheMutation('clear-context', '*', context, 'localstorage');
            return true;
        }) === true;
    } catch (error) {
        console.warn('StorageManager: Category local data clear did not complete.', error);
        return false;
    }
};

// Wiki operations - delegate to SMWiki if available
StorageManager.saveFandomDomains = async function (domains) {
    if (window.SMWiki) return await SMWiki.saveFandomDomains(domains);
    return await this.saveDataAsync(this.KEYS.FANDOM_DOMAINS, domains, this.categoryContext);
};

StorageManager.loadFandomDomains = async function () {
    if (window.SMWiki) return await SMWiki.loadFandomDomains();
    return await this.loadDataAsync(this.KEYS.FANDOM_DOMAINS, [], this.categoryContext);
};


StorageManager.saveWikiEntries = async function (entries) {
    if (window.SMWiki) return await SMWiki.saveWikiEntries(entries);
    return await this.saveDataAsync(this.KEYS.WIKI_ENTRIES, entries, this.categoryContext);
};

StorageManager.loadWikiEntries = async function () {
    if (window.SMWiki) return await SMWiki.loadWikiEntries();
    return await this.loadDataAsync(this.KEYS.WIKI_ENTRIES, [], this.categoryContext);
};

StorageManager.saveWikiCategories = async function (categories) {
    if (window.SMWiki) return await SMWiki.saveWikiCategories(categories);
    return await this.saveDataAsync(this.KEYS.WIKI_CATEGORIES, categories, this.categoryContext);
};

StorageManager.loadWikiCategories = async function () {
    if (window.SMWiki) return await SMWiki.loadWikiCategories();
    return await this.loadDataAsync(this.KEYS.WIKI_CATEGORIES, [], this.categoryContext);
};


StorageManager.saveToDataStore = function (data) {
    if (window.SMWiki) return SMWiki.saveToDataStore(data);
    return this.saveHeavyData(this.KEYS.WIKI_DATA_STORE, data, this.categoryContext);
};

StorageManager.loadFromDataStore = function () {
    if (window.SMWiki) return SMWiki.loadFromDataStore();
    return this.loadHeavyData(this.KEYS.WIKI_DATA_STORE, {}, this.categoryContext);
};

StorageManager.saveToCacheStore = function (data) {
    if (window.SMWiki) return SMWiki.saveToCacheStore(data);
    return this.saveHeavyData(this.KEYS.WIKI_CACHE_STORE, data, this.categoryContext);
};

StorageManager.loadFromCacheStore = function () {
    if (window.SMWiki) return SMWiki.loadFromCacheStore();
    return this.loadHeavyData(this.KEYS.WIKI_CACHE_STORE, {}, this.categoryContext);
};

// Register
if (window.ModuleRegistry) {
    window.ModuleRegistry.register('StorageManager', StorageManager);
}
window.StorageManager = StorageManager;

// Auto-init
if (StorageManager.init) StorageManager.init();
