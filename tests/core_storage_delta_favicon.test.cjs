'use strict';
const test = require('node:test');
const assert = require('node:assert');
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
    const deltaPath = path.join(ROOT, 'js/modules/core/storage.delta.js');
    vm.runInContext(fs.readFileSync(deltaPath, 'utf8'), sandbox, { filename: deltaPath });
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
        location: { protocol: opts.protocol || 'http:', hostname: opts.hostname || (opts.protocol === 'file:' ? '' : 'eveos.org') },
        URL, encodeURIComponent, Map, Number, String, Math, Object, Array, JSON, Date: FakeDate,
        console: { log() {}, warn() {}, error() {} }
    };
    sandbox.window = sandbox;
    if (opts.cache) sandbox.EveFaviconCache = opts.cache;
    vm.createContext(sandbox);
    const favPath = path.join(ROOT, 'js/modules/core/favicon-utils.js');
    vm.runInContext(fs.readFileSync(favPath, 'utf8'), sandbox, { filename: favPath });
    return { utils: sandbox.EveFaviconUtils, storage, nowValue };
}

test('storage.delta sanitizes snapshots, builds config/data deltas, caps >300 changes, and dispatches mutations', () => {
    const { sandbox, events } = loadDeltaSandbox();
    assert.equal(sandbox.getCoreStorage().marker, 'runtime');
    sandbox.EveCoreStorage = { marker: 'window-primary' };
    assert.equal(sandbox.getCoreStorage().marker, 'window-primary');
    const snap = sandbox.buildCoreStateSnapshot();
    assert.equal('pinned' in snap.links[0], false);
    assert.equal(sandbox.links[0].pinned, true);
    assert.deepEqual(sandbox.sanitizeLinksForStorage(null), []);
    assert.deepEqual(sandbox.sanitizeLinksForStorage([null, 'raw', { id: 'x', pinned: true }]), [null, 'raw', { id: 'x' }]);

    // Clones and scoped key edge cases
    assert.equal(sandbox.cloneCoreStateForDelta(null, '{bad-json'), null);
    assert.equal(sandbox.cloneConfigForDelta(null, '{bad-json'), null);
    assert.equal(sandbox.cloneConfigForDelta({ themeMode: 'amoled' }).themeMode, 'amoled');
    assert.equal(sandbox.getDeltaScopedKey('', ''), 'main::Unsorted');
    assert.deepEqual(sandbox.splitDeltaScopedKey('ws1::Cat::Sub'), { workspaceId: 'ws1', categoryName: 'Cat::Sub' });
    assert.deepEqual(sandbox.splitDeltaScopedKey(''), { workspaceId: 'main', categoryName: 'Unsorted' });
    assert.deepEqual(sandbox.getDeltaFolderNodes([{ id: 'arr1' }]), [{ id: 'arr1' }]);
    assert.deepEqual(sandbox.getDeltaFolderNodes(null), []);

    const cyclic = {};
    cyclic.self = cyclic;
    assert.match(sandbox.buildStateSignature(cyclic), /^unstable:/);

    const cfgDelta = sandbox.buildConfigDelta(
        { themeMode: 'dark', same: 1, workspaces: [{ id: 'main', subTabs: [{ id: 'sub1' }] }], cyc: 1 },
        { themeMode: 'light', same: 1, workspaces: [{ id: 'main', subTabs: [{ id: 'sub2' }] }], cyc: cyclic }
    );
    assert.equal(cfgDelta.complete, true);
    assert.deepEqual(cfgDelta.changedKeys.sort(), ['cyc', 'themeMode', 'workspaces']);
    assert.deepEqual(cfgDelta.workspaceIds.sort(), ['main', 'sub1', 'sub2']);
    assert.equal(sandbox.buildConfigDelta(null, { themeMode: 'dark' }).complete, false);

    const prev = {
        links: [
            { id: 'l1', workspace: 'main', category: 'Read', folderId: 'f1', title: 'Old' },
            { id: 'l2', workspace: 'main', category: 'Read', title: 'Gone' },
            { id: 'same', workspace: 'main', category: 'Read', title: 'Unchanged' }
        ],
        bookmarkFolders: {
            'main::Read': { nodes: [{ id: 'f1', name: 'OldName' }, { id: 'f_same', name: 'Stay' }] },
            'main::Same': { nodes: [{ id: 'fs', name: 'Same' }] }
        },
        quickPins: [
            { targetType: 'bookmark', targetId: 'l1' },
            { targetType: 'card', targetId: 'ws2::Work' },
            { targetType: 'folder', targetId: 'ws3::Media::fold9' },
            { targetType: 'bookmark', targetId: '' }
        ],
        constellationDetachedChains: { k: 1 }
    };
    const next = {
        links: [
            { id: 'l1', workspace: 'main', category: 'Read', folderId: 'f1', title: 'New' },
            { id: 'l3', workspace: 'alt', category: 'Watch', folderId: 'f2', title: 'Added' },
            { id: 'same', workspace: 'main', category: 'Read', title: 'Unchanged' }
        ],
        bookmarkFolders: {
            'main::Read': { nodes: [{ id: 'f1', name: 'NewName' }, { id: 'f_same', name: 'Stay' }, { id: 'f9', name: 'Extra' }] },
            'main::Same': { nodes: [{ id: 'fs', name: 'Same' }] }
        },
        quickPins: [],
        constellationDetachedChains: { k: 2 }
    };
    const delta = sandbox.buildCoreDataDelta(prev, next);
    assert.equal(delta.complete, true);
    assert.deepEqual(delta.addedLinkIds, ['l3']);
    assert.deepEqual(delta.updatedLinkIds, ['l1']);
    assert.deepEqual(delta.removedLinkIds, ['l2']);
    assert.equal(delta.linkIds.includes('same'), false);
    assert.equal(delta.hasFolderStoreChanges, true);
    assert.equal(delta.hasQuickPinChanges, true);
    assert.equal(delta.hasConstellationChanges, true);
    assert.equal(delta.folderIds.includes('f_same'), false);
    assert.ok(delta.folderIds.includes('f1') && delta.folderIds.includes('f9') && delta.folderIds.includes('fold9'));
    assert.ok(delta.workspaceIds.includes('ws2') && delta.workspaceIds.includes('ws3') && delta.workspaceIds.includes('alt'));
    assert.ok(delta.categoryNames.includes('Watch') && delta.categoryNames.includes('Read'));

    const sameDelta = sandbox.buildCoreDataDelta(next, next);
    assert.equal(sameDelta.hasFolderStoreChanges, false);
    assert.equal(sameDelta.hasQuickPinChanges, false);
    assert.equal(sameDelta.hasConstellationChanges, false);
    assert.equal(sameDelta.linkIds.length, 0);

    const bigNext = { links: Array.from({ length: 305 }, (_, i) => ({ id: `id-${i}`, workspace: 'main', category: 'Big' })), bookmarkFolders: {}, quickPins: [], constellationDetachedChains: {} };
    const capped = sandbox.buildCoreDataDelta({ links: [], bookmarkFolders: {}, quickPins: [], constellationDetachedChains: {} }, bigNext);
    assert.equal(capped.complete, false);
    assert.equal(capped.linkIds.length, 300);

    assert.equal(sandbox.buildStateMutationMeta(null, null, null), null);
    assert.equal(sandbox.buildStateMutationMeta({ tag: 1 }, delta, cfgDelta).dataDelta, delta);
    assert.equal(sandbox.buildStateMutationMeta(null, null, cfgDelta).configDelta, cfgDelta);
    sandbox.dispatchStateMutation('  ', { custom: 7 });
    sandbox.dispatchStateMutation('edit', {});
    assert.equal(events.length, 2);
    assert.equal(events[0].detail.source, 'state-mutated');
    assert.equal(events[0].detail.custom, 7);
    assert.equal(events[0].detail.mutationSeq, 1);
    assert.equal(events[1].detail.source, 'edit');
    assert.equal(events[1].detail.mutationSeq, 2);
});

test('favicon-utils normalizes domains, caches failures with TTL, handles image errors, and builds icon HTML', () => {
    const httpBox = loadFaviconSandbox({
        protocol: 'http:',
        storage: { eveFaviconFailureCacheV2: JSON.stringify({ 'stale.org': 1, 'fresh.org': 1_700_000_000_000 }) }
    });
    assert.equal(httpBox.utils.isLocalContext(), false);
    assert.equal(httpBox.utils.hasDomainFailure('stale.org'), false);
    assert.equal(httpBox.utils.hasDomainFailure('fresh.org'), true);
    assert.match(httpBox.utils.getSrc('github.com', 32), /^data:image\/svg\+xml/);
    assert.equal(httpBox.utils.getSrc('', 32), '');
    assert.equal(httpBox.utils.getBestEffortSrc('', 32), '');
    assert.match(httpBox.utils.getBestEffortSrc('fresh.org', 32), /^data:image\/svg\+xml/);
    httpBox.utils.clearDomainFailure('fresh.org');
    assert.equal(httpBox.utils.hasDomainFailure('fresh.org'), false);

    // A failure that expires during the session is pruned from the persisted cache, not just from memory.
    const ttlBox = loadFaviconSandbox({ protocol: 'http:' });
    ttlBox.utils.markDomainFailure('flaky.org');
    assert.deepEqual(Object.keys(JSON.parse(ttlBox.storage.get('eveFaviconFailureCacheV2'))), ['flaky.org']);
    ttlBox.nowValue.current += 15 * 24 * 60 * 60 * 1000;
    assert.equal(ttlBox.utils.hasDomainFailure('flaky.org'), false);
    assert.deepEqual(JSON.parse(ttlBox.storage.get('eveFaviconFailureCacheV2')), {});

    // Corrupted localStorage entry degrades safely.
    const corruptBox = loadFaviconSandbox({ protocol: 'http:', storage: { eveFaviconFailureCacheV2: '{bad' } });
    assert.equal(corruptBox.utils.hasDomainFailure('any.org'), false);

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
    assert.equal(utils.handleImageError(null), false);

    const esc = (s) => String(s || '').replace(/"/g, '&quot;');
    assert.match(utils.buildBookmarkIconHtml({ icon: '🎵', url: 'https://x.org' }, 'T', esc, () => 'x.org', 'L'), /unidex-entry-bookmark-icon-emoji/);
    assert.match(utils.buildBookmarkIconHtml({ icon: 'https://cdn.org/a.png', url: 'https://x.org' }, 'T', esc, () => 'x.org', 'L'), /src="https:\/\/cdn\.org\/a\.png"/);
    assert.match(utils.buildBookmarkIconHtml({ icon: 'https://a.test/x.png', url: 'file:///c:/a.txt' }, 'T', esc, () => '', 'LOCAL'), />LOCAL</);
    assert.match(utils.buildBookmarkIconHtml({ icon: '🔗', url: 'https://cached.org/p' }, 'T', esc, () => 'cached.org', 'L'), /data:image\/png;base64,AAA/);
});
