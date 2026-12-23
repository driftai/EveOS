const fs = require('fs');
const path = require('path');
const vm = require('vm');
const { createLocalStorage, createStorageManager } = require('./helpers/api-cache-storage-fixture.cjs');

const repoRoot = path.resolve(__dirname, '..', '..');

function assert(condition, message) {
    if (!condition) {
        console.error('ASSERT_FAILED:', message);
        process.exit(1);
    }
}

const resultsCounter = { textContent: '0' };
const resultsContainer = {
    style: { display: 'none' },
    innerHTML: '',
    dataset: {}
};

const context = {
    console,
    setTimeout,
    clearTimeout,
    Date,
    Math,
    localStorage: createLocalStorage(),
    document: {
        getElementById(id) {
            if (id === 'resultCount') return resultsCounter;
            return null;
        },
        querySelectorAll() {
            return [];
        }
    },
    window: {
        currentCategoryCtx: 'Alpha',
        setTimeout,
        clearTimeout,
        document: null,
        StorageManager: createStorageManager(),
        EveOS: {
            API: {
                Display: {
                    displayResults(sourceResults, container) {
                        container.innerHTML = JSON.stringify(sourceResults);
                    }
                },
                Core: {},
                MangaDex: {
                    async searchMangaDex(query) {
                        await new Promise((resolve) => setTimeout(resolve, query === 'naruto' ? 120 : 20));
                        return { data: [{ id: `md-${query}`, title: query === 'naruto' ? 'Naruto' : 'Bleach' }] };
                    }
                },
                Jikan: {
                    async searchJikanManga() { return { data: [] }; },
                    async searchJikanAnime() { return { data: [] }; }
                },
                AniList: {
                    async searchAniListManga() { return { data: { Page: { media: [] } } }; },
                    async searchAniListAnime() { return { data: { Page: { media: [] } } }; }
                },
                MangaUpdates: {
                    async searchMangaUpdates() { return { results: [] }; }
                },
                Kitsu: {
                    async searchKitsuAnime() { return { data: [] }; },
                    async searchKitsuManga() { return { data: [] }; }
                },
                TVmaze: {
                    async searchTVmaze() { return []; }
                },
                iTunes: {
                    async searchiTunes() { return { results: [] }; }
                },
                WlnUpdates: {
                    async searchWlnUpdates() { return { data: [] }; }
                },
                OpenLibrary: {
                    async searchOpenLibrary(query) {
                        await new Promise((resolve) => setTimeout(resolve, query === 'bleach' ? 40 : 10));
                        return { docs: [{ key: `/works/${query}`, title: query === 'bleach' ? 'Bleach Archive' : 'Naruto Archive' }] };
                    }
                },
                ComicK: {
                    async searchComicK() { return []; }
                }
            }
        }
    }
};

context.window.window = context.window;
context.window.document = context.document;
context.StorageManager = context.window.StorageManager;

const vmContext = vm.createContext(context);

function loadScript(relPath) {
    const code = fs.readFileSync(path.join(repoRoot, relPath), 'utf8');
    vm.runInContext(code, vmContext, { filename: relPath });
}

[
    'js/modules/features/api-search/api-cache.shared.js',
    'js/modules/features/api-search/api-cache.storage.js',
    'js/modules/features/api-search/api-cache.query.js',
    'js/modules/features/api-search/api-cache.js',
    'js/modules/features/api-search/components/api-manager-utils.js',
    'js/modules/features/api-search/components/api-manager-prefs.js',
    'js/modules/features/api-search/components/api-manager-providers.js',
    'js/modules/features/api-search/components/api-manager-ui-core.js',
    'js/modules/features/api-search/components/api-manager-ui-unidex.results.js',
    'js/modules/features/api-search/components/api-manager-orchestrator.shared.js',
    'js/modules/features/api-search/components/api-manager-orchestrator.api.js',
    'js/modules/features/api-search/components/api-manager-orchestrator.knowledge.js',
    'js/modules/features/api-search/components/api-manager-orchestrator.run.js',
    'js/modules/features/api-search/components/api-manager-orchestrator.js'
].forEach(loadScript);
loadScript('js/modules/features/api-search/index.js');

(async () => {
    const api = context.window.EveOS.API;
    context.window.StorageManager.setCategoryContext('Alpha');

    const firstSearchPromise = api.Manager.runSearch('naruto', resultsContainer, null, {
        categoryName: 'Alpha',
        providerKey: 'mangadex',
        liveResults: true,
        hybridResults: true
    });

    await new Promise((resolve) => setTimeout(resolve, 15));

    const secondSearchPromise = api.Manager.runSearch('bleach', resultsContainer, null, {
        categoryName: 'Alpha',
        providerKey: 'openlibrary',
        liveResults: true,
        hybridResults: true
    });

    assert(!resultsContainer.innerHTML.includes('Naruto'), 'Stale Naruto results should clear as soon as the next provider search starts');

    const [firstResult, secondResult] = await Promise.all([firstSearchPromise, secondSearchPromise]);

    assert(firstResult === null, 'Older in-flight search should not overwrite a newer provider search');
    assert(resultsContainer.innerHTML.includes('Bleach Archive'), 'Final rendered results should come from the latest search');
    assert(!resultsContainer.innerHTML.includes('Naruto'), 'Older provider results must not overwrite the latest results');
    assert(secondResult?.meta?.fromCache === false, 'Latest search should report a live render');

    // Switch providers again while a completed result is actually visible.
    assert(resultsCounter.textContent === '1', 'Completed search should show its result count');
    const nextSearchPromise = api.Manager.runSearch('naruto', resultsContainer, null, {
        categoryName: 'Alpha',
        providerKey: 'mangadex',
        liveResults: true,
        hybridResults: true
    });
    assert(!resultsContainer.innerHTML.includes('Bleach Archive'), 'Previous rendered results must clear while the next provider loads');
    assert(resultsCounter.textContent === '0', 'Previous result count must reset while the next provider loads');

    await nextSearchPromise;
    assert(resultsContainer.innerHTML.includes('Naruto'), 'New provider results should render after loading');
    assert(!resultsContainer.innerHTML.includes('Bleach Archive'), 'Previous rendered results must stay cleared');
    assert(resultsCounter.textContent === '1', 'New provider result count should restore after loading');

    console.log('API_SEARCH_STALE_RESULTS_SMOKE_OK');
})().catch((error) => {
    console.error(error);
    process.exit(1);
});
