'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { makeMiniEl } = require('./helpers/mini_dom_harness.cjs');

const AGENT_NEXUS = path.resolve(__dirname, '../js/modules/gemini/search_monitor/agentNexus.js');

function runAgentNexus(fetchHandler) {
    const revoked = [];
    const createdLinks = [];
    const activated = [];

    class FakeFormData {
        constructor(form) {
            this.map = new Map();
            for (const el of form.querySelectorAll('input,textarea,select')) {
                const name = el.getAttribute('name') || el.name;
                if (name) this.map.set(name, el.value ?? '');
            }
        }
        get(k) { return this.map.has(k) ? this.map.get(k) : null; }
    }

    const ctx = {
        console: { log() {}, warn() {}, error() {} },
        WeakSet, Set, Map, Array, Object, String, Number, Date, JSON, Error, Promise,
        AbortController, Blob, FormData: FakeFormData,
        URL: { createObjectURL: () => 'blob://export', revokeObjectURL: (u) => revoked.push(u) },
        location: { protocol: 'http:', origin: 'http://127.0.0.1:8765' },
        setTimeout: (fn) => { fn(); return 1; },
        clearTimeout() {},
        document: {
            createElement: (tag) => {
                const node = makeMiniEl(tag);
                if (tag === 'a') createdLinks.push(node);
                return node;
            },
        },
        fetch: fetchHandler,
        EveOSTloChat: { markup: () => '<div class="tlo-stub"></div>', bind() {}, activate: () => activated.push('tlo') },
        EveOSNexusBrowser: { markup: () => '<div class="nb-stub"></div>', bind() {}, activate: () => activated.push('nb') },
        EveOSAgentDocuments: { secureBanner: () => '<div class="sec"></div>', markup: () => '<div class="docs"></div>', bind() {}, activate: () => activated.push('docs') },
    };
    ctx.window = ctx;
    vm.createContext(ctx);
    vm.runInContext(fs.readFileSync(AGENT_NEXUS, 'utf8'), ctx, { filename: AGENT_NEXUS });
    return { ctx, revoked, createdLinks, activated };
}

test('EveOSAgentNexus renders tabs, loads/edits/saves profiles and TLO definition, and runs portable export/preview/apply', async () => {
    const requests = [];
    let previewCanApply = true;
    const storeState = {
        schema: 'eveos.agent-management', schemaVersion: 1,
        agents: [{
            id: 'tlo', displayName: 'TLO', role: 'Local Agent', identity: 'id',
            workingRules: ['rule1'], allowedTools: ['tool1'], privateNotes: ['note1'],
            providerBinding: { provider: 'local-moe', modelId: 'qwen', profile: '' },
            scopes: [{ id: 'default', label: 'Default', instructions: 'scope1', context: [], allowedTools: [] }],
        }],
    };
    const { ctx, revoked, createdLinks, activated } = runAgentNexus(async (url, init = {}) => {
        const body = init.body ? JSON.parse(init.body) : null;
        requests.push({ url, method: init.method || 'GET', body });
        if (url.endsWith('/agent-management')) return { ok: true, status: 200, json: async () => ({ ok: true, persisted: true, store: JSON.parse(JSON.stringify(storeState)) }) };
        if (url.endsWith('/agent-management/definition') && (init.method || 'GET') === 'GET') {
            return { ok: true, status: 200, json: async () => ({ ok: true, definition: { text: '# TLO', path: 'AGENT.md', origin: 'seed', source: 'private-file' } }) };
        }
        if (url.endsWith('/agent-management/definition') && init.method === 'POST') {
            return { ok: true, status: 200, json: async () => ({ ok: true, definition: { text: body.text, path: 'AGENT.md', origin: 'seed', source: 'private-file' } }) };
        }
        if (url.endsWith('/agent-management/save')) {
            storeState.agents.push(body.agent);
            return { ok: true, status: 200, json: async () => ({ ok: true, agent: body.agent }) };
        }
        if (url.endsWith('/portable/export')) {
            return { ok: true, status: 200, json: async () => ({ ok: true, bundle: { version: 1, agents: storeState.agents } }) };
        }
        if (url.endsWith('/portable/preview')) {
            return {
                ok: true, status: 200,
                json: async () => ({
                    ok: true,
                    plan: {
                        canApply: previewCanApply, incomingAgents: 1, incomingRooms: 1, incomingMessages: 2,
                        addedAgents: ['a2'], addedRooms: ['r2'],
                        conflictingAgents: previewCanApply ? [] : ['tlo'], conflictingRooms: [], definitionConflict: !previewCanApply,
                    },
                }),
            };
        }
        if (url.endsWith('/portable/apply')) {
            return { ok: true, status: 200, json: async () => ({ ok: true, plan: { backupPath: 'backup.json' } }) };
        }
        return { ok: false, status: 404, json: async () => ({ ok: false }) };
    });

    const api = ctx.EveOSAgentNexus;
    const container = makeMiniEl('div');
    container.innerHTML = api.markup();
    const form = container.querySelector('[data-agent-management-form]');
    form.elements = { namedItem: (n) => form.querySelector(`[name="${n}"]`) };
    api.bind(container);

    // Switch to management tab -> loads profiles & TLO definition
    container.querySelector('[data-agent-nexus-view="management"]').click();
    await new Promise((r) => setTimeout(r, 15));
    assert.ok(activated.includes('docs'));
    assert.equal(form.hidden, false);
    assert.match(container.querySelector('[data-agent-management-status]').textContent, /1 local agent profile loaded/);

    // Save TLO definition
    form.querySelector('[name="tloDefinition"]').value = '# Updated TLO';
    container.querySelector('[data-agent-management-action="save-definition"]').click();
    await new Promise((r) => setTimeout(r, 15));
    assert.match(container.querySelector('[data-agent-management-status]').textContent, /TLO definition saved privately/);

    // Create new draft agent + submit form to save locally
    container.querySelector('[data-agent-management-action="new"]').click();
    form.querySelector('[name="displayName"]').value = 'Scout';
    form.querySelector('[name="workingRules"]').value = 'be fast\nbe clean';
    form.dispatch('submit');
    await new Promise((r) => setTimeout(r, 15));
    assert.match(container.querySelector('[data-agent-management-status]').textContent, /Scout saved/);

    // Export portable bundle
    container.querySelector('[data-agent-management-action="export"]').click();
    await new Promise((r) => setTimeout(r, 15));
    assert.equal(createdLinks.length, 1);
    assert.equal(revoked.length, 1);

    // Preview blocked on conflict, then clean preview + apply
    const fileInput = container.querySelector('[data-agent-portable-file]');
    fileInput.files = [{ size: 100, text: async () => JSON.stringify({ version: 1, agents: [] }) }];
    previewCanApply = false;
    container.querySelector('[data-agent-management-action="preview"]').click();
    await new Promise((r) => setTimeout(r, 15));
    assert.match(container.querySelector('[data-agent-portable-status]').textContent, /Import blocked/);

    previewCanApply = true;
    container.querySelector('[data-agent-management-action="preview"]').click();
    await new Promise((r) => setTimeout(r, 15));
    const applyBtn = container.querySelector('[data-agent-management-action="apply"]');
    assert.equal(applyBtn.hasAttribute('hidden'), false);
    applyBtn.click();
    await new Promise((r) => setTimeout(r, 20));
    assert.match(container.querySelector('[data-agent-portable-status]').textContent, /Import complete/);

    // Switch back to TLO & Nexus Browser tabs
    api.selectView('tlo');
    api.selectView('nexus-browser');
    assert.ok(activated.includes('tlo') && activated.includes('nb'));
});
