/**
 * Unified State Store Capture Helpers
 */
window.EveDataStore = window.EveDataStore || {};
window.EveDataStore.CaptureModules = window.EveDataStore.CaptureModules || {};

(function () {
    const ns = window.EveDataStore;
    if (ns.captureReady) return;

    const modules = ns.CaptureModules;
    // Full backup cloning and shared recovery are independent of scoped capture.
    // Preserve that owner for recovery-only bootstraps; never claim scoped readiness.
    if (!ns.captureCloneReady) {
        if (typeof modules.createCaptureCloneHelpers !== 'function') {
            console.warn('[EveDataStore] Capture clone helpers missing; capture facade not initialized.');
            return;
        }
        const clone = modules.createCaptureCloneHelpers();
        const required = ['captureState', 'captureStateSections', 'getLibraryStateModule',
            'getLibraryStorageModule', 'getConfig', 'getBookmarkFolders', 'cloneQuickPins',
            'cloneConnections', 'normalizeKnowledgeContextKey', 'parseKnowledgeStorageKey'];
        if (!required.every(name => typeof clone?.[name] === 'function') || !Array.isArray(clone.KNOWLEDGE_STORAGE_KEYS)) {
            console.warn('[EveDataStore] Capture clone helpers incomplete; capture facade not initialized.');
            return;
        }
        Object.assign(ns, clone);
        ns.captureCloneReady = true;
    }

    if (typeof modules.createCaptureScopedHelpers !== 'function') return;
    const scoped = modules.createCaptureScopedHelpers(ns);
    const required = ['captureWorkspace', 'captureGroup', 'captureCard', 'captureFolder', 'captureBookmark'];
    if (!required.every(name => typeof scoped?.[name] === 'function')) {
        console.warn('[EveDataStore] Scoped capture helpers incomplete; scoped facade not initialized.');
        return;
    }
    Object.assign(ns, scoped);
    ns.captureReady = true;
})();
