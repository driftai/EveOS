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

test('Library connection writes respect the mirror guard and linked edits persist derived ratings', async () => {
    const dir = 'js/modules/features/library/';
    const writes = [], saves = [], events = [];
    const link = { id: 'b', title: 'New', workspace: 'main', category: 'Books' };
    const entry = { id: 'e', title: 'Old' };
    const ctx = vm.createContext({
        CustomEvent, dispatchEvent: event => events.push(event),
        eveState: { links: [link] },
        localStorage: { getItem: () => null, setItem: (key, value) => writes.push([key, JSON.parse(value)]) },
        EveStorageRuntime: { withOrdinaryLocalMirrorGuard: async () => false }
    });
    ctx.window = ctx;
    loadFile(ctx, dir + 'library-connections-components/lc-state.js');
    loadFile(ctx, dir + 'library-connections-components/lc-actions.sync.js');
    const lib = ctx.EveLibrary, core = lib.ConnectionsCore;
    Object.assign(core, {
        promoteLink() {}, saveLinks() {},
        findEntryByConnection: () => ({ categoryName: 'Books', entry })
    }, lib.ConnectionsCoreModules.createActionsSync(core));
    lib.Ratings = { applyDerivedRatings(row) { row.derivedRatings = { score: row.rating * 2 }; } };
    lib.Storage = { saveLibrary() { saves.push({ ...entry }); } };
    loadFile(ctx, dir + 'library-connections.core.js');
    const api = lib.ConnectionsAPI;
    const connections = [{ linkId: 'b', libraryEntryId: 'e', workspace: 'main', categoryName: 'Books' }];
    assert.equal(await api.setAll(connections, { immediate: true }), false);
    assert.deepEqual(writes, []);
    ctx.EveStorageRuntime.withOrdinaryLocalMirrorGuard = write => write();
    assert.equal(await api.saveConnections({ immediate: true }), true);
    assert.deepEqual(writes, [['eveLibraryConnections', connections]]);

    assert.deepEqual({ ...api.syncFromLinks(['b', 'b', 'missing']) }, { ok: true, checked: 2, changed: 1, moved: 0 });
    assert.equal(saves[0].title, 'New');
    assert.equal(api.syncFromLinks(['b']).changed, 0);
    assert.equal(saves.length, 1);
    assert.equal(api.updateLinkedEntry('b', { title: 'Edited', rating: 4 }), true);
    assert.deepEqual(saves[1].derivedRatings, { score: 8 });
    assert.equal(link.title, 'Edited');
    assert.equal(events.filter(event => event.type === 'eve:library-link-updated').at(-1).detail.entry.title, 'Edited');
});

test('api-search cache storage/query, orchestrator helpers, mangaupdates, openlibrary, and display mappers work end-to-end', async () => {
    const ls = new Map();
    const localStorage = {
        getItem: (k) => (ls.has(k) ? ls.get(k) : null),
        setItem: (k, v) => ls.set(k, String(v)),
        removeItem: (k) => ls.delete(k),
    };
    const refreshed = [];
    const windowObj = {
        currentCategoryCtx: 'Anime',
        WikiManager: {
            refreshCacheStores: () => refreshed.push('cache'),
            renderWikiEntryList: () => refreshed.push('wiki'),
            renderFandomDomainList: () => refreshed.push('fandom'),
        },
        EveOS: {
            API: {
                Core: {
                    OPENLIBRARY_API: 'https://openlibrary.org/search.json',
                    fetchWithFallback: async () => ({ docs: [{ key: '/works/OL1W', title: 'Dune' }] }),
                },
                Manager: {
                    renderUnidexPanelUI: () => refreshed.push('unidex'),
                    renderScraperPanelUI: () => refreshed.push('scraper'),
                    refreshSearchUnidexPool: () => refreshed.push('pool'),
                },
                DisplayInternals: {
                    toArray: (v) => (Array.isArray(v) ? v : []),
                    uniqStrings: (arr) => [...new Set((arr || []).filter(Boolean))],
                    cleanText: (v, n) => String(v || '').replace(/<[^>]+>/g, '').trim().slice(0, n),
                    formatStatus: (v) => String(v || '').toLowerCase(),
                    formatDateParts: (d) => (d?.year ? `${d.year}-${d.month || 1}-${d.day || 1}` : ''),
                    formatSeason: (s, y) => (s && y ? `${s} ${y}` : ''),
                    limitList: (arr, max) => (arr || []).filter(Boolean).slice(0, max),
                    extractYear: (s) => (String(s || '').match(/\d{4}/)?.[0] || ''),
                    pickLocalizedText: (o) => (typeof o === 'string' ? o : (o?.en || Object.values(o || {})[0] || '')),
                    parseMangaDexLink: (k, v) => ({ site: k, url: `https://${k}.test/${v}` }),
                },
            },
        },
    };
    const ctx = vm.createContext({
        window: windowObj,
        document: {
            getElementById: (id) => (id === 'searchInput' ? { value: 'berserk' } : { innerHTML: '<div>x</div>', dataset: { providerKey: 'anilist' } }),
        },
        localStorage,
        fetch: async () => ({ ok: true, json: async () => ({ summary: { average: 4.7 } }) }),
        URL,
        Date,
        console: { log() {}, warn() {}, error() {} },
    });

    loadFile(ctx, 'js/modules/features/api-search/api-cache.shared.js');
    loadFile(ctx, 'js/modules/features/api-search/api-cache.storage.js');
    loadFile(ctx, 'js/modules/features/api-search/api-cache.query.js');
    loadFile(ctx, 'js/modules/features/api-search/components/api-manager-orchestrator.shared.js');
    loadFile(ctx, 'js/modules/features/api-search/mangaupdates.shared.js');
    loadFile(ctx, 'js/modules/features/api-search/openlibrary.js');
    loadFile(ctx, 'js/modules/features/api-search/display-anilist.js');
    loadFile(ctx, 'js/modules/features/api-search/display-tvmaze.js');
    loadFile(ctx, 'js/modules/features/api-search/display-mangadex.js');
    loadFile(ctx, 'js/modules/features/api-search/display-wlnupdates.js');

    // Cache storage + query lifecycle
    const rt = ctx.window.EveOS.API.CacheRuntime;
    await rt.savePrefs({ liveResults: true, hybridSearch: false, openMode: 'newtab', ttlMs: 60000 }, 'Anime');
    const prefs = await rt.loadPrefs('Anime');
    assert.equal(prefs.liveResults, true);
    assert.equal(prefs.hybridResults, false);
    assert.equal(prefs.openMode, 'newtab');

    const stored = await rt.storeQueryEntry('Berserk', {
        tvmaze: [{ show: { name: 'Berserk 1997', summary: 'Dark fantasy' } }],
    }, 'Anime');
    assert.equal(stored.key, 'berserk');
    assert.equal((await rt.getQueryEntry('Berserk', 'Anime')).query, 'Berserk');
    assert.equal((await rt.touchQueryEntry('Berserk', 'Anime')).key, 'berserk');
    const poolHit = await rt.findCachedSourceMatches('dark fantasy', 'Anime', 'tvmaze');
    assert.equal(poolHit.summary.totalResults, 1);
    assert.equal((await rt.listQueryEntries('Anime')).length, 1);
    assert.equal(await rt.deleteQueryEntry('Berserk', 'Anime'), true);
    assert.equal(await rt.getQueryEntry('Berserk', 'Anime'), null);

    // Orchestrator shared helpers
    const si = ctx.window.EveOS.API.SearchInternals;
    si.countResults = (sources) => Object.values(sources || {}).reduce((acc, v) => acc + (Array.isArray(v) ? v.length : 0), 0);
    si.normalizeSourceIdentity = (v) => String(v || '').trim().toLowerCase();
    si.summarizeApiGroupProviders = () => ({ anilist: 1 });
    si.getProviderLabel = (k) => k.toUpperCase();
    si.isProviderSource = (k) => k === 'anilist';
    ctx.window.EveOS.API.Cache = { listQueries: async () => [{ query: 'Berserk', summary: { perSource: { anilist: 2 } } }] };
    assert.equal(si.isShallowApiCache({ sources: {} }), true);
    assert.equal(si.isShallowApiCache({ sources: { a: [1] } }), false);
    assert.equal(si.matchesGroupFilter({ title: 'Berserk', aliases: ['Guts'] }, 'guts'), true);
    assert.equal(si.matchesGroupFilter({ title: 'Berserk' }, 'naruto'), false);
    assert.equal((await si.getLatestCachedQuery('Anime', 'anilist')).query, 'Berserk');
    si.notifyScraperStatusUpdate();
    assert.ok(refreshed.includes('unidex') && refreshed.includes('pool'));

    // MangaUpdates shared + OpenLibrary
    const mu = ctx.window.EveOS.API._mangaupdatesShared;
    assert.equal(mu.normalizeText('  a   b '), 'a b');
    assert.equal(mu.normalizeUrl('/series/123'), 'https://www.mangaupdates.com/series/123');
    assert.deepEqual([...mu.uniqueStrings(['A', 'a', 'B', ''])], ['A', 'B']);
    assert.equal(mu.dedupeByName([{ name: 'Miura' }, { name: 'miura' }], 'name').length, 1);
    assert.equal(mu.parseUserRating({ textContent: 'Average: 9.2 / 10 Bayesian Average: 9.0 / 10 (500 votes)' }).average_rating, '9.2');
    assert.equal(mu.shouldFetchHtmlDetails({ rank: 1 }), true);

    const ol = await ctx.window.EveOS.API.OpenLibrary.searchOpenLibrary('Dune');
    assert.equal(ol.docs[0]._ratingsAverage, 4.7);

    // Display mappers: AniList, TVmaze, MangaDex, WlnUpdates
    const di = ctx.window.EveOS.API.DisplayInternals;
    const ani = di.getAniListMeta({
        id: 1, type: 'MANGA', title: { english: 'Berserk', native: 'ベルセルク' },
        staff: { edges: [{ role: 'Story & Art', node: { name: { full: 'Kentaro Miura' }, primaryOccupations: ['Mangaka'] } }] },
        rankings: [{ rank: 12 }, { rank: 3 }], tags: [{ name: 'Dark', rank: 95, isMediaSpoiler: false }, { name: 'Twist', isMediaSpoiler: true }],
        averageScore: 94, startDate: { year: 1989 },
    });
    assert.equal(ani.rank, 3);
    assert.equal(ani.author, 'Kentaro Miura');
    assert.deepEqual([...ani.tags], ['Dark']);

    const tv = di.getTVmazeMeta({ show: { name: 'Arcane', summary: '<p>Piltover</p>', premiered: '2021-11-06', rating: { average: 9.1 }, network: { name: 'Netflix', country: { code: 'US' } }, runtime: 40 } });
    assert.equal(tv.year, '2021');
    assert.equal(tv.duration, '40m');

    const md = di.getMangaDexMeta({
        id: 'md1', attributes: { title: { en: 'Vagabond' }, status: 'hiatus', originalLanguage: 'ja', tags: [{ attributes: { group: 'genre', name: { en: 'Action' } } }], links: { al: '30656' } },
        relationships: [{ type: 'author', attributes: { name: 'Inoue' } }, { type: 'cover_art', attributes: { fileName: 'c.jpg' } }],
        stats: { rating: { bayesian: 9.456 }, follows: 9000 },
    });
    assert.equal(md.score, 9.46);
    assert.equal(md.author, 'Inoue');
    assert.match(md.coverUrl, /md1\/c\.jpg/);

    const wln = di.getWlnUpdatesMeta({ id: 77, title: 'Lord of Mysteries', authors: [{ author: 'Cuttlefish' }], genres: [{ genre: 'Fantasy' }], tags: [{ tag: 'Mystery' }] });
    assert.equal(wln.author, 'Cuttlefish');
    assert.match(wln.url, /series-id\/77\//);
});

test('library stats metrics, renderer helpers, connection entry lookup, and search-filters folder selection work accurately', () => {
    const libs = {
        'main::Manga': {
            dataType: 'graphicNovels',
            entries: [
                { id: 'e1', title: 'Alpha', genre: 'Action, Fantasy', tags: ['Top', 'Dark'], status: 'Completed', rating: 9, mediaTypes: ['graphicNovels'] },
                { id: 'e2', title: 'Beta', genre: 'Action', tags: 'Sci-Fi', status: 'Reading', rating: 7, mediaTypes: ['graphicNovels'] },
                { id: 'e3', title: 'Movie', genre: 'Drama', status: 'Completed', rating: 8, mediaTypes: ['films'], episode: 1 },
            ],
        },
        'main::Archive': { entries: [{ id: 'e9', title: 'Moved' }] },
    };
    const liveLinks = [
        { id: 'l1', workspace: 'main', category: 'Manga', folderId: 'f-root' },
        { id: 'l2', workspace: 'main', category: 'Manga', folderId: 'f-child' },
    ];
    let folderView = { root: 'folder:f-root', chain: [{ selection: 'self_and_descendants' }] };
    const connections = [
        { id: 'c1', linkId: 'l1', libraryEntryId: 'e1', workspace: 'main', categoryName: 'Manga' },
        { id: 'c2', linkId: 'l2', libraryEntryId: 'e2', workspace: 'main', categoryName: 'Manga' },
        { id: 'c3', linkId: 'l3', libraryEntryId: 'e9', workspace: 'main', categoryName: 'Manga' },
    ];

    const windowObj = {
        eveState: { config: { activeWorkspace: 'main' }, links: liveLinks },
        EveLibrary: {
            StatsCalcSharedModules: {
                createCore: () => ({
                    STATUS_BUCKETS: ['Completed', 'In Progress', 'Planned', 'Paused', 'Dropped', 'Other'],
                    parseUniqueCsvList: (v) => [...new Set(String(v || '').split(',').map((s) => s.trim()).filter(Boolean))],
                    normalizeStatus: (s) => (s === 'Completed' ? 'Completed' : s === 'Reading' ? 'In Progress' : 'Other'),
                    toNumber: (v) => Number(v) || 0,
                }),
                createOrigin: () => ({ extractOriginLabel: (e) => e.origin || 'Japan' }),
            },
            UIShared: { parseUniqueCsvList: (v) => String(v || '').split(',').map((s) => s.trim()).filter(Boolean) },
            State: {
                getAllLibraries: () => libs,
                parseScopedCategoryKey: (k) => { const [w, c] = k.split('::'); return { workspaceId: w, categoryName: c, scoped: true }; },
                getCategoryLibrary: (cat, ws = 'main') => (libs[`${ws}::${cat}`] ||= { entries: [] }),
                getCurrentWorkspaceId: () => 'main',
                getBookmarkFolderNodes: () => [
                    { id: 'f-root', name: 'RootF', parentId: null, order: 1 },
                    { id: 'f-child', name: 'ChildF', parentId: 'f-root', order: 1 },
                ],
                getCategoryFolderView: () => folderView,
            },
            ConnectionsCore: {
                connections: [{ linkId: 'l1', libraryEntryId: 'e1', workspace: 'main', categoryName: 'Manga' }, ...connections],
                normalizeWorkspaceId: (w) => String(w || 'main'),
                normalizeCategoryName: (c) => String(c || 'Unsorted'),
                findLinkById: (id) => liveLinks.find((l) => l.id === id) || null,
                generateId: () => 'gen-id',
                deepClone: (v) => JSON.parse(JSON.stringify(v)),
                saveConnections: () => {},
            },
            ConnectionsAPI: { getAll: () => connections },
        },
    };
    const ctx = vm.createContext({ window: windowObj, console: { warn() {} } });
    loadFile(ctx, 'js/modules/features/library/stats/stats-calc.shared.utils.js');
    loadFile(ctx, 'js/modules/features/library/stats/stats-calc.shared.metrics.js');
    loadFile(ctx, 'js/modules/features/library/stats/stats-renderer.helpers.js');
    loadFile(ctx, 'js/modules/features/library/library-connections-components/lc-entry-lookup.js');
    loadFile(ctx, 'js/modules/features/library/search-filters.helpers.js');

    const metrics = ctx.window.EveLibrary.StatsCalcSharedMetrics;
    const entries = libs['main::Manga'].entries;
    assert.equal(metrics.calcGenreCounts(entries).Action, 2);
    assert.equal(metrics.calcTagCounts(entries).Dark, 1);
    assert.equal(metrics.calcOriginCounts(entries).Japan, 3);
    assert.equal(metrics.calcAvgRating(entries), 8);
    assert.equal(metrics.calcProgress(entries).data[0], 2);

    const rh = ctx.window.EveLibrary.createStatsRendererHelpers({ State: windowObj.EveLibrary.State });
    assert.equal(rh.escapeHtml('<a&"b">'), '&lt;a&amp;&quot;b&quot;&gt;');
    assert.equal(rh.formatAverage(8.125, 1), '8.1');
    assert.equal(rh.formatPercent(0.256), '26%');
    assert.equal(rh.formatSigned(1.5), '+1.5');
    assert.equal(rh.axisMax([2, 8]), 10);
    assert.equal(rh.isFilmLikeEntry(entries[2]), true);
    assert.equal(rh.isFilmLikeEntry(entries[0]), false);
    assert.equal(rh.getWorkspaceId(), 'main');

    const lc = ctx.window.EveLibrary.ConnectionsCore;
    assert.equal(lc.findEntryByConnection({ workspace: 'main', categoryName: 'OtherCat', libraryEntryId: 'e1' }).categoryName, 'Manga');
    lc.invalidateEntryIndex();
    assert.equal(lc.findEntryAcrossLibraries('e9').title, 'Moved');
    lc.repairScopedLibraryEntries();
    assert.equal(lc.connections.length, 3); // duplicate l1 removed
    assert.ok(libs['main::Manga'].entries.some((e) => e.id === 'e9'));

    const sf = ctx.window.EveLibrary.SearchModules.helpers;
    assert.equal(sf.getTypeScopedEntries('Manga').length, 3);
    assert.equal(sf.getFolderScopedEntries('Manga').length, 2);
    folderView = { root: 'folder:f-root', chain: [{ selection: 'descendants_only' }] };
    assert.deepEqual(Array.from(sf.getFolderScopedEntries('Manga'), (e) => e.id), ['e2']);
    folderView = { root: 'folder:f-root', chain: [{ selection: 'child:f-child' }] };
    assert.deepEqual(Array.from(sf.getFolderScopedEntries('Manga'), (e) => e.id), ['e2']);
    // A deleted child falls back to its parent. A matching connection in another
    // workspace cannot make an otherwise unlinked entry appear there.
    connections.push({ linkId: 'l1', libraryEntryId: 'e9', workspace: 'other', categoryName: 'Manga' });
    folderView = { root: 'folder:f-root', chain: [{ selection: 'child:deleted' }] };
    assert.deepEqual(Array.from(sf.getFolderScopedEntries('Manga'), e => e.id), ['e1']);
    liveLinks[0].folderId = '';
    folderView = { root: 'root' };
    assert.deepEqual(Array.from(sf.getFolderScopedEntries('Manga'), e => e.id), ['e1']);
    liveLinks[0].category = 'Archive';
    assert.deepEqual(Array.from(sf.getFolderScopedEntries('Manga')), []);
});

test('autotitle utils/mangafire-html and bookmark-folders derived buckets compute labels and metadata cleanly', async () => {
    const windowObj = {
        eveState: { config: { bookmarkFolderToolbarExpanded: [] } },
        scheduleDashboardMasonryLayout: () => { masonryRuns += 1; },
        EveOS: {
            Autotitle: {
                HtmlParse: {
                    fetchJsonViaXhr: async () => ({
                        contents: '<meta property="og:title" content="One Piece &amp; Crew"><img src="https://static.mfcdn.cc/cover/webp/op.webp"><meta name="description" content="Pirates">',
                    }),
                    cleanTitle: (t) => String(t || '').trim(),
                    extractTitle: (html) => html.match(/<title>([^<]+)<\/title>/)?.[1] || '',
                    extractIcon: () => 'https://example.com/favicon.ico',
                    extractCover: () => 'https://example.com/cover.jpg',
                },
            },
        },
        EveBookmarkFolders: {
            _shared: {
                buildScopedKey: (w, c) => `${w}::${c}`,
                getToolbarConfigStore: () => windowObj.eveState.config.bookmarkFolderToolbarExpanded,
                normalizeWorkspaceId: (w) => String(w || 'main'),
                normalizeCategoryName: (c) => String(c || 'Unsorted'),
                getScopedTree: () => ({}),
                setScopedTree: () => {},
                getScopedNodes: () => [],
                setScopedNodes: () => {},
                normalizeClickBehaviorMode: (m) => m || 'default',
                normalizeTaskMode: (m) => m || 'off',
            },
        },
    };
    let masonryRuns = 0;
    let savedConfigs = 0;
    let fetchStatus = 200;
    const toggleClasses = [];
    const toolbarEl = { classList: { toggle: (c, v) => toggleClasses.push(['tb', c, v]) } };
    const toggleBtn = { classList: { toggle: (c, v) => toggleClasses.push(['btn', c, v]) } };
    const cardEl = {
        parentElement: { id: 'dashboard-grid' },
        getAttribute: (k) => (k === 'data-card-workspace' ? 'main' : 'Manga'),
        querySelector: () => toolbarEl,
        querySelectorAll: () => [toggleBtn],
    };
    class FakeDOMParser {
        parseFromString(html) {
            const ogTitle = html.match(/property="og:title" content="([^"]+)"/)?.[1];
            const desc = html.match(/name="description" content="([^"]+)"/)?.[1];
            const imgSrc = html.match(/<img src="([^"]+)"/)?.[1];
            return {
                querySelector: (sel) => {
                    if (sel.includes('og:title') && ogTitle) return { getAttribute: () => ogTitle };
                    if (sel.includes('name="description"') && desc) return { getAttribute: () => desc };
                    return null;
                },
                querySelectorAll: (sel) => (sel === 'img' && imgSrc ? [{ getAttribute: (a) => (a === 'src' ? imgSrc : null) }] : []),
            };
        }
    }
    const ctx = vm.createContext({
        window: windowObj,
        document: { querySelectorAll: () => [cardEl], getElementById: () => cardEl.parentElement },
        saveConfig: () => { savedConfigs += 1; },
        fetch: async () => ({ status: fetchStatus, text: async () => '<title>Proxy Title</title>' }),
        URL,
        DOMParser: FakeDOMParser,
        Date,
        console: { warn() {} },
    });
    loadFile(ctx, 'js/modules/features/autotitle/autotitle-utils.js');
    loadFile(ctx, 'js/modules/features/autotitle/strategies/mangafire-html.js');
    loadFile(ctx, 'js/modules/features/autotitle/strategies/corsproxy.js');
    loadFile(ctx, 'js/modules/features/bookmark-folders/bookmark-folders.shared.derived.buckets.js');
    loadFile(ctx, 'js/modules/features/bookmark-folders/bookmark-folders.shared.js');
    loadFile(ctx, 'js/modules/features/bookmark-folders/bookmark-folders.management.toolbar.js');

    const cu = ctx.window.EveOS.Autotitle.CoreUtils;
    assert.equal(cu.toTitleCaseSlug('solo-leveling-ragnarok'), 'Solo Leveling Ragnarok');
    assert.equal(cu.decodeHtmlEntities('A &amp; B &#39;C&#39;'), "A & B 'C'");
    assert.equal(cu.looksLikeGenericSiteName('MangaDex', 'https://mangadex.org/title/123'), true);
    assert.equal(cu.looksLikeGenericSiteName('Vagabond Chapter 1', 'https://mangadex.org/title/123'), false);
    assert.equal(cu.isClearlyBetterTitle({ title: 'Vagabond Manga' }, { title: 'MangaDex' }, 'https://mangadex.org/title/123'), true);
    assert.equal(cu.isWeakAutotitleResult({ title: 'CLOUDFLARE_BLOCK' }, 'https://x.test/a'), true);
    assert.equal(cu.adoptAutotitleTitle({ title: 'Old' }, { title: 'Better', source: 'S2' }, 'https://x.test/a').title, 'Better');

    assert.equal(await ctx.window.EveOS.Autotitle.Strategies.MangaFireHtml('https://example.com/1'), null);
    const mf = await ctx.window.EveOS.Autotitle.Strategies.MangaFireHtml('https://mangafire.to/manga/one-piece.dkw');
    assert.equal(mf.title, 'One Piece & Crew');
    assert.match(mf.coverUrl, /op\.webp/);

    const cpOk = await ctx.window.EveOS.Autotitle.Strategies.CorsProxy('https://example.com/p');
    assert.equal(cpOk.title, 'Proxy Title');
    fetchStatus = 429;
    assert.equal(await ctx.window.EveOS.Autotitle.Strategies.CorsProxy('https://example.com/p'), null);

    const bf = ctx.window.EveBookmarkFolders._shared;
    assert.equal(bf.getRatingBucketLabel(9.2), '9+');
    assert.equal(bf.getRatingBucketLabel(7.5), '7-7.9');
    assert.equal(bf.getRatingBucketLabel(3), 'Under 5');
    assert.equal(bf.getConfidenceBucketLabel(0.95), '0.90+');
    assert.equal(bf.getConfidenceBucketLabel(0.6), '0.50-0.74');
    assert.equal(bf.getProgressBucketLabel(250), '200-499 Units');
    assert.equal(bf.getPublicationBucketLabel(2024), '2020s');
    assert.equal(bf.getTitleInitial('99 Nights'), '0-9');
    assert.equal(bf.getCoarseTitleBucket('M'), 'M-O');
    assert.equal(bf.getDerivedTimelineBucket({ lastVisited: Date.now() - 1000 }), 'Today');
    assert.equal(bf.getDerivedTimelineBucket({ lastVisited: Date.now() - 400 * 86400000 }), 'Older');

    assert.equal(ctx.window.EveBookmarkFolders._shared.loaded, true);
    const mgmt = ctx.window.EveBookmarkFolders._management;
    assert.equal(mgmt.isToolbarExpanded('main', 'Manga'), false);
    mgmt.toggleToolbarExpanded('main', 'Manga');
    assert.equal(mgmt.isToolbarExpanded('main', 'Manga'), true);
    assert.equal(savedConfigs, 1);
    assert.equal(masonryRuns, 1);
    assert.deepEqual(toggleClasses[0], ['tb', 'is-visible', true]);
});
