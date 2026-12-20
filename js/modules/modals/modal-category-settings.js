(function () {

    var helpers = window.EveCategorySettingsModalHelpers || {};

    var renderCategoryHeaderButtonSettings = helpers.renderCategoryHeaderButtonSettings || function () {};

    var renderCategoryBookmarkProgressiveSettings = helpers.renderCategoryBookmarkProgressiveSettings || function () {};

    var renderCategoryDescriptionSettings = helpers.renderCategoryDescriptionSettings || function () {};

    var renderCategoryClickBehaviorSettings = helpers.renderCategoryClickBehaviorSettings || function () {};

    var renderCategoryPinSettings = helpers.renderCategoryPinSettings || function () {};

    // --- Skeleton Loading Utility ---
    function buildSkeletonHtml(rows) {
        // rows: array of heights e.g. [38, 52, 44]
        var lines = (Array.isArray(rows) ? rows : [38, 48, 40]).map(function (h, i) {
            return '<div style="height:' + h + 'px; border-radius:10px; background:rgba(255,255,255,' + (i % 2 === 0 ? '0.04' : '0.03') + '); animation:pulse 1.2s ease-in-out infinite; animation-delay:' + (i * 0.15) + 's;"></div>';
        });
        return '<div style="display:flex; flex-direction:column; gap:10px; padding:12px 0;">' + lines.join('') + '</div>';
    }

    function showSkeletonThenRender(containerId, rows, renderFn) {
        var container = typeof containerId === 'string' ? document.getElementById(containerId) : containerId;
        if (container) container.innerHTML = buildSkeletonHtml(rows);
        requestAnimationFrame(function () {
            setTimeout(renderFn, 0);
        });
    }

    function renderScraperBootState(container, message) {
        if (!container) return;
        container.innerHTML = `
            <div class="scraper-boot-card">
                <div class="scraper-boot-kicker">Scraper Workspace</div>
                <div class="scraper-boot-title">Loading scraper modules</div>
                <div class="scraper-boot-copy">${String(message || 'Preparing the card-scoped scraper workspace and updated provider controls.')}</div>
            </div>
        `;
    }

    function renderScraperWhenReady(scraperCont, modalInner) {
        if (!scraperCont) return;

        if (modalInner) {
            modalInner.style.width = '900px';
            modalInner.style.maxWidth = '95%';
        }

        if (window.CategoryScraperPanel && window.ScraperPanelTemplate) {
            window.CategoryScraperPanel.renderInModal(window.currentCategoryCtx, scraperCont);
            setTimeout(() => {
                const input = scraperCont.querySelector('.scraper-search-input, #searchInput');
                if (input) input.focus();
            }, 100);
            return;
        }

        renderScraperBootState(scraperCont);
        window.__RUSH_DEFERRED_LOAD = true;

        if (typeof window.__loadDeferredScriptsNow === 'function') {
            window.__loadDeferredScriptsNow();
        }

        const startedAt = Date.now();
        const poll = window.setInterval(function () {
            const scraperTab = document.getElementById('cat-tab-scraper');
            const stillVisible = scraperTab && scraperTab.style.display !== 'none';
            if (!stillVisible) {
                window.clearInterval(poll);
                return;
            }

            if (window.CategoryScraperPanel && window.ScraperPanelTemplate) {
                window.clearInterval(poll);
                window.CategoryScraperPanel.renderInModal(window.currentCategoryCtx, scraperCont);
                setTimeout(() => {
                    const input = scraperCont.querySelector('.scraper-search-input, #searchInput');
                    if (input) input.focus();
                }, 100);
                return;
            }

            if (Date.now() - startedAt > 20000) {
                window.clearInterval(poll);
                renderScraperBootState(scraperCont, 'Scraper modules are taking longer than expected. Keep this tab open for a moment or reload the page.');
            }
        }, 50);
    }



    // Modal templates can mount after a card is selected. Keep its target across DOM replacement.
    let settingsTarget = null;
    window.deleteCategoryFromSettings = function () {
        if (!settingsTarget || settingsTarget.name !== window.currentCategoryCtx) return;
        return window.deleteCategory(settingsTarget.name, settingsTarget.workspaceId);
    };

    window.renameCategoryFromSettings = function () {
        if (!settingsTarget || settingsTarget.name !== window.currentCategoryCtx) return;
        const { name, workspaceId } = settingsTarget;
        closeModals();
        window.openRenameModal(name, workspaceId);
    };

    window.openCategorySettings = function (categoryName, activeTab = 'general', workspaceId = null) {

        window.currentCategoryCtx = categoryName;
        const resolvedWsId = String(workspaceId || window.eveState?.config?.activeWorkspace || (typeof config !== 'undefined' ? config?.activeWorkspace : 'main')).trim() || 'main';

        settingsTarget = { name: categoryName, workspaceId: resolvedWsId };
        if (!document.getElementById('categorySettingsModal') && typeof initModals === 'function') initModals();

        // Persist context for reload recovery
        try {
            localStorage.setItem('eve_current_category_context', categoryName);
            localStorage.setItem('eve_current_category_workspace', resolvedWsId);
        } catch (e) {}

        window.ctxCatName = categoryName;
        window.ctxWsId = resolvedWsId;

        if (window.StorageManager && typeof window.StorageManager.setCategoryContext === 'function') {
            window.StorageManager.setCategoryContext(categoryName);
        }



        const titleEl = document.getElementById('catSettingsTitle');

        if (titleEl) titleEl.innerText = `Settings: ${categoryName}`;



        const modal = document.getElementById('categorySettingsModal');

        if (modal) {
            modal.style.display = 'flex';

            const mapOverlay = document.getElementById('constellation-map-overlay');

            if (mapOverlay && mapOverlay.style.display !== 'none') {

                modal.style.zIndex = '10020';

            }

            switchCategoryTab(activeTab);

        }

    };



    window.switchCategoryTab = function (tabName) {

        document.querySelectorAll('#categorySettingsModal .tab-btn').forEach((button) => button.classList.remove('active'));

        const tabBtn = document.getElementById(`tab-btn-${tabName}`);

        if (tabBtn) tabBtn.classList.add('active');



        document.querySelectorAll('#categorySettingsModal .tab-content').forEach((content) => {

            content.style.display = 'none';

        });

        const tabContent = document.getElementById(`cat-tab-${tabName}`);

        if (tabContent) tabContent.style.display = 'block';



        const modalInner = document.querySelector('#categorySettingsModal .modal');

        if (modalInner) {

            modalInner.style.width = '500px';

            modalInner.style.maxWidth = '90%';

        }



        if (tabName === 'folders') {

            if (modalInner) {

                modalInner.style.width = '620px';

                modalInner.style.maxWidth = '94%';

            }

            // Show instant skeleton, then defer heavy folder+ghost computation
            var folderContainer = document.getElementById('category-folder-manager');
            if (folderContainer) {
                folderContainer.innerHTML = ''
                    + '<div style="display:flex; flex-direction:column; gap:10px; padding:12px 0;">'
                    +   '<div style="height:38px; border-radius:10px; background:rgba(255,255,255,0.04); animation:pulse 1.2s ease-in-out infinite;"></div>'
                    +   '<div style="height:52px; border-radius:10px; background:rgba(255,255,255,0.03); animation:pulse 1.2s ease-in-out infinite; animation-delay:0.15s;"></div>'
                    +   '<div style="height:44px; border-radius:10px; background:rgba(255,255,255,0.03); animation:pulse 1.2s ease-in-out infinite; animation-delay:0.3s;"></div>'
                    + '</div>';
            }

            requestAnimationFrame(function () {
                setTimeout(function () {
                    window.renderCategoryFolderManager();
                }, 0);
            });

            return;

        }



        if (tabName === 'general') {

            // Show skeleton for the settings containers, then defer
            var generalTab = document.getElementById('cat-tab-general');
            if (generalTab) {
                var settingsSlots = generalTab.querySelectorAll('.settings-slot, details');
                settingsSlots.forEach(function (el) { el.style.opacity = '0.3'; });
            }

            requestAnimationFrame(function () {
                setTimeout(function () {
                    renderCategoryHeaderButtonSettings();
                    renderCategoryBookmarkProgressiveSettings();
                    renderCategoryDescriptionSettings();
                    renderCategoryClickBehaviorSettings();
                    renderCategoryPinSettings();
                    window.EveCardLaunchScope?.renderSettings?.(window.currentCategoryCtx, window.ctxWsId);
                    window.EveCategorySettingsAudioflix?.refresh?.();

                    if (settingsSlots) {
                        settingsSlots.forEach(function (el) {
                            el.style.opacity = '';
                            el.style.transition = 'opacity 0.2s ease';
                        });
                    }

                    // Populate True Value Sorting controls
                    (function () {
                        const cat = window.currentCategoryCtx;
                        const wsId = String((window.config && window.config.activeWorkspace) || 'main');
                        const tvApi = window.EveTrueValue;
                        const toggle = document.getElementById('trueValueEnabledToggle');
                        const scaleSelect = document.getElementById('trueValueScaleSelect');
                        const slider = document.getElementById('trueValueInfluenceSlider');
                        const label = document.getElementById('trueValueInfluenceLabel');

                        if (toggle && tvApi) {
                            toggle.checked = tvApi.isEnabled(wsId, cat);
                            const settings = tvApi.getSettings(wsId, cat);
                            if (scaleSelect) scaleSelect.value = settings.ratingScale;
                            if (slider) {
                                slider.value = Math.round(settings.influenceWeight * 100);
                                if (label) label.textContent = slider.value + '%';
                            }
                        }

                        window._tvSettingsOnChange = function () {
                            if (!tvApi || !cat) return;
                            const key = tvApi.buildScopeKey(wsId, cat);
                            const isOn = toggle ? toggle.checked : false;
                            if (!Array.isArray(config.trueValueEnabled)) config.trueValueEnabled = [];
                            const idx = config.trueValueEnabled.indexOf(key);
                            if (isOn && idx === -1) config.trueValueEnabled.push(key);
                            if (!isOn && idx !== -1) config.trueValueEnabled.splice(idx, 1);
                            if (!config.trueValueSettings) config.trueValueSettings = {};
                            if (!config.trueValueSettings[key]) config.trueValueSettings[key] = {};
                            if (scaleSelect) config.trueValueSettings[key].ratingScale = scaleSelect.value;
                            if (slider) config.trueValueSettings[key].influenceWeight = parseInt(slider.value, 10) / 100;
                            saveConfig();
                            if (typeof renderDashboard === 'function') renderDashboard();
                        };

                        window._tvRefreshScores = function () {
                            if (!tvApi || !cat) return;
                            const statusEl = document.getElementById('trueValueRefreshStatus');
                            if (statusEl) statusEl.textContent = 'Refreshing scores...';
                            try {
                                const count = tvApi.refreshScoresForCategory(wsId, cat);
                                if (statusEl) {
                                    statusEl.textContent = count > 0
                                        ? `Refreshed ${count} linked entries. Dashboard will update.`
                                        : 'No linked entries found to refresh.';
                                }
                                if (count > 0) {
                                    if (window.EveLibrary?.Storage?.saveLibrary) {
                                        window.EveLibrary.Storage.saveLibrary();
                                    }
                                    if (typeof renderDashboard === 'function') renderDashboard();
                                }
                            } catch (e) {
                                console.error('True Value score refresh failed:', e);
                                if (statusEl) statusEl.textContent = 'Refresh failed: ' + e.message;
                            }
                        };
                    })();
                }, 0);
            });

            return;

        }

        if (tabName === 'state') {

            if (modalInner) {

                modalInner.style.width = '620px';

                modalInner.style.maxWidth = '94%';

            }

            var stateHint = document.getElementById('categoryStateGatewayHint');
            if (stateHint) {
                stateHint.textContent = 'Scope: ' + String(window.ctxWsId || 'main') + ' / ' + String(window.currentCategoryCtx || 'Unsorted');
            }

            return;

        }



        if (tabName === 'search') {

            const searchCont = document.getElementById('modal-api-search-container');

            const resultsCont = document.getElementById('modal-api-results-container');

            if (window.StorageManager && typeof window.StorageManager.setCategoryContext === 'function') {
                window.StorageManager.setCategoryContext(window.currentCategoryCtx);
            }

            if (window.EveOS?.API?.Manager) {

                // Show skeleton in results area while search UI builds
                if (resultsCont) resultsCont.innerHTML = buildSkeletonHtml([32, 32, 32, 32]);

                requestAnimationFrame(function () {
                    setTimeout(function () {
                        window.EveOS.API.Manager.renderSearchUI(searchCont, resultsCont, window.currentCategoryCtx);
                        setTimeout(function () {
                            var input = searchCont ? searchCont.querySelector('input') : null;
                            if (input) input.focus();
                        }, 80);
                    }, 0);
                });

            }

            return;

        }



        if (tabName === 'scraper') {

            const scraperCont = document.getElementById('modal-scraper-container');
            renderScraperWhenReady(scraperCont, modalInner);

        }

    };


})();

