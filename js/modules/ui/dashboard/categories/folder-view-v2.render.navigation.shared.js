window.EveFolderViewV2 = window.EveFolderViewV2 || {};

(function () {
    const shared = window.EveFolderViewV2._shared || {};
    const { escapeCardHtml, escapeCardJs, cloneGhostFilterChain, getBookmarkPreviewVisual } = shared;

    function findCategoryCard(workspaceId, categoryName) {
        if (!categoryName) return null;
        const wsLower = String(workspaceId || 'main').trim().toLowerCase();
        const catLower = String(categoryName || 'Unsorted').trim().toLowerCase();
        const cards = document.querySelectorAll('.category-card');
        
        for (let i = 0; i < cards.length; i++) {
            const card = cards[i];
            const cWs = (card.getAttribute('data-card-workspace') || '').trim().toLowerCase();
            const cCat = (card.getAttribute('data-card-category') || '').trim().toLowerCase();
            if ((cWs === wsLower || (!cWs && wsLower === 'main')) && cCat === catLower) {
                return card;
            }
        }
        
        for (let i = 0; i < cards.length; i++) {
            const card = cards[i];
            const cCat = (card.getAttribute('data-card-category') || '').trim().toLowerCase();
            if (cCat === catLower) {
                return card;
            }
        }
        return null;
    }

    function getCategoryLinks(workspaceId, categoryName) {
        const scopeShared = window.EveFolderViewV2._shared || {};
        if (typeof scopeShared.getCategoryLinks === 'function') {
            return scopeShared.getCategoryLinks(workspaceId, categoryName);
        }
        const sourceLinks = typeof window.getLiveLinks === 'function'
            ? window.getLiveLinks()
            : (window.getModalLinks
                ? window.getModalLinks()
                : []);
        return (Array.isArray(sourceLinks) ? sourceLinks : []).filter((link) => (
            String(link?.workspace || 'main').trim() === String(workspaceId || 'main').trim()
            && String(link?.category || 'Unsorted').trim() === String(categoryName || 'Unsorted').trim()
        ));
    }

    function buildRootLinkRenderer(workspaceId, categoryName) {
        const resolvedWorkspaceId = String(workspaceId || 'main').trim() || 'main';
        const resolvedCategoryName = String(categoryName || 'Unsorted').trim() || 'Unsorted';
        const folderApi = window.EveBookmarkFolders;
        const customOrderApi = window.EveCustomOrder;
        const trueValueApi = window.EveTrueValue;
        const workspaces = window.eveState?.config?.workspaces || [];
        const progressiveEnabled = typeof window.isCardBookmarkProgressiveRevealEnabled === 'function'
            ? window.isCardBookmarkProgressiveRevealEnabled(resolvedWorkspaceId, resolvedCategoryName)
            : true;
        const baseRenderCap = window._evePerfMode ? 20 : 50;
        const renderCap = progressiveEnabled
            ? baseRenderCap
            : Number.MAX_SAFE_INTEGER;

        return function renderRootLinkCollection(rootLinks, renderContext) {
            const folderId = String(renderContext?.folderId || '').trim();
            const collectionProgressiveEnabled = folderId && typeof window.isFolderBookmarkProgressiveRevealEnabled === 'function'
                ? !!window.isFolderBookmarkProgressiveRevealEnabled(resolvedWorkspaceId, resolvedCategoryName, folderId)
                : progressiveEnabled;
            const collectionRenderCap = collectionProgressiveEnabled
                ? baseRenderCap
                : Number.MAX_SAFE_INTEGER;
            let linksForRender = Array.isArray(rootLinks) ? rootLinks.slice() : [];
            const customOrderEnabled = !window._evePerfMode && customOrderApi
                ? !!customOrderApi.isEnabled(resolvedWorkspaceId, resolvedCategoryName)
                : false;
            if (customOrderEnabled && customOrderApi) {
                linksForRender.forEach(function (link, index) {
                    const linkId = String(link?.id || '');
                    const customOrderNumber = customOrderApi.getNumber(resolvedWorkspaceId, resolvedCategoryName, linkId);
                    link._basePos = (typeof customOrderNumber === 'number') ? customOrderNumber : (index + 1);
                });
                linksForRender = customOrderApi.applySorting(linksForRender, resolvedWorkspaceId, resolvedCategoryName);
            }

            const trueValueEnabled = !window._evePerfMode && trueValueApi
                ? !!trueValueApi.isEnabled(resolvedWorkspaceId, resolvedCategoryName)
                : false;
            let trueValueData = null;
            if (trueValueEnabled && trueValueApi) {
                const currentSortMode = customOrderApi ? customOrderApi.getSortMode(resolvedWorkspaceId, resolvedCategoryName) : 'none';
                trueValueData = trueValueApi.computeTrueValues(linksForRender, resolvedWorkspaceId, resolvedCategoryName);
                linksForRender = trueValueApi.applySorting(linksForRender, trueValueData, currentSortMode);
            }

            const cappedLinks = linksForRender.slice(0, collectionRenderCap);
            const flatHtml = cappedLinks.map(function (link) {
                if (typeof window.DashboardCategories?.buildLinkHtml === 'function') {
                    return window.DashboardCategories.buildLinkHtml(link, '', resolvedWorkspaceId, workspaces, {
                        dashboardWorkspaceId: resolvedWorkspaceId,
                        cardWorkspaceId: resolvedWorkspaceId,
                        suppressCardWorkspaceSubtabBadge: false,
                        folderLabel: '',
                        isTaskEnabled: typeof folderApi?.isTaskEnabledForLink === 'function'
                            ? !!folderApi.isTaskEnabledForLink(link)
                            : true,
                        customOrderEnabled,
                        customOrderWsId: resolvedWorkspaceId,
                        customOrderCategory: resolvedCategoryName,
                        trueValueEnabled,
                        trueValueData
                    });
                }
                return '<li class="item-row">' + escapeCardHtml(link?.title || link?.url || 'Untitled') + '</li>';
            }).join('');

            let showMoreHtml = '';
            if (
                collectionProgressiveEnabled
                && linksForRender.length > collectionRenderCap
                && typeof window.DashboardCategories?._builderCard?.buildShowMoreButton === 'function'
            ) {
                showMoreHtml = window.DashboardCategories._builderCard.buildShowMoreButton(
                    resolvedCategoryName,
                    linksForRender,
                    collectionRenderCap,
                    false,
                    folderId ? ('folder_' + folderId) : 'root'
                );
            }

            const scrollableClass = window.eveState?.config?.scrollableCategories ? 'category-scrollable' : '';
            return '<ul class="' + scrollableClass + '">' + flatHtml + showMoreHtml + '</ul>';
        };
    }

    function buildHatchBookmarkSlides(sourceLinks, options = {}) {
        const links = (Array.isArray(sourceLinks) ? sourceLinks : []).slice(0, Number(options.limit || 3) || 3);
        if (!links.length) return '';
        const totalSlides = links.length;
        const nestedClass = options.nested ? ' hatch-bookmark-slide-nested' : '';
        return '<div class="hatch-bookmarks' + (options.nested ? ' hatch-bookmarks-nested' : '') + '">' + links.map((link, idx) => {
            const title = link.title || 'Untitled';
            const animationClass = (totalSlides === 1) ? 'slide-single' : (totalSlides === 2 ? `slide-2-total-${idx + 1}` : `slide-3-total-${idx + 1}`);
            const jsLinkIdLiteral = `'${String(link.id || '').replace(/'/g, "\\'")}'`;
            const hoverHandlers = `onmouseenter="if(typeof showBookmarkCoverHover==='function') showBookmarkCoverHover(event, ${jsLinkIdLiteral})" onmousemove="if(typeof moveBookmarkCoverHover==='function') moveBookmarkCoverHover(event)" onmouseleave="if(typeof hideBookmarkCoverHover==='function') hideBookmarkCoverHover()"`;
            const clickHandlers = `onclick="event.stopPropagation(); return (typeof openBookmarkFromDashboard==='function') ? openBookmarkFromDashboard(event, ${jsLinkIdLiteral}) : true;" oncontextmenu="event.stopPropagation(); if(typeof showLinkContextMenu==='function') showLinkContextMenu(event, ${jsLinkIdLiteral})"`;
            return `<a href="${escapeCardHtml(link.url)}" class="hatch-bookmark-slide${nestedClass} ${animationClass}" ${hoverHandlers} ${clickHandlers} style="cursor: pointer; display: block; text-decoration: none;">
                ${getBookmarkPreviewVisual(link)}
                <div class="hatch-bookmark-title">${escapeCardHtml(title)}</div>
            </a>`;
        }).join('') + '</div>';
    }

    function* walkFolderLinkGroups(viewModel, folderId) {
        const seen = new Set();
        const stack = [folderId];
        while (stack.length) {
            const id = stack.pop();
            if (!id || seen.has(id)) continue;
            seen.add(id);
            yield viewModel.folderLinks.get(id) || [];
            const children = viewModel.childrenMap.get(id) || [];
            for (let i = children.length - 1; i >= 0; i--) stack.push(children[i].id);
        }
    }

    function getTotalNestedCount(viewModel, folderId) {
        let count = 0;
        for (const links of walkFolderLinkGroups(viewModel, folderId)) count += links.length;
        return count;
    }

    function getFolderPreviewLinks(viewModel, folderId, limit) {
        const output = [];
        if (limit <= 0) return output;
        for (const links of walkFolderLinkGroups(viewModel, folderId)) {
            for (const link of links) {
                output.push(link);
                if (output.length >= limit) return output;
            }
        }
        return output;
    }

    function buildSectionTaskStats(sectionLinks, workspaceId, categoryName) {
        const folderApi = window.EveBookmarkFolders;
        const taskMode = typeof folderApi?.isCardTaskEnabled === 'function'
            ? !!folderApi.isCardTaskEnabled(workspaceId, categoryName)
            : !(window.eveState?.config?.hideStats || []).includes(categoryName);
        if (!taskMode || !sectionLinks.length) return '';

        let pending = 0;
        let done = 0;
        for (const link of sectionLinks) {
            if (typeof folderApi?.isTaskEnabledForLink === 'function' && !folderApi.isTaskEnabledForLink(link)) continue;
            if (link.done) done++;
            else pending++;
        }
        if (!pending && !done) return '';

        return '<div class="bookmark-folder-section-stats">'
            + '<span class="section-stat-pending">Pending: ' + pending + '</span>'
            + '<span class="section-stat-done">Done: ' + done + '</span>'
            + '</div>';
    }

    function buildFreshRootContentHtml(workspaceId, categoryName) {
        const folderApi = window.EveBookmarkFolders;
        if (!folderApi?.buildFolderView || typeof window.EveFolderViewV2.renderRootGrid !== 'function') return '';
        const categoryLinks = getCategoryLinks(workspaceId, categoryName);
        // Folder exit is a user-driven state transition. Rebuild the root with
        // System Views present even in perf mode so ghost folders do not vanish
        // after navigating back from a sub-tab/parent-tab folder view.
        const skipGhosts = false;
        const viewModel = folderApi.buildFolderView(workspaceId, categoryName, categoryLinks, { skipGhosts });
        viewModel.scopedLinks = categoryLinks;
        viewModel._skipGhosts = skipGhosts;
        if (typeof window.EveFolderViewV2.setCachedViewModel === 'function') {
            window.EveFolderViewV2.setCachedViewModel(workspaceId, categoryName, viewModel);
        }
        const rootHtml = window.EveFolderViewV2.renderRootGrid(
            workspaceId,
            categoryName,
            viewModel,
            buildRootLinkRenderer(workspaceId, categoryName)
        );
        return `<div class="card-folder-view-content">${rootHtml}</div>`;
    }

    window.EveFolderViewV2._navigation = Object.assign(window.EveFolderViewV2._navigation || {}, {
        findCategoryCard,
        getCategoryLinks,
        buildRootLinkRenderer,
        buildSectionTaskStats,
        getTotalNestedCount,
        getFolderPreviewLinks,
        buildHatchBookmarkSlides,
        buildFreshRootContentHtml
    });
})();
