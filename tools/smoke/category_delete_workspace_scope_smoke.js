const path = require('path');
const { chromium } = require('playwright');
const { buildScopedCategorySeed: buildSeedPayload, seedState, waitForHydratedCardLinks } = require('./helpers/category-workspace-fixture.cjs');

const REPO_ROOT = path.resolve(__dirname, '..', '..');
const FILE_URL = 'file:///' + path.join(REPO_ROOT, 'EveOS.html').replace(/\\/g, '/');

async function waitForApp(page) {
  await page.waitForFunction(() => (
    typeof window.renderDashboard === 'function'
    && typeof window.switchWorkspace === 'function'
    && !!window.EveBookmarkFolders?.deleteCategoryScope
    && !!window.EveCategoryOrder?.removeCategory
    && !!window.__EVE_DEFERRED_SCRIPT_STATE?.completedAt
  ), undefined, { timeout: 120000 });
  await page.waitForTimeout(250);
}

async function runSmoke(page) {
  await page.waitForSelector('.category-card[data-card-category="Alpha"][data-card-workspace="main"]', { timeout: 15000 });

  const snapshot = await page.evaluate(async () => {
    window.showConfirm = async function () { return true; };
    window.showToast = function () {};
    window.ctxWsId = 'main';
    window.ctxCatName = 'Alpha';
    await window.deleteCategory('Alpha');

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
      childOrder: Array.isArray(orderStore.child) ? orderStore.child.slice() : []
    };
  });

  if (JSON.stringify(snapshot.linksState) !== JSON.stringify([
    { id: 'child-alpha-1', workspace: 'child', category: 'Alpha' }
  ])) {
    throw new Error('Scoped category deletion removed wrong links: ' + JSON.stringify(snapshot));
  }
  if (JSON.stringify(snapshot.folderKeys) !== JSON.stringify(['child::Alpha'])) {
    throw new Error('Scoped category deletion removed wrong folder trees: ' + JSON.stringify(snapshot));
  }
  if (snapshot.mainOrder.includes('Alpha')) {
    throw new Error('Scoped category deletion should remove Alpha from main category order: ' + JSON.stringify(snapshot));
  }
  if (!snapshot.childOrder.includes('Alpha')) {
    throw new Error('Scoped category deletion should preserve Alpha in child category order: ' + JSON.stringify(snapshot));
  }

  await page.evaluate(() => {
    switchWorkspace('child', { forceRender: true });
  });

  const childCardTitles = await waitForHydratedCardLinks(
    page,
    '.category-card[data-card-category="Alpha"][data-card-workspace="child"]',
    'Child Alpha One',
    'Child Alpha card after main-scoped delete'
  );

  if (JSON.stringify(childCardTitles) !== JSON.stringify(['Child Alpha One'])) {
    throw new Error('Child Alpha card did not survive main-scoped delete: ' + JSON.stringify(childCardTitles));
  }

  return {
    snapshot,
    childCardTitles
  };
}

async function checkMissingScopeGuard(page) {
  await seedState(page, buildSeedPayload());
  await page.evaluate(async () => {
    const api = window.EveBookmarkFolders;
    const order = window.EveCategoryOrder;
    const original = [api.deleteCategoryScope, order.removeCategory, window.showConfirm];
    const snapshot = () => JSON.stringify([window.links, window.eveState.bookmarkFolders,
      window.config.categoryOrderByWorkspace]);
    const before = snapshot();
    try {
      window.showConfirm = async () => true;
      for (const [owner, method] of [[api, 'deleteCategoryScope'], [order, 'removeCategory']]) {
        const saved = owner[method];
        owner[method] = undefined;
        if (owner[method] !== undefined) throw new Error('Scoped fixture was not disabled');
        await window.deleteCategory('Alpha', 'child');
        owner[method] = saved;
        if (snapshot() !== before) throw new Error('Partial deletion without ' + method);
      }
    } finally {
      [api.deleteCategoryScope, order.removeCategory, window.showConfirm] = original;
    }
  });
}

async function checkChildDelete(page, settings) {
  await seedState(page, buildSeedPayload());
  await page.evaluate(() => {
    window.showCategoryContextMenu(new MouseEvent('contextmenu', { clientX: 90, clientY: 80 }), 'Alpha', 'child');
  });
  const menu = page.locator('#cat-context-menu');
  if (settings) {
    await menu.getByText('Search & Settings', { exact: false }).click({ timeout: 6000 });
    await page.locator('#tab-btn-general').click({ timeout: 6000 });
    // A later menu context must not retarget the already open dialog.
    await page.evaluate(() => { window.ctxWsId = 'main'; });
    await page.locator('#categorySettingsModal').getByRole('button', { name: /Delete Category/ }).tap({ timeout: 6000 });
  } else {
    await menu.locator('.ctx-item').filter({ hasText: /Delete$/ }).click({ timeout: 6000 });
  }
  await page.locator('#custom-modal-confirm').waitFor({ state: 'visible', timeout: 5000 });
  if (settings) await page.keyboard.press('Enter');
  else await page.locator('#custom-modal-confirm').click();
  const state = await page.evaluate(() => ({
    active: window.config.activeWorkspace,
    ids: window.links.map(link => link.id),
    folders: Object.keys(window.eveState.bookmarkFolders).sort(),
    main: window.config.categoryOrderByWorkspace.main,
    child: window.config.categoryOrderByWorkspace.child
  }));
  if (state.active !== 'main' || state.ids.join() !== 'main-alpha-1' ||
      state.folders.join() !== 'main::Alpha' || !state.main.includes('Alpha') || state.child.includes('Alpha')) {
    throw new Error('Child delete via ' + (settings ? 'settings' : 'menu') +
      ' must preserve the active parent: ' + JSON.stringify(state));
  }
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
    await checkMissingScopeGuard(page);
    await checkChildDelete(page, false);
    await checkChildDelete(page, true);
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
