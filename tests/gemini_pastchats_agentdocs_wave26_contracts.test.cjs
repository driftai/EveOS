'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { makeMiniEl } = require('./helpers/mini_dom_harness.cjs');

const ROOT = path.resolve(__dirname, '..');

function runRel(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

test('Gemini pastChatActionHandler.js: confirmClearAll, deleteChat, loadChat, controls & fallback confirm', async () => {
    const wsSent = [];
    const logs = [];
    const renders = [];
    let clearPrev = 0;
    let editPrev = 0;
    let sendHist = 0;
    const prevContainer = makeMiniEl('div', 'previousConversationContent');
    const prevLog = makeMiniEl('div', 'previousConversationLog');

    const ctx = vm.createContext({
        console: { log() {}, warn() {}, error() {} },
        Object, Array, String, Number, Boolean, JSON, Promise,
        WebSocket: { OPEN: 1 },
        webSocket: { readyState: 1, send: (raw) => wsSent.push(JSON.parse(raw)) },
        pastChats: [
            { id: 'c1', content: 'chat-one' },
            { id: 'c2', content: 'chat-two' },
        ],
        showConfirmWithTitle: async () => true,
        clearPreviousChat: () => { clearPrev += 1; },
        editPreviousChat: () => { editPrev += 1; },
        ConversationMemoryAgentic: { sendChatHistory: () => { sendHist += 1; } },
        MessagingLog: { displayMessage: (m) => logs.push(m) },
        PastChatsUI: { Renderer: { updateDisplay: (arr) => renders.push(arr.length) } },
        DOMParser: class {
            parseFromString() {
                const u = makeMiniEl('div'); u.className = 'user-message'; u.textContent = 'Hi';
                const g = makeMiniEl('div'); g.className = 'gemini-message'; g.textContent = 'Hello';
                return { body: { children: [u, g] } };
            }
        },
        document: {
            getElementById: (id) => ({ previousConversationContent: prevContainer, previousConversationLog: prevLog }[id] || null),
            createElement: (tag) => makeMiniEl(tag),
        },
    });
    ctx.window = ctx;
    runRel(ctx, 'js/modules/gemini/comm/past_chats/past_chats_ui/past_chats_core/pastChatActionHandler.js');

    const actions = ctx.PastChatsUI.Actions;
    // 1. loadChat renders user/gemini messages + Clear/Edit/Send-as-Context buttons
    actions.loadChat(0);
    await new Promise((r) => setImmediate(r));
    assert.equal(prevLog.style.display, 'block');
    assert.ok(prevContainer.children.some((c) => c.textContent === '[User]: Hi'));
    assert.ok(prevContainer.children.some((c) => c.textContent === '[Gemini]: Hello'));
    const controlsDiv = prevContainer.children.find((c) => c.className === 'previous-chat-controls');
    assert.equal(controlsDiv.children.length, 3);
    controlsDiv.children.forEach((btn) => btn.onclick());
    assert.equal(clearPrev, 1);
    assert.equal(editPrev, 1);
    assert.equal(sendHist, 1);

    // 2. deleteChat via showConfirm fallback (when showConfirmWithTitle absent)
    ctx.showConfirmWithTitle = null;
    ctx.showConfirm = async () => true;
    await actions.deleteChat(0);
    assert.equal(ctx.pastChats.length, 1);
    assert.equal(renders.at(-1), 1);

    // 3. Missing both confirm helpers declines safely
    ctx.showConfirm = null;
    await actions.deleteChat(0);
    assert.equal(ctx.pastChats.length, 1);
    assert.ok(logs.some((m) => /Confirmation UI is still loading/.test(m)));

    // 4. confirmClearAll clears pastChats & emits clear_history over WS
    ctx.showConfirmWithTitle = async () => true;
    await actions.confirmClearAll();
    assert.equal(ctx.pastChats.length, 0);
    assert.deepEqual({ ...wsSent[0] }, { command: 'clear_history' });
});

test('Gemini agentNexus.docs.js: catalog refresh, search filter, open/save private override, TLO fallback & secure open', async () => {
    const opened = [];
    let managementReloads = 0;
    let tloOnline = true;
    let firstBase404 = true;

    const root = makeMiniEl('div');
    const liveState = makeMiniEl('div');
    const searchInput = makeMiniEl('input');
    const docList = makeMiniEl('nav');
    docList.replaceChildren = function () { this.children = []; };
    docList.append = function (...n) { n.forEach((x) => this.appendChild(x)); };
    const docTitle = makeMiniEl('strong');
    const docOrigin = makeMiniEl('small');
    const docText = makeMiniEl('textarea');
    const saveBtn = makeMiniEl('button');
    const feedbackEl = makeMiniEl('span');

    const selectorMap = {
        '[data-agent-live-state]': liveState,
        '[data-agent-doc-search]': searchInput,
        '[data-agent-doc-list]': docList,
        '[data-agent-doc-title]': docTitle,
        '[data-agent-doc-origin]': docOrigin,
        '[data-agent-doc-text]': docText,
        '[data-agent-doc-action="save"]': saveBtn,
        '[data-agent-doc-feedback]': feedbackEl,
    };
    root.querySelector = (sel) => selectorMap[sel] || null;

    const savedPosts = [];
    const ctx = vm.createContext({
        console: { log() {}, warn() {}, error() {} },
        Object, Array, Set, Map, WeakSet, String, Number, Boolean, JSON, URL, Error, Promise, encodeURIComponent,
        AbortController: class { constructor() { this.signal = {}; } abort() {} },
        setTimeout: () => 1,
        clearTimeout: () => {},
        location: { protocol: 'http:', origin: 'http://127.0.0.1:8765' },
        open: (u) => opened.push(u),
        EveOSPortRegistry: { url: () => 'http://127.0.0.1:8765' },
        GeminiServerNetwork: { localCandidateBases: () => ['http://localhost:8765'] },
        EveOSAgentNexus: { loadManagement: () => { managementReloads += 1; } },
        document: { createElement: (tag) => makeMiniEl(tag) },
        fetch: async (url, opts = {}) => {
            const u = String(url);
            if (firstBase404 && u.startsWith('http://127.0.0.1:8765/api/eve-state/modular/agent-management/documents') && !u.includes('/file')) {
                firstBase404 = false;
                return { ok: false, status: 404, json: async () => ({ ok: false }) };
            }
            if (u.includes('/tlo/status')) {
                if (!tloOnline) throw new Error('network down');
                return { ok: true, status: 200, json: async () => ({ ok: true, canChat: true, agent: { activeModelId: 'gemini-pro', nexusGuideRevision: 'r42' } }) };
            }
            if (u.includes('/documents/file') && opts.method === 'POST') {
                const body = JSON.parse(opts.body);
                savedPosts.push(body);
                return { ok: true, status: 200, json: async () => ({ ok: true, document: { path: body.path, text: body.text, source: 'private-override', revision: 'rev-2' } }) };
            }
            if (u.includes('/documents/file')) {
                return { ok: true, status: 200, json: async () => ({ ok: true, document: { path: 'config/agents/tlo/AGENT.md', text: '# Agent', source: 'tracked', revision: 'rev-1' } }) };
            }
            return {
                ok: true,
                status: 200,
                json: async () => ({
                    ok: true,
                    documents: [
                        { path: 'config/agents/tlo/AGENT.md', group: 'TLO', hasOverride: false },
                        { path: 'docs/GUIDE.md', group: 'Docs', hasOverride: true },
                    ],
                }),
            };
        },
    });
    ctx.window = ctx;
    runRel(ctx, 'js/modules/gemini/search_monitor/agentNexus.docs.js');

    const docsApi = ctx.EveOSAgentDocuments;
    assert.match(docsApi.markup(), /data-agent-docs/);
    assert.equal(docsApi.secureBanner(), '');

    docsApi.bind(root);
    docsApi.activate();
    await new Promise((r) => setImmediate(r));
    assert.equal(liveState.dataset.state, 'ready');
    assert.match(liveState.textContent, /gemini-pro/);
    assert.ok(docList.children.length >= 4); // 2 groups + 2 buttons

    // Filter tree via search input -> empty message on miss -> restore on clear
    searchInput.value = 'nomatch-xyz';
    root.dispatchEvent({ type: 'input', target: { matches: (s) => s === '[data-agent-doc-search]' } });
    assert.match(docList.children[0].textContent, /No matching Markdown/);
    searchInput.value = '';
    root.dispatchEvent({ type: 'input', target: { matches: (s) => s === '[data-agent-doc-search]' } });

    // Click document button -> opens file -> edit -> save triggers EveOSAgentNexus.loadManagement
    root.dispatchEvent({ type: 'click', target: { closest: (s) => (s === '[data-agent-doc-path]' ? { dataset: { agentDocPath: 'config/agents/tlo/AGENT.md' } } : null) } });
    await new Promise((r) => setImmediate(r));
    assert.equal(docTitle.textContent, 'config/agents/tlo/AGENT.md');
    assert.equal(docText.disabled, false);

    docText.value = '# Agent Updated';
    root.dispatchEvent({ type: 'click', target: { closest: (s) => (s === '[data-agent-doc-action]' ? { dataset: { agentDocAction: 'save' } } : null) } });
    await new Promise((r) => setImmediate(r));
    assert.equal(savedPosts[0].expectedRevision, 'rev-1');
    assert.equal(managementReloads, 1);
    assert.match(docOrigin.textContent, /revision rev-2/);

    // Secure open action + offline TLO refresh
    root.dispatchEvent({ type: 'click', target: { closest: (s) => (s === '[data-agent-doc-action]' ? { dataset: { agentDocAction: 'secure' } } : null) } });
    assert.equal(opened[0], 'http://127.0.0.1:8765/EveOS.html');
    tloOnline = false;
    root.dispatchEvent({ type: 'click', target: { closest: (s) => (s === '[data-agent-doc-action]' ? { dataset: { agentDocAction: 'refresh' } } : null) } });
    await new Promise((r) => setImmediate(r));
    assert.equal(liveState.dataset.state, 'offline');
});
