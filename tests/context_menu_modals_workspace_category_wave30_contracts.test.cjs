'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function makeSimpleEl(id = '') {
  return {
    id, value: '', textContent: '', innerHTML: '', disabled: false,
    style: { display: '' }, children: [],
    appendChild(c) { this.children.push(c); return c; },
  };
}

test('actions.category.workspace: delete with library migration, shortcut, toggles, inactive fallback', async () => {
  const code = fs.readFileSync(path.join(ROOT, 'js/modules/ui/context-menus/actions.category.workspace.js'), 'utf8');
  const toasts = [];
  const calls = [];
  const allLibraries = {
    'ws2::Tools': { entries: [{ id: 'e1' }, { id: 'e2' }] },
    'main::Tools': { entries: [{ id: 'e1' }] },
    'ws2_sub::Media': { entries: [{ id: 'm1' }] },
  };
  const config = {
    activeWorkspace: 'ws2',
    workspaces: [
      { id: 'main', name: 'Main', subTabs: [] },
      { id: 'ws2', name: 'Branch', subTabs: [{ id: 'ws2_sub', name: 'Child', subTabs: [] }] },
    ],
  };
  const links = [
    { id: 'l1', workspace: 'ws2' },
    { id: 'l2', workspace: 'ws2_sub' },
    { id: 'l3', workspace: 'main' },
  ];

  const helpers = {
    flatten(list, out = []) { for (const w of list) { out.push(w); this.flatten(w.subTabs || [], out); } return out; },
    findById(list, id) { return this.flatten(list).find((w) => w.id === id) || null; },
    getDescendantIds(ws) { return this.flatten(ws.subTabs || []).map((w) => w.id); },
    removeById(list, id) { return list.filter((w) => w.id !== id).map((w) => ({ ...w, subTabs: this.removeById(w.subTabs || [], id) })); },
  };

  const windowObj = {
    EveContextMenuActions: {
      getSidebarGroupsApi: () => ({
        isRootWorkspace: (id) => id === 'ws2',
        moveRootWorkspaceToGroup: (id, g) => { calls.push(['moveGroup', id, g]); return true; },
      }),
      saveAndRefreshSidebar: () => calls.push('saveRefresh'),
      setWorkspaceBranchInactive: (ws, next) => { ws.inactive = next; },
      collapseWorkspaceBranch: (ws) => calls.push(['collapse', ws.id]),
      findFallbackWorkspaceId: () => 'main',
    },
    EveWorkspaceHelpers: helpers,
    EveSidebarGroups: { removeManualOrderEntry: (k, id) => calls.push(['rmOrder', k, id]) },
    EveSidebarRuntime: { syncSidebarAvailabilityState: () => calls.push('syncAvail') },
    EveBookmarkFolders: { moveWorkspaceTrees: (from, to) => calls.push(['moveTrees', from, to]) },
    EveLibrary: {
      State: { getAllLibraries: () => allLibraries },
      ConnectionsAPI: { syncFromLink: (id) => calls.push(['syncLink', id]) },
    },
    EveOS: { SearchAdvanced: { DatapackView: { openGateway: (arg) => calls.push(['gateway', arg.scope.workspaceId]) } } },
    eveState: { links },
  };

  const ctx = {
    window: windowObj,
    config,
    ctxWsId: 'ws2',
    links,
    showToast: (m, t) => toasts.push({ m, t }),
    showConfirm: async () => true,
    saveConfig: (arg) => calls.push(['saveConfig', arg?.source || '']),
    saveData: (arg) => calls.push(['saveData', arg?.source || '']),
    renderSidebar: () => calls.push('renderSidebar'),
    renderDashboard: () => calls.push('renderDashboard'),
    openWorkspaceModal: (id, opts) => calls.push(['openWsModal', id, opts]),
    closeAllMenus: () => calls.push('closeMenus'),
    switchWorkspace: (id) => { config.activeWorkspace = id; calls.push(['switchWs', id]); },
    Set, Array, Object, String, Date,
  };
  vm.runInNewContext(code, ctx, { filename: 'actions.category.workspace.js' });

  windowObj.ctxWsAddSubTab();
  windowObj.ctxWsCreateShortcut();
  assert.equal(config.workspaces.length, 3);
  windowObj.ctxWsOpenState();
  windowObj.ctxWsEditGroup();
  windowObj.ctxWsClearGroup();
  windowObj.ctxWsToggleHideSubTabs();
  assert.equal(helpers.findById(config.workspaces, 'ws2').hideSubTabs, true);
  windowObj.ctxWsToggleHiddenInParent();
  assert.equal(helpers.findById(config.workspaces, 'ws2').hiddenInParent, true);

  // Toggle inactive switches active workspace to fallback 'main'
  windowObj.ctxWsToggleInactive();
  assert.equal(config.activeWorkspace, 'main');
  windowObj.ctxWsToggleInactive(); // reactivate (not active -> saveConfig path)
  assert.equal(helpers.findById(config.workspaces, 'ws2').inactive, false);

  // Delete ws2 moves links + merges/moves library buckets + removes ghost keys
  await windowObj.ctxWsDelete();
  assert.equal(links.every((l) => l.workspace === 'main'), true);
  assert.equal(allLibraries['ws2::Tools'], undefined);
  assert.equal(allLibraries['ws2_sub::Media'], undefined);
  assert.equal(allLibraries['main::Tools'].entries.length, 2);
  assert.equal(allLibraries['main::Media'].entries.length, 1);

  // Cannot delete last workspace
  config.workspaces = [{ id: 'main', name: 'Main', subTabs: [] }];
  ctx.ctxWsId = 'main';
  await windowObj.ctxWsDelete();
  assert.ok(toasts.some((t) => /Cannot delete last workspace/.test(t.m)));
});

test('modals/logic/workspace.js: workspace & sidebar group modal create/edit/validation contracts', async () => {
  const code = fs.readFileSync(path.join(ROOT, 'js/modules/modals/logic/workspace.js'), 'utf8');
  const els = new Map();
  for (const id of [
    'wsModal', 'wsParentId', 'wsOpenStateBtn', 'wsStateRow', 'wsName', 'wsIcon', 'wsEditId',
    'wsGroupRow', 'wsGroupId', 'wsGroupStatus', 'sidebarGroupModal', 'sidebarGroupModalTitle',
    'sgEditId', 'sgName', 'sgColor',
  ]) els.set(id, makeSimpleEl(id));

  const config = {
    activeWorkspace: 'main',
    workspaces: [
      { id: 'main', name: 'Main', icon: 'H', groupId: 'g1', subTabs: [{ id: 'sub1', name: 'Sub', subTabs: [] }] },
    ],
    sidebarGroups: [{ id: 'g1', name: 'Work', color: '#112233' }],
  };
  let allowGrouping = true;
  let saveOk = true;
  const toasts = [];
  const calls = [];

  const groupsApi = {
    ensureConfigDefaults() {},
    getGroups: () => config.sidebarGroups,
    findGroupById: (id) => config.sidebarGroups.find((g) => g.id === id) || null,
    getWorkspaceGroupId: (ws) => (typeof ws === 'string' ? (ws === 'main' ? 'g1' : '') : ws?.groupId || ''),
    canGroupWorkspaceInGroup: () => allowGrouping,
    syncWorkspaceOrderEntry: (...a) => calls.push(['syncOrder', a[0], a[2]]),
    removeManualOrderEntry: (...a) => calls.push(['rmOrder', a[1]]),
    createGroup: (g) => { config.sidebarGroups.push({ id: 'g2', ...g }); },
    updateGroup: (id, patch) => { Object.assign(config.sidebarGroups.find((g) => g.id === id), patch); },
  };
  const helpers = {
    findById(list, id) {
      for (const w of list) {
        if (w.id === id) return w;
        const hit = this.findById(w.subTabs || [], id);
        if (hit) return hit;
      }
      return null;
    },
    findParent(list, id) {
      for (const w of list) {
        if ((w.subTabs || []).some((s) => s.id === id)) return w;
      }
      return null;
    },
    getPath: (_list, id) => (id === 'sub1' ? [config.workspaces[0]] : []),
    addSubTab: (list, parentId, tab) => {
      const p = list.find((w) => w.id === parentId);
      if (!p) return false;
      p.subTabs.push(tab);
      return true;
    },
  };

  const windowObj = {
    EveSidebarGroups: groupsApi,
    EveWorkspaceHelpers: helpers,
    EveOS: { SearchAdvanced: { DatapackView: { openGateway: (arg) => calls.push(['gw', arg.scope.workspaceId]) } } },
    showToast: (m, t) => toasts.push({ m, t }),
  };
  const ctx = {
    window: windowObj,
    document: {
      getElementById: (id) => els.get(id) || null,
      createElement: () => makeSimpleEl('option'),
    },
    config,
    showToast: windowObj.showToast,
    saveConfig: () => saveOk,
    renderSidebar: () => calls.push('renderSidebar'),
    closeModals: () => calls.push('closeModals'),
    closeAllMenus: () => calls.push('closeMenus'),
    switchWorkspace: (id) => { config.activeWorkspace = id; },
    console: { warn() {} },
    Date, String, Promise,
  };
  vm.runInNewContext(code, ctx, { filename: 'js/modules/modals/logic/workspace.js' });

  // Edit root & subtab & create new
  windowObj.openWorkspaceModal('main');
  assert.equal(els.get('wsName').value, 'Main');
  assert.match(els.get('wsGroupStatus').textContent, /assigned to "Work"/);
  windowObj.openWorkspaceStateGateway();
  assert.ok(calls.some((c) => Array.isArray(c) && c[0] === 'gw' && c[1] === 'main'));

  // Recursive group guard rejects save
  allowGrouping = false;
  assert.equal(windowObj.saveWorkspace(), false);
  allowGrouping = true;
  els.get('wsName').value = 'Main Renamed';
  windowObj.saveWorkspace();
  assert.equal(config.workspaces[0].name, 'Main Renamed');

  // Edit subtab strips groupId and removes manual order entry
  windowObj.openWorkspaceModal('sub1');
  assert.match(els.get('wsGroupStatus').textContent, /Sub-tabs follow/);
  els.get('wsName').value = 'Sub Updated';
  windowObj.saveWorkspace();
  assert.equal(config.workspaces[0].subTabs[0].name, 'Sub Updated');

  // Create root tab + create subtab + empty validation
  windowObj.openWorkspaceModal(null, { groupId: 'g1' });
  assert.equal(windowObj.saveWorkspace(), false);
  els.get('wsName').value = 'New Root';
  windowObj.saveWorkspace();
  assert.equal(config.workspaces.length, 2);

  windowObj.openWorkspaceModal(null, { parentId: 'main' });
  els.get('wsName').value = 'Nested Child';
  windowObj.saveWorkspace();
  assert.equal(config.workspaces[0].subTabs.length, 2);

  // Sidebar group modal create + edit + persist-fail warning
  windowObj.openSidebarGroupModal();
  els.get('sgName').value = 'Research';
  await windowObj.saveSidebarGroup();
  assert.equal(config.sidebarGroups.length, 2);

  windowObj.openSidebarGroupModal('g1');
  els.get('sgName').value = 'Work2';
  saveOk = false;
  await windowObj.saveSidebarGroup();
  assert.ok(toasts.some((t) => /persistence failed/.test(t.m)));
});

test('modal-category-settings.actions: all category & folder settings, pins and gateway actions', () => {
  const code = fs.readFileSync(path.join(ROOT, 'js/modules/modals/modal-category-settings.actions.js'), 'utf8');
  const calls = [];
  const toasts = [];
  let buttons = ['search'];
  let cardPinned = false;
  let folderPinned = false;

  const windowObj = {
    currentCategoryCtx: 'Tools',
    renderCategoryFolderManager: () => calls.push('renderFolders'),
    submitCategoryFolderCreate: () => calls.push('submitFolder'),
    EveOS: {
      SearchAdvanced: {
        DatapackView: {
          openGateway: (arg) => calls.push(['openGw', arg.scope.categoryName]),
          openCardInternals: (ws, cat) => calls.push(['internals', ws, cat]),
        },
      },
    },
    EveCategorySettingsModalCore: {
      getCategorySettingsWorkspaceId: () => 'ws1',
      getHeaderButtonApi: () => ({
        getCardHeaderButtonsForCategory: () => buttons,
        setCardHeaderButtonsForCategory: (_w, _c, next) => { buttons = next; },
        setCardDescription: (_w, _c, desc) => calls.push(['desc', desc]),
      }),
      getClickBehaviorApi: () => ({
        setCardMode: (_w, _c, m) => calls.push(['cardMode', m]),
        setFolderMode: (_w, _c, f, m) => calls.push(['folderMode', f, m]),
      }),
      getBookmarkProgressiveRevealApi: () => ({
        setCardBookmarkProgressiveRevealEnabled: (_w, _c, en) => calls.push(['cardReveal', en]),
        setFolderBookmarkProgressiveRevealMode: (_w, _c, f, m) => { calls.push(['folderReveal', f, m]); return m; },
      }),
      getFolderApi: () => ({ setFolderTaskMode: (_w, _c, f, m) => calls.push(['taskMode', f, m]) }),
      getPinApi: () => ({
        toggleCardPin: () => { cardPinned = !cardPinned; return cardPinned; },
        setCardScopeType: (_w, _c, s) => { calls.push(['cardPinScope', s]); return true; },
        toggleFolderPin: () => { folderPinned = !folderPinned; return folderPinned; },
        setFolderScopeType: (_w, _c, f, s) => { calls.push(['folderPinScope', f, s]); return true; },
        pinCardRootBookmarks: (_w, c) => calls.push(['pinRoot', c]),
        unpinCardBookmarks: (_w, c) => calls.push(['unpinCard', c]),
        pinFolderBookmarks: (_w, _c, f) => calls.push(['pinFolder', f]),
        unpinFolderBookmarks: (_w, _c, f) => calls.push(['unpinFolder', f]),
      }),
      refreshCategoryPinViews: () => calls.push('refreshPins'),
      renderCategoryHeaderButtonSettings: () => calls.push('renderHdrBtns'),
      renderCategoryBookmarkProgressiveSettings: () => calls.push('renderProg'),
      renderCategoryDescriptionSettings: () => calls.push('renderDesc'),
      renderCategoryClickBehaviorSettings: () => calls.push('renderClick'),
    },
  };

  const ctx = {
    window: windowObj,
    document: { getElementById: (id) => (id === 'categoryDescriptionInput' ? { value: 'Helpful tools' } : null) },
    showToast: (m, t) => toasts.push({ m, t }),
    renderDashboard: () => calls.push('renderDash'),
    String,
  };
  vm.runInNewContext(code, ctx, { filename: 'modal-category-settings.actions.js' });

  windowObj.toggleCategoryHeaderButtonSetting('pin', true);
  assert.deepEqual(buttons, ['search', 'pin']);
  windowObj.toggleCategoryHeaderButtonSetting('search', false);
  assert.deepEqual(buttons, ['pin']);
  windowObj.saveCategoryClickBehaviorSetting('new-tab');
  windowObj.saveCategoryBookmarkProgressiveRevealSetting(true);
  windowObj.saveCategoryBookmarkProgressiveRevealSetting(false);
  windowObj.saveCategoryDescriptionSetting();
  windowObj.openCategoryStateGateway();
  windowObj.openCategoryStateInternals();
  windowObj.saveFolderClickBehaviorSetting('Tools', 'f1', 'same-tab');
  windowObj.saveFolderTaskModeSetting('Tools', 'f1', 'checklist');
  for (const m of ['on', 'off', 'inherit']) windowObj.saveFolderBookmarkProgressiveRevealSetting('Tools', 'f1', m);
  windowObj.toggleCategoryCardPin();
  windowObj.toggleCategoryCardPin();
  windowObj.saveCategoryCardPinScope('tab');
  windowObj.toggleCategoryFolderPin('Tools', 'f1');
  windowObj.toggleCategoryFolderPin('Tools', 'f1');
  windowObj.saveCategoryFolderPinScope('Tools', 'f1', 'folder');
  windowObj.pinCategoryRootBookmarks('Tools');
  windowObj.unpinCategoryBookmarks('Tools');
  windowObj.pinCategoryFolderBookmarks('Tools', 'f1');
  windowObj.unpinCategoryFolderBookmarks('Tools', 'f1');
  let prevented = false;
  windowObj.handleCategoryFolderNameEnter({ key: 'Enter', preventDefault: () => { prevented = true; } });
  assert.equal(prevented, true);
  assert.ok(calls.includes('submitFolder'));
  assert.ok(toasts.length >= 12);
});
