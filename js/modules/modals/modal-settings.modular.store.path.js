// --- SETTINGS MODULAR STORE PATH ACTIONS ---

function _isHttpSettingsContext() {
    return /^https?:$/i.test(window.location.protocol || '');
}

let modularStorePathRefreshRequestId = 0;
function invalidateModularStorePathRefresh() { modularStorePathRefreshRequestId += 1; }

async function modularSettingsOperationMode() {
    try { return await window.EveDataStore?.ModularSync?.getStoreOperationMode?.() || 'held'; }
    catch { return 'held'; }
}

async function confirmDataPackOverwrite(actionLabel, detailMessage = '') {
    const action = String(actionLabel || 'This action').trim() || 'This action';
    const detail = String(detailMessage || '').trim();
    const firstMessage = `${action} can overwrite your current bookmarks and library${detail ? ` (${detail})` : ''}. Continue?`;
    const secondMessage = `Final confirmation: ${action}? This can revert your active data pack to a previous state.`;
    if (!(await showConfirm(firstMessage))) return false;
    if (!(await showConfirm(secondMessage))) return false;
    return true;
}

async function _activateDataPackFolderViaPicker(options = {}) {
    // Server mode must never fall back to a browser-local destructive activation.
    if (_isHttpSettingsContext()) { showToast('Server data-pack selection held; use the server path action.', 'warning'); return false; }
    if (typeof window.activateDataPackFolderFromPicker !== 'function') {
        showToast('Folder picker activation is unavailable', 'error');
        return false;
    }

    const result = await window.activateDataPackFolderFromPicker(options);
    if (!result?.ok) {
        if (result?.canceled) {
            showToast('Active data pack selection canceled', 'info');
            return false;
        }
        showToast(result?.error || 'Could not load selected data pack folder', 'error');
        return false;
    }

    const tabs = Number(result?.summary?.tabs || 0);
    const cards = Number(result?.summary?.cards || 0);
    const bookmarks = Number(result?.summary?.bookmarks || 0);
    showToast(`Active data pack loaded (${tabs} tabs, ${cards} cards, ${bookmarks} bookmarks).`, 'success');

    if (options?.reload !== false) {
        location.reload();
    } else {
        if (typeof refreshWorkspaceBackupList === 'function') refreshWorkspaceBackupList();
        refreshModularLayerSelectors();
    }
    return true;
}

async function refreshModularStorePathFromServer() {
    const input = document.getElementById('modularStorePathInput');
    if (!input) return;
    if (!_isHttpSettingsContext()) {
        input.value = String(config.modularStateRootPath || '');
        if (typeof refreshModularLayerPathPreview === 'function') refreshModularLayerPathPreview();
        return;
    }
    const requestId = ++modularStorePathRefreshRequestId, draft = input.value;
    let result;
    try { result = await window.EveDataStore?.ModularSync?.getStorePath?.(); } catch { result = null; }
    if (requestId !== modularStorePathRefreshRequestId || input.value !== draft) return;
    // Observations are not persisted configuration changes.
    input.value = result?.ok === true ? String(result.activePath || '') : '';
    if (typeof refreshModularLayerPathPreview === 'function') refreshModularLayerPathPreview();
}

async function applyModularStorePath() {
    if (!_isHttpSettingsContext()) {
        return _activateDataPackFolderViaPicker({
            confirmMessage: 'Set selected folder as active data pack? (Overwrites current bookmarks & library)',
            confirmTwice: true,
            finalConfirmMessage: 'Final confirmation: set this folder as active data pack now? This may revert loaded state.'
        });
    }
    const api = window.EveDataStore?.ModularSync;
    if (!api?.setStorePath || await modularSettingsOperationMode() !== 'legacy') {
        return showToast('Server selection held; reviewed transactional selection is not yet available.', 'warning');
    }
    const input = document.getElementById('modularStorePathInput');
    if (!input) return showToast('Store path input unavailable', 'error');
    const original = input.value;
    let pathValue = String(original || '').trim();
    const createIfMissing = !!document.getElementById('modularStoreCreateIfMissing')?.checked;
    if (!pathValue) {
        let picked;
        try { picked = await api.pickFolderPath?.(''); } catch { return showToast('Server folder picker unavailable.', 'warning'); }
        if (picked?.ok !== true || picked.canceled || !picked.path) return showToast('Server folder not selected.', 'info');
        if (input.value !== original) return showToast('Store path changed; selection canceled.', 'warning');
        pathValue = String(picked.path).trim();
        input.value = pathValue;
    }
    const draft = input.value;
    if (!pathValue || !(await confirmDataPackOverwrite('Set active data-pack folder', pathValue))) {
        return showToast('Set active folder canceled.', 'info');
    }
    if (input.value !== draft || !!document.getElementById('modularStoreCreateIfMissing')?.checked !== createIfMissing
        || await modularSettingsOperationMode() !== 'legacy' || input.value !== draft
        || !!document.getElementById('modularStoreCreateIfMissing')?.checked !== createIfMissing) {
        return showToast('Selection authority or path changed; selection held.', 'warning');
    }
    let result;
    try { result = await api.setStorePath(pathValue, { createIfMissing, bootstrap: true }); }
    catch { return showToast('Selection unconfirmed; inspect server before retry.', 'error'); }
    if (result?.ok !== true) return showToast(result?.error || 'Could not set modular store folder', 'error');
    config.modularStateRootPath = String(result.activePath || pathValue);
    saveConfig();
    await refreshModularStorePathFromServer();
    refreshModularLayerSelectors();
    showToast('Modular store folder updated', 'success');
}

async function pickModularLayerFolderPath(options = {}) {
    const silentOnCancel = !!options.silentOnCancel;
    const picker = window.EveDataStore?.ModularSync?.pickFolderPath;
    if (!picker) {
        if (!silentOnCancel) showToast('Folder picker requires localhost server mode', 'warning');
        return '';
    }

    const input = document.getElementById('modularLayerPathInput');
    const initialPath = String(input?.value || config.modularLayerPath || '').trim();
    if (await modularSettingsOperationMode() !== 'legacy') {
        if (!silentOnCancel) showToast('Folder picker held; enter an explicit path.', 'warning');
        return '';
    }
    const original = input?.value;
    let result;
    try { result = await picker(initialPath); } catch { if (!silentOnCancel) showToast('Server folder picker unavailable.', 'warning'); return ''; }
    if (!result?.ok) {
        if (!silentOnCancel) showToast(result?.error || 'Could not open folder picker', 'error');
        return '';
    }
    if (result.canceled || !result.path) {
        if (!silentOnCancel) showToast('Folder selection canceled', 'info');
        return '';
    }

    if (!input || input.value !== original) return '';
    input.value = result.path;
    if (typeof saveSettingsModularLayerPathDraft === 'function') saveSettingsModularLayerPathDraft();
    if (!silentOnCancel) showToast('Folder path set', 'success');
    return result.path;
}
