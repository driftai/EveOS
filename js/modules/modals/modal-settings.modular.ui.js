// --- SETTINGS MODULAR UI HELPERS ---

let modularLayerPathPreviewRequestId = 0;

function getAllLinksForSettings() {
    if (typeof window.getLiveLinks === 'function') return window.getLiveLinks();
    if (Array.isArray(window.eveState?.links)) return window.eveState.links;
    if (Array.isArray(window.links)) return window.links;
    if (typeof links !== 'undefined' && Array.isArray(links)) return links;
    return [];
}

function getAllWorkspacesForSettings() {
    const workspaces = Array.isArray(config.workspaces) ? config.workspaces : [];
    if (workspaces.length > 0) return workspaces;
    return [{ id: 'main', name: 'Main', icon: 'folder' }];
}

function normalizeBackupSettingsMode(mode) {
    const normalized = String(mode || 'all').toLowerCase();
    const allowed = ['all', 'full', 'group', 'workspace', 'card', 'folder', 'bookmark', 'audioflix', 'modular', 'layer'];
    return allowed.includes(normalized) ? normalized : 'all';
}

function getModularLayerSelectionState() {
    return {
        scope: String(document.getElementById('modularLayerScope')?.value || 'store').toLowerCase(),
        workspaceId: String(document.getElementById('modularLayerWorkspaceSelect')?.value || '').trim(),
        categoryName: String(document.getElementById('modularLayerCategorySelect')?.value || '').trim(),
        folderId: String(document.getElementById('modularLayerFolderSelect')?.value || '').trim(),
        bookmarkId: String(document.getElementById('modularLayerBookmarkSelect')?.value || '').trim()
    };
}

async function refreshModularLayerPathPreview() {
    const input = document.getElementById('modularLayerPathInput');
    if (!input) return '';
    if (!_isHttpSettingsContext()) {
        input.value = String(document.getElementById('modularStorePathInput')?.value
            || config.modularStateRootPath || config.modularLayerPath || '').trim();
        return input.value;
    }
    const requestId = ++modularLayerPathPreviewRequestId, draft = input.value;
    const selection = getModularLayerSelectionState();
    let result;
    try { result = await window.EveDataStore?.ModularSync?.getStorePath?.(selection.scope === 'store' ? {} : selection); }
    catch { result = null; }
    if (requestId !== modularLayerPathPreviewRequestId || input.value !== draft
        || JSON.stringify(selection) !== JSON.stringify(getModularLayerSelectionState())) return '';
    // A held response is not a path; transactional destination must be typed explicitly.
    const transactional = result?.status?.protocol === 'transaction-v3';
    input.value = result?.ok === true && !transactional ? String(result.layerPath || '').trim() : '';
    input.placeholder = transactional ? 'Enter new snapshot destination' : result?.ok === true ? 'Folder path' : 'Path preview unavailable';
    return input.value;
}

function applyBackupSettingsLayout(mode) {
    const normalized = normalizeBackupSettingsMode(mode);
    const select = document.getElementById('backupSettingsMode');
    if (select && select.value !== normalized) {
        select.value = normalized;
    }

    const panels = document.querySelectorAll('#settingsModal [data-backup-panel]');
    if (!panels.length) return;

    const visibleByMode = {
        all: ['full', 'group', 'workspace', 'card', 'folder', 'bookmark', 'audioflix', 'modular', 'layer'],
        full: ['full'],
        group: ['group'],
        workspace: ['workspace'],
        card: ['card'],
        folder: ['folder'],
        bookmark: ['bookmark'],
        audioflix: ['audioflix'],
        modular: ['modular'],
        layer: ['layer']
    };
    const visibleSet = new Set(visibleByMode[normalized] || visibleByMode.all);

    panels.forEach((panel) => {
        const panelKey = panel.getAttribute('data-backup-panel');
        const shouldShow = normalized === 'all' ? true : visibleSet.has(panelKey);
        panel.style.display = shouldShow ? 'block' : 'none';
        panel.setAttribute('aria-hidden', shouldShow ? 'false' : 'true');
    });
}

function updateModularLayerSelectionVisibility() {
    const scope = document.getElementById('modularLayerScope')?.value || 'store';
    const wsSelect = document.getElementById('modularLayerWorkspaceSelect');
    const catSelect = document.getElementById('modularLayerCategorySelect');
    const folderSelect = document.getElementById('modularLayerFolderSelect');
    const bookmarkSelect = document.getElementById('modularLayerBookmarkSelect');
    if (!wsSelect || !catSelect || !folderSelect || !bookmarkSelect) return;

    const showWorkspace = scope === 'tab' || scope === 'card' || scope === 'folder' || scope === 'bookmark';
    const showCategory = scope === 'card' || scope === 'folder' || scope === 'bookmark';
    const showFolder = scope === 'folder';
    const showBookmark = scope === 'bookmark';

    wsSelect.style.display = showWorkspace ? 'block' : 'none';
    catSelect.style.display = showCategory ? 'block' : 'none';
    folderSelect.style.display = showFolder ? 'block' : 'none';
    bookmarkSelect.style.display = showBookmark ? 'block' : 'none';
}

function refreshModularLayerSelectors() {
    const wsSelect = document.getElementById('modularLayerWorkspaceSelect');
    const catSelect = document.getElementById('modularLayerCategorySelect');
    const folderSelect = document.getElementById('modularLayerFolderSelect');
    const bookmarkSelect = document.getElementById('modularLayerBookmarkSelect');
    if (!wsSelect || !catSelect || !folderSelect || !bookmarkSelect) return;

    const allLinks = getAllLinksForSettings();
    const workspaces = getAllWorkspacesForSettings();
    const selectedWorkspace = wsSelect.value || config.modularLayerWorkspaceId || config.activeWorkspace || workspaces[0]?.id || 'main';

    wsSelect.innerHTML = '';
    workspaces.forEach((ws) => {
        const option = document.createElement('option');
        option.value = ws.id;
        option.textContent = ws.name || ws.id;
        wsSelect.appendChild(option);
    });
    wsSelect.value = workspaces.some((ws) => ws.id === selectedWorkspace) ? selectedWorkspace : (workspaces[0]?.id || 'main');

    const categories = [...new Set(
        []
            .concat(
                allLinks
                    .filter((link) => String(link.workspace || 'main') === wsSelect.value)
                    .map((link) => String(link.category || 'Unsorted'))
            )
            .concat(
                typeof window.EveDataTransfer?.getBookmarkFolderScopedKeys === 'function'
                    ? window.EveDataTransfer.getBookmarkFolderScopedKeys()
                        .map((key) => String(key || '').split('::'))
                        .filter((parts) => String(parts[0] || 'main') === String(wsSelect.value || 'main'))
                        .map((parts) => String(parts.slice(1).join('::') || 'Unsorted'))
                    : []
            )
    )].sort((a, b) => a.localeCompare(b));
    const selectedCategory = catSelect.value || config.modularLayerCategoryName || categories[0] || 'Unsorted';
    catSelect.innerHTML = '';
    categories.forEach((category) => {
        const option = document.createElement('option');
        option.value = category;
        option.textContent = category;
        catSelect.appendChild(option);
    });
    if (categories.length > 0) {
        catSelect.value = categories.includes(selectedCategory) ? selectedCategory : categories[0];
    }

    const selectedCard = catSelect.value || selectedCategory;
    const bookmarks = allLinks
        .filter((link) => String(link.workspace || 'main') === wsSelect.value && String(link.category || 'Unsorted') === selectedCard)
        .slice()
        .sort((a, b) => String(a.title || '').localeCompare(String(b.title || '')));
    const selectedBookmark = bookmarkSelect.value || config.modularLayerBookmarkId || (bookmarks[0] ? String(bookmarks[0].id) : '');
    bookmarkSelect.innerHTML = '';
    bookmarks.forEach((link) => {
        const option = document.createElement('option');
        option.value = String(link.id);
        option.textContent = `${link.title || 'Untitled'}${link.url ? ` - ${link.url}` : ''}`;
        bookmarkSelect.appendChild(option);
    });
    if (bookmarks.length > 0) {
        bookmarkSelect.value = bookmarks.some((link) => String(link.id) === String(selectedBookmark))
            ? String(selectedBookmark)
            : String(bookmarks[0].id);
    }
    if (window.EveDataTransfer?.populateFolderSelect) {
        const selectedFolderId = folderSelect.value || config.modularLayerFolderId || '';
        window.EveDataTransfer.populateFolderSelect(folderSelect, wsSelect.value, selectedCard, selectedFolderId);
    }

    wsSelect.onchange = function () {
        if (!_isHttpSettingsContext()) { config.modularLayerWorkspaceId = wsSelect.value; saveConfig(); }
        refreshModularLayerSelectors();
    };
    catSelect.onchange = function () {
        if (!_isHttpSettingsContext()) { config.modularLayerCategoryName = catSelect.value; saveConfig(); }
        refreshModularLayerSelectors();
    };
    folderSelect.onchange = function () {
        if (!_isHttpSettingsContext()) { config.modularLayerFolderId = folderSelect.value; saveConfig(); }
        refreshModularLayerPathPreview();
    };
    bookmarkSelect.onchange = function () {
        if (!_isHttpSettingsContext()) { config.modularLayerBookmarkId = bookmarkSelect.value; saveConfig(); }
        refreshModularLayerPathPreview();
    };

    updateModularLayerSelectionVisibility();
    refreshModularLayerPathPreview();
}

function saveSettingsBackupMode() {
    const mode = normalizeBackupSettingsMode(document.getElementById('backupSettingsMode')?.value || 'all');
    config.backupSettingsMode = mode;
    saveConfig();
    applyBackupSettingsLayout(mode);
    if (typeof renderEditHistoryPanel === 'function') renderEditHistoryPanel();
}

// Collapsible settings sections — every .settings-section can be folded.
// Per-section collapsed state survives modal close/reopen and page reload.
//
// Storage strategy: localStorage is the primary durable source for this
// preference — direct, synchronous, no signature debounce, no config-reference
// scope concerns. We also mirror into config.settingsCollapsedSections so the
// state lands in backup/export bundles.
const SETTINGS_COLLAPSED_LS_KEY = 'eveSettingsCollapsedSections';

function getCollapsedSectionsList() {
    try {
        const raw = localStorage.getItem(SETTINGS_COLLAPSED_LS_KEY);
        if (raw) {
            const parsed = JSON.parse(raw);
            if (Array.isArray(parsed)) return parsed.map(String).filter(Boolean);
        }
    } catch (error) {
        // localStorage may be disabled (private mode, etc.) — fall through.
    }
    // Fall back to config (e.g. after restoring a backup that cleared LS).
    if (typeof config !== 'undefined' && Array.isArray(config?.settingsCollapsedSections)) {
        return config.settingsCollapsedSections.map(String).filter(Boolean);
    }
    return [];
}

function persistCollapsedSections(list) {
    const next = Array.from(new Set(list.map(String))).filter(Boolean);
    try {
        localStorage.setItem(SETTINGS_COLLAPSED_LS_KEY, JSON.stringify(next));
    } catch (error) {
        // localStorage write failed — config mirror below is the fallback.
    }
    if (typeof config !== 'undefined' && config) {
        config.settingsCollapsedSections = next;
        if (typeof saveConfig === 'function') saveConfig({ immediate: true });
    }
}

function toggleSettingsSection(buttonOrEl) {
    const section = buttonOrEl?.closest ? buttonOrEl.closest('.settings-section') : null;
    if (!section) return;
    const isCollapsed = section.classList.toggle('is-collapsed');
    const header = section.querySelector('.settings-section-header');
    if (header) header.setAttribute('aria-expanded', isCollapsed ? 'false' : 'true');

    const key = String(section.getAttribute('data-settings-section') || '').trim();
    if (!key) return;
    const current = new Set(getCollapsedSectionsList());
    if (isCollapsed) current.add(key);
    else current.delete(key);
    persistCollapsedSections(Array.from(current));
}

function applySettingsSectionsCollapsedState() {
    const collapsedKeys = new Set(getCollapsedSectionsList());
    document.querySelectorAll('#settingsModal .settings-section[data-settings-section]').forEach((section) => {
        const key = String(section.getAttribute('data-settings-section') || '').trim();
        const shouldCollapse = key && collapsedKeys.has(key);
        section.classList.toggle('is-collapsed', shouldCollapse);
        const header = section.querySelector('.settings-section-header');
        if (header) header.setAttribute('aria-expanded', shouldCollapse ? 'false' : 'true');
    });
}

window.toggleSettingsSection = toggleSettingsSection;
window.applySettingsSectionsCollapsedState = applySettingsSectionsCollapsedState;

// Cross-link helper: closes Settings, then opens the requested panel so the
// target modal takes focus instead of stacking behind the open settings dialog.
// Uses a registry so dot-path methods (EveConstellationMap.openCurrentViewMap,
// LoadingIndicator.expand) and contextual launchers (library) can be wired
// without inline JS in the template onclick.
const settingsPanelLaunchers = {
    'header-controls': () => window.openHeaderControlsModal?.(),
    'social-manager': () => window.openSocialManagerModal?.(),
    'expanded-search': () => window.openExpandedSearchModal?.(),
    'bulk-operations': () => window.openBulkModal?.(),
    'constellation-map': () => {
        const api = window.EveConstellationMap;
        if (api?.openCurrentViewMap) api.openCurrentViewMap();
        else if (api?.openAllMap) api.openAllMap();
        else if (typeof showToast === 'function') showToast('Constellation Map isn\'t loaded yet.', 'warning');
    },
    'gemini': () => {
        // Gemini lives inside the search-monitor loading indicator;
        // expanding the indicator reveals its panel.
        const expand = window.LoadingIndicator?.expand;
        if (typeof expand === 'function') {
            expand();
            setTimeout(() => {
                document.getElementById('gemini-placeholder')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
            }, 200);
        } else if (typeof window.__loadDeferredScriptsNow === 'function') {
            // Loading indicator is deferred — rush-load it then try again.
            window.__loadDeferredScriptsNow().then(() => {
                setTimeout(() => window.LoadingIndicator?.expand?.(), 80);
            }).catch(() => {});
        } else if (typeof showToast === 'function') {
            showToast('Gemini panel isn\'t loaded yet.', 'warning');
        }
    },
    'scratchpad': () => window.toggleScratchpad?.(),
    'library': () => {
        // Library lives inside Unidex view — switching to Unidex exposes the
        // whole datapack's library and lets the user navigate down into any
        // card, folder, or bookmark from there.
        if (typeof window.openUnidexView === 'function') {
            window.openUnidexView();
        } else if (typeof showToast === 'function') {
            showToast('Library view isn\'t available yet.', 'warning');
        }
    }
};

function openSettingsLinkedPanel(targetKey) {
    let launcher = null;
    if (typeof targetKey === 'function') {
        launcher = targetKey;
    } else if (typeof targetKey === 'string') {
        const key = targetKey.trim();
        if (settingsPanelLaunchers[key]) {
            launcher = settingsPanelLaunchers[key];
        } else if (typeof window[key] === 'function') {
            launcher = window[key];
        }
    }
    if (typeof launcher !== 'function') {
        if (typeof showToast === 'function') showToast('That panel isn\'t available yet.', 'warning');
        return;
    }
    if (typeof closeModals === 'function') closeModals();
    setTimeout(() => {
        try { launcher(); } catch (error) { console.warn('[Settings] linked panel failed', error); }
    }, 0);
}
window.openSettingsLinkedPanel = openSettingsLinkedPanel;

function saveSettingsModularSyncEnabled() {
    config.modularStateSyncEnabled = !!document.getElementById('modularSyncToggle')?.checked;
    saveConfig();
    if (window.EveDataStore?.ModularSync?.setEnabled) {
        const applied = window.EveDataStore.ModularSync.setEnabled(config.modularStateSyncEnabled);
        if (applied === false && config.modularStateSyncEnabled) {
            showToast('Modular sync requires server mode (localhost or LAN URL)', 'info');
        }
    }
}

function saveSettingsModularSyncInterval() {
    const raw = document.getElementById('modularSyncIntervalMs')?.value;
    const interval = clampNumber(raw, 2000, 60000);
    config.modularStateSyncIntervalMs = interval;
    saveConfig();
    if (window.EveDataStore?.ModularSync?.setIntervalMs) {
        window.EveDataStore.ModularSync.setIntervalMs(interval);
    }
}

function saveSettingsModularSyncConflictStrategy() {
    const value = document.getElementById('modularSyncConflictStrategy')?.value === 'local_wins'
        ? 'local_wins'
        : 'remote_wins';
    config.modularStateConflictStrategy = value;
    saveConfig();
    if (window.EveDataStore?.ModularSync?.setConflictStrategy) {
        window.EveDataStore.ModularSync.setConflictStrategy(value);
    }
}

function saveSettingsModularStorePathDraft() {
    if (_isHttpSettingsContext()) { invalidateModularStorePathRefresh(); return; }
    const value = String(document.getElementById('modularStorePathInput')?.value || '').trim();
    config.modularStateRootPath = value;
    saveConfig();
}

function saveSettingsModularLayerPathDraft() {
    if (_isHttpSettingsContext()) { modularLayerPathPreviewRequestId += 1; return; }
    const value = String(document.getElementById('modularLayerPathInput')?.value || '').trim();
    config.modularLayerPath = value;
    saveConfig();
}

function saveSettingsModularLayerScope() {
    const scope = String(document.getElementById('modularLayerScope')?.value || 'store').toLowerCase();
    if (!_isHttpSettingsContext()) { config.modularLayerScope = scope; saveConfig(); }
    updateModularLayerSelectionVisibility();
    refreshModularLayerPathPreview();
}

function getModularLayerScopeInputs() {
    const scope = String(document.getElementById('modularLayerScope')?.value || 'store').toLowerCase();
    const workspaceId = String(document.getElementById('modularLayerWorkspaceSelect')?.value || '').trim();
    const categoryName = String(document.getElementById('modularLayerCategorySelect')?.value || '').trim();
    const folderId = String(document.getElementById('modularLayerFolderSelect')?.value || '').trim();
    const bookmarkId = String(document.getElementById('modularLayerBookmarkSelect')?.value || '').trim();
    const layerPath = String(document.getElementById('modularLayerPathInput')?.value || '').trim();
    return { scope, workspaceId, categoryName, folderId, bookmarkId, layerPath };
}

window.refreshModularLayerPathPreview = refreshModularLayerPathPreview;

