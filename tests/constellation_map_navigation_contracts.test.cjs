'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function mapFixture({ state = {}, shared = {}, modules = {}, ...globals } = {}) {
    const ns = {
        _shared: { state, text: (value, fallback = '') => String(value || fallback).trim(), ...shared },
        ...modules
    };
    const ctx = vm.createContext({ URL, EveConstellationMap: ns, ...globals });
    ctx.window = ctx;
    function load(...names) {
        for (const name of names) {
            const file = name === 'index' ? 'index.js' : 'constellation-map.' + name + '.js';
            const filename = path.join(__dirname, '../js/modules/features/constellation-map', file);
            vm.runInContext(fs.readFileSync(filename, 'utf8'), ctx, { filename });
        }
    }
    return { ns, load };
}

test('activating a card selects its workspace before focusing it and closing the map', () => {
    const calls = [];
    const { ns, load } = mapFixture({
        shared: { getConfig: () => ({ activeWorkspace: 'home' }) },
        modules: { closeMap: () => calls.push('close') },
        switchWorkspace: workspace => calls.push(workspace),
        setFocus: category => calls.push(category)
    });
    load('core.actions.navigate');
    const open = workspaceId => ns._coreActionNavigate.activateNode({
        kind: 'category', data: { workspaceId, categoryName: 'Docs' }
    });
    open('work');
    open('home');
    assert.deepEqual(calls, ['work', 'Docs', 'close', 'Docs', 'close']);
});

test('bookmark metadata includes linked progress, preserving the folder and host for unlinked entries', () => {
    const entry = { title: 'Orbit', status: 'Reading', chapter: '9', selectedRating: '8' };
    const { ns, load } = mapFixture({
        shared: { getWorkspaceName: () => 'Home' },
        EveBookmarkFolders: { getFolderNameForLink: () => 'Shelf' },
        EveLibrary: { ConnectionsAPI: { getLinkedEntry: id => id === 'one' ? { entry } : null } }
    });
    load('covers.links');
    const meta = id => ns._coversLinks.getLinkMeta('main', 'Books', { id, url: 'https://www.example.org/book' });
    const location = 'Home / Books / Shelf / example.org';
    assert.equal(meta('one'), location + ' / Library: Orbit | Reading | Ch. 9 | Rating 8');
    assert.equal(meta('two'), location);
});

test('web layout uses direct folder pull and card reactions distinguish folders from links', () => {
    const { ns, load } = mapFixture({ shared: { getMotionTuningValue: () => 1 } });
    load('physics.motion.profiles.dynamics', 'physics.motion.profiles.influence');
    const folder = { kind: 'folder' };
    const profile = { mode: 'web', centerPullScale: 0.5, anchorScaleByKind: { folder: 3 } };
    const pull = ns._physicsMotionProfilesDynamics.getDynamicAnchorPull;
    assert.equal(pull(folder, 0.02, profile), 0.03);
    assert.equal(pull(folder, 0, { mode: 'chain' }), 0.0036);
    const reaction = source => ns._physicsMotionProfilesInfluence.getHierarchyTargetReactionFactor({
        type: 'hierarchy', source, target: { kind: 'category' }
    }, { hierarchyReactionScale: 2 });
    assert.equal(reaction(folder), 0.12);
    assert.equal(reaction({ kind: 'link' }), 0.02);
});

test('only top-level card and workspace branches guide crowded bookmark rows', () => {
    const state = { scope: { scope: 'card' }, nodeIndex: new Map() };
    const { ns, load } = mapFixture({ state });
    load('physics.pass.hierarchy.guides');
    const parents = new Map();
    for (const kind of ['category', 'workspace', 'folder']) {
        state.nodeIndex.set(kind, { id: kind, kind, x: 0, y: 0 });
        parents.set(kind, [{ id: kind + '-folder', kind: 'folder', x: 0, y: 5 },
            ...Array.from({ length: 18 }, (_, i) => ({ id: kind + i, kind: 'link' }))]);
    }
    const guides = ns._physicsHierarchy.buildRootChildGuides(parents);
    assert.deepEqual([...guides.keys()], ['category', 'workspace']);
    assert.equal(guides.get('category').folderAngle, Math.PI / 2);
    assert.equal(guides.get('workspace').rootLinks.length, 18);
});

test('initialization prepares one canvas and attaches effects once when the map is reopened', () => {
    const attached = [], effects = [];
    const canvas = { getContext: () => ({}) };
    const overlay = {
        classList: { add() {} }, style: {}, addEventListener() {},
        querySelector: selector => selector === '[data-map-canvas]' ? canvas : null
    };
    const noop = () => {};
    const { ns, load } = mapFixture({
        document: { createElement: () => overlay, body: { appendChild: el => attached.push(el) } },
        shared: { ensureAuraControls: noop, ensureFxControls: noop, applyMapTheme: noop },
        modules: {
            FX: { manager: { init: el => effects.push(el) } },
            _toolbarMarkup: { buildOverlayMarkup: () => '' }, _events: { bindEvents: noop },
            _render: { renderInspector: noop, updateInspectorCoverState: noop, renderToolbarState: noop }
        }
    });
    load('index', 'toolbar');
    ns.ensureContainer = ns._toolbar.ensureContainer;
    ns.init();
    assert.equal(ns.ready, true);
    assert.deepEqual(attached, [overlay]);
    ns.ensureContainer();
    assert.deepEqual(effects, [overlay]);
    assert.deepEqual(attached, [overlay]);
});
