// --- Data Transfer Shared Restore ---
window.EveDataTransfer = window.EveDataTransfer || {};

(function () {
    const ns = window.EveDataTransfer;
    if (ns.sharedRestoreReady) return;

    function getAppConfig() {
        if (typeof ns.getAppConfig === 'function') return ns.getAppConfig();
        if (window.eveState?.config) return window.eveState.config;
        if (typeof config !== 'undefined') return config;
        return {};
    }

    function isHttpContext() {
        if (typeof ns.isHttpContext === 'function') return ns.isHttpContext();
        return /^https?:$/i.test(window.location.protocol || '');
    }

    function robustParseJson(text) {
        if (typeof text !== 'string') return null;
        try {
            return JSON.parse(text);
        } catch (error) {
            try {
                const repaired = text.replace(/,(\s*[\]}])/g, '$1');
                return JSON.parse(repaired);
            } catch (innerError) {
                throw error;
            }
        }
    }

    const held = () => ({ ok: false, error: 'Restore persistence is held by the active storage owner.' });

    // Each owner already guards its writes. Keep the coordinator bound to the
    // same owners and epoch between acknowledgements; it cannot roll back them.
    function restoreOwnerFence() {
        const pointers = () => {
            const { EveAudioflixState: audio, EveLibrary: library, EveDataStore: store,
                EveCoreStorage: storage, EveStorageRuntime: runtime } = window;
            return [storage, window.IDBStore, runtime, window.saveData, window.saveConfig,
                storage?._idbKey, runtime?.captureOrdinaryWriteIntent, runtime?.isOrdinaryWriteIntentCurrent,
                audio, audio?.flush, library, library?.Storage, library?.Storage?.saveLibrary,
                library?.ConnectionsAPI, library?.ConnectionsAPI?.saveConnections, store, store?.ModularSync, store?.ModularSync?.syncNow,
                store?.ModularSync?.captureRestoreGeneration, store?.ModularSync?.getStoreOperationMode,
                store?.ModularSync?.prepareRestoreGenerationGuard];
        };
        const before = pointers(), [storage,,runtime] = before;
        const key = storage?._idbKey?.(runtime?.EVE_CONFIG_KEY);
        const capture = runtime?.captureOrdinaryWriteIntent, verify = runtime?.isOrdinaryWriteIntentCurrent;
        const token = key && capture?.call(runtime,key);
        return () => !window.__eveCoreStartupHold && pointers().every((value,i)=>value === before[i])
            && (!key || typeof capture !== 'function' || (!!token && verify?.call(runtime,token,key) === true));
    }

    const restoreWireDigest = async value => Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',
        new TextEncoder().encode(value))), n => n.toString(16).padStart(2,'0')).join('');

    // Detached intake only. Never call applyState or reserve authority here.
    // Native AudioFlix and Knowledge must pass through unchanged in this scope.
    async function inspectCanonicalPreparedRestore(candidate, expected, scope) {
        const result = await captureCanonicalPreparedRestore(candidate,expected,scope);
        return result.observation || result;
    }

    async function captureCanonicalPreparedRestore(candidate, expected, scope) {
        const refuse = reason => ({ok:false,reason,writeAuthorized:false,settlementAuthorized:false});
        const root = window.EveDataStore, store = root?.Store, sync = root?._modularSync;
        const runtime = window.EveStorageRuntime, storage = window.EveCoreStorage, db = window.IDBStore;
        const request = sync?.requestJson, wire = runtime?.ownerWire, epoch = sync?.state?.localStateEpoch;
        const scopeOwner = root?._detachedCardIntent, verifyScope = scopeOwner?.verifyCardIntent;
        const helpers = () => [store?.isReviewedSelectionShape,store?.previewReviewedNativeCoreProjection,
            store?.verifyReviewedStorePersistence,sync?.inspectPreparedAudioflixNoChange,sync?.guardSelectionRecovery,
            sync?.transactionPayload,sync?.transactionEquivalent,sync?.captureStatePayloadAsync,sync?.transactionWireJson,
            sync?.beginTransactionJournal,storage?.captureOwnerPersistence,storage?._idbKey,db?.setIf,root?.captureKnowledgePersistenceWitness];
        const owned = helpers();
        const current = () => window.EveDataStore === root && root?.Store === store && root?._modularSync === sync
            && window.EveStorageRuntime === runtime && window.EveCoreStorage === storage && window.IDBStore === db
            && sync?.requestJson === request && sync?.state?.localStateEpoch === epoch
            && sync?.state?.transactionGeneration === expected && !sync.state.transactionBusy
            && !sync.state.transactionConflict && !window.__eveCoreStartupHold && helpers().every((fn,i) => fn === owned[i]);
        try {
            if (typeof wire !== 'function' || typeof expected !== 'string' || expected.endsWith(':absent')
                || !current() || !store?.isReviewedSelectionShape?.(candidate))
                return refuse('unsupported-detached-intake');
            const targetWire = wire(candidate), target = JSON.parse(targetWire), scopeWire = scope === undefined ? undefined : wire(scope);
            const boundScope = scopeWire === undefined ? undefined : JSON.parse(scopeWire);
            if (!await sync.guardSelectionRecovery() || !current() || wire(candidate) !== targetWire) return refuse('restore-intake-changed');
            const keys = value => Object.keys(value).sort().join(',');
            if (keys(target) !== 'audioflix,bookmarks,knowledge,library,metadata'
                || keys(target.bookmarks) !== 'config,folders,links,pins' || keys(target.library) !== 'categories,connections')
                return refuse('unsupported-detached-owner-fields');
            const load = async () => {
                const {ok,payload} = await request('/api/eve-state/modular/load');
                return ok && payload?.ok === true && payload.status?.protocol === 'transaction-v3'
                    && payload.status.generation === expected && store.isReviewedSelectionShape(payload.state) ? payload.state : null;
            };
            const before = await load(), original = storage?.captureOwnerPersistence();
            if (!before || !original || !current()) return refuse('restore-predecessor-unavailable');
            if (wire(target.audioflix) !== wire(before.audioflix)) return refuse('changed-audioflix-held');
            if (wire(target.knowledge) !== wire(before.knowledge)) return refuse('changed-knowledge-held');
            const ours = sync.transactionPayload(await sync.captureStatePayloadAsync({forceFresh:true}));
            if (!ours?.hash || !sync.transactionEquivalent(JSON.parse(ours.json),before)) return refuse('unsettled-local-predecessor');
            const originalWire = wire(original);
            const projected = store.previewReviewedNativeCoreProjection?.(target,original.eveV22Config.audioflix,original);
            if (!projected) return refuse('unsupported-owner-projection');
            const {audioflix:embedded,...config} = projected.eveV22Config;
            if (wire({config,links:projected.eveV22Data,folders:projected.eveV22BookmarkFolders,pins:projected.eveV22QuickPins})
                    !== wire(target.bookmarks) || wire({categories:projected.eveLibraryData,connections:projected.eveLibraryConnections})
                    !== wire(target.library) || wire(embedded) !== wire(original.eveV22Config.audioflix))
                return refuse('noncanonical-owner-projection');
            const audio = await sync.inspectPreparedAudioflixNoChange?.(expected);
            if (audio?.ok !== true) return refuse('incomplete-owner-predecessor');
            const again = await load();
            if (!again || wire(before) !== wire(again)) return refuse('restore-predecessor-changed');
            const [sourceSha256,targetSha256,predecessorProjectionSha256,projectionSha256] =
                await Promise.all([wire(before),targetWire,originalWire,wire(projected)].map(restoreWireDigest));
            if (!await sync.guardSelectionRecovery() || !(await store.verifyReviewedStorePersistence?.(original,before.knowledge))?.ok)
                return refuse('incomplete-owner-predecessor');
            if (!current() || wire(candidate) !== targetWire || wire(storage.captureOwnerPersistence()) !== originalWire)
                return refuse('restore-intake-changed');
            const changedKeys = Object.keys(projected).filter(key => wire(projected[key]) !== wire(original[key])).sort();
            if (scopeWire !== undefined && (!verifyScope?.(boundScope,before,target,changedKeys,wire)
                || !scopeOwner.verifyPhysicalCardIntent(boundScope,original,projected,changedKeys,wire))) return refuse('detached-card-scope-held');
            const binding = {sourceSha256,targetSha256,predecessorProjectionSha256,projectionSha256,changedKeys,
                ...(scopeWire === undefined ? {} : {scope:boundScope})};
            const knowledge = root.captureKnowledgePersistenceWitness?.(before.knowledge), audioSource = store.captureReviewedAudioflixSource?.();
            if (!knowledge || !audioSource) return refuse('incomplete-owner-predecessor');
            const validate = () => current() && (scopeWire === undefined || (root._detachedCardIntent === scopeOwner
                && scopeOwner.verifyCardIntent === verifyScope && wire(scope) === scopeWire)) && knowledge.current() && audioSource.current()
                && wire(candidate) === targetWire && wire(storage.captureOwnerPersistence()) === originalWire;
            if (!validate()) return refuse('restore-intake-changed');
            return {observation:{ok:true,generation:expected,...binding,writeAuthorized:false,settlementAuthorized:false},
                binding,targetWire,validate,codec:sync.transactionWireJson,
                witnesses:Object.keys(original).map(key => ({key:storage._idbKey(key),
                    accept:value => { try { return wire(value) === wire(original[key]); } catch { return false; } }}))};
        } catch { return refuse('restore-intake-unavailable'); }
    }

    // Reserve reviewed bytes only, in the same pending slot. A detached journal
    // cannot mint or recover a Core/Library/Connections execution credential.
    async function reserveCanonicalPreparedRestore(candidate, expected, reviewed) {
        const held = reason => ({ok:false,reason,writeAuthorized:false,settlementAuthorized:false});
        try {
            const sync = window.EveDataStore?._modularSync, wire = window.EveStorageRuntime?.ownerWire;
            if (reviewed?.ok !== true || reviewed.generation !== expected || reviewed.writeAuthorized !== false
                || reviewed.settlementAuthorized !== false || typeof wire !== 'function') return held('exact-detached-review-required');
            const reviewedWire = wire(reviewed);
            const plan = await captureCanonicalPreparedRestore(candidate,expected,reviewed.scope);
            if (!plan.observation?.ok || wire(plan.observation) !== reviewedWire || wire(reviewed) !== reviewedWire
                || !plan.binding.changedKeys.length || plan.codec?.(plan.targetWire) !== plan.targetWire || !plan.validate())
                return held(plan.reason || 'detached-review-changed');
            const record = await sync.beginTransactionJournal(expected,{json:plan.targetWire},'restore-prepared',{
                detached:plan.binding,witnesses:plan.witnesses,current:() => plan.validate() && wire(reviewed) === reviewedWire
            });
            return record?.id ? {ok:true,id:record.id,generation:expected,...record.detached,
                writeAuthorized:false,settlementAuthorized:false} : held('detached-reservation-unacknowledged');
        } catch { return held('detached-reservation-unavailable'); }
    }

    // Cold inspection of a held reservation. No live hydration or lease recovery.
    async function inspectHeldCanonicalPreparedRestore(id) {
        const result = await captureHeldCanonicalPreparedRestore(id);
        return result.observation || result;
    }

    async function captureHeldCanonicalPreparedRestore(id) {
        const held = reason => ({ok:false,reason,writeAuthorized:false,settlementAuthorized:false});
        const root = window.EveDataStore, store = root?.Store, sync = root?._modularSync, db = window.IDBStore;
        const runtime = window.EveStorageRuntime, wire = runtime?.ownerWire, keys = runtime?.reviewedOwnerKeys;
        const request = sync?.requestJson, hold = window.__eveCoreStartupHold, epoch = sync?.state?.localStateEpoch;
        const mirror = window.EveAudioflixRecoveryMirror, hotkeys = window.EveAudioflixHotkeyJournal;
        const helpers = () => [sync?.inspectTransactionRecovery,db?.readSelectionCoreSnapshot,store?.previewReviewedNativeCoreProjection,
            root?.captureKnowledgePersistenceWitness,mirror?.verifyCombinedPersistence,hotkeys?.captureDestinationWitness];
        const readers = helpers(), scopeOwner = root?._detachedCardIntent, verifyScope = scopeOwner?.verifyCardIntent;
        const current = () => window.EveDataStore === root && root?.Store === store && root?._modularSync === sync
            && window.IDBStore === db && window.EveStorageRuntime === runtime && runtime?.reviewedOwnerKeys === keys
            && window.EveAudioflixRecoveryMirror === mirror && window.EveAudioflixHotkeyJournal === hotkeys
            && sync?.requestJson === request && sync?.state?.localStateEpoch === epoch && window.__eveCoreStartupHold === hold
            && root?._detachedCardIntent === scopeOwner && scopeOwner?.verifyCardIntent === verifyScope
            && helpers().every((fn,i) => typeof fn === 'function' && fn === readers[i]);
        try {
            if (!/^[a-f0-9]{32}$/.test(id ?? '') || typeof wire !== 'function' || keys?.length !== 7 || !current())
                return held('held-detached-observation-unavailable');
            const read = () => sync.inspectTransactionRecovery({includeWire:true});
            const entry = await read(), pending = entry.pending, proof = pending?.detached;
            if (!entry.ok || pending?.kind !== 'restore-prepared' || pending.id !== id || !proof) return held('detached-reservation-unavailable');
            const journal = 'eve.modular.transaction.pending.v1', record = wire(pending), target = JSON.parse(pending.wire);
            const load = async () => {
                const {ok,payload} = await request('/api/eve-state/modular/load');
                return ok && payload?.ok === true && payload.status?.protocol === 'transaction-v3'
                    && payload.status.generation === pending.expected && store.isReviewedSelectionShape(payload.state) ? payload.state : null;
            };
            const physical = async () => {
                const view = await db.readSelectionCoreSnapshot(), row = view?.[journal]?.value;
                if (!row || row.id !== id || row.wire !== pending.wire || row.expected !== pending.expected
                    || wire(row.detached) !== wire(proof) || keys.some(key => !view['core_'+key]?.present)) return null;
                return Object.fromEntries(keys.map(key => [key,view['core_'+key].value]));
            };
            const source = await load();
            if (!source || await restoreWireDigest(wire(source)) !== proof.sourceSha256) return held('original-store-generation-or-source-changed');
            if (proof.scope !== undefined && !verifyScope?.(proof.scope,source,target,proof.changedKeys,wire)) return held('detached-card-scope-held');
            const predecessor = await physical();
            if (!predecessor || await restoreWireDigest(wire(predecessor)) !== proof.predecessorProjectionSha256)
                return held('physical-predecessor-changed');
            const audio = predecessor.eveV22Config.audioflix, audioKey = 'eveAudioflixFallbackState';
            if (wire(source.audioflix) !== wire(target.audioflix) || wire(source.knowledge) !== wire(target.knowledge))
                return held('detached-pass-through-changed');
            const knowledge = root.captureKnowledgePersistenceWitness(source.knowledge);
            const hot = hotkeys.captureDestinationWitness(audio?.portHotkeys);
            if (!knowledge || hot == null || !(await mirror.verifyCombinedPersistence(audioKey,audio)).ok)
                return held('pass-through-owner-witness-held');
            const projected = store.previewReviewedNativeCoreProjection(target,audio,predecessor);
            if (!projected || await restoreWireDigest(wire(projected)) !== proof.projectionSha256
                || wire(Object.keys(projected).filter(key => wire(projected[key]) !== wire(predecessor[key])).sort()) !== wire(proof.changedKeys))
                return held('target-projection-changed');
            if (proof.scope !== undefined && !scopeOwner.verifyPhysicalCardIntent(proof.scope,predecessor,projected,proof.changedKeys,wire))
                return held('detached-card-scope-held');
            const again = await load(), end = await read(), live = await physical();
            if (!again || wire(again) !== wire(source) || !end.ok || !end.pending || wire(end.pending) !== record
                || !live || wire(live) !== wire(predecessor) || !(await mirror.verifyCombinedPersistence(audioKey,audio)).ok
                || !knowledge.current() || hotkeys.captureDestinationWitness(audio.portHotkeys) !== hot || !current())
                return held('detached-observation-changed');
            return {observation:{ok:true,id,generation:pending.expected,kind:'exact-held-detached-reservation',
                ...proof,writeAuthorized:false,settlementAuthorized:false},pending,predecessor,projected,
                current:() => current() && knowledge.current() && hotkeys.captureDestinationWitness(audio.portHotkeys) === hot,
                passThrough:async () => knowledge.current() && (await mirror.verifyCombinedPersistence(audioKey,audio)).ok
                    && hotkeys.captureDestinationWitness(audio.portHotkeys) === hot,
                checkAuthority:async () => { const seen = await load(); return !!seen && wire(seen) === wire(source); }};
        } catch { return held('held-detached-observation-unavailable'); }
    }

    const detachedStageLeases = new WeakMap(), detachedCoreSlot = 'eve.modular.selection.core.v1';
    function claimDetachedCoreStage(key, value, accept, options) {
        const entry = detachedStageLeases.get(options?.detachedStage);
        if (!entry || entry.claimed || !entry.current() || key !== detachedCoreSlot
            || value !== entry.marker || accept !== entry.accept || options !== entry.options) return null;
        entry.claimed = true;
        return Object.freeze({current:entry.current,matches:entry.matches});
    }

    // Internal isolated candidate: explicit same-record intent only, never a
    // continuation of a read-only observation or a normal restore invocation.
    async function stageHeldCanonicalPreparedRestore(choice) {
        const held = reason => ({ok:false,reason,writeAuthorized:false,settlementAuthorized:false});
        const db = window.IDBStore, runtime = window.EveStorageRuntime, wire = runtime?.ownerWire;
        const root = window.EveDataStore, sync = root?._modularSync, state = sync?.state, locks = window.navigator?.locks;
        const native = root?._nativeReservation, supported = native?.supportedDetachedCoreStage;
        if (choice?.decision !== 'stage-detached-idb-owners' || choice.confirmed !== true || typeof wire !== 'function'
            || typeof locks?.request !== 'function' || typeof supported !== 'function'
            || !state || state.transactionBusy || !Array.isArray(choice.changedKeys))
            return held('detached-stage-authority-required');
        let sealed, retained;
        try { sealed = wire(choice); } catch { return held('detached-stage-authority-required'); }
        state.transactionBusy = true;
        try {
            return await locks.request('eve.modular.selection-resolution.v1',{mode:'exclusive',ifAvailable:true},async lock => {
                if (!lock || (window.__eveCoreStartupHold && window.__eveCoreStartupHold.reason !== 'restore-prepared')) return held('detached-stage-owner-held');
                const plan = await captureHeldCanonicalPreparedRestore(choice.id);
                const observed = plan.observation;
                if (!observed?.ok || !observed.changedKeys.length || !supported(observed.changedKeys,plan.predecessor,plan.projected,wire)
                    || ['generation','sourceSha256','targetSha256','predecessorProjectionSha256','projectionSha256']
                        .some(key => choice[key] !== observed[key]) || wire(choice.changedKeys) !== wire(observed.changedKeys) || wire(choice.scope ?? null) !== wire(observed.scope ?? null))
                    return held(plan.reason || 'detached-stage-scope-held');
                const {pending,predecessor,projected} = plan, changed = observed.changedKeys;
                const journal = 'eve.modular.transaction.pending.v1';
                const current = () => window.navigator?.locks === locks && sync.state === state && state.transactionBusy
                    && window.IDBStore === db && window.EveDataStore === root && root._nativeReservation === native
                    && native.supportedDetachedCoreStage === supported && wire(choice) === sealed && plan.current();
                const {chars:ignored,...recordFields} = pending;
                const journalWire = wire({schema:1,...recordFields});
                const exact = (value,expected) => { try { return wire(value) === expected; } catch { return false; } };
                const matches = row => exact(row,journalWire);
                const priorWire = Object.fromEntries(Object.keys(predecessor).map(key => [key,wire(predecessor[key])]));
                const nextWire = Object.fromEntries(Object.keys(projected).map(key => [key,wire(projected[key])]));
                const changedSet = new Set(changed), keyWitness = key => ({key:'core_'+key,accept:value => exact(value,priorWire[key])});
                const witness = Object.freeze({key:journal,accept:matches});
                const witnesses = Object.freeze([witness,...Object.keys(predecessor).filter(key => !changedSet.has(key)).map(key => Object.freeze(keyWitness(key)))]);
                const companions = Object.freeze(changed.map(key => Object.freeze({...keyWitness(key),value:JSON.parse(nextWire[key])})));
                const marker = {schema:1,kind:'native-detached-core-staged',id:pending.id,expected:pending.expected,
                    detached:JSON.parse(wire(pending.detached)),predecessor:Object.fromEntries(changed.map(key => [key,JSON.parse(priorWire[key])]))};
                const markerWire = wire(marker), budget = window.EveDataStore?._nativeReservation?.recoveryLimit;
                if (!Number.isSafeInteger(budget) || new TextEncoder().encode(markerWire).length > budget)
                    return held('detached-stage-retention-budget-held');
                const token = Object.freeze({});
                const accept = prior => prior === undefined && current() && exact(marker,markerWire)
                    && companions.every(row => exact(row.value,nextWire[row.key.slice(5)]));
                const options = Object.freeze({insertOnly:true,witnesses,companions,detachedStage:token,
                    absentKeys:Object.freeze(['prepare','knowledge','audio'].map(k=>'eve.modular.selection.'+k+'.v1'))});
                if (!await plan.checkAuthority() || !await plan.passThrough() || !current()) return held('detached-stage-predecessor-held');
                let saved;
                detachedStageLeases.set(token,{marker,current,matches,accept,options,claimed:false});
                try { saved = await db.setIf(detachedCoreSlot,marker,accept,options); }
                finally { detachedStageLeases.delete(token); }
                if (!saved) return held('detached-stage-not-acknowledged');
                const stamped = retained = {stageRetained:true,id:pending.id,generation:pending.expected};
                const readback = async () => {
                    const view = await db.readSelectionCoreSnapshot();
                    return view?.[journal]?.present && matches(view[journal].value) && view[detachedCoreSlot]?.present
                        && exact(view[detachedCoreSlot].value,markerWire)
                        && Object.keys(projected).every(key => view['core_'+key]?.present && exact(view['core_'+key].value,nextWire[key]));
                };
                if (!await readback() || !await plan.checkAuthority() || !await plan.passThrough() || !current() || !await readback())
                    return {...held('detached-stage-retained-held'),...stamped};
                return {ok:true,...stamped,kind:'detached-idb-stage-observed',writeAuthorized:false,settlementAuthorized:false};
            });
        } catch { return {...held(retained ? 'detached-stage-retained-held' : 'detached-stage-unavailable'),...retained}; } finally { state.transactionBusy = false; }
    }

    async function persistRestoredState(options = {}) {
        if (window.__eveCoreStartupHold) return held();
        const { saveData, saveConfig } = window;
        if (typeof saveData !== 'function' || typeof saveConfig !== 'function') {
            return { ok: false, error: 'Restore persistence owners are unavailable.' };
        }
        const skipRender = options.skipRender !== false;
        const skipSuggestions = options.skipSuggestions !== false;
        let failure = 'storage owner preflight';
        try {
            const current = restoreOwnerFence();
            const audio = window.EveAudioflixState;
            const library = window.EveLibrary?.Storage, connections = window.EveLibrary?.ConnectionsAPI;
            if ((audio && typeof audio.flush !== 'function')
                || (library && typeof library.saveLibrary !== 'function')
                || (connections && typeof connections.saveConnections !== 'function'))
                return {ok:false,error:'A participating restore owner cannot acknowledge writes.'};
            const requiresSync = () => options.syncModular !== false && isHttpContext()
                && getAppConfig()?.modularStateSyncEnabled !== false;
            const shouldSync = requiresSync();
            const sync = window.EveDataStore?.ModularSync;
            if (shouldSync && (typeof sync?.syncNow !== 'function' || typeof sync.getStoreOperationMode !== 'function'))
                return {ok:false,error:'The configured Store sync owner is unavailable.'};
            const readGeneration = () => sync?.captureRestoreGeneration?.() ?? '';
            const restoreGeneration = shouldSync ? readGeneration() : '';
            const currentPlan = () => current() && requiresSync() === shouldSync;
            // A competing generation must stop subsequent local writes. Our
            // own acknowledged sync may legitimately advance the generation.
            const beforeSync = () => currentPlan() && (!shouldSync || readGeneration() === restoreGeneration);
            if (!beforeSync()) return held();
            let mode, verifyRestoreGeneration;
            if (shouldSync) {
                mode = await sync.getStoreOperationMode();
                if (!beforeSync()) return held();
                if ((mode === 'transaction-v3' && !restoreGeneration)
                    || (mode === 'legacy' && restoreGeneration) || !['transaction-v3','legacy'].includes(mode))
                    return {ok:false,error:'Restore has no verified Store baseline.'};
                if (mode === 'transaction-v3') {
                    verifyRestoreGeneration = await sync.prepareRestoreGenerationGuard?.(restoreGeneration);
                    if (typeof verifyRestoreGeneration !== 'function' || !beforeSync()) return held();
                }
            }
            failure = 'AudioFlix recovery';
            if (audio) {
                const result = await audio.flush?.('data-transfer-restore');
                if (result?.written !== true) return {ok:false,error:result?.reason || 'Failed to persist restored AudioFlix data.'};
            }
            if (!beforeSync()) return held();
            failure = 'core data';
            if (await saveData.call(window, {
                immediate: true,
                skipRender,
                skipSuggestions,
                source: 'data-transfer-restore',
                meta: { restoredState: true }
            }) !== true) {
                return { ok: false, error: 'Restored core data was not durably acknowledged.' };
            }
            if (!beforeSync()) return held();
            if (verifyRestoreGeneration) {
                const verified = await verifyRestoreGeneration(beforeSync);
                if (verified?.ok !== true) return verified || held();
                if (!beforeSync()) return held();
            }
            failure = 'configuration';
            if (await saveConfig.call(window, { immediate: true }) !== true) {
                return { ok: false, error: 'Restored configuration was not durably acknowledged.' };
            }
            if (!beforeSync()) return held();
            // These two existing queues must settle before the next owner runs.
            failure = 'library data';
            if (library && await library.saveLibrary?.({ skipBackup: true }) !== true)
                return {ok:false,error:'Failed to persist restored library data.'};
            if (!beforeSync()) return held();
            failure = 'library connections';
            if (connections && await connections.saveConnections?.({ immediate: true }) !== true)
                return {ok:false,error:'Failed to persist restored library connections.'};
            if (!beforeSync()) return held();

            if (shouldSync) {
                failure = 'active data pack';
                const result = await sync.syncNow(true, restoreGeneration);
                if (result?.ok !== true)
                    return {ok:false,error:result?.error || 'Failed to sync restored state to the active data pack.'};
                if (!currentPlan()) return held();
                // Own advancement is allowed, but only while that exact acknowledged generation still owns Store.
                const settledGeneration = readGeneration();
                if (mode === 'transaction-v3') {
                    const receipt = result.status;
                    if (receipt?.protocol !== mode || !settledGeneration
                        || receipt.generation !== settledGeneration || settledGeneration === restoreGeneration) return held();
                } else if (settledGeneration) return held();
            }
            return currentPlan() ? {ok:true} : held();
        } catch {
            return {ok:false,error:'Restore persistence failed before acknowledgement from '+failure+'.'};
        }
    }

    async function persistAndReloadAfterRestore(options = {}) {
        const persisted = await persistRestoredState(options);
        if (!persisted?.ok) return persisted;

        const reloadUrl = String(options.reloadUrl || '').trim();
        if (reloadUrl) {
            window.location.href = reloadUrl;
            return { ok: true, reloaded: true, reloadUrl };
        }

        location.reload();
        return { ok: true, reloaded: true };
    }

    Object.assign(ns, {
        robustParseJson,
        inspectCanonicalPreparedRestore,
        reserveCanonicalPreparedRestore,
        inspectHeldCanonicalPreparedRestore,
        stageHeldCanonicalPreparedRestore,
        inspectHeldDetachedCoreStage: id => window.EveDataStore?._nativeReservation?.inspectDetachedCoreStage(id),
        claimDetachedCoreStage,
        persistRestoredState,
        persistAndReloadAfterRestore
    });

    ns.sharedRestoreReady = true;
})();
