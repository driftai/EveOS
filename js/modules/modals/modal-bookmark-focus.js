// --- BOOKMARK FOCUS MODAL ACTIONS ---
(function () {
    const focus = window.EveBookmarkFocus;
    if (!focus?.helpersReady) {
        console.warn('[BookmarkFocus] Helpers missing; modal actions not initialized.');
        return;
    }
    const MODAL_ID = focus.MODAL_ID;
    const toId = focus.toId;
    const findLinkById = focus.findLinkById;
    const getCurrentLinkId = focus.getCurrentLinkId;
    const ensureModalAvailable = focus.ensureModalAvailable;
    const openInNewTab = focus.openInNewTab;
    const openBookmarkTarget = focus.openBookmarkTarget || openInNewTab;
    const normalizeTargetOverride = focus.normalizeTargetOverride;
    const getTargetOverrideForOption = focus.getTargetOverrideForOption;
    const refreshTargetSwitcher = focus.refreshTargetSwitcher;
    const refreshFocusContext = focus.refreshFocusContext;
    const refreshHeader = focus.refreshHeader;
    const refreshActionButtons = focus.refreshActionButtons;
    const refreshAudioflixLinks = focus.refreshAudioflixLinks;
    const loadLinkedRecord = focus.loadLinkedRecord;
    const buildLibraryPatch = focus.buildLibraryPatch;
    const buildMetadataPatch = focus.buildMetadataPatch;
    const clickBehaviorApi = window.EveBookmarkClickBehavior;
    const pinApi = window.EveQuickPins;

    function describePinScope(scopeType) {
        if (scopeType === 'folder') return 'Visible only when this bookmark folder card is active.';
        if (scopeType === 'card') return 'Visible only when this bookmark card is active.';
        return 'Visible anywhere on the current tab.';
    }

    function refreshPinControls(link) {
        const select = document.getElementById('bookmarkFocusPinScope');
        const summary = document.getElementById('bookmarkFocusPinSummary');
        const hint = document.getElementById('bookmarkFocusPinHint');
        if (!select || !pinApi?.getBookmarkScopeOptions) return;

        const options = pinApi.getBookmarkScopeOptions(link);
        const selectedScope = pinApi.getBookmarkScopeType?.(link?.id) || 'tab';
        select.innerHTML = options.map((option) => {
            const selected = option.value === selectedScope ? ' selected' : '';
            return `<option value="${option.value}"${selected}>${option.label}</option>`;
        }).join('');
        if (!options.some((option) => option.value === select.value)) {
            select.value = options[0]?.value || 'tab';
        }

        const isPinned = !!pinApi?.isBookmarkPinned?.(link?.id);
        if (summary) summary.textContent = isPinned ? `Current: ${select.options[select.selectedIndex]?.text || 'Tab'}` : 'Applies when pinned';
        if (hint) hint.textContent = describePinScope(select.value);
    }

    function refreshClickBehaviorControls(link) {
        const select = document.getElementById('bookmarkFocusClickBehavior');
        const hint = document.getElementById('bookmarkFocusClickHint');
        const summary = document.getElementById('bookmarkFocusClickSummary');
        if (!select || !clickBehaviorApi?.getModeOptions) return;

        const selectedMode = clickBehaviorApi.getBookmarkMode(link);
        const optionsHtml = clickBehaviorApi.getModeOptions().map((option) => {
            const selected = option.value === selectedMode ? ' selected' : '';
            return `<option value="${option.value}"${selected}>${option.label}</option>`;
        }).join('');
        select.innerHTML = optionsHtml;

        const resolution = clickBehaviorApi.resolveBehaviorForLink(link);
        if (summary) summary.textContent = `Current Result: ${resolution.summary}`;
        if (hint) {
            let nextHint = clickBehaviorApi.describeMode(selectedMode);
            if (selectedMode === 'internal_only' || selectedMode === 'open_only') {
                nextHint += ' Bookmark-level overrides keep Focus available so you can change them again later.';
            }
            hint.textContent = nextHint;
        }
    }

    window.openBookmarkFocusModal = function (linkId, options) {
        const modal = ensureModalAvailable();
        const link = findLinkById(linkId);
        if (!modal || !link) return false;
        if (window.EveDashboardHydrationMemory?.recordCardInteraction) {
            const activeWs = window.eveState?.config?.activeWorkspace
                || (typeof config !== 'undefined' ? config.activeWorkspace : 'main');
            window.EveDashboardHydrationMemory.recordCardInteraction(link.workspace || activeWs || 'main', link.category || 'Unsorted', 'open');
        }

        const focusId = document.getElementById('bookmarkFocusId');
        if (focusId) focusId.value = toId(link.id);

        focus.currentTargetOverride = normalizeTargetOverride
            ? normalizeTargetOverride(link, options)
            : null;
        refreshHeader(link, focus.currentTargetOverride);
        refreshTargetSwitcher?.(link, focus.currentTargetOverride);
        refreshFocusContext?.(link, focus.currentTargetOverride);
        refreshActionButtons(link);
        refreshAudioflixLinks?.(link);
        refreshPinControls(link);
        refreshClickBehaviorControls(link);
        loadLinkedRecord(link.id);
        modal.style.display = 'flex';
        const mapOverlay = document.getElementById('constellation-map-overlay');
        if (mapOverlay && mapOverlay.style.display !== 'none') {
            modal.style.zIndex = '10020';
        }
        return true;
    };

    window.closeBookmarkFocusModal = function () {
        const modal = document.getElementById(MODAL_ID);
        if (modal) modal.style.display = 'none';
        focus.currentTargetOverride = null;
        window.EveAudioflixLinks?.clearPendingScope?.();
    };

    window.handleBookmarkFocusOverlayClick = function (event) {
        if (event?.target?.id === MODAL_ID) {
            window.closeBookmarkFocusModal();
        }
    };

    window.openBookmarkFromDashboard = function (event, linkId, options) {
        if (event?.preventDefault) event.preventDefault();
        if (event?.stopPropagation) event.stopPropagation();

        const link = findLinkById(linkId);
        if (!link) return false;
        const targetOverride = normalizeTargetOverride
            ? normalizeTargetOverride(link, options)
            : null;
        const targetUrl = targetOverride?.url || link.url;
        const targetTitle = targetOverride?.title || link.title;

        const resolution = clickBehaviorApi?.resolveBehaviorForLink
            ? clickBehaviorApi.resolveBehaviorForLink(link)
            : {
                openTarget: ((typeof config !== 'undefined') && !!config.bookmarkClickOpensLink) ? 'newtab' : 'none',
                openLink: (typeof config !== 'undefined') && !!config.bookmarkClickOpensLink,
                openFocus: true
            };
        if (resolution.openTarget && resolution.openTarget !== 'none') {
            openBookmarkTarget(targetUrl, targetTitle, resolution.openTarget);
        }
        if (resolution.openFocus) {
            window.openBookmarkFocusModal(link.id, targetOverride);
        }
        return false;
    };

    window.handleLinkClick = function (event, linkId) {
        return window.openBookmarkFromDashboard(event, linkId);
    };

    window.bookmarkFocusChangeTarget = function (targetKey) {
        const linkId = getCurrentLinkId();
        if (!linkId) return;
        const link = findLinkById(linkId);
        if (!link) return;
        focus.currentTargetOverride = getTargetOverrideForOption
            ? getTargetOverrideForOption(link, targetKey)
            : null;
        refreshHeader(link, focus.currentTargetOverride);
        refreshTargetSwitcher?.(link, focus.currentTargetOverride);
        refreshFocusContext?.(link, focus.currentTargetOverride);
    };

    window.bookmarkFocusSaveClickBehavior = function (mode) {
        const linkId = getCurrentLinkId();
        if (!linkId || !clickBehaviorApi?.setBookmarkMode) return;
        clickBehaviorApi.setBookmarkMode(linkId, mode);
        const nextLink = findLinkById(linkId);
        const modal = ensureModalAvailable();
        if (modal) modal.style.display = 'flex';
        refreshClickBehaviorControls(nextLink);
        showToast('Bookmark click behavior updated', 'success');
    };

    window.bookmarkFocusTogglePin = function () {
        const linkId = getCurrentLinkId();
        if (!linkId) return;
        const scopeSelect = document.getElementById('bookmarkFocusPinScope');
        const scopeType = String(scopeSelect?.value || 'tab').trim() || 'tab';
        if (window.EveQuickPins?.toggleBookmarkPin) {
            window.EveQuickPins.toggleBookmarkPin(linkId, { scopeType });
        } else {
            togglePin(linkId);
        }
        const nextLink = findLinkById(linkId);
        refreshActionButtons(nextLink);
        refreshPinControls(nextLink);
    };

    window.bookmarkFocusSavePinScope = function (scopeType) {
        const linkId = getCurrentLinkId();
        if (!linkId || !pinApi?.isBookmarkPinned) return;
        const normalizedScopeType = String(scopeType || 'tab').trim() || 'tab';
        if (pinApi.isBookmarkPinned(linkId)) {
            pinApi.setBookmarkScopeType?.(linkId, normalizedScopeType);
            showToast('Pin scope updated', 'success');
        }
        const nextLink = findLinkById(linkId);
        refreshPinControls(nextLink);
    };

    window.bookmarkFocusToggleDone = function () {
        const linkId = getCurrentLinkId();
        if (!linkId) return;
        const currentLink = findLinkById(linkId);
        const isTaskEnabled = typeof window.EveBookmarkFolders?.isTaskEnabledForLink === 'function'
            ? !!window.EveBookmarkFolders.isTaskEnabledForLink(currentLink)
            : true;
        if (!isTaskEnabled) return;
        toggleDone(linkId);
        const nextLink = findLinkById(linkId);
        refreshActionButtons(nextLink);
    };

    window.bookmarkFocusOpenAgain = function () {
        const linkId = getCurrentLinkId();
        if (!linkId) return;
        const link = findLinkById(linkId);
        if (!link) return;
        const targetOverride = focus.currentTargetOverride?.linkId === toId(linkId)
            ? focus.currentTargetOverride
            : null;
        const resolution = clickBehaviorApi?.resolveBehaviorForLink
            ? clickBehaviorApi.resolveBehaviorForLink(link)
            : null;
        const openTarget = resolution?.openTarget && resolution.openTarget !== 'none'
            ? resolution.openTarget
            : 'newtab';
        openBookmarkTarget(targetOverride?.url || link.url, targetOverride?.title || link.title, openTarget);
    };

    window.bookmarkFocusDelete = async function () {
        const linkId = getCurrentLinkId();
        if (!linkId) return;
        await deleteLink(linkId);
        const modal = document.getElementById(MODAL_ID);
        if (modal?.style.display === 'flex' && getCurrentLinkId() === linkId && !findLinkById(linkId)) {
            window.closeBookmarkFocusModal();
        }
    };

    window.bookmarkFocusSaveLibrary = function () {
        const linkId = getCurrentLinkId();
        if (!linkId) return;
        const api = window.EveLibrary?.ConnectionsAPI;
        if (!api?.getLinkedEntry || !api?.updateLinkedEntry) {
            showToast('Library connection API is not ready', 'error');
            return;
        }

        const linked = api.getLinkedEntry(linkId);
        if (!linked?.entry) {
            showToast('Bookmark is not linked to a library entry', 'warning');
            return;
        }

        const patch = buildLibraryPatch(linked.entry);
        const didUpdate = api.updateLinkedEntry(linkId, patch);
        if (!didUpdate) {
            showToast('Failed to save library changes', 'error');
            return;
        }
        loadLinkedRecord(linkId);
        showToast('Library entry updated', 'success');
    };

    window.bookmarkFocusRecalibrateMetadata = function () {
        const linkId = getCurrentLinkId();
        if (!linkId) return;

        const link = findLinkById(linkId);
        if (!link) {
            showToast('Bookmark not found', 'error');
            return;
        }

        const sources = Array.isArray(link.sources) ? link.sources : [];
        if (!sources.length) {
            showToast('No attached API sources to recalibrate from', 'warning');
            return;
        }

        const api = window.EveLibrary?.ConnectionsAPI;
        if (!api?.getLinkedEntry || !api?.updateLinkedEntry) {
            showToast('Library connection API is not ready', 'error');
            return;
        }

        const linked = api.getLinkedEntry(linkId);
        if (!linked?.entry) {
            showToast('Bookmark must be linked to the library first', 'warning');
            return;
        }

        const patch = buildMetadataPatch(link, linked.entry);
        const didUpdate = api.updateLinkedEntry(linkId, patch);
        if (!didUpdate) {
            showToast('Metadata recalibration failed', 'error');
            return;
        }
        loadLinkedRecord(linkId);
        showToast(`Recalibrated metadata from ${sources.length} source(s)`, 'success');
    };

    window.addEventListener('eve:library-link-updated', (event) => {
        const modal = document.getElementById(MODAL_ID);
        if (!modal || modal.style.display !== 'flex') return;

        const currentId = getCurrentLinkId();
        const eventId = toId(event?.detail?.linkId);
        if (!currentId || !eventId || currentId !== eventId) return;

        const link = findLinkById(currentId);
        refreshHeader(link, focus.currentTargetOverride);
        refreshTargetSwitcher?.(link, focus.currentTargetOverride);
        refreshFocusContext?.(link, focus.currentTargetOverride);
        refreshActionButtons(link);
        refreshAudioflixLinks?.(link);
        refreshPinControls(link);
        refreshClickBehaviorControls(link);
        loadLinkedRecord(currentId);
    });

    window.addEventListener('keydown', (event) => {
        if (event.key !== 'Escape') return;
        const modal = document.getElementById(MODAL_ID);
        if (!modal || modal.style.display !== 'flex') return;
        window.closeBookmarkFocusModal();
    });
})();
