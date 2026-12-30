'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const root = path.resolve(__dirname, '../..');
const scraper = 'js/modules/features/scraper/';
const sourcePaths = Object.fromEntries(Object.entries({
    core: 'storage/cache-core.js',
    stub: 'core/global-fix-components/stub-factory.js',
    manager: 'wiki/wiki-manager/wiki-manager.js'
}).map(([key, file]) => [key, path.join(root, scraper, file)]));
const sources = Object.fromEntries(Object.entries(sourcePaths).map(([key,file])=>[key,fs.readFileSync(file,'utf8')]));
const data = { searchResults: { sample: { value: 7 } } };
const cache = { entryResults: { sample: { value: 9 } } };
function fixture() {
    const calls = [], pending = new Map();
    const sandbox = {
        console: { log() {}, warn() {}, error() {} }, EventTarget,
        CustomEvent: class extends Event { constructor(type, options) { super(type); this.detail = options?.detail; } },
        document: { readyState: 'loading', dispatchEvent() {}, addEventListener() {} },
        StorageManager: { categoryContext: null, loadHeavyData(key) {
            calls.push(key); return new Promise((resolve, reject) => pending.set(key, { resolve, reject }));
        } },
        CCMaintenance: { init() { calls.push('maintenance'); } }
    };
    sandbox.window = sandbox; vm.createContext(sandbox);
    const load = name => vm.runInContext(sources[name], sandbox, { filename: sourcePaths[name] });
    load('stub'); load('core');
    return { sandbox, calls, pending, load };
}
const tick = () => new Promise(resolve => setImmediate(resolve));
function resolve(h, key) { h.pending.get(key).resolve(key === 'wikiDataStore' ? data : cache); }
async function initialize(h, order) {
    const ready = h.sandbox.CacheCore.init();
    // Attach rejection handling before either IDB completion, including the negative control.
    const result = ready.then(value => ({ value }), error => ({ error }));
    for (const key of order) { resolve(h, key); await tick(); }
    const outcome = await result;
    if (outcome.error) throw outcome.error;
    assert.equal(outcome.value, h.sandbox.CacheCore);
    assert.equal(h.sandbox.CacheCore._initialized, true);
    assert.equal(h.sandbox.CacheCore.wikiDataStore.searchResults.sample.value, 7);
    assert.equal(h.sandbox.CacheCore.wikiCacheStore.entryResults.sample.value, 9);
    assert.equal(h.calls.filter(x => x === 'maintenance').length, 1);
}
const forward = ['wikiDataStore', 'wikiCacheStore'];
const reverse = [...forward].reverse();
const tests = [
    ['absent-manager', async () => initialize(fixture(), forward)],
    ['stub-data-first', async () => { const h = fixture(); h.sandbox.StubFactory.createStubModule('WikiManager'); await initialize(h, forward); }],
    ['stub-cache-first', async () => { const h = fixture(); h.sandbox.StubFactory.createStubModule('WikiManager'); await initialize(h, reverse); }],
    ['noncallable-refresh', async () => { const h = fixture(); h.sandbox.WikiManager = { refreshCacheStores: true }; await initialize(h, forward); }],
    ['ready-manager-receiver-and-render', async () => {
        const h = fixture(), calls = [];
        const manager = { refreshCacheStores() { assert.equal(this, manager); calls.push('refresh'); },
            renderFandomDomainList() { assert.equal(this, manager); calls.push('fandom'); },
            renderWikiEntryList() { assert.equal(this, manager); calls.push('wiki'); } };
        h.sandbox.WikiManager = manager; await initialize(h, forward);
        assert.deepEqual(calls, ['refresh', 'fandom', 'refresh', 'wiki']);
    }],
    ['real-manager-late-handoff', async () => {
        const h = fixture(); h.sandbox.StubFactory.createStubModule('WikiManager'); await initialize(h, reverse);
        h.load('manager'); const manager = h.sandbox.WikiManager;
        assert.equal(typeof manager.refreshCacheStores, 'function'); assert.equal(await manager.init(), manager);
        assert.equal(manager.wikiCacheStore, h.sandbox.CacheCore.wikiCacheStore);
        assert.equal(manager.fandomCacheStore, h.sandbox.CacheCore.wikiDataStore);
        assert.equal(manager._initialized, true);
    }],
    ['storage-rejection-not-hidden', async () => {
        const h = fixture(); const ready = h.sandbox.CacheCore.init();
        const failure = assert.rejects(ready, /fixture-storage-failure/);
        h.pending.get('wikiDataStore').reject(new Error('fixture-storage-failure'));
        resolve(h, 'wikiCacheStore'); await failure; assert.equal(h.sandbox.CacheCore._initialized, false);
    }]
];
(async () => {
    let failed = 0;
    for (const [name, run] of tests) {
        try { await run(); console.log('PASS ' + name); }
        catch (error) { failed++; console.error('FAIL ' + name + ' ' + error.message); }
    }
    if (failed) { console.error('WIKI_CACHE_BOOT_SMOKE_FAIL ' + failed + '/' + tests.length); process.exitCode = 1; }
    else console.log('WIKI_CACHE_BOOT_SMOKE_OK passed=' + tests.length + '/' + tests.length);
})().catch(error => { console.error(error); process.exitCode = 1; });
