'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

const REPO_ROOT = path.resolve(__dirname, '..', '..', '..');

// Preserve the API core fixture's four-module load order. Callers choose
// whether to load the port registry and keep their own VM/fetch behavior.
const API_CORE_SCRIPT_PATHS = Object.freeze([
    'js/modules/features/api-search/api-core.shared.js',
    'js/modules/features/api-search/api-core.fetch.js',
    'js/modules/features/api-search/api-core.wikimedia.js',
    'js/modules/features/api-search/api-core.js'
]);

function makeResponse(ok, payload, status = 200, headers = {}) {
    return {
        ok,
        status,
        headers: {
            get(name) {
                const entry = Object.entries(headers).find(([key]) => key.toLowerCase() === String(name || '').toLowerCase());
                return entry ? entry[1] : null;
            }
        },
        async json() { return payload; },
        async text() {
            return typeof payload === 'string' ? payload : JSON.stringify(payload);
        }
    };
}

function createApiCoreContext(fetchStub) {
    const context = {
        window: { EveOS: { API: {} } },
        console,
        fetch: fetchStub,
        URL,
        URLSearchParams,
        AbortController,
        setTimeout,
        clearTimeout
    };
    context.window.window = context.window;
    context.globalThis = context;
    const vmContext = vm.createContext(context);
    for (const relPath of API_CORE_SCRIPT_PATHS) {
        vm.runInContext(fs.readFileSync(path.join(REPO_ROOT, relPath), 'utf8'), vmContext, { filename: relPath });
    }
    return context;
}

function createComicKContext({ searchItem, pagePayload, DOMParser, coreExtra = {} }) {
    const fetchCalls = [];
    const context = {
        window: {
            EveOS: {
                API: {
                    DisplayInternals: {
                        cleanText: (text, limit) => String(text || '').slice(0, limit),
                        uniqStrings(values) {
                            const seen = new Set();
                            const result = [];
                            (Array.isArray(values) ? values : []).forEach((value) => {
                                const next = String(value || '').trim();
                                if (!next) return;
                                const key = next.toLowerCase();
                                if (seen.has(key)) return;
                                seen.add(key);
                                result.push(next);
                            });
                            return result;
                        },
                        limitList(values, max) {
                            return this.uniqStrings(values).slice(0, max);
                        }
                    },
                    Core: {
                        ...coreExtra,
                        async fetchWithFallback(url) {
                            fetchCalls.push({ type: 'search', url });
                            return [searchItem];
                        },
                        async fetchTextWithFallback(url) {
                            fetchCalls.push({ type: 'page', url });
                            return pagePayload;
                        }
                    }
                }
            }
        },
        console,
        DOMParser
    };
    context.window.window = context.window;
    const vmContext = vm.createContext(context);
    for (const relPath of ['js/modules/features/api-search/comick.js', 'js/modules/features/api-search/display-comick.js']) {
        vm.runInContext(fs.readFileSync(path.join(REPO_ROOT, relPath), 'utf8'), vmContext, { filename: relPath });
    }
    return { context, fetchCalls };
}

module.exports = { API_CORE_SCRIPT_PATHS, makeResponse, createApiCoreContext, createComicKContext };
