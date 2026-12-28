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
