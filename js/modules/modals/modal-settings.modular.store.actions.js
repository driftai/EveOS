// --- SETTINGS MODULAR STORE WORKFLOW ACTIONS ---

async function backupModularLayerToFolder() {
    if (!window.EveDataStore?.ModularSync?.backupLayer) {
        return showToast('Modular sync module not loaded', 'error');
    }
    let { scope, workspaceId, categoryName, folderId, bookmarkId, layerPath } = getModularLayerScopeInputs();
    const api = window.EveDataStore.ModularSync;
    const mode = await modularSettingsOperationMode();
    if (mode === 'transaction-v3') {
        if (scope !== 'store' || !layerPath) return showToast('Exact snapshot requires Store scope and a new destination path.', 'warning');
        let active;
        try { active = await api.getStorePath(); } catch { return showToast('Storage path unverified; snapshot held.', 'warning'); }
        if (active?.ok !== true || active.status?.protocol !== 'transaction-v3' || active.selection?.layer !== 'store'
            || layerPath === active.activePath || layerPath === active.rootPath) return showToast('Full-store snapshot target not verified.', 'warning');
        if (!(await showConfirm(`Create an exact full-store snapshot at ${layerPath}? Existing destinations are never overwritten.`))) {
            return showToast('Snapshot canceled.', 'info');
        }
        const current = getModularLayerScopeInputs();
        if (current.scope !== 'store' || current.layerPath !== layerPath) return showToast('Snapshot destination or scope changed; held.', 'warning');
        // Existing AP8 API rechecks generation, clean local baseline and destination acknowledgement.
        let result;
        try { result = await api.backupLayer({ mode: 'exact-snapshot-v1', layer: 'store', destinationPath: layerPath, overwrite: false }); }
        catch { return showToast('Snapshot unconfirmed; inspect destination before retry.', 'error'); }
        if (result?.ok !== true || result.layer !== 'store' || result.destinationPath !== layerPath
            || !/^[1-9][0-9]{0,17}:[0-9a-f]{64}$/.test(result.sourceFingerprint || '')) {
            return showToast(result?.error || 'Snapshot unconfirmed; inspect destination before retry.', 'error');
        }
        return showToast('Exact full-store snapshot created', 'success');
    }
    if (mode !== 'legacy') return showToast('Storage authority unavailable; backup held.', 'warning');
    const hasServerPicker = !!window.EveDataStore?.ModularSync?.pickFolderPath;
    if (hasServerPicker) {
        layerPath = await pickModularLayerFolderPath({ silentOnCancel: true });
        if (!layerPath) {
            return showToast('Backup canceled: folder not selected.', 'info');
        }
    } else if (!layerPath) {
        return showToast('Set Folder Path in Copy Between Packs (Advanced) before running server folder backups.', 'warning');
    }
    if ((scope === 'tab' || scope === 'card' || scope === 'folder' || scope === 'bookmark') && !workspaceId) {
        return showToast('Select a workspace for this layer backup', 'warning');
    }
    if ((scope === 'card' || scope === 'folder' || scope === 'bookmark') && !categoryName) {
        return showToast('Select a card for this layer backup', 'warning');
    }
    if (scope === 'folder' && !folderId) {
        return showToast('Select a folder for this layer backup', 'warning');
    }
    if (scope === 'bookmark' && !bookmarkId) {
        return showToast('Select a bookmark for this layer backup', 'warning');
    }

    const result = await window.EveDataStore.ModularSync.backupLayer({
        layer: scope,
        workspaceId,
        categoryName,
        folderId,
        bookmarkId,
        destinationPath: layerPath
    });
    if (!result?.ok) {
        return showToast(result?.error || 'Layer backup failed', 'error');
    }

    const input = document.getElementById('modularLayerPathInput');
    if (input) input.value = layerPath;
    config.modularLayerPath = layerPath;
    saveConfig();
    showToast('Layer folder backup created', 'success');
}

async function importModularLayerFromFolder() {
    if (!window.EveDataStore?.ModularSync?.importLayer) {
        return showToast('Modular sync module not loaded', 'error');
    }
    if (await modularSettingsOperationMode() !== 'legacy') return showToast('Import held; reviewed transactional restore required.', 'warning');
    const { scope, workspaceId, categoryName, folderId, bookmarkId, layerPath } = getModularLayerScopeInputs();
    if (!layerPath) {
        return showToast('Enter a source folder path to import from', 'warning');
    }
    if ((scope === 'tab' || scope === 'card' || scope === 'folder' || scope === 'bookmark') && !workspaceId) {
        return showToast('Select a workspace for this layer import', 'warning');
    }
    if ((scope === 'card' || scope === 'folder' || scope === 'bookmark') && !categoryName) {
        return showToast('Select a card for this layer import', 'warning');
    }
    if (scope === 'folder' && !folderId) {
        return showToast('Select a folder for this layer import', 'warning');
    }
    if (scope === 'bookmark' && !bookmarkId) {
        return showToast('Select a bookmark for this layer import', 'warning');
    }

    const result = await window.EveDataStore.ModularSync.importLayer({
        layer: scope,
        workspaceId,
        categoryName,
        folderId,
        bookmarkId,
        sourcePath: layerPath
    });
    if (!result?.ok) {
        return showToast(result?.error || 'Layer import failed', 'error');
    }

    config.modularLayerPath = layerPath;
    saveConfig();
    refreshModularLayerSelectors();
    if (typeof refreshWorkspaceBackupList === 'function') refreshWorkspaceBackupList();
    showToast('Layer folder imported into active modular store', 'success');
}

async function syncModularStateNow() {
    if (!window.EveDataStore?.ModularSync?.syncNow) {
        return showToast('Modular sync module not loaded', 'error');
    }
    const confirmed = await confirmDataPackOverwrite('Save UI state to active modular store');
    if (!confirmed) {
        return showToast('Save to modular store canceled.', 'info');
    }
    let result;
    try { result = await window.EveDataStore.ModularSync.syncNow(true); }
    catch { return showToast('Save unconfirmed; inspect storage before retry.', 'error'); }
    const ok = result === true || result?.ok === true;
    showToast(ok ? 'Modular store saved' : result?.error || 'Could not verify modular store save', ok ? 'success' : 'error');
}

async function pullModularStateNow() {
    if (_isHttpSettingsContext()) {
        if (!window.EveDataStore?.ModularSync?.pullNow) return showToast('Server load unavailable; no local fallback.', 'warning');
        const confirmed = await confirmDataPackOverwrite('Load from active modular store');
        if (!confirmed) {
            return showToast('Load from modular store canceled.', 'info');
        }
        let result;
        try { result = await window.EveDataStore.ModularSync.pullNow(true); }
        catch { return showToast('Load unconfirmed; inspect storage before retry.', 'error'); }
        const ok = result === true || result?.ok === true;
        showToast(ok ? 'Loaded modular state' : result?.error || 'No verified modular load; state may be unchanged or held.', ok ? 'success' : 'warning');
        return;
    }

    await _activateDataPackFolderViaPicker({
        confirmMessage: 'Load selected data-pack folder as active data? (Overwrites current bookmarks & library)',
        confirmTwice: true,
        finalConfirmMessage: 'Final confirmation: load this selected data-pack now? This may revert loaded state.'
    });
}

async function normalizeModularBookmarkTitles() {
    if (!window.EveDataStore?.ModularSync?.normalizeBookmarkFilenames) {
        return showToast('Modular sync module not loaded', 'error');
    }
    const result = await window.EveDataStore.ModularSync.normalizeBookmarkFilenames();
    if (!result?.ok) {
        return showToast(result?.error || 'Could not normalize bookmark filenames', 'error');
    }
    showToast('Bookmark filenames normalized from id + title', 'success');
}

async function sendModularStateToGemini() {
    const modeSelect = document.getElementById('modularGeminiMode');
    const mode = modeSelect?.value === 'full' ? 'full' : 'summary';
    config.modularGeminiMode = mode;
    saveConfig();

    if (!window.EveDataStore?.ModularSync?.sendContextToGemini) {
        return showToast('Modular Gemini bridge not loaded', 'error');
    }
    const result = await window.EveDataStore.ModularSync.sendContextToGemini(mode, 30);
    if (!result?.ok) {
        return showToast(result?.error || 'Could not send modular context to Gemini', 'error');
    }
    if (result.sent) {
        return showToast(`Sent ${mode} modular context to Gemini`, 'success');
    }
    if (result.copied) {
        return showToast('Gemini context copied to clipboard (send manually)', 'info');
    }
    showToast('Gemini context prepared', 'info');
}
