/**
 * Fandom Discovery Core Module
 * 
 * Defines the main FandomDiscovery object, initialization logic, and basic utilities.
 * 
 * @version 1.0.1
 */

const FandomDiscovery = {
    version: '1.0.1',
    _initialized: false,
    _searchInProgress: false,
    _lastSearchTerm: '',
    _searchResults: [],
    _lastResults: [],
    _lastError: null,
    _lastQuery: '',
    _googleAccessible: null, // Cache for google accessibility

    /**
     * Initialize the Fandom Discovery module
     */
    init: function () {
        if (this._initialized) return true;
        console.log('Initializing FandomDiscovery module v1.0.1');

        // Check for dependencies
        if (!window.FandomSearch) {
            console.warn('FandomDiscovery: FandomSearch module not found, creating compatibility layer');
            this._createFandomSearchCompat();
        }

        // Extend FandomSearch with Discovery capabilities if it exists
        if (window.FandomSearch) {
            this._extendFandomSearch();
        }

        // Check for Google search capability
        if (window.GoogleSearchScraper) {
            console.log('FandomDiscovery: GoogleSearchScraper found, will use for extended discovery');

            // Read Google search toggle state
            if (GoogleSearchScraper.searchOptions) {
                console.log('FandomDiscovery: Reading initial search options from GoogleSearchScraper');
                console.log('Google search:', GoogleSearchScraper.searchOptions.googleSearchEnabled !== false ? 'enabled' : 'disabled');
                console.log('Fandom search:', GoogleSearchScraper.searchOptions.fandomSearchEnabled === true ? 'enabled' : 'disabled');
            } else {
                // Try to read from local storage directly if GoogleSearchScraper.searchOptions is not yet initialized
                console.log('FandomDiscovery: GoogleSearchScraper options not initialized, checking localStorage');
                try {
                    const googleSearchEnabled = localStorage.getItem('googleSearchEnabled') !== 'false'; // Default to true
                    const fandomSearchEnabled = localStorage.getItem('fandomSearchEnabled') === 'true';  // Default to false

                    console.log('FandomDiscovery: Initial search settings - Google:', googleSearchEnabled, 'Fandom:', fandomSearchEnabled);
                } catch (e) {
                    console.warn('FandomDiscovery: Could not read search settings from localStorage');
                }
            }
        } else {
            // GoogleSearchScraper loads later - will be used when available
        }

        // Initialize event listeners
        this._initEventListeners();

        // Mark as initialized
        this._initialized = true;

        // Return true to indicate successful initialization
        return true;
    },

    /**
     * Create a compatibility layer if FandomSearch is not available
     * @private
     */
    _createFandomSearchCompat: function () {
        window.FandomSearch = {
            init: function () {
                console.log('FandomSearch compatibility layer initialized');
                return true;
            }
        };
    },

    /**
     * Extend the FandomSearch module with Discovery capabilities
     * @private
     */
    _extendFandomSearch: function () {
        const original = FandomSearch.searchFandomWikis;
        FandomSearch.searchFandomWikis = async function (searchTerm, options = {}) {
            let results = [];
            if (typeof original === 'function') {
                try {
                    const response = await original.call(FandomSearch, searchTerm, options);
                    results = FandomDiscovery._handleSearchResults(response);
                } catch (error) {
                    console.warn('FandomDiscovery: Basic search failed:', error);
                }
            }
            if (!results.length || options.useDiscovery) {
                try {
                    const extra = await FandomDiscovery.searchFandom(searchTerm, options);
                    const seen = new Set(results.map(row => row.url));
                    for (const row of FandomDiscovery._handleSearchResults(extra)) {
                        if (seen.has(row.url)) continue;
                        seen.add(row.url);
                        results.push(row);
                    }
                } catch (error) {
                    console.warn('FandomDiscovery: Supplemental search failed:', error);
                }
            }
            return results;
        };
    },

    _initEventListeners: function () {
        // Register for search events if EventBus is available
        if (window.EventBus) {
            EventBus.subscribe('fandom-search-initiated', this._handleSearchEvent.bind(this));
        }
    },

    /**
     * Handle search events from EventBus
     * @private
     */
    _handleSearchEvent: function (data) {
        if (data && data.searchTerm) {
            console.log('FandomDiscovery: Handling search event for term:', data.searchTerm);

            // Get search options from GoogleSearchScraper if available
            const options = data.options || {};
            if (window.GoogleSearchScraper && GoogleSearchScraper.searchOptions) {
                options.useGoogleSearch = GoogleSearchScraper.searchOptions.googleSearchEnabled !== false;
                options.useFandomSearch = GoogleSearchScraper.searchOptions.fandomSearchEnabled === true;
                options.prioritizeGoogleSearch = GoogleSearchScraper.searchOptions.prioritizeGoogleSearch === true;
            }

            this.discoverFandomCommunities(data.searchTerm, options);
        }
    },

    /**
     * Get the results from the last search
     * @returns {Array} - Array of search results
     */
    getLastSearchResults: function () {
        return this._searchResults;
    },

    /**
     * Check if a search is currently in progress
     * @returns {boolean} - True if a search is in progress
     */
    isSearchInProgress: function () {
        return this._searchInProgress;
    },

    /**
     * Get the last search term used
     * @returns {string} - The last search term
     */
    getLastSearchTerm: function () {
        return this._lastSearchTerm;
    },

    /**
     * Format a search term into a wiki name
     * @param {string} query - Search query
     * @returns {string} Formatted wiki name
     * @private
     */
    _formatWikiName: function (query) {
        if (!query) return 'Wiki';

        // Capitalize first letter of each word
        return query.split(' ')
            .map(word => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase())
            .join(' ') + ' Wiki';
    },

    /**
     * Check if the Wikipedia Discovery module exists and is loaded
     * @returns {boolean} True if WikipediaDiscovery is available
     * @private
     */
    _isWikipediaDiscoveryAvailable: function () {
        return typeof window.WikipediaDiscovery !== 'undefined' &&
            window.WikipediaDiscovery.initialized === true;
    },

    /**
     * Safe wrapper for calling WikipediaDiscovery to prevent errors
     * @param {string} query - Search query
     * @param {Function} callback - Callback for results
     * @private
     */
    _safeCallWikipediaDiscovery: function (query, callback) {
        if (this._isWikipediaDiscoveryAvailable()) {
            try {
                return window.WikipediaDiscovery.discover(query, callback);
            } catch (error) {
                console.error('FandomDiscovery: Error calling WikipediaDiscovery', error);
                callback && callback([]);
            }
        } else {
            console.warn('FandomDiscovery: WikipediaDiscovery module not available');
            callback && callback([]);
        }
    }
};

// Make globally available
window.FandomDiscovery = FandomDiscovery;

// Auto-initialize if enabled
if (typeof FandomDiscovery.init === 'function') {
    console.log('FandomDiscovery Core: Auto-initializing module');
    FandomDiscovery.init();
}

// Register with ModuleRegistry if available
if (window.ModuleRegistry && typeof ModuleRegistry.register === 'function') {
    ModuleRegistry.register('FandomDiscovery', FandomDiscovery);
    console.log('Registering FandomDiscovery with ModuleRegistry');
}

// Export the module if in Node.js environment
if (typeof module !== 'undefined' && module.exports) {
    module.exports = FandomDiscovery;
}
