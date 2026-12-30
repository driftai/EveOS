/**
 * Thumbnail Loader Module
 * 
 * Handles fetching and lazy-loading thumbnails for Wikipedia and Fandom results.
 */
const ThumbnailLoader = {};

/**
 * Initialize the module
 */
ThumbnailLoader.init = function () {
    console.log('ThumbnailLoader initialized');
    if (window.ModuleRegistry) {
        window.ModuleRegistry.register('ThumbnailLoader', ThumbnailLoader);
    }
};

/**
 * Fetch thumbnails for Wikipedia results in batches
 * @param {Array} results - Array of result objects to fetch thumbnails for
 * @returns {Promise<Array>} - Results with thumbnails populated
 */
ThumbnailLoader.fetchWikipediaThumbnails = async function (results) {
    const resultsToFetch = results.filter(result =>
        !result.thumbnail &&
        !result.image &&
        !result.hasImage &&
        (result.wiki_name === 'Wikipedia' || result.wiki_url?.includes('wikipedia.org'))
    );

    if (resultsToFetch.length === 0) return results;

    console.log(`ThumbnailLoader: Fetching thumbnails for ${resultsToFetch.length} Wikipedia results`);

    try {
        // Process in batches to avoid overwhelming the API
        const batchSize = 10;
        for (let i = 0; i < resultsToFetch.length; i += batchSize) {
            const batch = resultsToFetch.slice(i, i + batchSize);
            const titles = batch.map(result => result.title).join('|');

            const thumbnailUrl = `https://en.wikipedia.org/w/api.php?action=query&titles=${encodeURIComponent(titles)}&prop=pageimages&pithumbsize=200&format=json&origin=*`;

            try {
                const response = await fetch(thumbnailUrl);
                if (!response.ok) continue;

                const data = await response.json();
                if (!data.query || !data.query.pages) continue;

                // Process each page
                Object.values(data.query.pages).forEach(page => {
                    if (page.thumbnail && page.thumbnail.source) {
                        // Find the corresponding result
                        const result = results.find(r => r.title === page.title);
                        if (result) {
                            result.thumbnail = page.thumbnail.source;
                            result.hasImage = true;
                        }
                    }
                });
            } catch (error) {
                console.warn('ThumbnailLoader: Error fetching thumbnails batch:', error);
            }
        }
    } catch (error) {
        console.warn('ThumbnailLoader: Error in thumbnail fetching:', error);
    }

    return results;
};

/**
 * Load thumbnails for Fandom results in the background (Lazy Loading)
 * Fetches thumbnails via Fandom API and updates the DOM directly
 * @param {Array} results - Array of result objects to fetch thumbnails for
 * @param {string} containerSelector - CSS selector for the results container
 * @returns {Promise<void>}
 */
ThumbnailLoader._fandomDomainCache = new Map(); // Cache promises or results

ThumbnailLoader.loadFandomThumbnails = async function (results, containerSelector = '#results') {
    const containerDiv = document.querySelector(containerSelector);
    if (!containerDiv) return;

    // The real transport facade exposes fetch, not getProxyUrl. On file pages,
    // do not bypass an unavailable transport with direct cross-origin requests.
    const proxy = window.CORSProxyManager;
    const fetcher = typeof proxy?.fetch === 'function'
        ? url => proxy.fetch(url)
        : window.location.protocol !== 'file:' ? url => fetch(url) : null;
    if (!fetcher) return;

    const grouped = new Map();
    for (const result of results) {
        if (!result || result.thumbnail || result.hasTriedThumbnail) continue;
        try {
            const raw = String(result.domain || result.url || '').trim();
            const url = new URL(result.domain && !/^https?:\/\//i.test(raw) ? `https://${raw}` : raw);
            if (!['https:', 'http:'].includes(url.protocol)) continue;
            const domain = url.hostname;
            if (!(domain === 'fandom.com' || domain.endsWith('.fandom.com') ||
                domain === 'wikia.com' || domain.endsWith('.wikia.com'))) continue;
            if (!grouped.has(domain)) grouped.set(domain, []);
            grouped.get(domain).push(result);
            result.hasTriedThumbnail = true;
        } catch (error) {
            // One incomplete result cannot prevent other valid domains from loading.
        }
    }

    for (const [domain, rows] of grouped) {
        let fetchPromise = ThumbnailLoader._fandomDomainCache.get(domain);
        if (!fetchPromise) {
            fetchPromise = (async () => {
                try {
                    const apiUrl = `https://${domain}/api/v1/Mercury/Wiki/Details`;
                    const response = await fetcher(apiUrl);
                    if (!response.ok) return null;
                    const data = await response.json();
                    return data.image || null;
                } catch (error) {
                    return null;
                }
            })();
            ThumbnailLoader._fandomDomainCache.set(domain, fetchPromise);
        }
        const image = await fetchPromise;
        if (!image && ThumbnailLoader._fandomDomainCache.get(domain) === fetchPromise) {
            ThumbnailLoader._fandomDomainCache.delete(domain);
        }
        for (const result of rows) {
            if (image) ThumbnailLoader.applyFandomThumbnail(result, image, containerDiv);
            else result.hasTriedThumbnail = false;
        }
    }
};

/**
 * Apply the found thumbnail to the result in the DOM
 */
ThumbnailLoader.applyFandomThumbnail = function (result, imageUrl, containerDiv) {
    result.thumbnail = imageUrl;
    result.hasImage = true;

    const link = Array.from(containerDiv.querySelectorAll('a[href]'))
        .find(anchor => anchor.getAttribute('href') === result.url);
    if (link) {
        const item = link.closest('.result-item, .search-result-item');
        if (item && !item.querySelector('.result-thumbnail')) {
            const img = document.createElement('img');
            img.src = imageUrl;
            img.className = 'result-thumbnail';
            // CRITICAL: Supress referrer to avoid Fandom hotlink protection (404/403 on localhost)
            img.referrerPolicy = 'no-referrer';
            img.style.maxWidth = '100px';
            img.style.maxHeight = '100px';
            img.style.objectFit = 'contain';

            item.insertBefore(img, item.firstChild);
            item.classList.add('has-thumbnail');
        }
    }
};

window.ThumbnailLoader = ThumbnailLoader;
