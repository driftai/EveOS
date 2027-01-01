'use strict';
// Behavioural contracts for AudioFlix and Scraper lines the DEX usefulness
// sample showed no existing check would notice if removed.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const AF = 'js/modules/features/audioflix/';
const SC = 'js/modules/features/scraper/';
const plain = value => JSON.parse(JSON.stringify(value));

function loadFile(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

function context(extra = {}) {
    const ctx = vm.createContext({
        console: { warn() {}, log() {}, info() {}, error() {} },
        setTimeout, clearTimeout, URL, URLSearchParams, AbortController,
        location: { protocol: 'http:', search: '' },
        addEventListener() {}, removeEventListener() {},
        ...extra
    });
    ctx.window = ctx;
    return ctx;
}

test('AudioFlix volume targets accept legacy ID-only calls and keep namespaces apart', () => {
    const ctx = context();
    loadFile(ctx, AF + 'audioflix.audio.volume-target.js');
    const target = ctx.EveAudioflixVolumeTarget;
    assert.equal(target.ready, true);
    assert.equal(target.allows({ type: 'music' }), true);
    assert.equal(target.allows({ type: 'sound' }, {}), true);
    assert.equal(target.allows({ type: 'music' }, { type: 'music' }), true);
    assert.equal(target.allows({ type: 'music' }, { type: 'soundboard' }), false);
});

test('AudioFlix modules publish their ready APIs', () => {
    const ctx = context({ document: { getElementById: () => null, querySelector: () => null, createElement: () => ({}) } });
    loadFile(ctx, AF + 'audioflix.ui.playlist-import.js');
    loadFile(ctx, AF + 'audioflix.native.provider-capture.js');
    assert.equal(ctx.EveAudioflixPlaylistImportUi.ready, true);
    assert.equal(typeof ctx.EveAudioflixPlaylistImportUi.render, 'function');
    const capture = ctx.EveAudioflixNativeProviderCapture;
    assert.equal(capture.ready, true);
    for (const name of ['start', 'send', 'status', 'stop']) assert.equal(typeof capture[name], 'function', name);
});

test('adding a soundboard group stores it once, case-insensitively, with its parent', () => {
    const state = { soundboardGroups: ['Ambience'] };
    const saves = [];
    const ctx = context({ EveAudioflixGroupTree: { normalizeParents: (groups, parents) => ({ ...parents }) } });
    loadFile(ctx, AF + 'audioflix.state.groups.js');
    const groups = ctx.EveAudioflixStateGroups.create({
        ensure: () => state, text: (value, fallback) => (value == null ? fallback : String(value)),
        scheduleSave: reason => saves.push(reason)
    });
    groups.addSoundboardGroup('Battle', 'Ambience');
    groups.addSoundboardGroup('battle');
    groups.addSoundboardGroup('  ');
    assert.deepEqual(plain(state.soundboardGroups), ['Ambience', 'Battle']);
    assert.deepEqual(plain(state.soundGroupParents), { Battle: 'Ambience' });
    assert.deepEqual(saves, ['audioflix-groups', 'audioflix-groups']);
});

test('a broken inline track resolves its duration probe as 0 without waiting for the timeout', async () => {
    class FakeAudio {
        removeAttribute() {}
        load() {}
        set src(value) { if (value) this.onerror?.(); }
    }
    const ctx = context({ Audio: FakeAudio, setTimeout: () => 0, clearTimeout() {} });
    loadFile(ctx, AF + 'audioflix.transport.js');
    const probe = ctx.EveAudioflixTransport.probeItem({ url: 'data:audio/mp3;base64,AAAA' }, 'music');
    const outcome = await Promise.race([probe, new Promise(done => setImmediate(() => setImmediate(() => done('pending'))))]);
    assert.equal(outcome, 0);
});

test('the CORS proxy list ignores empty or non-string additions', () => {
    const ctx = context();
    loadFile(ctx, SC + 'utils/cors-proxy/components/cpm-state.js');
    const state = ctx.CPMState;
    const before = state._proxies.length;
    assert.equal(state.addProxy(null), undefined);
    assert.equal(state.addProxy(42), undefined);
    assert.equal(state._proxies.length, before);
    assert.equal(state.addProxy('https://proxy.test/?u='), true);
    assert.equal(state._proxies.length, before + 1);
});

test('the protected module registry keeps its control flags on the wrapper', () => {
    const ctx = context();
    loadFile(ctx, SC + 'core/registry-protection-components/rp-proxy.js');
    const target = { _inner: {} };
    const registry = new Proxy(target, ctx.RPProxy.createProxyHandler());
    registry._registering = true;
    registry.someModule = { id: 1 };
    assert.equal(target._registering, true);
    assert.equal(registry._registering, true);
    assert.equal(target._inner._registering, undefined);
    assert.deepEqual(plain(target._inner.someModule), { id: 1 });
});

test('scraper search components publish their globals', () => {
    const ctx = context({ document: { getElementById: () => null } });
    loadFile(ctx, SC + 'storage/cache-wikipedia-components/cw-sync.js');
    loadFile(ctx, SC + 'features/search-manager/search-coordinator-components/sc-managed.js');
    assert.equal(typeof ctx.CWSync, 'object');
    assert.equal(typeof ctx.SearchCoordinatorManaged.init, 'function');
});

test('registry lookups survive recursive or throwing implementations and resume delegation', () => {
    const ctx = context();
    loadFile(ctx, SC + 'core/registry-protection-components/rp-safe.js');
    const owner = { _modules: {}, exists: key => safe.exists(key), get: key => safe.get(key) };
    const safe = ctx.RPSafe.createProtectedRegistry(owner);
    const live = { _initialized: true, version: 'fixture' };
    assert.equal(safe.register('', live), null);
    assert.equal(safe.register('service', live), live);
    assert.equal(owner._modules.service.version, 'fixture');
    assert.equal(owner._modules.service.initialized, true);
    assert.equal(safe.get('service'), live);
    assert.equal(safe.exists('service'), true);
    assert.equal(safe.exists({}), false);
    assert.equal(safe.get(null), null);
    owner.get = owner.exists = owner.isRegistered = () => { throw Error('failed lookup'); };
    assert.equal(safe.isRegistered('service'), true);
    assert.equal(safe.get('service'), live);
    assert.equal(safe.get('unknown'), null);
    owner.get = name => 'ready:' + name;
    owner.exists = () => false;
    assert.equal(safe.get('service'), 'ready:service');
    assert.equal(safe.exists('service'), false);
});

test('proxy bounds recursive methods without blocking a subsequent independent call', () => {
    const ctx = context();
    loadFile(ctx, SC + 'core/registry-protection-components/rp-proxy.js');
    let count = 0;
    const inner = {
        recurse() { count++; return proxy.recurse(); },
        inspect() { throw Error('unavailable'); },
    };
    const proxy = new Proxy({ _inner: inner }, ctx.RPProxy.createProxyHandler());
    assert.equal(proxy.recurse(), null);
    assert.equal(count, 4);
    assert.equal(proxy.inspect(), null);
    inner.inspect = function () { return this === inner; };
    assert.equal(proxy.inspect(), true);
    assert.equal(ctx._registryMethodCalls.recurse, 0);
    assert.equal(ctx._registryMethodCalls.inspect, 0);
});

test('registry startup retries only failed modules across modern and legacy stores', () => {
    for (const legacy of [true, false]) {
        const ctx = context(legacy ? { ModuleRegistry: { modules: {} } } : {});
        loadFile(ctx, SC + 'core/module-registry-fix/mrf-registry.js');
        const registry = ctx.ModuleRegistry;
        let starts = 0, attempts = 0;
        const good = { init() { starts++; } };
        const retry = { init() { if (++attempts === 1) throw Error('try again'); } };
        if (legacy) Object.assign(registry.modules, { good, retry });
        else {
            registry.register('good', good);
            registry.register('retry', retry);
            assert.equal(registry.isRegistered('retry'), true);
            assert.equal(registry.get('retry'), retry);
            assert.equal(registry.isInitialized('retry'), false);
        }
        const total = legacy ? 2 : 3;
        assert.equal(registry.initModule('missing'), false);
        assert.deepEqual(plain(registry.initAllModules()), { success: 1, failed: 1, total });
        assert.deepEqual(plain(registry.initAllModules()), { success: 1, failed: 0, total });
        assert.equal(registry.getAllModules().good.initialized, true);
        assert.equal(starts, 1);
        assert.equal(attempts, 2);
    }
});

test('emergency registration recovers stuck flags and preserves existing global owners', () => {
    const timers = [];
    const ctx = context({
        document: { readyState: 'complete' }, service: { old: true },
        setTimeout() {}, setInterval(fn) { timers.push(fn); },
    });
    loadFile(ctx, SC + 'core/fixes/registry-guard.js');
    const registry = ctx.ModuleRegistry;
    const value = {};
    for (const name of ['_registering', '_checkingExists', '_gettingModule', '_safeRegisterActive']) registry[name] = true;
    timers[0]();
    assert.equal(registry._registering, false);
    assert.equal(registry._checkingExists, false);
    assert.equal(registry._gettingModule, false);
    assert.equal(registry._safeRegisterActive, false);
    assert.equal(registry.register('service', value), value);
    assert.equal(registry.getAllModules().service, value);
    assert.equal(ctx.service.old, true);
    registry.register('fresh', value);
    assert.equal(ctx.fresh, value);
});

test('bulk refresh and clear honor separate confirmation decisions and persist before repaint', async () => {
    const events = [], notices = [];
    const ctx = context({
        PopupManager: { showConfirmation: async () => false },
        confirm: () => false, alert() {},
        CacheCore: {
            wikiDataStore: { old: true }, wikiCacheStore: { old: true },
            saveWikiDataStore() { events.push(['save-data', plain(this.wikiDataStore)]); },
            saveWikiCacheStore() { events.push(['save-cache', plain(this.wikiCacheStore)]); },
            clear() { events.push('clear'); },
        },
        CacheUI: { showToast(message, kind) { notices.push([message, kind]); } },
        CacheFandom: { async updateAllFandomDomains(cb) { cb(1, 2, 'alpha'); events.push('domain'); return 1; } },
        CacheWikipedia: { async updateAllWikiEntries(cb) { cb(2, 3, 'beta'); events.push('wiki'); return 2; } },
        WikiManager: {
            fandomDomains: ['a', 'b'], wikiEntries: ['a', 'b', 'c'],
            renderFandomDomainList: force => events.push(['domains', force]),
            renderWikiEntryList: force => events.push(['articles', force]),
        },
        updateFandomDomainList: () => events.push('refresh-domains'),
        updateWikiEntryList: () => events.push('refresh-entries'),
    });
    loadFile(ctx, SC + 'storage/cache-manager.js');
    assert.deepEqual(plain(await ctx.updateAllCaches()), { cancelled: true });
    ctx.CacheManager.clearCache();
    assert.deepEqual(events, []);
    ctx.PopupManager.showConfirmation = async () => true;
    const stats = await ctx.updateAllCaches();
    assert.deepEqual(plain(stats), { fandomUpdated: 1, wikiUpdated: 2, totalFandom: 2, totalWiki: 3 });
    assert.deepEqual(events.splice(0), ['domain', 'wiki', ['domains', true], ['articles', true]]);
    assert.match(notices[1][0], /1\/2: alpha/);
    assert.match(notices[2][0], /2\/3: beta/);
    assert.equal(notices.at(-1)[1], 'success');
    ctx.confirm = () => true;
    ctx.CacheManager.clearCache();
    assert.deepEqual(events, [['save-data', { searchResults: {} }], ['save-cache', {}], 'clear',
        'refresh-domains', 'refresh-entries']);
});

test('error notices keep text inert, apply a fix to one notice and clean up timers independently', () => {
    const { makeMiniEl } = require('./helpers/mini_dom_harness.cjs');
    const head = makeMiniEl('head'), body = makeMiniEl('body'), jobs = [];
    const ctx = context({
        document: {
            head, body, readyState: 'complete', createElement: tag => makeMiniEl(tag),
            getElementById: id => head.querySelector('#' + id) || body.querySelector('#' + id),
        },
        fixGoogleSearch: () => 'Restored', setTimeout: (fn, delay) => jobs.push({ fn, delay }),
    });
    for (const part of ['components/en-styles', 'components/en-ui-renderer', 'components/en-ui',
        'components/en-core', 'error-notifier']) loadFile(ctx, SC + 'utils/error-handling/notifier/' + part + '.js');
    const message = '<b>untrusted text</b>';
    const notice = ctx.ErrorNotifier.showGoogleSearchError({ message });
    const other = ctx.ErrorNotifier.showError({ title: 'Separate error', message: 'timeout', autoHide: 500 });
    assert.equal(body.children.length, 1);
    assert.equal(notice.querySelector('.error-notification-message').textContent, message);
    assert.equal(notice.querySelector('b'), null);
    const button = notice.querySelector('.error-notification-fix');
    button.click();
    assert.equal(button.disabled, true);
    assert.equal(notice.querySelector('.error-notification-message').textContent, 'Restored');
    assert.equal(notice.querySelector('.error-notification-tips').style.display, 'none');
    assert.equal(jobs[0].delay, 500);
    jobs.shift().fn();
    assert.ok(other.classList.contains('error-notification-hiding'));
    jobs.shift().fn();
    assert.equal(body.children[0].children.length, 1);
    notice.querySelector('.error-notification-close').click();
    assert.equal(jobs[0].delay, 300);
    jobs.shift().fn();
    assert.equal(body.children[0].children.length, 0);
});

test('diagnostics preserve stack traces, structured source lines and plain error values', () => {
    const ctx = context();
    loadFile(ctx, SC + 'utils/error-handling/formatter/error-formatter/ef-formatters.js');
    const format = ctx.ErrorFormatters;
    const values = format.formatErrorArray([{ module: 'search', stack: 'Failure\nDetails' },
        { source: 'fixture', line: 42 }, 'plain', 12, { code: 3 }]);
    assert.equal(values[0].stack, 'Failure\nDetails');
    assert.equal(String(values[0]), 'Error in search: Failure');
    assert.deepEqual(Array.from(values, v => v.message), ['Failure', 'Error in fixture at line 42',
        'plain', '12', '{"code":3}']);
    assert.equal(format.formatErrorArray(null).length, 0);
});

test('domain inference prioritizes known titles before fallback classification', () => {
    const ctx = context();
    loadFile(ctx, SC + 'core/content-inferrer/components/ci-domains.js');
    const infer = ctx.CategoryInferenceDomains.inferCategoriesAndType;
    for (const [host, title, expected] of [
        ['dragonball', 'Kamehameha', 'technique'], ['dragonball', 'Goku', 'Fictional-Character'],
        ['bleach', 'Final Arc', 'story'], ['bleach', 'Bankai', 'technique'],
        ['naruto', 'Sasuke', 'Fictional-Character'], ['onepiece', 'Devil Fruit', 'technique'],
        ['en.wikipedia.org', 'Anime TV series', 'story'], ['en.wikipedia.org', 'Manga character', 'Fictional-Character'],
    ]) assert.equal(infer(title, host).inferredContentType, expected);
    assert.equal(infer('', 'empty').inferredContentType, 'other');
    assert.equal(infer('Plain', 'fixture.invalid').inferredContentType, 'article');
    ctx.TitleInference = { inferContentTypeFromTitle: () => 'event' };
    assert.equal(infer('Plain', 'fixture.invalid').inferredContentType, 'event');
});
