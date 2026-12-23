'use strict';

// Preserve the API core fixture's four-module load order. Callers choose
// whether to load the port registry and keep their own VM/fetch behavior.
const API_CORE_SCRIPT_PATHS = Object.freeze([
    'js/modules/features/api-search/api-core.shared.js',
    'js/modules/features/api-search/api-core.fetch.js',
    'js/modules/features/api-search/api-core.wikimedia.js',
    'js/modules/features/api-search/api-core.js'
]);

function makeResponse(ok, payload, status = 200) {
    return {
        ok,
        status,
        async json() { return payload; },
        async text() {
            return typeof payload === 'string' ? payload : JSON.stringify(payload);
        }
    };
}

module.exports = { API_CORE_SCRIPT_PATHS, makeResponse };
