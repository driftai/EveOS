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

test('data-transfer export folder paths and export utils resolve, persist, and compose helpers', async () => {
    const toasts = [];
    let configSaved = 0;
    const appConfig = { modularLayerPath: 'D:/Existing' };
    const inputEl = { value: '' };
    let pickResult = { ok: true, canceled: false, path: 'D:/PickedPack' };

    const windowObj = {
        EveDataStore: { ModularSync: { pickFolderPath: async () => pickResult } },
        EveDataTransfer: {
            getDataStore: () => ({}),
            persistRestoredState: () => {},
            remapWorkspaceStateForRestore: () => {},
            refreshWorkspaceBackupList: () => 'ws',
            refreshCardBackupList: () => 'card',
            getAppConfig: () => appConfig,
            getAppLinks: () => [{ id: '1' }],
            ExportModules: {
                createNamingHelpers: () => ({ sanitizeName: (s) => s.trim() }),
                createLibraryHelpers: ({ getAppLinks }) => ({ countLinks: () => getAppLinks().length }),
                createZipWriter: () => ({ write() {} }),
            },
        },
    };
    const ctx = vm.createContext({
        window: windowObj,
        JSZip: function FakeZip() {},
        showToast: (msg, type) => toasts.push({ msg, type }),
        saveConfig: () => { configSaved += 1; },
        console: { warn() {} },
    });
    loadFile(ctx, 'js/modules/features/data-transfer/data-transfer.shared.js');
    loadFile(ctx, 'js/modules/features/data-transfer/data-transfer.export.folder.paths.js');
    loadFile(ctx, 'js/modules/features/data-transfer/data-transfer.export.folder.backups.helpers.js');
    loadFile(ctx, 'js/modules/features/data-transfer/data-transfer.export.utils.js');

    assert.equal(ctx.window.EveDataTransfer.sharedReady, true);
    assert.equal(typeof ctx.window.refreshWorkspaceBackupList, 'function');
    assert.equal(ctx.window.EveDataTransfer.exportUtilsReady, true);
    assert.equal(ctx.window.EveDataTransfer.sanitizeName(' hi '), 'hi');
    assert.equal(ctx.window.EveDataTransfer.countLinks(), 1);

    const bh = ctx.window.EveDataTransfer.ExportModules.createFolderBackupSharedHelpers({
        sortLinksForExport: (list) => list,
        sanitizePathSegment: (s) => s,
    });
    assert.equal(bh.canUseZip(), true);
    assert.equal(await bh.ensureZipReady(), true);
    assert.deepEqual(JSON.parse(JSON.stringify(bh.parseScopedCategoryKey('ws1::Anime'))), { workspaceId: 'ws1', categoryName: 'Anime' });
    const cards = bh.buildWorkspaceCardEntries('ws1', [{ id: '1', category: 'Beta' }], { 'ws1::Alpha': {} }, { 'ws2::Other': {} });
    assert.deepEqual(Array.from(cards, ([name]) => name), ['Alpha', 'Beta']);
    let removed = '';
    await bh.cleanupPartialFolder({ removeEntry: async (n) => { removed = n; } }, 'partial-1');
    assert.equal(removed, 'partial-1');

    const fp = ctx.window.EveDataTransfer.ExportModules.createFolderPathHelpers({
        getAppConfig: () => appConfig,
        getLayerPathInput: () => inputEl,
    });
    assert.equal(fp.getLayerDestinationPath(), 'D:/Existing');
    assert.equal(await fp.requireLayerDestinationPath(), 'D:/PickedPack');
    assert.equal(inputEl.value, 'D:/PickedPack');
    assert.equal(appConfig.modularLayerPath, 'D:/PickedPack');
    assert.equal(configSaved, 1);

    pickResult = { ok: true, canceled: true };
    assert.equal(await fp.requireLayerDestinationPath(), '');
    assert.equal(toasts.at(-1).type, 'info');

    // Without picker, falls back to configured/input path or warns when empty.
    windowObj.EveDataStore.ModularSync.pickFolderPath = null;
    assert.equal(await fp.requireLayerDestinationPath(), 'D:/PickedPack');
    inputEl.value = '  D:/Manual Backup  ';
    assert.equal(await fp.requireLayerDestinationPath(), 'D:/Manual Backup');
    inputEl.value = '';
    appConfig.modularLayerPath = '';
    assert.equal(await fp.requireLayerDestinationPath(), '');
    assert.equal(toasts.at(-1).type, 'warning');
});

test('data-state capture clone and detached-card-intent guard snapshots and card-only diff invariants', () => {
    const windowObj = {
        eveState: {
            links: [{ id: 'l1', workspace: 'main', category: 'Manga' }],
            config: { activeWorkspace: 'main', audioflix: { music: [{ id: 'm1' }] } },
            bookmarkFolders: { main: [{ id: 'f1' }] },
            quickPins: ['l1'],
        },
        EveLibrary: {
            State: { getAllLibraries: () => ({ 'main::Manga': { entries: [{ id: 'e1' }] } }) },
            ConnectionsAPI: { getAll: () => [{ id: 'c1', linkId: 'l1', libraryEntryId: 'e1' }] },
        },
        EveAudioflixState: { durableSnapshot: (af) => ({ durable: true, count: af.music.length }) },
    };
    const ctx = vm.createContext({ window: windowObj });
    loadFile(ctx, 'js/modules/features/data-state/data-state.capture.clone.js');
    loadFile(ctx, 'js/modules/features/data-state/data-state.detached-card-intent.js');

    const clone = ctx.window.EveDataStore.CaptureModules.createCaptureCloneHelpers();
    const cfg = clone.cloneConfig();
    assert.equal(cfg.activeWorkspace, 'main');
    assert.equal('audioflix' in cfg, false);
    assert.deepEqual(JSON.parse(JSON.stringify(clone.cloneAudioflix())), { durable: true, count: 1 });
    assert.equal(clone.cloneLinks().length, 1);
    assert.equal(clone.cloneConnections().length, 1);
    assert.equal(clone.normalizeKnowledgeContextKey('My Anime'), 'my_anime');
    assert.equal(clone.normalizeKnowledgeContextKey(''), '__global__');

    // Detached card intent verification
    const dci = ctx.window.EveDataStore._detachedCardIntent;
    const wire = (v) => JSON.stringify(v);
    const makeState = (title, extraOutside = 'same') => ({
        bookmarks: {
            config: { workspaces: [{ id: 'main', subTabs: [] }], extraOutside },
            links: [
                { id: 'l1', workspace: 'main', category: 'Manga', title },
                { id: 'l2', workspace: 'main', category: 'Other', title: 'Keep' },
            ],
        },
        library: {
            categories: {
                'main::Manga': { entries: [{ id: 'e1', title }] },
                'main::Other': { entries: [{ id: 'e2', title: 'Keep' }] },
            },
            connections: [
                { id: 'c1', linkId: 'l1', libraryEntryId: 'e1', workspace: 'main', categoryName: 'Manga', note: title },
                { id: 'c2', linkId: 'l2', libraryEntryId: 'e2', workspace: 'main', categoryName: 'Other' },
            ],
        },
    });
    const intent = { workspaceId: 'main', categoryName: 'Manga' };
    const owners = ['eveLibraryConnections', 'eveLibraryData', 'eveV22Data'];
    assert.equal(dci.cardIntentShape(intent), true);
    assert.equal(dci.cardIntentShape({ workspaceId: 'a:b', categoryName: 'c' }), false);
    assert.equal(dci.verifyCardIntent(intent, makeState('Before'), makeState('After'), owners, wire), true);
    assert.equal(dci.verifyCardIntent(intent, makeState('Before'), makeState('After', 'mutated'), owners, wire), false);
    assert.equal(dci.verifyCardIntent(intent, makeState('Before'), makeState('After'), ['eveV22Config'], wire), false);
});

test('search-advanced hydration-memory, api, and navigation handle rendering, fetch errors, and routing', async () => {
    const timers = [];
    const openedMaps = [];
    let focusedLink = '';
    let fetchOk = true;
    const cfg = { viewMode: 'grid', groupOverviewId: 'g1' };
    const ctx = vm.createContext({
        window: {
            EveOS: { SearchAdvanced: { State: { buildUrl: (q) => `https://api.test/q=${q}` } } },
            openBookmarkFocusModal: (id) => { focusedLink = id; return true; },
            EveQuickPins: { _main: { activateCardTarget: () => true } },
            EveConstellationMap: {
                openFolderMap: (...a) => openedMaps.push(['folder', ...a]),
                openCardMap: (...a) => openedMaps.push(['card', ...a]),
                openWorkspaceMap: (...a) => openedMaps.push(['ws', ...a]),
            },
            UnidexView: { resetSelection() {}, switchWorkspaceTab() {}, selectCategory() {} },
            setTimeout: (fn) => { timers.push(fn); return timers.length; },
        },
        config: cfg,
        saveConfig() {},
        renderDashboard() {},
        fetch: async () => ({
            ok: fetchOk,
            status: fetchOk ? 200 : 503,
            statusText: 'Unavailable',
            json: async () => (fetchOk ? { items: [1] } : { error: { message: 'Down' } }),
        }),
    });
    loadFile(ctx, 'js/modules/features/search-advanced/sa-debug-view.hydration-memory.js');
    loadFile(ctx, 'js/modules/features/search-advanced/sa-api.js');
    loadFile(ctx, 'js/modules/features/search-advanced/sa-navigation.js');
    const dbg = ctx.window.EveOS.SearchAdvanced.DebugHydrationMemory;

    assert.equal(dbg.renderPerfRows(null), '');
    const perfHtml = dbg.renderPerfRows({
        enabled: true,
        mode: 'smart',
        hotWorkspaces: [{ id: 'w1' }],
        hotCards: [{ workspaceId: 'w1', categoryName: 'Manga' }],
        session: { usedCards: 3, usedLinks: 120, idleHydrationMs: 14.26 },
    });
    assert.match(perfHtml, /smart · hot tabs 1 · hot cards 1/);
    assert.match(perfHtml, /3 cards \/ 120 links · 14\.3 ms/);

    const places = dbg.renderFrequentPlaces({
        hotWorkspaces: [{ name: 'Main', score: 9 }],
        hotCards: [{ workspaceId: 'main', categoryName: 'Anime', score: 5 }],
        lastDecision: { reason: '<idle>', workspaceId: 'main', categoryName: 'Anime' },
    }, (rows) => rows.map(([a, b]) => `${a}=${b}`).join(';'));
    assert.match(places, /Main=9 heat/);
    assert.match(places, /&lt;idle&gt;/);

    // sa-api
    const apiRes = await ctx.window.EveOS.SearchAdvanced.Api.runSearch('berserk', {});
    assert.equal(apiRes.items[0], 1);
    fetchOk = false;
    await assert.rejects(() => ctx.window.EveOS.SearchAdvanced.Api.runSearch('berserk', {}), /API Error \(503\): Down/);

    // sa-navigation
    const nav = ctx.window.EveOS.SearchAdvanced.Navigation;
    assert.equal(nav.goToPath({ path: { workspaceId: 'main', categoryName: 'Anime', linkId: 'L1' } }, { focusBookmark: true }), true);
    timers.shift()();
    assert.equal(focusedLink, 'L1');
    assert.equal(nav.openInUnidex({ path: { workspaceId: 'main', categoryName: 'Anime' } }), true);
    assert.equal(cfg.viewMode, 'unidex');
    while (timers.length) timers.shift()();
    assert.equal(nav.openMap({ path: { workspaceId: 'main', categoryName: 'Anime', folderId: 'f1', folderLabel: 'F' } }), true);
    assert.equal(nav.openMap({ path: { workspaceId: 'main', categoryName: 'Anime' } }), true);
    assert.equal(nav.openMap({ path: { workspaceId: 'main' } }), true);
    assert.equal(openedMaps.length, 3);
    assert.equal(nav.describePath({ workspaceLabel: 'Main', categoryName: 'Anime', folderLabel: 'Top' }), 'Main > Anime > Top');
    const prov = nav.describeProvenance({
        path: { pathLabel: 'Main > Anime', ambiguousWorkspace: true, workspaceLabel: 'Main' },
        provenance: { kind: 'bookmark', linkId: 'L1', done: true, tags: ['fav'] },
    });
    assert.ok(prov.some((l) => l.includes('Bookmark ID: L1')));
});

test('scraper event-bus, search-coordinator cache, cpt-manager, browser-emulator proxies, and rp-proxy behave reliably', async () => {
    const ls = new Map([
        ['wikiCacheStore', JSON.stringify({ entryResults: { 'wiki.test': { naruto: { ok: 1 } } } })],
        ['wikiDataStore', JSON.stringify({ searchResults: { 'fandom.test': { bleach: { ok: 1 } } } })],
    ]);
    const localStorage = { getItem: (k) => (ls.has(k) ? ls.get(k) : null) };
    const registered = [];
    const windowObj = {
        ModuleRegistry: { register: (name) => registered.push(name) },
        BrowserEmulator: {},
        CPTTester: {
            testProxy: async (u) => (u.includes('good') ? { working: true, responseTime: 42 } : u.includes('throw') ? (() => { throw new Error('boom'); })() : { working: false, error: '502' }),
            testGoogleAccess: async (u) => ({ accessible: u.includes('good'), error: u.includes('good') ? '' : 'blocked' }),
        },
        CacheManager: {
            wikiCacheStore: { entryResults: { 'live.test': { 'one piece': { ok: 1 }, lastUpdate: 1 } } },
            wikiDataStore: { searchResults: { 'live2.test': { 'chainsaw man': { ok: 1 } } } },
        },
    };
    const ctx = vm.createContext({
        window: windowObj,
        CacheManager: windowObj.CacheManager,
        CPTTester: windowObj.CPTTester,
        localStorage,
        Date,
        Proxy,
        console: { log() {}, warn() {}, error() {} },
    });

    loadFile(ctx, 'js/modules/features/scraper/utils/event-bus.js');
    loadFile(ctx, 'js/modules/features/scraper/features/search-manager/search-coordinator-components/sc-cache.js');
    loadFile(ctx, 'js/modules/features/scraper/utils/cors-proxy-tester-components/cpt-manager.js');
    loadFile(ctx, 'js/modules/features/scraper/utils/browser-emulator/be-proxy-manager.js');
    loadFile(ctx, 'js/modules/features/scraper/core/registry-protection-components/rp-proxy.js');

    // EventBus pub/sub, error isolation, aliases, off/unsubscribe
    const bus = ctx.window.EventBus;
    assert.equal(bus._initialized, true);
    assert.ok(registered.includes('EventBus'));
    const seen = [];
    const handler = (d) => seen.push(d);
    bus.on('scrape:done', () => { throw new Error('bad listener'); });
    bus.on('scrape:done', handler);
    bus.emit('scrape:done', 7);
    assert.deepEqual(seen, [7]);
    bus.off('scrape:done', handler);
    bus.emit('scrape:done', 8);
    assert.deepEqual(seen, [7]);

    // SearchCoordinatorCache memory + localStorage fallback
    const sc = ctx.window.SearchCoordinatorCache;
    sc.init();
    assert.equal(sc.isEffectivelyCached('live.test', 'One Piece Chapter 1'), true);
    assert.equal(sc.isEffectivelyCached('live2.test', 'chainsaw man'), true);
    assert.equal(sc.isEffectivelyCached('wiki.test', 'Naruto'), true);
    assert.equal(sc.isEffectivelyCached('fandom.test', 'Bleach'), true);
    assert.equal(sc.isEffectivelyCached('none.test', 'Unknown'), false);

    // CPTManager
    const cpt = ctx.window.CPTManager;
    const tested = await cpt.testAllProxies([{ url: 'https://good.proxy' }, 'https://bad.proxy', 'https://throw.proxy']);
    assert.equal(tested.length, 3);
    assert.equal(cpt.getStatus().workingProxiesCount, 1);
    const gRes = await cpt.testGoogleAccessForProxies(['https://good.proxy', 'https://bad.proxy']);
    assert.equal(gRes.filter((r) => r.accessible).length, 1);
    assert.equal(cpt.getStatus().googleCapableProxiesCount, 1);

    // BrowserEmulator proxy prioritization keeps local:// fallbacks last
    const be = ctx.window.BrowserEmulator;
    const chosen = 'https://api.allorigins.win/raw?url=';
    be._proxyStats.successful.push(chosen);
    be._prioritizeSuccessfulProxies();
    const list = be.getAvailableProxies();
    assert.equal(list[0], chosen);
    assert.ok(list.at(-1).startsWith('local://'));

    // RPProxy handler delegates, isolates errors, and falls back on deep recursion
    const inner = {
        _modules: {},
        ping: (x) => x * 2,
        boom: () => { throw new Error('inner fail'); },
        register: (name, inst) => ({ name, inst }),
    };
    const wrapped = new Proxy({ _inner: inner, _registering: false }, ctx.window.RPProxy.createProxyHandler());
    assert.equal(wrapped.ping(21), 42);
    assert.equal(wrapped.boom(), null);
    wrapped.customProp = 'ok';
    assert.equal(inner.customProp, 'ok');
    ctx.window._registryMethodCalls = { register: 5 };
    const directMod = wrapped.register('DemoMod', { version: '2.0.0', _initialized: true });
    assert.equal(directMod.version, '2.0.0');
    assert.equal(inner._modules.DemoMod.initialized, true);
});
