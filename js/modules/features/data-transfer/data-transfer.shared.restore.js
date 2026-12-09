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
            const { EveAudioflixState: audio, EveLibrary: library, EveDataStore: store } = window;
            return [window.EveCoreStorage, window.IDBStore, window.EveStorageRuntime, window.saveData, window.saveConfig,
                audio, audio?.flush, library, library?.Storage, library?.Storage?.saveLibrary,
                library?.ConnectionsAPI, library?.ConnectionsAPI?.saveConnections, store, store?.ModularSync, store?.ModularSync?.syncNow, store?.ModularSync?.captureRestoreGeneration];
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
        const current = restoreOwnerFence();
        const restoreGeneration = window.EveDataStore?.ModularSync?.captureRestoreGeneration?.() ?? '';
        if (!current()) return held();
        let failure = 'AudioFlix recovery';
        try {
            const audio = window.EveAudioflixState;
            if (audio) {
                const result = await audio.flush?.('data-transfer-restore');
                if (result?.written !== true) return {ok:false,error:result?.reason || 'Failed to persist restored AudioFlix data.'};
            }
            if (!current()) return held();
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
            if (!current()) return held();
            failure = 'configuration';
            if (await saveConfig.call(window, { immediate: true }) !== true) {
                return { ok: false, error: 'Restored configuration was not durably acknowledged.' };
            }
            if (!current()) return held();
            // These two existing queues must settle before the next owner runs.
            const library = window.EveLibrary?.Storage, connections = window.EveLibrary?.ConnectionsAPI;
            failure = 'library data';
            if (library && await library.saveLibrary?.({ skipBackup: true }) !== true)
                return {ok:false,error:'Failed to persist restored library data.'};
            if (!current()) return held();
            failure = 'library connections';
            if (connections && await connections.saveConnections?.({ immediate: true }) !== true)
                return {ok:false,error:'Failed to persist restored library connections.'};
            if (!current()) return held();

            const sync = window.EveDataStore?.ModularSync;
            if (options.syncModular !== false && isHttpContext() && getAppConfig()?.modularStateSyncEnabled !== false
                    && typeof sync?.syncNow === 'function') {
                failure = 'active data pack';
                const result = await sync.syncNow(true, restoreGeneration);
                if (result?.ok !== true)
                    return {ok:false,error:result?.error || 'Failed to sync restored state to the active data pack.'};
            }
            return current() ? {ok:true} : held();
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
