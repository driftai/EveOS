'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

test('data-transfer.export.folder.backups: ZIP & native FS API paths across full, group, workspace, card, folder', async () => {
  const code = fs.readFileSync(path.join(ROOT, 'js/modules/features/data-transfer/data-transfer.export.folder.backups.js'), 'utf8');
  let zipReady = true;
  let shouldThrowWrite = false;
  const downloads = [];
  const cleanups = [];
  const writtenJson = [];

  const windowObj = {
    location: { href: 'http://127.0.0.1:8765/EveOS.html' },
    showDirectoryPicker: async () => ({
      getDirectoryHandle: async (name) => ({ dirName: name }),
    }),
    EveDataTransfer: {
      ExportModules: {
        createFolderBackupSharedHelpers: () => ({
          getZipHelpers: () => ({
            createZipRootHandle: () => ({ generateBlob: async () => ({ size: 10 }) }),
            downloadBlob: (_b, name) => downloads.push(name),
          }),
          canUseZip: () => zipReady,
          ensureZipReady: async () => zipReady,
          parseScopedCategoryKey: (k) => k.split('::'),
          buildWorkspaceCardEntries: () => [['Tools', [{ id: 'l1' }]]],
          cleanupPartialFolder: async (_p, name) => cleanups.push(name),
        }),
      },
    },
  };
  vm.runInNewContext(code, { window: windowObj, Date, Number, String, Array, Object });

  const deps = {
    getAppConfig: () => ({}),
    getSuggestedBackupFolderName: () => 'eveos-full-backup',
    buildScopedBackupFolderName: (kind, a, b) => [kind, a, b].filter(Boolean).join('-'),
    getWorkspaceMeta: (id) => ({ id, name: 'WS ' + id, icon: 'F' }),
    buildFallbackConfig: (c) => c || {},
    writeJsonFileToFolder: async (_h, file, data) => {
      if (shouldThrowWrite) throw new Error('disk write fail');
      writtenJson.push([file, data]);
    },
    writeFallbackMetaFiles: async () => {},
    writeFullStoreFolderBackup: async () => ({ tabsCount: 2, cardsCount: 3, bookmarksCount: 5 }),
    writeScopedCardFolder: async () => 2,
    writeKnowledgeSnapshot: async () => {},
    filterKnowledgeState: (k) => k || {},
    sortLinksForExport: (l) => l,
    buildConnectionMap: () => new Map(),
    buildCardFolderName: (c) => c.toLowerCase(),
    buildWorkspaceFolderName: (id) => id,
    BACKUP_DIRS: { meta: '_meta', state: 'state', tabs: 't', cards: 'c', folders: 'f', entries: 'e', knowledge: 'k' },
  };
  const h = windowObj.EveDataTransfer.ExportModules.createFolderBackupHelpers(deps);
  const sample = { bookmarks: { links: [{ id: 'l1' }], folders: {}, config: {} }, library: { categories: {}, connections: [] }, knowledge: {} };

  // ZIP paths for all 5 exporters
  assert.equal((await h.exportFullBackupAsFolder(sample)).ok, true);
  assert.equal((await h.exportGroupFolderFallback(null, '', '')).ok, false);
  assert.equal((await h.exportGroupFolderFallback(sample, 'g1', 'Work')).ok, true);
  assert.equal((await h.exportWorkspaceFolderFallback(sample, 'ws1', 'Main')).ok, true);
  assert.equal((await h.exportCardFolderFallback(sample, 'ws1', 'Tools', 'Main')).ok, true);
  assert.equal((await h.exportFolderFolderFallback(sample, 'ws1', 'Tools', 'Main')).ok, true);
  assert.equal(downloads.length, 5);

  // Native FS API paths for all 5 exporters
  zipReady = false;
  assert.equal((await h.exportFullBackupAsFolder(sample)).ok, true);
  assert.equal((await h.exportGroupFolderFallback(sample, 'g1', 'Work')).ok, true);
  assert.equal((await h.exportWorkspaceFolderFallback(sample, 'ws1', 'Main')).ok, true);
  assert.equal((await h.exportCardFolderFallback(sample, 'ws1', 'Tools', 'Main')).ok, true);
  assert.equal((await h.exportFolderFolderFallback(sample, 'ws1', 'Tools', 'Main')).ok, true);

  // Error path cleans up partial folder
  shouldThrowWrite = true;
  await assert.rejects(() => h.exportFullBackupAsFolder(sample), /disk write fail/);
  assert.equal(cleanups.length, 1);
  shouldThrowWrite = false;

  // Missing directory picker returns ok:false
  windowObj.showDirectoryPicker = null;
  assert.equal((await h.exportFullBackupAsFolder(sample)).ok, false);
  assert.equal((await h.exportGroupFolderFallback(sample, 'g1', 'Work')).ok, false);
  assert.equal((await h.exportWorkspaceFolderFallback(sample, 'ws1', 'Main')).ok, false);
  assert.equal((await h.exportCardFolderFallback(sample, 'ws1', 'Tools', 'Main')).ok, false);
  assert.equal((await h.exportFolderFolderFallback(sample, 'ws1', 'Tools', 'Main')).ok, false);
});

test('modal-settings.modular.store.actions: v3 snapshot, legacy backup/import, sync/pull, normalize, gemini', async () => {
  const code = fs.readFileSync(path.join(ROOT, 'js/modules/modals/modal-settings.modular.store.actions.js'), 'utf8');
  const toasts = [];
  let mode = 'transaction-v3';
  let scopeInputs = { scope: 'store', workspaceId: 'ws1', categoryName: 'Tools', folderId: 'f1', bookmarkId: 'b1', layerPath: 'D:\\snap-new' };
  let isHttp = true;
  let geminiResult = { ok: true, sent: true };
  let pickerPath = 'D:\\legacy-out';
  const calls = [];
  const config = {};

  const windowObj = {
    EveDataStore: {
      ModularSync: {
        getStorePath: async () => ({ ok: true, status: { protocol: 'transaction-v3' }, selection: { layer: 'store' }, activePath: 'D:\\active', rootPath: 'D:\\root' }),
        backupLayer: async (arg) => ({ ok: true, layer: arg.layer, destinationPath: arg.destinationPath, sourceFingerprint: '12:' + 'a'.repeat(64) }),
        importLayer: async () => ({ ok: true }),
        pickFolderPath: async () => pickerPath,
        syncNow: async () => ({ ok: true }),
        pullNow: async () => ({ ok: true }),
        normalizeBookmarkFilenames: async () => ({ ok: true }),
        sendContextToGemini: async (m) => ({ ...geminiResult, mode: m }),
      },
    },
  };
  const ctx = {
    window: windowObj,
    document: {
      getElementById: (id) => (id === 'modularGeminiMode' ? { value: 'full' } : { value: '' }),
    },
    config,
    showToast: (m, t) => toasts.push({ m, t }),
    showConfirm: async () => true,
    saveConfig: () => calls.push('saveConfig'),
    getModularLayerScopeInputs: () => ({ ...scopeInputs }),
    modularSettingsOperationMode: async () => mode,
    pickModularLayerFolderPath: async () => pickerPath,
    refreshModularLayerSelectors: () => calls.push('refreshSelectors'),
    refreshWorkspaceBackupList: () => calls.push('refreshWsBackups'),
    confirmDataPackOverwrite: async () => true,
    _isHttpSettingsContext: () => isHttp,
    _activateDataPackFolderViaPicker: async () => calls.push('pickerPull'),
    RegExp,
  };
  vm.runInNewContext(code, ctx, { filename: 'modal-settings.modular.store.actions.js' });

  await ctx.backupModularLayerToFolder();
  assert.ok(toasts.some((t) => /Exact full-store snapshot created/.test(t.m)));

  // Legacy mode backup & import
  mode = 'legacy';
  scopeInputs.scope = 'bookmark';
  await ctx.backupModularLayerToFolder();
  await ctx.importModularLayerFromFolder();
  assert.ok(toasts.some((t) => /Layer folder backup created/.test(t.m)));
  assert.ok(toasts.some((t) => /Layer folder imported/.test(t.m)));

  // Sync, pull (HTTP + file://), normalize, sendContextToGemini (sent, copied, prepared)
  await ctx.syncModularStateNow();
  await ctx.pullModularStateNow();
  isHttp = false;
  await ctx.pullModularStateNow();
  assert.ok(calls.includes('pickerPull'));
  await ctx.normalizeModularBookmarkTitles();
  await ctx.sendModularStateToGemini();
  geminiResult = { ok: true, copied: true };
  await ctx.sendModularStateToGemini();
  geminiResult = { ok: true };
  await ctx.sendModularStateToGemini();
  assert.ok(toasts.some((t) => /Gemini context prepared/.test(t.m)));
});

test('modular-state-sync.capture.worker: real workerMain hashing, volatile filtering, cache, inline fallback & timeout', async () => {
  const code = fs.readFileSync(path.join(ROOT, 'js/modules/features/modular-state-sync/modular-state-sync.capture.worker.js'), 'utf8');
  const winObj = {
    addEventListener() {},
    setTimeout,
    clearTimeout,
  };
  const ctx = {
    window: winObj,
    globalThis: winObj,
    Map, Set, Array, Object, String, Number, Math, JSON, Error, TypeError, Promise,
    TextEncoder, TextDecoder, ArrayBuffer, Uint8Array,
  };
  vm.runInNewContext(code, ctx, { filename: 'modular-state-sync.capture.worker.js' });
  const factory = winObj.EveModularCaptureWorker;

  // Execute real workerMain source inside an isolated fake Worker
  const client = factory.create({
    workerFactory(src) {
      const fake = {
        onmessage: null, onerror: null, onmessageerror: null, terminated: false,
        terminate() { this.terminated = true; },
        postMessage(msg) {
          setImmediate(() => workerSelf.onmessage?.({ data: msg }));
        },
      };
      const workerSelf = {
        onmessage: null,
        postMessage(data) { setImmediate(() => fake.onmessage?.({ data })); },
      };
      vm.runInNewContext(src, {
        self: workerSelf, Map, Set, Array, Object, String, Number, Math, JSON, Error, TypeError,
        TextDecoder, ArrayBuffer, Uint8Array,
      });
      return fake;
    },
  });

  const parts1 = new Map([['bookmarks', '{"items":[1,true,false,null,"a"],"generatedAt":"t1"}'], ['date', '"2027-01-01"']]);
  const parts2 = new Map([['bookmarks', '{"items":[1,true,false,null,"a"],"generatedAt":"t2"}'], ['date', '"2027-01-02"']]);
  const h1 = await client.hashParts(parts1);
  const h2 = await client.hashParts(parts2);
  assert.match(h1, /^sections-v1:[0-9a-f]{16}$/);
  assert.equal(h1, h2); // volatile keys ignored
  assert.equal(client.stats().completed, 2);

  await assert.rejects(() => client.hashParts('not-a-map'), /must be a Map/);
  await assert.rejects(() => client.hashParts(new Map([['a', 123]])), /string keys and JSON text/);
  client.destroy();
  assert.equal(client.stats().mode, 'destroyed');

  // Inline fallback when Worker unavailable
  const inlineClient = factory.create({
    WorkerCtor: null,
    codec: { hashParts: (m) => `inline:${m.size}` },
  });
  assert.equal(await inlineClient.hashParts(parts1), 'inline:2');
  assert.equal(inlineClient.stats().fallbacks, 1);
});

test('nexusServiceChatBridge: WS registration, TLO streaming, Local MoE iframe, history control, disconnect', async () => {
  const code = fs.readFileSync(path.join(ROOT, 'js/modules/gemini/search_monitor/nexusServiceChatBridge.js'), 'utf8');
  const winListeners = new Map();
  const sStore = new Map();
  const sentWs = [];
  const postedToMoe = [];
  let wsInstance = null;
  let online = true;

  class FakeWS {
    constructor(url) {
      this.url = url;
      this.readyState = FakeWS.OPEN;
      this._listeners = new Map();
      wsInstance = this;
    }
    addEventListener(t, fn) { if (!this._listeners.has(t)) this._listeners.set(t, []); this._listeners.get(t).push(fn); }
    emit(t, ev = {}) { for (const fn of this._listeners.get(t) || []) fn(ev); }
    send(raw) { sentWs.push(JSON.parse(raw)); }
    close() { this.readyState = 3; }
  }
  FakeWS.OPEN = 1;
  FakeWS.CONNECTING = 0;

  const moeContentWin = { postMessage(msg, origin) { postedToMoe.push({ msg, origin }); } };
  const moeFrame = {
    src: 'http://127.0.0.1:8795/chat',
    contentWindow: moeContentWin,
    getAttribute: (k) => (k === 'src' ? 'http://127.0.0.1:8795/chat' : ''),
  };

  const windowObj = {
    location: { href: 'http://127.0.0.1:8765/EveOS.html' },
    sessionStorage: { getItem: (k) => sStore.get(k) ?? null, setItem: (k, v) => sStore.set(k, v) },
    crypto: { randomUUID: () => '11111111-2222-4333-8444-555555555555' },
    EveOSPortRegistry: { url: () => 'http://127.0.0.1:8787' },
    EveOSNexusBrowser: { runtimeSnapshot: () => ({ running: online, url: 'http://127.0.0.1:8787' }) },
    EveOSTloChat: {
      sendWorkspaceMessage: async (txt, hooks) => {
        hooks.onPartial('thinking...');
        hooks.onContext({ scope: 'test' });
        return 'reply:' + txt;
      },
      exportWorkspaceHistory: async () => ({ turns: 2 }),
      hydrateWorkspaceHistory: async () => ({ ok: true }),
    },
    addEventListener(t, fn) { if (!winListeners.has(t)) winListeners.set(t, []); winListeners.get(t).push(fn); },
    setTimeout: (fn, ms) => (ms === 0 ? (fn(), 1) : 2),
    clearTimeout() {},
    setInterval: () => 3,
    clearInterval() {},
  };

  const ctx = {
    window: windowObj,
    document: {
      documentElement: {},
      querySelector: (sel) => (sel === '[data-local-moe-frame]' ? moeFrame : null),
    },
    WebSocket: FakeWS,
    MutationObserver: class { constructor(cb) { this.cb = cb; } observe() {} },
    URL, Map, Array, Object, String, JSON, Date, Math, Error,
  };
  vm.runInNewContext(code, ctx, { filename: 'nexusServiceChatBridge.js' });

  const bridge = windowObj.EveOSServiceChatBridge;
  assert.ok(wsInstance);
  wsInstance.emit('open');
  wsInstance.emit('message', { data: JSON.stringify({ type: 'qualification_hello' }) });
  wsInstance.emit('message', { data: JSON.stringify({ type: 'service_workspace_host_ready' }) });
  assert.equal(bridge.isRegistered(), true);

  // TLO streaming request
  wsInstance.emit('message', { data: JSON.stringify({ type: 'service_workspace_request', workspaceId: bridge.workspaceId, targetId: 'local:tlo-chat:default', requestId: 'r1', text: 'hi' }) });
  await new Promise((r) => setImmediate(r));
  assert.ok(sentWs.some((m) => m.type === 'service_workspace_final' && m.text === 'reply:hi'));

  // Local MoE iframe request + partial + final + error
  wsInstance.emit('message', { data: JSON.stringify({ type: 'service_workspace_request', workspaceId: bridge.workspaceId, targetId: 'local:local-moe-chat:default', requestId: 'r2', text: 'moe hi' }) });
  assert.equal(postedToMoe.length, 1);
  for (const fn of winListeners.get('message') || []) {
    fn({ source: moeContentWin, origin: 'http://127.0.0.1:8795', data: { type: 'eveos:local-moe-workspace-event', requestId: 'r2', event: 'partial', text: 'chunk' } });
    fn({ source: moeContentWin, origin: 'http://127.0.0.1:8795', data: { type: 'eveos:local-moe-workspace-event', requestId: 'r2', event: 'final', text: 'done' } });
  }
  assert.ok(sentWs.some((m) => m.type === 'service_workspace_final' && m.requestId === 'r2'));

  // Empty prompt, unsupported target, TLO history export/hydrate + invalid challenge
  wsInstance.emit('message', { data: JSON.stringify({ type: 'service_workspace_request', workspaceId: bridge.workspaceId, targetId: 'local:tlo-chat:default', requestId: 'r3', text: '  ' }) });
  wsInstance.emit('message', { data: JSON.stringify({ type: 'service_workspace_request', workspaceId: bridge.workspaceId, targetId: 'unknown', requestId: 'r4', text: 'x' }) });
  wsInstance.emit('message', { data: JSON.stringify({ type: 'service_workspace_tlo_history_export', workspaceId: bridge.workspaceId, requestId: 'h1', challenge: 'c'.repeat(32) }) });
  wsInstance.emit('message', { data: JSON.stringify({ type: 'service_workspace_tlo_history_hydrate', workspaceId: bridge.workspaceId, requestId: 'h2', challenge: 'short' }) });
  await new Promise((r) => setImmediate(r));
  assert.ok(sentWs.some((m) => m.type === 'service_workspace_tlo_history_result' && m.requestId === 'h1' && m.ok === true));
  assert.ok(sentWs.some((m) => m.type === 'service_workspace_tlo_history_result' && m.requestId === 'h2' && m.ok === false));

  bridge.disconnect();
  assert.equal(bridge.isEnabled(), false);
});
