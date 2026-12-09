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

    async function persistRestoredState(options = {}) {
        if (window.__eveCoreStartupHold) return held();
        const { saveData, saveConfig } = window;
        if (typeof saveData !== 'function' || typeof saveConfig !== 'function') {
            return { ok: false, error: 'Restore persistence owners are unavailable.' };
        }
        const skipRender = options.skipRender !== false;
        const skipSuggestions = options.skipSuggestions !== false;
        const audio = await window.EveAudioflixState?.flush?.('data-transfer-restore');
        if (audio?.written === false) return { ok:false, error:audio.reason || 'Failed to persist restored AudioFlix data.' };
        if (window.__eveCoreStartupHold) return held();
        try {
            if (await saveData.call(window, {
                immediate: true,
                skipRender,
                skipSuggestions,
                source: 'data-transfer-restore',
                meta: { restoredState: true }
            }) !== true) {
                return { ok: false, error: 'Restored core data was not durably acknowledged.' };
            }
            if (window.__eveCoreStartupHold) return held();
            if (await saveConfig.call(window, { immediate: true }) !== true) {
                return { ok: false, error: 'Restored configuration was not durably acknowledged.' };
            }
        } catch {
            return { ok: false, error: 'Restore persistence failed before durable core acknowledgement.' };
        }
        if (window.__eveCoreStartupHold) return held();

        // Library data and bookmark-to-library connections use their own
        // persistence queues. Flush both before modular sync or reload so a
        // restore cannot be overwritten by a stale pre-restore snapshot.
        const librarySaved = await Promise.resolve(
            window.EveLibrary?.Storage?.saveLibrary?.({ skipBackup: true })
        );
        if (librarySaved === false) {
            return { ok: false, error: 'Failed to persist restored library data.' };
        }
        const connectionsSaved = await Promise.resolve(
            window.EveLibrary?.ConnectionsAPI?.saveConnections?.({ immediate: true })
        );
        if (connectionsSaved === false) {
            return { ok: false, error: 'Failed to persist restored library connections.' };
        }

        const config = getAppConfig();
        const shouldSyncModular = options.syncModular !== false
            && isHttpContext()
            && config?.modularStateSyncEnabled !== false
            && typeof window.EveDataStore?.ModularSync?.syncNow === 'function';
        if (shouldSyncModular) {
            const result = await window.EveDataStore.ModularSync.syncNow(true);
            if (result?.ok === false) {
                return {
                    ok: false,
                    error: result.error || 'Failed to sync restored state to the active data pack.'
                };
            }
        }

        return window.__eveCoreStartupHold ? held() : { ok: true };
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
