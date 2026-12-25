'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function loadDeltaSandbox() {
    const events = [];
    const sandbox = {
        window: {},
        console: { log() {}, warn() {}, error() {} },
        links: [{ id: 'a', url: 'https://a.test', pinned: true }],
        bookmarkFolders: { 'main::Reading': { nodes: [{ id: 'f1', name: 'One' }] } },
        quickPins: [{ targetType: 'bookmark', targetId: 'a' }],
        config: { themeMode: 'dark' },
        EveStorageRuntime: { coreStorage: { marker: 'runtime' } },
        CustomEvent: class CustomEvent { constructor(type, init) { this.type = type; this.detail = init?.detail; } },
        dispatchEvent: (ev) => events.push(ev),
        Date, Math, JSON, Object, Array, String, Number
    };
    sandbox.window = sandbox;
    sandbox.constellationDetachedChains = { c1: true };
    vm.createContext(sandbox);
    vm.runInContext(fs.readFileSync(path.join(ROOT, 'js/modules/core/storage.delta.js'), 'utf8'), sandbox, { filename: 'storage.delta.js' });
    return { sandbox, events };
}

function loadFaviconSandbox(opts = {}) {
    const storage = new Map(Object.entries(opts.storage || {}));
    const nowValue = { current: opts.now || 1_700_000_000_000 };
    const FakeDate = { now: () => nowValue.current };
    const sandbox = {
        window: {},
        document: {
            createElement: (tag) => ({ tagName: tag, style: {}, className: '', textContent: '' })
        },
        localStorage: {
            getItem: (k) => (storage.has(k) ? storage.get(k) : null),
            setItem: (k, v) => storage.set(k, String(v))
        },
        location: { protocol: opts.protocol || 'http:' },
        URL, encodeURIComponent, Map, Number, String, Math, Object, Array, JSON, Date: FakeDate,
        console: { log() {}, warn() {}, error() {} }
    };
    sandbox.window = sandbox;
    if (opts.cache) sandbox.EveFaviconCache = opts.cache;
    vm.createContext(sandbox);
    vm.runInContext(fs.readFileSync(path.join(ROOT, 'js/modules/core/favicon-utils.js'), 'utf8'), sandbox, { filename: 'favicon-utils.js' });
    return { utils: sandbox.EveFaviconUtils, storage, nowValue };
}

test('storage.delta sanitizes snapshots, builds config/data deltas, caps >300 changes, and dispatches mutations', () => {
    const { sandbox, events } = loadDeltaSandbox();
    assert.equal(sandbox.getCoreStorage().marker, 'runtime');
    const snap = sandbox.buildCoreStateSnapshot();
    assert.equal('pinned' in snap.links[0], false);
    assert.equal(sandbox.links[0].pinned, true);

    const cyclic = {};
    cyclic.self = cyclic;
    assert.match(sandbox.buildStateSignature(cyclic), /^unstable:/);

    const cfgDelta = sandbox.buildConfigDelta(
        { themeMode: 'dark', workspaces: [{ id: 'main', subTabs: [{ id: 'sub1' }] }] },
        { themeMode: 'light', workspaces: [{ id: 'main', subTabs: [{ id: 'sub2' }] }] }
    );
    assert.equal(cfgDelta.complete, true);
    assert.deepEqual(cfgDelta.changedKeys.sort(), ['themeMode', 'workspaces']);
    assert.deepEqual(cfgDelta.workspaceIds.sort(), ['main', 'sub1', 'sub2']);
    assert.equal(sandbox.buildConfigDelta(null, { themeMode: 'dark' }).complete, false);

    const prev = {
        links: [
            { id: 'l1', workspace: 'main', category: 'Read', folderId: 'f1', title: 'Old' },
            { id: 'l2', workspace: 'main', category: 'Read', title: 'Gone' }
        ],
        bookmarkFolders: { 'main::Read': { nodes: [{ id: 'f1', name: 'OldName' }] } },
        quickPins: [
            { targetType: 'bookmark', targetId: 'l1' },
            { targetType: 'card', targetId: 'ws2::Work' },
            { targetType: 'folder', targetId: 'ws3::Media::fold9' }
        ],
        constellationDetachedChains: { k: 1 }
    };
    const next = {
        links: [
            { id: 'l1', workspace: 'main', category: 'Read', folderId: 'f1', title: 'New' },
            { id: 'l3', workspace: 'alt', category: 'Watch', folderId: 'f2', title: 'Added' }
        ],
        bookmarkFolders: { 'main::Read': { nodes: [{ id: 'f1', name: 'NewName' }, { id: 'f9', name: 'Extra' }] } },
        quickPins: [],
        constellationDetachedChains: { k: 2 }
    };
    const delta = sandbox.buildCoreDataDelta(prev, next);
    assert.equal(delta.complete, true);
    assert.deepEqual(delta.addedLinkIds, ['l3']);
    assert.deepEqual(delta.updatedLinkIds, ['l1']);
    assert.deepEqual(delta.removedLinkIds, ['l2']);
    assert.equal(delta.hasFolderStoreChanges, true);
    assert.equal(delta.hasQuickPinChanges, true);
    assert.equal(delta.hasConstellationChanges, true);
    assert.ok(delta.folderIds.includes('f9') && delta.folderIds.includes('fold9'));
    assert.ok(delta.workspaceIds.includes('ws2') && delta.workspaceIds.includes('ws3'));

    const bigNext = { links: Array.from({ length: 305 }, (_, i) => ({ id: `id-${i}`, workspace: 'main', category: 'Big' })), bookmarkFolders: {}, quickPins: [], constellationDetachedChains: {} };
    const capped = sandbox.buildCoreDataDelta({ links: [], bookmarkFolders: {}, quickPins: [], constellationDetachedChains: {} }, bigNext);
    assert.equal(capped.complete, false);
    assert.equal(capped.linkIds.length, 300);

    assert.equal(sandbox.buildStateMutationMeta(null, null, null), null);
    assert.equal(sandbox.buildStateMutationMeta({ tag: 1 }, delta, cfgDelta).dataDelta, delta);
    sandbox.dispatchStateMutation('  ', { custom: 7 });
    sandbox.dispatchStateMutation('edit', {});
    assert.equal(events.length, 2);
    assert.equal(events[0].detail.source, 'state-mutated');
    assert.equal(events[0].detail.mutationSeq, 1);
    assert.equal(events[1].detail.source, 'edit');
    assert.equal(events[1].detail.mutationSeq, 2);
});

test('favicon-utils normalizes domains, caches failures with TTL, handles image errors, and builds icon HTML', () => {
    const { utils, storage, nowValue } = loadFaviconSandbox({
        protocol: 'file:',
        cache: {
            getSrc(domain) {
                if (domain === 'cached.org') return 'data:image/png;base64,AAA';
                if (domain === 'remote.org') return 'https://icons.duckduckgo.com/ip3/remote.org.ico';
                return '';
            }
        }
    });
    assert.equal(utils.isLocalContext(), true);
    assert.equal(utils.normalizeDomain('WWW.GitHub.COM'), 'github.com');
    assert.equal(utils.isReservedTestDomain('sub.example'), true);
    assert.equal(utils.isReservedTestDomain('app.test'), true);
    assert.equal(utils.isReservedTestDomain('github.com'), false);
    assert.equal(utils.getDomainFromUrl('https://www.docs.rs/path'), 'docs.rs');
    assert.equal(utils.getDomainFromUrl('sub.site.org/a/b'), 'sub.site.org');
    assert.equal(utils.getDomainFromUrl('user@weird:8080/x'), 'weird');
    assert.equal(utils.getDomainFromUrl(''), '');
    assert.equal(utils.buildRemoteUrl('app.test'), '');
    assert.equal(utils.buildRemoteUrl('github.com'), 'https://icons.duckduckgo.com/ip3/github.com.ico');

    utils.markDomainFailure('broken.org');
    assert.equal(utils.hasDomainFailure('broken.org'), true);
    assert.ok(storage.get('eveFaviconFailureCacheV2').includes('broken.org'));
    nowValue.current += 15 * 24 * 60 * 60 * 1000;
    assert.equal(utils.hasDomainFailure('broken.org'), false);

    utils.markDomainFailure('cached.org');
    assert.equal(utils.getSrc('cached.org', 32), 'data:image/png;base64,AAA');
    assert.equal(utils.hasDomainFailure('cached.org'), false);
    assert.match(utils.getSrc('remote.org', 32), /^data:image\/svg\+xml/);
    assert.match(utils.getSrc('foo.example', 32), /^data:image\/svg\+xml/);

    const img = {
        src: 'https://icons.duckduckgo.com/ip3/fail.org.ico',
        currentSrc: 'https://icons.duckduckgo.com/ip3/fail.org.ico',
        style: { display: 'none' },
        dataset: { faviconDomain: 'fail.org', fallbackSrc: 'data:image/svg+xml,fb' },
        onerror: () => {}
    };
    assert.equal(utils.handleImageError(img), true);
    assert.equal(img.dataset.fallbackApplied, '1');
    assert.equal(img.src, 'data:image/svg+xml,fb');
    assert.equal(utils.hasDomainFailure('fail.org'), true);
    assert.equal(utils.handleImageError(img), true);
    assert.equal(img.onerror, null);

    const esc = (s) => String(s || '').replace(/"/g, '&quot;');
    assert.match(utils.buildBookmarkIconHtml({ icon: '🎵', url: 'https://x.org' }, 'T', esc, () => 'x.org', 'L'), /unidex-entry-bookmark-icon-emoji/);
    assert.match(utils.buildBookmarkIconHtml({ icon: 'https://cdn.org/a.png', url: 'https://x.org' }, 'T', esc, () => 'x.org', 'L'), /src="https:\/\/cdn\.org\/a\.png"/);
    assert.match(utils.buildBookmarkIconHtml({ icon: 'https://a.test/x.png', url: 'file:///c:/a.txt' }, 'T', esc, () => '', 'LOCAL'), />LOCAL</);
    assert.match(utils.buildBookmarkIconHtml({ icon: '🔗', url: 'https://cached.org/p' }, 'T', esc, () => 'cached.org', 'L'), /data:image\/png;base64,AAA/);
});
