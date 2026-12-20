window.openRenameModal = function (oldName, selectedWorkspace) {
    const workspaceId = arguments.length > 1
        ? String(selectedWorkspace || '').trim()
        : String(window.ctxWsId || window.config?.activeWorkspace || 'main').trim();
    if (!workspaceId || !String(oldName || '').trim()) return;
    const source = document.getElementById('oldCatName');
    source.value = oldName;
    source.dataset.workspace = workspaceId;
    document.getElementById('renameInput').value = oldName;
    document.getElementById('renameModal').style.display = 'flex';
    document.getElementById('renameInput').focus();
};

function getRenameLiveLinks() {
    if (typeof window.getLiveLinks === 'function') return window.getLiveLinks();
    if (Array.isArray(window.eveState?.links)) return window.eveState.links;
    if (Array.isArray(window.links)) return window.links;
    if (typeof links !== 'undefined' && Array.isArray(links)) return links;
    return [];
}

function setRenameLiveLinks(nextLinks) {
    if (typeof window.setLiveLinks === 'function') return window.setLiveLinks(nextLinks);
    if (window.eveState) window.eveState.links = nextLinks;
    window.links = nextLinks;
    if (typeof links !== 'undefined') links = nextLinks;
    return nextLinks;
}

window.confirmRename = function () {
    const source = document.getElementById('oldCatName');
    const o = source.value.trim();
    const name = document.getElementById('renameInput').value.trim();
    // Legacy callers can populate the fields directly without opening the dialog.
    const workspaceId = source.dataset.workspace ?? String(window.ctxWsId || window.config?.activeWorkspace || 'main').trim();
    if (!workspaceId || !o) return;
    if (!name) return showToast("Name required", "warning");
    if (name !== o) {
        if (typeof transferCategoryScopedConfig !== 'function'
            || typeof window.EveBookmarkFolders?.renameCategoryScope !== 'function'
            || typeof window.EveBookmarkFolders?.renameCardTaskScope !== 'function'
            || typeof window.EveCategoryOrder?.renameCategory !== 'function') {
            return showToast('Category tools are unavailable. Nothing was renamed.', 'error');
        }
        // Legacy task flags expand from the original link and folder scopes.
        window.EveBookmarkFolders.renameCardTaskScope(workspaceId, o, name);
        const liveLinks = getRenameLiveLinks();
        liveLinks.forEach(l => {
            if (String(l?.workspace || 'main').trim() !== workspaceId) return;
            if (String(l?.category || 'Unsorted').trim() !== String(o || 'Unsorted').trim()) return;
            l.category = name;
            window.EveLibrary?.ConnectionsAPI?.syncFromLink?.(l.id);
        });
        setRenameLiveLinks(liveLinks);
        window.EveBookmarkFolders.renameCategoryScope(workspaceId, o, name);
        window.EveCategoryOrder.renameCategory(workspaceId, o, name);
        transferCategoryScopedConfig(workspaceId, o, workspaceId, name);
        saveConfig({
            source: 'category-rename-config',
            meta: { workspaceId: workspaceId, oldCategoryName: o, categoryName: name }
        });
        saveData({
            source: 'category-rename-links',
            meta: { workspaceId: workspaceId, oldCategoryName: o, categoryName: name }
        });
    }
    source.value = '';
    delete source.dataset.workspace;
    closeModals();
};

window.handleRenameEnter = function (e) { if (e.key === 'Enter') confirmRename(); };
