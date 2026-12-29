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

test('Nexus-Browser public/app-targets-ui.js: targets, helper hints, timing, phases, passive turns & rebind', () => {
    const makeSelect = (id) => {
        const el = makeMiniEl('select', id);
        el.replaceChildren = () => { el.children = []; el.value = ''; };
        el.add = (opt) => {
            el.children.push(opt);
            if (!el.value && opt.value) el.value = opt.value;
        };
        return el;
    };
    const controls = makeMiniEl('div', 'appTargetControls');
    const targetClass = makeSelect('targetClassSelect');
    const typeSel = makeSelect('appTypeSelect');
    const targetSel = makeSelect('appTargetSelect');
    const refreshBtn = makeMiniEl('button', 'refreshAppTargets');
    const connectBtn = makeMiniEl('button', 'connectAppTarget');
    const statusEl = makeMiniEl('div', 'appTargetStatus');
    const timingEl = makeMiniEl('div', 'appTargetTiming');
    const elMap = {
        '#appTargetControls': controls,
        '#targetClassSelect': targetClass,
        '#appTypeSelect': typeSel,
        '#appTargetSelect': targetSel,
        '#refreshAppTargets': refreshBtn,
        '#connectAppTarget': connectBtn,
        '#appTargetStatus': statusEl,
        '#appTargetTiming': timingEl,
    };

    const ctx = vm.createContext({
        Object, Array, Set, Map, String, Number, Boolean, Math, JSON,
        Option: class Option { constructor(text, value) { this.tagName = 'OPTION'; this.text = text; this.value = value; } },
        document: { querySelector: (sel) => elMap[sel] || null },
    });
    ctx.globalThis = ctx;
    runRel(ctx, 'tools/Nexus-Browser/public/app-targets-ui.js');

    const state = { selectedTargetClassId: 'browser', uiConnectionPhase: 'connected' };
    const sent = [];
    const messages = [];
    const logs = [];
    let baseStatusRenders = 0;

    const ui = ctx.BrowserAiBridgeAppTargetsUi.create({
        state,
        send: (m) => sent.push(m),
        addMessage: (...args) => messages.push(args),
        log: (m) => logs.push(m),
        renderBaseStatus: () => { baseStatusRenders += 1; },
    });

    // Hidden when not app-origin
    ui.render();
    assert.equal(controls.hidden, true);

    // Switch to app-origin + missing helper diagnostics hint
    state.selectedTargetClassId = 'app-origin';
    assert.equal(ui.handleMessage({
        type: 'app_targets_update',
        types: [{ id: 'desktop-app', name: 'Desktop App' }, { id: 'uwp', name: 'UWP' }],
        targets: [],
        diagnostics: { win: { helper: { code: 'APP_BRIDGE_HELPER_MISSING' } } },
    }), true);
    assert.equal(controls.hidden, false);
    assert.match(statusEl.textContent, /winget install Microsoft\.winappcli/);
    assert.equal(connectBtn.disabled, true);

    // Passive turn before selection is acked & suppressed
    assert.equal(ui.handleMessage({ type: 'native_app_turn', targetId: 't1', fingerprint: 'fp0', text: 'old', providerName: 'ChatGPT' }), true);
    assert.equal(sent[sent.length - 1].type, 'ack_native_app_turn');
    assert.equal(messages.length, 0);

    // Connect button click with no target emits system prompt
    connectBtn.dispatchEvent({ type: 'click' });
    assert.match(messages[0][1], /Choose a running app target/);

    // Receive detected target, click refresh, click connect
    const targetObj = {
        id: 't1', targetTypeId: 'desktop-app', providerName: 'ChatGPT App', pid: 4242,
        concreteTargetIdentity: { conversationTitle: 'Design Review' },
    };
    ui.handleMessage({ type: 'app_targets_update', targets: [targetObj], diagnostics: { win: { lastError: 'old err' } } });
    assert.equal(targetSel.options.length, 1);
    assert.match(targetSel.options[0].text, /Design Review.*PID 4242/);
    refreshBtn.dispatchEvent({ type: 'click' });
    assert.deepEqual({ ...sent[sent.length - 1] }, { type: 'request_app_targets', force: true });
    targetSel.value = 't1';
    connectBtn.dispatchEvent({ type: 'click' });
    assert.deepEqual({ ...sent[sent.length - 1] }, { type: 'select_app_target', targetId: 't1' });

    // Select target + lifecycle phase updates + timing display
    ui.handleMessage({ type: 'app_target_selected', target: targetObj, status: { phase: 'idle' } });
    assert.equal(ui.target().id, 't1');
    assert.equal(ui.bindingIdentity().conversationTitle, 'Design Review');
    ui.handleMessage({ targetClassId: 'app-origin', targetId: 't1', type: 'prompt_accepted', detail: { uiToServerMs: 12, dispatchToAppMs: 1250, nexusRoundTripMs: 12500 } });
    assert.match(statusEl.textContent, /waiting/);
    assert.equal(timingEl.hidden, false);
    assert.match(timingEl.textContent, /12 ms.*1\.25 s.*12\.5 s/);
    ui.handleMessage({ targetClassId: 'app-origin', targetId: 't1', type: 'response_partial' });
    assert.match(statusEl.textContent, /streaming/);
    ui.handleMessage({ targetClassId: 'app-origin', targetId: 't1', type: 'response_final', detail: { uiToServerMs: 5, nexusRoundTripMs: 900 } });
    assert.equal(ui.status().phase, 'idle');

    // Status, binding update, passive turn delivery when bound
    ui.handleMessage({ type: 'app_target_status', targetId: 't1', status: { phase: 'busy' }, bindingIdentity: { conversationTitle: 'Updated' } });
    assert.equal(ui.bindingIdentity().conversationTitle, 'Updated');
    ui.handleMessage({ type: 'app_target_binding_update', targetId: 't1', bindingIdentity: { conversationTitle: 'Final' } });
    assert.equal(ui.bindingIdentity().conversationTitle, 'Final');
    ui.handleMessage({ type: 'native_app_turn', targetId: 't1', fingerprint: 'fp1', text: 'Hello reply', providerName: 'ChatGPT App' });
    assert.equal(messages[messages.length - 1][0], 'assistant');
    assert.equal(messages[messages.length - 1][1], 'Hello reply');

    // Auto-restore on targets_update when target persists, then clear when vanished
    ui.handleMessage({ type: 'app_targets_update', target: null, refreshing: false, targets: [targetObj] });
    assert.equal(sent[sent.length - 1].type, 'select_app_target');
    ui.handleMessage({ type: 'app_target_rebind_required', targetId: 't1', message: 'Chat switched' });
    assert.equal(ui.target(), null);
    assert.ok(baseStatusRenders > 0);
    assert.equal(ui.handleMessage({ type: 'unknown_msg' }), false);

    // restoreSelection + type change handler
    ui.restoreSelection(targetObj);
    assert.equal(ui.target().id, 't1');
    typeSel.value = 'uwp';
    typeSel.dispatchEvent({ type: 'change' });
    assert.equal(ui.targets().length, 1);
});

test('Nexus-Browser extension/content/activity.js: markers, thought text, sources, session lifecycle & messaging', async () => {
    const sentMsgs = [];
    let onMessageCb = null;
    let observerCb = null;
    let tid = 0;

    function makeDomNode(tag, opts = {}) {
        const el = makeMiniEl(tag, opts.id || '');
        el.nodeType = 1;
        el.nodeValue = null;
        el._order = opts.order ?? 0;
        if (opts.className) el.className = opts.className;
        if (opts.text) el.textContent = opts.text;
        if (opts.href) { el.href = opts.href; el.setAttribute('href', opts.href); }
        el.getBoundingClientRect = () => (opts.hidden ? { width: 0, height: 0 } : { width: 100, height: 20 });
        Object.defineProperty(el, 'childNodes', { get() { return this.children; }, configurable: true });
        el.contains = function (other) {
            if (other === this) return true;
            for (const c of this.children) {
                if (c === other || (typeof c.contains === 'function' && c.contains(other))) return true;
            }
            return false;
        };
        el.compareDocumentPosition = function (other) {
            if (this._order < other._order) return 4; // FOLLOWING
            if (this._order > other._order) return 2; // PRECEDING
            return 0;
        };
        el.remove = function () {
            if (this.parentElement) {
                this.parentElement.children = this.parentElement.children.filter((c) => c !== this);
            }
        };
        el.cloneNode = function () {
            const copy = makeDomNode(this.tagName.toLowerCase(), { className: this.className, order: this._order });
            copy.children = this.children.map((c) => (c.nodeType === 3 ? { nodeType: 3, nodeValue: c.nodeValue } : c.cloneNode(true)));
            copy.children.forEach((c) => { if (c.nodeType === 1) c.parentElement = copy; });
            return copy;
        };
        return el;
    }

    const body = makeDomNode('body', { order: 0 });
    const turn = makeDomNode('div', { className: 'chat-turn', order: 1 });
    turn.setAttribute('data-message-id', 'm1');
    const thoughtMark = makeDomNode('div', { text: 'Thought for 4.5 seconds', order: 2 });
    const thoughtBody = makeDomNode('div', { className: 'ds-think-content', order: 3 });
    const p1 = makeDomNode('p', { order: 4 });
    p1.children.push({ nodeType: 3, nodeValue: 'First line' });
    const li = makeDomNode('li', { order: 5 });
    li.children.push({ nodeType: 3, nodeValue: 'Bullet item' });
    const btnNoise = makeDomNode('button', { order: 6 });
    btnNoise.children.push({ nodeType: 3, nodeValue: 'Copy' });
    thoughtBody.appendChild(p1);
    thoughtBody.appendChild(li);
    thoughtBody.appendChild(btnNoise);

    const searchMark = makeDomNode('span', { text: 'Found 3 web pages', order: 7 });
    const readMark = makeDomNode('span', { text: 'Read 2 pages', order: 8 });
    const a1 = makeDomNode('a', { text: 'Docs One', href: 'https://www.example.com/docs', order: 9 });
    const a2 = makeDomNode('a', { text: 'Docs Two', href: 'https://guide.test/ref', order: 10 });
    [thoughtMark, thoughtBody, searchMark, readMark, a1, a2].forEach((n) => turn.appendChild(n));
    body.appendChild(turn);

    const ctx = vm.createContext({
        Object, Array, Set, Map, String, Number, Boolean, Math, JSON, RegExp, URL, Error, Promise,
        Node: { ELEMENT_NODE: 1, TEXT_NODE: 3, DOCUMENT_POSITION_FOLLOWING: 4, DOCUMENT_POSITION_PRECEDING: 2 },
        location: { href: 'https://chat.local/c/1' },
        getComputedStyle: () => ({ display: 'block', visibility: 'visible' }),
        MutationObserver: class { constructor(cb) { observerCb = cb; } observe() {} disconnect() {} },
        setInterval: () => ++tid,
        clearInterval: () => {},
        setTimeout: () => ++tid,
        clearTimeout: () => {},
        document: {
            body,
            querySelectorAll: (sel) => body.querySelectorAll(sel),
        },
        chrome: {
            runtime: {
                sendMessage: (m) => sentMsgs.push(m),
                onMessage: { addListener: (cb) => { onMessageCb = cb; } },
            },
        },
        BrowserAiBridgeActivitySearch: {
            createSearchBridge: (deps) => ({
                getSearchResults: async (reqId, idx) => ({ ok: true, reqId, idx, handles: deps.searchHandles.get(reqId)?.length || 0 }),
            }),
        },
        module: { exports: {} },
    });
    ctx.globalThis = ctx;
    runRel(ctx, 'tools/Nexus-Browser/extension/content/activity.js');

    const mod = ctx.module.exports;
    assert.equal(mod.classifyMarker('Thought for 12 seconds').type, 'thought-marker');
    assert.equal(mod.classifyMarker('Found 1 web page').count, 1);
    assert.equal(mod.classifyMarker('Read 5 pages').count, 5);
    assert.equal(mod.classifyMarker('Random text'), null);

    // blockText strips button noise and formats paragraphs + bullet items
    const text = mod.blockText(thoughtBody);
    assert.match(text, /First line/);
    assert.match(text, /• Bullet item/);
    assert.equal(text.includes('Copy'), false);

    // activitySnapshot extracts thought + search + read with sources
    const snap = mod.activitySnapshot(new Set(), new Set());
    assert.deepEqual([...snap.events.map((e) => e.type)], ['thought', 'search', 'read']);
    assert.equal(snap.events[2].sources.length, 2);
    assert.equal(snap.events[2].sources[0].domain, 'example.com');

    // Chrome message bridge: ping, startSession + mutation sample, get_search_results, stopSession
    let pingReply = null;
    onMessageCb({ type: 'activity_bridge_ping' }, null, (r) => { pingReply = r; });
    assert.equal(pingReply.ok, true);

    // Start session on empty turn, then add new search marker and sample
    const extraSearch = makeDomNode('div', { text: 'Found 7 web pages', order: 20 });
    onMessageCb({ type: 'send_prompt', requestId: 'req-1' }, null, () => {});
    turn.appendChild(extraSearch);
    observerCb();
    assert.ok(sentMsgs.some((m) => m.type === 'activity_update' && m.requestId === 'req-1' && !m.final));

    const searchRes = await new Promise((resolve) => {
        onMessageCb({ type: 'get_search_results', requestId: 'req-1', searchIndex: 0 }, null, resolve);
    });
    assert.equal(searchRes.ok, true);
    assert.equal(searchRes.handles, 1);

    onMessageCb({ type: 'activity_stop', requestId: 'req-1' }, null, () => {});
    assert.ok(sentMsgs.some((m) => m.type === 'activity_update' && m.final === true));
});
