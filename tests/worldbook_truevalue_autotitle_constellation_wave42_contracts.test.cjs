'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const crypto = require('node:crypto');

const ROOT = path.resolve(__dirname, '..');

function runScript(relPath, sandbox) {
  const full = path.join(ROOT, relPath);
  const code = fs.readFileSync(full, 'utf8');
  sandbox.globalThis = sandbox;
  sandbox.window = sandbox;
  sandbox.console = { log() {}, warn() {}, error() {} };
  vm.createContext(sandbox);
  vm.runInContext(code, sandbox, { filename: full });
  return sandbox;
}

function mkTagEl(tag = 'div', opts = {}) {
  const listeners = {};
  const el = {
    tagName: tag.toUpperCase(), value: opts.value ?? '', textContent: opts.textContent || '',
    innerHTML: '', className: opts.className || '', title: '', type: '', hidden: false,
    disabled: false, readOnly: false, children: [], attrs: {},
    setAttribute: (k, v) => { el.attrs[k] = String(v); },
    addEventListener: (e, fn) => { (listeners[e] ||= []).push(fn); },
    emit: (e, ev = {}) => (listeners[e] || []).forEach((fn) => fn({ target: el, preventDefault() {}, ...ev })),
    appendChild: (c) => { el.children.push(c); return c; },
    prepend: (c) => { el.children.unshift(c); },
    contains: (t) => t === el || el.children.includes(t),
    querySelector: (s) => el.children.find((c) => c.tagName === s.toUpperCase()) || null,
  };
  return el;
}

test('World Book taxonomy inline and Editor physical/virtual/snapshot contracts', () => {
  const docListeners = {};
  const events = [];
  const wbSb = {
    Date, Set, Object, Number,
    document: { createElement: (t) => mkTagEl(t), addEventListener: (e, fn) => { (docListeners[e] ||= []).push(fn); } },
    WorldBook: {
      Taxonomy: {
        simpleTagInfo: (vis, eff) => ({
          visible: vis.map((n) => ({ name: n, sources: [{ type: 'manual' }] })),
          effective: eff, manual: vis,
        }),
        tagSourceLabel: (s) => s.type,
      },
      Links: { forEntry: () => [{ id: 'lnk1' }] },
      LinkPanel: class { render(_s, links, opts) { events.push(`links:${links.length}:${opts.disabled}`); } },
    },
  };
  runScript('tools/World-Book/app/assets/js/taxonomy/inline.js', wbSb);
  runScript('tools/World-Book/app/assets/js/editor.js', wbSb);

  const empty = mkTagEl('div'); empty.appendChild(mkTagEl('h2')); empty.appendChild(mkTagEl('p'));
  const els = {
    panel: mkTagEl('div'), empty, fileSection: mkTagEl('div'), open: mkTagEl('button'), reveal: mkTagEl('button'),
    moveVirtual: mkTagEl('button'), copyToWorldBook: mkTagEl('button'), exportZipToLive: mkTagEl('button'),
    saveFile: mkTagEl('button'), deleteVirtual: mkTagEl('button'), name: mkTagEl('input'), status: mkTagEl('select'),
    notes: mkTagEl('textarea'), manageTags: mkTagEl('button'), manageStatuses: mkTagEl('button'),
    kind: mkTagEl('span'), path: mkTagEl('span'), breadcrumb: mkTagEl('span'), modified: mkTagEl('span'),
    metaUpdated: mkTagEl('span'), size: mkTagEl('span'), source: mkTagEl('span'),
    contentTitle: mkTagEl('span'), contentHelp: mkTagEl('span'), contentFormat: mkTagEl('span'), fileContent: mkTagEl('textarea'),
    tagChips: mkTagEl('div'), tagInput: mkTagEl('input'), tagSuggestions: mkTagEl('div'), tagSummary: mkTagEl('span'),
    linksSection: mkTagEl('div'), linkList: mkTagEl('div'), addLink: mkTagEl('button'), linkBack: mkTagEl('button'),
    linkCount: mkTagEl('span'), toggleLinks: mkTagEl('button'), linkDirectionFilter: mkTagEl('select'),
  };
  const taxState = {
    tagDefinitions: [{ name: 'Lore' }, { name: 'Magic' }],
    statusDefinitions: [{ id: 'draft', name: 'Draft' }, { id: 'canon', name: 'Canon' }],
  };
  wbSb.WorldBook.Editor.init(els, {
    onCreateTag: (n) => { events.push('createTag:' + n); return n; },
    onAddTag: (n) => events.push('addTag:' + n),
    onHideTag: (n) => events.push('hideTag:' + n),
    onRename: (v) => events.push('rename:' + v),
    onMetaChange: () => events.push('meta'),
    onSaveFile: (v) => events.push('save:' + v),
    onManageEntryTags() {}, onManageStatuses() {}, onMoveVirtual() {}, onCopyToWorldBook() {},
    onExportZipToLive() {}, onOpen() {}, onReveal() {}, onDeleteVirtual() {},
    onAddLink() {}, onLinkBack() {}, onOpenLink() {}, onEditLink() {}, onRemoveLink() {},
    onToggleLinks() {}, onLinkDirectionChange() {},
    getLinkBackLabel: () => '', getLinksCollapsed: () => false, getLinkDirection: () => 'all',
    onEntryRendered: () => events.push('rendered'),
  });
  wbSb.WorldBook.Editor.hide('None', 'Pick one');
  assert.equal(els.panel.hidden, true);
  wbSb.WorldBook.Editor.showPhysical(
    { name: 'ch1.md', kind: 'file', relativePath: 'book/ch1.md', modifiedAt: 1700000000000, size: 120 },
    { status: 'custom-status', notes: 'Note', updatedAt: 1700000000000, links: [] },
    { editable: true, format: 'markdown', content: 'Hello' },
    taxState, wbSb.WorldBook.Taxonomy.simpleTagInfo(['Lore'], ['Lore'])
  );
  assert.equal(els.saveFile.hidden, false);
  assert.equal(els.status.children.length, 3); // includes unknown custom-status
  // Trigger inline tag suggestion creation + selection + hide + dismiss
  els.tagInput.value = 'Myth';
  els.tagInput.emit('input');
  assert.equal(els.tagSuggestions.hidden, false);
  els.tagSuggestions.children[0].emit('pointerdown'); // Create "Myth"
  els.tagInput.value = 'Magic';
  els.tagInput.emit('focus');
  els.tagSuggestions.children[0].emit('pointerdown'); // Existing Magic
  els.tagInput.value = 'NewTag,';
  els.tagInput.emit('keydown', { key: 'Enter' });
  els.tagInput.emit('keydown', { key: 'Escape' });
  docListeners.pointerdown[0]({ target: els.empty });
  els.tagChips.children[0].children[1].emit('click'); // Hide Lore
  els.name.emit('change'); els.status.emit('change'); els.notes.emit('input'); els.saveFile.emit('click');

  wbSb.WorldBook.Editor.showVirtual({ id: 'root', name: 'Root', type: 'folder', content: 'C', updatedAt: 1700000000000 }, [{ name: 'Root' }], taxState, wbSb.WorldBook.Taxonomy.simpleTagInfo([], []));
  assert.equal(els.deleteVirtual.hidden, true);
  wbSb.WorldBook.Editor.showSnapshot({ name: 'snap.txt', kind: 'file', content: 'RO', tags: ['Lore'], size: 2 }, { name: 'Snap1' }, taxState);
  assert.equal(els.name.disabled, true);
  assert.equal(els.fileContent.readOnly, true);
  wbSb.WorldBook.Editor.refreshTaxonomy(taxState, 'draft', wbSb.WorldBook.Taxonomy.simpleTagInfo([], []), true);
  wbSb.WorldBook.Editor.refreshLinks(taxState, [], true);
  assert.ok(events.includes('createTag:Myth') && events.includes('addTag:Magic') && events.includes('hideTag:Lore'));
});

test('True Value sorting engine and Autotitle ScraperEngine contracts', async () => {
  // 1) true-value-engine.js
  let saved = 0, rendered = 0;
  const entries = {
    '1': { sources: [{ score: 10 }], derivedRatings: { hybrid10: 10, personal10: 9, apiAverage10: 8, apiWeighted10: 8.5, confidence: 0.9 } },
    '2': { derivedRatings: { hybrid10: 0 } },
    '3': { derivedRatings: { hybrid10: 5 } },
    '4': { derivedRatings: {} },
  };
  const tvSb = {
    Math, Number, Array, Object, Set,
    config: { trueValueEnabled: [], trueValueSettings: { 'main::Cat': { ratingScale: 'hybrid', influenceWeight: 0.5 } } },
    saveConfig: () => { saved += 1; },
    renderDashboard: () => { rendered += 1; },
    getLiveLinks: () => [{ id: '1', workspace: 'main', category: 'Cat' }, { id: '2', workspace: 'main', category: 'Cat' }],
    EveCustomOrder: { isEnabled: () => true, getNumber: (_w, _c, id) => (id === '1' ? 10 : null) },
    EveLibrary: {
      ConnectionsCore: {
        findConnectionByLinkId: (id) => (entries[id] ? { id } : null),
        findEntryByConnection: (c) => ({ entry: entries[c.id] }),
      },
      Ratings: {
        extractApiRatingsFromSources: () => ({ anilist: 10 }),
        mergeApiRatings: (a, b) => ({ ...a, ...b }),
        extractSourceSignalsFromSources: () => ({ anilist: { votes: 5 } }),
        mergeSourceSignals: (a, b) => ({ ...a, ...b }),
        applyDerivedRatings: () => {},
      },
    },
  };
  runScript('js/modules/features/true-value-engine.js', tvSb);
  const tv = tvSb.EveTrueValue;
  assert.equal(tv.isEnabled('main', 'Cat'), false);
  tv.toggle('main', 'Cat');
  assert.equal(tv.isEnabled('main', 'Cat'), true);
  assert.equal(saved, 1); assert.equal(rendered, 1);
  assert.equal(tv.refreshScoresForCategory('main', 'Cat'), 2);

  const vals = tv.computeTrueValues([{ id: '1' }, { id: '2', _basePos: 2 }, { id: '3' }, { id: '4' }, { id: '5' }], 'main', 'Cat');
  assert.equal(vals['1'].truePos, 5);   // rating 10 -> basePos 10 * 0.5 = 5
  assert.equal(vals['2'].truePos, 3);   // rating 0  -> basePos 2 * 1.5 = 3
  assert.equal(vals['3'].truePos, 3);   // rating 5  -> neutral
  assert.equal(vals['4'].locked, true); // null rating
  assert.equal(vals['5'].locked, true); // no library entry
  assert.equal(tv.formatTrueValue(null), '#?');
  assert.equal(tv.formatTrueValue(vals['4']), '#4');
  const close = { a: { locked: false, truePos: 1.2345 }, b: { locked: false, truePos: 1.2349 } };
  assert.equal(tv.formatTrueValue(close.a, close), '#1.2..5');
  const asc = tv.applySorting([{ id: '1' }, { id: '2' }], vals, 'asc');
  const desc = tv.applySorting([{ id: '1' }, { id: '2' }], vals, 'desc');
  assert.equal(asc[0].id, '2'); assert.equal(desc[0].id, '1');
  tv.toggle('main', 'Cat');
  assert.equal(tv.isEnabled('main', 'Cat'), false);

  // 2) autotitle/strategies/scraper-engine.js
  const mkDoc = (cfg) => ({
    title: cfg.title || '',
    documentElement: { outerHTML: cfg.html || '' },
    querySelector: (s) => cfg.q?.[s] || null,
    querySelectorAll: (s) => cfg.all?.[s] || [],
  });
  class FakeDoc {}
  const makeFakeDoc = (cfg) => Object.assign(new FakeDoc(), mkDoc(cfg));
  const scSb = {
    Array, Set, JSON,
    Document: FakeDoc,
    DOMParser: class {
      parseFromString(html) {
        if (html.includes('CLOUD')) return makeFakeDoc({ title: 'Just a moment...' });
        if (html.includes('JSONLD')) return makeFakeDoc({
          html,
          all: {
            'script[type="application/ld+json"]': [
              { textContent: '{bad json' },
              { textContent: JSON.stringify([{ headline: 'LD &amp; Title', image: { url: '/cover.jpg' } }]) },
            ],
            img: [{ getAttribute: (a) => ({ src: '/thumb.jpg', srcset: '/big.jpg 2x' }[a] || null) }],
            source: [{ getAttribute: () => '/srcset.jpg 1x' }],
          },
          q: { 'meta[name="description"]': { getAttribute: () => 'Desc' } },
        });
        return makeFakeDoc({ html, q: { 'meta[property="og:title"]': { getAttribute: () => 'OG Title' }, 'meta[property="og:image"]': { getAttribute: () => '/reject.png' } },
          all: { img: [{ getAttribute: (a) => (a === 'data-src' ? '/good.jpg' : null) }], source: [], 'script[type="application/ld+json"]': [] } });
      }
    },
    EveOS: {
      Autotitle: {
        HtmlParse: {
          resolveAssetUrl: (u, b) => (u ? (u.startsWith('http') ? u : b + u) : null),
          scoreCoverCandidate: (u) => (u.includes('big') || u.includes('good') ? 50 : 10),
          isRejectedCoverUrl: (u) => !!u && u.includes('reject'),
          extractInlineImageCandidates: () => [],
        },
      },
    },
    CORSProxyManager: { fetch: async (u) => ({ ok: true, text: async () => (u.includes('jsonld') ? 'JSONLD' : 'OG') }) },
  };
  runScript('js/modules/features/autotitle/strategies/scraper-engine.js', scSb);
  const eng = scSb.EveOS.Autotitle.Strategies.ScraperEngine;
  assert.equal(await eng('https://a.test', { aborted: true }), null);
  const r1 = await eng('https://a.test/jsonld');
  assert.equal(r1.title, 'LD & Title');
  assert.equal(r1.coverUrl, 'https://a.test/jsonld/cover.jpg');
  const r2 = await eng('https://a.test/og');
  assert.equal(r2.title, 'OG Title');
  assert.equal(r2.coverUrl, 'https://a.test/og/good.jpg');

  // Proxy fails -> BrowserEmulator fallback
  scSb.CORSProxyManager.fetch = async () => { throw new Error('proxy down'); };
  let emuInited = false;
  scSb.BrowserEmulator = {
    _initialized: false,
    init() { emuInited = true; this._initialized = true; },
    renderUrl: async () => 'CLOUD',
  };
  const r3 = await eng('https://a.test/cf');
  assert.equal(emuInited, true);
  assert.equal(r3.title, 'CLOUDFLARE_BLOCK');
});

test('Constellation detached.attach and Core storage.runtime.shared contracts', async () => {
  // 1) constellation-map.detached.attach.js
  const liveLinks = [{ id: 'L1', title: 'One', workspace: 'main', category: 'Cat', folderId: 'sf1' }, { id: 'L2', title: 'Two', workspace: 'main', category: 'Cat' }];
  let folderStore = { 'main::Cat': { nodes: [{ id: 'sf1', name: 'Sub', parentId: null }, { id: 'sf2', name: 'Child', parentId: 'sf1' }], settings: { clickBehaviorMode: 'inherit' } } };
  const detachedEntries = {
    eFolder: { id: 'eFolder', kind: 'folder', workspaceId: 'main', originCategoryName: 'Cat', folder: { rootId: 'r1', nodes: [{ id: 'r1', name: 'Root', parentId: null }], links: [] } },
    eFolder2: { id: 'eFolder2', kind: 'folder', workspaceId: 'main', originCategoryName: 'Cat', folder: { rootId: 'r2', nodes: [{ id: 'r2', name: 'Root2', parentId: null }], links: [] } },
    eLink: { id: 'eLink', kind: 'link', workspaceId: 'main', originCategoryName: 'Cat', link: { id: 'L9', title: 'Nine' } },
  };
  const parked = [], synced = [];
  let persisted = 0;
  const cmSb = {
    Date, Set, Array, Object,
    EveConstellationMap: {
      _detached: {
        PARKING_CATEGORY_NAME: 'Detached',
        text: (v, d = '') => String(v ?? d).trim() || d,
        cloneValue: (v) => JSON.parse(JSON.stringify(v)),
        getDetachedEntry: (id) => detachedEntries[id] || null,
        removeDetachedEntry: (id) => { delete detachedEntries[id]; },
        getAllLinksRef: () => liveLinks,
        persistDetachedStore: () => { persisted += 1; },
        ensureWorkspaceBucket: () => parked,
        buildDetachedId: (p) => `${p}_${parked.length + 1}`,
        syncLinkToLibrary: (id) => synced.push(id),
        remapDetachedFolderPayload: (_h, data, _ex, targetParent) => ({
          rootId: data.rootId,
          nodes: data.nodes.map((n) => (n.id === data.rootId ? { ...n, parentId: targetParent } : n)),
          links: data.links,
        }),
        getFolderHelpers: () => ({
          normalizeWorkspaceId: (w) => String(w || 'main'), normalizeCategoryName: (c) => String(c || 'Unsorted'),
          normalizeFolderId: (f) => String(f || ''), normalizeParentId: (p) => (p ? String(p) : null),
          normalizeTreeSettings: (s) => ({ clickBehaviorMode: s?.clickBehaviorMode || 'inherit' }),
          buildScopedKey: (w, c) => `${w}::${c}`,
          buildChildrenMap: (nodes) => { const m = new Map(); nodes.forEach((n) => { if (n.parentId) { const l = m.get(n.parentId) || []; l.push(n); m.set(n.parentId, l); } }); return m; },
          cloneStore: () => JSON.parse(JSON.stringify(folderStore)),
          writeStore: (next) => { folderStore = next; },
        }),
      },
    },
  };
  runScript('js/modules/features/constellation-map/constellation-map.detached.attach.js', cmSb);
  const det = cmSb.EveConstellationMap._detached;
  assert.ok(det.attachLiveLinksToEntry('eFolder', ['L2'], 'r1'));
  assert.ok(det.moveDetachedLinksToEntry('eFolder', ['L2'], 'eFolder2', 'r2'));
  assert.ok(det.moveDetachedLinksToParking('eFolder2', ['L2']));
  assert.equal(parked.length, 1);
  assert.ok(det.attachLiveFolderToEntry('eFolder', 'main', 'Cat', 'sf1', 'r1'));
  assert.equal(folderStore['main::Cat'], undefined); // cleaned up empty tree
  assert.ok(det.restoreDetachedLinks('eFolder', ['L1'], { workspaceId: 'main', categoryName: 'Cat', folderId: 'dst' }));
  assert.ok(det.restoreDetachedEntry('eLink', { workspaceId: 'main', categoryName: 'Cat' }));
  assert.ok(det.restoreDetachedEntry('eFolder', { workspaceId: 'main', categoryName: 'Cat' }));
  assert.ok(persisted >= 6 && synced.includes('L1') && synced.includes('L9'));

  // 2) storage.runtime.shared.js
  const ls = new Map();
  const shaHex = (s) => crypto.createHash('sha256').update(s).digest('hex');
  const stSb = {
    JSON, Object, Array, Set, Map, Number, String, Error, Uint8Array, TextEncoder,
    localStorage: {
      get length() { return ls.size; },
      key: (i) => [...ls.keys()][i] ?? null,
      getItem: (k) => (ls.has(k) ? ls.get(k) : null),
      setItem: (k, v) => ls.set(k, v),
    },
    LZString: {
      compressToUTF16: (s) => s.slice(0, 20),
      decompressFromUTF16: (s) => (s === 'bad' ? null : '{"ok":1}'),
    },
    StorageManager: { KEYS: { A: 'a', B: 'b' }, isManagedKnowledgeKey: (k) => k.includes('_') },
    EveDataStore: {
      _nativeReservation: { strictWire: (v) => JSON.stringify(v) },
      parseKnowledgeStorageKey: (k) => { const i = k.lastIndexOf('_'); return i > 0 ? { contextKey: k.slice(0, i), fieldKey: k.slice(i + 1) } : null; },
    },
    crypto: { subtle: { digest: async (_a, bytes) => crypto.createHash('sha256').update(Buffer.from(bytes)).digest() } },
  };
  runScript('js/modules/core/storage.runtime.shared.js', stSb);
  const rt = stSb.EveStorageRuntime;
  rt.reviewedOwnerKeys = ['k1'];
  assert.equal(rt.smartCompress('short'), 'short');
  assert.equal(rt.smartCompress('x'.repeat(2000)).startsWith('_LZ_'), true);
  assert.equal(rt.smartDecompress('_LZ_abc'), '{"ok":1}');
  assert.equal(rt.smartDecompress('_LZ_bad', 'fb'), 'fb');
  assert.equal(rt.ownerWire({ b: 1, a: [true, null, 'x'] }), '{"a":[true,null,"x"],"b":1}');
  assert.throws(() => rt.ownerWire(NaN), /invalid-value/);

  assert.equal(rt.prepareKnowledgeImportBatch([]), null);
  const batch = rt.prepareKnowledgeImportBatch([
    { key: 'ws1_a', value: { v: 1 }, before: null },
    { key: 'ws1_b', remove: true, before: null },
  ]);
  assert.equal(batch.length, 2);
  let predMode = '';
  const fakeStore = {
    count: () => ({ result: 0 }),
    get: () => { const req = {}; queueMicrotask(() => req.onsuccess?.()); return req; },
  };
  rt.inspectKnowledgeBatchPredecessor(fakeStore, batch, (m) => { predMode = m; });
  await new Promise((r) => setTimeout(r, 5));
  assert.equal(predMode, 'before');
  assert.equal(rt.matchesScopedKnowledgeMirrors(batch), true);
  ls.set('ws1_a', '{"v":1}');
  assert.equal(rt.matchesKnowledgeImportMirror('ws1_a', { v: 1 }, false), true);
  assert.equal(rt.matchesKnowledgeImportMirror('ws1_a', null, true), false);
  assert.equal(rt.matchesScopedKnowledgeMirrors(batch), false);

  // inspectTerminalCore: invalid proof -> valid verified terminal core
  assert.equal((await rt.inspectTerminalCore({}, rt.ownerWire)).reason, 'terminal-proof-invalid');
  const id = 'a'.repeat(32);
  const coreData = { k1: { ok: 1 } };
  const coreDigest = shaHex(rt.ownerWire(coreData));
  const archiveBody = { schema: 1, kind: 'native-selection-archived', id };
  const archiveDigest = shaHex(rt.ownerWire(archiveBody));
  const snapshotView = {
    'eve.modular.selection.terminal.v1': { present: true, value: { schema: 1, kind: 'native-selection-terminal', id, epoch: 1, archiveDigest, coreDigest } },
    'eve.modular.transaction.pending.v1': { present: true, value: { schema: 1, kind: 'clear', id } },
    'eve.modular.selection.prepare.v1': { present: false },
    'eve.modular.selection.core.v1': { present: false },
    'eve.modular.selection.knowledge.v1': { present: false },
    'eve.modular.selection.audio.v1': { present: false },
    ['eve.modular.transaction.archive.v1.' + id]: { present: true, value: { ...archiveBody, evidenceDigest: archiveDigest } },
    core_k1: { present: true, value: coreData.k1 },
  };
  stSb.IDBStore = { isAvailable: () => true, readSelectionCoreSnapshot: async () => snapshotView };
  const inspected = await rt.inspectTerminalCore({ id, epoch: 1, archiveDigest, coreDigest }, rt.ownerWire);
  assert.equal(inspected.ok, true);
  assert.equal(inspected.writeAuthorized, false);
});
