/**
 * View Grid Content - Details Component
 * Handles rendering of categories and snippets in a grid result card.
 */
(function () {
    'use strict';

    const VGCDetails = {
        /**
         * Render categories with expand/collapse logic
         * @param {Element} container - The container element
         * @param {object} result - The search result
         */
        renderCategories: function (container, result) {
            window.DOMUtils.renderResultCategories(container, result);
        },

        /**
         * Render snippet with "View More" functionality
         * @param {Element} container - The container element
         * @param {object} result - The search result
         * @param {object} options - Display options
         * @param {object} context - The ResultDisplay instance
         */
        renderSnippet: function (container, result, options, context) {
            const snippet = document.createElement('div');
            snippet.className = 'result-snippet';

            // Use description or snippet
            const snippetText = result.description || result.snippet;

            // If it's HTML content, set it directly
            if (snippetText && snippetText.includes('<') && snippetText.includes('>')) {
                snippet.innerHTML = snippetText;
            } else {
                // Otherwise set as text content
                snippet.textContent = snippetText || '';

                // Highlight query terms if needed
                if (options.highlightQuery && options.query) {
                    snippet.innerHTML = context.highlightQueryTerms(snippet.textContent, options.query);
                }
            }

            container.appendChild(snippet);

            // Add "View More" button for overflow handling
            // Only add if text is reasonably long
            if (snippetText && snippetText.length > 80) {
                const viewMoreBtn = document.createElement('span');
                viewMoreBtn.className = 'view-more-btn';
                viewMoreBtn.textContent = 'View More';

                viewMoreBtn.onclick = (e) => {
                    e.stopPropagation();
                    e.preventDefault();
                    const isExpanded = snippet.classList.toggle('expanded');
                    viewMoreBtn.textContent = isExpanded ? 'Show Less' : 'View More';

                    // Direct style override to ensure it works
                    if (isExpanded) {
                        snippet.style.display = 'block';
                        snippet.style.webkitLineClamp = 'unset';
                        snippet.style.maxHeight = 'none';
                    } else {
                        snippet.style.display = '';
                        snippet.style.webkitLineClamp = '';
                        snippet.style.maxHeight = '';
                    }
                };

                container.appendChild(viewMoreBtn);

                // Check overflow after rendering
                setTimeout(() => {
                    // Check if scrollHeight is strictly greater than clientHeight
                    // We add a small buffer (2px) to account for sub-pixel rendering differences
                    if (snippet.scrollHeight > snippet.clientHeight + 2) {
                        viewMoreBtn.classList.add('visible');
                        viewMoreBtn.style.display = 'inline-block';
                    }
                }, 100);
            }
        }
    };

    window.VGCDetails = VGCDetails;
})();
