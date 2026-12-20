const path = require('path');
const { chromium } = require('playwright');

const REPO_ROOT = path.resolve(__dirname, '..', '..');
const FILE_URL = 'file:///' + path.join(REPO_ROOT, 'EveOS.html').replace(/\\/g, '/');

function buildSeedPayload() {
  return {
    links: [
      { id: 'main-alpha-1', title: 'Main Alpha One', url: 'https://example.com/main-alpha-1', workspace: 'main', category: 'Alpha', done: false },
      { id: 'child-alpha-1', title: 'Child Alpha One', url: 'https://example.com/child-alpha-1', workspace: 'child', category: 'Alpha', done: false }
    ],
    bookmarkFolders: {
      'main::Alpha': {
        nodes: [
          { id: 'main-folder-a', name: 'Main Folder', parentId: null, order: 0, createdAt: 1, updatedAt: 1 }
        ],
        settings: { clickBehaviorMode: 'inherit' }
      },
      'child::Alpha': {
        nodes: [
          { id: 'child-folder-a', name: 'Child Folder', parentId: null, order: 0, createdAt: 1, updatedAt: 1 }
        ],
        settings: { clickBehaviorMode: 'inherit' }
      }
    },
    config: {
      activeWorkspace: 'main',
      viewMode: 'grid',
      showInactiveTabs: true,
      workspaces: [
        {
          id: 'main',
          name: 'Main',
          icon: 'folder',
          subTabs: [
            { id: 'child', name: 'Child', icon: 'folder', hiddenInParent: false, subTabs: [] }
          ]
        }
      ],
      categoryOrder: ['Alpha'],
      categoryOrderByWorkspace: {
        main: ['Alpha'],
        child: ['Alpha']
      },
      hideStats: ['Alpha'],
      hideStatsScoped: []
    }
  };
}

async function waitForApp(page) {
  await page.waitForFunction(() => (
    typeof window.renderDashboard === 'function'
    && typeof window.switchWorkspace === 'function'
    && typeof window.confirmRename === 'function'
    && !!window.EveBookmarkFolders?.renameCategoryScope
    && !!window.EveCategoryOrder?.renameCategory
    && !!window.__EVE_DEFERRED_SCRIPT_STATE?.completedAt
  ), undefined, { timeout: 120000 });
  await page.waitForTimeout(250);
}

async function waitForHydratedCardLinks(page, selector, expectedTitle, label) {
  await page.waitForSelector(selector, { timeout: 15000 });
  const card = page.locator(selector).first();
  const before = await card.evaluate((node) => ({
    deferred: node.getAttribute('data-card-deferred') === '1',
    onDemand: node.getAttribute('data-card-hydrate-on-demand') === '1',
    hydrating: node.getAttribute('data-card-hydrating') === '1'
  }));
  if (before.deferred && before.onDemand) {
    await card.hover();
  }

  try {
    await page.waitForFunction(({ selector, expectedTitle }) => {
      const node = document.querySelector(selector);
      if (!node || node.getAttribute('data-card-deferred') === '1') return false;
      const titles = Array.from(node.querySelectorAll('li a'))
        .map((anchor) => String(anchor.textContent || '').trim())
        .filter(Boolean);
      return titles.includes(expectedTitle);
    }, { selector, expectedTitle }, { timeout: 15000 });
  } catch (error) {
    const diagnostics = await page.evaluate(({ selector }) => {
      const node = document.querySelector(selector);
      const workspaceId = String(node?.getAttribute('data-card-workspace') || '').trim();
      const categoryName = String(node?.getAttribute('data-card-category') || '').trim();
      const liveLinks = typeof window.getLiveLinks === 'function'
        ? window.getLiveLinks()
        : (Array.isArray(window.links) ? window.links : []);
      return {
        activeWorkspace: String(window.config?.activeWorkspace || ''),
        cardExists: !!node,
        deferred: node?.getAttribute('data-card-deferred') === '1',
        onDemand: node?.getAttribute('data-card-hydrate-on-demand') === '1',
        hydrating: node?.getAttribute('data-card-hydrating') === '1',
        cardText: String(node?.textContent || '').trim().slice(0, 800),
        anchorTitles: Array.from(node?.querySelectorAll('li a') || [])
          .map((anchor) => String(anchor.textContent || '').trim())
          .filter(Boolean),
        scopedLinks: liveLinks
          .filter((link) => (
            String(link?.workspace || 'main').trim() === workspaceId
            && String(link?.category || 'Unsorted').trim() === categoryName
          ))
          .map((link) => ({
            id: String(link?.id || ''),
            title: String(link?.title || ''),
            workspace: String(link?.workspace || ''),
            category: String(link?.category || ''),
            folderId: String(link?.folderId || '')
          }))
      };
    }, { selector });
    throw new Error(label + ' did not hydrate expected bookmark: ' + JSON.stringify(diagnostics));
  }

  return page.evaluate((selector) => {
    const node = document.querySelector(selector);
    return Array.from(node?.querySelectorAll('li a') || [])
      .map((anchor) => String(anchor.textContent || '').trim())
      .filter(Boolean);
  }, selector);
}

async function seedState(page, seed) {
  await page.evaluate(async (payload) => {
    config = JSON.parse(JSON.stringify(payload.config));
    links = JSON.parse(JSON.stringify(payload.links));
    bookmarkFolders = JSON.parse(JSON.stringify(payload.bookmarkFolders || {}));
    window.config = config;
    window.links = links;
    window.bookmarkFolders = bookmarkFolders;
    if (window.eveState) {
      window.eveState.config = config;
      window.eveState.links = links;
      window.eveState.bookmarkFolders = bookmarkFolders;
    }

    const folderStoreApi = window.EveBookmarkFolders?._shared || null;
    if (folderStoreApi?.setScopedTree) {
      Object.keys(payload.bookmarkFolders || {}).forEach((scopedKey) => {
        const parts = String(scopedKey || '').split('::');
        const workspaceId = String(parts[0] || 'main').trim() || 'main';
        const categoryName = String(parts.slice(1).join('::') || 'Unsorted').trim() || 'Unsorted';
        folderStoreApi.setScopedTree(workspaceId, categoryName, payload.bookmarkFolders[scopedKey], { persist: false });
      });
    }

    try {
      localStorage.setItem('eveV22Data', JSON.stringify(links));
      localStorage.setItem('eveV22Config', JSON.stringify(config));
      localStorage.setItem('eveV22BookmarkFolders', JSON.stringify(bookmarkFolders));
    } catch (error) {
      // file:// can reject localStorage writes
    }

    if (typeof window.renderDashboard === 'function') window.renderDashboard();
  }, seed);
}

async function runSmoke(page) {
  await page.waitForSelector('.category-card[data-card-category="Alpha"][data-card-workspace="main"]', { timeout: 15000 });

  const snapshot = await page.evaluate(() => {
    window.showToast = function () {};
    // Rename before a dashboard render has migrated legacy task-mode flags.
    window.config.hideStats = ['Alpha'];
    window.config.hideStatsScoped = [];
    window.ctxWsId = 'main';
    document.getElementById('oldCatName').value = 'Alpha';
    document.getElementById('renameInput').value = 'Beta';
    window.confirmRename();

    const linksState = Array.isArray(window.links)
      ? window.links.map((link) => ({
          id: String(link.id || '').trim(),
          workspace: String(link.workspace || '').trim(),
          category: String(link.category || '').trim()
        }))
      : [];
    const folderStore = window.eveState?.bookmarkFolders || window.bookmarkFolders || {};
    const folderKeys = Object.keys(folderStore).sort();
    const orderStore = window.config?.categoryOrderByWorkspace || {};

    return {
      linksState,
      folderKeys,
      mainOrder: Array.isArray(orderStore.main) ? orderStore.main.slice() : [],
      childOrder: Array.isArray(orderStore.child) ? orderStore.child.slice() : [],
      hideStats: Array.isArray(window.config?.hideStats) ? window.config.hideStats.slice() : [],
      hideStatsScoped: Array.isArray(window.config?.hideStatsScoped) ? window.config.hideStatsScoped.slice().sort() : []
    };
  });

  if (JSON.stringify(snapshot.linksState) !== JSON.stringify([
    { id: 'main-alpha-1', workspace: 'main', category: 'Beta' },
    { id: 'child-alpha-1', workspace: 'child', category: 'Alpha' }
  ])) {
    throw new Error('Scoped category rename touched the wrong links: ' + JSON.stringify(snapshot));
  }
  if (JSON.stringify(snapshot.folderKeys) !== JSON.stringify(['child::Alpha', 'main::Beta'])) {
    throw new Error('Scoped category rename moved wrong folder trees: ' + JSON.stringify(snapshot));
  }
  if (JSON.stringify(snapshot.mainOrder) !== JSON.stringify(['Beta'])) {
    throw new Error('Scoped category rename did not update main category order correctly: ' + JSON.stringify(snapshot));
  }
  if (JSON.stringify(snapshot.childOrder) !== JSON.stringify(['Alpha'])) {
    throw new Error('Scoped category rename should preserve child category order: ' + JSON.stringify(snapshot));
  }
  if (JSON.stringify(snapshot.hideStats) !== JSON.stringify([])) {
    throw new Error('Legacy hideStats should migrate into scoped task-mode keys: ' + JSON.stringify(snapshot));
  }
  if (JSON.stringify(snapshot.hideStatsScoped) !== JSON.stringify(['child::Alpha', 'main::Beta'])) {
    throw new Error('Scoped task-mode store did not move with the renamed main category: ' + JSON.stringify(snapshot));
  }

  await page.evaluate(() => {
    if (typeof window.renderDashboard === 'function') window.renderDashboard();
  });

  const mainCardTitles = await waitForHydratedCardLinks(
    page,
    '.category-card[data-card-category="Beta"][data-card-workspace="main"]',
    'Main Alpha One',
    'Main renamed card'
  );

  await page.evaluate(() => {
    switchWorkspace('child', { forceRender: true });
  });

  const childCardTitles = await waitForHydratedCardLinks(
    page,
    '.category-card[data-card-category="Alpha"][data-card-workspace="child"]',
    'Child Alpha One',
    'Child Alpha card'
  );

  if (JSON.stringify(mainCardTitles) !== JSON.stringify(['Main Alpha One'])) {
    throw new Error('Main renamed card did not survive scoped rename: ' + JSON.stringify(mainCardTitles));
  }
  if (JSON.stringify(childCardTitles) !== JSON.stringify(['Child Alpha One'])) {
    throw new Error('Child Alpha card did not survive main-scoped rename: ' + JSON.stringify(childCardTitles));
  }

  return {
    snapshot,
    mainCardTitles,
    childCardTitles
  };
}

async function checkChildRename(page, settings) {
  const seed = buildSeedPayload();
  Object.assign(seed.config, {
    cardDescriptions: { 'main::Alpha': 'Parent', 'child::Alpha': 'Child' },
    smartCardWeights: ['child::Alpha', 'main::Alpha'],
    customOrderEnabled: ['child::Alpha', 'main::Alpha'],
    customOrderSort: { 'main::Alpha': 'desc', 'child::Alpha': 'asc' },
    customOrder: { 'main::Alpha': { 'main-alpha-1': 7 }, 'child::Alpha': { 'child-alpha-1': 3 } }
  });
  await seedState(page, seed);
  await page.evaluate(() => {
    window.showCategoryContextMenu(new MouseEvent('contextmenu', { clientX: 90, clientY: 80 }), 'Alpha', 'child');
  });
  const menu = page.locator('#cat-context-menu');
  if (settings) {
    await menu.getByText('Search & Settings', { exact: false }).click({ timeout: 6000 });
    await page.locator('#tab-btn-general').click({ timeout: 6000 });
    await page.evaluate(() => { window.ctxWsId = 'main'; });
    await page.locator('#categorySettingsModal').getByRole('button', { name: /Rename Category/ }).tap({ timeout: 6000 });
  } else {
    await menu.getByText(/Rename$/).click({ timeout: 6000 });
  }
  await page.locator('#renameInput').fill('Bravo', { timeout: 6000 });
  await page.evaluate(() => { window.ctxWsId = 'main'; });
  if (settings) await page.keyboard.press('Enter');
  else await page.locator('#renameModal .btn-primary').click({ timeout: 6000 });
  const result = await page.evaluate(() => {
    const cfg = window.config;
    const flags = [cfg.smartCardWeights, cfg.customOrderEnabled, cfg.hideStatsScoped];
    return {
      links: window.links.map(link => [link.workspace, link.category].join('=')).sort(),
      folders: Object.keys(window.eveState.bookmarkFolders).sort(),
      order: [cfg.categoryOrderByWorkspace.main, cfg.categoryOrderByWorkspace.child],
      flags: flags.map(list => list.slice().sort()),
      details: ['main::Alpha', 'child::Bravo', 'child::Alpha'].map(key => [
        cfg.cardDescriptions[key], cfg.customOrderSort[key], cfg.customOrder[key]
      ])
    };
  });
  const scopes = ['child::Bravo', 'main::Alpha'];
  const expected = {
    links: ['child=Bravo', 'main=Alpha'], folders: scopes, order: [['Alpha'], ['Bravo']],
    flags: [scopes, scopes, scopes],
    details: [['Parent', 'desc', { 'main-alpha-1': 7 }], ['Child', 'asc', { 'child-alpha-1': 3 }], [null, null, null]]
  };
  if (JSON.stringify(result) !== JSON.stringify(expected)) {
    throw new Error('Child rename via ' + (settings ? 'settings' : 'menu') + ' changed scope or lost settings: ' + JSON.stringify(result));
  }
}

async function checkRenameMerge(page) {
  const seed = buildSeedPayload();
  seed.links.push({ ...seed.links[1], id: 'child-bravo', category: 'Bravo', title: 'Child Bravo' });
  seed.config.categoryOrderByWorkspace.child.push('Bravo');
  seed.config.customOrder = { 'child::Alpha': { 'child-alpha-1': 2 }, 'child::Bravo': { 'child-bravo': 8 } };
  seed.config.customOrderEnabled = ['child::Alpha', 'child::Bravo'];
  seed.config.cardDescriptions = { 'child::Alpha': 'Source', 'child::Bravo': 'Destination' };
  await seedState(page, seed);
  await page.evaluate(() => {
    window.openRenameModal('Alpha', 'child');
    document.getElementById('renameInput').value = 'Bravo';
    window.ctxWsId = 'main';
    window.confirmRename();
    window.confirmRename();
    const cfg = window.config;
    const numbers = cfg.customOrder['child::Bravo'];
    if (window.links.find(link => link.id === 'main-alpha-1')?.category !== 'Alpha'
        || window.links.filter(link => link.workspace === 'child' && link.category === 'Bravo').length !== 2
        || cfg.cardDescriptions['child::Bravo'] !== 'Destination' || cfg.customOrder['child::Alpha']
        || cfg.customOrderEnabled.join() !== 'child::Bravo'
        || numbers['child-alpha-1'] !== 2 || numbers['child-bravo'] !== 8) {
      throw new Error('Rename merge lost settings or a repeated confirmation affected the parent');
    }
  });
}

async function checkMissingRenameTools(page) {
  await seedState(page, buildSeedPayload());
  await page.evaluate(() => {
    const folders = window.EveBookmarkFolders;
    const order = window.EveCategoryOrder;
    const snapshot = () => JSON.stringify([window.links, window.eveState.bookmarkFolders,
      window.config.categoryOrderByWorkspace, window.config.hideStatsScoped]);
    const before = snapshot();
    window.openRenameModal('Alpha', 'child');
    document.getElementById('renameInput').value = 'Bravo';
    for (const [owner, method] of [[folders, 'renameCategoryScope'], [folders, 'renameCardTaskScope'], [order, 'renameCategory']]) {
      const original = owner[method];
      try {
        owner[method] = undefined;
        window.confirmRename();
        if (snapshot() !== before) throw new Error('Partial rename without ' + method);
      } finally {
        owner[method] = original;
      }
    }
    window.closeModals();
  });
}

async function main() {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({ hasTouch: true, viewport: { width: 1600, height: 1000 } });
  const consoleErrors = [];
  const pageErrors = [];

  page.on('console', (message) => {
    if (message.type() === 'error') consoleErrors.push(message.text());
  });
  page.on('pageerror', (error) => {
    pageErrors.push(String(error && error.message ? error.message : error));
  });

  try {
    await page.goto(FILE_URL, { waitUntil: 'domcontentloaded', timeout: 120000 });
    await waitForApp(page);
    await checkMissingRenameTools(page);
    await checkChildRename(page, false);
    await checkChildRename(page, true);
    await checkRenameMerge(page);
    await seedState(page, buildSeedPayload());
    const smoke = await runSmoke(page);
    console.log(JSON.stringify({
      ok: true,
      smoke,
      consoleErrors,
      pageErrors
    }, null, 2));
  } catch (error) {
    console.error(JSON.stringify({
      ok: false,
      error: String(error && error.stack ? error.stack : error),
      consoleErrors,
      pageErrors
    }, null, 2));
    process.exitCode = 1;
  } finally {
    await browser.close();
  }
}

main();
