const path = require('path');
const { seedFilteredIndex, injectRawDrift } = require('./helpers/hybrid-workspace-scope-fixture.cjs');
const { launchChromiumOrConnect, waitForEveCoreHydrated } = require('./playwright-browser');

const REPO_ROOT = path.resolve(__dirname, '..', '..');
const FILE_URL = 'file:///' + path.join(REPO_ROOT, 'EveOS.html').replace(/\\/g, '/');

async function waitForApp(page) {
  await page.waitForFunction(() => (
    typeof window.renderDashboard === 'function'
    && !!window.EveOS?.DatapackIndex
    && !!window.__EVE_DEFERRED_SCRIPT_STATE?.completedAt
  ), undefined, { timeout: 120000 });
  await page.waitForTimeout(250);
}

async function runSmoke(page) {
  await page.waitForSelector('.category-card[data-card-category="Alpha"][data-card-workspace="main"]', { timeout: 15000 });
  await page.fill('#search', 'Drift');
  await page.evaluate(() => {
    if (typeof window.renderDashboard === 'function') window.renderDashboard();
  });

  await page.waitForFunction(() => {
    const cards = Array.from(document.querySelectorAll('.category-card'));
    return cards.length > 0 && cards.every((card) => {
      const titleNode = card.querySelector('li a');
      return !titleNode || String(titleNode.textContent || '').includes('Drift');
    });
  }, undefined, { timeout: 15000 });

  const snapshot = await page.evaluate(() => {
    return {
      cardKeys: Array.from(document.querySelectorAll('.category-card')).map((card) => ({
        workspace: String(card.getAttribute('data-card-workspace') || '').trim(),
        category: String(card.getAttribute('data-card-category') || '').trim(),
        titles: Array.from(card.querySelectorAll('li a')).map((node) => String(node.textContent || '').trim()).filter(Boolean)
      })),
      searchValue: String(document.getElementById('search')?.value || '')
    };
  });

  if (snapshot.searchValue !== 'Drift') {
    throw new Error('Dashboard search input did not retain Drift query: ' + JSON.stringify(snapshot));
  }
  if (snapshot.cardKeys.length !== 1) {
    throw new Error('Filtered dashboard should show only one card for the drift hit: ' + JSON.stringify(snapshot));
  }
  const onlyCard = snapshot.cardKeys[0];
  if (onlyCard.workspace !== 'main' || onlyCard.category !== 'Alpha') {
    throw new Error('Filtered dashboard leaked wrong workspace/category card: ' + JSON.stringify(snapshot));
  }
  if (JSON.stringify(onlyCard.titles) !== JSON.stringify(['Main Alpha Drift'])) {
    throw new Error('Filtered dashboard should show only the live drift match: ' + JSON.stringify(snapshot));
  }

  return snapshot;
}

async function main() {
  const { browser } = await launchChromiumOrConnect({ headless: true });
  const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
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
    await waitForEveCoreHydrated(page);
    await waitForApp(page);
    await seedFilteredIndex(page, 'dashboard-filter-seed');
    await injectRawDrift(page);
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
