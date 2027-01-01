/**
 * Discovery UI Utils
 * Utility functions for search interface rendering
 */
const DUIUtils = {};

/**
 * Highlights search terms in text
 * @param {string} text - The text to highlight
 * @param {string} searchTerm - The search term
 * @returns {string} - Highlighted HTML
 */
DUIUtils.highlightSearchTerms = function (text, searchTerm) {
    const source = String(text ?? '');
    const query = String(searchTerm ?? '').trim();

    // Escape HTML
    const escapeHtml = (unsafe) => {
        return unsafe
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#039;");
    };

    if (!query) return escapeHtml(source);

    // Match the raw text once so a term never matches markup or part of an HTML entity.
    const terms = new Set([query, ...query.split(/\s+/).filter(word => word.length >= 3)]);
    const escaped = [...terms].map(term => term.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
    return source.split(new RegExp('(' + escaped.join('|') + ')', 'gi'))
        .map((part, i) => i % 2 ? '<b>' + escapeHtml(part) + '</b>' : escapeHtml(part))
        .join('');
};

// Ensure global availability
window.DUIUtils = DUIUtils;
console.log('[DUIUtils] Loaded');
