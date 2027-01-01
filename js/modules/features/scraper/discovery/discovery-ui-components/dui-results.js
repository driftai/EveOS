/**
 * Discovery UI Results Module
 * Handles rendering of search results
 */
const DUIResults = {};

/**
 * Renders Google-style search results
 * @param {Array} results - The results to display
 * @param {HTMLElement} container - The container to render in
 * @param {string} searchTerm - The search term
 */
DUIResults.renderGoogleSearchResults = function (results, container, searchTerm) {
    if (!Array.isArray(results) || !container) return;
    const targetContainer = container.querySelector('.google-search-results-container.fandom-results') || container;
    targetContainer.querySelectorAll(':scope > .google-result').forEach(row => row.remove());

    const communities = [];
    for (const item of results) {
        if (typeof item?.domain !== 'string') continue;
        const domain = item.domain.trim();
        try {
            const url = new URL(/^https?:\/\//i.test(domain) ? domain : 'https://' + domain);
            if (!url.hostname.endsWith('.fandom.com') || url.hostname === 'www.fandom.com' ||
                url.username || url.password || url.port) continue;
            url.protocol = 'https:';
            communities.push({ item, url });
        } catch { /* Ignore a malformed provider row without losing other results. */ }
    }
    const setLabel = (element, value) => {
        if (typeof window.DUIUtils?.highlightSearchTerms === 'function') {
            element.innerHTML = window.DUIUtils.highlightSearchTerms(value, searchTerm);
        } else {
            element.textContent = value;
        }
    };

    // Update search stats
    const statsEl = targetContainer.querySelector('.google-search-stats');
    if (statsEl) {
        const randomMs = Math.floor(Math.random() * 900) + 100;
        statsEl.textContent = `About ${communities.length} results (0.${randomMs} seconds)`;
    }

    // For each result, create a Google-like search result
    communities.forEach(({ item: result, url }) => {
        const resultElement = document.createElement('div');
        resultElement.className = 'google-result';

        const displayUrl = url.href === url.origin + '/' ? url.origin : url.href;
        const urlLine = document.createElement('div');
        urlLine.className = 'google-result-url';
        const icon = document.createElement('img');
        icon.className = 'google-result-favicon';
        icon.onerror = () => { icon.style.display = 'none'; };
        const src = window.EveFaviconUtils?.getBestEffortSrc?.(url.hostname, 32);
        if (src) icon.src = src;
        else icon.hidden = true;
        const site = document.createElement('span');
        site.className = 'google-site-url';
        site.textContent = url.hostname;
        const path = document.createElement('span');
        path.className = 'google-url-path';
        path.textContent = url.pathname === '/' ? '' : url.pathname;
        urlLine.append(icon, site, path);

        // Create title with highlighting
        const resultTitle = document.createElement('a');
        resultTitle.className = 'google-result-title';
        resultTitle.href = displayUrl;
        resultTitle.target = '_blank';
        resultTitle.rel = 'noopener noreferrer';
        setLabel(resultTitle, result.name || url.hostname);

        // Create description with highlighting
        const resultDesc = document.createElement('div');
        resultDesc.className = 'google-result-description';
        setLabel(resultDesc, result.description || 'Fandom community wiki page');

        // Create sidebar with site links if available
        const sidelinks = document.createElement('div');
        sidelinks.className = 'google-result-sitelinks';

        // Common pages for wikis
        const commonPages = [
            'Characters', 'Episodes', 'Locations', 'Weapons', 'Gallery'
        ];

        // Add two random common pages
        const randomPages = commonPages.sort(() => 0.5 - Math.random()).slice(0, 2);
        randomPages.forEach(page => {
            const link = document.createElement('a');
            link.href = `${url.origin}/wiki/${page}`;
            link.target = '_blank';
            link.rel = 'noopener noreferrer';
            link.textContent = page;
            sidelinks.appendChild(link);
        });

        // Assemble the result
        resultElement.appendChild(urlLine);
        resultElement.appendChild(resultTitle);
        resultElement.appendChild(resultDesc);

        if (Math.random() > 0.5) { // Only show sitelinks sometimes
            resultElement.appendChild(sidelinks);
        }

        // Add option to add to collection
        const addButton = document.createElement('button');
        addButton.className = 'google-result-add-btn';
        addButton.innerHTML = '+ Add to collection';
        addButton.dataset.domain = url.hostname;
        addButton.dataset.name = result.name || '';
        addButton.dataset.url = displayUrl;
        addButton.dataset.description = result.description || '';

        // Add event listener
        addButton.addEventListener('click', function (e) {
            e.preventDefault();
            e.stopPropagation();
            const data = this.dataset;

            // Call the WikiManager add function if available
            if (window.WikiManager && typeof WikiManager.addFandomWiki === 'function') {
                WikiManager.addFandomWiki({
                    domain: data.domain,
                    name: data.name,
                    url: data.url,
                    description: data.description
                });

                // Provide visual feedback
                this.textContent = 'Added!';
                this.disabled = true;
                this.classList.add('added');

                setTimeout(() => {
                    this.textContent = '+ Add to collection';
                    this.disabled = false;
                    this.classList.remove('added');
                }, 2000);
            } else {
                // Fallback if WikiManager not available
                alert(`Added ${data.name} to collection (Simulated)`);
            }
        });

        resultElement.appendChild(addButton);

        // Add the result to the container
        targetContainer.appendChild(resultElement);
    });
};

// Ensure global availability
window.DUIResults = DUIResults;
console.log('[DUIResults] Loaded');
