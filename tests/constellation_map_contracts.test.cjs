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
