const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const CM_DIR = 'js/modules/features/constellation-map';

function loadInto(ctx, relPath) {
    const abs = path.join(ROOT, relPath);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

function makeContext(overrides = {}) {
    const windowObj = Object.assign({ EveConstellationMap: {} }, overrides.window || {});
    return vm.createContext(Object.assign({
        window: windowObj,
        setTimeout,
        clearTimeout,
        console,
    }, overrides.globals || {}));
}

test('constellation-map.shared.state.config exposes frozen presets, palettes, and bounds', () => {
    const ctx = makeContext();
    loadInto(ctx, `${CM_DIR}/constellation-map.shared.state.config.js`);
    const cfg = ctx.window.EveConstellationMap._sharedStateConfig;
    assert.deepEqual([...cfg.KIND_ORDER], ['workspace', 'category', 'folder', 'link']);
    assert.equal(cfg.MIN_VIEW_SCALE < cfg.FIT_MAX_SCALE && cfg.FIT_MAX_SCALE < cfg.MAX_VIEW_SCALE, true);
    assert.ok(cfg.AURA_PRESETS.tight.values.cardWidthScale < 1);
    assert.ok(cfg.AURA_PRESETS.wide.values.cardWidthScale > 1);
    assert.deepEqual(
        Object.keys(cfg.MAP_THEME_SITE_COLOR_PALETTES.dark).sort(),
        Object.keys(cfg.MAP_THEME_SITE_COLOR_PALETTES.light).sort(),
    );
    assert.ok(cfg.FX_TUNING_FIELDS.every((f) => f.min <= f.defaultValue && f.defaultValue <= f.max));
    assert.ok(cfg.MOTION_TUNING_FIELDS.every((f) => f.min <= f.defaultValue && f.defaultValue <= f.max));
});

test('constellation-map.render.inspector.runtime.markup truncates and escapes labels', () => {
    const ctx = makeContext({
        window: {
            EveConstellationMap: {
                _shared: {
                    text: (v, d) => (v == null || String(v).trim() === '' ? d : String(v).trim()),
                    escapeHtml: (s) => String(s).replace(/</g, '&lt;').replace(/>/g, '&gt;'),
                },
            },
        },
    });
    loadInto(ctx, `${CM_DIR}/constellation-map.render.inspector.runtime.markup.js`);
    const html = ctx.window.EveConstellationMap._renderInspectorRuntimeMarkup
        .getCompactInspectorMarkup('<VeryLongNodeTitleName>', '<Kind>');
    assert.match(html, /data-map-info-toggle="1"/);
    assert.match(html, /&lt;Kind&gt;/);
    assert.match(html, /&lt;VeryLongNodeT/);
    assert.doesNotMatch(html, /TitleName/);
});

test('constellation-map.core.rewire.targets resolves drop specs, noops, valid sets, and nearest hits', () => {
    const nodes = [
        { id: 'link_1', kind: 'link', radius: 10, x: 10, y: 10, data: { linkId: '1', workspaceId: 'main', categoryName: 'CatA', folderId: 'f1' } },
        { id: 'cat_a', kind: 'category', radius: 24, x: 20, y: 20, data: { workspaceId: 'main', categoryName: 'CatA' } },
        { id: 'cat_b', kind: 'category', radius: 24, x: 100, y: 100, data: { workspaceId: 'main', categoryName: 'CatB' } },
        { id: 'f1', kind: 'folder', radius: 18, x: 30, y: 30, data: { workspaceId: 'main', categoryName: 'CatA', folderId: 'f1' } },
        { id: 'f2', kind: 'folder', radius: 18, x: 50, y: 50, data: { workspaceId: 'main', categoryName: 'CatA', folderId: 'f2', detached: true, detachedEntryId: 'det1' } },
        { id: 'det_link', kind: 'link', radius: 10, x: 0, y: 0, data: { linkId: '9', detached: true } },
    ];
    let hit = null;
    const state = { nodes, transform: { scale: 1 }, rewire: { validTargetIds: new Set() } };
    const ctx = makeContext({
        window: {
            EveConstellationMap: {
                _coreRewire: {
                    state,
                    text: (v, d = '') => (v == null ? d : String(v).trim()),
                    canRewireNode: (n) => !!n && (n.kind === 'link' || n.kind === 'folder'),
                    getDropLabel: (n) => `Drop:${n.id}`,
                    getLiveLinkByNode: (n) => ({ id: n.data.linkId, workspace: n.data.workspaceId, category: n.data.categoryName, folderId: n.data.folderId }),
                    getLinkLocation: (l) => ({ workspaceId: l.workspace, categoryName: l.category, folderId: l.folderId }),
                    getFolderRecord: (n) => ({ id: n.data.folderId, parentId: '' }),
                    getFolderLocation: (n) => ({ workspaceId: n.data.workspaceId, categoryName: n.data.categoryName, parentId: '' }),
                    getHitNode: () => hit,
                    canvasPointFromClient: (x, y) => ({ x, y }),
                    getScreenPoint: (n) => ({ x: n.x, y: n.y }),
                },
            },
        },
    });
    loadInto(ctx, `${CM_DIR}/constellation-map.core.rewire.targets.js`);
    const rw = ctx.window.EveConstellationMap._coreRewire;

    assert.equal(rw.getTargetSpec(nodes[0], nodes[0]), null);
    assert.equal(rw.getTargetSpec(nodes[5], nodes[4]), null); // detached -> detached blocked
    const specCatB = rw.getTargetSpec(nodes[0], nodes[2]);
    assert.equal(specCatB.categoryName, 'CatB');
    assert.equal(rw.isNoopTarget(nodes[0], rw.getTargetSpec(nodes[0], nodes[3])), true);
    assert.equal(rw.isNoopTarget(nodes[0], specCatB), false);
    assert.equal(rw.isNoopTarget(nodes[0], rw.getTargetSpec(nodes[0], nodes[4])), false); // detached target never noop

    const validIds = rw.computeValidTargetIds(nodes[0]);
    assert.equal(validIds.has('cat_a'), true);
    assert.equal(validIds.has('cat_b'), true);
    assert.equal(validIds.has('f1'), false);
    assert.equal(validIds.has('f2'), true);

    assert.equal(rw.buildSelectionIdFromMove(nodes[0], specCatB), 'link_1');
    assert.equal(rw.buildSelectionIdFromMove(nodes[3], rw.getTargetSpec(nodes[3], nodes[2])), 'folder_main_CatB_f1');

    state.rewire.validTargetIds = validIds;
    hit = nodes[2];
    assert.equal(rw.findNearestValidTarget(100, 100, nodes[0]).node.id, 'cat_b');
    hit = null;
    assert.equal(rw.findNearestValidTarget(52, 52, nodes[0]).node.id, 'f2');
    assert.equal(rw.findNearestValidTarget(9000, 9000, nodes[0]), null);
});

test('constellation-map.core.rewire.sync preserves node positions, snaps moved target, and groups selected links', () => {
    const calls = [];
    const toasts = [];
    let dashCount = 0;
    let idleCb = null;
    const state = {
        scope: { id: 'main' },
        infoCollapsed: true,
        selectionIds: null,
        nodes: [
            { id: 'L1', kind: 'link', x: 10, y: 20, vx: 1, vy: 2, radius: 8, data: {}, staticAnchor: { x: 10, y: 20 } },
            { id: 'L2', kind: 'link', x: 30, y: 40, vx: 0, vy: 0, radius: 8, data: {} },
            { id: 'F1', kind: 'folder', x: 200, y: 300, vx: 0, vy: 0, radius: 20, data: {} },
        ],
        rewire: { dragging: true, sourceNodeId: 'L1', validTargetIds: new Set(['F1']), hint: 'move' },
    };
    const ctx = makeContext({
        window: {
            renderDashboard: () => { dashCount += 1; },
            showToast: (m, l) => toasts.push({ m, l }),
            requestIdleCallback: (cb) => { idleCb = cb; return 7; },
            cancelIdleCallback: () => { idleCb = null; },
            EveConstellationMap: {
                _coreRewire: {
                    state,
                    buildGraphData: () => {
                        state.nodes = [
                            { id: 'L1', kind: 'link', x: 0, y: 0, vx: 5, vy: 5, radius: 8, data: {} },
                            { id: 'L2', kind: 'link', x: 0, y: 0, vx: 0, vy: 0, radius: 8, data: {} },
                            { id: 'F1', kind: 'folder', x: 200, y: 300, vx: 0, vy: 0, radius: 20, data: {} },
                        ];
                    },
                    syncMotionAnchors: () => calls.push('anchors'),
                    renderHeader: () => calls.push('header'),
                    renderInspector: () => calls.push('inspector'),
                    renderToolbarState: () => calls.push('toolbar'),
                    requestDraw: () => calls.push('draw'),
                },
            },
        },
    });
    state.selectionIds = vm.runInContext('new Set(["L1", "L2", "F1"])', ctx);
    loadInto(ctx, `${CM_DIR}/constellation-map.core.rewire.sync.js`);
    const rw = ctx.window.EveConstellationMap._coreRewire;

    assert.deepEqual([...rw.getGroupedSourceNodes(state.nodes[0]).map((n) => n.id)], ['L1', 'L2']);
    assert.deepEqual([...rw.getGroupedSourceNodes(state.nodes[2]).map((n) => n.id)], ['F1']);

    rw.refreshGraphAfterMove('L1', { snapToTargetNodeId: 'F1' });
    const l1 = state.nodes.find((n) => n.id === 'L1');
    const l2 = state.nodes.find((n) => n.id === 'L2');
    assert.equal(l2.x, 30);
    assert.equal(l2.y, 40);
    assert.equal(l1.x, 244); // 200 + max(20+24, 42)
    assert.equal(l1.y, 306);
    assert.equal(state.infoCollapsed, true);
    assert.deepEqual(calls, ['anchors', 'header', 'inspector', 'toolbar', 'draw']);
    idleCb();
    assert.equal(dashCount, 1);

    rw.resetTransientRewireState();
    assert.equal(state.rewire.dragging, false);
    assert.equal(state.rewire.hint, '');
    rw.showRewireToast('Moved!', 'info');
    assert.deepEqual(toasts, [{ m: 'Moved!', l: 'info' }]);
});

function mapRuntime(state, modules, overrides = {}) {
    const ctx = makeContext(overrides);
    const ns = ctx.window.EveConstellationMap;
    ns._shared = {
        state, text: (v, fallback = '') => String(v || fallback).trim(),
        escapeHtml: v => String(v).replaceAll('<', '&lt;'), ...ns._shared
    };
    for (const name of modules) loadInto(ctx, CM_DIR + '/constellation-map.' + name + '.js');
    return ns;
}

test('hover respects selection, find cycles through title, metadata and URL, and resets preview time', () => {
    const nodes = [
        { id: 'a', label: 'Sun' }, { id: 'b', label: 'B', meta: 'Sunny' },
        { id: 'c', label: 'C', data: { url: 'https://sun.test' } }
    ];
    const state = {
        nodes, infoEl: {}, searchState: { index: -1 }, findInput: { value: ' SUN ' },
        transform: { scale: 0.5 }, coverPreviewSession: { startedAt: 50 }
    };
    const events = [], centers = [];
    const { _eventState: control } = mapRuntime(state, ['events.state'], { window: { EveConstellationMap: {
        _render: { requestDraw: () => events.push('draw'), renderInspector: () => events.push('info') },
        _view: { centerOnNode: (n, zoom) => centers.push([n.id, zoom]) }
    } } });
    control.setHoveredNode(nodes[0]);
    control.setHoveredNode({ ...nodes[0] });
    assert.deepEqual(events, ['draw', 'info']);
    control.runFind();
    assert.deepEqual([...state.selectionIds], ['a']);
    assert.equal(state.coverPreviewSession.startedAt, 0);
    events.length = 0;
    control.setHoveredNode(nodes[1]);
    assert.deepEqual(events, ['draw']);
    state.transform.scale = 2;
    for (let i = 0; i < 3; i++) control.runFind();
    assert.deepEqual(centers, [['a', 1.28], ['b', 2], ['c', 2], ['a', 2]]);
    state.findInput.value = '<none>';
    control.runFind();
    assert.match(state.infoEl.innerHTML, /&lt;none>/);
    control.setSelectedNode(null);
    state.findInput.value = '';
    control.runFind();
    assert.equal(state.selectionIds.size, 0);
    assert.equal(state.searchState.index, -1);
    assert.equal(state.searchState.matches.length, 0);
});

test('rewire resolves live ownership, rejects no-ops and routes folder moves by category', () => {
    const folder = { id: 'f', kind: 'folder', data: { workspaceId: 'w', categoryName: 'A', folderId: 'child' } };
    const link = { id: 'l', kind: 'link', data: { linkId: 'x', folderId: 'child', categoryName: 'A' } };
    const state = { nodes: [folder, link], rewire: { sourceNodeId: 'l', sourceNodeIds: ['l', 'missing', 'f'] } };
    const calls = [];
    const ns = mapRuntime(state, ['core.rewire.runtime', 'core.rewire.targets', 'core.rewire.moves',
        'core.actions.helpers', 'core.actions', 'render.inspector.core'], { window: {
        links: [{ id: 'x', folderId: 'child' }],
        EveBookmarkFolders: {
            getFolderById: () => ({ parentId: 'root' }),
            moveFolder: (...args) => calls.push(['move', ...args]),
            transferFolderToCategory: (...args) => calls.push(['transfer', ...args])
        }
    } });
    const rw = ns._coreRewire;
    assert.equal(rw.canDetachNodeToRoot(null), false);
    assert.equal(rw.canDetachNodeToRoot(link), true);
    assert.equal(rw.canDetachNodeToRoot(folder), true);
    assert.equal(rw.getArmedSourceCount(), 2);
    assert.match(rw.getDetachHint(link), /explicit detach/);
    assert.match(rw.getDetachHint({ kind: 'link' }), /rewire this chain/);
    assert.equal(ns._coreActions.getPrimaryAction(link).action, 'open-link');
    assert.equal(ns._coreActions.getPrimaryAction({ ...link, data: { audioId: 'a' } }).action, 'play-audio');
    ns._canConstellationRewireNode = rw.canRewireNode;
    const folderActions = ns._renderInspectorCore.getSecondaryActions(folder);
    assert.ok(folderActions.some(a => a.action === 'detach-to-root'));
    const parked = { data: { detached: true, detachedRoot: true, detachedEntryId: 'bin' } };
    assert.equal(rw.isDetachedRootNode(parked), true);
    parked.data.detachedEntryId = ' ';
    assert.equal(rw.isDetachedRootNode(parked), false);
    const actions = ns._renderInspectorCore.getSecondaryActions(link);
    assert.deepEqual(Array.from(actions, a => a.action),
        ['open-folder', 'open-category', 'cancel-rewire', 'detach-to-root', 'detach-to-parking']);
    assert.equal(rw.moveFolderToTarget(folder, { targetParentId: 'root' }), null);
    assert.match(rw.moveFolderToTarget(folder, { targetParentId: 'peer' }).message, /parent folder/);
    assert.match(rw.moveFolderToTarget(folder, { categoryName: 'B', targetParentId: '' }).message, /card root/);
    assert.deepEqual(calls.map(row => row.slice(0, -1)), [
        ['move', 'w', 'A', 'child', 'peer'], ['transfer', 'child', 'w', 'A', 'w', 'B', '']
    ]);
});

test('blob controls clamp numeric input, reject invalid values and restore the configured defaults', () => {
    const ctx = makeContext();
    loadInto(ctx, CM_DIR + '/constellation-map.shared.state.config.js');
    const ns = ctx.window.EveConstellationMap;
    ns._sharedState = { ...ns._sharedStateConfig, state: { blobControls: { mode: 'invalid' } } };
    ns._sharedHelpers = { clamp: (x, min, max) => Math.max(min, Math.min(max, x)) };
    loadInto(ctx, CM_DIR + '/constellation-map.shared.blobs.js');
    const b = ns._sharedBlobs;
    assert.equal(b.getBlobMode(), 'edge');
    assert.equal(b.cycleBlobMode(), 'onion');
    assert.equal(b.toggleBlobLayers(), true);
    assert.equal(b.toggleBlobRootShells(), false);
    assert.equal(b.toggleBlobVisuals(), true);
    assert.equal(b.setBlobTuningValue('padding', -8), 4);
    assert.equal(b.setBlobTuningValue('padding', '60'), 48);
    assert.equal(b.setBlobTuningValue('padding', 'invalid'), 18);
    b.setBlobTuningValue('bridgeWidth', 1.5);
    assert.equal(b.getBlobTuningText('bridgeWidth'), '1.50');
    b.resetBlobControls();
    assert.equal(b.getBlobTuningValue('bridgeWidth'), 1);
    assert.equal(b.isBlobVisualsEnabled(), false);
    assert.match(b.getBlobSummaryText(), /Root shells on.*Layer bands off/);
});

test('hierarchy pushes deeper nodes away without displacing a locked or dragged endpoint', () => {
    const source = { id: 'a', kind: 'link', x: 0, y: 0, vx: 0, vy: 0, data: { depth: 2 } };
    const target = { id: 'b', kind: 'category', x: 300, y: 0, vx: 0, vy: 0 };
    const state = { pointer: {}, chainHierarchyEnabled: true, edges: [{ source, target, type: 'hierarchy' }] };
    const { _physicsTickPasses: pass } = mapRuntime(state, ['physics.pass.edges'], { window: {
        EveConstellationMap: {
            _shared: { isNodeStatic: n => n.locked },
            _physicsHelpers: { getHierarchyTargetReactionFactor: () => 0.5 }
        }
    } });
    const tick = () => pass.runEdgePass({ springStrength: 1 });
    tick();
    assert.deepEqual([source.vx, source.vy, target.vx], [-0.03, 0, 0]);
    state.pointer = { mode: 'node', node: source };
    tick();
    assert.equal(source.vx, -0.03);
    source.locked = true;
    state.pointer = {};
    tick();
    assert.equal(source.vx, -0.03);
    state.edges[0].type = 'tag';
    tick();
    assert.equal(source.vx, -0.03);
    assert.equal(target.vx, -90);
});

test('inspector switches from overview to selected actions and refreshes the toolbar', () => {
    const cold = vm.createContext({ window: {} });
    loadInto(cold, CM_DIR + '/constellation-map.render.inspector.runtime.markup.js');
    assert.equal(typeof cold.window.EveConstellationMap._renderInspectorRuntimeMarkup.getCompactInspectorMarkup, 'function');
    const state = { infoEl: { style: {}, querySelector: () => null }, pointer: {}, canvas: { style: {} } };
    let updates = 0;
    const ns = mapRuntime(state, ['render.inspector.core', 'render.inspector.runtime.markup',
        'render.inspector.runtime.view'], { window: { EveConstellationMap: {
        _shared: {
            getKindDisplayName: String, getScopeText: () => 'All',
            getStaticStateForNode: () => ({}), getNodePolarityState: () => ({}),
            getNodeCoverUrl: () => '', scheduleInspectorCoverRotation() {}
        },
        _renderToolbarHelpers: { renderToolbarState: () => ++updates }
    } } });
    const view = ns._renderInspectorRuntimeView;
    view.renderInspector();
    assert.match(state.infoEl.innerHTML, /Select a node/);
    state.selected = { id: 'b', kind: 'link', label: '<Sky>', data: { folderId: 'f' } };
    view.renderInspector();
    assert.match(state.infoEl.innerHTML, /&lt;Sky>/);
    assert.match(state.infoEl.innerHTML, /data-map-action="open-folder"/);
    assert.equal(updates, 2);
    state.rewire = { enabled: true };
    view.updateCursor();
    assert.equal(state.canvas.style.cursor, 'crosshair');
    state.pointer.mode = 'rewire';
    view.updateCursor();
    assert.equal(state.canvas.style.cursor, 'grabbing');
});

test('disabling a rewire during drag restores the source position and clears armed targets', () => {
    const source = { id: 's', kind: 'link', x: 23, y: 32, vx: 1, vy: 1, data: {} };
    const state = { nodes: [source], rewire: { enabled: false, sourceNodeId: 's', sourceNodeIds: ['s'] } };
    const ns = mapRuntime(state, ['core.rewire.runtime', 'core.rewire.sync', 'core.rewire.moves', 'core.rewire'],
        { window: { EveConstellationMap: {
            _render: { renderInspector() {}, renderToolbarState() {}, requestDraw() {} },
            _coreRewire: { findNearestValidTarget: () => ({ node: { id: 'b' }, spec: { label: 'Books' } }) }
        } } });
    assert.equal(ns._setConstellationRewireEnabled(true), true);
    assert.equal(ns._updateConstellationRewireDrag(1, 1, {}), false);
    Object.assign(state.rewire, { dragging: true, sourceStartX: source.x, sourceStartY: source.y });
    ns._updateConstellationRewireDrag(1, 1, { x: 44, y: 55 });
    assert.deepEqual([source.x, source.y, state.rewire.targetNodeId], [44, 55, 'b']);
    assert.equal(ns._setConstellationRewireEnabled(false), false);
    assert.deepEqual([source.x, source.y, source.vx, source.vy], [23, 32, 0, 0]);
    assert.equal(state.rewire.dragging, false);
    assert.equal(state.rewire.targetNodeId, '');
    assert.equal(state.rewire.sourceNodeIds.length, 0);
});

test('static locks release old anchors and map labels follow the folder, scope and counts', () => {
    const node = { id: 'x', kind: 'link', staticAnchor: { x: 3, y: 4 } };
    const state = { titleEl: {}, scopeEl: {}, statsEl: {}, scope: 'tab', nodes: [node], edges: [] };
    const ns = mapRuntime(state, ['static', 'covers.links', 'render.toolbar.wheel'], {
        window: {
            EveBookmarkFolders: { getFolderNameForLink: () => 'Comics' },
            EveConstellationMap: { _shared: { getWorkspaceName: () => 'Home', getScopeText: s => s.toUpperCase() } }
        }, globals: { URL }
    });
    ns._shared.resetStaticLocks();
    assert.equal(node.staticAnchor, null);
    assert.equal(ns._shared.isNodeStatic(node), false);
    const meta = ns._coversLinks.getLinkMeta('w', 'Reading', { url: 'https://www.example.test/story' });
    assert.match(meta, /Home.*Reading.*Comics.*example\.test/);
    ns._renderToolbarWheel.renderHeader();
    assert.equal(state.scopeEl.textContent, 'TAB');
    assert.equal(state.statsEl.textContent, '1 nodes - 0 edges');
});

test('parking a folder only removes bookmarks from the selected workspace and card', () => {
    const links = [
        { id: 'move', workspace: 'work', category: 'Docs', folderId: 'child' },
        { id: 'home', workspace: 'home', category: 'Docs', folderId: 'child' },
        { id: 'other', workspace: 'work', category: 'Books', folderId: 'root' }
    ];
    const eveState = { links, bookmarkFolders: { 'work::Docs': {
        nodes: [{ id: 'root' }, { id: 'child', parentId: 'root' }, { id: 'keep' }]
    } } };
    const { _detached } = mapRuntime({}, ['detached.store', 'detached.park'], {
        window: { eveState, bookmarkFolders: eveState.bookmarkFolders }
    });
    const entry = _detached.parkFolderSubtree('work', 'Docs', 'root');
    assert.deepEqual(links.map(link => link.id), ['home', 'other']);
    assert.deepEqual(Array.from(entry.folder.links, link => link.id), ['move']);
    assert.deepEqual(Array.from(entry.folder.nodes, node => node.id), ['root', 'child']);
    assert.deepEqual(Array.from(eveState.bookmarkFolders['work::Docs'].nodes, node => node.id), ['keep']);
});

test('parking transfers preserve entry identity in both drag formats', () => {
    const values = {}, events = [];
    const { _detached: drag } = mapRuntime({}, ['detached.drag'], { globals: { setTimeout: fn => fn() } });
    const dataTransfer = { setData(type, value) { values[type] = value; } };
    const event = { dataTransfer, stopPropagation: () => events.push('stop'),
        target: { classList: { add: name => events.push(name) } } };
    drag.handleDetachedLinkDragStart(event, 'one', 'item');
    assert.equal(dataTransfer.effectAllowed, 'move');
    assert.deepEqual(events, ['stop', 'is-dragging']);
    assert.equal(values['text/plain'], values['application/json']);
    assert.deepEqual(JSON.parse(values['text/plain']), { type: 'detached-link', entryId: 'one', linkId: 'item' });
    drag.handleDetachedFolderDragStart(event, 'two', 'folder');
    assert.deepEqual(JSON.parse(values['application/json']), { type: 'detached-folder', entryId: 'two', folderId: 'folder', detachedRoot: true });
});

test('disabled blob rendering does not traverse the graph or touch the canvas', () => {
    const state = { get nodes() { throw new Error('unexpected graph walk'); } };
    const ns = mapRuntime(state, ['render.blobs'], { window: { EveConstellationMap: {
        _shared: { isBlobVisualsEnabled: () => false }
    } } });
    ns._renderBlobs.drawBlobLayers(null);
});
