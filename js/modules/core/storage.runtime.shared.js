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

    // Prepared owner capabilities are ephemeral components of the existing Core storage owner.
    function attachPreparedRestorePersistence(coreStorage, getOrdinaryEpoch, withOrdinaryLocalGuard) {
        const preparedKeys = runtime.reviewedOwnerKeys.slice(0, 5), preparedWrites = new WeakMap(), preparedJournal = 'eve.modular.transaction.pending.v1';
        runtime.prepareCorePersistence = async function(expected, { library = false, connections = false } = {}) {
            try {
                const mod = window.EveDataStore?._modularSync, db = window.IDBStore, epoch = getOrdinaryEpoch(), revision = mod?.state?.localStateEpoch;
                const captured = coreStorage.captureOwnerPersistence(), wire = runtime.ownerWire;
                if (!captured || !db?.isAvailable?.() || typeof wire !== 'function' || window.__eveCoreDataLoaded !== true) return null;
                const libraryOwner = library === true ? window.EveLibrary?.Storage?.capturePreparedLibraryPersistence?.() : null;
                if ((library === true || connections === true) && !libraryOwner) return null;
                const connectionsOwner = connections === true ? window.EveLibrary?.ConnectionsCore?.capturePreparedConnectionPersistence?.({
                    links:captured.eveV22Data,buckets:JSON.parse(libraryOwner.json),config:captured.eveV22Config
                }) : null;
                if (connections === true && !connectionsOwner) return null;
                const desired = new Map(preparedKeys.map(key => [key,wire(captured[key])])), used = new Set(), acknowledged = new Set();
                const current = () => getOrdinaryEpoch() === epoch && db === window.IDBStore
                    && runtime === window.EveStorageRuntime && coreStorage === window.EveCoreStorage
                    && mod === window.EveDataStore?._modularSync && mod.state.transactionGeneration === expected && mod.state.localStateEpoch === revision
                    && !window.__eveCoreStartupHold && !coreStorage._wipeBusy && db.isAvailable();
                const unchanged = () => {
                    try { const owner = current() && coreStorage.captureOwnerPersistence(); return !!owner && [...desired].every(([key,json]) => wire(owner[key]) === json); }
                    catch { return false; }
                };
                const cleanKey = key => !coreStorage._writeQueue[key] && !Object.hasOwn(coreStorage._memoryFallback,key)
                    && localStorage.getItem(key) === null;
                const libraryCurrent = () => unchanged() && libraryOwner?.current() === true;
                const connectionsCurrent = () => libraryCurrent() && connectionsOwner?.current() === true;
                if (!preparedKeys.every(cleanKey) || (libraryOwner && (!cleanKey(libraryOwner.key) || !libraryCurrent()))
                    || (connectionsOwner && (!cleanKey(connectionsOwner.key) || !connectionsCurrent()))) return null;
                const record = await mod?.prepareCoreRestoreIntent(expected,connectionsOwner ? connectionsCurrent
                    : libraryOwner ? libraryCurrent : unchanged);
                if (!record) return null;
                const matches = row => row?.schema === 1 && row.kind === 'restore-prepared' && Object.keys(row).length === 5
                    && row.id === record.id && row.expected === expected && row.wire === record.wire;
                const verify = async () => {
                    const held = {ok:false,settlementAuthorized:false};
                    try {
                        if ([...desired.keys()].some(key => !acknowledged.has(key)) || !unchanged()) return held;
                        const values = await db.readSelectionCoreSnapshot();
                        if (!unchanged() || !values?.[preparedJournal]?.present || !matches(values[preparedJournal].value)) return held;
                        for (const [key,json] of desired) {
                            const disk = values[coreStorage._idbKey(key)];
                            if (!disk?.present || wire(disk.value) !== json || !cleanKey(key)) return held;
                        }
                        const theme = coreStorage.getThemeBootConfig(JSON.parse(desired.get(runtime.EVE_CONFIG_KEY)));
                        if (localStorage.getItem(runtime.EVE_THEME_BOOT_KEY) !== smartCompress(theme)) return held;
                        return {ok:true,id:record.id,keysVerified:desired.size,settlementAuthorized:false};
                    } catch { return held; }
                };
                async function save(key, json, check, persist) {
                    try {
                        if (used.has(key) || !check()) return false;
                        const token = Object.freeze({});
                        used.add(key);
                        preparedWrites.set(token,{db,matches,key:coreStorage._idbKey(key),json,unchanged:check,state:'issued'});
                        if (!await persist(token)) return false;
                        acknowledged.add(key);
                        return true;
                    } catch { return false; }
                }
                const operation = {id:record.id,verify,save:key => desired.has(key) ? save(key,desired.get(key),unchanged,
                    token => coreStorage.saveJson(key,JSON.parse(desired.get(key)),{preparedIntent:token})) : Promise.resolve(false)};
                function attachOwner(name, owner, ownerCurrent, beforeWrite) {
                    const {key,json} = owner, physical = coreStorage._idbKey(key);
                    operation['save'+name] = async () => await beforeWrite() === true && save(key,json,ownerCurrent,owner.persist);
                    operation['verify'+name] = async () => {
                        const held = {ok:false,settlementAuthorized:false};
                        try {
                            if (!acknowledged.has(key) || !ownerCurrent()) return held;
                            const view = await db.readPair(preparedJournal,physical);
                            if (!ownerCurrent() || !cleanKey(key) || !view?.[preparedJournal]?.present
                                || !matches(view[preparedJournal].value) || !view?.[physical]?.present || wire(view[physical].value) !== json) return held;
                            return {ok:true,id:record.id,keysVerified:1,settlementAuthorized:false};
                        } catch { return held; }
                    };
                }
                if (libraryOwner) attachOwner('Library',libraryOwner,libraryCurrent,async () => (await verify()).ok);
                if (connectionsOwner) attachOwner('Connections',connectionsOwner,connectionsCurrent,async () =>
                    (await verify()).ok === true && (await operation.verifyLibrary()).ok === true);
                return Object.freeze(operation);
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
    }

    Object.assign(runtime, constants, {
        smartCompress,
        smartDecompress,
        cloneStoredValue,
        ownerWire,
        inspectTerminalCore,
        attachPreparedRestorePersistence,
        matchesKnowledgeImportMirror,
        prepareKnowledgeImportBatch,
        inspectKnowledgeBatchPredecessor,
        matchesScopedKnowledgeMirrors,
        sharedReady: true
    });
})();
