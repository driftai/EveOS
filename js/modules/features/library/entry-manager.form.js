window.EveLibrary = window.EveLibrary || {};
window.EveLibrary.EntryManagerModules = window.EveLibrary.EntryManagerModules || {};

(function () {
    if (window.EveLibrary.EntryManagerModules.createFormHelpers) return;

    window.EveLibrary.EntryManagerModules.createFormHelpers = function createFormHelpers(deps) {
        const State = deps.State;
        const Ratings = deps.Ratings;

        function getWorkspaceId() {
            if (typeof State?.getCurrentWorkspaceId === 'function') {
                return State.getCurrentWorkspaceId();
            }
            if (window.eveState?.config?.activeWorkspace) return String(window.eveState.config.activeWorkspace);
            if (typeof config !== 'undefined' && config?.activeWorkspace) return String(config.activeWorkspace);
            return 'main';
        }

        function generateUniqueId() {
            return Date.now() + Math.random().toString(36).substr(2, 9);
        }

        function parseUniqueCsvList(value) {
            return window.EveLibrary.UIShared.parseUniqueCsvList(value);
        }

        function normalizeCommaSeparatedValue(value) {
            return parseUniqueCsvList(value).join(', ');
        }

        function getFormData(categoryName) {
            const prefix = `lib-${categoryName.replace(/[^a-zA-Z0-9]/g, '_')}-`;
            const rawSourceUrl = document.getElementById(prefix + 'source-url')?.value.trim() || '';
            const author = document.getElementById(prefix + 'author')?.value.trim() || '';
            const authorAltNames = parseUniqueCsvList(document.getElementById(prefix + 'author-alt-names')?.value || '')
                .filter(name => name.toLowerCase() !== author.toLowerCase());
            const title = document.getElementById(prefix + 'title')?.value.trim() || '';
            const titleAltNames = parseUniqueCsvList(document.getElementById(prefix + 'title-alt-names')?.value || '')
                .filter(name => name.toLowerCase() !== title.toLowerCase());
            const allProviders = (window.EveLibrary?.RatingsEngineFoundation?.PROVIDERS)
                || ['anilist', 'myanimelist', 'mangadex', 'kitsu', 'tvmaze', 'mangaupdates', 'comick', 'openlibrary', 'wlnupdates', 'itunes'];
            const apiRatingFieldMap = {};
            allProviders.forEach(function (p) { apiRatingFieldMap[p] = prefix + 'api-rating-' + p; });
            const apiRatingsProvided = Object.values(apiRatingFieldMap).some(id => !!document.getElementById(id));
            const rawApiRatings = {};
            allProviders.forEach(function (p) { rawApiRatings[p] = document.getElementById(apiRatingFieldMap[p])?.value ?? null; });
            const apiRatings = Ratings?.sanitizeApiRatings ? Ratings.sanitizeApiRatings(rawApiRatings) : rawApiRatings;
            return {
                title,
                titleAltNames,
                author,
                authorAltNames,
                artist: normalizeCommaSeparatedValue(document.getElementById(prefix + 'artist')?.value || ''),
                genre: normalizeCommaSeparatedValue(document.getElementById(prefix + 'genre')?.value || ''),
                status: document.getElementById(prefix + 'status')?.value || '',
                chapter: parseInt(document.getElementById(prefix + 'chapter')?.value) || 0,
                season: parseInt(document.getElementById(prefix + 'season')?.value) || 0,
                episode: parseInt(document.getElementById(prefix + 'episode')?.value) || 0,
                summary: document.getElementById(prefix + 'summary')?.value.trim() || '',
                rating: document.getElementById(prefix + 'rating')?.value || '',
                language: document.getElementById(prefix + 'language')?.value.trim() || '',
                sourceUrl: rawSourceUrl
                    ? (window.EveLinkForm?.normalizeStoredUrl ? window.EveLinkForm.normalizeStoredUrl(rawSourceUrl) : normalizeUrl(rawSourceUrl))
                    : '',
                tags: parseUniqueCsvList(document.getElementById(prefix + 'tags')?.value || ''),
                imageUrl: document.getElementById(prefix + 'image-url')?.value.trim() || '',
                apiRatings,
                apiRatingsProvided
            };
        }

        return {
            getWorkspaceId,
            generateUniqueId,
            parseUniqueCsvList,
            normalizeCommaSeparatedValue,
            getFormData
        };
    };
})();
