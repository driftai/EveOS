/**
 * Wiki Entries Module (Facade)
 * 
 * Manages Wikipedia entry list, additions, and removals.
 * 
 * Delegates to:
 * - WEFetcher: Wikipedia API data fetching
 * 
 * @version 1.1.0-facade
 */

(function () {
    function captureScope() {
        const manager = window.WikiManager, storage = window.StorageManager;
        const key = storage?._getPrefixedKey?.('wikiEntries') || 'wikiEntries';
        return { manager, key, current: () => manager === window.WikiManager && storage === window.StorageManager
            && key === (storage?._getPrefixedKey?.('wikiEntries') || 'wikiEntries') };
    }
    const WikiEntries = {
        name: 'WikiEntries',
        version: '1.1.0-facade',
        _initialized: false,

        /**
         * Initialize the WikiEntries module
         */
        init: function () {
            if (this._initialized) return;
            if (window.WEFetcher && typeof WEFetcher.init === 'function') {
                WEFetcher.init();
                WEFetcher._initialized = true;
            }
            this._initialized = true;
            console.log('WikiEntries initialized');
        },

        /**
         * Add a Wikipedia entry to the managed list
         * @param {string} title - The title of the Wikipedia entry
         * @param {string} name - Optional custom name for the entry
         * @param {string} imageUrl - Optional image URL to preset
         */
        addEntry: async function (title, name, imageUrl) {
            const scope = captureScope();
            // Get current entries
            const currentEntries = this.getEntries();

            // If called from event listener, get values from inputs
            if (!title || typeof title === 'object') {
                const titleInput = document.getElementById('wikiEntryInput');
                const nameInput = document.getElementById('wikiNameInput');

                if (titleInput) title = titleInput.value.trim();
                if (nameInput) name = nameInput.value.trim();
            }

            // Validate title
            if (!title) {
                alert('Please enter a valid Wikipedia entry title');
                return null;
            }

            // Check if entry already exists
            if (currentEntries.some(entry => entry.title.toLowerCase() === title.toLowerCase())) {
                alert('This entry is already in your list');
                return null;
            }

            // Add entry to list
            const newEntry = {
                title: title,
                name: name || title,
                url: `https://en.wikipedia.org/wiki/${encodeURIComponent(title.replace(/ /g, '_'))}`,
                imageUrl: imageUrl || null,
                addedAt: new Date().toISOString()
            };

            if (!await this.saveEntries([...currentEntries,newEntry])) {
                alert('The Wikipedia entry could not be saved. Please try again.');
                return null;
            }

            if (!scope.current()) return newEntry;
            // Clear inputs
            const titleInput = document.getElementById('wikiEntryInput');
            const nameInput = document.getElementById('wikiNameInput');
            if (titleInput) titleInput.value = '';
            if (nameInput) nameInput.value = '';

            // Update UI
            if (window.WikiManager && typeof WikiManager.renderWikiEntryList === 'function') {
                WikiManager.renderWikiEntryList(true);
            }

            // If no image provided, trigger a background update
            if (!imageUrl) {
                setTimeout(() => this.updateWikipediaData(title, scope), 500);
            }

            return newEntry;
        },

        /**
         * Remove a Wikipedia entry from the managed list
         * @param {string} title - The title of the entry to remove
         */
        removeEntry: async function (title) {
            const scope = captureScope();
            let currentEntries = this.getEntries();
            currentEntries = currentEntries.filter(entry => entry.title !== title);
            if (!await this.saveEntries(currentEntries)) {
                alert('The Wikipedia entry could not be removed. Please try again.');
                return;
            }

            if (!scope.current()) return;
            // Clear cache
            if (window.CacheManager && window.CacheManager.deleteWikipediaEntryData) {
                window.CacheManager.deleteWikipediaEntryData(title);
                window.CacheManager.delete(`wiki_entry_${title}`);
            } else if (window.StorageManager) {
                StorageManager.deleteData(`wiki_entry_${title}`);
            } else {
                localStorage.removeItem(`wiki_entry_${title}`);
            }

            // Update UI
            if (window.WikiManager && typeof WikiManager.renderWikiEntryList === 'function') {
                WikiManager.renderWikiEntryList(true);
            }

            // Update discovery button state
            if (window.WikiManager && typeof WikiManager.updateDiscoveryButtonStatus === 'function') {
                WikiManager.updateDiscoveryButtonStatus('wikipedia', title, false);
            }
        },

        /**
         * Fetch data for a Wikipedia entry - delegates to WEFetcher
         * @param {string} title - The title to update
         */
        updateWikipediaData: async function (title, scope = captureScope()) {
            if (!scope.current()) return false;
            console.log(`Fetching data for Wikipedia: ${title}`);
            try {
                if (window.WEFetcher) {
                    const result = await WEFetcher.fetchWikipediaData(title);
                    return result ? await this._handleFetchResult(title, result, scope) : false;
                }
                console.warn('WikiEntries: WEFetcher not available, using legacy fetch');
                return await this._legacyFetch(title, scope);
            } catch (error) {
                console.warn('WikiEntries: Could not apply refresh', error);
                return false;
            }
        },
        /**
         * Handle fetch result - update cache and entries
         */
        _handleFetchResult: async function (originalTitle, data, scope = captureScope()) {
            if (!data || !scope.current()) return false;
            console.log(`WikiEntries: Processing fetch result for ${originalTitle}`);

            // 1. Centralized Cache Update (Delegated to CacheWikipedia)
            if (window.CacheWikipedia && typeof CacheWikipedia.updateWikipediaEntryData === 'function') {
                const updated = await CacheWikipedia.updateWikipediaEntryData(originalTitle, {
                    title: data.title,
                    snippet: data.snippet,
                    imageUrl: data.imageUrl,
                    lastUpdate: data.lastUpdate || new Date().toISOString()
                });
                if (updated !== true) return false;
            } else if (window.WikiManager && WikiManager.wikiCacheStore) {
                // Fallback for missing facade: direct store update (Less ideal but compatible)
                if (!WikiManager.wikiCacheStore.entryResults) WikiManager.wikiCacheStore.entryResults = {};
                if (!WikiManager.wikiCacheStore.entryResults[originalTitle]) WikiManager.wikiCacheStore.entryResults[originalTitle] = {};

                WikiManager.wikiCacheStore.entryResults[originalTitle].main = {
                    title: data.title,
                    snippet: data.snippet,
                    imageUrl: data.imageUrl,
                    lastUpdate: data.lastUpdate || new Date().toISOString()
                };
                if (typeof window.StorageManager?.saveHeavyData !== 'function'
                    || !await StorageManager.saveHeavyData('wikiCacheStore', WikiManager.wikiCacheStore)) return false;
            } else { return false; }

            if (!scope.current()) return false;
            // Update the entry in the list
            const currentEntries = this.getEntries();
            let entryIndex = currentEntries.findIndex(e => e.title === originalTitle);
            if (entryIndex === -1) {
                entryIndex = currentEntries.findIndex(e => e.title === data.title);
            }

            if (entryIndex !== -1) {
                const nextEntries = currentEntries.map((entry,index) =>
                    index === entryIndex ? {...entry,imageUrl:data.imageUrl} : entry);
                if (!await this.saveEntries(nextEntries) || !scope.current()) return false;

                console.log(`Updated data for ${originalTitle}, re-rendering list.`);
                if (window.WikiManager && typeof WikiManager.renderWikiEntryList === 'function') {
                    WikiManager.renderWikiEntryList(true);
                }
            }
            return true;
        },

        /**
         * Legacy fetch fallback
         */
        _legacyFetch: async function (title, scope) {
            let url = `https://en.wikipedia.org/w/api.php?action=query&titles=${encodeURIComponent(title)}&prop=extracts|pageimages&exintro=1&pithumbsize=300&redirects=1&pilicense=any&format=json&origin=*`;
            try {
                const fetchWikipediaJson = window.EveOS?.API?.Core?.fetchWikimediaJson;
                let data = typeof fetchWikipediaJson === 'function'
                    ? await fetchWikipediaJson(url)
                    : await (await fetch(url)).json();
                let page = Object.values(data.query?.pages || {})[0];
                if (page && !page.missing) {
                    return await this._handleFetchResult(title, {
                        title: page.title,
                        snippet: page.extract,
                        imageUrl: page.thumbnail ? page.thumbnail.source : null,
                        lastUpdate: new Date().toISOString()
                    }, scope);
                }
            } catch (e) {
                console.error(`WikiEntries: Legacy fetch error for ${title}:`, e);
            }
            return false;
        },

        // Helper to get entries from storage
        getEntries: function () {
            if (Array.isArray(window.WikiManager?.wikiEntries)) {
                return WikiManager.wikiEntries;
            }
            if (typeof window.StorageManager?._getPrefixedKey === 'function') {
                return StorageManager.loadData('wikiEntries', []);
            }
            return JSON.parse(localStorage.getItem('wikiEntries') || '[]');
        },

        // Helper to save entries to storage
        saveEntries: async function (entries) {
            const scope = captureScope();
            const saved = await window.EveStorageRuntime?.updateLegacyKnowledge?.('wikiEntries', () => entries, scope.key);
            if (saved && scope.manager && scope.current()) scope.manager._wikiEntries = entries;
            return saved === true;
        }
    };

    // Initialize
    window.WikiEntries = WikiEntries;
    WikiEntries.init();

    // Register with ModuleRegistry if available
    if (window.ModuleRegistry && typeof ModuleRegistry.register === 'function') {
        ModuleRegistry.register('WikiEntries', WikiEntries);
    }
})();
