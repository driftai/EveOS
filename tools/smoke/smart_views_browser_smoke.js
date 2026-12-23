const fs = require('fs');
const path = require('path');
const os = require('os');
const { spawn } = require('child_process');
const { chromium, getFreePort, waitForStatus } = require('./playwright-browser');
const { buildSeedPayload, seedSmartViewsStorage } = require('./helpers/smart-views-fixture.cjs');

const REPO_ROOT = path.resolve(__dirname, '..', '..');
const LOG_FILE = path.join(os.tmpdir(), 'eve-smart-views-browser-smoke.log');

function logStep(message) {
  fs.appendFileSync(LOG_FILE, `[${new Date().toISOString()}] ${message}\n`);
}

async function runBrowserSmoke(page) {
  const categoryName = 'Reading';
  const cardSelector = `.category-card[data-card-category="${categoryName}"][data-card-workspace="main"]`;
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  async function smokeLog(message) {
    logStep(String(message || ''));
  }

  async function currentTileTitles() {
    return page.locator(`${cardSelector} .folder-tile .folder-tile-title`).evaluateAll((nodes) => nodes
      .filter((node) => node.closest('.folder-tile')?.getClientRects().length > 0)
      .map((node) => (node.textContent || '').trim())
      .filter(Boolean));
  }

  async function currentGhostEditCount() {
    return page.locator(`${cardSelector} .folder-tile-ghost .folder-tile-edit-btn`).evaluateAll((nodes) => nodes
      .filter((node) => node.getClientRects().length > 0).length);
  }

  async function waitForFolderTile(title, timeoutMs = 5000) {
    await page.waitForFunction(({ cardSelector, title }) => {
      const card = document.querySelector(cardSelector);
      if (!card) return false;
      return Array.from(card.querySelectorAll('.folder-tile')).some((tile) => {
        if (tile.getClientRects().length === 0) return false;
        const text = (tile.querySelector('.folder-tile-title')?.textContent || '').trim();
        return text === title;
      });
    }, { cardSelector, title }, { timeout: timeoutMs });
  }

  async function clickFolderTile(title, timeoutMs = 5000) {
    await smokeLog(`click:start:${title}`);
    await waitForFolderTile(title, timeoutMs);
    await page.evaluate(({ cardSelector, title }) => {
      const card = document.querySelector(cardSelector);
      if (!card) throw new Error(`Card not found for ${cardSelector}`);
      const tile = Array.from(card.querySelectorAll('.folder-tile')).find((node) => {
        if (node.getClientRects().length === 0) return false;
        const text = (node.querySelector('.folder-tile-title')?.textContent || '').trim();
        return text === title;
      });
      if (!tile) throw new Error(`Folder tile not found: ${title}`);
      tile.scrollIntoView({ block: 'center', inline: 'center' });
      tile.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
    }, { cardSelector, title });
    await wait(300);
    await smokeLog(`click:done:${title}`);
  }

  async function exitFolder() {
    await smokeLog('exit-folder:start');
    await page.evaluate(({ categoryName }) => {
      window.EveFolderViewV2.exitFolder(null, categoryName, 'main');
    }, { categoryName });
    await wait(150);
    await smokeLog('exit-folder:done');
  }

  async function resetRootView() {
    await smokeLog('reset-root:start');
    await page.evaluate(({ categoryName }) => {
      const key = `main::${categoryName}`;
      const cfg = window.eveState?.config;
      if (cfg?.activeManhwaFolders) delete cfg.activeManhwaFolders[key];
      if (cfg?.activeManhwaFolderChains) delete cfg.activeManhwaFolderChains[key];
      if (cfg?.activeManhwaScopeRoots) delete cfg.activeManhwaScopeRoots[key];
      if (typeof window.renderDashboard === 'function') window.renderDashboard();
    }, { categoryName });
    await wait(300);
    await page.locator(cardSelector).waitFor({ state: 'visible', timeout: 10000 });
    await waitForFolderTile('[ System Views ]', 10000);
    await smokeLog('reset-root:done');
  }

  await page.locator(cardSelector).waitFor({ state: 'visible', timeout: 10000 });
  await smokeLog('card:reading:ready');

  await waitForFolderTile('[ System Views ]', 8000);
  await smokeLog('tile:system-views:ready');

  const topLevel = await currentTileTitles();
  if (!topLevel.includes('[ System Views ]')) {
    throw new Error(`System Views missing from top level: ${topLevel.join(' | ')}`);
  }

  await clickFolderTile('[ System Views ]');
  await clickFolderTile('[ Smart Indexes ]');
  await smokeLog('branch:smart-indexes');

  const indexTiles = await currentTileTitles();
  const expectedIndexes = [
    '[ By Tags ]',
    '[ By Genres ]',
    '[ By Authors ]',
    '[ By Language ]',
    '[ By Rating ]',
    '[ By Confidence ]',
    '[ By Title ]',
    '[ By Status ]',
    '[ By Last Read ]',
    '[ By Progress Units ]',
    '[ By Demographic ]',
    '[ By Publication Era ]'
  ];
  expectedIndexes.forEach((label) => {
    if (!indexTiles.includes(label)) {
      throw new Error(`Missing smart index tile: ${label} :: ${indexTiles.join(' | ')}`);
    }
  });

  if (await currentGhostEditCount() !== 0) {
    throw new Error('Ghost tiles should not expose edit buttons');
  }

  await resetRootView();
  await clickFolderTile('[ System Views ]');
  await clickFolderTile('[ Smart Indexes ]');
  await clickFolderTile('[ By Tags ]');
  await clickFolderTile('[ Action ]');
  await smokeLog('branch:by-tags:action');

  const actionTiles = await currentTileTitles();
  ['[ By Tags ]', '[ By Rating ]', '[ By Confidence ]', '[ Maintenance ]', '[ Activity ]', '[ Domains ]'].forEach((label) => {
    if (!actionTiles.includes(label)) {
      throw new Error(`Missing recursive action tile: ${label} :: ${actionTiles.join(' | ')}`);
    }
  });

  await clickFolderTile('[ Maintenance ]');
  await smokeLog('branch:action:maintenance');
  const maintenanceTiles = await currentTileTitles();
  if (!maintenanceTiles.includes('[ Missing Covers ]')) {
    throw new Error(`Missing maintenance branch inside action scope: ${maintenanceTiles.join(' | ')}`);
  }

  await resetRootView();
  await clickFolderTile('[ System Views ]');
  await clickFolderTile('[ Domains ]');
  await clickFolderTile('[ ALPHA.EXAMPLE.COM ]');
  await smokeLog('branch:domains:alpha');

  const domainTiles = await currentTileTitles();
  ['[ Maintenance ]', '[ Activity ]', '[ Insights ]', '[ By Tags ]', '[ By Rating ]'].forEach((label) => {
    if (!domainTiles.includes(label)) {
      throw new Error(`Missing recursive domain tile: ${label} :: ${domainTiles.join(' | ')}`);
    }
  });
  if (domainTiles.includes('[ Domains ]')) {
    throw new Error(`Domains should not immediately recurse inside a single-domain branch :: ${domainTiles.join(' | ')}`);
  }

  await resetRootView();
  await clickFolderTile('[ System Views ]');
  await clickFolderTile('[ Insights ]');
  await clickFolderTile('[ Large Folders (>15) ]');
  await smokeLog('branch:insights:large-folders:root');

  const largeFolderTiles = await currentTileTitles();
  ['[ By Tags ]', '[ By Rating ]', '[ Maintenance ]', '[ Activity ]', '[ Insights ]'].forEach((label) => {
    if (!largeFolderTiles.includes(label)) {
      throw new Error(`Missing recursive large-folders tile: ${label} :: ${largeFolderTiles.join(' | ')}`);
    }
  });

  await resetRootView();
  await clickFolderTile('H18');
  await clickFolderTile('[ System Views ]');
  await clickFolderTile('[ Insights ]');
  await clickFolderTile('[ Large Folders (>15) ]');
  await smokeLog('branch:insights:large-folders:nested');

  const nestedLargeFolderTiles = await currentTileTitles();
  ['[ By Tags ]', '[ By Rating ]', '[ Maintenance ]', '[ Activity ]', '[ Insights ]'].forEach((label) => {
    if (!nestedLargeFolderTiles.includes(label)) {
      throw new Error(`Missing nested recursive large-folders tile: ${label} :: ${nestedLargeFolderTiles.join(' | ')}`);
    }
  });

  await resetRootView();

  await smokeLog('ghost-toggle:publication-era:await-api');
  await page.waitForFunction(() => (
    typeof window.EveFolderViewV2?.isGhostFolderEnabled === 'function' &&
    typeof window.EveFolderViewV2?.toggleGhostFolder === 'function'
  ), undefined, { timeout: 120000 });
  await smokeLog('ghost-toggle:publication-era:api-ready');

  const publicationEraInitiallyEnabled = await page.evaluate(({ categoryName }) => (
    window.EveFolderViewV2.isGhostFolderEnabled('main', categoryName, 'publication_index')
  ), { categoryName });
  if (!publicationEraInitiallyEnabled) {
    throw new Error('Publication era ghost folder should start enabled for the smoke seed');
  }

  await smokeLog('ghost-toggle:publication-era:start');
  await page.evaluate(({ categoryName }) => {
    window.EveFolderViewV2.toggleGhostFolder('main', categoryName, 'publication_index');
  }, { categoryName });
  await page.waitForFunction(({ categoryName }) => (
    window.EveFolderViewV2.isGhostFolderEnabled('main', categoryName, 'publication_index') === false
  ), { categoryName }, { timeout: 10000 });
  await wait(500);
  await smokeLog('ghost-toggle:publication-era:done');

  await resetRootView();
  await clickFolderTile('[ System Views ]');
  await clickFolderTile('[ Smart Indexes ]');
  await smokeLog('branch:smart-indexes:post-toggle');

  const afterToggleTiles = await currentTileTitles();
  if (afterToggleTiles.includes('[ By Publication Era ]')) {
    throw new Error('Publication era index should disappear after toggle off');
  }

  return {
    topLevel,
    indexTiles,
    actionTiles,
    maintenanceTiles,
    domainTiles,
    largeFolderTiles,
    nestedLargeFolderTiles,
    afterToggleTiles
  };
}

async function main() {
  fs.writeFileSync(LOG_FILE, '');
  const modularRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'eve-smart-views-store-'));
  const port = await getFreePort();
  let browser = null;
  const server = spawn('python', ['server/python-server.py', String(port), '--no-browser', '--modular-root', modularRoot], {
    cwd: REPO_ROOT,
    stdio: ['ignore', 'pipe', 'pipe']
  });

  let serverStdout = '';
  let serverStderr = '';
  server.stdout.on('data', (chunk) => { serverStdout += String(chunk); });
  server.stderr.on('data', (chunk) => { serverStderr += String(chunk); });

  try {
    logStep('wait:start');
    await waitForStatus(`http://localhost:${port}/api/status`);
    logStep('wait:done');

    browser = await chromium.launch({ headless: true });
    const page = await browser.newPage();
    await page.exposeFunction('__smartViewsLog', (message) => logStep(String(message || '')));
    const seed = buildSeedPayload(true);

    await seedSmartViewsStorage(page, seed);

    await page.goto(`http://localhost:${port}/EveOS.html`, { waitUntil: 'domcontentloaded', timeout: 120000 });
    logStep('goto:done');
    await page.waitForFunction(() => (
      !!window.EveBookmarkFolders &&
      !!window.EveFolderViewV2 &&
      !!window.openCategorySettings &&
      document.querySelector('.category-card')
    ), undefined, { timeout: 180000 });
    logStep('wait:core-ready');
    await page.waitForFunction(() => (
      !!document.querySelector('.category-card[data-card-category="Reading"][data-card-workspace="main"]')
    ), undefined, { timeout: 180000 });
    logStep('wait:reading-card-ready');
    await page.waitForTimeout(2500);
    logStep('wait:settle-done');

    const result = await runBrowserSmoke(page);
    logStep('run:done');
    console.log(`SMART_VIEWS_BROWSER_SMOKE_OK ${JSON.stringify(result)}`);
  } catch (error) {
    console.error(error && error.stack ? error.stack : String(error));
    console.error('--- SERVER STDOUT ---');
    console.error(serverStdout);
    console.error('--- SERVER STDERR ---');
    console.error(serverStderr);
    process.exitCode = 1;
  } finally {
    if (browser) {
      try { await browser.close(); } catch (error) {}
    }
    server.kill('SIGTERM');
    await new Promise((resolve) => setTimeout(resolve, 500));
    if (!server.killed) server.kill('SIGKILL');
    fs.rmSync(modularRoot, { recursive: true, force: true });
  }
}

main();
