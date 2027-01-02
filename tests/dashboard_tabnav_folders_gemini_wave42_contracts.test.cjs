'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function loadInVm(relPath, sandbox) {
  const full = path.join(ROOT, relPath);
  const code = fs.readFileSync(full, 'utf8');
  sandbox.globalThis = sandbox;
  sandbox.window = sandbox;
  sandbox.console = { log() {}, warn() {}, error() {} };
  vm.createContext(sandbox);
  vm.runInContext(code, sandbox, { filename: full });
  return sandbox;
}

function mkEl(tag = 'div', opts = {}) {
  const classes = new Set((opts.className || '').split(/\s+/).filter(Boolean));
  const listeners = {};
  const el = {
    tagName: tag.toUpperCase(), id: opts.id || '', value: opts.value ?? '',
    textContent: opts.textContent || '', innerText: opts.innerText || '', innerHTML: opts.innerHTML || '',
    style: {}, children: [], parentElement: null,
    get firstChild() { return el.children[0] || null; },
    classList: { add: (c) => classes.add(c), contains: (c) => classes.has(c) },
    addEventListener: (e, fn) => { (listeners[e] ||= []).push(fn); },
    click: () => { (listeners.click || []).forEach((fn) => fn()); },
    focus: () => { el._focused = true; },
    select: () => { el._selected = true; },
    matches: (s) => s === ':hover' && !!el._hover,
    remove: () => { el._removed = true; if (el.parentElement) el.parentElement.children = el.parentElement.children.filter((c) => c !== el); },
    insertBefore: (frag, ref) => {
      const items = frag._isFrag ? frag.children : [frag];
      const idx = el.children.indexOf(ref);
      items.forEach((c) => { c.parentElement = el; });
      if (idx >= 0) el.children.splice(idx, 0, ...items); else el.children.push(...items);
    },
    appendChild: (c) => { c.parentElement = el; el.children.push(c); return c; },
    querySelectorAll: (sel) => el.children.filter((c) => sel.startsWith('.') && c.classList.contains(sel.slice(1))),
    querySelector: (sel) => el.querySelectorAll(sel)[0] || null,
  };
  Object.defineProperty(el, 'innerHTML', {
    get() { return el._html ?? ''; },
    set(v) {
      el._html = String(v);
      if (el._html.includes('<li')) { const li = mkEl('li', { textContent: el._html }); li.parentElement = el; el.children = [li]; }
    },
  });
  return el;
}

test('Tab Nav core & search regression (getWorkspaceHelpers fix), scoring, history, and breadcrumbs', () => {
  const switched = [];
  let saved = 0, rendered = 0;
  const workspaces = [
    {
      id: 'main', name: 'Main', icon: 'H', groupId: 'g1',
      subTabs: [{ id: 'sub1', name: 'Alpha', subTabs: [{ id: 'sub2', name: 'Alpha Deep', inactive: true }] }],
    },
    { id: 'work', name: 'Alpha', icon: 'W', groupId: 'g1' },
  ];
  const sb = {
    Map,
    config: { activeWorkspace: 'main', workspaces },
    document: { createElement: () => ({ _t: '', set textContent(v) { this._t = v; }, get innerHTML() { return this._t.replace(/</g, '&lt;'); } }) },
    switchWorkspace: (id) => switched.push(id),
    saveConfig: () => { saved += 1; },
    renderSidebar: () => { rendered += 1; },
    EveWorkspaceHelpers: {
      findById: (list, id) => {
        for (const ws of list) {
          if (ws.id === id) return ws;
          if (ws.subTabs) { const found = sb.EveWorkspaceHelpers.findById(ws.subTabs, id); if (found) return found; }
        }
        return null;
      },
      findParent: (list, id, parent = null) => {
        for (const ws of list) {
          if (ws.id === id) return parent;
          if (ws.subTabs) { const found = sb.EveWorkspaceHelpers.findParent(ws.subTabs, id, ws); if (found) return found; }
        }
        return null;
      },
    },
    EveSidebarGroups: {
      getGroupMap: () => new Map([['g1', { name: 'Core Group' }]]),
      isWorkspaceEffectivelyInactive: (ws) => !!ws.inactive,
    },
  };
  loadInVm('js/modules/ui/tab-nav-history.shared.core.js', sb);
  loadInVm('js/modules/ui/tab-nav-history.shared.search.js', sb);
  const rt = sb.EveTabNavRuntime;
  rt.hookSwitchWorkspace();
  sb.switchWorkspace('sub1');
  sb.switchWorkspace('sub2');
  assert.equal(rt.canGoBack(), true);
  assert.equal(rt.canGoForward(), false);
  rt.goBack();
  assert.equal(switched.at(-1), 'sub1');
  assert.equal(rt.canGoForward(), true);
  rt.goForward();
  assert.equal(switched.at(-1), 'sub2');
  assert.equal(rt.escHtml('<b>'), '&lt;b>');
  assert.equal(rt.getWorkspaceDepthLabelText(0), 'Tab');
  assert.equal(rt.getWorkspaceDepthLabelText(1), 'Sub-tab');
  assert.equal(rt.getWorkspaceDepthLabelText(2), 'Sub\u00B2-tab');
  assert.equal(rt.buildBreadcrumbPath('sub2').length, 3);
  rt.saveAndRefreshSidebar();
  assert.equal(saved, 1);
  assert.equal(rendered, 1);

  // Regression: getWorkspaceSearchItems & getWorkspaceSearchResults must NOT throw ReferenceError
  const items = rt.getWorkspaceSearchItems();
  assert.equal(items.length, 4);
  assert.equal(items[0].groupName, 'Core Group');
  const results = rt.getWorkspaceSearchResults('alpha');
  assert.equal(results.length, 3);
  assert.equal(results[0].id, 'work'); // depth 0 active beats depth 1 and inactive depth 2
  assert.equal(rt.getWorkspaceSearchResults('core group').length, 4);
  assert.deepEqual([...rt.getWorkspaceSearchResults('   ')], []);
});

test('Context menu actions.link and folder-view-v2.drag behavioral contracts', () => {
  const trace = [];
  let ctxLink = { id: 'L1', url: 'https://example.com/a b' }, existingConn = null;
  const ctxSb = {
    encodeURI,
    ctxLinkId: 'L1',
    EveContextMenuActions: { getCtxLink: () => ctxLink, getCtxLinkId: () => ctxLink?.id || '' },
    open: (u) => trace.push('open:' + u),
    closeAllMenus: () => trace.push('close'),
    togglePin: (id) => trace.push('pin:' + id),
    toggleDone: (id) => trace.push('done:' + id),
    openEdit: (id) => trace.push('edit:' + id),
    deleteLink: (id) => trace.push('del:' + id),
    showToast: (m) => trace.push('toast:' + m),
    EveQuickPins: { isBookmarkPinned: () => true, setBookmarkScopeType: (id, s) => trace.push(`scope:${id}:${s}`) },
  };
  loadInVm('js/modules/ui/context-menus/actions.link.js', ctxSb);
  ctxSb.ctxLaunch();
  ctxSb.ctxTogglePin();
  ctxSb.ctxSetPinScope('global');
  ctxSb.ctxToggleDone();
  ctxSb.ctxEdit();
  ctxSb.ctxDelete();
  ctxSb.ctxToggleLibraryLink(); // missing library toast
  ctxSb.EveLibrary = {
    ConnectionsAPI: {
      findConnectionByLinkId: () => existingConn,
      unlinkLink: (id) => trace.push('unlink:' + id),
      promoteLink: (id) => { trace.push('promote:' + id); return { categoryName: 'Anime' }; },
    },
    UI: { refreshLibrary: (c) => trace.push('refresh:' + c) },
  };
  ctxSb.ctxToggleLibraryLink(); // promote
  existingConn = { categoryName: 'Anime' };
  ctxSb.ctxToggleLibraryLink(); // unlink
  ctxSb.ctxNeuralEcho();
  assert.ok(trace.includes('promote:L1') && trace.includes('unlink:L1') && trace.some((t) => t.includes('web.archive.org')));

  // folder-view-v2.drag.js
  const dragCalls = [];
  const dSb = {
    setTimeout: (fn) => fn(),
    renderDashboard: () => dragCalls.push('render'),
    moveBookmarksToFolderDrop: (_e, cat, tid) => dragCalls.push(`bm:${cat}:${tid}`),
    EveBookmarkFolders: {
      moveFolder: (ws, cat, id, tgt) => dragCalls.push(`move:${ws}:${cat}:${id}:${tgt}`),
      transferFolderToCategory: (id, sw, sc, tw, tc, tgt) => dragCalls.push(`xfer:${id}:${sw}:${sc}->${tw}:${tc}:${tgt}`),
    },
  };
  loadInVm('js/modules/ui/dashboard/categories/folder-view-v2.drag.js', dSb);
  const store = {};
  const targetEl = mkEl('div');
  dSb.EveFolderViewV2.handleFolderDragStart({
    target: targetEl, stopPropagation() {},
    dataTransfer: { setData: (k, v) => { store[k] = v; }, effectAllowed: '' },
  }, 'f1', 'CatA', 'ws1');
  assert.equal(targetEl.classList.contains('is-dragging'), true);
  // Same-folder drop is a no-op
  dSb.EveFolderViewV2.handleFolderDrop({ preventDefault() {}, stopPropagation() {}, dataTransfer: { getData: (k) => store[k] || '' } }, 'CatA', 'f1', 'ws1');
  assert.equal(dragCalls.length, 0);
  // Same-card move
  dSb.EveFolderViewV2.handleFolderDrop({ preventDefault() {}, stopPropagation() {}, dataTransfer: { getData: (k) => store[k] || '' } }, 'CatA', 'f2', 'ws1');
  assert.equal(dragCalls[0], 'move:ws1:CatA:f1:f2');
  // Cross-card transfer
  dSb.EveFolderViewV2.handleFolderDrop({ preventDefault() {}, stopPropagation() {}, dataTransfer: { getData: (k) => store[k] || '' } }, 'CatB', 'f9', 'ws2');
  assert.ok(dragCalls.includes('xfer:f1:ws1:CatA->ws2:CatB:f9'));
  // Non-folder payload falls back to bookmark drop
  dSb.EveFolderViewV2.handleFolderDrop({ preventDefault() {}, stopPropagation() {}, dataTransfer: { getData: () => '{"type":"bookmark"}' } }, 'CatB', 'f9', 'ws2');
  assert.equal(dragCalls.at(-1), 'bm:CatB:f9');
});

test('Dashboard progressive reveal, category folder form modal, and Gemini chatHistorySender contracts', () => {
  // 1) builder-card.render.progressive.js
  const ls = new Map([['eveV22ProgressiveRevealState', '{corrupt']]);
  const listParent = mkEl('ul');
  const timers = [];
  const pSb = {
    Date, Math, Number,
    setTimeout: (fn) => timers.push(fn),
    localStorage: { getItem: (k) => (ls.has(k) ? ls.get(k) : null), setItem: (k, v) => ls.set(k, v), removeItem: (k) => ls.delete(k) },
    document: {
      getElementById: (id) => listParent.children.find((c) => c.id === id) || null,
      createDocumentFragment: () => ({ _isFrag: true, children: [], appendChild(c) { c.remove(); this.children.push(c); } }),
      createElement: (t) => mkEl(t),
    },
    DashboardCategories: {
      buildFocusedLinkHtml: (l) => `<li>F:${l.id}</li>`,
      buildLinkHtml: (l) => `<li>N:${l.id}</li>`,
    },
  };
  loadInVm('js/modules/ui/dashboard/categories/builder-card.render.progressive.js', pSb);
  const api = pSb.DashboardCategories._builderCard;
  assert.equal(api.getProgressiveVisibleCount('sc1', 10, 120, 'Cat'), 10);
  api.rememberProgressiveVisibleCount('sc1', 80, 120, 'Cat');
  assert.equal(api.getProgressiveVisibleCount('sc1', 10, 120, 'Cat'), 80);
  api.rememberProgressiveVisibleCount('sc1', 0, 120, 'Cat');
  assert.equal(api.getProgressiveVisibleCount('sc1', 10, 120, 'Cat'), 10);

  const links = Array.from({ length: 110 }, (_, i) => ({ id: i }));
  const html = api.buildShowMoreButton('Cat A', links, 50, true, 'sc2');
  const btnId = html.match(/id="([^"]+)"/)[1];
  const btnLi = mkEl('li', { id: btnId }); btnLi._hover = true;
  listParent.appendChild(btnLi);
  pSb._eveLoadMoreLinks(btnId); // loads 50..100, schedules hover auto-load
  assert.equal(listParent.children.length, 51);
  timers.shift()(); // loads 100..110 and removes button
  assert.equal(listParent.children.length, 60);
  assert.equal(pSb._eveProgressiveLinks[btnId], undefined);

  // 2) modal-category-settings.folders.form.js
  const mEls = {
    bookmarkFolderCreatorModal: mkEl('div', { id: 'bookmarkFolderCreatorModal' }),
    bookmarkFolderCreatorTitle: mkEl('h3'), bookmarkFolderCreatorContext: mkEl('div'),
    bookmarkFolderCreatorNameInput: mkEl('input'), bookmarkFolderCreatorParentSelect: mkEl('select'),
    bookmarkFolderCreatorParentRow: mkEl('div'), bookmarkFolderCreatorClearBtn: mkEl('button'),
    bookmarkFolderCreatorSubmitBtn: mkEl('button'),
  };
  let draft = { mode: 'create', categoryName: 'Cat', workspaceId: 'ws1', parentId: '', folderId: '', initialName: '' };
  const fCalls = [];
  const fSb = {
    setTimeout: (fn) => fn(),
    document: { getElementById: (id) => mEls[id] || null },
    showToast: (m) => fCalls.push('toast:' + m),
    renderCategoryFolderManager: () => fCalls.push('mgr'),
    renderDashboard: () => fCalls.push('dash'),
    EveFolderViewV2: { invalidateCachedViewModel: () => fCalls.push('inv') },
    EveCategorySettingsModalCore: {
      getCategorySettingsWorkspaceId: () => 'ws1',
      getFolderDraft: () => draft, setFolderDraft: (d) => { draft = d; },
      getFolderDraftCategoryName: () => draft.categoryName,
      getFolderDraftMode: () => draft.mode,
      isCategorySettingsVisibleFor: () => true,
      getFolderApi: () => ({
        getFolderById: (_w, _c, id) => (id === 'f1' ? { id: 'f1', name: 'OldName', parentId: '' } : null),
        buildFolderPathLabel: (_w, _c, id) => 'Path/' + id,
        populateFolderSelect: (sel, _w, _c, p) => { sel.value = p; },
        renameFolder: (p) => { fCalls.push('rename:' + p.name); return true; },
        createFolder: (p) => { fCalls.push('create:' + p.name); return true; },
      }),
    },
  };
  loadInVm('js/modules/modals/modal-category-settings.folders.form.js', fSb);
  fSb.openFolderCreator('Cat', 'p1', 'ws1');
  assert.equal(mEls.bookmarkFolderCreatorSubmitBtn.innerText, 'Create Subfolder');
  assert.equal(fSb.submitCategoryFolderCreate(), false); // empty warns
  mEls.bookmarkFolderCreatorNameInput.value = 'NewSub';
  assert.equal(fSb.submitCategoryFolderCreate(), true);
  assert.ok(fCalls.includes('create:NewSub') && fCalls.includes('inv') && fCalls.includes('dash'));
  fSb.clearCategoryFolderCreateForm();

  fSb.openFolderRenamer('Cat', 'f1', 'ws1');
  assert.equal(mEls.bookmarkFolderCreatorTitle.innerText, 'Rename Bookmark Folder');
  assert.equal(fSb.submitCategoryFolderCreate(), true); // unchanged short-circuit
  mEls.bookmarkFolderCreatorNameInput.value = 'Renamed';
  assert.equal(fSb.submitCategoryFolderCreate(), true);
  assert.ok(fCalls.includes('rename:Renamed'));
  fSb.clearCategoryFolderCreateForm();
  assert.equal(mEls.bookmarkFolderCreatorNameInput.value, 'OldName');

  // 3) chatHistorySender.js
  const chatLog = mkEl('div', { id: 'chatLog' });
  const sendBtn = mkEl('button', { id: 'sendHistoryButton' });
  const sentPayloads = [], dispMsgs = [];
  const mkMsg = (cls, txt, ts) => {
    const m = mkEl('div', { className: `chat-message ${cls}` });
    if (txt !== null) m.appendChild(mkEl('span', { className: 'message-content', textContent: txt }));
    if (ts) m.appendChild(mkEl('span', { className: 'message-timestamp', textContent: ts }));
    return m;
  };
  const gSb = {
    Date,
    WebSocket: { OPEN: 1, CLOSED: 3 },
    displayMessage: (m) => dispMsgs.push(m),
    document: { getElementById: (id) => (id === 'chatLog' ? chatLog : id === 'sendHistoryButton' ? sendBtn : null) },
  };
  loadInVm('js/modules/gemini/comm/send_hist/chat_history_sending_operations/chatHistorySender.js', gSb);
  const cs = gSb.CommunicationPanel.SendChatHistoryCommunicationPanel;
  cs.initializeChatHistorySender();
  sendBtn.click(); // no global webSocket
  assert.match(dispMsgs.at(-1), /not available/);

  gSb.webSocket = { readyState: 1, send: (p) => sentPayloads.push(JSON.parse(p)) };
  sendBtn.click(); // empty chatLog
  assert.match(dispMsgs.at(-1), /empty/);

  chatLog.innerHTML = 'non-empty';
  cs.sendChatHistory(gSb.webSocket); // no .chat-message
  assert.match(dispMsgs.at(-1), /No chat messages/);

  chatLog.appendChild(mkMsg('user-message', 'Hi', '10:00'));
  chatLog.appendChild(mkMsg('gemini-message', 'Hello', null));
  chatLog.appendChild(mkMsg('other-message', 'Note', null));
  chatLog.appendChild(mkMsg('user-message', null, null));
  sendBtn.click();
  assert.equal(sentPayloads.length, 1);
  assert.match(sentPayloads[0].realtime_input.media_chunks[0].data, /\[10:00\] YOU: Hi\nGEMINI: Hello\nNote/);

  cs.sendChatHistory({ readyState: 3, send() {} });
  assert.match(dispMsgs.at(-1), /WebSocket not open/);
});
