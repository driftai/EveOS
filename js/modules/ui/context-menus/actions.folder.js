window.EveContextMenuActions = window.EveContextMenuActions || {};

(function () {
    const shared = window.EveContextMenuActions;
    if (shared.folderReady) return;

    function getLiveLinks() {
        if (typeof window.getLiveLinks === 'function') return window.getLiveLinks();
        if (Array.isArray(window.eveState?.links)) return window.eveState.links;
        if (Array.isArray(window.links)) return window.links;
        if (typeof links !== 'undefined' && Array.isArray(links)) return links;
        return [];
    }

    function getActiveWorkspaceId() {
        return window.ctxWsId || ((window.config && window.config.activeWorkspace) || 'main');
    }

    function getCategoryLinks(workspaceId, categoryName) {
        const folderScopeShared = window.EveFolderViewV2?._shared || {};
        if (typeof folderScopeShared.getCategoryLinks === 'function') {
            return folderScopeShared.getCategoryLinks(workspaceId, categoryName);
        }
        const sourceLinks = typeof window.getModalLinks === 'function' ? window.getModalLinks() : getLiveLinks();
        return sourceLinks.filter((link) => link.workspace === workspaceId && link.category === categoryName);
    }

    function collectFolderHierarchy(workspaceId, categoryName, folderId) {
        const folderApi = window.EveBookmarkFolders;
        if (!folderApi) return { items: [], folderIds: [] };
        const folderLinks = getCategoryLinks(workspaceId, categoryName);
        const viewModel = folderApi.buildFolderView(workspaceId, categoryName, folderLinks);
        const nestedIds = new Set(), pending = [folderId];
        while (pending.length) {
            const id = pending.pop();
            if (nestedIds.has(id)) continue;
            nestedIds.add(id);
            const children = viewModel.childrenMap.get(id) || [];
            for (let i = children.length - 1; i >= 0; i--) {
                if (!children[i].isGhost) pending.push(children[i].id);
            }
        }

        let items = [];
        const folderIds = Array.from(nestedIds);
        folderIds.forEach((id) => {
            items = items.concat(viewModel.folderLinks.get(id) || []);
        });
        return { items, folderIds };
    }

    function collectFolderItems(workspaceId, categoryName, folderId) {
        return collectFolderHierarchy(workspaceId, categoryName, folderId).items;
    }

    window.ctxFolderAdd = function () {
        closeAllMenus();
        if (window.ctxCatName && window.ctxFolderId && typeof openAddModalForFolder === 'function') {
            openAddModalForFolder(window.ctxCatName, window.ctxFolderId, getActiveWorkspaceId());
        }
    };

    window.ctxFolderSubfolder = function () {
        closeAllMenus();
        if (!(window.ctxCatName && window.ctxFolderId)) return;
        var wsId = getActiveWorkspaceId();
        if (typeof promptCreateBookmarkFolder === 'function') {
            promptCreateBookmarkFolder(window.ctxCatName, window.ctxFolderId, wsId);
        } else if (typeof openFolderCreator === 'function') {
            openFolderCreator(window.ctxCatName, window.ctxFolderId, wsId);
        }
    };

    window.ctxFolderRename = function () {
        closeAllMenus();
        if (!(window.ctxCatName && window.ctxFolderId)) return;
        var wsId = getActiveWorkspaceId();
        if (typeof promptRenameBookmarkFolder === 'function') {
            promptRenameBookmarkFolder(window.ctxCatName, window.ctxFolderId, wsId);
        } else if (typeof openFolderRenamer === 'function') {
            openFolderRenamer(window.ctxCatName, window.ctxFolderId, wsId);
        }
    };

    window.ctxFolderMap = function () {
        closeAllMenus();
        if (window.ctxCatName && window.ctxFolderId && window.EveFolderViewV2?.openFolderScopedMap) {
            window.EveFolderViewV2.openFolderScopedMap(window.ctxCatName, window.ctxFolderId, getActiveWorkspaceId());
        }
    };

    window.ctxFolderAutoTitle = function () {
        closeAllMenus();
        if (window.ctxCatName && window.ctxFolderId && window.EveFolderViewV2?.openFolderBulkTitle) {
            window.EveFolderViewV2.openFolderBulkTitle(window.ctxCatName, window.ctxFolderId, getActiveWorkspaceId());
        }
    };

    window.ctxFolderAutoLibrary = function () {
        closeAllMenus();
        if (window.ctxCatName && window.ctxFolderId && window.EveFolderViewV2?.openFolderBulkLibraryAuto) {
            window.EveFolderViewV2.openFolderBulkLibraryAuto(window.ctxCatName, window.ctxFolderId, getActiveWorkspaceId());
        }
    };

    window.ctxFolderSubScan = function () {
        closeAllMenus();
        if (!(window.ctxCatName && window.ctxFolderId)) return;
        const hierarchy = collectFolderHierarchy(getActiveWorkspaceId(), window.ctxCatName, window.ctxFolderId);
        shared.performDuplicateScan?.(hierarchy.items, 'Folder Sub-Scan (Duplicates)', hierarchy.folderIds);
    };

    window.ctxCatSubScan = function () {
        closeAllMenus();
        const categoryName = window.ctxCatName;
        if (!categoryName) return showToast('No category selected', 'error');
        const workspaceId = getActiveWorkspaceId();
        
        const catLinks = getCategoryLinks(workspaceId, categoryName);

        const folderApi = window.EveBookmarkFolders;
        let folderIds = [];
        if (folderApi) {
            // Even if catLinks is empty, we must try to find the folders for this card name
            const viewModel = folderApi.buildFolderView(workspaceId, categoryName, catLinks);
            // Collect all folder IDs belonging to this card (real nodes, not ghosts)
            folderIds = (viewModel.nodes || []).filter(n => n && n.id && !n.isGhost).map(n => n.id);
        }

        shared.performDuplicateScan?.(catLinks, `Category Sub-Scan (Duplicates) - ${categoryName}`, folderIds);
    };

    window.ctxFolderExport = function () {
        closeAllMenus();
        if (!(window.ctxCatName && window.ctxFolderId)) return;

        const modal = document.getElementById('folderOperationsModal');
        const title = document.getElementById('folderOperationsTitle');
        const content = document.getElementById('folderOperationsContent');
        if (!(modal && title && content)) return;

        title.textContent = 'Directory Import/Export';
        modal.style.display = 'flex';

        const scope = { workspaceId: getActiveWorkspaceId(), categoryName: window.ctxCatName, folderId: window.ctxFolderId };
        if (typeof window.exportFolderBackupJsonOnly !== 'function' || typeof window.importFolderBackup !== 'function') {
            content.innerHTML = '<p style="color:red;">Folder backup support is unavailable.</p>';
            return;
        }
        content.innerHTML = `
            <p style="margin-top: 0; opacity: 0.8; font-size: 0.9rem;">Backup this specific folder, its nested subfolders, and all of their bookmarks into a JSON data pack.</p>
            <div style="display:flex; gap: 10px; margin-top: 15px;">
                <button class="btn-primary" style="flex:1;" data-folder-export>Export JSON</button>
                <label class="btn-primary" style="flex:1; cursor:pointer; text-align:center; box-sizing:border-box;">
                    Import JSON<input type="file" style="display:none;" accept=".json" data-folder-import>
                </label>
            </div>`;
        const input = content.querySelector('[data-folder-import]');
        const isCurrent = () => modal.style.display !== 'none' && content.querySelector('[data-folder-import]') === input;
        content.querySelector('[data-folder-export]').onclick = () => window.exportFolderBackupJsonOnly(scope);
        input.onchange = () => window.importFolderBackup(input, { ...scope, isCurrent });
    };
    window.ctxFolderBulkPatch = function () {
        closeAllMenus();
        if (!(window.ctxCatName && window.ctxFolderId)) return;

        const modal = document.getElementById('folderOperationsModal');
        const title = document.getElementById('folderOperationsTitle');
        const content = document.getElementById('folderOperationsContent');
        if (!(modal && title && content)) return;

        title.textContent = 'Bulk Patch Library Status';
        const workspaceId = String(getActiveWorkspaceId()), categoryName = String(window.ctxCatName), folderId = String(window.ctxFolderId);
        const library = window.EveLibrary, api = library?.ConnectionsAPI, state = library?.State;
        const statuses = state?.getStatusOptionsForCategory?.(categoryName, workspaceId);
        if (!Array.isArray(statuses) || !statuses.length || !api?.promoteLinkWithData || !api?.findConnectionByLinkId
            || !api?.saveConnections || !library.Storage?.saveLibrary || !window.EveBookmarkFolders) {
            showToast('Library status actions are unavailable.', 'error');
            return;
        }
        const scopedItems = () => [...new Map(collectFolderItems(workspaceId, categoryName, folderId)
            .filter(link => link?.id && String(link.workspace || 'main') === workspaceId && String(link.category || 'Unsorted') === categoryName)
            .map(link => [String(link.id), link])).values()];
        content.innerHTML = `
            <div style="padding: 15px; background: rgba(255,255,255,0.05); border-radius: 6px;">
                <p data-folder-patch-target></p>
                <p>Assign a library status to all bookmarks in this folder and its subfolders. Unlinked bookmarks will be linked automatically.</p>
                <div style="display:flex; flex-direction:column; gap:8px;">
                    <label for="bulkPatchStatusSelect">New Status:</label>
                    <select id="bulkPatchStatusSelect" style="padding: 8px; background: #222; color: #fff;">
                        ${statuses.map(status => `<option value="${status}">${status}</option>`).join('')}
                    </select>
                    <button class="btn-primary" data-folder-patch-apply>Apply Status to Folder</button>
                </div>
            </div>`;
        content.querySelector('[data-folder-patch-target]').textContent = `Folder ${folderId} (${scopedItems().length} bookmarks)`;
        const button = content.querySelector('[data-folder-patch-apply]');
        button.onclick = () => {
            if (modal.style.display === 'none' || content.querySelector('[data-folder-patch-apply]') !== button) return;
            if (window.__eveCoreStartupHold) return showToast('Library writes are currently held.', 'error');
            const status = content.querySelector('#bulkPatchStatusSelect').value;
            if (!state.getStatusOptionsForCategory(categoryName, workspaceId).includes(status)) return showToast('Invalid library status.', 'error');
            const lib = state.getCategoryLibrary(categoryName, workspaceId);
            const dataType = state.getCategoryDataType(categoryName, workspaceId);
            let patched = 0, created = 0, skipped = 0, unchanged = 0;
            for (const link of scopedItems()) {
                let conn = api.findConnectionByLinkId(link.id);
                if (conn && (conn.workspace !== workspaceId || conn.categoryName !== categoryName)) { skipped++; continue; }
                const wasLinked = !!conn;
                if (!conn) {
                    const resolved = library.ConnectionsCore?.findLinkById?.(link.id);
                    if (!resolved || String(resolved.workspace || 'main') !== workspaceId || String(resolved.category || 'Unsorted') !== categoryName) { skipped++; continue; }
                    conn = api.promoteLinkWithData(link.id, { status, mediaTypes: [dataType] }, { silent: true, deferSave: true });
                    if (conn) created++;
                }
                const entry = conn && conn.workspace === workspaceId && conn.categoryName === categoryName
                    && lib.entries.find(item => String(item.id) === String(conn.libraryEntryId));
                if (!entry || !state.getStatusOptionsForMediaTypes(entry.mediaTypes, dataType).includes(status)) { skipped++; continue; }
                if (wasLinked && entry.status === status) { unchanged++; continue; }
                entry.status = status;
                entry.lastEdited = new Date().toISOString();
                patched++;
            }
            if (patched || created) library.Storage.saveLibrary();
            if (created) api.saveConnections();
            if (patched || created) {
                if (typeof saveData === 'function') saveData({ skipSuggestions: true, source: 'folder-library-status-bulk-patched',
                    meta: { workspaceId, categoryName, folderId, updatedCount: patched, skippedCount: skipped } });
                if (typeof renderDashboard === 'function') renderDashboard();
            }
            showToast(`Patched ${patched} items to ${status}${unchanged ? `, ${unchanged} unchanged` : ''}${skipped ? `, ${skipped} skipped` : ''}.`, skipped ? 'warning' : 'success');
            modal.style.display = 'none';
        };
        modal.style.display = 'flex';
    };
    window.ctxFolderDelete = function () {
        closeAllMenus();
        if (window.ctxCatName && window.ctxFolderId && typeof deleteBookmarkFolderPrompt === 'function') {
            deleteBookmarkFolderPrompt(window.ctxCatName, window.ctxFolderId, getActiveWorkspaceId());
        }
    };

    shared.getFolderCategoryLinks = getCategoryLinks;

    shared.folderReady = true;
})();
