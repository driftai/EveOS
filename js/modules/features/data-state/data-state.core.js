/**
 * Unified State Store Facade
 */
window.EveDataStore = window.EveDataStore || {};

(function () {
    const ns = window.EveDataStore;
    if (!ns.captureReady || !ns.applyReady) {
        console.warn('[EveDataStore] Capture/apply helpers missing; store facade not initialized.');
        return;
    }

    function applyReviewedState(state) {
        // Its production replacement owner merges hotkeys and can revive older
        // recovery data. Refuse BEFORE touching any other live Store section.
        if (window.EveAudioflixState) return false;
        const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
        const has = (value, key) => Object.prototype.hasOwnProperty.call(value, key);
        const bookmarks = state?.bookmarks, library = state?.library;
        const incoming = bookmarks?.config, categories = library?.categories;
        const current = ns.getConfig?.(), owner = window.EveLibrary?.State;
        if (state?.metadata?.source !== 'modular-state' || state.metadata.type != null
            || !object(incoming) || has(incoming, 'audioflix') || !object(state?.audioflix)
            || !Array.isArray(bookmarks?.links) || !object(bookmarks?.folders) || !Array.isArray(bookmarks?.pins)
            || !object(categories) || !Array.isArray(library?.connections) || !object(state?.knowledge?.scopedStorage)
            || !object(current) || typeof owner?.getAllLibraries !== 'function'
            || typeof owner?.setAllLibraries !== 'function' || typeof owner?.setCategoryLibrary !== 'function'
            || typeof window.EveLibrary?.ConnectionsAPI?.setAll !== 'function'
            || typeof ns.applyState !== 'function') return false;
        const existing = owner.getAllLibraries();
        if (!object(existing)) return false;
        const obsolete = Object.keys(current).filter(key => key !== 'audioflix' && !has(incoming, key));
        if (obsolete.some(key => Object.getOwnPropertyDescriptor(current, key)?.configurable !== true)) return false;
        // Prepare detached Library contents before touching live state. Preserve
        // the existing AudioFlix section until its established restore owner runs.
        const retained = JSON.parse(JSON.stringify(Object.fromEntries(
            Object.entries(existing).filter(([key]) => has(categories, key)))));
        for (const key of obsolete) delete current[key];
        if (Object.keys(existing).some(key => !has(categories, key))) owner.setAllLibraries(retained);
        return ns.applyState(state) === true;
    }

    window.EveDataStore.Store = {
        captureState: ns.captureState,
        captureStateSections: ns.captureStateSections,
        captureWorkspace: ns.captureWorkspace,
        captureGroup: ns.captureGroup,
        captureCard: ns.captureCard,
        captureFolder: ns.captureFolder,
        captureBookmark: ns.captureBookmark,
        applyState: ns.applyState,
        applyReviewedState,
        applyWorkspaceState: ns.applyWorkspaceState,
        applyCardState: ns.applyCardState,
        applyFolderState: ns.applyFolderState,
        applyBookmarkState: ns.applyBookmarkState
    };
})();
