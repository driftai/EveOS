/**
 * Search UI Renderer Fandom Component
 * Handles rendering of Fandom search results.
 */
const SearchUIRendererFandom = {};

/**
 * Initialize the module
 */
SearchUIRendererFandom.init = function () {
    console.log('SearchUIRendererFandom initialized');
};

/**
 * Render Fandom search results (Moved from FandomSearch)
 * @param {Array} results - The results to render
 * @param {Element|string} container - Container element or selector
 * @param {string} query - The search query
 * @param {Object} handlers - Event handlers
 */
SearchUIRendererFandom.renderFandomResults = function (results, container, query, handlers = {}) {
    console.log(`SearchUIRendererFandom: Rendering ${results.length} Fandom results matching "${query}"`);

    // Handle container as string (selector) or element
    let resultsContainer = container;
    if (typeof container === 'string') {
        resultsContainer = document.querySelector(container) || document.getElementById(container);
    }

    if (!resultsContainer) {
        console.error('SearchUIRendererFandom: Results container not found');
        return;
    }

    // Clear previous results
    resultsContainer.innerHTML = '';

    // Check if we have results
    if (!results || !Array.isArray(results) || results.length === 0) {
        resultsContainer.innerHTML = `<div class="no-results">No Fandom community wikis found. Try a different search term.</div>`;
        return;
    }

    // Create results container
    const resultsGrid = document.createElement('div');
    resultsGrid.className = 'fandom-search-results';

    // Add each result
    results.forEach(result => {
        const resultElement = document.createElement('div');
        resultElement.className = 'search-result-item';

        if (!result || (!result.url && !result.domain)) return;
        const title = result.name || result.title || '';
        const url = result.url || `https://${result.domain}`;
        let parsed;
        try { parsed = new URL(url); } catch { return; }
        if (!['http:', 'https:'].includes(parsed.protocol)) return;
        const isAdded = handlers.isAdded?.(url, parsed.hostname) || false;
        resultElement.innerHTML = `
            <div class="wiki-content">
                <a target="_blank" class="wiki-link">
                    <div class="wiki-info">
                        <h3 class="wiki-title"></h3>
                        <p class="wiki-description"></p>
                        <span class="wiki-url"></span>
                    </div>
                </a>
                <div class="wiki-actions">
                    <button class="action-btn add-btn add-wiki-btn"></button>
                </div>
            </div>
        `;
        const link = resultElement.querySelector('.wiki-link');
        link.href = url;
        if (result.favicon) {
            const icon = document.createElement('img');
            icon.src = result.favicon;
            icon.alt = 'Wiki favicon';
            icon.className = 'wiki-favicon';
            link.prepend(icon);
        }
        link.querySelector('.wiki-title').textContent = title;
        link.querySelector('.wiki-description').textContent = result.description || '';
        link.querySelector('.wiki-url').textContent = url;
        const button = resultElement.querySelector('.add-wiki-btn');
        button.dataset.url = url;
        button.dataset.title = title;
        button.disabled = isAdded;
        button.textContent = isAdded ? 'Added' : 'Add';
        resultsGrid.appendChild(resultElement);
    });

    resultsContainer.appendChild(resultsGrid);

    // Attach event listeners
    const buttons = resultsGrid.querySelectorAll('.add-wiki-btn');
    buttons.forEach(btn => {
        btn.onclick = function (e) {
            e.preventDefault(); // Prevent accidental navigation or submission
            if (handlers.onAdd) {
                // Pass url and title
                handlers.onAdd(btn.dataset.url, btn.dataset.title, btn);
            }
        };
    });
};

window.SearchUIRendererFandom = SearchUIRendererFandom;
