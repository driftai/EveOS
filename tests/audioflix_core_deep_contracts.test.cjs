const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const AF_DIR = 'js/modules/features/audioflix';

function loadFile(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

test('audioflix playback policy, piano taxonomy, group-tree UI, and internal queue enforce deterministic behavior', () => {
    const ls = new Map();
    const docListeners = {};
    let renders = 0;
    const state = {
        nativeBridgeEnabled: true,
        nativeOutputId: 'dev-1',
        nativeOutputLabel: 'Headphones',
        preferredSinkId: 'sink-1',
        preferredSinkLabel: 'Speakers',
        playbackPolicy: { sourcePreference: 'localized', spotifyMethod: 'managed', outputMode: 'global' },
        playbackScopePolicies: {
            'folder:ost': { sourcePreference: 'original', priority: 1 },
            'group:focus': { spotifyMethod: 'embed', priority: 5 },
            'nexus:card:main:anime::': { outputMode: 'custom', outputKind: 'browser', outputId: 'sink-2', outputLabel: 'Card Out', priority: 10 },
        },
        scopeBindings: [{ audioType: 'music', audioId: 'm1', scopeType: 'card', workspaceId: 'main', categoryName: 'Anime' }],
        musicGroupMap: { m1: ['Focus'] },
        music: [{ id: 'm1', type: 'music', folder: 'OST', localPath: '/local/a.mp3', localizations: [{ path: '/local/a.mp3' }] }],
        soundboard: [],
        activeFrontendMusicGroup: '',
    };
    const windowObj = {
        EveAudioflixState: {
            ensure: () => state,
            update: (patch) => Object.assign(state, patch),
            updateItem: (_t, id, patch) => {
                const hit = state.music.find((m) => m.id === id);
                if (hit) Object.assign(hit, patch);
            },
            setGroupParent: () => ({ ok: true }),
        },
        EveAudioflix: {
            render: () => { renders += 1; },
            queueConnection: { snapshot: () => ({ repeatOne: true }) },
        },
        EveAudioflixGroupTree: {
            parents: () => ({ Sub: 'Root' }),
            deepest: (_s, _t, g) => g,
            path: (_s, _t, g) => (g === 'Sub' ? ['Root', 'Sub'] : [g]),
        },
    };
    const ctx = vm.createContext({
        window: windowObj,
        document: { addEventListener: (t, fn) => { docListeners[t] = fn; } },
        localStorage: {
            getItem: (k) => (ls.has(k) ? ls.get(k) : null),
            setItem: (k, v) => ls.set(k, String(v)),
        },
    });

    loadFile(ctx, `${AF_DIR}/audioflix.state.schema.js`);
    loadFile(ctx, `${AF_DIR}/audioflix.playback.policy.js`);
    loadFile(ctx, `${AF_DIR}/audioflix.piano.frontend.taxonomy.js`);
    loadFile(ctx, `${AF_DIR}/audioflix.ui.group-tree.js`);
    loadFile(ctx, `${AF_DIR}/audioflix.audio.internal.queue.js`);

    // Playback policy resolution & configuration
    const pol = ctx.window.EveAudioflixPlaybackPolicy;
    assert.equal(pol.bindingKey({ scopeType: 'card', workspaceId: 'Main', categoryName: 'Anime' }), 'nexus:card:main:anime::');
    const resolved = pol.resolve(state.music[0]);
    assert.equal(resolved.outputId, 'sink-2');
    assert.equal(resolved.scopeKey, 'nexus:card:main:anime::');

    // Original preference strips localPath in prepareItem
    const prepared = pol.prepareItem(state.music[0], { activeScopeKey: 'folder:ost' });
    assert.equal(prepared.policy.sourcePreference, 'original');
    assert.equal('localPath' in prepared.item, false);
    assert.equal(prepared.item.localizations.length, 0);

    // Custom song override + configureGlobal/Scope/Song
    assert.ok(pol.configureGlobal({ sourcePreference: 'original' }));
    assert.ok(pol.configureScope('group:study', { spotifyMethod: 'embed' }));
    assert.equal(pol.configureScope('group:study', null), null);
    assert.ok(pol.configureSong('music', 'm1', { scopeMode: 'custom', spotifyMethod: 'embed' }));
    assert.equal(pol.resolve(state.music[0]).spotifyMethod, 'embed');

    // Piano frontend taxonomy
    const tax = ctx.window.EveAudioflixPianoTaxonomy;
    assert.deepEqual([...tax.list("['Classical', 'Jazz']")], ['Classical', 'Jazz']);
    const song = {
        identifiers: { genre: 'OST, Piano', tags: ['Calm'], custom: { piano_tab: 'MainTab', piano_folders_v1: '["F1"]', piano_groups_v1: '' } },
        automatic_identifiers: { tags: ['Solo', 'Calm'] },
    };
    assert.deepEqual([...tax.folders(song)], ['F1']);
    assert.deepEqual([...tax.groups(song)], ['MainTab']);
    assert.deepEqual([...tax.searchTerms(song)], ['F1', 'MainTab']);
    assert.deepEqual([...tax.classifiers(song)], ['OST', 'Piano', 'Calm', 'Solo']);
    assert.deepEqual([...tax.remove(tax.append('A, B', ['B', 'C']), 'B')], ['A', 'C']);

    // Group tree UI rendering + toggle persistence
    const gt = ctx.window.EveAudioflixGroupTreeUi;
    assert.equal(gt.isOpen('music', 'Root'), false);
    gt.toggle('music', 'Root');
    assert.equal(gt.isOpen('music', 'Root'), true);
    const selHtml = gt.renderSelector({
        type: 'music',
        entries: [
            { name: 'Root', depth: 0, members: ['m1'], path: ['Root'] },
            { name: 'Sub', depth: 1, members: ['m1'], path: ['Root', 'Sub'] },
            { name: 'Ungrouped', depth: 0, members: [] },
        ],
        filters: { pillTitle: (n) => `Filter ${n}`, pillClass: () => '' },
    });
    assert.match(selHtml, /data-af-action="toggle-group-branch"/);
    assert.match(selHtml, /Ungrouped/);
    assert.match(gt.renderTags({ type: 'music', groups: ['Sub'], state }), /is-nested/);
    docListeners.click({
        target: { closest: () => ({ dataset: { afType: 'music', afGroup: 'Root' } }) },
        preventDefault() {},
        stopPropagation() {},
    });
    assert.equal(gt.isOpen('music', 'Root'), false);
    assert.equal(renders, 1);

    // Internal queue DOM rendering & visibility gating
    const rowsEl = {
        innerHTML: '',
        childNodes: [],
        get childElementCount() { return this.innerHTML ? 2 : 0; },
        replaceChildren() { this.innerHTML = ''; this.childNodes = []; },
    };
    const queueBox = { hidden: true };
    const prevBtn = { disabled: false };
    const nextBtn = { disabled: false };
    const repeatBtn = { attrs: {}, textContent: '', setAttribute(k, v) { this.attrs[k] = v; } };
    const toolsEl = { hidden: false, toggleAttribute(_k, v) { this.hidden = v; } };
    const stage = {
        hidden: false,
        classList: { contains: () => false },
        querySelector: (sel) => ({
            '.audioflix-provider-queue-list': rowsEl,
            '.audioflix-provider-queue': queueBox,
            '[data-url-player-action="repeat-one"]': repeatBtn,
            '.audioflix-provider-tools': toolsEl,
            '[data-url-player-action="prev"]': prevBtn,
            '[data-url-player-action="next"]': nextBtn,
        }[sel] || null),
        querySelectorAll: () => [prevBtn, nextBtn],
    };
    const iq = ctx.window.EveAudioflixInternalQueue.create(() => stage);
    assert.equal(iq.setQueue([{ id: '1', title: '<One>' }, { id: '2', title: 'Two' }], 0), true);
    assert.match(rowsEl.innerHTML, /&lt;One&gt;/);
    assert.equal(prevBtn.disabled, true);
    assert.equal(nextBtn.disabled, false);
    assert.equal(repeatBtn.attrs['aria-pressed'], 'true');
    assert.equal(iq.refresh(), false); // signature unchanged -> no redundant DOM rewrite
    iq.reset();
});

test('core performance-monitor, workspace-helpers, and favicon-cache runtime uphold core contracts', async () => {
    let perfNow = 100;
    let observerCb = null;
    class FakePerformanceObserver {
        constructor(cb) { observerCb = cb; }
        observe() {}
    }
    const ctx = vm.createContext({
        window: {},
        performance: { now: () => perfNow },
        PerformanceObserver: FakePerformanceObserver,
        Date,
    });
    loadFile(ctx, 'js/modules/core/performance-monitor.js');
    loadFile(ctx, 'js/modules/core/workspace-helpers.js');

    // PerformanceMonitor
    const pm = ctx.window.EvePerformanceMonitor;
    const finish = pm.startOperation('render', { source: 'test', secretIgnored: 'nope' });
    perfNow = 145;
    finish({ linkCount: 12 });
    observerCb({ getEntries: () => [{ startTime: 10, duration: 85, name: 'self' }] });
    const stats = pm.getStats();
    assert.equal(stats.longTaskCount, 1);
    assert.equal(stats.worstLongTask.duration, 85);
    assert.equal(stats.operationsByName.render.maxMs, 45);
    assert.equal(stats.recentOperations[0].meta.linkCount, 12);
    assert.equal('secretIgnored' in stats.recentOperations[0].meta, false);
    observerCb({ getEntries: () => Array.from({ length: 80 }, () => ({ duration: 60, name: 'self' })) });
    assert.equal(pm.getStats().longTaskCount, 80);
    assert.equal(pm.getStats().worstLongTask.duration, 60);
    for (let i = 0; i < 160; i++) pm.recordOperation('refresh', 5, {});
    assert.equal(pm.getStats().operationsByName.render, undefined);
    assert.equal(pm.getStats().worstOperation.duration, 5);

    // WorkspaceHelpers
    const wh = ctx.window.EveWorkspaceHelpers;
    const tree = [
        { id: 'main', subTabs: [{ id: 'sub1', subTabs: [{ id: 'leaf1', subTabs: [] }] }] },
        { id: 'work', subTabs: [] },
    ];
    assert.equal(wh.findById(tree, 'LEAF1').id, 'leaf1');
    assert.equal(wh.findParent(tree, 'leaf1').id, 'sub1');
    assert.equal(wh.findParent(tree, 'main'), null);
    assert.equal(wh.getDepth(tree, 'leaf1'), 2);
    assert.equal(wh.getDepth(tree, 'missing'), -1);
    assert.deepEqual([...wh.flattenIds(tree)], ['main', 'sub1', 'leaf1', 'work']);
    assert.deepEqual([...wh.getDescendantIds(tree[0])], ['sub1', 'leaf1']);
    assert.equal(wh.addSubTab(tree, 'work', { id: 'wsub', subTabs: [] }), true);
    assert.equal(wh.findSiblingContext(tree, 'wsub').parent.id, 'work');
    const pruned = wh.removeById(tree, 'leaf1');
    assert.equal(wh.findById(pruned, 'leaf1'), null);
    assert.ok(wh.findById(tree, 'leaf1')); // original untouched

    // FaviconCache runtime
    const queued = [];
    const fetched = [];
    const domUpdates = [];
    const failures = new Set();
    let diskSaved = 0;
    const reads = [];
    const memoryCache = new Map();
    const diskCache = { 'disk.test': { dataUri: 'data:image/png;base64,DISK', ts: Date.now() } };
    const core = {
        TTL_MS: 86400000,
        MAX_MEMORY: 2,
        MAX_DOM_ICON_UPDATES_PER_FLUSH: 10,
        QUEUED_FETCH_BATCH: 4,
        QUEUED_FETCH_GAP_MS: 0,
        memoryCache,
        diskCache,
        failureCache: failures,
        queuedFetches: queued,
        diskLoaded: true,
        renderMissFetchBudget: 10,
        normalizeDomain: (d) => String(d || '').trim().toLowerCase(),
        isReservedTestDomain: (d) => d.endsWith('.invalid'),
        isReservedIconUrl: () => false,
        getDomainFromUrl: (u) => new URL(u).hostname,
        isLocalContext: () => false,
        canFetchRemoteFavicons: () => true,
        getCachedIcon: (k) => { reads.push(k); return memoryCache.get(k) || ''; },
        isFailureCoolingDown: (k) => failures.has(k),
        markFailure: (k) => failures.add(k),
        getPlaceholderFavicon: (k) => `data:image/svg+xml,${k}`,
        getFallbackSrc: (k) => `data:image/svg+xml,fb:${k}`,
        isStartupPaintActive: () => false,
        shouldDeferRenderMissFetch: () => false,
        scheduleDomIconUpdate: (k, uri) => domUpdates.push([k, uri]),
        queueFetch: (k, sz, reason) => queued.push([k, sz, reason]),
        fetchFaviconDataUri: async (key) => {
            fetched.push(key);
            return key === 'fresh.test' ? 'data:image/png;base64,FRESH' : '';
        },
        buildRemoteUrls: () => [],
        buildRemoteUrl: (k) => `https://icons.test/${k}`,
        loadDiskCache: async () => {},
        saveDiskCache: () => { diskSaved += 1; },
        isUsableCachedIcon: (u) => String(u || '').startsWith('data:'),
        delay: async () => {},
    };
    const favCtx = vm.createContext({
        window: { EveFaviconCacheCore: core },
        document: { querySelectorAll: () => [] },
        Date,
        Map,
        Set,
        URL,
    });
    loadFile(favCtx, 'js/modules/features/favicon-cache.runtime.js');
    const fc = favCtx.window.EveFaviconCache;

    assert.equal(fc.get('miss.test'), '');
    assert.equal(queued[0][0], 'miss.test');
    assert.match(fc.getSrc('render.test', 32), /fb:render\.test/);
    assert.equal(await fc.fetchAndCache('bad.invalid'), '');
    assert.equal(failures.has('bad.invalid'), true);
    assert.equal(await fc.fetchAndCache('disk.test'), 'data:image/png;base64,DISK');
    const results = await Promise.all([fc.fetchAndCache(' Fresh.TEST '), fc.fetchAndCache('fresh.test')]);
    assert.deepEqual(results, ['data:image/png;base64,FRESH', 'data:image/png;base64,FRESH']);
    assert.equal(await fc.fetchAndCache('fresh.test'), 'data:image/png;base64,FRESH');
    assert.deepEqual(fetched, ['fresh.test']);
    assert.equal(diskSaved, 1);
    assert.equal(fc.get('fresh.test'), 'data:image/png;base64,FRESH');
    assert.ok(domUpdates.length >= 2);

    assert.equal(await fc.fetchAndCache('offline.test'), '');
    assert.equal(await fc.fetchAndCache('OFFLINE.TEST'), '');
    assert.deepEqual(fetched, ['fresh.test', 'offline.test']);
    failures.delete('offline.test'); // The provider cooldown has elapsed.
    assert.equal(await fc.fetchAndCache('offline.test'), '');
    assert.deepEqual(fetched, ['fresh.test', 'offline.test', 'offline.test']);
    queued.length = 0;
    const images = ['fresh.test', 'unknown.test', ' Unknown.TEST ', 'last.test'].map(faviconDomain => ({
        dataset: { faviconDomain, fallbackApplied: '1' }, style: { display: 'none' }, src: ''
    }));
    const root = Object.assign(images[0], {
        matches: selector => selector.includes('data-fallback-applied'),
        querySelectorAll: () => images.slice(1)
    });
    const refreshed = await fc.refreshRendered({ root, fallbackOnly: true, force: true, maxFetch: 1 });
    assert.deepEqual({ ...refreshed }, { updated: 4, queued: 1, scanned: 4, total: 4 });
    assert.equal(root.src, 'data:image/png;base64,FRESH');
    assert.equal(root.dataset.fallbackApplied, '');
    assert.ok(images.every(i => i.style.display === ''));
    assert.equal(images[1].src, 'data:image/svg+xml,fb:unknown.test');
    assert.deepEqual(queued, [['unknown.test', 32, 'forced-refresh']]);

    const timers = [];
    favCtx.setTimeout = (fn, ms) => timers.push({ fn, ms });
    favCtx.window.getLiveLinks = () => [{ url: 'https://later.test' }, { url: 'https://custom.test', icon: 'own' }];
    async function warmupReads(count) {
        reads.length = fetched.length = 0;
        failures.clear();
        core.warmupScheduled = false;
        favCtx.document.querySelectorAll = () => Array.from({ length: count }, (_, i) => ({
            dataset: { faviconDomain: i % 2 ? ' Visible.TEST ' : 'visible.test' }
        }));
        fc.warmup({ maxUncached: 12, delayMs: 1 });
        fc.warmup({ maxUncached: 12 });
        assert.equal(timers.length, 1);
        const { fn, ms } = timers.shift();
        assert.equal(ms, 1500);
        await fn();
        assert.deepEqual(fetched, ['visible.test', 'later.test']);
        return reads.length;
    }
    // Duplicate bookmarks must not multiply cache reads, even before the first fetch completes.
    const single = await warmupReads(1);
    assert.ok(single > 0);
    assert.equal(await warmupReads(500), single);
});
