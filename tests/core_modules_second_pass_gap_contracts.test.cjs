'use strict';
// Second-pass DEX usefulness gaps in core, Modular State Sync and AudioFlix.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const MS = 'js/modules/features/modular-state-sync/';
const plain = value => JSON.parse(JSON.stringify(value));

function loadFile(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

function context(extra = {}) {
    const warnings = [];
    const ctx = vm.createContext({
        console: { warn: message => warnings.push(message), log() {}, info() {}, error() {} },
        setTimeout, clearTimeout, ...extra
    });
    ctx.window = ctx;
    ctx._warnings = warnings;
    return ctx;
}

test('moving a workspace to the root inserts it at the requested position', () => {
    const ctx = context();
    loadFile(ctx, 'js/modules/core/workspace-helpers.js');
    const helpers = ctx.EveWorkspaceHelpers;
    const tree = [{ id: 'a', subTabs: [{ id: 'child', subTabs: [] }] }, { id: 'b', subTabs: [] }];
    const moved = plain(helpers.moveToPosition(tree, 'child', '', 1));
    assert.deepEqual(moved.map(ws => ws.id), ['a', 'child', 'b']);
    assert.deepEqual(moved[0].subTabs, []);
});

test('the sync engine stays uninitialized until its parts are ready', () => {
    const ctx = context({ EveDataStore: { _modularSync: { sharedReady: true, engineSyncReady: true } } });
    loadFile(ctx, MS + 'modular-state-sync.engine.js');
    assert.equal(ctx.EveDataStore._modularSync.engineReady, undefined);
    assert.equal(ctx._warnings.length, 1);
});

test('the sync facade starts on page load when the document is still loading', () => {
    const listeners = [];
    const init = () => {};
    const ctx = context({
        document: { readyState: 'loading' },
        addEventListener: (type, handler) => listeners.push([type, handler]),
        EveDataStore: { _modularSync: { sharedReady: true, engineReady: true, apiReady: true, init } }
    });
    loadFile(ctx, MS + 'modular-state-sync.core.js');
    assert.equal(ctx.EveDataStore._modularSync.facadeReady, true);
    assert.equal(listeners.length, 1);
    assert.equal(listeners[0][0], 'load');
    assert.equal(listeners[0][1], init);
});

test('playlist providers register by lower-case id and fall back to YouTube', () => {
    const ctx = context();
    loadFile(ctx, 'js/modules/features/audioflix/audioflix.playlists.providers.js');
    const providers = ctx.EveAudioflixPlaylistProviders;
    assert.equal(providers.register(' Spotify ', { detect: value => /spotify/.test(value) }), true);
    assert.equal(providers.register('', {}), false);
    assert.equal(providers.get('SPOTIFY').id, 'spotify');
    assert.equal(providers.detect('https://open.spotify.com/playlist/x'), 'spotify');
});

const { makeMiniEl } = require('./helpers/mini_dom_harness.cjs');

function dashboard(extra = {}) {
    const body = makeMiniEl('body');
    const ctx = context({
        URL, normalizeUrl: value => value, config: { activeWorkspace: 'work' },
        HTMLElement: class { static [Symbol.hasInstance](item) { return !!item?.tagName; } },
        document: {
            body, createElement: tag => makeMiniEl(tag),
            getElementById: id => body.querySelector('#' + id),
            querySelectorAll: selector => body.querySelectorAll(selector),
            addEventListener: (name, fn) => body.addEventListener(name, fn),
        },
        location: { protocol: 'https:' }, ...extra,
    });
    for (const name of ['categories.ui', 'events']) loadFile(ctx, 'js/modules/core/' + name + '.js');
    return ctx;
}

function transfer(workspace) {
    const values = new Map();
    const currentTarget = makeMiniEl();
    currentTarget.classList.add('category-card', 'card-drop-target');
    currentTarget.setAttribute('data-card-workspace', workspace);
    return {
        currentTarget, preventDefault() {}, stopPropagation() {},
        dataTransfer: {
            get types() { return [...values.keys()]; },
            setData: (key, value) => values.set(key, value),
            getData: key => values.get(key) || '',
        },
    };
}

test('card drops use one-based positions locally and require confirmation across workspaces', () => {
    const moves = [], writes = [], transfers = [];
    const ctx = dashboard({
        EveCategoryOrder: {
            getOrder: () => ['A', 'B', 'C'],
            moveCategoryToPosition: (...args) => moves.push(args),
        },
        saveConfig: args => writes.push(args),
        moveCategoryCardToWorkspace: (...args) => transfers.push(args),
    });
    const ev = transfer('work');
    ctx.dragCategoryCard(ev, ' work ', ' A ');
    assert.equal(ev.dataTransfer.effectAllowed, 'move');
    assert.equal(ctx.isCategoryCardDragPayload(ev), true);
    ctx.drop(ev, 'A');
    ctx.drop(ev, 'missing');
    ctx.drop(ev, 'C');
    assert.deepEqual(moves, [['work', 'A', 3]]);
    assert.deepEqual(plain(writes), [{ source: 'category-card-reorder', meta: {
        workspaceId: 'work', categoryName: 'A', targetCategoryName: 'C', targetPosition: 3,
    } }]);
    ev.currentTarget.setAttribute('data-card-workspace', 'dest');
    ctx.drop(ev, 'B');
    assert.deepEqual(plain(transfers), [['work', 'A', 'dest', {
        requireConfirm: true, targetCategoryName: 'A', targetPositionCategoryName: 'B',
        source: 'category-card-dropped-on-card',
    }]]);
    ctx.endCategoryCardDrag(ev);
    assert.equal(ev.currentTarget.classList.contains('is-card-title-dragging'), false);
});

test('bulk drops persist surviving IDs, update the duplicate index and skip links already at the root', () => {
    const links = [{ id: 'keep' }, { id: 'merge' }, { id: 'stay', workspace: 'work', category: 'B' }];
    const saved = [], indexed = [], moved = [];
    const ctx = dashboard({
        bulkMode: true, selectedIds: new Set(['merge', 'gone', 'stay']),
        eveState: { links }, saveData: args => saved.push(args),
        EveBookmarkMerge: {
            buildDuplicateLookupForScope: () => indexed,
            addLinkToDuplicateLookup: (lookup, target) => lookup.push(target.id),
            moveOrMergeLinkToScope(link, to) {
                moved.push([link.id, to]);
                return { merged: true, targetId: 'keep', removedIds: [link.id] };
            },
        },
    });
    const ev = transfer('work');
    ctx.drag(ev, 'merge');
    ctx.drop(ev, 'B');
    assert.deepEqual(plain(moved), [['merge', { workspaceId: 'work', categoryName: 'B', folderId: '' }]]);
    assert.deepEqual(indexed, ['keep']);
    assert.deepEqual(plain(saved), [{ forceRender: true, source: 'bookmark-dropped-to-category', meta: {
        workspaceId: 'work', categoryName: 'B', linkIds: ['keep'], mergedLinkIds: ['keep'], removedLinkIds: ['merge'],
    } }]);
    ctx.selectedIds.clear();
    ctx.drag(ev, 'stay');
    ctx.drop(ev, 'B');
    assert.equal(saved.length, 1);
});

test('detached entries and folders retain their identities when dropped onto a card root', () => {
    const actions = [];
    const record = kind => (...args) => actions.push([kind, ...args]);
    const ctx = dashboard({
        EveConstellationMap: { _detached: {
            restoreDetachedLinks: record('links'), restoreDetachedEntry: record('entry'),
        } },
        EveBookmarkFolders: { transferFolderToCategory: record('folder') },
        saveData: () => assert.fail('folder owner handles its own persistence'),
    });
    for (const data of [
        { type: 'detached-link', entryId: 'e', linkId: 'l' },
        { type: 'detached-folder', entryId: 'f' },
        { type: 'folder', id: 'old', sourceWorkspace: 'main', sourceCategory: 'A' },
    ]) {
        const ev = transfer('work');
        ev.dataTransfer.setData('text/plain', JSON.stringify(data));
        ctx.drop(ev, 'B');
    }
    assert.deepEqual(plain(actions), [
        ['links', 'e', ['l'], { workspaceId: 'work', categoryName: 'B', folderId: '' }],
        ['entry', 'f', { workspaceId: 'work', categoryName: 'B', targetParentId: '' }],
        ['folder', 'old', 'main', 'A', 'work', 'B', ''],
    ]);
});

test('card launch confirms unique eligible URLs, caps automatic tabs and recovers blocked destinations', async () => {
    const links = Array.from({ length: 22 }, (_, i) => ({ category: 'A', workspace: 'work', url: 'https://example.org/' + i }));
    const opened = [], closed = [];
    const ctx = dashboard({
        getCategoryLiveLinks: () => [...links, links[0], { ...links[1], workspace: 'elsewhere', url: 'https://wrong.test' },
            { ...links[2], done: true, url: 'https://done.test' },
            ...['javascript:void(0)', 'data:,x', 'https://user@example.org', 'file:///local', 'bad'].map(url => ({ ...links[0], url }))],
        showConfirm: () => false,
        open(url, target) {
            assert.deepEqual([url, target], ['about:blank', '_blank']);
            const i = opened.length;
            opened.push(i);
            if (i === 1) return null;
            const tab = { opener: {}, close: () => closed.push(i), location: { replace(value) {
                assert.equal(tab.opener, null);
                if (i === 2) throw Error('blocked');
                opened[i] = value;
            } } };
            return tab;
        },
    });
    assert.equal((await ctx.launchCategory('A')).cancelled, true);
    assert.equal(opened.length, 0);
    assert.deepEqual(plain(await ctx.launchCategory('A', 'work', true)), { total: 22, opened: 18, blocked: 4 });
    assert.equal(opened.length, 20);
    assert.deepEqual(closed, [2]);
    const panel = ctx.document.getElementById('eve-card-launch-blocked-links');
    const anchors = panel.querySelectorAll('a');
    assert.deepEqual(anchors.map(a => a.href), [1, 2, 20, 21].map(i => links[i].url));
    assert.ok(anchors.every(a => a.rel === 'noopener noreferrer' && a.target === '_blank'));
    panel.querySelector('button').click();
    assert.equal(ctx.document.body.children.length, 0);
});

test('category visibility preserves other workspaces and rebuilds deferred cards only when expanded', () => {
    const card = makeMiniEl(), saves = [], renders = [];
    card.setAttribute('data-card-deferred', '1');
    const ctx = dashboard({
        findCategoryCard: () => card, saveConfig: () => saves.push(1), renderDashboard: () => renders.push(1),
    });
    for (const [fn, key, style] of [
        ['toggleCollapse', 'collapsed', 'collapsed'], ['toggleFolderCollapse', 'foldersCollapsed', 'folders-collapsed'],
        ['toggleLinksCollapse', 'linksCollapsed', 'links-collapsed'],
        ['toggleSubfoldersCollapse', 'subfoldersCollapsed'], ['toggleSublinksCollapse', 'sublinksCollapsed'],
    ]) {
        ctx.config[key] = ['other::X'];
        ctx[fn]('X');
        assert.deepEqual(plain(ctx.config[key]), ['other::X', 'work::X']);
        if (style) assert.equal(card.classList.contains(style), true);
        ctx.config[key].push('X');
        ctx[fn]('X');
        if (style) assert.equal(card.classList.contains(style), false);
        assert.deepEqual(plain(ctx.config[key]), ['other::X']);
    }
    assert.equal(saves.length, 10);
    assert.equal(renders.length, 5);
});

test('dashboard shortcuts leave editing, browser and IME keys alone and Escape clears active selection', () => {
    const calls = [];
    const ctx = dashboard({
        bulkMode: true, openAddModal: () => calls.push('add'), toggleBulkMode: () => calls.push('bulk'),
        closeModals: () => calls.push('modals'), closeAllMenus: () => calls.push('menus'),
        EveDashboardHydrationMemory: {
            recordCardInteraction: (...args) => calls.push(args),
            flushActiveCardDwell: reason => calls.push(reason),
        },
    });
    const body = ctx.document.body;
    const input = makeMiniEl('input', 'search', {
        value: 'q', blur: () => calls.push('blur'), focus: () => calls.push('focus'),
    });
    const pad = makeMiniEl('section', 'scratchpad-container');
    pad.classList.add('open');
    body.append(input, pad);
    const key = (key, options) => body.dispatch('keydown', { key, ...options });
    for (const options of [{ target: input }, { ctrlKey: true }, { metaKey: true }, { isComposing: true },
        { target: makeMiniEl('p', '', { isContentEditable: true }) }]) key('n', options);
    assert.deepEqual(calls, []);
    key('/');
    key('N');
    key('b', { altKey: true });
    ctx.setFocus('Inbox');
    key('Escape', { target: input });
    assert.deepEqual(calls, ['focus', 'add', 'bulk', ['work', 'Inbox', 'focus'], 'modals', 'menus',
        'dashboard-hydration-memory-focus-dwell', 'blur', 'bulk']);
    assert.equal(input.value, '');
    assert.equal(pad.classList.contains('open'), false);
    assert.equal(ctx.focusCategory, null);
});

test('moving a card uses the saved position and keeps cancelled and invalid choices out of storage', async () => {
    const positions = [], saved = [], warnings = [];
    let next = null;
    const ctx = dashboard({
        EveCategoryOrder: {
            getOrder: () => ['X', 'Y', 'Z'],
            moveCategoryToPosition: (...args) => positions.push(args),
        },
        showPrompt: (label, current) => { assert.equal(current, '2'); return next; },
        showToast: (text, kind) => warnings.push(kind), saveConfig: () => saved.push(1),
    });
    for (next of [null, ' ', '4', '0', '3']) await ctx.promptMoveCategory('Y', 0);
    assert.deepEqual(positions, [['work', 'Y', 3]]);
    assert.deepEqual(warnings, ['warning', 'warning']);
    assert.equal(saved.length, 1);
    delete ctx.EveCategoryOrder;
    ctx.getCategoryLiveLinks = () => [{ workspace: 'work', category: 'X' }, { workspace: 'other', category: 'Y' },
        { workspace: 'work', category: 'Z' }];
    ctx.getCategoryStructureSummary = () => null;
    ctx.moveCategory('X', 1);
    ctx.moveCategory('X', 1);
    assert.deepEqual(plain(ctx.config.categoryOrder), ['Z', 'X']);
    assert.equal(saved.length, 2);
});

function groups() {
    const { buildDeepSidebarConfig } = require('../tools/smoke/helpers/sidebar-runtime-fixture.cjs');
    const config = buildDeepSidebarConfig(false);
    const ctx = context({ config });
    loadFile(ctx, 'js/modules/core/workspace-helpers.js');
    for (const part of ['shared', 'order', 'mutations']) {
        loadFile(ctx, 'js/modules/ui/sidebar-groups.' + part + '.js');
    }
    return { config, api: ctx.EveSidebarGroupsRuntime };
}

test('hiding a focused sidebar group clears its overview and keeps nested tabs scoped to their group', () => {
    const { config, api } = groups();
    config.collapsedTabs = ['unrelated'];
    assert.equal(api.setFocusedGroup('groupA', config), 'groupA');
    assert.equal(api.setFocusedGroup('absent', config), 'groupA');
    assert.equal(api.isWorkspaceInFocusedGroup('deepChild', config), true);
    assert.equal(api.isWorkspaceEffectivelyInactive('outside', config), true);
    assert.equal(api.isWorkspaceEffectivelyInactive('deepChild', config), false);
    api.collapseTabsForGroup('groupA', config);
    api.collapseTabsForGroup('groupA', config);
    assert.deepEqual(plain(config.collapsedTabs).sort(), ['child', 'deep', 'grand', 'groupTop', 'unrelated']);
    api.expandTabsForGroup('groupA', config);
    assert.deepEqual(plain(config.collapsedTabs), ['unrelated']);
    config.groupOverviewId = 'groupA';
    assert.equal(api.setGroupHidden('groupA', true, config).collapsed, true);
    assert.equal(api.getFocusedGroupId(config), '');
    assert.equal(config.groupOverviewId, '');
    assert.equal(api.isWorkspaceEffectivelyInactive('deepChild', config), true);
    assert.equal(api.isWorkspaceEffectivelyInactive('outside', config), false);
    api.setGroupHidden('groupA', false, config);
    assert.equal(api.setGroupCollapsed('groupA', false, config).collapsed, false);
});

test('deleting a sidebar group preserves its root order and entire subtree', () => {
    const { config, api } = groups();
    const secondary = api.createGroup({ id: 'second', name: ' New ' }, config);
    assert.equal(api.updateGroup(secondary.id, { name: ' Renamed ' }, config).name, 'Renamed');
    api.collapseAllGroups(config);
    assert.ok(config.sidebarGroups.every(group => group.collapsed));
    api.expandAllGroups(config);
    assert.ok(config.sidebarGroups.every(group => !group.collapsed));
    api.setFocusedGroup('groupA', config);
    assert.equal(api.isGroupEffectivelyInactive(secondary.id, config), true);
    assert.equal(api.deleteGroup('groupA', config), true);
    assert.equal(api.deleteGroup('groupA', config), false);
    assert.equal(api.getFocusedGroupId(config), '');
    assert.deepEqual(plain(api.getManualOrderTokensForParent('', config)),
        ['workspace:groupTop', 'workspace:nextGroupTop', 'workspace:outside', 'group:second']);
    const root = config.workspaces.find(w => w.id === 'groupTop');
    assert.ok(!root.groupId);
    assert.equal(root.subTabs[0].subTabs[0].subTabs[0].subTabs[0].id, 'deepChild');
});

test('ungrouping in the middle preserves both neighboring manual positions without duplicates', () => {
    const { config, api } = groups();
    api.createGroup({ id: 'tail', name: 'Tail' }, config);
    const order = () => plain(api.getManualOrderTokensForParent('', config));
    const before = ['workspace:outside', 'group:groupA', 'group:tail'];
    api.setManualOrderTokensForParent('', before, config);
    assert.deepEqual(order(), before);
    api.deleteGroup('groupA', config);
    assert.deepEqual(order(), ['workspace:outside', 'workspace:groupTop', 'workspace:nextGroupTop', 'group:tail']);
});
