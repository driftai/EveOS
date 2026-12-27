window.EveBookmarkFolders = window.EveBookmarkFolders || {};

(function (ns) {
    const api = ns._management = ns._management || {};
    if (!api.dropActionsReady) {
        console.warn('[EveBookmarkFolders] Drop actions missing; drop facade not initialized.');
        return;
    }

    if (!window.__eveBookmarkFolderEditorBinding) {
        window.__eveBookmarkFolderEditorBinding = true;
        const refreshCategoryFolders = (event) => {
            if (event.target?.id === 'newCategory') api.refreshEditorFolderSelect();
        };
        document.addEventListener('input', refreshCategoryFolders);
        document.addEventListener('change', refreshCategoryFolders);
    }

    api.dropReady = true;
})(window.EveBookmarkFolders);
