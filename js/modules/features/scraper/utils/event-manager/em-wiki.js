/**
 * Event Manager - Wiki Management Sub-module
 * Handles wiki content management events
 */

window.EventManagerWiki = window.EventManagerWiki || {};

(function (module) {

    /**
     * Set up wiki management event handlers
     */
    module.setupWikiManagement = function () {
        if (typeof window.WikiManagerInput?.setupButtonHandlers === 'function') {
            return window.WikiManagerInput.setupButtonHandlers();
        }
        // Legacy emergency route only while the ordinary input owner is unavailable.
        // The ordinary owner removes this fallback if it arrives later.
        for (const [id, fallback] of [['addWikiBtn', 'directAddWikiEntry'], ['addFandomBtn', 'directAddFandomDomain']]) {
            const btn = document.getElementById(id);
            if (btn && !btn.__eveWikiInputBound && !btn.__eveWikiFallbackHandler && typeof window[fallback] === 'function') {
                btn.__eveWikiFallbackHandler = () => window[fallback]();
                btn.addEventListener('click', btn.__eveWikiFallbackHandler);
            }
        }
    };
    /**
     * Ensure wiki lists are properly rendered
     */
    module.ensureWikiListsRendered = function () {
        // Ensuring wiki lists

        if (window.WikiManager) {
            try {
                if (typeof WikiManager.renderWikiEntryList === 'function') {
                    WikiManager.renderWikiEntryList();
                }
                if (typeof WikiManager.renderFandomDomainList === 'function') {
                    WikiManager.renderFandomDomainList();
                }
                // Wiki lists rendered
            } catch (e) {
                console.warn('Error rendering wiki lists from EventManager:', e);
            }
        } else {
            console.warn('WikiManager not available for EventManager to render lists');
        }
    };

})(window.EventManagerWiki);
