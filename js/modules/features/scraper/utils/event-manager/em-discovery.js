/**
 * Event Manager - Discovery Sub-module
 * Handles discovery search events and logic
 */

window.EventManagerDiscovery = window.EventManagerDiscovery || {};

(function (module) {
    let wikipediaRequest = 0;
    let fandomRequest = 0;

    function showError(container, message) {
        if (!container) return;
        const error = document.createElement('div');
        error.className = 'error';
        error.textContent = message;
        container.replaceChildren(error);
    }

    /**
     * Set up discovery search event handlers
     */
    module.setupDiscoverySearch = function () {
        // Discovery search handlers (silent)

        // Wikipedia discovery search - only setup if WikipediaDiscovery is not available
        const searchWikiArticlesBtn = document.getElementById('searchWikiArticlesBtn');
        if (searchWikiArticlesBtn) {
            // Check if WikipediaDiscovery module exists and is properly initialized
            const isWikipediaDiscoveryAvailable =
                window.WikipediaDiscovery &&
                typeof WikipediaDiscovery.handleSearch === 'function';

            const oldHandler = searchWikiArticlesBtn._eventManagerClickHandler;
            if (oldHandler) {
                searchWikiArticlesBtn.removeEventListener('click', oldHandler);
                delete searchWikiArticlesBtn._eventManagerClickHandler;
            }
            if (isWikipediaDiscoveryAvailable) {
                // The provider now owns the button and any subsequent rendering.
                if (oldHandler) {
                    wikipediaRequest++;
                    const indicator = document.getElementById('loading-indicator-wiki');
                    if (indicator) indicator.style.display = 'none';
                }
            } else {
                // Create new handler and store reference for future removal
                const clickHandler = () => {
                    const wikiDiscoveryInput = document.getElementById('wikiDiscoveryInput');
                    if (!wikiDiscoveryInput || !wikiDiscoveryInput.value.trim()) {
                        alert('Please enter a search term');
                        return;
                    }

                    this.performWikipediaSearch(wikiDiscoveryInput.value.trim());
                };

                // Save reference to handler
                searchWikiArticlesBtn._eventManagerClickHandler = clickHandler;

                // Add the new click handler
                searchWikiArticlesBtn.addEventListener('click', clickHandler);
            }
        }

        // Fandom discovery search setup
        module.setupFandomDiscoverySearch();
    };

    /**
     * Set up Fandom discovery search event handlers
     */
    module.setupFandomDiscoverySearch = function () {
        const searchWikisBtn = document.getElementById('searchWikisBtn');
        if (searchWikisBtn) {
            // First remove any existing click listeners to prevent duplicates
            const oldClickHandler = searchWikisBtn._eventManagerClickHandler;
            if (oldClickHandler) {
                searchWikisBtn.removeEventListener('click', oldClickHandler);
            }

            // Create new handler and store reference for future removal
            const clickHandler = () => {
                const discoveryInput = document.getElementById('discoveryInput');
                if (!discoveryInput || !discoveryInput.value.trim()) {
                    alert('Please enter a search term');
                    return;
                }

                this.performFandomSearch(discoveryInput.value.trim());
            };

            // Save reference to handler
            searchWikisBtn._eventManagerClickHandler = clickHandler;

            // Add the new click handler
            searchWikisBtn.addEventListener('click', clickHandler);
        }
    };

    module.performWikipediaSearch = async function (searchTerm) {
        if (!searchTerm) return;
        const request = ++wikipediaRequest;
        const container = document.getElementById('wikiDiscoveryResults');
        const indicator = document.getElementById('loading-indicator-wiki');
        if (indicator) indicator.style.display = 'flex';
        try {
            if (typeof window.WikipediaDiscovery?.discover === 'function') {
                const results = await new Promise((resolve, reject) => {
                    const pending = WikipediaDiscovery.discover(searchTerm, resolve);
                    if (typeof pending?.then === 'function') pending.then(resolve, reject);
                }) || [];
                if (request === wikipediaRequest && container) {
                    if (typeof window.SDBUI?.renderWikipediaResults === 'function') {
                        SDBUI.renderWikipediaResults(results, container, indicator);
                    } else {
                        window.UI?.displayWikiDiscoveryResults?.(results, searchTerm, container);
                    }
                }
                return results;
            }
            if (typeof window.WikiManager?.searchWikiArticles === 'function') {
                const input = document.getElementById('wikiDiscoveryInput');
                if (input) input.value = searchTerm;
                return await WikiManager.searchWikiArticles();
            }
            showError(container, 'Search function not available');
        } catch (error) {
            if (request === wikipediaRequest) showError(container, 'Error: ' + (error?.message || error));
            return [];
        } finally {
            if (request === wikipediaRequest && indicator) indicator.style.display = 'none';
        }
    };

    module.performFandomSearch = async function (searchTerm) {
        if (!searchTerm) return;
        const request = ++fandomRequest;
        const container = document.getElementById('discoveryResults');
        const indicator = document.getElementById('loading-indicator');
        if (indicator) indicator.style.display = 'flex';
        try {
            if (typeof window.FandomSearch?.search !== 'function') {
                showError(container, 'Search function not available');
                return [];
            }
            const results = await FandomSearch.search(searchTerm, { render: false });
            if (request === fandomRequest && container) {
                if (typeof FandomSearch.displayResults === 'function') {
                    FandomSearch.displayResults(results, searchTerm, container);
                } else {
                    window.UI?.displayDiscoveryResults?.(results, searchTerm, container);
                }
            }
            return results;
        } catch (error) {
            if (request === fandomRequest) showError(container, 'Error: ' + (error?.message || error));
            return [];
        } finally {
            if (request === fandomRequest && indicator) indicator.style.display = 'none';
        }
    };
})(window.EventManagerDiscovery);
