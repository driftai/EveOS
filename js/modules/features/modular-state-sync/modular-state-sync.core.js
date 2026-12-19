// --- Modular State Sync ---
window.EveDataStore = window.EveDataStore || {};

(function () {
    const ns = window.EveDataStore._modularSync = window.EveDataStore._modularSync || {};
    if (ns.facadeReady) return;
    if (!ns.sharedReady || !ns.engineReady || !ns.apiReady) {
        console.warn('[ModularStateSync] Helpers missing; facade not initialized.');
        return;
    }

    window.EveDataStore.ModularSync = {
        init: ns.init,
        syncNow: ns.syncNow,
        captureRestoreGeneration: () => ns.state.transactionGeneration || '',
        prepareRestoreGenerationGuard: ns.prepareRestoreGenerationGuard,
        pullNow: ns.pullNow,
        normalizeBookmarkFilenames: ns.normalizeBookmarkFilenames,
        getCurrentGeminiContextScope: ns.getCurrentGeminiContextScope,
        describeWorkspaceTabPath: ns.describeWorkspaceTabPath,
        fetchGeminiContext: ns.fetchGeminiContext,
        sendContextToGemini: ns.sendContextToGemini,
        getGeminiContextCardOptions: ns.getGeminiContextCardOptions,
        sendDataStreamToGemini: ns.sendDataStreamToGemini,
        getDataStreamInsightLog: ns.getDataStreamInsightLog,
        recordDataStreamMarker: ns.recordDataStreamMarker,
        recordDataStreamEvent: ns.recordDataStreamEvent,
        buildSelectiveContext: ns.buildSelectiveContext,
        sendSelectiveContext: ns.sendSelectiveContext,
        mutationMatchesScope: ns.mutationMatchesScope,
        buildDataStreamContext: ns.buildDataStreamContext,
        getStoreOperationMode: ns.getStoreOperationMode,
        getStorePath: ns.getStorePath,
        pickFolderPath: ns.pickFolderPath,
        setStorePath: ns.setStorePath,
        backupLayer: ns.backupLayer,
        importLayer: ns.importLayer,
        inspectTransactionRecovery: ns.inspectTransactionRecovery,
        reviewStoreSelection: ns.reviewStoreSelection,
        inspectReviewedSelection: ns.inspectReviewedSelection,
        resolveTransactionRecovery: ns.resolveTransactionRecovery,
        setEnabled: ns.setEnabled,
        setIntervalMs: ns.setIntervalMs,
        setConflictStrategy: ns.setConflictStrategy,
        isEnabled: ns.isEnabled,
        getIntervalMs: ns.getIntervalMs,
        getConflictStrategy: ns.getConflictStrategy
    };

    if (document.readyState === 'loading') {
        window.addEventListener('load', ns.init);
    } else {
        setTimeout(ns.init, 0);
    }

    ns.facadeReady = true;
})();
