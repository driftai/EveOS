const fs = require('fs');
const path = require('path');
const os = require('os');
const { spawn } = require('child_process');
const { chromium, getFreePort, waitForStatus } = require('./playwright-browser');
const { buildSeedPayload, seedSmartViewsStorage } = require('./helpers/smart-views-fixture.cjs');

const REPO_ROOT = path.resolve(__dirname, '..', '..');

async function runSmoke(page) {
  return await page.evaluate(async () => {
    const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
    const categoryName = 'Reading';
    const workspaceId = 'main';

    function getCard() {
      return document.querySelector(`.category-card[data-card-category="${categoryName}"][data-card-workspace="${workspaceId}"]`);
    }

    function currentTileTitles() {
      const card = getCard();
      if (!card) return [];
      return Array.from(card.querySelectorAll('.folder-tile'))
        .filter((tile) => tile.getClientRects().length > 0)
        .map((tile) => (tile.querySelector('.folder-tile-title')?.textContent || '').trim())
        .filter(Boolean);
    }

    async function waitForFolderTile(title, timeoutMs = 8000) {
      const start = Date.now();
      while (Date.now() - start < timeoutMs) {
        const card = getCard();
        if (card) {
          const found = Array.from(card.querySelectorAll('.folder-tile')).find((el) => {
            if (el.getClientRects().length === 0) return false;
            return (el.querySelector('.folder-tile-title')?.textContent || '').trim() === title;
          });
          if (found) return found;
        }
        await wait(100);
      }
      throw new Error(`Folder tile not found: ${title} :: ${currentTileTitles().join(' | ')}`);
    }

    async function clickTile(title) {
      const tile = await waitForFolderTile(title);
      tile.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
      await wait(250);
    }

    await waitForFolderTile('[ System Views ]');
    await clickTile('[ System Views ]');
    await clickTile('[ Smart Indexes ]');
    const rootIndexTiles = currentTileTitles();
    if (!rootIndexTiles.includes('[ By Status ]')) {
      throw new Error(`Root smart indexes missing [ By Status ] :: ${rootIndexTiles.join(' | ')}`);
    }

    window.EveFolderViewV2.exitFolder(null, categoryName, workspaceId);
    await wait(150);
    await clickTile('H18');
    await clickTile('[ System Views ]');
    await clickTile('[ Insights ]');
    await clickTile('[ Large Folders (>15) ]');
    const h18LargeFolderTiles = currentTileTitles();
    ['[ By Tags ]', '[ By Rating ]', '[ Maintenance ]', '[ Activity ]', '[ Insights ]'].forEach((label) => {
      if (!h18LargeFolderTiles.includes(label)) {
        throw new Error(`H18 large-folder loop missing ${label} :: ${h18LargeFolderTiles.join(' | ')}`);
      }
    });

    window.EveFolderViewV2.exitFolder(null, categoryName, workspaceId);
    await wait(150);
    await clickTile('[ System Views ]');
    await clickTile('[ Smart Indexes ]');
    await clickTile('[ By Status ]');
    await clickTile('[ Reading ]');
    const readingTiles = currentTileTitles();
    ['[ Maintenance ]', '[ Activity ]', '[ Insights ]'].forEach((label) => {
      if (!readingTiles.includes(label)) {
        throw new Error(`Reading loop missing ${label} :: ${readingTiles.join(' | ')}`);
      }
    });

    return {
      rootIndexTiles,
      h18LargeFolderTiles,
      readingTiles
    };
  });
}

async function main() {
  const port = await getFreePort();
  const modularRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'eve-smart-views-loopback-'));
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
    await waitForStatus(`http://localhost:${port}/api/status`);

    browser = await chromium.launch({ headless: true });
    const page = await browser.newPage();
    const seed = buildSeedPayload();

    await seedSmartViewsStorage(page, seed);

    await page.goto(`http://localhost:${port}/EveOS.html`, { waitUntil: 'domcontentloaded', timeout: 120000 });
    await page.waitForFunction(() => (
      !!window.EveBookmarkFolders &&
      !!window.EveFolderViewV2 &&
      !!document.querySelector('.category-card[data-card-category="Reading"][data-card-workspace="main"]')
    ), undefined, { timeout: 180000 });
    await page.waitForTimeout(2500);

    const result = await runSmoke(page);
    console.log(`SMART_VIEWS_LOOPBACK_BROWSER_SMOKE_OK ${JSON.stringify(result)}`);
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
