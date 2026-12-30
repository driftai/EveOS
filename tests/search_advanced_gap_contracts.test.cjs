'use strict';
// Behavioural contracts for Advanced Search lines the DEX usefulness sample
// showed no existing check would notice if removed.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const SA = 'js/modules/features/search-advanced/';

function loadFile(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

function context(extra = {}) {
    const ctx = vm.createContext({
        console: { warn() {}, log() {}, info() {}, error() {} }, setTimeout, clearTimeout, URL,
        addEventListener() {}, removeEventListener() {},
        document: { getElementById: () => null, addEventListener() {}, createElement: () => ({}), querySelectorAll: () => [], querySelector: () => null },
        ...extra
    });
    ctx.window = ctx;
    return ctx;
}

function loadSearchAdvanced(extra) {
    const ctx = context(extra);
    const dir = path.join(ROOT, 'js/config/manifest/scripts.parts');
    const text = fs.readdirSync(dir).map(name => fs.readFileSync(path.join(dir, name), 'utf8')).join('\n');
    [...new Set(text.match(/features\/search-advanced\/[^?'"]*/g))].forEach(rel => loadFile(ctx, 'js/modules/' + rel));
    return ctx;
}

test('exact search follows folder descendants only inside the requested card and current snapshot', () => {
    const ctx = loadSearchAdvanced();
    const { Index, IndexShared: { state } } = ctx.EveOS.SearchAdvanced;
    const scope = { workspaceId: 'WORK', categoryName: 'Reading', folderId: 'root' };
    const card = { workspaceId: 'work', categoryName: 'reading' };
    const child = { ...card, type: 'folder', path: { folderId: 'sub' }, provenance: { parentFolderId: 'root' } };
    const book = { ...card, type: 'bookmark', title: 'Stored', path: { folderId: 'sub', linkId: 'a' } };
    state.snapshot = { builtAt: 1, records: [
        child, { ...child, path: { folderId: 'root' }, parentFolderId: 'sub' }, book, book,
        { ...card, type: 'bookmark', parentFolderId: 'root', sourceIdentity: { linkId: 'b' } },
        { ...book, workspaceId: 'home', path: { folderId: 'sub', linkId: 'other-tab' } },
        { ...book, categoryName: 'notes', path: { folderId: 'root', linkId: 'other-card' } },
        { ...book, path: { folderId: 'sibling', linkId: 'c' } }
    ] };
    state.dirty = false;
    assert.deepEqual(Array.from(Index.getExactBookmarkLinkIds(scope)), ['b', 'a']);
    assert.deepEqual(Array.from(Index.getExactBookmarkLinkIds({ ...scope, folderId: '' })), ['a', 'b', 'c']);
    assert.equal(Index.resolveBookmarkLink('a').title, 'Stored');
    state.dirty = true;
    state.lastReason = 'bookmark-deleted';
    assert.deepEqual(Array.from(Index.getExactBookmarkLinkIds(scope)), []);
    assert.equal(Index.resolveBookmarkLink('a'), null);
    const live = { id: 'a', title: 'Edited' };
    ctx.getLiveLinks = () => [live];
    assert.equal(Index.resolveBookmarkLink('a'), live);
    state.snapshot = { builtAt: 2, records: [{ ...book, path: { folderId: 'root', linkId: 'new' } }] };
    state.dirty = false;
    assert.deepEqual(Array.from(Index.getExactBookmarkLinkIds(scope)), ['new']);
    assert.equal(Index.getIndexedBookmarkRecordByLinkId('a'), null);
});

test('card commands keep names and unmatched queries literal while opening only a matching card', async () => {
    const ctx = loadSearchAdvanced();
    const ns = ctx.EveOS.SearchAdvanced;
    const results = {}, meta = { classList: { toggle() {} } };
    ctx.document.getElementById = id => ({ esResults: results, esMeta: meta })[id] || null;
    const ui = ns.Modules.createUiHelpers({});
    const execute = ns.UICommands.create({ byId: ui.byId, getUiHelpers: () => ui });
    const scope = { workspaceId: 'work', categoryName: 'Reading' };
    const card = { type: 'card', title: 'Books <draft> &amp; Notes' };
    const opened = [];
    ns.Navigation = { openCard: target => opened.push(target) };
    ns.Index.search = async (query, selected, options) => {
        assert.equal(selected, scope);
        assert.equal(options.activeVectors.google, false);
        return { records: query === 'books' ? [{ type: 'bookmark' }, card] : [] };
    };
    assert.equal(await execute('> Open Card Books', ui, scope), true);
    assert.deepEqual(opened, [card]);
    assert.match(results.innerHTML, /Books &lt;draft&gt; &amp;amp; Notes/);
    assert.equal(meta.textContent, 'Opened card "' + card.title + '".');
    assert.equal(await execute('> open card <draft> & notes', ui, scope), true);
    assert.match(results.innerHTML, /&lt;draft&gt; &amp; notes/);
    assert.deepEqual(opened, [card]);
});

test('the datapack card editor explains an empty scope', () => {
    const ns = loadSearchAdvanced().EveOS.SearchAdvanced;
    const html = ns._DatapackViewGateway.renderCardEditor([]);
    assert.match(html, /No cards in this scope\./);
    assert.doesNotMatch(html, /nx-dv-card-list/);
});

test('records in another tab are hidden unless the dashboard shows every tab', () => {
    const ctx = loadSearchAdvanced({ eveState: { config: { activeWorkspace: 'main', viewMode: 'grid', workspaces: [{ id: 'main' }, { id: 'work' }] } } });
    const integrity = ctx.EveOS.SearchAdvanced.IndexRuntimeIntegrity;
    const away = integrity.computeVisibility({ workspaceId: 'work', path: { workspaceLabel: 'Work' } });
    assert.equal(away.state, 'hidden');
    assert.equal(away.label, 'Hidden');
    assert.ok(away.reasons.some(reason => /Lives in another tab: Work/.test(reason)));
    ctx.eveState.config.viewMode = 'unidex';
    assert.notEqual(integrity.computeVisibility({ workspaceId: 'work' }).state, 'hidden');
});

test('the cache aggregator reads a datapack snapshot only when its links are readable', () => {
    const ctx = context();
    loadFile(ctx, SA + 'sa-cache-aggregator.scope.js');
    const { getDatapackSnapshot } = ctx.EveOS.SearchAdvanced.CacheAggregatorScope;
    let reads = 0;
    const index = readable => ({ hasReadableLinkSnapshot: () => readable, getSnapshot: () => { reads += 1; return { records: [] }; } });
    assert.equal(getDatapackSnapshot(index(false)), null);
    assert.equal(reads, 0);
    assert.deepEqual(JSON.parse(JSON.stringify(getDatapackSnapshot(index(true)))), { records: [] });
    assert.equal(reads, 1);
});

test('saving datapack macro edits refuses a blank card name', () => {
    const toasts = [], rendered = [];
    const row = {
        getAttribute: name => ({ 'data-workspace-id': 'main', 'data-category-name': 'Books', 'data-order': '1' })[name] || null,
        querySelector: sel => (sel.includes('categoryName') ? { value: '   ' } : { value: '1' })
    };
    const panel = { querySelectorAll: () => [row] };
    const ctx = context({
        showToast: (message, level) => toasts.push([message, level]),
        document: { getElementById: id => (id === 'nxDatapackViewPanel' ? panel : null) }
    });
    loadFile(ctx, SA + 'sa-datapack-view.macro-actions.js');
    const actions = ctx.EveOS.SearchAdvanced.DatapackViewMacroActions.create({
        normalizeWorkspaceId: value => String(value || 'main'),
        normalizeCategoryName: value => String(value || 'Unsorted'),
        getConfig: () => ({ activeWorkspace: 'main' }),
        getCategoryNamesForWorkspace: () => ['Books'],
        resolveCurrentScope: () => ({}),
        renderGateway: () => rendered.push(true)
    });
    assert.equal(actions.saveMacroChanges(), false);
    assert.deepEqual(toasts, [['Card names cannot be blank.', 'error']]);
    assert.deepEqual(rendered, []);
});

test('bookmark worker releases only its own snapshots after concurrent builds and frees failed requests', async () => {
    const workers = [], timers = new Set();
    let throwOnRaw = false, fallbackRuns = 0;
    class WorkerFixture {
        constructor() {
            const raw = vm.createContext({ self: { postMessage: result => {
                queueMicrotask(() => this.onmessage({ data: structuredClone(result) }));
            } } });
            loadFile(raw, SA + 'sa-index.records.worker.js');
            this.raw = raw;
            workers.push(this);
        }
        postMessage(payload) {
            if (throwOnRaw && payload.type === 'buildBookmarkRecordsFromRaw') throw new Error('synthetic clone failure');
            queueMicrotask(() => this.raw.self.onmessage({ data: structuredClone(payload) }));
        }
        terminate() { this.terminated = true; }
    }
    const ctx = context({
        Worker: WorkerFixture,
        setTimeout(fn, duration) {
            const t = setTimeout(() => { timers.delete(t); fn(); }, duration); timers.add(t); return t;
        },
        clearTimeout(t) { timers.delete(t); clearTimeout(t); }
    });
    ctx.EveOS = { SearchAdvanced: { IndexRecordWorkerContext: {
        buildBookmarkWorkerContext: () => ({ workspaces: [{ id: 'main', name: 'Main' }], knownWorkspaceIds: ['main'] })
    } } };
    loadFile(ctx, SA + 'sa-index.records.chunking.js');
    const create = () => ctx.EveOS.SearchAdvanced.IndexRecordChunking.create({
        shared: { readConfig: () => ({ nexusIndexBuildChunkSize: 250 }) },
        local: { buildBookmarkRecords: links => { fallbackRuns++; return links.map(link => ({ id: link.id })); } }
    });
    const links = name => Array.from({ length: 1001 }, (_, i) => ({
        id: name + i, title: name + i, url: 'https://example.test/' + i, workspace: 'main', category: 'Books'
    }));
    const chunker = create();
    const [first, second] = await Promise.all([chunker.buildBookmarkRecordsChunked(links('A')),
        chunker.buildBookmarkRecordsChunked(links('B'))]);
    assert.equal(first.length, 1001);
    assert.equal(second.length, 1001);
    assert.equal(first[0].sourceIdentity.linkId, 'A0');
    assert.equal(second[0].sourceIdentity.linkId, 'B0');
    assert.equal(fallbackRuns, 0);
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(vm.runInContext('contexts.size', workers[0].raw), 0, 'completed rebuilds must not retain raw contexts');

    throwOnRaw = true;
    const result = await create().buildBookmarkRecordsChunked(links('C'));
    assert.equal(result.length, 1001);
    assert.equal(workers[1].terminated, true, 'failed worker is retired rather than retained disabled');
    assert.equal(timers.size, 0, 'both completed and synchronously rejected requests release their deadlines');
});
