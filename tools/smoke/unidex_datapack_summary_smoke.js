const { waitForEveCoreHydrated } = require('./playwright-browser');
const { seedFileOriginState, appendDriftLink, runFileUrlSmoke } = require('./helpers/file-url-seed-smoke.cjs');

function buildSeedPayload() {
  return {
    links: [
      { id: 'alpha-1', title: 'Alpha One', url: 'https://example.com/alpha-1', workspace: 'main', category: 'Alpha', done: true },
      { id: 'alpha-2', title: 'Alpha Two', url: 'https://example.com/alpha-2', workspace: 'main', category: 'Alpha', done: false },
      { id: 'beta-1', title: 'Beta One', url: 'https://example.com/beta-1', workspace: 'child', category: 'Beta', done: false }
    ],
    config: {
      activeWorkspace: 'main',
      viewMode: 'unidex',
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
    && !!window.UnidexView
    && !!window.EveOS?.DatapackIndex
  ), undefined, { timeout: 120000 });
}

async function seedState(page, seed) {
  await seedFileOriginState(page, seed, {
    mutationSource: 'unidex-summary-seed',
    rebuildDatapack: 'unidex-summary-seed',
    renderDashboard: true
  });
}

async function settleRenderedConfigBaseline(page) {
  await page.waitForSelector('.unidex-shell .unidex-tabs', { timeout: 15000 });
  await page.evaluate(async () => {
    if (typeof window.saveConfig === 'function') {
      await window.saveConfig({
        immediate: true,
        source: 'unidex-summary-render-baseline',
        meta: { skipEditHistory: true }
      });
    }
    await window.EveOS.DatapackIndex.rebuild({
      reason: 'unidex-summary-render-baseline'
    });
  });
  await page.waitForFunction(() => (
    !!window.EveOS?.DatapackIndex?.hasUsableSnapshot?.()
  ), undefined, { timeout: 15000 });
}

async function injectTrackedDrift(page) {
  await appendDriftLink(page, {
    id: 'gamma-drift',
    title: 'Gamma Drift',
    url: 'https://example.com/gamma-drift',
    workspace: 'main',
    category: 'Gamma',
    done: false
  }, 'unidex-summary-drift');
}

async function runSmoke(page) {
  await page.waitForSelector('.unidex-shell .unidex-tabs', { timeout: 15000 });

  await page.waitForFunction(() => {
    const indexApi = window.EveOS?.DatapackIndex;
    const gammaSummary = indexApi?.getCardSummary?.('main', 'Gamma');
    return !!indexApi?.hasUsableSnapshot?.()
      && Number(gammaSummary?.bookmarkCount || 0) === 1;
  }, undefined, { timeout: 15000 });

  await page.evaluate(() => {
    if (typeof window.renderDashboard === 'function') window.renderDashboard();
  });

  await page.waitForFunction(() => {
    const mainTab = Array.from(document.querySelectorAll('.unidex-tab-btn')).find((button) => (
      String(button.querySelector('.unidex-tab-main')?.textContent || '').includes('Main')
    ));
    return String(mainTab?.querySelector('.unidex-tab-count')?.textContent || '').trim() === '3 links';
  }, undefined, { timeout: 15000 });

  const tabsStage = await page.evaluate(() => {
    return Array.from(document.querySelectorAll('.unidex-tab-btn')).map((button) => ({
      text: String(button.querySelector('.unidex-tab-main')?.textContent || '').trim(),
      count: String(button.querySelector('.unidex-tab-count')?.textContent || '').trim()
    }));
  });

  const mainTab = tabsStage.find((entry) => entry.text.includes('Main'));
  const childTab = tabsStage.find((entry) => entry.text.includes('Child'));
  if (!mainTab || mainTab.count !== '3 links') {
    throw new Error('Main tab count should reconcile to the rebuilt datapack count: ' + JSON.stringify(tabsStage));
  }
  if (!childTab || childTab.count !== '1 links') {
    throw new Error('Child tab count should stay pinned to indexed datapack count: ' + JSON.stringify(tabsStage));
  }

  await page.locator('.unidex-tab-btn', { hasText: 'Main' }).first().click();
  await page.waitForSelector('.unidex-shell .unidex-cards', { timeout: 15000 });

  const cardsStage = await page.evaluate(() => {
    const cards = Array.from(document.querySelectorAll('.unidex-cards .unidex-card')).map((card) => ({
      title: String(card.querySelector('.unidex-card-title')?.textContent || '').trim(),
      total: String(card.querySelector('.unidex-card-pill')?.textContent || '').trim(),
      meta: String(card.querySelector('.unidex-card-meta')?.textContent || '').trim()
    }));
    const subtabCounts = Array.from(document.querySelectorAll('.unidex-subtab-section-header .unidex-subtab-count')).map((node) => String(node.textContent || '').trim());
    return { cards, subtabCounts };
  });

  const alphaCard = cardsStage.cards.find((card) => card.title === 'Alpha');
  const gammaCard = cardsStage.cards.find((card) => card.title === 'Gamma');
  if (!alphaCard || alphaCard.total !== '2' || alphaCard.meta !== 'Done: 1 | Pending: 1') {
    throw new Error('Alpha card should reflect indexed bookmark and done counts: ' + JSON.stringify(cardsStage));
  }
  if (!gammaCard || gammaCard.total !== '1' || gammaCard.meta !== 'Done: 0 | Pending: 1') {
    throw new Error('Gamma card should appear after datapack reconciliation: ' + JSON.stringify(cardsStage));
  }
  if (!cardsStage.subtabCounts.includes('1 links')) {
    throw new Error('Child subtab section should reflect indexed count: ' + JSON.stringify(cardsStage));
  }

  const indexState = await page.evaluate(() => window.EveOS?.DatapackIndex?.getBuildState?.() || null);
  if (indexState?.dirty) {
    throw new Error('Datapack index should be clean after Unidex reconciliation: ' + JSON.stringify(indexState));
  }

  return { tabsStage, cardsStage, indexState };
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
        await settleRenderedConfigBaseline(page);
        await injectTrackedDrift(page);
        const smoke = await runSmoke(page);
        console.log(JSON.stringify({ ok: true, smoke, consoleErrors, pageErrors }, null, 2));
      }
    });
  } catch {
    process.exitCode = 1;
  }
}

main();
