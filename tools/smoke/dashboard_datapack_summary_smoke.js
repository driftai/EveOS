const { waitForEveCoreHydrated } = require('./playwright-browser');
const { seedFileOriginState, appendDriftLink, runFileUrlSmoke } = require('./helpers/file-url-seed-smoke.cjs');

function buildSeedPayload() {
  return {
    links: [
      { id: 'alpha-1', title: 'Alpha One', url: 'https://example.com/alpha-1', workspace: 'main', category: 'Alpha', done: false },
      { id: 'beta-1', title: 'Beta One', url: 'https://example.com/beta-1', workspace: 'child', category: 'Beta', done: false }
    ],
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
      categoryOrder: ['Alpha', 'Beta', 'Gamma'],
      hideStats: []
    }
  };
}

async function waitForApp(page) {
  await page.waitForFunction(() => (
    typeof window.renderDashboard === 'function'
    && !!window.EveOS?.DatapackIndex
    && !!window.renderCategories
  ), undefined, { timeout: 120000 });
}

async function seedState(page, seed) {
  await seedFileOriginState(page, seed, {
    mutationSource: 'dashboard-summary-seed',
    rebuildDatapack: 'dashboard-summary-seed',
    renderDashboard: true
  });
}

async function injectRawDrift(page) {
  await appendDriftLink(page, {
    id: 'gamma-drift',
    title: 'Gamma Drift',
    url: 'https://example.com/gamma-drift',
    workspace: 'main',
    category: 'Gamma',
    done: false
  });
}

async function runSmoke(page) {
  await page.waitForSelector('#dashboard-grid .category-card', { timeout: 15000 });

  const cards = await page.evaluate(() => {
    return Array.from(document.querySelectorAll('#dashboard-grid .category-card')).map((card) => {
      const titleNode = card.querySelector('.category-title-text, .category-title, h2, h3');
      return String(titleNode?.textContent || '').trim();
    }).filter(Boolean);
  });

  if (!cards.includes('Alpha') || !cards.includes('Beta')) {
    throw new Error('Expected indexed dashboard cards missing: ' + JSON.stringify(cards));
  }
  if (cards.includes('Gamma')) {
    throw new Error('Gamma drift card should not appear before reindexing: ' + JSON.stringify(cards));
  }

  return { cards };
}

async function main() {
  try {
    await runFileUrlSmoke({
      useConnect: true,
      onFailure: ({ error, consoleErrors, pageErrors }) => {
        console.error(JSON.stringify({
          ok: false,
          error: String(error && error.stack ? error.stack : error),
          consoleErrors,
          pageErrors
        }, null, 2));
        process.exitCode = 1;
      },
      run: async ({ page, consoleErrors, pageErrors }) => {
        await waitForEveCoreHydrated(page);
        await waitForApp(page);
        await seedState(page, buildSeedPayload());
        await injectRawDrift(page);
        const smoke = await runSmoke(page);
        console.log(JSON.stringify({ ok: true, smoke, consoleErrors, pageErrors }, null, 2));
      }
    });
  } catch {
    process.exitCode = 1;
  }
}

main();
