// Unidex View Entry Builders Module
window.UnidexViewModules = window.UnidexViewModules || {};

(function () {
    function identity(value) {
        return value;
    }

    function getIdentifierIds(link) {
        if (typeof window.EveBookmarkIdentifiers?.getIdentifiersForLink === 'function') {
            return window.EveBookmarkIdentifiers.getIdentifiersForLink(link);
        }
        return Array.isArray(link?.identifiers)
            ? link.identifiers.map(function (id) { return String(id || '').trim(); }).filter(Boolean)
            : [];
    }

    function buildIdentifierGroups(entries) {
        const identifierApi = window.EveBookmarkIdentifiers || {};
        const definitions = typeof identifierApi.getDefinitions === 'function'
            ? identifierApi.getDefinitions()
            : [];
        const definitionGroups = (Array.isArray(definitions) ? definitions : []).map(function (definition) {
            return {
                id: String(definition?.id || '').trim(),
                label: String(definition?.label || definition?.id || 'Identifier').trim(),
                links: []
            };
        }).filter(function (group) {
            return !!group.id;
        });
        const groupById = new Map(definitionGroups.map(function (group) {
            return [group.id, group];
        }));
        const unidentifiedLinks = [];

        (Array.isArray(entries) ? entries : []).forEach(function (link) {
            const ids = getIdentifierIds(link);
            if (!ids.length) {
                unidentifiedLinks.push(link);
                return;
            }
            ids.forEach(function (id) {
                if (!groupById.has(id)) {
                    const fallbackGroup = { id, label: id, links: [] };
                    groupById.set(id, fallbackGroup);
                    definitionGroups.push(fallbackGroup);
                }
                groupById.get(id).links.push(link);
            });
        });

        const populatedGroups = definitionGroups.filter(function (group) {
            return group.links.length > 0;
        });
        if (unidentifiedLinks.length) {
            populatedGroups.push({
                id: '__unidentified__',
                label: 'No Identifier',
                links: unidentifiedLinks
            });
        }
        return populatedGroups;
    }

    window.UnidexViewModules.buildIdentifierGroups = buildIdentifierGroups;

    window.UnidexViewModules.createEntryBuilders = function createEntryBuilders(deps) {
        const encodeParam = deps?.encodeParam || identity;
        const escapeHtml = deps?.escapeHtml || identity;
        const getDomain = deps?.getDomain || (() => '');
        const truncateText = deps?.truncateText || (value => String(value || ''));
        const getLinkedLibraryEntry = deps?.getLinkedLibraryEntry || (() => null);
        const getEntryConfidence = deps?.getEntryConfidence || (() => null);
        const getMediaTypeLabel = deps?.getMediaTypeLabel || (() => '');
        const getProgressLabel = deps?.getProgressLabel || (() => '');
        const buildBookmarkIconHtml = deps?.buildBookmarkIconHtml || (() => '<span class="unidex-entry-bookmark-icon-fallback">&#128279;</span>');

        function buildEntriesHtml(entryLinks, taskMode, layoutMode, options) {
            const entryOptions = options || {};
            const renderItemsOnly = !!entryOptions.renderItemsOnly;
            const densityMode = String(entryOptions.densityMode || 'comfortable').trim().toLowerCase();
            const normalizedDensity = densityMode === 'compact' || densityMode === 'atlas'
                ? densityMode
                : 'comfortable';
            if (entryLinks.length === 0) {
                if (renderItemsOnly) return '';
                return `
                <div class="unidex-empty-state">
                    <h3>No Entries Found</h3>
                    <p>This card has no bookmarks for the current search.</p>
                </div>
            `;
            }

            const isGridLayout = String(layoutMode || '') === 'grid';
            const isCompactViewport = window.matchMedia('(max-width: 900px)').matches;
            const compactFactor = normalizedDensity === 'atlas'
                ? 0.68
                : (normalizedDensity === 'compact' ? 0.82 : 1);
            const rowCoverWidth = Math.max(52, Math.round((isCompactViewport ? 72 : 84) * compactFactor));
            const rowCoverHeight = Math.max(86, Math.round((isCompactViewport ? 132 : 156) * compactFactor));
            const rowImageHeight = Math.round(rowCoverHeight * 1.32);
            const rowImageOffset = Math.round((rowImageHeight - rowCoverHeight) / 2);
            const gridCoverBaseHeight = normalizedDensity === 'atlas'
                ? 144
                : (normalizedDensity === 'compact' ? 176 : 218);
            const gridCoverHeight = Math.max(128, Math.round(gridCoverBaseHeight * (isCompactViewport ? 0.86 : 1)));

            function buildIdentifierGroupedEntriesHtml(links) {
                const identifierApi = window.EveBookmarkIdentifiers || {};
                const populatedGroups = buildIdentifierGroups(links);
                if (!populatedGroups.length) return renderEntryItems(links);

                return populatedGroups.map(function (group) {
                    const safeGroupLabel = escapeHtml(group.label || 'Identifier');
                    const safeGroupId = escapeHtml(group.id || '');
                    const badgeHtml = group.id === '__unidentified__'
                        ? `<span class="unidex-identifier-group-fallback">${safeGroupLabel}</span>`
                        : (typeof identifierApi.buildBadgeHtml === 'function'
                            ? identifierApi.buildBadgeHtml([group.id])
                            : `<span class="unidex-identifier-group-fallback">${safeGroupLabel}</span>`);
                    return `
                    <section class="unidex-identifier-group" data-identifier-id="${safeGroupId}">
                        <header class="unidex-identifier-group-header">
                            <div class="unidex-identifier-group-title">${badgeHtml || `<span class="unidex-identifier-group-fallback">${safeGroupLabel}</span>`}</div>
                            <span class="unidex-identifier-group-count">${group.links.length} bookmark${group.links.length === 1 ? '' : 's'}</span>
                        </header>
                        <div class="unidex-identifier-group-body">
                            ${renderEntryItems(group.links)}
                        </div>
                    </section>
                `;
                }).join('');
            }

            function renderEntryItems(links) {
                return (Array.isArray(links) ? links : []).map(function (link) {
                const encodedId = encodeParam(link.id);
                const entityLinkRaw = window.EveOS?.NebulaJsonLink?.createLink
                    ? window.EveOS.NebulaJsonLink.createLink(link)
                    : (window.EveOS?.SearchAdvanced?.NebulaJsonLink?.createLink
                        ? window.EveOS.SearchAdvanced.NebulaJsonLink.createLink(link)
                        : (window.NebulaJsonLink?.createLink ? window.NebulaJsonLink.createLink(link) : ''));
                const safeEntityLink = escapeHtml(entityLinkRaw);
                const safeTitle = escapeHtml(link.title || 'Untitled');
                const hoverText = escapeHtml(truncateText(String(link.title || 'Untitled').toUpperCase(), 34));
                const safeDomain = escapeHtml(getDomain(link.url));
                const effectiveTaskMode = typeof entryOptions.resolveTaskMode === 'function'
                    ? !!entryOptions.resolveTaskMode(link, taskMode)
                    : !!taskMode;
                const rawCategoryLabel = typeof entryOptions.getCategoryLabel === 'function'
                    ? entryOptions.getCategoryLabel(link)
                    : (link.category || 'Unsorted');
                const showCategoryTag = !!entryOptions.includeCategoryTag;
                const safeCategoryLabel = showCategoryTag
                    ? escapeHtml(String(rawCategoryLabel || 'Unsorted'))
                    : '';
                const isPinned = !!window.EveQuickPins?.isBookmarkPinned?.(link.id);
                const libraryEntry = getLinkedLibraryEntry(link.id);
                const isLibraryLinked = !!libraryEntry;
                const confidenceValue = isLibraryLinked ? getEntryConfidence(libraryEntry) : null;
                const libraryStatusRaw = String(libraryEntry?.status || '').trim();
                const libraryRatingRaw = String(libraryEntry?.rating || '').trim();
                const libraryAuthorRaw = String(libraryEntry?.author || '').trim();
                const libraryGenreRaw = String(libraryEntry?.genre || '').trim();
                const summaryLimit = normalizedDensity === 'atlas'
                    ? 90
                    : (normalizedDensity === 'compact' ? 140 : 220);
                const librarySummaryRaw = truncateText(libraryEntry?.summary, summaryLimit);
                const libraryLanguageRaw = String(libraryEntry?.language || '').trim();
                const libraryMediaTypeRaw = getMediaTypeLabel(libraryEntry);
                const progressRaw = getProgressLabel(libraryEntry);
                const coverUrlRaw = String(
                    window.EveBookmarkCovers?.getDisplayCover?.(link, libraryEntry?.image || libraryEntry?.imageUrl)
                    || link?.coverImage
                    || libraryEntry?.image
                    || libraryEntry?.imageUrl
                    || ''
                ).trim();
                const confidenceLabelRaw = Number.isFinite(confidenceValue) ? confidenceValue.toFixed(2) : '';
                const libraryStatus = escapeHtml(libraryStatusRaw || 'No status');
                const libraryRating = escapeHtml(libraryRatingRaw || '-');
                const libraryAuthor = escapeHtml(libraryAuthorRaw);
                const libraryGenre = escapeHtml(libraryGenreRaw);
                const librarySummary = escapeHtml(librarySummaryRaw);
                const libraryLanguage = escapeHtml(libraryLanguageRaw);
                const libraryMediaType = escapeHtml(libraryMediaTypeRaw);
                const libraryProgress = escapeHtml(progressRaw);
                const confidenceLabel = escapeHtml(confidenceLabelRaw);
                const canDisplayCover = typeof window.EveBookmarkCovers?.isDisplayableCoverUrl === 'function'
                    ? window.EveBookmarkCovers.isDisplayableCoverUrl(coverUrlRaw)
                    : (typeof window.EveBookmarkCovers?.isRenderableCoverUrl !== 'function' || window.EveBookmarkCovers.isRenderableCoverUrl(coverUrlRaw));
                const safeCoverUrl = canDisplayCover ? escapeHtml(coverUrlRaw) : '';
                const libraryChips = [];
                if (libraryStatusRaw) libraryChips.push(`<span class="unidex-entry-chip">${libraryStatus}</span>`);
                if (libraryRatingRaw) libraryChips.push(`<span class="unidex-entry-chip">Rating ${libraryRating}</span>`);
                if (libraryProgress) libraryChips.push(`<span class="unidex-entry-chip">${libraryProgress}</span>`);
                if (libraryMediaType) libraryChips.push(`<span class="unidex-entry-chip">${libraryMediaType}</span>`);
                if (libraryLanguage) libraryChips.push(`<span class="unidex-entry-chip">${libraryLanguage}</span>`);
                const libraryDetailHtml = isLibraryLinked
                    ? `
                    <div class="unidex-entry-library-wrap">
                        ${libraryAuthor ? `<p class="unidex-entry-library-author">${libraryAuthor}</p>` : ''}
                        ${libraryGenre ? `<p class="unidex-entry-library-genre">${libraryGenre}</p>` : ''}
                        ${libraryChips.length ? `<div class="unidex-entry-library-chips">${libraryChips.join('')}</div>` : ''}
                        ${librarySummary ? `<p class="unidex-entry-library-summary">${librarySummary}</p>` : ''}
                    </div>
                `
                    : '';
                const visualButtonStyle = isGridLayout
                    ? ` style="width:100% !important;min-width:0 !important;max-width:none !important;height:${gridCoverHeight}px !important;min-height:${gridCoverHeight}px !important;border:1px solid rgba(255,255,255,0.16) !important;background:rgba(0,0,0,0.22) !important;overflow:hidden !important;display:block !important;padding:0 !important;line-height:0 !important;"`
                    : ` style="width:${rowCoverWidth}px !important;height:${rowCoverHeight}px !important;min-height:${rowCoverHeight}px !important;border:1px solid rgba(255,255,255,0.18) !important;background:rgba(0,0,0,0.22) !important;overflow:hidden !important;display:block !important;padding:0 !important;line-height:0 !important;"`;
                const coverSlotStyle = isGridLayout
                    ? ' style="width:100% !important;height:100% !important;min-height:100% !important;display:block !important;aspect-ratio:auto !important;border:0 !important;background:transparent !important;overflow:hidden !important;"'
                    : ` style="width:100% !important;height:100% !important;min-height:100% !important;display:block !important;border:0 !important;background:transparent !important;overflow:hidden !important;"`;
                const coverImageStyle = isGridLayout
                    ? ' style="display:block !important;width:100% !important;max-width:100% !important;height:100% !important;min-height:100% !important;max-height:100% !important;margin:0 !important;object-fit:contain !important;object-position:center center !important;"'
                    : ` style="width:100% !important;max-width:100% !important;height:${rowImageHeight}px !important;min-height:0 !important;max-height:none !important;margin-left:0 !important;margin-top:-${rowImageOffset}px !important;object-fit:cover !important;object-position:center top !important;"`;
                const visualHtml = safeCoverUrl
                    ? `
                    <div class="unidex-entry-cover-slot"${coverSlotStyle}>
                        <img class="unidex-entry-cover" src="${safeCoverUrl}" alt="${safeTitle} cover" loading="lazy" decoding="async" fetchpriority="low" referrerpolicy="no-referrer" onerror="if(window.EveBookmarkCovers&&typeof window.EveBookmarkCovers.handleCoverImageError==='function'){window.EveBookmarkCovers.handleCoverImageError(this);return;}this.closest('.unidex-entry-cover-slot')?.classList.add('is-cover-error');this.removeAttribute('src');"${coverImageStyle}>
                        <div class="unidex-entry-icon-overlay" style="position: absolute; bottom: 8px; right: 8px; z-index: 2; width: 24px; height: 24px; display: flex; align-items: center; justify-content: center; background: rgba(0, 0, 0, 0.45); backdrop-filter: blur(4px); border-radius: 4px; border: 1px solid rgba(255, 255, 255, 0.2); pointer-events: none;">
                             ${buildBookmarkIconHtml(link, safeTitle)}
                        </div>
                    </div>
                `
                    : (isLibraryLinked
                        ? `
                    <div class="unidex-entry-cover-slot"${coverSlotStyle}>
                        <div class="unidex-entry-cover-fallback">&#128218;</div>
                        <div class="unidex-entry-icon-overlay" style="position: absolute; bottom: 8px; right: 8px; z-index: 2; width: 20px; height: 20px; display: flex; align-items: center; justify-content: center; background: rgba(0, 0, 0, 0.45); backdrop-filter: blur(4px); border-radius: 4px; border: 1px solid rgba(255, 255, 255, 0.2); pointer-events: none;">
                             ${buildBookmarkIconHtml(link, safeTitle)}
                        </div>
                    </div>
                `
                        : `
                    <div class="unidex-entry-cover-slot is-bookmark-only">
                        <div class="unidex-entry-bookmark-icon-wrap">
                            ${buildBookmarkIconHtml(link, safeTitle)}
                        </div>
                    </div>
                `);
                const categoryTagHtml = showCategoryTag
                    ? `<span class="unidex-entry-tag category">${safeCategoryLabel}</span>`
                    : '';
                const taskTagHtml = effectiveTaskMode
                    ? `<span class="unidex-entry-tag ${link.done ? 'done' : 'pending'}">${link.done ? 'Done' : 'Pending'}</span>`
                    : '';
                const libraryTagHtml = isLibraryLinked
                    ? '<span class="unidex-entry-tag library-linked">Library Linked</span>'
                    : '';
                const confidenceTagHtml = confidenceLabelRaw
                    ? `<span class="unidex-entry-tag confidence">Conf ${confidenceLabel}</span>`
                    : '';
                const identifierTagsHtml = window.EveBookmarkIdentifiers?.getBadgeHtmlForLink?.(link) || '';
                const folderId = String(link?.folderId || '').trim();
                let folderTagHtml = '';
                if (folderId && typeof window.EveBookmarkFolders?.buildFolderPathLabel === 'function') {
                    const folderPathRaw = String(window.EveBookmarkFolders.buildFolderPathLabel(link.workspace, link.category, folderId) || '').trim();
                    const folderPath = folderPathRaw || 'Folder';
                    const folderPathTitle = [
                        `Tab: ${String(link.workspace || 'Unknown Tab')}`,
                        `Card: ${String(link.category || 'Unsorted')}`,
                        `Folder: ${folderPath}`
                    ].join(' | ');
                    folderTagHtml = `<span class="unidex-entry-tag folder-path" title="${escapeHtml(folderPathTitle)}">Folder: ${escapeHtml(folderPath)}</span>`;
                }
                const extraTagsHtml = typeof entryOptions.getExtraTagsHtml === 'function'
                    ? String(entryOptions.getExtraTagsHtml(link) || '')
                    : '';

                return `
                <article class="unidex-entry-item has-visual-slot is-density-${normalizedDensity} ${taskMode && link.done ? 'is-done' : ''} ${isLibraryLinked ? 'is-library-linked' : 'is-bookmark-only'} ${safeCoverUrl ? 'has-cover-image' : 'has-no-cover-image'}"
                    data-text="${hoverText}" data-entity-link="${safeEntityLink}">
                    <button type="button"
                        class="unidex-entry-visual-btn"${visualButtonStyle}
                        onclick="return window.UnidexView.openEntryDirect('${encodedId}', event)"
                        title="Open ${safeTitle} in new tab"
                        aria-label="Open ${safeTitle} in new tab">
                        ${visualHtml}
                    </button>
                    <div class="unidex-entry-main">
                        <h4 class="unidex-entry-title">${safeTitle}</h4>
                        <p class="unidex-entry-domain">${safeDomain}</p>
                        ${libraryDetailHtml}
                        <div class="unidex-entry-tags">
                            ${categoryTagHtml}
                            ${identifierTagsHtml}
                            ${folderTagHtml}
                            ${extraTagsHtml}
                            ${taskTagHtml}
                            ${libraryTagHtml}
                            ${confidenceTagHtml}
                            ${isPinned ? '<span class="unidex-entry-tag pinned">Pinned</span>' : ''}
                        </div>
                    </div>
                    <div class="unidex-entry-actions">
                        ${entityLinkRaw ? `<button type="button" class="unidex-entry-btn" onclick="return window.UnidexView.openEntryJsonState('${encodedId}', event)" title="${safeEntityLink}">JSON</button>` : ''}
                        ${entityLinkRaw ? `<button type="button" class="unidex-entry-btn" onclick="return window.UnidexView.validateEntryJsonLink('${encodedId}', event)">Validate</button>` : ''}
                        <button type="button" class="unidex-entry-btn" onclick="return window.UnidexView.openEntry('${encodedId}', event)">Open</button>
                    </div>
                </article>
            `;
                }).join('');
            }

            if (renderItemsOnly) {
                return renderEntryItems(entryLinks);
            }

            if (entryOptions.groupMode === 'identifiers') {
                return buildIdentifierGroupedEntriesHtml(entryLinks);
            }

            return renderEntryItems(entryLinks);
        }

        return {
            buildEntriesHtml
        };
    };
})();
