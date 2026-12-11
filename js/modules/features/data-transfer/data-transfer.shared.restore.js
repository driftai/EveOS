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
        persistRestoredState,
        persistAndReloadAfterRestore
    });

    ns.sharedRestoreReady = true;
})();
