/**
 * DOM Utils Module (Facade)
 * 
 * Common DOM manipulation and UI helper functions.
 * Delegates to DUQuery and DUManipulate.
 * 
 * @version 1.0.1 (Modularized)
 */

const DOMUtils = {
    version: '1.0.1',
    _initialized: false,

    /**
     * Initialize DOMUtils
     */
    init: function () {
        if (this._initialized) return this;
        this._initialized = true;
        this.initViewMoreResizeListener();
        return this;
    },

    /**
     * Creates a safe ID by encoding special characters.
     */
    safeId: function (str) {
        return window.DUQuery ? DUQuery.safeId(str) : (str ? encodeURIComponent(str).replace(/%/g, '_') : '');
    },

    /**
     * Check if an element has overflowing content
     */
    checkOverflow: function (element) {
        return window.DUManipulate ? DUManipulate.checkOverflow(element) : (element ? element.scrollHeight > element.clientHeight : false);
    },

    /**
     * Toggles the expanded state of an article snippet.
     */
    toggleSnippet: function (articleId) {
        if (window.DUManipulate) {
            DUManipulate.toggleSnippet(articleId, window.DUQuery);
        }
    },

    /**
     * Toggles the expanded state of an article's categories section.
     */
    toggleCategories: function (articleId) {
        if (window.DUManipulate) {
            DUManipulate.toggleCategories(articleId, window.DUQuery);
        }
    },

    addResultSnippetToggle: function (container, snippet, snippetText) {
        if (!snippetText || snippetText.length <= 80) return;
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'view-more-btn';
        button.textContent = 'View More';
        button.setAttribute('aria-expanded', 'false');
        button.addEventListener('click', (event) => {
            event.stopPropagation();
            event.preventDefault();
            const expanded = snippet.classList.toggle('expanded');
            button.textContent = expanded ? 'Show Less' : 'View More';
            button.setAttribute('aria-expanded', String(expanded));
            snippet.style.display = expanded ? 'block' : '';
            snippet.style.webkitLineClamp = expanded ? 'unset' : '';
            snippet.style.maxHeight = expanded ? 'none' : '';
        });
        container.appendChild(button);

        // Allow layout to settle and tolerate subpixel rounding.
        setTimeout(() => {
            if (snippet.scrollHeight > snippet.clientHeight + 2) {
                button.classList.add('visible');
                button.style.display = 'inline-block';
            }
        }, 100);
    },

    renderResultCategories: function (container, result) {
        if (!result.categories?.length) return;
        const categoriesDiv = document.createElement('div');
        categoriesDiv.className = 'result-categories';

        const limit = 5;
        const hasOverflow = result.categories.length > limit;
        const toggleTag = hasOverflow ? document.createElement('button') : null;
        let expanded = false;
        if (toggleTag) {
            toggleTag.type = 'button';
            toggleTag.className = 'category-tag toggle-tag';
            toggleTag.style.cursor = 'pointer';
            toggleTag.style.fontStyle = 'italic';
            toggleTag.style.backgroundColor = 'rgba(0,0,0,0.05)';
            toggleTag.addEventListener('click', (event) => {
                event.stopPropagation();
                event.preventDefault();
                expanded = !expanded;
                renderTags();
            });
            categoriesDiv.appendChild(toggleTag);
        }

        function renderTags() {
            // Keep the button mounted so keyboard focus survives expansion.
            categoriesDiv.querySelectorAll('a.category-tag').forEach((tag) => tag.remove());
            const tagsToShow = expanded ? result.categories : result.categories.slice(0, limit);

            tagsToShow.forEach(cat => {
                // Determine Category URL
                let catUrl = '#'; // Default
                const safeCat = encodeURIComponent(cat.replace(/ /g, '_'));

                if (result.source === 'wikipedia') {
                    catUrl = `https://en.wikipedia.org/wiki/Category:${safeCat}`;
                } else if (result.domain) {
                    // For Fandom, try to construct the URL
                    // Ensure domain doesn't have protocol
                    const cleanDomain = result.domain.replace(/^https?:\/\//, '');
                    catUrl = `https://${cleanDomain}/wiki/Category:${safeCat}`;
                }

                const tag = document.createElement('a');
                tag.className = 'category-tag';
                tag.textContent = cat;
                tag.href = catUrl;
                tag.target = '_blank';
                tag.style.textDecoration = 'none'; // Keep look of a tag
                tag.style.color = 'inherit';

                // Prevent click propagation to card and open in popup
                tag.onclick = (e) => {
                    e.stopPropagation();
                    if (typeof window.PopupManager?.openPopup === 'function') {
                        e.preventDefault();
                        window.PopupManager.openPopup(catUrl, `Category: ${cat}`);
                    }
                };

                categoriesDiv.insertBefore(tag, toggleTag);
            });

            if (toggleTag) {
                toggleTag.textContent = expanded ? 'Show less' : `+${result.categories.length - limit} more`;
                toggleTag.setAttribute('aria-expanded', String(expanded));
            }
        }

        renderTags();
        container.appendChild(categoriesDiv);
    },

    /**
     * Update visibility of "View More" buttons based on content overflow
     */
    updateViewMoreButtons: function () {
        if (window.DUManipulate) {
            DUManipulate.updateViewMoreButtons();
        }
    },

    /**
     * Change the layout mode
     */
    changeLayout: function (layout) {
        if (window.DUManipulate) {
            DUManipulate.changeLayout(layout);
        }
    },

    /**
     * Initialize the window resize listener for updating View More buttons
     * Should be called once during app initialization
     */
    initViewMoreResizeListener: function () {
        window.addEventListener('resize', () => {
            if (window._viewMoreResizeTimeout) {
                clearTimeout(window._viewMoreResizeTimeout);
            }
            window._viewMoreResizeTimeout = setTimeout(() => {
                this.updateViewMoreButtons();
            }, 100);
        });
    }
};

// Register with ModuleRegistry if available
if (window.ModuleRegistry && typeof window.ModuleRegistry.register === 'function') {
    window.ModuleRegistry.register('DOMUtils', DOMUtils);
}

// Make globally available
window.DOMUtils = DOMUtils;

// Global helpers for DOM interaction (maintain backward compatibility)
window.safeId = function (str) { return DOMUtils.safeId(str); };
window.toggleSnippet = function (articleId) { DOMUtils.toggleSnippet(articleId); };
window.toggleCategories = function (articleId) { DOMUtils.toggleCategories(articleId); };
window.checkOverflow = function (element) { return DOMUtils.checkOverflow(element); };
window.updateViewMoreButtons = function () { DOMUtils.updateViewMoreButtons(); };
window.changeLayout = function (layout) { DOMUtils.changeLayout(layout); };
window.updateLayout = function (layout) { DOMUtils.changeLayout(layout); };

// Initialize listeners
if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () {
        DOMUtils.init();
    });
} else {
    DOMUtils.init();
}
