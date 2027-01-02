'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function runVm(relPath, sandbox) {
  const full = path.join(ROOT, relPath);
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(full, 'utf8'), sandbox, { filename: full });
  return sandbox;
}

test('modal-bookmark-focus.metadata builds library and merged source metadata patches cleanly', () => {
  let syncedNotes = 0;
  const inputs = {
    bookmarkFocusStatus: { value: 'Reading' },
    bookmarkFocusRating: { value: '9' },
    bookmarkFocusGraphicChapter: { value: '42' },
    bookmarkFocusNovelChapter: { value: '10' },
    bookmarkFocusSeason: { value: '-3' },
    bookmarkFocusEpisode: { value: '5' },
    bookmarkFocusSummary: { value: '  Great arc  ' },
    bookmarkFocusTitleAltNames: { value: 'Alt One, alt one, Alt Two' },
  };
  const win = {
    EveLibraryNotesSections: { syncFocusRawFromHuman: () => { syncedNotes += 1; } },
    EveLibrary: {
      Ratings: {
        createEmptyApiRatings: () => ({ anilist: null, myanimelist: null }),
        sanitizeApiRatings: (v) => ({ anilist: null, myanimelist: null, ...(v || {}) }),
        mergeApiRatings: (a, b) => ({ ...a, ...Object.fromEntries(Object.entries(b).filter(([, val]) => val !== null)) }),
        extractApiRatingsFromSources: () => ({ myanimelist: 8.7 }),
      },
    },
    EveLinkForm: {
      buildSourceMetadata: (src) => src.meta || null,
      normalizeStoredUrl: (u) => u.replace(/\/$/, ''),
    },
  };
  runVm('js/modules/modals/modal-bookmark-focus.metadata.js', {
    window: win,
    document: { getElementById: (id) => inputs[id] || null },
    normalizeUrl: (u) => u,
    parseInt, Number, Math, String, Array, Object, Set,
  });

  const libPatch = win.EveBookmarkFocus.buildLibraryPatch({ mediaTypes: ['manga'] });
  assert.equal(syncedNotes, 1);
  assert.equal(libPatch.chapter, 42);
  assert.equal(libPatch.season, 0);
  assert.equal(libPatch.summary, 'Great arc');
  assert.deepEqual([...libPatch.titleAltNames], ['Alt One', 'Alt Two']);
  assert.deepEqual([...libPatch.mediaTypes], ['manga']);

  // Fallback to novelChapter when graphicChapter is 0.
  inputs.bookmarkFocusGraphicChapter.value = '0';
  assert.equal(win.EveBookmarkFocus.buildLibraryPatch({}).chapter, 10);

  const metaPatch = win.EveBookmarkFocus.buildMetadataPatch(
    {
      url: 'https://example.com/item/',
      coverImage: '',
      sources: [
        { meta: { authors: ['Jane Doe', 'J. Doe'], titleAltNames: [{ a: 'Other Title' }], artists: ['Art A'], genres: ['Action'], tags: ['Mecha'], language: 'en', sourceUrl: '', imageUrl: 'https://img/cover.jpg', status: 'Completed', apiRatings: { anilist: 84, myanimelist: null } } },
        { meta: null },
      ],
    },
    { author: 'Jane Doe', authorAltNames: ['J.D.'], genre: 'Drama', tags: ['mecha', 'Classic'] },
  );
  assert.equal(metaPatch.author, 'Jane Doe');
  assert.deepEqual([...metaPatch.authorAltNames], ['J.D.', 'J. Doe']);
  assert.deepEqual([...metaPatch.titleAltNames], ['Other Title']);
  assert.equal(metaPatch.artist, 'Art A');
  assert.equal(metaPatch.genre, 'Drama, Action');
  assert.equal(metaPatch.image, 'https://img/cover.jpg');
  assert.equal(metaPatch.sourceUrl, 'https://example.com/item');
  assert.equal(metaPatch.status, 'Completed');
  assert.equal(metaPatch.apiRatings.anilist, 84);
  assert.equal(metaPatch.apiRatings.myanimelist, 8.7);
});

test('dashboard path-peek escapes attributes/icons, clamps to viewport, and hides on delay or emergency brakes', () => {
  const winListeners = {};
  const bodyChildren = [];
  const timers = [];
  let peekNode = null;
  const win = {
    innerWidth: 500,
    innerHeight: 400,
    addEventListener: (ev, fn) => { winListeners[ev] = fn; },
    EveWorkspaceHelpers: {
      getPath: () => [
        { id: 'ws"1\'\\', name: 'Root <Main>', icon: '<img src=x>' },
        { id: 'ws-2', name: 'Child', icon: '★' },
      ],
    },
  };
  const doc = {
    createElement: () => {
      const classes = new Set();
      peekNode = {
        id: '', className: '', innerHTML: '', style: {},
        classList: { add: (c) => classes.add(c), remove: (c) => classes.delete(c), has: (c) => classes.has(c) },
        getBoundingClientRect: () => ({ bottom: 450, right: 560, width: 200, height: 40 }),
        contains: (target) => target === peekNode,
      };
      return peekNode;
    },
    body: { appendChild: (el) => bodyChildren.push(el) },
  };
  const sandbox = {
    innerWidth: 500,
    innerHeight: 400,
    addEventListener: (ev, fn) => { winListeners[ev] = fn; },
    EveWorkspaceHelpers: win.EveWorkspaceHelpers,
    document: doc,
    config: { workspaces: [] },
    requestAnimationFrame: (fn) => fn(),
    setTimeout: (fn) => { timers.push(fn); return timers.length; },
    clearTimeout() {},
    String,
  };
  sandbox.window = sandbox;
  runVm('js/modules/ui/dashboard/path-peek.js', sandbox);
  win.showPathPeek = sandbox.showPathPeek;
  win.movePathPeek = sandbox.movePathPeek;
  win.hidePathPeek = sandbox.hidePathPeek;

  win.showPathPeek({ currentTarget: { getBoundingClientRect: () => ({ top: 380, left: 450 }) } }, 'ws-2');
  assert.equal(bodyChildren.length, 1);
  // Escaping regression: quote in workspace id and raw HTML in icon must be escaped.
  assert.ok(!peekNode.innerHTML.includes('<img src=x>'));
  assert.ok(peekNode.innerHTML.includes('&lt;img src=x&gt;'));
  assert.ok(peekNode.innerHTML.includes('&quot;'));
  assert.equal(peekNode.style.top, '330px');
  assert.equal(peekNode.style.left, '280px');
  assert.equal(peekNode.classList.has('active'), true);

  win.movePathPeek({});
  peekNode.onmouseenter();
  peekNode.onmouseleave();
  while (timers.length) timers.shift()();
  assert.equal(peekNode.classList.has('active'), false);
  assert.equal(peekNode.style.display, 'none');

  win.showPathPeek({ currentTarget: { getBoundingClientRect: () => ({ top: 100, left: 100 }) } }, 'ws-2');
  winListeners.scroll();
  assert.equal(peekNode.style.display, 'none');

  win.showPathPeek({ currentTarget: { getBoundingClientRect: () => ({ top: 100, left: 100 }) } }, 'ws-2');
  winListeners.click({ target: { other: true } });
  assert.equal(peekNode.style.display, 'none');
});

test('dashboard focused-sort sorts linked entries across all rating modes and truevalue while anchoring unlinked items', () => {
  let saved = 0, rendered = 0;
  const config = { focusedEntriesSortBy: 'none', focusedEntriesSortOrder: 'desc', activeWorkspace: 'w1' };
  const entries = {
    a: { derivedRatings: { hybrid10: 7.0, personal10: 9.0, apiWeighted10: 6.0, apiAverage10: 6.5, confidence: 0.4 } },
    b: { derivedRatings: { hybrid10: 9.2, personal10: 5.0, apiWeighted10: 8.5, apiAverage10: 8.0, confidence: 0.9 } },
    c: { derivedRatings: { hybrid10: null, personal10: null, apiWeighted10: null, apiAverage10: null, confidence: null } },
  };
  const win = {
    config,
    currentCategoryCtx: 'Manga',
    EveLibrary: {
      ConnectionsAPI: { getLinkedEntry: (id) => (entries[id] ? { entry: entries[id] } : null) },
      Ratings: { applyDerivedRatings() {}, getRatingValue: (e) => e.derivedRatings.hybrid10 },
    },
    EveTrueValue: {
      computeTrueValues: (links) => Object.fromEntries(links.map((l, i) => [l.id, 10 - i])),
      applySorting: (links, data, order) => [...links].sort((x, y) => (order === 'desc' ? data[y.id] - data[x.id] : data[x.id] - data[y.id])),
    },
  };
  runVm('js/modules/ui/dashboard/categories/focused-sort.js', {
    window: win, config,
    saveConfig: () => { saved += 1; },
    renderDashboard: () => { rendered += 1; },
    Array, String, Number, Map, Object,
  });
  const dc = win.DashboardCategories;
  const sample = [{ id: 'a' }, { id: 'unlinked' }, { id: 'b' }, { id: 'c' }];

  assert.deepEqual(dc.sortFocusedLinks(sample).map((x) => x.id), ['a', 'unlinked', 'b', 'c']);
  for (const mode of ['active', 'unified', 'personal', 'api_weighted', 'api_average', 'confidence']) {
    dc.setFocusedEntriesSortBy(mode);
    const out = dc.sortFocusedLinks(sample).map((x) => x.id);
    assert.equal(out[1], 'unlinked'); // unlinked link stays anchored at index 1
    assert.equal(out[3], 'c'); // null rating always sorts last
  }
  dc.setFocusedEntriesSortOrder('asc');
  dc.setFocusedEntriesSortBy('unified');
  assert.deepEqual(dc.sortFocusedLinks(sample).map((x) => x.id), ['a', 'unlinked', 'b', 'c']);

  dc.setFocusedEntriesSortBy('truevalue');
  const tvOut = dc.sortFocusedLinks(sample);
  assert.equal(tvOut[0].id, 'c'); // asc by tv (7, 8, 9, 10)
  assert.ok(saved >= 7 && rendered >= 7);
});

test('context-menus actions.category.groups handles focus, collapse, hide, and delete with sidebar sync', async () => {
  const toasts = [];
  const switched = [];
  let savedCfg = 0, renderedSidebar = 0, refreshArgs = [], menusClosed = 0, modalCalls = [];
  const config = { activeWorkspace: 'w-other', groupOverviewId: 'g1', viewMode: 'unidex' };
  let focusedGroup = '';
  let hidden = false;
  let rootsByGroup = { g1: [{ id: 'w1' }], gEmpty: [] };
  const groupsApi = {
    getFocusedGroupId: () => focusedGroup,
    setFocusedGroup: (id) => { focusedGroup = id; },
    getGroupRoots: (id) => rootsByGroup[id] || [],
    isWorkspaceInFocusedGroup: (wsId) => wsId === 'w1',
    findGroupById: (id) => (id === 'g1' ? { id: 'g1', name: 'Work' } : null),
    setGroupCollapsed: () => {},
    collapseTabsForGroup: () => {},
    expandTabsForGroup: () => {},
    getWorkspaceGroupId: (wsId) => (wsId === 'w1' ? 'g1' : ''),
    setGroupHidden: (id) => { hidden = !hidden; return { id, hidden }; },
    getRootWorkspaces: () => [{ id: 'w-safe' }],
    isWorkspaceEffectivelyInactive: () => false,
    deleteGroup: (id) => id === 'g1',
  };
  let confirmResult = true;
  const win = {
    ctxSidebarGroupId: 'g1',
    EveContextMenuActions: {
      getSidebarGroupsApi: () => groupsApi,
      getFirstWorkspaceId: (list) => list[0]?.id || '',
      saveAndRefreshSidebar: (repaint) => refreshArgs.push(repaint),
      applyCollapseToWorkspaceList: () => {},
      getSidebarGroupRoots: () => [],
    },
  };
  runVm('js/modules/ui/context-menus/actions.category.groups.js', {
    window: win, config,
    openWorkspaceModal: (...a) => modalCalls.push(['ws', a]),
    openSidebarGroupModal: (...a) => modalCalls.push(['grp', a]),
    closeAllMenus: () => { menusClosed += 1; },
    switchWorkspace: (id) => { switched.push(id); config.activeWorkspace = id; },
    saveConfig: () => { savedCfg += 1; },
    renderSidebar: () => { renderedSidebar += 1; },
    showToast: (m) => toasts.push(m),
    showConfirm: async () => confirmResult,
    String, Object, Promise,
  });

  win.ctxSidebarGroupCreateWorkspace();
  win.ctxSidebarGroupEdit();
  assert.equal(modalCalls.length, 2);

  // Focusing empty group warns; focusing populated group switches active workspace.
  win.ctxSidebarGroupId = 'gEmpty';
  win.ctxSidebarGroupToggleFocus();
  assert.ok(toasts.includes('Group has no tabs to focus'));

  win.ctxSidebarGroupId = 'g1';
  win.ctxSidebarGroupToggleFocus();
  assert.equal(focusedGroup, 'g1');
  assert.equal(switched[0], 'w1');

  win.ctxSidebarGroupToggleCollapsed();
  win.ctxSidebarGroupCollapseTabs();
  win.ctxSidebarGroupExpandTabs();
  win.ctxSidebarGroupId = '';
  win.ctxSidebarGroupCollapseTabs();
  win.ctxSidebarGroupExpandTabs();

  // Hiding active focused group clears focus and switches to safe workspace.
  win.ctxSidebarGroupId = 'g1';
  win.ctxSidebarGroupToggleHidden();
  assert.equal(focusedGroup, '');
  assert.equal(switched.at(-1), 'w-safe');
  // Unhiding repaints dashboard because viewMode === 'unidex'.
  win.ctxSidebarGroupToggleHidden();
  assert.equal(refreshArgs.at(-1), true);

  // Delete checks confirmation, missing group, and cleans focus.
  confirmResult = false;
  await win.ctxSidebarGroupDelete();
  confirmResult = true;
  win.ctxSidebarGroupId = 'missing';
  await win.ctxSidebarGroupDelete();
  assert.ok(toasts.includes('Group not found'));

  win.ctxSidebarGroupId = 'g1';
  focusedGroup = 'g1';
  await win.ctxSidebarGroupDelete();
  assert.equal(focusedGroup, '');
  assert.ok(toasts.includes('Group deleted') && menusClosed >= 3);
});
