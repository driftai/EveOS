'use strict';
// Behavioural contracts for Bookmark Folders and API Search lines the DEX
// usefulness sample showed no existing check would notice if removed.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const plain = value => JSON.parse(JSON.stringify(value));

function loadFile(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

function bookmarkFolderScripts() {
    const dir = path.join(ROOT, 'js/config/manifest/scripts.parts');
    const text = fs.readdirSync(dir).map(name => fs.readFileSync(path.join(dir, name), 'utf8')).join('\n');
    return [...new Set(text.match(/features\/bookmark-folders\/[^?'"]*/g))].map(rel => 'js/modules/' + rel);
}

function folders({ bookmarkFolders = {}, fields = {}, links = [], warnings = [] } = {}) {
    const ctx = vm.createContext({
        console: { warn: message => warnings.push(message), log() {}, error() {} },
        setTimeout, clearTimeout,
        resolveLinkById: id => links.find(link => link.id === id) || null,
        document: {
            getElementById: id => fields[id] || null,
            addEventListener() {}, querySelectorAll: () => [],
            createElement: () => ({ get outerHTML() { return `<option value="${this.value}">${this.textContent}</option>`; } })
        }
    });
    ctx.window = ctx;
    ctx.eveState = { config: { activeWorkspace: 'main', workspaces: [{ id: 'main' }, { id: 'work' }] }, bookmarkFolders, links };
    bookmarkFolderScripts().forEach(rel => loadFile(ctx, rel));
    return ctx;
}

test('bookmark folder modules report ready and the mutation facade waits for its parts', () => {
    const ns = folders().EveBookmarkFolders;
    assert.equal(ns.actionsReady, true);
    assert.equal(ns._management.mutationsReady, true);

    const warnings = [];
    const ctx = vm.createContext({ console: { warn: message => warnings.push(message) } });
    ctx.window = ctx;
    ctx.EveBookmarkFolders = { _management: { mutationsBasicReady: true } };
    loadFile(ctx, 'js/modules/features/bookmark-folders/bookmark-folders.management.mutations.js');
    assert.equal(ctx.EveBookmarkFolders._management.mutationsReady, undefined);
    assert.equal(warnings.length, 1);
});

test('a new folder starts at order 0 and its sibling takes the next order', () => {
    const ns = folders().EveBookmarkFolders;
    const first = ns.createFolder({ workspaceId: 'main', categoryName: 'Manga', name: 'Alpha', persist: false });
    const second = ns.createFolder({ workspaceId: 'main', categoryName: 'Manga', name: 'Beta', persist: false });
    const child = ns.createFolder({ workspaceId: 'main', categoryName: 'Manga', name: 'Inner', parentId: first.id, persist: false });
    assert.deepEqual([first.order, second.order, child.order], [0, 1, 0]);
});

test('moving folders out of an empty card leaves the store alone', () => {
    const tree = { nodes: [{ id: 'f1', name: 'Keep', parentId: null, order: 0 }], settings: {} };
    const ctx = folders({ bookmarkFolders: { 'main::Books': tree } });
    const before = plain(ctx.eveState.bookmarkFolders);
    assert.doesNotThrow(() => ctx.EveBookmarkFolders.transferCategoryFolders('main', 'Empty', 'work', 'Books'));
    assert.deepEqual(plain(ctx.eveState.bookmarkFolders), before);
    assert.equal(ctx.window.bookmarkFolders, undefined);
});

test('the editor lists folders from the edited bookmark workspace, not the active one', () => {
    const select = { value: '', innerHTML: '' };
    const fields = { newFolderId: select, newCategory: { value: 'Books' }, editId: { value: 'l1' } };
    const ctx = folders({
        fields,
        links: [{ id: 'l1', workspace: 'work', category: 'Books' }],
        bookmarkFolders: {
            'work::Books': { nodes: [{ id: 'wf', name: 'Work Shelf', parentId: null, order: 0 }], settings: {} },
            'main::Books': { nodes: [{ id: 'mf', name: 'Home Shelf', parentId: null, order: 0 }], settings: {} }
        }
    });
    ctx.EveBookmarkFolders.refreshEditorFolderSelect();
    assert.match(select.innerHTML, /Work Shelf/);
    assert.doesNotMatch(select.innerHTML, /Home Shelf/);
});

test('smart views group merged and duplicate bookmarks under Merge State', () => {
    const ctx = folders();
    const groups = ctx.EveSmartViewRegistry.buildGhostGroups({ activeLinks: [
        { id: 'a', url: 'https://x.test/one', notes: '=== Bookmark Merge ===\nMode: injected' },
        { id: 'b', url: 'https://x.test/two' },
        { id: 'c', url: 'https://x.test/two' }
    ] });
    const merge = groups.find(group => group.groupKey === 'merge_state' || group.key === 'merge_state'
        || JSON.stringify(group).includes('[ Merge State ]'));
    assert.ok(merge, 'merge state group present');
    const text = JSON.stringify(merge);
    for (const label of ['Merge History', 'Injected Library Merge', 'Duplicate Suspect']) assert.match(text, new RegExp(label));
});

test('live provider search keeps successful providers and drops failed ones', async () => {
    const api = {};
    for (const name of ['Core', 'MangaDex', 'Jikan', 'AniList', 'MangaUpdates', 'Kitsu', 'TVmaze', 'iTunes', 'WlnUpdates', 'OpenLibrary', 'ComicK']) api[name] = {};
    const sandbox = { EveOS: { API: api }, console: { log() {}, error() {} } };
    sandbox.window = sandbox;
    vm.createContext(sandbox);
    loadFile(sandbox, 'js/modules/features/api-search/components/api-manager-providers.js');
    const ctx = api.SearchInternals;
    Object.assign(ctx, {
        PROVIDER_KEYS: ['good', 'bad', 'cached'],
        isProviderSource: () => false,
        getProviderList: (sources, key) => sources[key] || [],
        fetchProviderResults: async (query, key) => {
            if (key === 'bad') throw new Error('down');
            return [`${key}:${query}`];
        }
    });
    const result = await ctx.collectLiveResults('dune', null, { cached: ['hit'] });
    assert.deepEqual(plain(result), { good: ['good:dune'], cached: ['hit'] });
});

test('grouped knowledge entries total their per-source counts', () => {
    const sandbox = { EveOS: { API: { SearchInternals: { knowledgeCoreSharedReady: true } } } };
    sandbox.window = sandbox;
    vm.createContext(sandbox);
    loadFile(sandbox, 'js/modules/features/api-search/components/api-knowledge-core.cache.js');
    const ctx = sandbox.EveOS.API.SearchInternals;
    assert.equal(ctx.knowledgeCoreCacheReady, true);
    assert.deepEqual(plain(ctx.summarizeApiGroupProviders([
        { summary: { perSource: { anilist: 2, kitsu: 0 } } },
        { summary: { perSource: { anilist: '3', mangadex: 1 } } },
        null
    ])), { anilist: 5, mangadex: 1 });
    assert.deepEqual(plain(ctx.summarizeApiGroupProviders('nope')), {});
});
