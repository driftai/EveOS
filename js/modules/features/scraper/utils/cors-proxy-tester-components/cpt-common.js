/**
 * CORS Proxy Tester Common Utilities
 * Shared helper functions for CORS Proxy Tester components.
 */
const CPTCommon = {
    /**
     * Helper to construct proxy URL
     * @param {string} targetUrl - The target URL to access
     * @param {string} proxyBase - The proxy base URL
     * @returns {string} Constructed proxy URL
     */
    constructProxyUrl: function (targetUrl, proxyBase) {
        return window.CPMUtils.constructProxyUrl(targetUrl, proxyBase);
    }
};

window.CPTCommon = CPTCommon;
