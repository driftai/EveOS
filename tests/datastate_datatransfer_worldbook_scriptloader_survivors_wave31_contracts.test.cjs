'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function runFileInVm(relPath, extraGlobals = {}) {
    const abs = path.join(ROOT, relPath);
    const code = fs.readFileSync(abs, 'utf8');
    const win = extraGlobals.window || {};
    const ctx = vm.createContext({
        console,
        setTimeout,
        clearTimeout,
        URL,
        TextEncoder,
        TextDecoder,
        ...extraGlobals,
        window: win
    });
    ctx.globalThis = ctx;
    vm.runInContext(code, ctx, { filename: abs });
    return { ctx, win };
}

test('world-book narration clips and runtime honor ready idempotency guard', () => {
    // world-book.narration.clips.js:L5 — if (clips.ready) return;
    const clips = runFileInVm('js/modules/features/world-book/world-book.narration.clips.js', {
        window: { EveWorldBookNarrationClips: { ready: true, marker: 'preserved' } }
    });
    assert.equal(clips.win.EveWorldBookNarrationClips.marker, 'preserved');
    assert.equal(clips.win.EveWorldBookNarrationClips.split, undefined);

    // world-book.narration.runtime.js:L4 — if (runtime.ready) return;
    // Without EveWorldBookNarrationClips, skipping the guard throws on line 6.
    const runtime = runFileInVm('js/modules/features/world-book/world-book.narration.runtime.js', {
        window: { EveWorldBookNarrationRuntime: { ready: true, marker: 'kept' } }
    });
    assert.equal(runtime.win.EveWorldBookNarrationRuntime.marker, 'kept');
    assert.equal(runtime.win.EveWorldBookNarrationRuntime.snapshot, undefined);
});

test('backup-mismatch scanner guards null directory handle without invoking listDirectoryEntries', async () => {
    // data-transfer.backup-mismatch-report.scan.js:L66 — if (!handle) return;
    let listed = 0;
    const scan = runFileInVm('js/modules/features/data-transfer/data-transfer.backup-mismatch-report.scan.js', {
        window: {
            EveDataTransfer: {
                importParseFsReady: true,
                BackupMismatchReportCore: {
                    makeRecord: (p, payload) => ({ path: p, payload }),
                    buildBackupMismatchReportFromRecords: (records, meta) => ({ records, ...meta })
                },
                readJsonFromFileHandle: async () => ({}),
                listDirectoryEntries: async (handle) => {
                    listed += 1;
                    if (!handle) throw new TypeError('handle must be defined');
                    return [];
                }
            }
        }
    });
    const out = await scan.win.EveDataTransfer.scanBackupMismatchJsonFiles(null);
    assert.equal(listed, 0, 'null handle must short-circuit before calling listDirectoryEntries');
    assert.equal(out.records.length, 0);
    assert.equal(out.scannedFiles, 0);
});

test('data-state captureFolder scopes knowledge contexts to the captured category', () => {
    // data-state.capture.scoped.captures.js:L339 — applyKnowledgeContexts(state, [normalizedCategory]);
    const cap = runFileInVm('js/modules/features/data-state/data-state.capture.scoped.captures.js', { window: {} });
    const factory = cap.win.EveDataStore.CaptureModules.createCaptureScopedCaptureHelpers;
    const filterCalls = [];
    const base = {
        cloneBookmarkFolders: (v) => v,
        captureState: () => ({
            metadata: {},
            bookmarks: { links: [], config: { workspaces: [{ id: 'ws1', name: 'Main' }] }, folders: {}, pins: [] },
            library: { connections: [], categories: {} },
            knowledge: { scopedStorage: { docs: 'keep', other: 'drop' } }
        }),
        normalizeKnowledgeContextKey: (v) => String(v || '').trim().toLowerCase(),
        filterKnowledgeState: (knowledge, contexts) => {
            filterCalls.push(contexts.slice());
            const keep = new Set(contexts);
            return {
                scopedStorage: Object.fromEntries(
                    Object.entries(knowledge.scopedStorage).filter(([k]) => keep.has(k))
                )
            };
        }
    };
    const shared = {
        getConnectionCategoryName: () => 'Docs',
        buildScopedCategoryKey: (w, c) => `${w}::${c}`,
        getScopedFolderNodes: () => [{ id: 'f1', name: 'Root', parentId: null, order: 0 }],
        buildFolderMaps: () => ({ nodeById: new Map(), childrenByParent: new Map() }),
        collectFolderSubtreeIds: () => new Set(['f1']),
        buildFolderSubtree: () => [{ id: 'f1', name: 'Root', parentId: null, order: 0 }],
        filterCategoriesForConnections: () => ({}),
        filterLinksForWorkspace: () => [{ id: 'l1', folderId: 'f1', category: 'Docs', workspace: 'ws1' }],
        filterLinksForCard: () => [{ id: 'l1', folderId: 'f1', category: 'Docs', workspace: 'ws1' }],
        filterConnectionsForWorkspace: () => [],
        filterFolderTreesForWorkspace: () => ({}),
        filterFolderTreesForCard: () => ({}),
        getWorkspaceName: () => 'Main',
        parseLibraryKey: () => ({ workspaceId: 'ws1', categoryName: 'Docs' })
    };
    const pins = {
        filterPinsForWorkspace: () => [],
        filterPinsForCard: () => [],
        filterPinsForBookmark: () => [],
        filterPinsForFolder: () => [],
        getPinContext: () => null
    };
    const helpers = factory(base, shared, pins);
    const captured = helpers.captureFolder('ws1', 'Docs', 'f1');
    assert.equal(filterCalls.length, 3, 'workspace, card, and folder stages each scope knowledge contexts');
    assert.deepEqual(Array.from(filterCalls[2]), ['docs']);
    assert.deepEqual(JSON.parse(JSON.stringify(captured.knowledge)), { scopedStorage: { docs: 'keep' } });
});

test('script-loader emits parallel critical loading and critical-loaded telemetry logs on boot', async () => {
    // js/script-loader.js:L339 & L347 — parallel script loading + critical-loaded telemetry
    const logs = [];
    const loadedSrcs = [];
    const head = {
        appendChild(el) {
            loadedSrcs.push(el.src);
            queueMicrotask(() => el.onload && el.onload());
            return el;
        }
    };
    const domListeners = {};
    const doc = {
        readyState: 'complete',
        visibilityState: 'visible',
        head,
        body: { addEventListener: () => {}, getElementsByTagName: () => [] },
        images: [],
        createElement: (tag) => ({ tagName: tag.toUpperCase(), parentNode: head }),
        addEventListener: (ev, fn) => { domListeners[ev] = fn; },
        querySelector: () => null
    };
    const win = {
        location: { href: 'http://127.0.0.1:8765/index.html', origin: 'http://127.0.0.1:8765', hostname: '127.0.0.1', protocol: 'http:' },
        addEventListener: () => {},
        setTimeout: (fn) => { return 1; },
        clearTimeout: () => {},
        EveModuleManifest: { scripts: ['js/core/a.js', 'js/modules/features/scraper/deferred.js'] },
        EveScriptLoaderBootstrap: {
            MAX_BOOTSTRAP_RELOADS: 2,
            getReloadAttempts: () => 0,
            setReloadAttempts: () => {},
            clearReloadAttempts: () => {},
            hasRecoverableBootContent: () => false,
            preserveVisibleBootstrapState: () => {}
        },
        EveCoreStartupAdmission: async () => false
    };
    const perf = {
        mark: () => {},
        measure: () => ({ duration: 12 }),
        now: () => 12
    };
    runFileInVm('js/script-loader.js', {
        window: win,
        document: doc,
        performance: perf,
        console: { log: (...a) => logs.push(a.join(' ')), warn: () => {}, error: () => {} }
    });
    await new Promise((r) => setTimeout(r, 20));
    assert.deepEqual(loadedSrcs, ['js/core/a.js']);
    assert.ok(logs.some((m) => m.includes('Starting parallel script loading...')), `Missing parallel start log: ${logs.join(' | ')}`);
    assert.ok(logs.some((m) => m.includes('Critical scripts loaded (1/2)')), `Missing critical loaded log: ${logs.join(' | ')}`);
});
