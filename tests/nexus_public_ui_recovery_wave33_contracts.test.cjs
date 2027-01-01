'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { EventEmitter } = require('node:events');

const ROOT = path.resolve(__dirname, '..');

function mkEl(tag = 'div') {
    const attrs = new Map();
    const listeners = new Map();
    const classes = new Set();
    const el = {
        tagName: tag.toUpperCase(),
        id: '',
        type: '',
        className: '',
        textContent: '',
        innerHTML: '',
        value: '',
        hidden: false,
        disabled: false,
        open: false,
        scrollTop: 0,
        scrollHeight: 120,
        dataset: {},
        style: {},
        children: [],
        parentNode: null,
        classList: {
            add: (...cs) => cs.forEach((c) => classes.add(c)),
            remove: (...cs) => cs.forEach((c) => classes.delete(c)),
            contains: (c) => classes.has(c),
        },
        get childElementCount() { return this.children.length; },
        setAttribute(k, v) { attrs.set(k, String(v)); },
        getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
        append(...items) { items.forEach((i) => { if (i && typeof i === 'object') { i.parentNode = el; el.children.push(i); } }); },
        appendChild(i) { this.append(i); return i; },
        insertBefore(node, ref) {
            const idx = this.children.indexOf(ref);
            node.parentNode = el;
            if (idx < 0) this.children.push(node); else this.children.splice(idx, 0, node);
            return node;
        },
        insertAdjacentElement(_pos, node) { node.parentNode = el.parentNode; el.afterEl = node; return node; },
        replaceChildren(...items) { this.children = []; this.append(...items); },
        remove() {
            if (this.parentNode) {
                const idx = this.parentNode.children.indexOf(this);
                if (idx >= 0) this.parentNode.children.splice(idx, 1);
            }
        },
        select() { this.selected = true; },
        click() { this.dispatch('click', { target: el, preventDefault() {} }); },
        focus() { this.focused = true; },
        addEventListener(type, fn) { if (!listeners.has(type)) listeners.set(type, []); listeners.get(type).push(fn); },
        dispatchEvent(ev) { this.dispatch(ev.type, ev); return true; },
        dispatch(type, ev = {}) { for (const fn of listeners.get(type) || []) fn({ target: el, preventDefault() {}, ...ev }); },
        querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
        querySelectorAll(sel) {
            const out = [];
            const visit = (n) => {
                for (const c of n.children || []) {
                    const matchId = sel.startsWith('#') && c.id === sel.slice(1);
                    const matchCls = sel.startsWith('.') && (c.className.split(/\s+/).includes(sel.slice(1)) || c.classList.contains(sel.slice(1)));
                    const matchAttr = sel === '[data-terminal-command]' && c.dataset.terminalCommand;
                    if (matchId || matchCls || matchAttr) out.push(c);
                    visit(c);
                }
            };
            visit(el);
            return out;
        }
    };
    return el;
}

function loadExact(rel, globals) {
    const abs = path.join(ROOT, rel);
    const ctx = vm.createContext({ console, URL, Blob, JSON, Date, Math, Set, Map, Promise, Error, Object, Array, Number, String, RegExp, ...globals });
    ctx.globalThis = ctx;
    if (!ctx.window) ctx.window = ctx;
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
    return ctx;
}

test('eveos_workspace_restore_from_mirror: preview, refusals, confirmations & atomic IDB restore', async () => {
    const storeMap = new Map([
        ['core_eveV22Config', { workspaces: [{ id: 'main', name: 'Main', subTabs: [] }], sidebarGroups: [], extraKeep: 42 }],
        ['core_eveV22Data', [{ id: 'l1', workspace: 'main' }, { id: 'l2', workspace: 'ws2' }]],
        ['core_eveV22BookmarkFolders', { 'main::Docs': [] }],
        ['core_eveWorkspaceMetadataGuardV1', {}]
    ]);
    const snapshot = {
        schema: 'eveos.workspace-metadata.snapshot.v1',
        scope: 'file://local',
        slotId: 'slot-1',
        bookmarkCount: 2,
        workspaces: [
            { id: 'main', name: 'Main', subTabs: [{ id: 'ws2', name: 'Research', groupId: 'g1', subTabs: [] }] }
        ],
        sidebarGroups: [{ id: 'g1', name: 'Core' }],
        sidebarManualOrder: { parents: { root: ['main'] } }
    };
    const fakeDb = {
        objectStoreNames: { contains: (n) => n === 'keyval' },
        transaction(_name, mode) {
            const tx = { oncomplete: null, onabort: null, onerror: null, aborted: false, abort() { this.aborted = true; } };
            const store = {
                get(k) {
                    const req = { result: structuredClone(storeMap.get(k)), onsuccess: null, onerror: null };
                    queueMicrotask(() => req.onsuccess?.());
                    return req;
                },
                put(v, k) {
                    if (mode === 'readwrite') storeMap.set(k, structuredClone(v));
                    return {};
                }
            };
            queueMicrotask(() => { queueMicrotask(() => { if (!tx.aborted) tx.oncomplete?.(); }); });
            return Object.assign(tx, { objectStore: () => store });
        }
    };
    const confirms = [];
    let markCleanCalled = 0;
    const body = mkEl('body');
    const win = {
        location: { protocol: 'http:', hostname: '127.0.0.1', pathname: '/EveOS.html' },
        __eveCoreDataLoaded: true,
        __eveCoreDataLoading: false,
        EveCoreStorage: { getStatus: () => ({ backend: 'indexeddb' }) },
        IDBStore: { _db: fakeDb },
        eveState: { links: storeMap.get('core_eveV22Data'), config: storeMap.get('core_eveV22Config') },
        EveWorkspaceMetadataGuard: {
            revision: 'multi-datapack-2',
            status: () => ({ scope: 'file://local', slotId: 'slot-1' }),
            currentSnapshot: () => snapshot,
            legacySnapshot: () => ({ ...snapshot, scope: undefined, slotId: undefined })
        }
    };
    const ctx = loadExact('tools/recovery/eveos_workspace_restore_from_mirror.js', {
        window: win,
        location: win.location,
        document: { createElement: (t) => mkEl(t), body },
        URL: { createObjectURL: () => 'blob:mock', revokeObjectURL: () => {} },
        confirm: (m) => { confirms.push(m); return confirms.length !== 1; },
        markConfigClean: () => { markCleanCalled += 1; },
        setTimeout: (fn) => { fn(); return 1; }
    });
    const api = win.EveWorkspaceMirrorRecovery;
    assert.equal(api.version, 1);

    const pv = await api.preview();
    assert.equal(pv.mode, 'READ_ONLY');
    assert.equal(pv.restorableNamedNodes, 2);
    assert.equal(pv.wouldChange, 'CONFIG ONLY');

    const pvLegacy = await api.preview({ source: 'legacy' });
    assert.equal(pvLegacy.source, 'EXPLICIT_UNSCOPED_LEGACY');

    await assert.rejects(() => api.preview({ source: 'invalid' }), /Invalid metadata source/);

    // 1st restore cancelled at confirm 1
    const c1 = await api.restore();
    assert.equal(c1.cancelled, true);

    // 2nd restore confirms all dialogs and commits to IDB
    const r2 = await api.restore();
    assert.equal(r2.restored, true);
    assert.equal(markCleanCalled, 1);
    assert.equal(storeMap.get('core_eveV22Config').extraKeep, 42);
    assert.equal(storeMap.get('core_eveV22Config').workspaces[0].subTabs[0].name, 'Research');

    // Re-running restore now detects alreadyCurrent
    const r3 = await api.restore();
    assert.equal(r3.alreadyCurrent, true);

    // Refusal when page is not local EveOS
    win.location.pathname = '/other.html';
    await assert.rejects(() => api.preview(), /Not a local EveOS page/);
    assert.ok(ctx);
});

test('nexus public UI modules: terminal-relay-ui, machine-dialog, activity-ui, app-mirror-ui & dex-tui-launch-ui', async () => {
    // 1. terminal-relay-ui.js
    const docListeners = new Map();
    const bySel = new Map();
    const panel = mkEl('div'); panel.id = 'terminalRelayPanel';
    const btn = mkEl('button'); btn.dataset.terminalCommand = 'standard'; panel.append(btn);
    const statusEl = mkEl('div'); statusEl.id = 'terminalRelayStatus'; statusEl.textContent = 'Idle';
    const appStatus = mkEl('div'); appStatus.id = 'appTargetStatus'; appStatus.textContent = 'Connected to ChatGPT';
    const targetSelect = mkEl('select'); targetSelect.id = 'targetClassSelect'; targetSelect.value = 'online-origin';
    const refreshBtn = mkEl('button'); refreshBtn.id = 'terminalRelayRefresh';
    for (const [k, v] of [['#terminalRelayPanel', panel], ['#terminalRelayStatus', statusEl], ['#appTargetStatus', appStatus],
        ['#targetClassSelect', targetSelect], ['#terminalRelayRefresh', refreshBtn],
        ['#terminalRelayProvider', mkEl('span')], ['#terminalRelayLastRun', mkEl('span')],
        ['#terminalRelayLastRelay', mkEl('span')], ['#terminalRelayLastPath', mkEl('span')]]) bySel.set(k, v);
    let copied = [];
    const activeResp = { ok: true, json: async () => ({ available: false, progress: { active: true, targetClassId: 'app-origin', targetId: 't1', step: 2, totalSteps: 5, startedAt: new Date(Date.now() - 75000).toISOString(), etaKind: 'estimate', etaMs: 5000, replyChars: 120, label: 'Relay', detail: 'Streaming' } }) };
    const doneResp = { ok: true, json: async () => ({ available: true, branch: 'main', counts: { fail: 0 }, relay: { status: 'PASS' }, runPath: 'runs/1', progress: { active: false, status: 'COMPLETE', updatedAt: new Date().toISOString(), targetClassId: 'app-origin', targetId: 't1', etaKind: 'provider' } }) };
    let fetchResponses = [activeResp, activeResp, doneResp];
    loadExact('tools/Nexus-Browser/public/terminal-relay-ui.js', {
        document: {
            body: mkEl('body'),
            createElement: (t) => mkEl(t),
            execCommand: () => { copied.push('fallback'); return true; },
            querySelector: (s) => bySel.get(s) || (s === '#terminalRelayTrace' ? statusEl.afterEl || null : null),
            addEventListener: (t, fn) => docListeners.set(t, fn)
        },
        navigator: { clipboard: { writeText: async (txt) => { copied.push(txt); } } },
        Event: class { constructor(type) { this.type = type; } },
        MutationObserver: class { observe() {} },
        fetch: async () => fetchResponses.shift() || { ok: false },
        setTimeout: () => 1,
        setInterval: () => 1
    });
    docListeners.get('DOMContentLoaded')();
    await new Promise((r) => setImmediate(r));
    assert.equal(targetSelect.value, 'app-origin');
    assert.match(statusEl.afterEl.textContent, /1m \d\ds elapsed/);
    btn.click();
    await new Promise((r) => setImmediate(r));
    assert.equal(copied[0], 'npm run relay:dev');
    refreshBtn.click();
    await new Promise((r) => setImmediate(r));
    assert.match(bySel.get('#terminalRelayLastRun').textContent, /PASS · main/);

    // 2. machine-dialog.js
    const dlgBody = mkEl('body');
    const dlgCtx = loadExact('tools/Nexus-Browser/public/machine-dialog.js', {
        document: { createElement: (t) => mkEl(t), body: dlgBody },
        BrowserAiBridgeDexProtocol: { PROVIDER_CONTROL_ACTIONS: new Set() },
        BrowserAiBridgeDexProviderControl: { ACTIONS: new Set(), MUTATING_ACTIONS: new Set() }
    });
    const dlg = dlgCtx.BrowserAiBridgeMachineDialog;
    const pConfirm = dlg.confirm('Delete?', 'Irreversible', { danger: true });
    assert.equal(dlg.isOpen(), true);
    dlgBody.children[0].querySelector('.danger').click();
    assert.equal(await pConfirm, true);
    const pPrompt = dlg.prompt('Rename', 'alpha', { placeholder: 'name' });
    const inputEl = dlgBody.children[0].querySelector('.machine-dialog-input');
    inputEl.value = 'beta';
    dlgBody.children[0].dispatch('keydown', { key: 'Enter', target: inputEl });
    assert.equal(await pPrompt, 'beta');
    const pEsc = dlg.confirm('Cancel?');
    dlgBody.children[0].dispatch('keydown', { key: 'Escape' });
    assert.equal(await pEsc, false);

    // 3. activity-ui.js
    const actCtx = loadExact('tools/Nexus-Browser/public/activity-ui.js', {
        document: { createElement: (t) => mkEl(t) }
    });
    const msgEl = mkEl('article');
    const msgBody = mkEl('div'); msgBody.className = 'message-body'; msgEl.append(msgBody);
    const transcript = { scrollTop: 0, scrollHeight: 400 };
    const searchClicks = [];
    actCtx.BrowserAiBridgeActivityUi.render({
        requestId: 'r1', final: true, assistantName: 'Eve', transcript,
        ensureMessage: () => msgEl,
        requestSearchResults: (...a) => searchClicks.push(a),
        activity: {
            events: [
                { type: 'search', label: 'Find docs' },
                { type: 'thought', label: 'Think', text: 'Plan' },
                { type: 'read', label: 'Read', sources: [{ href: 'https://a.test', title: 'A', domain: 'a.test' }] },
                { type: 'tool', label: 'Run', text: 'ok' },
                { type: 'other', label: 'Misc' }
            ]
        }
    });
    msgEl.querySelector('.activity-search-trigger').click();
    assert.equal(searchClicks.length, 1);
    assert.equal(msgEl.querySelector('.activity-panel').open, false);

    // 4. app-mirror-ui.js
    const mirrorNodes = new Map([
        ['#appMirrorControls', mkEl('div')], ['#appMirrorUrl', mkEl('input')],
        ['#attachAppMirror', mkEl('button')], ['#syncAppMirror', mkEl('button')], ['#appMirrorStatus', mkEl('span')]
    ]);
    const amCtx = loadExact('tools/Nexus-Browser/public/app-mirror-ui.js', {
        document: { querySelector: (s) => mirrorNodes.get(s) || null, activeElement: null }
    });
    const sentMsgs = [], sysMsgs = [];
    const am = amCtx.BrowserAiBridgeAppMirrorUi.create({
        state: { selectedTargetClassId: 'online-origin', selectedProviderId: 'chatgpt', uiConnectionPhase: 'connected', extensionConnected: true, tabs: [] },
        send: (m) => sentMsgs.push(m),
        requestId: () => 'req-1',
        addMessage: (_r, t) => sysMsgs.push(t),
        log: () => {}
    });
    am.observeTabs([{ id: 7, providerId: 'chatgpt', appMirror: true, mirrorUrl: 'https://chatgpt.com/c/abc' }]);
    assert.equal(am.status().configured, true);
    assert.equal(am.handleMessage({ type: 'app_mirror_ready', status: { url: 'https://chatgpt.com/c/abc', tabId: 7 } }), true);
    assert.equal(am.handleMessage({ type: 'app_mirror_synced', hard: true, busy: false, syncedAt: Date.now() }), true);
    assert.equal(am.handleMessage({ type: 'app_mirror_status', status: { configured: true, busy: true } }), true);
    assert.equal(am.handleMessage({ type: 'unrelated' }), false);
    am.requestStatus();
    mirrorNodes.get('#appMirrorUrl').value = '';
    mirrorNodes.get('#attachAppMirror').click();
    mirrorNodes.get('#appMirrorUrl').value = 'https://chatgpt.com/c/xyz';
    mirrorNodes.get('#attachAppMirror').click();
    mirrorNodes.get('#syncAppMirror').click();
    assert.ok(sentMsgs.some((m) => m.type === 'ensure_app_mirror'));
    assert.ok(sentMsgs.some((m) => m.type === 'sync_app_mirror'));

    // 5. dex-tui-launch-ui.js
    const head = mkEl('div');
    let selectedRoom = null;
    const sockets = [];
    class FakeWS {
        constructor(url) { this.url = url; this.sent = []; this.listeners = new Map(); sockets.push(this); }
        addEventListener(t, fn) { this.listeners.set(t, fn); }
        send(s) { this.sent.push(JSON.parse(s)); }
        close() { this.closed = true; this.listeners.get('close')?.(); }
        emit(t, ev) { this.listeners.get(t)?.(ev); }
    }
    loadExact('tools/Nexus-Browser/public/dex-tui-launch-ui.js', {
        document: {
            createElement: (t) => mkEl(t),
            getElementById: () => null,
            querySelector: (s) => s === '.dex-sidebar-head' ? head : s === '#dexRoomList .dex-room-item.active' ? selectedRoom : null
        },
        location: { protocol: 'http:', host: '127.0.0.1:8768' },
        WebSocket: FakeWS,
        crypto: { randomUUID: () => 'u1' },
        setTimeout: () => 1,
        clearTimeout: () => {}
    });
    const tuiBtn = head.children[0];
    tuiBtn.click();
    assert.match(head.afterEl.textContent, /Select a Dex room/);
    selectedRoom = { dataset: { roomId: 'room-abcdef12' } };
    tuiBtn.click();
    sockets[0].emit('open');
    const reqId = sockets[0].sent[1].requestId;
    sockets[0].emit('message', { data: JSON.stringify({ type: 'dex_tui_launch_result', requestId: reqId, ok: true }) });
    assert.match(head.afterEl.textContent, /Terminal opened/);
});

test('NovaWatch launch.cjs: probe, check, replace handshake & child lifecycle', async () => {
    const abs = path.join(ROOT, 'tools/NovaWatch/launch.cjs');
    const src = fs.readFileSync(abs, 'utf8');
    const uuid = '11111111-2222-3333-4444-555555555555';
    let fetchPlan = [];
    const spawnCalls = [];
    const runLaunch = async (argv, plan) => {
        fetchPlan = [...plan];
        const fakeProc = { argv: ['node', abs, ...argv], execPath: process.execPath, exitCode: 0 };
        let serverChild = null;
        const fakeReq = (id) => {
            if (id === 'node:child_process') {
                return {
                    spawn(cmd, args) {
                        const ch = new EventEmitter();
                        ch.pid = 7777;
                        ch.exitCode = null;
                        ch.kill = () => {};
                        spawnCalls.push({ cmd, args });
                        if (args.some((a) => String(a).endsWith('server.cjs'))) {
                            serverChild = ch;
                        } else {
                            queueMicrotask(() => { ch.exitCode = 0; ch.emit('exit', 0, null); });
                        }
                        return ch;
                    }
                };
            }
            if (id === 'node:timers/promises') return { setTimeout: async () => {} };
            return require(id);
        };
        const ctx = vm.createContext({
            require: fakeReq, __dirname: path.dirname(abs), __filename: abs,
            process: fakeProc, console: { log() {}, error() {} }, AbortSignal,
            fetch: async (url) => {
                const next = fetchPlan.shift();
                if (!next) throw Object.assign(new Error('refused'), { cause: { code: 'ECONNREFUSED' } });
                if (next instanceof Error) throw next;
                const out = next(url);
                if (serverChild && fetchPlan.length === 0) {
                    setTimeout(() => { serverChild.exitCode = 0; serverChild.emit('exit', 0, null); }, 10);
                }
                return out;
            }
        });
        vm.runInContext(src, ctx, { filename: abs });
        await new Promise((r) => setTimeout(r, 35));
        return fakeProc.exitCode;
    };
    const mkNwResp = (pid = '7777') => () => ({
        ok: true,
        headers: new Map([['content-type', 'application/json'], ['x-novawatch-instance', uuid], ['x-novawatch-pid', pid]]),
        json: async () => ({ monitoring: false, automaticSend: false, thresholdIsMalleable: true, target: { type: 'chatgpt-web' } })
    });
    assert.equal(await runLaunch(['--check'], [mkNwResp()]), 0);
    assert.equal(await runLaunch(['--check'], []), 1);
    assert.equal(await runLaunch(['--bad', 'extra'], []), 1);
    // Replace existing instance + spawn + open dashboard
    const replaceCode = await runLaunch([], [
        mkNwResp('5555'),
        () => ({ ok: true, json: async () => ({ instance: uuid }) }),
        Object.assign(new Error('refused'), { cause: { code: 'ECONNREFUSED' } }),
        mkNwResp('7777')
    ]);
    assert.equal(replaceCode, 0);
    assert.ok(spawnCalls.some((c) => c.args.some((a) => String(a).endsWith('server.cjs'))));
});
