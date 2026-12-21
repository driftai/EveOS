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

            window.DOMUtils.addResultSnippetToggle(container, snippet, snippetText);
        }
    };

    window.VGCDetails = VGCDetails;
})();
