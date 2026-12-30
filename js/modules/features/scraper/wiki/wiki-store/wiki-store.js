/**
 * Wiki Store Module
 * Handles scoped data persistence for Fandom domains and Wikipedia entries/categories.
 */
const WikiStore = {};

WikiStore.init = function () {
    console.log('WikiStore initialized');
    if (window.ModuleRegistry) window.ModuleRegistry.register('WikiStore', WikiStore);
};

WikiStore.captureScope = function () {
    const manager = window.StorageManager;
    const context = manager?.categoryContext || 'global';
    return { manager, context, current: () => !!manager && manager === window.StorageManager
        && context === (manager.categoryContext || 'global') && !window.__eveCoreStartupHold };
};

async function readWikiStoreList(keyName, fallback, scope = WikiStore.captureScope()) {
    const manager = scope.manager;
    if (!manager || typeof manager.loadDataAsync !== 'function') return [];
    return await manager.loadDataAsync(manager.KEYS?.[keyName] || fallback, [], scope.context);
}

// Serialize overlapping ordinary mutations of the same physical list so both
// cannot read an old value and then acknowledge competing replacements.
// The existing StorageManager remains the durable write/admission authority.
const wikiStorePendingLists = new Map();
async function mutateWikiStoreList(keyName, fallback, update) {
    const scope = WikiStore.captureScope();
    const manager = scope.manager;
    if (!scope.current() || typeof manager?.saveDataAsync !== 'function') return false;
    const key = manager.KEYS?.[keyName] || fallback;
    const physical = manager._getPrefixedKey?.(key, scope.context) || JSON.stringify([scope.context, key]);
    const run = async () => {
        try {
            if (!scope.current()) return false;
            const old = await readWikiStoreList(keyName, fallback, scope);
            if (!scope.current() || !Array.isArray(old)) return false;
            const next = update(old);
            if (!Array.isArray(next)) return false;
            const saved = await manager.saveDataAsync(key, next, scope.context);
            return saved === true && scope.current();
        } catch (error) {
            console.warn('WikiStore: scoped mutation failed', keyName, error);
            return false;
        }
    };
    const previous = wikiStorePendingLists.get(physical);
    const pending = previous ? previous.then(run, run) : run();
    wikiStorePendingLists.set(physical, pending);
    try { return await pending; }
    finally {
        if (wikiStorePendingLists.get(physical) === pending) wikiStorePendingLists.delete(physical);
    }
}

WikiStore.getFandomDomains = async function () {
    return await readWikiStoreList('FANDOM_DOMAINS', 'fandomDomains');
};

WikiStore.addFandomDomain = async function (domain, name, imageUrl) {
    return await mutateWikiStoreList('FANDOM_DOMAINS', 'fandomDomains', domains =>
        domains.some(item => item.domain === domain) ? null : domains.concat({ domain, name: name || domain, imageUrl: imageUrl || null }));
};

WikiStore.updateFandomDomain = async function (domain, data) {
    return await mutateWikiStoreList('FANDOM_DOMAINS', 'fandomDomains', domains => {
        const index = domains.findIndex(item => item.domain === domain);
        return index < 0 ? null : domains.map((item, i) => i === index ? { ...item, ...data } : item);
    });
};

WikiStore.removeFandomDomain = async function (domain) {
    return await mutateWikiStoreList('FANDOM_DOMAINS', 'fandomDomains', domains => {
        const next = domains.filter(item => item.domain !== domain);
        return next.length === domains.length ? null : next;
    });
};

WikiStore.getWikiEntries = async function () {
    return await readWikiStoreList('WIKI_ENTRIES', 'wikiEntries');
};

WikiStore.addWikiEntry = async function (title, name, imageUrl) {
    return await mutateWikiStoreList('WIKI_ENTRIES', 'wikiEntries', entries =>
        entries.some(item => item.title === title) ? null : entries.concat({ title, name: name || title, imageUrl: imageUrl || null }));
};

WikiStore.removeWikiEntry = async function (title) {
    return await mutateWikiStoreList('WIKI_ENTRIES', 'wikiEntries', entries => {
        const next = entries.filter(item => item.title !== title);
        return next.length === entries.length ? null : next;
    });
};

WikiStore.getWikiCategories = async function () {
    return await readWikiStoreList('WIKI_CATEGORIES', 'wikiCategories');
};

WikiStore.addWikiCategory = async function (category, name) {
    category = String(category || '').replace(/^Category:/i, '');
    if (!category) return false;
    const defaultName = category.replace(/_/g, ' ').split(' ')
        .map(word => word.charAt(0).toUpperCase() + word.slice(1)).join(' ');
    return await mutateWikiStoreList('WIKI_CATEGORIES', 'wikiCategories', categories =>
        categories.some(item => item.category.toLowerCase() === category.toLowerCase()) ? null : categories.concat({
            category, name: name || defaultName, url: `https://en.wikipedia.org/wiki/Category:${encodeURIComponent(category)}`,
            addedAt: new Date().toISOString()
        }));
};

WikiStore.removeWikiCategory = async function (category) {
    return await mutateWikiStoreList('WIKI_CATEGORIES', 'wikiCategories', categories => {
        const next = categories.filter(item => item.category !== category);
        return next.length === categories.length ? null : next;
    });
};

window.WikiStore = WikiStore;
