'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function makeNode(id = '', tag = 'div') {
    const classes = new Set();
    const listeners = Object.create(null);
    return {
        id, tagName: tag.toUpperCase(), value: '', hidden: false, disabled: false, open: true,
        textContent: '', placeholder: '', className: '', scrollTop: 0, scrollHeight: 120,
        dataset: Object.create(null), children: [],
        classList: {
            add: (...xs) => xs.forEach((c) => classes.add(c)),
            remove: (...xs) => xs.forEach((c) => classes.delete(c)),
            contains: (c) => classes.has(c),
            toggle(c, f) { const n = f === undefined ? !classes.has(c) : !!f; n ? classes.add(c) : classes.delete(c); return n; },
        },
        append(...ns) { this.children.push(...ns); },
        replaceChildren(...ns) { this.children = [...ns]; },
        querySelector(sel) {
            if (sel === '.message-body') return this.children.find((c) => c.className === 'message-body') || null;
            if (sel === '.activity-panel') return this.children.find((c) => c.className === 'activity-panel') || null;
            return null;
        },
        addEventListener(t, fn) { (listeners[t] = listeners[t] || []).push(fn); },
        emit(t, ev = {}) { for (const fn of listeners[t] || []) fn({ preventDefault() {}, ...ev }); },
        click() { this.emit('click'); },
    };
}

test('Nexus Browser public/app.js routes socket messages, target classes, prompt submission, search capture, and errors', () => {
    const els = Object.create(null);
    for (const id of [
        'bridgeBadge', 'targetClassSelect', 'onlineTargetControls', 'localTargetControls',
        'providerSelect', 'tabSelect', 'refreshTabs', 'connectTarget', 'localTypeSelect',
        'localTargetSelect', 'refreshLocalTargets', 'connectLocalTarget', 'targetStatus',
        'transcript', 'prompt', 'captureLatest', 'sendPrompt', 'diagnostics',
    ]) els[id] = makeNode(id);

    const sent = [];
    const searchRenders = [];
    const searchLoadings = [];
    const activityRenders = [];
    const busyEvents = [];
    const docListeners = Object.create(null);
    let socketOpts = null;
    let searchClosed = 0;
    let searchOpenId = '';
    let appTarget = { id: 'app-1', providerName: 'ChatGPT App', title: 'ChatGPT' };

    const g = {
        BrowserAiBridgeSearchResultsUi: {
            showLoading: (id, idx) => searchLoadings.push({ id, idx }),
            render: (msg) => searchRenders.push(msg),
            isOpenForRequest: (id) => id === searchOpenId,
            close: () => { searchClosed += 1; },
        },
        BrowserAiBridgeActivityUi: {
            render: (opts) => activityRenders.push(opts),
        },
        BrowserAiBridgeUiSocket: {
            createClient: (opts) => {
                socketOpts = opts;
                return {
                    connect() { opts.onPhase({ phase: 'connected' }); opts.onOpen(); },
                    stop() {},
                    send: (p) => { sent.push(p); return true; },
                    snapshot: () => ({ phase: 'connected' }),
                };
            },
        },
        BrowserAiBridgeHostAccessUi: {
            assistantDisplayName: ({ providerName }) => providerName || 'Assistant',
            message: (msg) => (msg.code === 'HOST_DENIED' ? 'Host access denied' : ''),
        },
        BrowserAiBridgeAppMirrorUi: {
            create: () => ({
                handleMessage: () => false,
                observeTabs() {},
                requestStatus() {},
                render() {},
            }),
        },
        BrowserAiBridgeAppTargetsUi: {
            create: () => ({
                handleMessage: () => false,
                target: () => appTarget,
                status: () => ({ busy: false }),
                requestTargets() {},
                render() {},
                bindingIdentity: () => 'bind-1',
                restoreSelection() {},
            }),
        },
        BrowserAiBridgeAppBusyRecovery: {
            create: () => ({
                complete: (id) => busyEvents.push(['complete', id]),
                observe: (m) => busyEvents.push(['observe', m]),
                fail: (id) => busyEvents.push(['fail', id]),
                requestIfBusy: () => false,
            }),
        },
    };

    const ctx = vm.createContext({
        globalThis: g,
        document: {
            querySelector: (sel) => {
                if (sel.startsWith('#')) return els[sel.slice(1)] || null;
                const m = sel.match(/data-message-id="([^"]+)"/);
                if (m) return els.transcript.children.find((c) => c.dataset.messageId === m[1]) || null;
                return null;
            },
            createElement: (tag) => makeNode('', tag),
            addEventListener: (t, fn) => { (docListeners[t] = docListeners[t] || []).push(fn); },
        },
        CSS: { escape: (s) => s },
        location: { protocol: 'http:', host: '127.0.0.1:9088' },
        crypto: { getRandomValues: (arr) => { arr[0] = 123456; return arr; } },
        Uint32Array,
        Map,
        Date,
        setInterval: () => 1,
    });

    const abs = path.join(ROOT, 'tools/Nexus-Browser/public/app.js');
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
    assert.ok(socketOpts);

    // 1. Incoming bridge messages update providers, tabs, targets, partial/final responses, activity, search, capture, and errors
    socketOpts.onMessage({ type: 'server_session', id: 's-1', assetRevision: 'r1' });
    socketOpts.onMessage({ type: 'bridge_status', connected: true });
    socketOpts.onMessage({ type: 'target_classes_update', classes: [{ id: 'online-origin', name: 'Online' }, { id: 'local-origin', name: 'Local' }, { id: 'app-origin', name: 'App' }], localTargetTypes: [{ id: 'terminal-agent', name: 'Terminal' }] });
    socketOpts.onMessage({
        type: 'tabs_update',
        providers: [{ id: 'chatgpt', name: 'ChatGPT' }, { id: 'deepseek', name: 'DeepSeek' }],
        tabs: [{ id: 10, providerId: 'chatgpt', providerName: 'ChatGPT', title: 'Main Chat', url: 'https://chatgpt.com/' }],
        target: { id: 10, providerId: 'chatgpt', providerName: 'ChatGPT', title: 'Main Chat' },
    });
    assert.equal(els.bridgeBadge.textContent, 'Extension connected');
    assert.ok(!els.sendPrompt.disabled);

    // Submit online prompt via Enter key, receive accepted -> activity -> partial -> final
    els.prompt.value = 'Check status';
    els.prompt.emit('keydown', { key: 'Enter', shiftKey: false });
    const reqMsg = sent.find((m) => m.type === 'send_prompt');
    assert.ok(reqMsg && reqMsg.text === 'Check status');
    assert.equal(els.prompt.value, '');

    socketOpts.onMessage({ type: 'prompt_accepted', requestId: reqMsg.requestId, providerName: 'ChatGPT', detail: { dispatchToAppMs: 12 } });
    socketOpts.onMessage({ type: 'activity_update', requestId: reqMsg.requestId, providerId: 'chatgpt', activity: { events: [{ kind: 'search' }] } });
    assert.equal(activityRenders.length, 1);
    // Trigger search-result capture from activity callback
    activityRenders[0].requestSearchResults(reqMsg.requestId, 0, {});
    assert.equal(searchLoadings.length, 1);
    assert.ok(sent.some((m) => m.type === 'request_search_results'));

    socketOpts.onMessage({ type: 'search_results_result', requestId: reqMsg.requestId, searchIndex: 0, results: [{ url: 'https://x' }], expectedCount: 1 });
    assert.equal(searchRenders.length, 1);
    socketOpts.onMessage({ type: 'response_partial', requestId: reqMsg.requestId, providerId: 'chatgpt', text: 'Working...' });
    socketOpts.onMessage({ type: 'response_final', requestId: reqMsg.requestId, providerId: 'chatgpt', text: 'All green', detail: { totalResponseMs: 50, dispatchToAppMs: 10, timeToFirstResponseMs: 20, nexusRoundTripMs: 30, pollCount: 2 } });
    assert.ok(busyEvents.some((e) => e[0] === 'complete' && e[1] === reqMsg.requestId));

    // Capture latest + error with open search modal + Escape key closes search
    els.captureLatest.click();
    assert.ok(sent.some((m) => m.type === 'capture_latest'));
    socketOpts.onMessage({ type: 'capture_result', providerId: 'chatgpt', text: 'Captured answer' });
    searchOpenId = 'err-1';
    socketOpts.onMessage({ type: 'error', requestId: 'err-1', code: 'HOST_DENIED', message: 'denied', detail: { searchIndex: 1 } });
    assert.equal(searchRenders.at(-1).ok, false);
    docListeners.keydown[0]({ key: 'Escape' });
    assert.equal(searchClosed, 1);

    // Switch target classes: local-origin & app-origin + target_lost + disconnect phases
    els.targetClassSelect.value = 'local-origin';
    els.targetClassSelect.emit('change');
    socketOpts.onMessage({ type: 'local_targets_update', targets: [{ id: 'loc-1', targetTypeId: 'terminal-agent', title: 'Codex', workspace: 'EveOS' }], target: { id: 'loc-1', title: 'Codex', targetTypeName: 'Terminal' } });
    els.connectLocalTarget.click();
    assert.ok(sent.some((m) => m.type === 'select_local_target' && m.targetId === 'loc-1'));

    els.targetClassSelect.value = 'app-origin';
    els.targetClassSelect.emit('change');
    els.prompt.value = 'App ping';
    els.sendPrompt.click();
    assert.ok(sent.some((m) => m.type === 'send_prompt' && m.targetId === 'app-1'));

    socketOpts.onMessage({ type: 'target_lost', message: 'Tab closed' });
    socketOpts.onPhase({ phase: 'reconnecting', closeCode: 1006, closeReason: 'drop' });
    assert.equal(els.bridgeBadge.textContent, 'Nexus reconnecting');
});
