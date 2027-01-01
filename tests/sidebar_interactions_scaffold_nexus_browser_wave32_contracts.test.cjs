'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function makeEl(tag = 'div', cls = '') {
    const listeners = new Map();
    const classes = new Set(cls.split(/\s+/).filter(Boolean));
    const attrs = new Map();
    const el = {
        tagName: tag.toUpperCase(), className: cls, textContent: '', innerHTML: '', title: '',
        hidden: false, disabled: false, scrollTop: 0, dataset: {}, style: { setProperty(k, v) { this[k] = v; } },
        children: [], parentNode: null, contentWindow: { postMessage() {} },
        get childElementCount() { return el.children.length; },
        classList: {
            add: (...c) => c.forEach((x) => classes.add(x)),
            remove: (...c) => c.forEach((x) => classes.delete(x)),
            toggle: (x, f) => (f === undefined ? (classes.has(x) ? classes.delete(x) : classes.add(x)) : (f ? classes.add(x) : classes.delete(x))),
            contains: (x) => classes.has(x)
        },
        setAttribute: (k, v) => attrs.set(k, String(v)),
        getAttribute: (k) => attrs.get(k) ?? null,
        appendChild(ch) { ch.parentNode = el; el.children.push(ch); return ch; },
        contains: (other) => el === other || el.children.includes(other),
        addEventListener(t, fn) { if (!listeners.has(t)) listeners.set(t, []); listeners.get(t).push(fn); },
        emit(t, e = {}) { for (const fn of listeners.get(t) || []) fn(e); },
        getBoundingClientRect: () => ({ top: 0, bottom: 400, height: 400 }),
        matches: () => false,
        scrollIntoView() {},
        querySelector(sel) {
            for (const c of el.children) {
                if (sel.startsWith('.') && (c.classList.contains(sel.slice(1)) || c.className.split(/\s+/).includes(sel.slice(1)))) return c;
                if (sel.startsWith('[') && sel.endsWith(']')) {
                    const m = sel.slice(1, -1).match(/^([^=]+)(?:="([^"]+)")?$/);
                    if (m && c.getAttribute(m[1]) !== null && (!m[2] || c.getAttribute(m[1]) === m[2])) return c;
                }
                const deep = c.querySelector?.(sel);
                if (deep) return deep;
            }
            return null;
        },
        querySelectorAll(sel) {
            const out = [];
            const walk = (n) => {
                for (const c of n.children || []) {
                    if (sel.startsWith('[') && sel.endsWith(']') && c.getAttribute(sel.slice(1, -1)) !== null) out.push(c);
                    walk(c);
                }
            };
            walk(el);
            return out;
        }
    };
    return el;
}

test('sidebar.runtime.interactions: workspace/group placement, noop detection, drops & slots', () => {
    const config = {
        workspaces: [
            { id: 'w1', groupId: 'g1', subTabs: [{ id: 'w1a', subTabs: [] }] },
            { id: 'w2', groupId: 'g1', subTabs: [] },
            { id: 'w3', subTabs: [] }
        ],
        workspaceGroups: [{ id: 'g1', name: 'G1', parentWorkspaceId: '' }]
    };
    const findById = (list, id) => {
        for (const w of list || []) {
            if (w.id === id) return w;
            const hit = findById(w.subTabs || [], id);
            if (hit) return hit;
        }
        return null;
    };
    const findParent = (list, id, parent = null) => {
        for (const w of list || []) {
            if (w.id === id) return parent;
            const hit = findParent(w.subTabs || [], id, w);
            if (hit !== undefined) return hit;
        }
        return undefined;
    };
    const getDescendantIds = (node) => (node?.subTabs || []).flatMap((c) => [c.id, ...getDescendantIds(c)]);
    const findSiblingContext = (list, id, parentId = '') => {
        for (let i = 0; i < (list || []).length; i++) {
            if (list[i].id === id) return { parentId, index: i };
            const hit = findSiblingContext(list[i].subTabs || [], id, list[i].id);
            if (hit) return hit;
        }
        return null;
    };
    const moveToPosition = (list, dragId, targetParentId, targetIndex) => {
        const clone = JSON.parse(JSON.stringify(list));
        let extracted = null;
        const remove = (arr) => arr.filter((w) => {
            if (w.id === dragId) { extracted = w; return false; }
            w.subTabs = remove(w.subTabs || []);
            return true;
        });
        const pruned = remove(clone);
        if (!extracted) return list;
        if (!targetParentId) { pruned.splice(Math.min(targetIndex, pruned.length), 0, extracted); return pruned; }
        const p = findById(pruned, targetParentId);
        if (!p) return list;
        p.subTabs = p.subTabs || [];
        p.subTabs.splice(Math.min(targetIndex, p.subTabs.length), 0, extracted);
        return pruned;
    };
    const helpers = {
        findById, findParent: (l, id) => findParent(l, id) || null, getDescendantIds, findSiblingContext, moveToPosition,
        getPath: (list, id) => {
            for (const w of list || []) {
                if (w.id === id) return [w];
                const sub = helpers.getPath(w.subTabs || [], id);
                if (sub.length) return [w, ...sub];
            }
            return [];
        }
    };
    const placedOrders = [];
    const groupsApi = {
        findGroupById: (id) => config.workspaceGroups.find((g) => g.id === id) || null,
        isRootWorkspace: (id) => config.workspaces.some((w) => w.id === id),
        getWorkspaceGroupId: (w) => {
            const node = typeof w === 'string' ? findById(config.workspaces, w) : w;
            return String(node?.groupId || '');
        },
        canGroupWorkspaceInGroup: () => true,
        getGroupParentWorkspaceId: () => '',
        moveRootWorkspaceToGroup: (id, gid) => { const n = findById(config.workspaces, id); if (!n) return false; n.groupId = gid; return true; },
        placeManualOrderEntry: (...a) => placedOrders.push(a),
        removeManualOrderEntry: () => {},
        canPlaceGroupUnderWorkspace: () => true,
        setGroupParentWorkspaceId: (gid, pid) => { const g = config.workspaceGroups.find((x) => x.id === gid); if (!g) return false; g.parentWorkspaceId = pid; return true; }
    };

    const win = { EveSidebarRuntime: { sharedReady: true, _lastWorkspaceDragStartTime: Date.now() - 500 } };
    const doc = { createElement: (t) => makeEl(t) };
    const abs = path.join(ROOT, 'js/modules/ui/sidebar.runtime.interactions.js');
    const vmCtx = vm.createContext({ window: win, document: doc, config, Date });
    vmCtx.globalThis = vmCtx;
    vm.runInContext(fs.readFileSync(abs, 'utf8'), vmCtx, { filename: abs });

    let dragWs = 'w1a', dragGroup = '', dropsApplied = 0, refreshes = 0;
    const renderCtx = {
        getDraggedWorkspaceId: () => dragWs,
        getDraggedGroupId: () => dragGroup,
        isManualSidebarOrder: () => true,
        markWorkspaceDropApplied: () => { dropsApplied += 1; },
        saveAndRefresh: () => { refreshes += 1; }
    };
    win.EveSidebarRuntime.attachRenderInteractions(renderCtx, {}, helpers, groupsApi);

    assert.equal(renderCtx.isDescendantOf('w1', 'w1a'), true);
    assert.equal(renderCtx.getSiblingListLength('w1'), 1);
    assert.equal(renderCtx.isGroupWorkspacePlacementNoop('w1', 'g1', 'w2'), true);
    assert.equal(renderCtx.isWorkspaceNestedInsideGroup('w1a', 'g1'), true);
    assert.equal(renderCtx.canDropWorkspaceIntoGroup('g1'), true);

    // Promote nested w1a to root, then move w3 into g1, then nest w3 under w2
    assert.equal(renderCtx.promoteToRoot('w1a', { kind: 'workspace', id: 'w3' }, [{ kind: 'workspace', id: 'w3' }], 0), true);
    assert.equal(renderCtx.moveWorkspaceIntoGroup('w3', 'g1', 'w2'), true);
    assert.equal(renderCtx.moveWorkspaceToParentContext('w3', 'w2', null, [], 0), true);
    assert.equal(renderCtx.moveGroupToParentContext('g1', 'w2', null), true);
    assert.ok(dropsApplied >= 3 && placedOrders.length >= 2);

    // Drop target & order slots
    const groupBody = makeEl('div', 'ws-group-body');
    renderCtx.attachGroupMemberDropTarget(groupBody, 'g1');
    const fakeEvt = { preventDefault() {}, stopPropagation() {}, dataTransfer: { getData: () => 'w1a' } };
    dragWs = 'w1a';
    groupBody.ondragover(fakeEvt);
    groupBody.ondragenter(fakeEvt);
    groupBody.ondrop(fakeEvt);
    assert.ok(refreshes >= 1);

    const gSlot = renderCtx.buildGroupMemberOrderSlot({ groupId: 'g1', depth: 1, beforeWorkspaceId: 'w2' });
    assert.equal(gSlot.__eveSidebarApplyPointerDrop('w1a'), true);
    const eSlot = renderCtx.buildEntryOrderSlot({ topLevel: true, parentWorkspaceId: '', beforeEntry: null, orderedEntries: [], entryIndex: 0 });
    dragGroup = 'g1';
    eSlot.ondragover(fakeEvt);
    eSlot.ondrop(fakeEvt);
    assert.ok(refreshes >= 2);
});

test('sidebar.scaffold: scaffold creation, scroll tracking/auto-scroll, hover reveal preview & buttons', () => {
    const sb = makeEl('div');
    sb.id = 'sidebar';
    let hoverActive = false, savedConfigs = 0, renderedDash = 0, openedModal = 0, rootRendered = 0;
    const config = { viewMode: 'workspace', sidebarHidden: false };
    const win = {
        setTimeout: (fn) => { fn(); return 1; },
        clearTimeout: () => {},
        UnidexView: { resetSelection() {} },
        EveSidebarRuntime: {
            isHoverRevealActive: () => hoverActive,
            setHoverRevealActive: (v) => { hoverActive = !!v; },
            getHoverRevealPreviewOptions: () => ({ showInactiveTabs: true, showHiddenGroups: true }),
            syncHoverRevealUiState: () => {},
            syncSidebarViewState: () => {},
            registerUnidexButtonElement: () => {},
            resetSidebarElementRegistry: () => {},
            createRenderContext: (el) => ({
                sb: el,
                syncFocusedGroupState: () => {},
                getDraggedWorkspaceId: () => 'w1',
                getDraggedGroupId: () => '',
                promoteToRoot: () => true,
                moveGroupToParentContext: () => true,
                saveAndRefresh: () => {}
            }),
            renderRootTree: (ctx) => { rootRendered += 1; ctx.sb.appendChild(makeEl('div', 'ws-item')); }
        }
    };
    const doc = {
        getElementById: (id) => (id === 'sidebar' ? sb : null),
        querySelector: () => null,
        createElement: (t) => makeEl(t)
    };
    const abs = path.join(ROOT, 'js/modules/ui/sidebar.scaffold.js');
    const vmCtx = vm.createContext({
        window: win, document: doc, config, Number, Math,
        saveConfig: () => { savedConfigs += 1; },
        renderDashboard: () => { renderedDash += 1; },
        openWorkspaceModal: () => { openedModal += 1; }
    });
    vmCtx.globalThis = vmCtx;
    vm.runInContext(fs.readFileSync(abs, 'utf8'), vmCtx, { filename: abs });

    const rt = win.EveSidebarRuntime;
    assert.equal(rt.scaffoldReady, true);
    const sc = rt.ensureSidebarScaffold(sb);
    rt.renderSidebarContentHost(sb, sc.contentHost, { resetRegistry: true, syncFocusedGroupState: true });
    assert.equal(rootRendered, 1);

    // Click Unidex & Add buttons
    sc.contentHost.children[0].onclick();
    assert.equal(config.viewMode, 'unidex');
    assert.equal(savedConfigs, 1);
    assert.equal(renderedDash, 1);
    const addBtn = sc.contentHost.children.at(-1);
    addBtn.onclick();
    assert.equal(openedModal, 1);
    assert.equal(addBtn.__eveSidebarApplyPointerDrop('w1'), true);

    // Scroll tracking, capture/restore, auto-scroll near top & bottom edges
    rt.bindSidebarScrollTracking(sc);
    sc.contentHost.scrollTop = 120;
    sc.contentHost.emit('scroll');
    const snap = rt.captureSidebarScrollState(sc);
    assert.equal(snap.contentTop, 120);
    rt.restoreSidebarScrollState(sc, { contentTop: 50, previewTop: 20, visibleTop: 50 });
    assert.equal(sc.contentHost.scrollTop, 50);
    rt.maybeAutoScrollSidebarDrag(sc, { clientY: 10 });
    assert.ok(sc.contentHost.scrollTop < 50);
    rt.maybeAutoScrollSidebarDrag(sc, { clientY: 390 });
    assert.ok(sc.contentHost.scrollTop > 0);

    // Hover reveal activation, invalidation & deactivation
    assert.equal(rt.activateHoverRevealPreview({ showHiddenGroups: true }), true);
    assert.equal(sc.previewHost.hidden, false);
    rt.invalidateHoverRevealPreview({ rebuildIfActive: true });
    rt.queueHoverRevealPreviewBuild(sb, sc);
    rt.queueHoverRevealDeactivation(10);
    assert.equal(hoverActive, false);
});

test('gemini search_monitor nexusBrowser: bind, refresh, invoke actions, detached lifecycle & global stop', async () => {
    const winListeners = new Map();
    const postedToFrame = [];
    const frame = makeEl('iframe');
    frame.setAttribute('data-nexus-browser-frame', '1');
    frame.contentWindow = { postMessage: (msg, origin) => postedToFrame.push({ msg, origin }) };
    const inline = makeEl('section'); inline.setAttribute('data-nexus-browser-inline', '1'); inline.appendChild(frame);
    const rootEl = makeEl('div');
    const nodes = {};
    for (const attr of ['data-nexus-browser-state', 'data-nexus-browser-extension', 'data-nexus-browser-targets',
        'data-nexus-browser-app-connection', 'data-nexus-browser-rooms', 'data-nexus-browser-port', 'data-nexus-browser-detached', 'data-nexus-browser-message']) {
        const el = makeEl('span'); el.setAttribute(attr, ''); rootEl.appendChild(el); nodes[attr] = el;
    }
    const buttons = {};
    for (const act of ['setup', 'start', 'stop', 'restart', 'refresh', 'extension', 'detached']) {
        const b = makeEl('button'); b.setAttribute('data-nexus-browser-action', act); b.dataset.nexusBrowserAction = act;
        b.closest = (sel) => (sel === '[data-nexus-browser-action]' ? b : null);
        rootEl.appendChild(b); buttons[act] = b;
    }
    rootEl.appendChild(inline);

    let fetchSnapshot = { running: true, state: 'running', url: 'http://127.0.0.1:9088/', port: 9088, extensionConnected: true, onlineTargets: 2, localTargets: 1, appTargets: 1, dexRooms: 3, appBinding: { connected: true, providerName: 'ChatGPT' } };
    const detachedPopup = { closed: false, focused: 0, focus() { this.focused += 1; }, close() { this.closed = true; } };
    const win = {
        location: { href: 'http://127.0.0.1:8765/' },
        addEventListener: (t, fn) => { if (!winListeners.has(t)) winListeners.set(t, []); winListeners.get(t).push(fn); },
        dispatchEvent: () => true,
        focus() {},
        open: () => detachedPopup,
        setInterval: () => 1,
        EveOSPortRegistry: { url: () => 'http://127.0.0.1:9088/', get: () => 9088 },
        EveOSLocalControl: {
            baseUrl: () => 'http://127.0.0.1:9082',
            ensure: async () => true,
            fetchJson: async (url) => {
                if (url.endsWith('/stop')) return { running: false, state: 'stopped', url: 'http://127.0.0.1:9088/' };
                return fetchSnapshot;
            }
        },
        EveOSServiceReload: { restart: async () => fetchSnapshot },
        EveOSControlPlane: { getState: () => ({ controllerAvailable: true }) }
    };
    const abs = path.join(ROOT, 'js/modules/gemini/search_monitor/nexusBrowser.js');
    const vmCtx = vm.createContext({
        window: win, URL, Date, CustomEvent: class { constructor(t, i) { this.type = t; this.detail = i?.detail; } }
    });
    vmCtx.globalThis = vmCtx;
    vm.runInContext(fs.readFileSync(abs, 'utf8'), vmCtx, { filename: abs });

    const nb = win.EveOSNexusBrowser;
    assert.match(nb.markup(), /Nexus Browser/);
    nb.bind(rootEl);
    const snap = await nb.activate();
    assert.equal(snap.running, true);
    assert.equal(nodes['data-nexus-browser-state'].textContent, 'Online');
    assert.equal(nodes['data-nexus-browser-rooms'].textContent, '3');
    assert.equal(frame.getAttribute('src'), 'http://127.0.0.1:9088/');
    assert.ok(postedToFrame.some((m) => m.msg.action === 'claim'));

    // Open detached, receive reattach message, then click stop & global stop
    rootEl.emit('click', { target: buttons.detached, preventDefault() {} });
    assert.equal(nodes['data-nexus-browser-detached'].textContent, 'Open');
    winListeners.get('message')?.forEach((fn) => fn({
        origin: 'http://127.0.0.1:9088',
        data: { type: 'eveos:nexus-detached-state', state: 'reattach', snapshot: { tab: 1 } }
    }));
    assert.ok(postedToFrame.some((m) => m.msg.action === 'restore-and-claim'));

    rootEl.emit('click', { target: buttons.stop, preventDefault() {} });
    await new Promise((r) => setImmediate(r));
    assert.equal(nb.runtimeSnapshot().running, false);

    winListeners.get('eve:eveos-global-stop')?.forEach((fn) => fn());
    assert.equal(nodes['data-nexus-browser-state'].textContent, 'stopping');
});
