'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { makeMiniEl } = require('./helpers/mini_dom_harness.cjs');

const TLO_CHAT = path.resolve(__dirname, '../js/modules/gemini/search_monitor/tloChat.js');

function makeSseStream(chunks) {
    let idx = 0;
    const enc = new TextEncoder();
    return {
        getReader() {
            return {
                async read() {
                    if (idx >= chunks.length) return { done: true, value: undefined };
                    const val = enc.encode(chunks[idx++]);
                    return { done: false, value: val };
                },
            };
        },
    };
}

function loadTloChat(fetchImpl) {
    const refreshed = [];
    const ctx = {
        console: { debug() {}, warn() {}, log() {}, error() {} },
        WeakSet, Set, Map, Array, Object, String, Number, Date, JSON, Error, Promise,
        AbortController, TextEncoder, TextDecoder, Uint8Array, Uint32Array,
        crypto: crypto.webcrypto,
        location: { protocol: 'http:', origin: 'http://127.0.0.1:8765' },
        setTimeout: (fn) => { fn(); return 1; },
        clearTimeout() {},
        document: { createElement: (tag) => makeMiniEl(tag) },
        fetch: fetchImpl,
        EveOSSearchMonitorAiHome: { refreshLocalMoe: () => refreshed.push('moe') },
    };
    ctx.window = ctx;
    vm.createContext(ctx);
    vm.runInContext(fs.readFileSync(TLO_CHAT, 'utf8'), ctx, { filename: TLO_CHAT });
    return { ctx, refreshed };
}

test('EveOSTloChat handles status, SSE streaming, workspace sends, history digest hydration, cancel, and clear', async () => {
    const calls = [];
    let statusOnline = true;
    const { ctx, refreshed } = loadTloChat(async (url, init = {}) => {
        calls.push({ url, method: init.method || 'GET', body: init.body ? JSON.parse(init.body) : null });
        if (url.includes('/tlo/status')) {
            if (!statusOnline) throw new Error('offline');
            return {
                ok: true, status: 200,
                json: async () => ({
                    ok: true, state: 'ready', canChat: true, message: 'TLO ready',
                    agent: { displayName: 'TLO', role: 'Local Agent', provider: 'local-moe', activeModelId: 'qwen', scopeId: 'default' },
                }),
            };
        }
        if (url.includes('/tlo/chat/stream')) {
            return {
                ok: true, status: 200,
                headers: {
                    get: (k) => (k === 'X-EveOS-Capability-Context'
                        ? JSON.stringify({ schema: 'eveos.agent-capability-context.v1', tools: ['fs'] })
                        : null),
                },
                body: makeSseStream([
                    'data: {"choices":[{"delta":{"content":"Hello "}}]}\n\n',
                    'data: {"choices":[{"delta":{"content":"Drift!"}}]}\n\n',
                    'data: [DONE]\n',
                ]),
            };
        }
        if (url.includes('/tlo/chat/cancel')) {
            return { ok: true, status: 200, json: async () => ({ ok: true }) };
        }
        return { ok: false, status: 404, json: async () => ({ ok: false, error: 'not found' }) };
    });

    const api = ctx.EveOSTloChat;
    const container = makeMiniEl('div');
    const localMoePanel = makeMiniEl('details');
    localMoePanel.setAttribute('data-ai-provider', 'local-moe');
    container.innerHTML = api.markup();
    container.appendChild(localMoePanel);
    api.bind(container);

    // Activate refreshes status and enables composer
    await api.refreshStatus();
    assert.equal(container.querySelector('[data-tlo-state]').textContent, 'Ready');
    assert.equal(container.querySelector('[data-tlo-send]').disabled, false);

    // Submit form -> streams SSE response into transcript & records history
    const input = container.querySelector('[data-tlo-input]');
    input.value = 'Hi TLO';
    container.querySelector('[data-tlo-form]').dispatch('submit');
    await new Promise((r) => setTimeout(r, 20));
    assert.equal(api.workspaceSnapshot().historyMessages, 2);
    assert.match(container.querySelector('[data-tlo-transcript]').querySelectorAll('article')[1].querySelector('p').textContent, /Hello Drift!/);

    // External workspace send streams partials without mutating local form conversation
    const partials = [];
    const reply = await api.sendWorkspaceMessage('Ping from Nexus', {
        requestId: 'req-ext-1',
        onPartial: (t) => partials.push(t),
    });
    assert.equal(reply, 'Hello Drift!');
    assert.deepEqual(partials, ['Hello ', 'Hello Drift!']);

    // Export + hydrate workspace history with SHA-256 digest validation
    const exported = await api.exportWorkspaceHistory({ scopeId: 'default', generation: 1 });
    assert.equal(exported.history.length, 2);
    await assert.rejects(
        () => api.hydrateWorkspaceHistory({
            scopeId: 'default', generation: 2, history: exported.history,
            digest: 'bad-digest', expectedCurrentDigest: exported.digest, expectedCurrentGeneration: 1,
        }),
        /digest mismatch/i,
    );
    const hydrated = await api.hydrateWorkspaceHistory({
        scopeId: 'default', generation: 1, history: exported.history,
        digest: exported.digest, expectedCurrentDigest: exported.digest, expectedCurrentGeneration: 1,
    });
    assert.equal(hydrated.messages, 2);

    // SSE error handling in consumeSseResponse
    await assert.rejects(
        () => api.consumeSseResponse({ body: makeSseStream(['data: {"error":{"message":"OOM","state":"oom"}}\n']) }, {}),
        /OOM/,
    );
    await assert.rejects(
        () => api.consumeSseResponse({ body: makeSseStream(['data: {"choices":[{"delta":{"content":"cut"}}]}\n']) }, {}),
        /ended before completion/,
    );

    // Local MoE action button + clear conversation + offline fallback status
    container.querySelector('[data-tlo-action="local-moe"]').click();
    assert.equal(localMoePanel.open, true);
    assert.deepEqual(refreshed, ['moe']);

    container.querySelector('[data-tlo-action="clear"]').click();
    assert.equal(api.workspaceSnapshot().historyMessages, 0);

    statusOnline = false;
    ctx.EveOSControlPlane = { getState: () => ({ webRunning: true }) };
    const off = await api.refreshStatus();
    assert.equal(off, null);
    assert.equal(container.querySelector('[data-tlo-state]').textContent, 'API unreachable');
});
