const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function loadFile(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

test('eveos-service-reload-ui requires two-click confirmation and resets on second click or timeout', () => {
    const listeners = {};
    const timers = [];
    const attrs = { 'aria-label': 'Restart WatchFusion' };
    const button = {
        disabled: false,
        isConnected: true,
        textContent: 'Restart',
        title: 'Restart running WatchFusion service',
        dataset: { eveosServiceRestart: 'watchfusion' },
        getAttribute: (k) => attrs[k] ?? null,
        setAttribute: (k, v) => { attrs[k] = String(v); },
        removeAttribute: (k) => { delete attrs[k]; },
        closest: (sel) => (sel === '[data-eveos-service-restart]' ? button : null),
    };
    const ctx = vm.createContext({
        window: { setTimeout: (fn) => { timers.push(fn); return timers.length; } },
        document: { addEventListener: (t, fn) => { listeners[t] = fn; } },
    });
    loadFile(ctx, 'js/modules/core/eveos-service-reload-ui.js');
    assert.equal(ctx.window.EveOSServiceReloadUI.ready, true);

    let prevented = 0;
    let stopped = 0;
    const mkEv = () => ({ target: button, preventDefault: () => { prevented += 1; }, stopImmediatePropagation: () => { stopped += 1; } });

    // First click arms confirmation and intercepts event.
    listeners.click(mkEv());
    assert.equal(prevented, 1);
    assert.equal(stopped, 1);
    assert.equal(button.dataset.eveosRestartConfirm, 'true');
    assert.equal(button.textContent, 'Confirm restart');
    assert.match(attrs['aria-label'], /Confirm restart WatchFusion/);

    // Second click restores original labels and allows handler through.
    listeners.click(mkEv());
    assert.equal(prevented, 1);
    assert.equal(button.dataset.eveosRestartConfirm, undefined);
    assert.equal(button.textContent, 'Restart');

    // Timeout resets an unconfirmed arming.
    listeners.click(mkEv());
    assert.equal(button.dataset.eveosRestartConfirm, 'true');
    timers.pop()();
    assert.equal(button.dataset.eveosRestartConfirm, undefined);
    assert.equal(button.textContent, 'Restart');
});

test('search-monitor-scroll-preserve saves user scroll, lazily arms observer, and restores programmatic top resets', () => {
    const docListeners = {};
    const winListeners = {};
    const observed = [];
    let now = 5000;
    class FakeElement {}
    const pane = Object.assign(new FakeElement(), { id: 'chatLog', className: 'log', tagName: 'DIV', scrollHeight: 800, clientHeight: 200, scrollTop: 320 });
    const host = { contains: (el) => el === pane };
    class FakeMutationObserver {
        constructor(cb) { this.cb = cb; }
        observe(target, opts) { observed.push({ target, opts, cb: this.cb }); }
    }
    const rafs = [];
    const timers = [];
    const ctx = vm.createContext({
        window: {
            addEventListener: (t, fn) => { winListeners[t] = fn; },
            requestAnimationFrame: (fn) => { rafs.push(fn); return rafs.length; },
            setTimeout: (fn) => { timers.push(fn); return timers.length; },
        },
        document: {
            getElementById: (id) => (id === 'loadingIndicator' ? host : null),
            addEventListener: (t, fn) => { (docListeners[t] = docListeners[t] || []).push(fn); },
        },
        Element: FakeElement,
        MutationObserver: FakeMutationObserver,
        Date: { now: () => now },
    });
    loadFile(ctx, 'js/modules/core/search-monitor-scroll-preserve.js');
    const api = ctx.window.EveMonitorScrollPreserve;

    // Observer is not armed before user scrolls.
    assert.equal(observed.length, 0);
    docListeners.wheel[0]();
    docListeners.scroll[0]({ target: pane });
    assert.equal(observed.length, 1);
    assert.equal(api._sigTop['#chatLog'], 320);

    // Programmatic reset outside user-input window restores saved scrollTop.
    now += 2000;
    pane.scrollTop = 0;
    docListeners.scroll[0]({ target: pane });
    assert.equal(pane.scrollTop, 320);

    // Mutation callback coalesces RAF + timer and restores top reset.
    pane.scrollTop = 0;
    observed[0].cb();
    observed[0].cb();
    assert.equal(rafs.length, 1);
    assert.equal(timers.length, 1);
    rafs.shift()();
    assert.equal(pane.scrollTop, 320);
});

test('storage.runtime.backend and storage.js enforce ordinary write intents, legacy knowledge fence, and queued saves', async () => {
    const ls = new Map();
    const localStorage = {
        getItem: (k) => (ls.has(k) ? ls.get(k) : null),
        setItem: (k, v) => ls.set(k, String(v)),
        removeItem: (k) => ls.delete(k),
    };
    const savedCalls = [];
    const mutations = [];
    const historyCalls = [];
    let rendered = 0;
    const windowObj = {
        __eveCoreStartupHold: false,
        IDBStore: {
            isAvailable: () => true,
            inspectSelectionStartup: async () => ({ ok: true }),
        },
        EveEditHistory: { recordDataMutation: (m) => historyCalls.push(m) },
    };
    const ctx = vm.createContext({
        window: windowObj,
        localStorage,
        location: { protocol: 'http:' },
        navigator: { locks: { request: async (_n, _o, fn) => fn({ name: _n }) } },
        console: { warn() {}, log() {}, error() {} },
        setTimeout,
        clearTimeout,
        Date,
        Map,
        Set,
        Promise,
    });
    loadFile(ctx, 'js/modules/core/storage.runtime.shared.js');
    loadFile(ctx, 'js/modules/core/storage.runtime.backend.js');
    const rt = ctx.window.EveStorageRuntime;
    const core = rt.coreStorage;
    core._idbKey = (k) => `core_${k}`;
    core._setStatus = () => {};
    core._writeLocalJson = (k, v) => ls.set(k, JSON.stringify(v));
    core.saveJson = async (key, val) => { savedCalls.push(key); return true; };
    windowObj.EveCoreStorage = core;

    // Ordinary write intent capture, validation, and retirement.
    const intent = rt.captureOrdinaryWriteIntent('core_eveV22Data');
    assert.equal(rt.isOrdinaryWriteIntentCurrent(intent, 'core_eveV22Data'), true);
    assert.equal(rt.isOrdinaryWriteIntentCurrent(intent, 'wrong'), false);
    assert.equal(await rt.withOrdinaryFallbackGuard(() => 'ran', intent, 'core_eveV22Data'), 'ran');
    rt.retireOrdinaryWriteIntents();
    assert.equal(rt.isOrdinaryWriteIntentCurrent(intent, 'core_eveV22Data'), false);

    // Legacy knowledge update succeeds before v3 fence, fails once v3 fence is set.
    ls.set('wikiEntries', JSON.stringify({ a: 1 }));
    assert.equal(await rt.updateLegacyKnowledge('wikiEntries', (cur) => ({ ...cur, b: 2 })), true);
    assert.deepEqual(JSON.parse(ls.get('wikiEntries')), { a: 1, b: 2 });
    ls.set('eve.modular.transaction.v3-seen', '1');
    assert.equal(await rt.updateLegacyKnowledge('wikiEntries', (cur) => ({ ...cur, c: 3 })), false);
    ls.delete('eve.modular.transaction.v3-seen');

    // Load storage.js helpers into the same context and verify clean marks, immediate save, and deep clone.
    let currentLinks = [{ id: 'l1' }];
    Object.assign(ctx, {
        config: { activeWorkspace: 'main' },
        getCoreStorage: () => core,
        buildCoreStateSnapshot: () => ({ links: currentLinks, bookmarkFolders: {}, quickPins: [], constellationDetachedChains: {} }),
        buildStateSignature: (s) => JSON.stringify(s),
        cloneCoreStateForDelta: (s) => JSON.parse(JSON.stringify(s)),
        cloneConfigForDelta: (c) => JSON.parse(JSON.stringify(c)),
        buildCoreDataDelta: (a, b) => ({ before: a?.links?.length || 0, after: b?.links?.length || 0 }),
        normalizeMutationSource: (s, fb) => s || fb,
        dispatchStateMutation: (src, detail) => mutations.push({ src, detail }),
        buildStateMutationMeta: (m, d) => ({ ...(m || {}), d }),
        renderDashboard: () => { rendered += 1; },
        updateSuggestions: () => {},
    });
    loadFile(ctx, 'js/modules/core/storage.js');

    ctx.markCoreStateClean();
    ctx.markConfigClean({ activeWorkspace: 'main' });
    currentLinks = [{ id: 'l1' }, { id: 'l2' }];
    const ok = await ctx.saveData({ immediate: true, source: 'unit-test' });
    assert.equal(ok, true);
    assert.equal(savedCalls.length, 4);
    assert.equal(historyCalls.length, 1);
    assert.equal(mutations.length, 1);
    assert.equal(rendered, 1);

    const srcObj = { nested: [1, { d: new Date(1000) }] };
    const detached = ctx.detachConfigForWrite(srcObj);
    assert.notEqual(detached, srcObj);
    assert.equal(detached.nested[1].d.getTime(), 1000);

    loadFile(ctx, 'js/modules/core/storage.delta.js');
    const captures = [];
    core.getThemeBootConfig = () => ({});
    windowObj.EveWorkspaceMetadataGuard = {
        capture: (snapshot, source) => captures.push([snapshot.activeWorkspace, source])
    };
    ctx.config.activeWorkspace = 'books';
    const pending = ctx.saveConfig({ immediate: true, cooperative: true });
    ctx.config.activeWorkspace = 'later';
    assert.equal(await pending, true);
    assert.deepEqual(captures, [['books', 'config-save']]);
    core.saveJson = async () => false;
    assert.equal(await ctx.saveConfig({ immediate: true, cooperative: true }), false);
    assert.equal(captures.length, 1);
});

test('sidebar.runtime.workspace and categories.move render workspace trees, guard drag drops, and schedule refreshes', () => {
    const renderedItems = [];
    const movedDrops = [];
    const mkNode = (tag) => ({
        tag,
        className: '',
        children: [],
        appendChild(c) { this.children.push(c); return c; },
    });
    const rtStub = {
        sharedReady: true,
        groupsReady: true,
        workspaceItemReady: true,
        buildGroupSection: (_ctx, grp) => ({ kind: 'group-el', id: grp.id }),
        createWorkspaceItemRenderer: () => (_ctx, ws, container) => {
            renderedItems.push(ws.id);
            container.appendChild({ kind: 'ws-el', id: ws.id });
        },
        _lastWorkspaceDragStartTime: 1000,
    };
    let now = 1500;
    const ctx = vm.createContext({
        window: { EveSidebarRuntime: rtStub },
        document: { createElement: (t) => mkNode(t) },
        Date: { now: () => now },
    });
    loadFile(ctx, 'js/modules/ui/sidebar.runtime.workspace.js');
    const rt = ctx.window.EveSidebarRuntime;

    const entries = [
        { kind: 'group', group: { id: 'g1' }, workspaces: [] },
        { kind: 'workspace', workspace: { id: 'w1' } },
    ];
    const sb = mkNode('aside');
    const sidebarCtx = {
        sb,
        shouldRenderWorkspace: () => true,
        getVisibleParentEntries: (pid) => (pid === '' ? entries : []),
        getRawParentEntries: () => entries,
        buildEntryOrderSlot: (meta) => ({ kind: 'slot', index: meta.entryIndex }),
        isWorkspaceEffectivelyInactive: (id) => id === 'inactive',
        moveWorkspaceToParentContext: (dragId, targetId) => { movedDrops.push([dragId, targetId]); return true; },
    };
    rt.renderRootTree(sidebarCtx);
    assert.equal(sb.children.length, 1);
    assert.equal(sb.children[0].children.length, 3); // 2 entries + tail block
    assert.deepEqual(renderedItems, ['w1']);

    // Instant buffered drop (<150ms) and self/inactive drops rejected; normal drop moves.
    rt._lastWorkspaceDragStartTime = 1450;
    assert.equal(rt.handleSidebarWorkspaceDrop(sidebarCtx, 'w1', 'w2'), false);
    rt._lastWorkspaceDragStartTime = 1000;
    assert.equal(rt.handleSidebarWorkspaceDrop(sidebarCtx, 'w1', 'w1'), false);
    assert.equal(rt.handleSidebarWorkspaceDrop(sidebarCtx, 'w1', 'inactive'), false);
    assert.equal(rt.handleSidebarWorkspaceDrop(sidebarCtx, 'w1', 'w2'), true);
    assert.deepEqual(movedDrops, [['w1', 'w2']]);

    // categories.move.js: cache invalidation, refresh scheduling, and library link sync.
    let cacheCleared = 0;
    let prefetchCleared = 0;
    let dashRendered = 0;
    let sidebarRendered = 0;
    let masonryCalls = 0;
    const syncedIds = [];
    const scheduled = [];
    let cardRemoved = false;
    const sourceCard = {
        parentNode: {},
        classList: { added: [], add(c) { this.added.push(c); } },
        remove() { cardRemoved = true; },
    };
    const catCtx = vm.createContext({
        window: {
            eveState: { config: { activeWorkspace: 'ws1' }, links: [{ id: '1' }] },
            EveDashboardCache: { clear: () => { cacheCleared += 1; } },
            EveDashboardPrefetch: { clearCache: () => { prefetchCleared += 1; } },
            scheduleDashboardMasonryLayout: () => { masonryCalls += 1; },
            EveLibrary: { ConnectionsAPI: { syncFromLinks: (ids) => { syncedIds.push(...ids); return { ok: true }; } } },
        },
        document: { getElementById: (id) => (id === 'dashboard-grid' ? {} : null) },
        normalizeCategoryWorkspaceId: (id) => String(id || 'main'),
        getCategoryLiveLinks: () => [{ id: '1' }],
        findCategoryCard: () => sourceCard,
        renderDashboard: () => { dashRendered += 1; },
        renderSidebar: () => { sidebarRendered += 1; },
        setTimeout: (fn, ms) => { scheduled.push({ fn, ms }); return scheduled.length; },
        console: { warn() {} },
        Date: { now: () => 10000 },
    });
    loadFile(catCtx, 'js/modules/core/categories.move.js');

    catCtx.invalidateCategoryCardMoveViewCaches();
    assert.equal(cacheCleared, 1);
    assert.equal(prefetchCleared, 1);

    catCtx.scheduleCategoryCardMoveRefresh('ws1', 'CatA', 'ws2', 'CatB', { movedLinkCount: 5 });
    assert.ok(catCtx.window.__eveSuppressFaviconRefreshUntil > 10000);
    // Run scheduled callbacks after mutation window expires.
    catCtx.Date.now = () => 50000;
    while (scheduled.length) scheduled.shift().fn();
    assert.equal(cardRemoved, true);
    assert.equal(masonryCalls, 1);
    assert.equal(sidebarRendered, 1);
    assert.equal(dashRendered, 1);

    catCtx.syncMovedCategoryLibraryLinks(['a', 'a', ' b ', ''], 'test', false);
    assert.deepEqual(syncedIds, ['a', 'b']);
});

test('category order retains the saved sequence and appends new bookmark and folder categories only in scope', () => {
    const orders = { a: ['Zines', 'Gone', 'Books', 'Zines'], b: ['Other'] };
    const eveState = {
        config: { categoryOrderByWorkspace: orders },
        links: ['Books', 'Zines', 'Clips'].map(category => ({ workspace: 'a', category })),
        bookmarkFolders: { 'a::Art': { nodes: [{ id: 'f' }] }, 'a::Empty': { nodes: [] } }
    };
    eveState.links.push({ workspace: 'b', category: 'Other' });
    const ctx = vm.createContext({ window: { eveState } });
    loadFile(ctx, 'js/modules/core/category-order.js');
    const order = ctx.window.EveCategoryOrder;
    const expected = ['Zines', 'Books', 'Art', 'Clips'];
    assert.deepEqual([...order.getOrder('a')], expected);
    assert.deepEqual(orders.a, ['Zines', 'Gone', 'Books', 'Zines']);
    const result = order.getOrder('a', { persist: true });
    assert.deepEqual([...result], expected);
    result.pop();
    assert.deepEqual([...orders.a], expected);
    assert.deepEqual(orders.b, ['Other']);
});

test('moving a card merges duplicates and saves the surviving bookmark IDs and scoped settings', () => {
    const config = {
        activeWorkspace: 'other',
        cardDescriptions: { 'a::Books': 'Reading list' },
        customOrder: { 'a::Books': ['move'], 'b::Shelf': ['keep'] }
    };
    const links = [
        { id: 'old', workspace: 'a', category: 'Books', title: 'Source', url: 'https://books.test/1' },
        { id: 'move', workspace: 'a', category: 'Books', title: 'Novel', url: 'https://books.test/2', folderId: 'f' },
        { id: 'keep', workspace: 'b', category: 'Shelf', title: 'Destination', url: 'https://books.test/1' },
        { id: 'other', workspace: 'other', category: 'Books', title: 'Source', url: 'https://books.test/1' }
    ];
    const saved = [], synced = [], unlinked = [];
    const ctx = vm.createContext({
        URL, setTimeout() {}, saveData: options => saved.push(options.meta),
        window: {
            eveState: { config, links },
            EveLibrary: { ConnectionsAPI: {
                syncFromLinks: ids => synced.push([...ids]),
                unlinkLink: id => unlinked.push(id)
            } }
        }
    });
    for (const name of ['features/bookmark-merge-heuristics.helpers', 'features/bookmark-merge-heuristics',
        'core/category-order', 'core/categories.shared', 'core/categories.move']) {
        loadFile(ctx, 'js/modules/' + name + '.js');
    }
    const move = ctx.window.moveCategoryCardToWorkspace;
    assert.equal(move('a', 'Books', 'b', { targetCategoryName: 'Shelf', requireConfirm: false }), true);
    assert.deepEqual(links.map(l => [l.id, l.workspace, l.category]), [
        ['move', 'b', 'Shelf'], ['keep', 'b', 'Shelf'], ['other', 'other', 'Books']
    ]);
    assert.equal(links[0].folderId, 'f');
    assert.equal(links[1].title, 'Destination');
    assert.deepEqual(unlinked, ['old']);
    assert.deepEqual(synced, [['keep', 'move']]);
    assert.equal(saved.length, 1);
    assert.deepEqual([...saved[0].mergedLinkIds], ['keep']);
    assert.deepEqual([...saved[0].dataDelta.removedLinkIds], ['old']);
    assert.deepEqual([...saved[0].dataDelta.linkIds], ['keep', 'move']);
    assert.deepEqual(config.cardDescriptions, { 'b::Shelf': 'Reading list' });
    assert.deepEqual([...config.customOrder['b::Shelf']], ['keep', 'move']);
});
