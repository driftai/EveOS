'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const LIB = 'js/modules/features/library';

function libraryRealm(globals = {}) {
    const ctx = vm.createContext({ ...globals });
    ctx.window = ctx;
    function load(...names) {
        for (const name of names) {
            const filename = path.join(ROOT, LIB, name + '.js');
            vm.runInContext(fs.readFileSync(filename, 'utf8'), ctx, { filename });
        }
        return ctx.EveLibrary;
    }
    return load;
}

test('Library bulk imports distinguish cancelled and ongoing titles across media', () => {
    const load = libraryRealm();
    const { RatingsEngineFoundation: ratings, BulkAutoUtils: bulk } = load(
        'ratings/engine-components/engine-foundation.base',
        'ratings/engine-components/engine-foundation.sources',
        'ratings/engine-components/engine-foundation',
        'library-bulk-auto-components/lba-utils.text',
        'library-bulk-auto-components/lba-utils.sources',
        'library-bulk-auto-components/lba-utils'
    );
    for (const status of ['Discontinued', 'cancelled', 'DROPPED']) {
        const normalized = ratings.normalizeSourceStatus(status);
        assert.strictEqual(normalized, 'Cancelled');
        assert.strictEqual(bulk.mapSourceStatusToLibraryStatus(normalized, ['novels']), 'Dropped');
    }
    const ongoing = ratings.normalizeSourceStatus('currently airing');
    assert.strictEqual(bulk.mapSourceStatusToLibraryStatus(ongoing, ['films']), 'Watching');
    assert.strictEqual(bulk.mapSourceStatusToLibraryStatus(ongoing, ['novels']), 'Reading');
    const source = { synonyms: [' A   Book '] };
    assert.strictEqual(bulk.hasExactCaseMatch('A Book', source), true);
    assert.strictEqual(bulk.hasExactCaseMatch('a book', source), false);
});

test('Library analytics recover from early loading and group studios, years and reading status', () => {
    const cloud = {};
    const load = libraryRealm({ document: { getElementById: id => id === 'lib-tagCloud' ? cloud : null } });
    const reading = 'stats/stats-calc.analytics.reading';
    const lib = load(reading);
    assert.strictEqual(lib.StatsCalcAnalyticsReading, undefined);
    load('library-ui.shared', 'stats/stats-calc.shared.core', 'stats/stats-calc.shared.origin',
        'stats/stats-calc.shared.utils', 'stats/stats-calc.shared.metrics', 'stats/stats-calc.shared',
        'stats/stats-calc.ratings.overview', 'stats/stats-calc.ratings.distribution', 'stats/stats-calc.ratings',
        reading, 'stats/stats-calc.analytics.insights', 'stats/stats-calc.analytics', 'stats/stats-renderer-widgets');
    const entries = [
        { studios: ['North', 'South'], publicationYear: 2001, status: 'Completed' },
        { studios: ['North'], publicationYear: 2001, status: 'Dropped' },
        { status: 'Reading' }
    ];
    const stats = lib.StatsCalcAnalytics;
    assert.deepEqual(stats.calcCreatorLoyalty(entries).topStudios, [
        { name: 'North', count: 2 }, { name: 'South', count: 1 }
    ]);
    assert.deepEqual(stats.calcPublicationYearCounts(entries), { 2001: 2 });
    assert.deepEqual(lib.StatsCalcRatings.calcBacklogFunnel(entries),
        { planned: 0, inProgress: 1, completed: 1, paused: 0, dropped: 1 });
    lib.StatsRendererWidgets.renderTagCloud({ prefix: 'lib-', entries, StatsCalc: stats });
    assert.match(cloud.innerHTML, /No tag data/);
});

test('Library panel restores the folder path and limits live updates to the active workspace', () => {
    let view = { root: 'folder:f', chain: [{ selection: 'child:c' }] };
    const State = {
        getCurrentWorkspaceId: () => 'main',
        getCategoryFolderView: () => view,
        setCategoryFolderView: (_, next) => { view = next; },
        getBookmarkFolderNodes: () => [
            { id: 'f', name: 'Shelf', parentId: null }, { id: 'c', name: 'Child', parentId: 'f' }
        ]
    };
    function element() {
        return {
            children: [], classList: { toggle() {} },
            appendChild(child) { this.children.push(child); },
            addEventListener(type, fn) { this[type] = fn; },
            set innerHTML(value) { this.children = []; }
        };
    }
    const bar = element(), panel = { style: { display: 'block' } };
    const elements = { 'lib-panel': panel, 'lib-folder-filter-bar': bar };
    const document = { getElementById: id => elements[id] || null, createElement: element };
    const load = libraryRealm({ document, EveLibrary: { State } });
    const lib = load('search-filters.helpers', 'library-ui.panels.workflow.panel',
        'library-ui.panels.workflow.actions', 'library-ui.panels.workflow', 'library-ui.panels');
    const renders = [], edits = [], listeners = {}, saved = [];
    const api = lib.UIModules.createPanels({
        State, Search: lib.SearchModules.helpers,
        Storage: { saveLibrary: () => saved.push(view) },
        Shared: { createLibraryPanelHtml: () => '<section></section>' },
        forms: { getPrefix: () => 'lib-', fillForm: (category, entry) => edits.push([category, entry.title]) },
        state: { currentEditingCategory: 'Books', currentEditingEntryId: 'e' },
        OptionsUpdaters: {
            updateStatusOptions() {}, updateGenreOptions() {}, updateSortByOptions() {}, updateFieldsVisibility() {}
        },
        EntriesRenderer: { renderEntries: category => renders.push(category) },
        addWindowListener: (type, fn) => { listeners[type] = fn; }
    });
    api.initLibraryPanel('Books');
    const controls = bar.children.map(label => label.children[1]);
    assert.deepEqual(controls.map(select => select.children.find(opt => opt.selected).textContent), ['Shelf', 'Open Child']);
    controls[0].change({ target: { value: 'root' } });
    assert.deepEqual(saved, [{ root: 'root', chain: [], expanded: false }]);
    assert.strictEqual(bar.children.length, 1);
    api.bindRealtimeUpdates();
    function update(workspaceId, id) {
        listeners['eve:library-link-updated']({ detail: { categoryName: 'Books', workspaceId, entry: { id, title: 'Updated' } } });
    }
    update('other', 'e');
    assert.deepEqual(edits, []);
    assert.deepEqual(renders, ['Books', 'Books']);
    update('main', 'e');
    assert.deepEqual(edits, [['Books', 'Updated']]);
    assert.deepEqual(renders, ['Books', 'Books', 'Books']);
    panel.style.display = 'none';
    update('main', 'different');
    assert.strictEqual(edits.length, 1);
    assert.strictEqual(renders.length, 3);
});

function loadLibraryModules() {
    const sandbox = {
        window: {},
        console: { log() {}, warn() {}, error() {} },
        Date, Math, Number, String, Array, Object, Set, JSON
    };
    sandbox.window = sandbox;
    sandbox.EveLibrary = {
        RatingsEngineFoundation: {
            PROVIDERS: ['myanimelist', 'anilist', 'tmdb'],
            clamp: (v, lo, hi) => Math.max(lo, Math.min(hi, v)),
            round: (v, d = 2) => Number(Number(v).toFixed(d)),
            toNumberOrNull: (v) => (v === null || v === undefined || v === '' || !Number.isFinite(Number(v)) ? null : Number(v)),
            SIGNAL_COUNT_CAPS: { popularity: 500000, members: 1000000, favorites: 100000 },
            SIGNAL_RANK_CAP: 10000,
            CONFIDENCE_WEIGHTS: { coverage: 0.2, agreement: 0.2, metadata: 0.2, apiSignals: 0.15, status: 0.1, insight: 0.15 },
            sanitizeApiRatings: (r) => ({ myanimelist: r?.myanimelist ?? null, anilist: r?.anilist ?? null, tmdb: r?.tmdb ?? null }),
            mergeSourceSignals: (a, b) => ({ ...(a || {}), ...(b || {}) }),
            extractSourceSignalsFromSources: (s) => (Array.isArray(s) ? { count: s.length } : {}),
            normalizeSourceStatus: (s) => (['Completed', 'Ongoing', 'Hiatus', 'Cancelled', 'Upcoming', 'Releasing'].includes(s) ? s : '')
        },
        RatingsEngineSettings: {
            getSettings: (cfg) => ({
                activeScale: cfg?.activeScale || 'hybrid10',
                personalWeight: 0.6,
                enabledProviders: { myanimelist: true, anilist: true, tmdb: false },
                providerWeights: { myanimelist: 2, anilist: 1, tmdb: 1 }
            }),
            getEnabledProviders: (s) => Object.keys(s?.enabledProviders || {}).filter((k) => s.enabledProviders[k]),
            normalizePersonalRatingTo10: (r) => (Number.isFinite(Number(r)) && Number(r) > 0 ? Number(r) * 2 : null),
            pickActiveScaleValue: (scale, vals) => (vals[scale] ?? null)
        },
        StatsCalcShared: {
            toNumber: (v) => (v === null || v === undefined || v === '' || !Number.isFinite(Number(v)) ? null : Number(v)),
            clamp: (v, lo, hi) => Math.max(lo, Math.min(hi, v)),
            round: (v, d = 2) => Number(Number(v).toFixed(d)),
            parseUniqueCsvList: (v) => Array.from(new Set(String(v || '').split(',').map((s) => s.trim()).filter(Boolean))),
            ensureDerivedRatings: (e) => e.derivedRatings || {},
            calcStatusCounts: (entries) => entries.reduce((acc, e) => { const k = e.status || 'Planned'; acc[k] = (acc[k] || 0) + 1; return acc; }, {})
        }
    };
    vm.createContext(sandbox);
    for (const rel of [
        `${LIB}/library-ui.shared.js`,
        `${LIB}/ratings/engine-components/engine-confidence.js`,
        `${LIB}/ratings/engine-components/engine-derived.js`,
        `${LIB}/stats/stats-calc.ratings.overview.js`,
        `${LIB}/stats/stats-calc.ratings.distribution.js`,
        `${LIB}/stats/stats-renderer-kpi.js`
    ]) {
        const full = path.join(ROOT, rel);
        vm.runInContext(fs.readFileSync(full, 'utf8'), sandbox, { filename: full });
    }
    return sandbox.EveLibrary;
}

test('library-ui.shared normalizes country languages, CSV lists, timestamps, and scores', () => {
    const { UIShared } = loadLibraryModules();
    assert.equal(UIShared.normalizeLanguageFromCountryCode('jp'), 'Japanese');
    assert.equal(UIShared.normalizeLanguageFromCountryCode('TW'), 'Chinese (Traditional)');
    assert.equal(UIShared.normalizeLanguageFromCountryCode('zz'), 'ZZ');
    assert.equal(UIShared.normalizeLanguageFromCountryCode('Klingon'), 'Klingon');
    assert.equal(UIShared.normalizeLanguageFromCountryCode(''), '');

    assert.deepEqual(UIShared.parseUniqueCsvList(' Action, drama , action, , Sci-Fi '), ['Action', 'drama', 'Sci-Fi']);
    assert.equal(UIShared.normalizeListForInput(['A', 'a', 'B', ' ']), 'A, B');
    assert.equal(UIShared.normalizeListForInput('X, x, Y'), 'X, Y');
    assert.equal(UIShared.formatTimestamp(''), '-');
    assert.equal(UIShared.formatTimestamp('not-a-date'), '-');
    assert.notEqual(UIShared.formatTimestamp('2026-05-10T12:00:00Z'), '-');
    assert.equal(UIShared.formatOptionalScore(8.5), '8.5');
    assert.equal(UIShared.formatOptionalScore(9.0), '9');
    assert.equal(UIShared.formatOptionalScore('bad'), '');
    for (const missing of [null, undefined, '', '  ']) assert.equal(UIShared.formatOptionalScore(missing), '');
    assert.equal(UIShared.formatOptionalScore(0), '0');
});

test('RatingsEngineDerived and RatingsEngineConfidence compute weighted/hybrid ratings and confidence breakdowns', () => {
    const { RatingsEngineDerived: Derived, RatingsEngineConfidence: Conf, RatingsEngineSettings: Settings } = loadLibraryModules();
    const richEntry = {
        rating: 4.5,
        author: 'Oda', genre: 'Action', tags: ['shounen'], summary: 'Epic',
        sourceUrl: 'https://mal.test/1', image: 'https://img.test/1.png', language: 'Japanese',
        apiRatings: { myanimelist: 8.0, anilist: 5.0, tmdb: 10.0 },
        sourceSignals: {
            myanimelist: { popularity: 10, members: 500000, favorites: 50000, rank: 5, status: 'Ongoing' },
            anilist: { popularity: 250000, members: 400000, favorites: 20000, rank: 20, status: 'Ongoing' }
        },
        sourceStatus: 'Ongoing'
    };
    const res = Derived.computeDerivedRatings(richEntry);
    // tmdb disabled; avg=(8+5)/2=6.5; weighted=(8*2+5*1)/3=7.0; hybrid=0.6*9 + 0.4*7 = 8.2
    assert.equal(res.personal10, 9);
    assert.equal(res.apiAverage10, 6.5);
    assert.equal(res.apiWeighted10, 7);
    assert.equal(res.hybrid10, 8.2);
    assert.equal(res.activeValue, 8.2);
    assert.ok(res.confidence > 0.7 && res.confidence <= 1);
    assert.equal(res.confidenceBreakdown.coverage, 1);
    assert.equal(res.confidenceBreakdown.agreement, 0.25);
    assert.equal(res.confidenceBreakdown.metadata, 1);
    assert.equal(res.confidenceBreakdown.status, 1);
    assert.equal(res.sourceStatus, 'Ongoing');

    // Confidence edge cases: zero providers, single provider, disagreeing statuses, missing metadata, null hybrid.
    const emptyConf = Conf.computeConfidence({}, { enabledProviders: {} }, { myanimelist: null, anilist: null }, {}, null);
    assert.equal(emptyConf.breakdown.coverage, 0);
    assert.equal(emptyConf.breakdown.agreement, 0);
    assert.equal(emptyConf.breakdown.metadata, 0);
    assert.equal(emptyConf.breakdown.apiSignals, 0);
    assert.equal(emptyConf.breakdown.status, 0.35);
    assert.equal(emptyConf.breakdown.insight, 0);

    const splitConf = Conf.computeConfidence(
        { artist: 'Art', tags: 't1', imageUrl: 'x.png', sourceStatus: 'Hiatus' },
        Settings.getSettings(),
        { myanimelist: 8.0, anilist: null },
        { myanimelist: { status: 'Hiatus', rank: 50 }, anilist: { status: 'Cancelled', members: 100 } },
        null
    );
    assert.equal(splitConf.breakdown.coverage, 0.5);
    assert.equal(splitConf.breakdown.agreement, 0.6);
    assert.equal(splitConf.breakdown.status, 0.7);
    assert.ok(splitConf.breakdown.apiSignals > 0);
    for (const st of ['Completed', 'Ongoing', 'Hiatus', 'Cancelled', 'Upcoming', 'Releasing']) {
        const c = Conf.computeConfidence({ sourceStatus: st }, Settings.getSettings(), { myanimelist: 7, anilist: 7 }, { myanimelist: { status: st } }, 7);
        assert.ok(c.value > 0.5);
    }

    const apiOnly = Derived.computeDerivedRatings({ apiRatings: { myanimelist: 7.5 } });
    assert.equal(apiOnly.personal10, null);
    assert.equal(apiOnly.hybrid10, 7.5);

    const personalOnly = Derived.computeDerivedRatings({ rating: 3 });
    assert.equal(personalOnly.apiAverage10, null);
    assert.equal(personalOnly.hybrid10, 6);

    const eCompleted = { status: 'Completed', apiRatings: { myanimelist: 8 } };
    Derived.applyDerivedRatings(eCompleted);
    assert.equal(eCompleted.sourceStatus, undefined);
    const eReleasing = { status: 'Releasing', apiRatings: { myanimelist: 8 } };
    Derived.applyDerivedRatings(eReleasing);
    assert.equal(eReleasing.sourceStatus, 'Releasing');
    assert.equal(Derived.getActiveScale({ activeScale: 'apiWeighted10' }), 'apiWeighted10');
    assert.equal(Derived.getRatingValue(eReleasing, 'apiWeighted10'), 8);
    assert.equal(Derived.getRatingValue(null), null);
});

test('StatsCalcRatingModules.overview and StatsRendererKpi aggregate discrepancies, genres, and KPI HTML', () => {
    const { StatsCalcRatingModules, StatsRendererKpi } = loadLibraryModules();
    const { calcRatingOverview, calcRatingDiscrepancies, calcGenreRatingStats } = StatsCalcRatingModules.overview;
    const entries = [
        { id: '1', title: 'Loved', rating: 5, genre: 'Action, Drama', derivedRatings: { personal10: 10, apiAverage10: 7, hybrid10: 9 } },
        { id: '2', title: 'Hyped', rating: 2, genre: 'Action', derivedRatings: { personal10: 4, apiAverage10: 8.5, hybrid10: 6 } },
        { id: '3', title: 'Solo', rating: 4, genre: 'Drama', derivedRatings: { personal10: 8, apiAverage10: 8, hybrid10: 8 } }
    ];
    const ov = calcRatingOverview(entries);
    assert.equal(ov.totalEntries, 3);
    assert.equal(ov.personalRatedCount, 3);
    assert.equal(Number(ov.unifiedAvg10.toFixed(2)), 7.67);

    const disc = calcRatingDiscrepancies(entries, 2);
    assert.equal(disc.totalCompared, 3);
    assert.equal(disc.lovedByMe[0].title, 'Loved');
    assert.equal(disc.lovedByMe[0].delta, 3);
    assert.equal(disc.overhypedForMe[0].title, 'Hyped');
    assert.equal(disc.overhypedForMe[0].delta, -4.5);

    const genres = calcGenreRatingStats(entries, 2);
    assert.deepEqual(genres.map((g) => g.genre), ['Drama', 'Action']);
    assert.equal(genres[0].avgUnified10, 8.5);

    const html = StatsRendererKpi.renderSummaryCards({
        entriesCount: 2, totalCount: 3,
        kpis: { totalSeries: 3, totalProgressUnits: 120, estimatedHours: 10, avgUnified10: 8.25, topAuthorName: '<Oda>', topAuthorCount: 2, averageConfidence: 0.8, highConfidenceShare: 0.5 },
        labels: { totalLabel: 'Manga', progressKpi: 'Chapters' },
        formatAverage: (v, d) => Number(v).toFixed(d),
        formatPercent: (v) => `${Math.round(v * 100)}%`,
        escapeHtml: (s) => s.replace(/</g, '&lt;').replace(/>/g, '&gt;')
    });
    assert.match(html, /Manga/);
    assert.match(html, /10\.0h/);
    assert.match(html, /&lt;Oda&gt;/);
    assert.match(html, /80%/);
    assert.match(StatsRendererKpi.renderSummaryCards({}), /No author data/);

    const dist = StatsCalcRatingModules.distribution;
    const distEntries = [
        { id: '1', title: 'High', status: 'Completed', rating: 5, derivedRatings: { personal10: 10, hybrid10: 9, confidence: 0.9 } },
        { id: '2', title: 'Low', status: 'In Progress', rating: 2.5, derivedRatings: { hybrid10: 5, confidence: 0.4 } },
        { id: '3', title: 'None', status: 'Planned', derivedRatings: { confidence: 0.2 } }
    ];
    const personalDist = dist.calcRatingDistribution(distEntries);
    assert.equal(personalDist['10'], 1);
    assert.equal(personalDist['5'], 1);
    assert.equal(dist.calcUnifiedRatingDistribution(distEntries)['9'], 1);
    const health = dist.calcLibraryHealth(distEntries);
    assert.equal(health.averageConfidence, 0.5);
    assert.equal(health.lowConfidenceEntries.map((e) => e.id).join(','), '3,2');
    assert.equal(dist.calcLibraryHealth([]).averageConfidence, 0);
    assert.deepEqual(dist.calcBacklogFunnel(distEntries), { planned: 1, inProgress: 1, completed: 1, paused: 0, dropped: 0 });
});

test('stats-calc.shared.core extracts total units: max candidate, film episodes first, null when nothing is known', () => {
    const sandbox = { EveLibrary: { UIShared: { parseUniqueCsvList: (v) => String(v || '').split(',').map((s) => s.trim()).filter(Boolean) } } };
    sandbox.window = sandbox;
    vm.createContext(sandbox);
    const full = path.join(ROOT, `${LIB}/stats/stats-calc.shared.core.js`);
    vm.runInContext(fs.readFileSync(full, 'utf8'), sandbox, { filename: full });
    const core = sandbox.EveLibrary.StatsCalcSharedModules.createCore();
    assert.equal(core.extractTotalUnits({}), null);
    assert.equal(core.extractTotalUnits({ chapters: 0, totalChapters: -3, tags: 'misc' }), null);
    assert.equal(core.extractTotalUnits({ chapters: 120, lastChapter: '140.5', sources: [{ chapters: 90 }] }), 140);
    assert.equal(core.extractTotalUnits({ tags: ['Chapters: 77', 'episodes 12'] }), 77);
    assert.equal(core.extractTotalUnits({ mediaTypes: ['Films'], chapters: 300, sources: [{ episodes: 24 }] }), 24);
    assert.equal(core.extractTotalUnits({ episode: 3, episodes: 26, chapters: 99 }), 26, 'explicit episode progress means film-like');
    assert.equal(core.extractTotalUnits({ episodes: 13 }), 13, 'falls back to episodes when no chapters exist');
    assert.equal(core.isFilmLikeEntry({ episode: 3, chapter: 5 }), false);
});
