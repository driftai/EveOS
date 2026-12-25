'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const LIB = 'js/modules/features/library';

function loadLibraryModules() {
    const sandbox = {
        window: {},
        console: { log() {}, warn() {}, error() {} },
        Date, Math, Number, String, Array, Object, Set, JSON
    };
    sandbox.window = sandbox;
    sandbox.EveLibrary = {
        RatingsEngineFoundation: {
            PROVIDERS: ['mal', 'anilist', 'tmdb'],
            round: (v, d = 2) => Number(Number(v).toFixed(d)),
            sanitizeApiRatings: (r) => ({ mal: r?.mal ?? null, anilist: r?.anilist ?? null, tmdb: r?.tmdb ?? null }),
            mergeSourceSignals: (a, b) => ({ ...(a || {}), ...(b || {}) }),
            extractSourceSignalsFromSources: (s) => (Array.isArray(s) ? { count: s.length } : {}),
            normalizeSourceStatus: (s) => (s === 'Releasing' || s === 'Completed' ? s : '')
        },
        RatingsEngineSettings: {
            getSettings: (cfg) => ({
                activeScale: cfg?.activeScale || 'hybrid10',
                personalWeight: 0.6,
                enabledProviders: { mal: true, anilist: true, tmdb: false },
                providerWeights: { mal: 2, anilist: 1, tmdb: 1 }
            }),
            normalizePersonalRatingTo10: (r) => (Number.isFinite(Number(r)) && Number(r) > 0 ? Number(r) * 2 : null),
            pickActiveScaleValue: (scale, vals) => (vals[scale] ?? null)
        },
        RatingsEngineConfidence: {
            computeConfidence: (_e, _s, api) => ({
                value: api.mal !== null ? 0.85 : 0.4,
                breakdown: { hasMal: api.mal !== null }
            })
        },
        StatsCalcShared: {
            toNumber: (v) => (v === null || v === undefined || v === '' || !Number.isFinite(Number(v)) ? null : Number(v)),
            round: (v, d = 2) => Number(Number(v).toFixed(d)),
            parseUniqueCsvList: (v) => Array.from(new Set(String(v || '').split(',').map((s) => s.trim()).filter(Boolean))),
            ensureDerivedRatings: (e) => e.derivedRatings || {}
        }
    };
    vm.createContext(sandbox);
    for (const rel of [
        `${LIB}/library-ui.shared.js`,
        `${LIB}/ratings/engine-components/engine-derived.js`,
        `${LIB}/stats/stats-calc.ratings.overview.js`,
        `${LIB}/stats/stats-renderer-kpi.js`
    ]) {
        vm.runInContext(fs.readFileSync(path.join(ROOT, rel), 'utf8'), sandbox, { filename: rel });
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
});

test('RatingsEngineDerived computes weighted/average/hybrid ratings and preserves sourceStatus rules', () => {
    const { RatingsEngineDerived: Derived } = loadLibraryModules();
    const res = Derived.computeDerivedRatings({
        rating: 4.5,
        apiRatings: { mal: 8.0, anilist: 5.0, tmdb: 10.0 },
        sourceStatus: 'Releasing'
    });
    // tmdb is disabled; avg=(8+5)/2=6.5; weighted=(8*2+5*1)/3=7.0; hybrid=0.6*9 + 0.4*7 = 8.2
    assert.equal(res.personal10, 9);
    assert.equal(res.apiAverage10, 6.5);
    assert.equal(res.apiWeighted10, 7);
    assert.equal(res.hybrid10, 8.2);
    assert.equal(res.activeValue, 8.2);
    assert.equal(res.confidence, 0.85);
    assert.equal(res.sourceStatus, 'Releasing');

    const apiOnly = Derived.computeDerivedRatings({ apiRatings: { mal: 7.5 } });
    assert.equal(apiOnly.personal10, null);
    assert.equal(apiOnly.hybrid10, 7.5);

    const personalOnly = Derived.computeDerivedRatings({ rating: 3 });
    assert.equal(personalOnly.apiAverage10, null);
    assert.equal(personalOnly.hybrid10, 6);

    // applyDerivedRatings must NOT treat personal "Completed" status as sourceStatus, but does infer "Releasing".
    const eCompleted = { status: 'Completed', apiRatings: { mal: 8 } };
    Derived.applyDerivedRatings(eCompleted);
    assert.equal(eCompleted.sourceStatus, undefined);
    const eReleasing = { status: 'Releasing', apiRatings: { mal: 8 } };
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
});
