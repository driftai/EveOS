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
        const batch = rows.map(({key,value,intent,remove,before}) => ({key,value,intent,remove:remove === true,before}));
        if (new Set(batch.map(row => row.key)).size !== batch.length) return null;
        const compared = batch.some(row=>row.before !== undefined);
        if (compared && batch.some(row=>row.before !== null && typeof row.before !== 'string')) return null;
        if (compared || batch.some(row=>row.remove)) {
            // Mixed replacement is modeled only for one explicit non-global
            // knowledge scope. Global and search aliases need wider witnesses.
            const fields = new Set(Object.values(manager.KEYS || {}));
            const scope = key => key.slice(0,key.lastIndexOf('_'));
            const name = scope(batch[0].key);
            if ((compared && batch.length !== fields.size) || !/^[a-z0-9][a-z0-9_-]*$/.test(name) || name === 'global'
                || batch.some(row=>scope(row.key)!==name || !fields.has(row.key.slice(name.length+1)))) return null;
        }
        return batch;
    }

    // Compare the whole declared bucket under the same transaction as its writes.
    // A retry may observe the target and acknowledge it without writing again.
    function inspectKnowledgeBatchPredecessor(store, batch, finish) {
        const rows = batch.map(({key}) => ({ count:store.count(key), read:store.get(key) }));
        rows[rows.length - 1].read.onsuccess = () => {
            let mode = 'held';
            try {
                const wire = window.EveDataStore._nativeReservation.strictWire;
                const actual = rows.map(({count,read})=>count.result === 0 ? null : wire(read.result));
                if (batch.every((row,i)=>actual[i] === (row.remove ? null : wire(row.value)))) mode = 'target';
                else if (batch.every((row,i)=>actual[i] === row.before)) mode = 'before';
            } catch { /* Unsupported or unreadable predecessors cannot authorize replacement. */ }
            finish(mode);
        };
    }

    function matchesScopedKnowledgeMirrors(batch) {
        const parse = window.EveDataStore?.parseKnowledgeStorageKey;
        if (typeof parse !== 'function') return false;
        const scope = parse(batch[0].key)?.contextKey;
        const fields = new Set(batch.map(row=>parse(row.key)?.fieldKey));
        if (!scope || scope === '__global__' || fields.size !== batch.length || fields.has(undefined)) return false;
        for (let i=0, n=localStorage.length; i<n; i++) {
            const alias = parse(localStorage.key(i));
            if (alias?.contextKey === scope && fields.has(alias.fieldKey)) return false;
        }
        return true;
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

    // A prospective terminal core snapshot is evidence, not startup permission.
    // The caller must separately qualify owner and backend authority before activation.
    async function inspectTerminalCore(expected, wire) {
        const held = reason => ({ok:false,reason,writeAuthorized:false,settlementAuthorized:false});
        try {
            const db = window.IDBStore, hex = /^[a-f0-9]{64}$/;
            const id = expected?.id, epoch = expected?.epoch;
            if (typeof id !== 'string' || !/^[a-f0-9]{32}$/.test(id) || !Number.isSafeInteger(epoch) || epoch < 1
                || typeof expected.archiveDigest !== 'string' || !hex.test(expected.archiveDigest)
                || typeof expected.coreDigest !== 'string' || !hex.test(expected.coreDigest)) return held('terminal-proof-invalid');
            const marker = {schema:1,kind:'native-selection-terminal',id,epoch,archiveDigest:expected.archiveDigest,coreDigest:expected.coreDigest};
            const keys = runtime.reviewedOwnerKeys;
            const journal = 'eve.modular.transaction.pending.v1', terminal = 'eve.modular.selection.terminal.v1';
            const archiveKey = 'eve.modular.transaction.archive.v1.'+id;
            const stages = ['prepare','core','knowledge','audio'].map(k => 'eve.modular.selection.'+k+'.v1');
            const read = () => db.readSelectionCoreSnapshot({terminalId:id,includeKnowledge:true,includeAudio:true});
            const digest = async value => Array.from(new Uint8Array(await window.crypto.subtle.digest('SHA-256',new TextEncoder().encode(wire(value)))), b => b.toString(16).padStart(2,'0')).join('');
            const same = (a,b) => wire(a)===wire(b);
            const view = await read();
            if (!view || window.IDBStore!==db || !db.isAvailable() || view[terminal]?.present!==true
                || !same(view[terminal].value,marker) || view[journal]?.present!==true
                || !same(view[journal].value,{schema:1,kind:'clear',id}) || stages.some(k => view[k]?.present!==false)
                || view[archiveKey]?.present!==true || keys.some(k => view['core_'+k]?.present!==true)) return held('terminal-core-witness-held');
            const archive = view[archiveKey].value, {evidenceDigest,...body} = archive;
            if (archive.schema!==1 || archive.kind!=='native-selection-archived' || archive.id!==id
                || evidenceDigest!==marker.archiveDigest || await digest(body)!==evidenceDigest) return held('terminal-archive-mismatch');
            const core = Object.fromEntries(keys.map(k => [k,view['core_'+k].value]));
            if (await digest(core)!==marker.coreDigest) return held('terminal-core-digest-mismatch');
            // Re-read the same complete IDB snapshot after async verification. No fallback,
            // migration, localStorage writes, cache hydration or admission epoch acquisition.
            const after = await read();
            if (!after || window.IDBStore!==db || !db.isAvailable() || !same(after,view)) return held('terminal-snapshot-changed');
            return {ok:true,core,epoch,id,requiresReconciliation:true,writeAuthorized:false,settlementAuthorized:false};
        } catch { return held('terminal-core-unavailable'); }
    }

    Object.assign(runtime, constants, {
        smartCompress,
        smartDecompress,
        cloneStoredValue,
        ownerWire,
        inspectTerminalCore,
        matchesKnowledgeImportMirror,
        prepareKnowledgeImportBatch,
        inspectKnowledgeBatchPredecessor,
        matchesScopedKnowledgeMirrors,
        sharedReady: true
    });
})();
