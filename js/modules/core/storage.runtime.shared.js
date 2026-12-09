// --- STORAGE RUNTIME SHARED ---
(function () {
    const runtime = window.EveStorageRuntime = window.EveStorageRuntime || {};
    if (runtime.sharedReady) return;

    const constants = {
        EVE_LINKS_KEY: 'eveV22Data',
        EVE_CONFIG_KEY: 'eveV22Config',
        EVE_BOOKMARK_FOLDERS_KEY: 'eveV22BookmarkFolders',
        EVE_QUICK_PINS_KEY: 'eveV22QuickPins',
        EVE_CONSTELLATION_DETACHED_KEY: 'eveV22ConstellationDetached',
        EVE_NOTES_KEY: 'eveV22Notes',
        EVE_THEME_BOOT_KEY: 'eveV22ThemeBoot',
        EVE_CORE_IDB_PREFIX: 'core_',
        LZ_PREFIX: '_LZ_'
    };

    function smartCompress(data) {
        if (typeof LZString === 'undefined' || !data) return typeof data === 'string' ? data : JSON.stringify(data);
        const json = typeof data === 'string' ? data : JSON.stringify(data);

        if (json.length < 1024) return json;

        try {
            const compressed = LZString.compressToUTF16(json);
            const packed = constants.LZ_PREFIX + compressed;

            if (packed.length < json.length) {
                const savings = Math.round((1 - packed.length / json.length) * 100);
                console.log(`Storage (Core): Compressed [${savings}% saved] from ${(json.length / 1024).toFixed(1)}KB to ${(packed.length / 1024).toFixed(1)}KB.`);
                return packed;
            }
        } catch (error) {
            console.warn('Storage: Compression failed:', error);
            return json;
        }
        return json;
    }

    function smartDecompress(str, fallback = null) {
        if (typeof str !== 'string' || !str) return str;
        if (!str.startsWith(constants.LZ_PREFIX)) return str;

        if (typeof LZString === 'undefined') {
            console.warn('Storage: LZString library missing during decompression attempt.');
            return fallback;
        }

        try {
            const raw = str.slice(constants.LZ_PREFIX.length);
            const decompressed = LZString.decompressFromUTF16(raw);
            return decompressed || fallback;
        } catch (error) {
            console.error('Storage: Decompression failed:', error);
            return fallback;
        }
    }

    function cloneStoredValue(value) {
        if (value == null) return value;
        try {
            return JSON.parse(JSON.stringify(value));
        } catch (error) {
            return value;
        }
    }

    function prepareKnowledgeImportBatch(rows) {
        const manager = window.StorageManager;
        if (!Array.isArray(rows) || !rows.length || rows.length > 5 || rows.some(row =>
            !row || typeof row.key !== 'string' || !manager?.isManagedKnowledgeKey?.(row.key)
            || (Object.hasOwn(row,'remove') && typeof row.remove !== 'boolean')
            || (row.remove === true && Object.hasOwn(row,'value')))) return null;
        const batch = rows.map(({key,value,intent,remove}) => ({key,value,intent,remove:remove === true}));
        if (new Set(batch.map(row => row.key)).size !== batch.length) return null;
        if (batch.some(row=>row.remove)) {
            // Mixed replacement is modeled only for one explicit non-global
            // knowledge scope. Global and search aliases need wider witnesses.
            const fields = new Set(Object.values(manager.KEYS || {}));
            const scope = key => key.slice(0,key.lastIndexOf('_'));
            const name = scope(batch[0].key);
            if (!/^[a-z0-9][a-z0-9_-]*$/.test(name) || name === 'global'
                || batch.some(row=>scope(row.key)!==name || !fields.has(row.key.slice(name.length+1)))) return null;
        }
        return batch;
    }

    // Never let a deleted record reappear through an unretired legacy mirror.
    function matchesKnowledgeImportMirror(key, value, remove = false) {
        const raw = localStorage.getItem(key);
        if (raw === null) return true;
        if (remove) return false;
        try {
            const decoded = smartDecompress(raw);
            return typeof decoded === 'string' && JSON.stringify(JSON.parse(decoded)) === JSON.stringify(value);
        } catch {
            return false;
        }
    }

    Object.assign(runtime, constants, {
        smartCompress,
        smartDecompress,
        cloneStoredValue,
        matchesKnowledgeImportMirror,
        prepareKnowledgeImportBatch,
        sharedReady: true
    });
})();
