const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const BF_DIR = 'js/modules/features/bookmark-folders';

function loadInto(ctx, relPath) {
    const abs = path.join(ROOT, relPath);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

function makeBaseContext(overrides = {}) {
    const warnings = [];
    const toasts = [];
    const timers = [];
    const windowObj = Object.assign({
        EveBookmarkFolders: {},
        EveSmartViewRegistry: {},
        setTimeout: (fn, ms) => { timers.push({ fn, ms }); return timers.length; },
    }, overrides.window || {});
    const ctx = vm.createContext(Object.assign({
        window: windowObj,
        document: { body: { classList: { added: [], add(c) { this.added.push(c); } } } },
        console: { warn: (...a) => warnings.push(a.join(' ')), log() {}, error() {} },
        showToast: (msg, level) => toasts.push({ msg, level }),
        renderDashboard: overrides.renderDashboard || (() => {}),
    }, overrides.globals || {}));
    ctx._warnings = warnings;
    ctx._toasts = toasts;
    ctx._timers = timers;
    return ctx;
}

function folderContext(config = {}, bookmarkFolders = {}, document) {
    const ctx = makeBaseContext({
        window: { eveState: { config, bookmarkFolders } },
        globals: document ? { document } : {}
    });
    const load = (...names) => {
        for (const name of names) loadInto(ctx, BF_DIR + '/bookmark-folders.' + name + '.js');
    };
    load('shared.store', 'shared.library', 'shared');
    return { api: ctx.window.EveBookmarkFolders, load, ctx };
}

test('card task changes return the effective state and stay scoped to the workspace', () => {
    const { api, load } = folderContext();
    load('behavior');
    assert.equal(api.setCardTaskEnabled('work', 'Docs', false), false);
    assert.equal(api.isCardTaskEnabled('work', 'Docs'), false);
    assert.equal(api.isCardTaskEnabled('home', 'Docs'), true);
    assert.equal(api.setCardTaskEnabled('work', 'Docs', true), true);
    assert.equal(api.isCardTaskEnabled('work', 'Docs'), true);
});

test('folder view keeps assigned links out of the root and falls back for missing folders', () => {
    const { api, load } = folderContext({}, { 'work::Docs': { nodes: [{ id: 'active', name: 'Current' }] } });
    load('view');
    const assigned = { id: 'one', folderId: 'active' };
    const missing = { id: 'two', folderId: 'removed' };
    const view = api.buildFolderView('work', 'Docs', [assigned, missing], { skipGhosts: true });
    assert.deepEqual(Array.from(view.folderLinks.get('active')), [assigned]);
    assert.deepEqual(Array.from(view.rootLinks), [missing]);
});

test('locked True Value links stay out of percentage buckets', () => {
    const { api, ctx, load } = folderContext();
    ctx.window.EveTrueValue = { computeTrueValues: () => ({
        locked: { locked: true, percent: 110 }, high: { percent: 101 },
        near: { percent: 95 }, low: { percent: 94 }
    }) };
    load('ghost-sensors.helpers');
    const activeLinks = ['locked', 'high', 'near', 'low'].map(id => ({ id, url: 'https://example.org/' + id }));
    const state = api._ghostSensorsHelpers.computeGhostDerivedState({ activeLinks, workspaceId: 'work', categoryName: 'Docs' });
    assert.deepEqual(Array.from(state.tvLockedLinks), [activeLinks[0]]);
    assert.deepEqual(Array.from(state.tvAboveTrueLinks), [activeLinks[1]]);
    assert.deepEqual(Array.from(state.tvNearTrueLinks), [activeLinks[2]]);
    assert.deepEqual(Array.from(state.tvBelowTrueLinks), [activeLinks[3]]);
});

test('category input and change refresh the editor folder list after actions load', () => {
    const listeners = new Map();
    const newCategory = { id: 'newCategory', value: 'Docs' };
    const newFolderId = { value: 'drafts' };
    const document = {
        getElementById: id => ({ newCategory, newFolderId })[id],
        addEventListener: (name, callback) => listeners.set(name, callback),
        createElement: () => ({ get outerHTML() { return '<option>' + this.textContent + '</option>'; } })
    };
    const { load } = folderContext({ activeWorkspace: 'work' }, {
        'work::Docs': { nodes: [{ id: 'drafts', name: 'Drafts' }] },
        'work::Books': { nodes: [{ id: 'read', name: 'Reading' }] }
    }, document);
    load('management.editor', 'management.drop');
    assert.equal(listeners.size, 0);
    load('management.mutations.basic', 'management.mutations.cross-scope', 'management.mutations',
        'management.drop.actions', 'management.drop');
    listeners.get('input')({ target: newCategory });
    assert.match(newFolderId.innerHTML, /Drafts/);
    assert.equal(newFolderId.value, 'drafts');
    newCategory.value = 'Books';
    listeners.get('change')({ target: newCategory });
    assert.match(newFolderId.innerHTML, /Reading/);
    assert.doesNotMatch(newFolderId.innerHTML, /Drafts/);
    assert.equal(newFolderId.value, '');
});

test('bookmark-folders.shared.derived.normalize normalizes lists, languages, and status labels', () => {
    const ctx = makeBaseContext();
    loadInto(ctx, `${BF_DIR}/bookmark-folders.shared.derived.normalize.js`);
    const s = ctx.window.EveBookmarkFolders._shared;
    assert.equal(s.derivedNormalizeReady, true);
    assert.deepEqual([...s.uniqueNonEmpty([' Sci-Fi ', 'sci-fi', '', null, 'Action'])], ['Sci-Fi', 'Action']);
    assert.deepEqual([...s.splitLibraryFieldValues('Action | Drama; action / Comedy, ')], ['Action', 'Drama', 'Comedy']);
    assert.deepEqual([...s.splitLibraryFieldValues(['A', 'a', 'B'])], ['A', 'B']);

    assert.equal(s.normalizeLanguageLabel('english'), 'EN');
    assert.equal(s.normalizeLanguageLabel('jpn'), 'JA');
    assert.equal(s.normalizeLanguageLabel('korean'), 'KO');
    assert.equal(s.normalizeLanguageLabel('zh'), 'ZH');
    assert.equal(s.normalizeLanguageLabel('es'), 'ES');
    assert.equal(s.normalizeLanguageLabel('brazilian portuguese'), 'Brazilian Portuguese');
    assert.equal(s.normalizeLanguageLabel('   '), '');

    assert.equal(s.normalizeStatusLabel('plan_to_read'), 'Plan to Read');
    assert.equal(s.normalizeStatusLabel('in_progress'), 'Reading');
    assert.equal(s.normalizeStatusLabel('finished'), 'Completed');
    assert.equal(s.normalizeStatusLabel('paused'), 'On Hold');
    assert.equal(s.normalizeStatusLabel('dropped'), 'Dropped');
    assert.equal(s.normalizeStatusLabel('custom-watch_list'), 'Custom Watch List');
    assert.equal(s.normalizeStatusLabel(''), '');
});

test('bookmark-folders.shared.derived.metrics extracts tags, genres, ratings, confidence, progress, and year', () => {
    const ctx = makeBaseContext();
    loadInto(ctx, `${BF_DIR}/bookmark-folders.shared.derived.normalize.js`);
    loadInto(ctx, `${BF_DIR}/bookmark-folders.shared.derived.metrics.js`);
    const s = ctx.window.EveBookmarkFolders._shared;
    assert.equal(s.derivedMetricsReady, true);

    const link = { tags: ['Fav', 'Mecha'], language: 'eng', status: 'unread', priority: 'high' };
    const entry = {
        tags: 'mecha, Classic',
        genre: 'Sci-Fi; Drama',
        genres: ['Drama', 'Mystery'],
        author: 'Alice',
        writer: 'Bob',
        languages: 'Japanese',
        libraryStatus: { label: 'completed' },
        derivedRatings: { hybrid10: 8.7, confidence: 8.5 },
        novelChapter: 42,
        demographic: 'Seinen',
        releaseDate: '2021-07-14T00:00:00Z',
    };
    assert.deepEqual([...s.getDerivedTagValues(link, entry)], ['Fav', 'Mecha', 'Classic']);
    assert.deepEqual([...s.getDerivedGenreValues(entry)], ['Sci-Fi', 'Drama', 'Mystery']);
    assert.deepEqual([...s.getDerivedAuthorValues(entry)], ['Alice', 'Bob']);
    assert.deepEqual([...s.getDerivedLanguageValues(link, entry)], ['EN', 'JA']);
    assert.equal(s.getDerivedStatusValue(link, entry), 'Completed');
    assert.equal(s.getDerivedStatusValue(link, {}), 'Plan to Read');
    assert.equal(s.getDerivedRatingValue(link, entry), 8.7);
    assert.equal(s.getDerivedRatingValue(link, {}), 8);
    assert.equal(s.getDerivedRatingValue({}, {}), null);
    assert.equal(s.getDerivedConfidenceValue(entry), 0.85);
    assert.equal(s.getDerivedConfidenceValue({ confidence: 0.4 }), 0.4);
    assert.equal(s.getDerivedConfidenceValue({}), null);
    assert.equal(s.getDerivedProgressValue(entry), 42);
    assert.equal(s.getDerivedProgressValue({ chapter: 0 }), null);
    assert.equal(s.getDerivedDemographicValue(entry), 'Seinen');
    assert.equal(s.getDerivedPublicationValue({ publicationYear: 1999.8 }), 1999);
    assert.equal(s.getDerivedPublicationValue(entry), 2021);
    assert.equal(s.getDerivedPublicationValue({ publicationYear: 1700 }), null);

    // Facade warns when buckets missing, succeeds once all three helpers ready.
    loadInto(ctx, `${BF_DIR}/bookmark-folders.shared.derived.js`);
    assert.equal(ctx._warnings.length, 1);
    assert.equal(s.derivedReady, undefined);
    s.derivedBucketsReady = true;
    loadInto(ctx, `${BF_DIR}/bookmark-folders.shared.derived.js`);
    assert.equal(s.derivedReady, true);
});

test('smart-view-registry.records resolves link IDs, reveals matches, and saves reusable views', () => {
    const opened = [];
    const savedViews = [];
    let dashboardRenders = 0;
    const bulkState = { cleared: 0, added: [], mode: false, updated: 0 };
    const ctx = makeBaseContext({
        renderDashboard: () => { dashboardRenders += 1; },
        window: {
            EveBookmarkFolders: { _shared: { getScopedNodes: () => [{ id: 'f1' }], getLibraryEntryForLink: () => ({ ok: true }) } },
            EveBulkToolbar: {
                getScopeLinkIdsForFolder: (cat, ws, fid) => (fid === 'folder_direct' ? ['L1', 'L2'] : []),
                clearSelection: () => { bulkState.cleared += 1; },
                addSelectedIds: (ids) => { bulkState.added.push(...ids); },
                setBulkMode: (m) => { bulkState.mode = m; },
                updateBulkUI: () => { bulkState.updated += 1; },
            },
            EveSmartViewRegistry: {
                _shared: {
                    text: (v, d) => (v == null || String(v).trim() === '' ? d : String(v).trim()),
                    normalizeList: (v) => (Array.isArray(v) ? v : []),
                    normalizeKey: (v) => String(v || '').toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, ''),
                    normalizeReusableCriteria: (c) => (c && c.dimension ? c : null),
                    getLiveLinks: () => [
                        { id: 'L10', workspace: 'main', category: 'Anime' },
                        { id: 'L11', workspace: 'other', category: 'Anime' },
                    ],
                },
                evaluateViewFromIndex: () => null,
                evaluateView: (view, evalCtx) => evalCtx.activeLinks,
                parseCriteriaPrompt: (raw) => (raw === 'status:reading' ? { dimension: 'status', value: 'Reading' } : {}),
                openSmartViewRecord: (rec) => opened.push(rec.title),
                saveCardView: (ws, cat, payload) => {
                    savedViews.push({ ws, cat, payload });
                    return { ok: true, view: payload };
                },
            },
        },
    });
    loadInto(ctx, `${BF_DIR}/smart-view-registry.records.js`);
    const api = ctx.window.EveSmartViewRegistry;

    assert.deepEqual([...api.getSmartViewRecordLinkIds({
        workspaceId: 'main', categoryName: 'Anime', provenance: { smartViewFolderId: 'folder_direct' },
    })], ['L1', 'L2']);

    const critRec = { title: '[Reading]', workspaceId: 'main', categoryName: 'Anime', provenance: { criteria: 'status:reading' } };
    assert.deepEqual([...api.getSmartViewRecordLinkIds(critRec)], ['L10']);

    const rev = api.revealSmartViewRecord(critRec);
    assert.equal(rev.ok, true);
    assert.equal(rev.count, 1);
    assert.equal(opened.length, 1);
    ctx._timers[0].fn();
    assert.deepEqual(bulkState.added, ['L10']);
    assert.equal(bulkState.mode, true);
    assert.equal(bulkState.updated, 1);
    assert.match(ctx._toasts[0].msg, /Selected 1 matching bookmark\./);

    const already = api.saveSmartViewRecordAsCardView({ provenance: { smartViewUserId: 'sv_1' } });
    assert.equal(already.alreadySaved, true);
    const bad = api.saveSmartViewRecordAsCardView({ title: 'BuiltIn', provenance: { builtIn: true, criteria: 'status:reading' } });
    assert.equal(bad.ok, false);

    const saved = api.saveSmartViewRecordAsCardView(critRec);
    assert.equal(saved.ok, true);
    assert.equal(savedViews[0].payload.label, 'Reading');
    assert.equal(dashboardRenders, 1);
});

test('bookmark-folders.shared.derived.buckets puts every boundary in the right bucket', () => {
    const ctx = makeBaseContext();
    loadInto(ctx, `${BF_DIR}/bookmark-folders.shared.derived.buckets.js`);
    const s = ctx.window.EveBookmarkFolders._shared;
    const coarse = Object.fromEntries('ABCDEFGHIJKLMNOPQRSTUVWXYZ'.split('').map((c) => [c, s.getCoarseTitleBucket(c)]));
    assert.deepEqual(coarse, {
        A: 'A-C', B: 'A-C', C: 'A-C', D: 'D-F', E: 'D-F', F: 'D-F', G: 'G-I', H: 'G-I', I: 'G-I',
        J: 'J-L', K: 'J-L', L: 'J-L', M: 'M-O', N: 'M-O', O: 'M-O', P: 'P-R', Q: 'P-R', R: 'P-R',
        S: 'S-U', T: 'S-U', U: 'S-U', V: 'V-Z', W: 'V-Z', X: 'V-Z', Y: 'V-Z', Z: 'V-Z'
    });
    assert.equal(s.getCoarseTitleBucket('0-9'), '0-9');
    assert.equal(s.getCoarseTitleBucket('#'), '#');
    assert.deepEqual(['dune', '  ', '9 lives', '¿Qué?'].map(s.getTitleInitial), ['D', '#', '0-9', '#']);
    assert.deepEqual([9, 8.99, 8, 7, 6.9, 5, 4.9, NaN].map(s.getRatingBucketLabel),
        ['9+', '8-8.9', '8-8.9', '7-7.9', '5-6.9', '5-6.9', 'Under 5', '']);
    assert.deepEqual([0.9, 0.75, 0.74, 0.5, 0.01, 0].map(s.getConfidenceBucketLabel),
        ['0.90+', '0.75-0.89', '0.50-0.74', '0.50-0.74', 'Below 0.50', '']);
    assert.deepEqual([500, 499, 200, 100, 50, 10, 9].map(s.getProgressBucketLabel),
        ['500+ Units', '200-499 Units', '200-499 Units', '100-199 Units', '50-99 Units', '10-49 Units', 'Under 10 Units']);
    assert.equal(s.getPublicationBucketLabel(1999), '1990s');
    const day = 24 * 60 * 60 * 1000;
    const ago = (ms) => ({ lastVisited: Date.now() - ms });
    assert.deepEqual([ago(1000), ago(2 * day), ago(10 * day), ago(100 * day), ago(400 * day)].map(s.getDerivedTimelineBucket),
        ['Today', 'This Week', 'This Month', 'This Year', 'Older']);
    assert.equal(s.getDerivedTimelineBucket({}), null);
});

test('smart-view-registry.shared flags duplicate URLs and merge modes', () => {
    const ctx = makeBaseContext({ window: { location: { origin: 'https://eve.local' } } });
    ctx.URL = URL;
    loadInto(ctx, `${BF_DIR}/smart-view-registry.shared.js`);
    const s = ctx.window.EveSmartViewRegistry._shared;
    const counts = s.buildDuplicateUrlCounts([
        { url: 'https://www.Example.com/a#top' }, { url: 'https://example.com/a/' }, { url: 'https://example.com/b' }, { url: '' }
    ]);
    assert.equal(counts.get('https://example.com/a'), 2);
    assert.equal(counts.get('https://example.com/b'), 1);
    assert.deepEqual([...s.getMergeStateValues({ url: 'https://example.com/a' }, null, counts)], ['Duplicate Suspect']);
    assert.deepEqual([...s.getMergeStateValues({ url: 'https://example.com/b' }, null, counts)], ['No Merge History']);
    const merged = { url: 'https://example.com/b', notes: '=== Bookmark Merge ===\nMode: injected, notes-only' };
    assert.deepEqual([...s.getMergeStateValues(merged, null, counts)], ['Merge History', 'Injected Library Merge', 'Notes-Only Merge']);
});

function smartViews(index) {
    const ctx = makeBaseContext({ window: {
        EveOS: { DatapackIndex: index }, eveState: { config: {} }
    }, globals: { URL } });
    for (const name of ['shared', 'store', 'groups']) {
        loadInto(ctx, BF_DIR + '/smart-view-registry.' + name + '.js');
    }
    return ctx.window.EveSmartViewRegistry;
}

test('Smart Views use exact status filters and prefer a live bookmark over its indexed copy', () => {
    const live = { id: 'a', title: 'Revised Atlas' };
    const api = smartViews({
        getExactBookmarkLinkIds: () => ['a', 'b'],
        getIndexedBookmarkRecordByLinkId: id => ({
            title: 'Indexed ' + id, path: { linkId: id }, library: { status: 'Reading' }
        })
    });
    const context = { activeLinks: [live], getCachedEntry: link => link.id === 'a' ? { status: 'Read' } : null };
    const select = status => api.evaluateViewFromIndex({ criteria: { status } }, context);
    const read = select(' READ ');
    assert.equal(read.length, 1);
    assert.equal(read[0], live);
    const reading = select('reading');
    assert.equal(reading.length, 1);
    assert.equal(reading[0].title, 'Indexed b');
});

test('Smart View origin groups keep direct and inherited bookmarks separate', () => {
    const api = smartViews();
    const activeLinks = [
        { id: 'a', workspace: 'main', category: 'Books' },
        { id: 'b', workspace: 'sub', category: 'Books', inheritedFromWorkspaceId: 'sub' }
    ];
    const groups = api.buildGhostGroups({ activeLinks, workspaceId: 'main', categoryName: 'Books' });
    const origin = groups.find(group => group.groupKey === 'origin_scope');
    const byLabel = Object.fromEntries(origin.buckets.map(bucket => [bucket.label, [...bucket.links].map(link => link.id)]));
    assert.deepEqual(byLabel, { 'Direct Card Item': ['a'], 'Child Tab Item': ['b'] });
});
