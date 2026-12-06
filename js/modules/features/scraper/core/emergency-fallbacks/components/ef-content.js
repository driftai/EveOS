/**
 * Emergency Fallbacks Content Component
 * Handles critical functionality checks for content-related systems (Search, WikiManager).
 */
const EmergencyFallbacksContent = {};

/**
 * Initialize the module
 */
EmergencyFallbacksContent.init = function () {
    console.log('EmergencyFallbacksContent initialized');
};

/**
 * Ensure searchContent function is available
 */
EmergencyFallbacksContent._ensureSearchCoordinator = function () {
    if (typeof window.searchContent !== 'function') {
        window.searchContent = function (query) {
            // Publish an event instead of calling directly
            if (window.EventBus && typeof EventBus.publish === 'function') {
                console.log('ModuleUtilities: Search button click publishing ui:searchRequested');
                EventBus.publish('ui:searchRequested', { query: query });
            } else {
                console.error('ModuleUtilities: EventBus not available for search button click.');
                alert('Cannot initiate search. EventBus missing.');
            }
        };
    }
};

/**
 * Ensure directAddWikiEntry function is available
 */
EmergencyFallbacksContent._ensureDirectAddWikiEntry = function () {
    if (typeof window.directAddWikiEntry !== 'function') {
        console.log('Creating emergency directAddWikiEntry function');
        window.directAddWikiEntry = async function (title, url) {
            console.log(`Emergency directAddWikiEntry called with title: ${title}`);

            // Try to use WikiManager
            if (window.WikiManager && typeof WikiManager.addWikiEntry === 'function') {
                WikiManager.addWikiEntry(title, url);
            } else {
                const entry = {
                    title: title || 'Unnamed Entry',
                    url: url || `https://en.wikipedia.org/wiki/${encodeURIComponent(title || '')}`
                };
                let exists = false;
                const saved = await window.EveStorageRuntime?.updateLegacyKnowledge?.('wikiEntries', stored => {
                    const records = stored ?? [];
                    exists = records.some(record => record.title === entry.title);
                    return exists ? undefined : [...records,entry];
                });
                if (exists) {
                    alert(`${entry.title} is already in your collection.`);
                } else if (saved) {
                    window.WikiManager?.renderWikiEntryList?.(true);
                    alert(`Added ${entry.title} to your collection!`);
                } else {
                    alert('The collection could not be saved. Please try again.');
                }
            }
        };
    }
};

/**
 * Ensure directAddFandomDomain function is available
 */
EmergencyFallbacksContent._ensureDirectAddFandomDomain = function () {
    if (typeof window.directAddFandomDomain !== 'function') {
        console.log('Creating emergency directAddFandomDomain function');
        window.directAddFandomDomain = async function (domain, name) {
            console.log(`Emergency directAddFandomDomain called with domain: ${domain}`);

            // Try to use WikiManager
            if (window.WikiManager && typeof WikiManager.addFandomDomain === 'function') {
                WikiManager.addFandomDomain(domain, name);
            } else {
                const domainObj = {
                    domain: domain || '',
                    name: name || (domain || '').split('.')[0],
                    url: `https://${domain}`
                };
                let exists = false;
                const saved = await window.EveStorageRuntime?.updateLegacyKnowledge?.('fandomDomains', stored => {
                    const records = stored ?? [];
                    exists = records.some(record => record.domain === domainObj.domain);
                    return exists ? undefined : [...records,domainObj];
                });
                if (exists) {
                    alert(`${domainObj.name} is already in your collection.`);
                } else if (saved) {
                    window.WikiManager?.renderFandomDomainList?.(true);
                    alert(`Added ${domainObj.name} to your collection!`);
                } else {
                    alert('The collection could not be saved. Please try again.');
                }
            }
        };
    }
};

window.EmergencyFallbacksContent = EmergencyFallbacksContent;
