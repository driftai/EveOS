const path = require('path');
const { launchChromiumOrConnect, waitForEveCoreHydrated } = require('./playwright-browser');

const REPO_ROOT = path.resolve(__dirname, '..', '..');
const FILE_URL = 'file:///' + path.join(REPO_ROOT, 'EveOS.html').replace(/\\/g, '/');

function buildSeedPayload() {
  return {
    links: [
      { id: 'alpha-1', title: 'Alpha One', url: 'https://example.com/alpha-1', workspace: 'main', category: 'Alpha', done: false },
      { id: 'beta-1', title: 'Beta One', url: 'https://example.com/beta-1', workspace: 'main', category: 'Beta', done: false }
    ],
    config: {
      activeWorkspace: 'main',
      viewMode: 'grid',
      showInactiveTabs: true,
      workspaces: [
        { id: 'main', name: 'Main', icon: 'folder', subTabs: [] }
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
  ), undefined, { timeout: 120000 });
}

async function seedState(page, seed) {
  await page.evaluate(async (payload) => {
    config = Object.assign({}, config || {}, JSON.parse(JSON.stringify(payload.config)));
    links = JSON.parse(JSON.stringify(payload.links));
    window.config = config;
    window.links = links;
    if (window.eveState) {
      window.eveState.config = config;
      window.eveState.links = links;
    }

    // Establish the same acknowledged baselines as ordinary application edits.
    // Direct legacy writes leave the config mutation baseline at startup values.
    const configSaved = await window.saveConfig({ immediate: true, source: 'dirty-rebuild-seed-config' });
    const dataSaved = await window.saveData({ immediate: true, skipRender: true, skipSuggestions: true, source: 'dirty-rebuild-seed-data' });
    if (configSaved !== true || dataSaved !== true) throw new Error('Seed persistence refused: ' + JSON.stringify({ configSaved, dataSaved }));
    await window.EveOS.DatapackIndex.rebuild({ reason: 'dirty-rebuild-seed' });
    if (typeof window.renderDashboard === 'function') window.renderDashboard();
  }, seed);
}

async function mutateAndDirty(page) {
  return page.evaluate(async () => {
    const driftLink = {
      id: 'gamma-1',
      title: 'Gamma One',
      url: 'https://example.com/gamma-1',
      workspace: 'main',
      category: 'Gamma',
      done: false
    };
    const nextLinks = Array.isArray(window.links) ? window.links.slice() : [];
    nextLinks.push(driftLink);
    links = nextLinks;
    window.links = nextLinks;
    if (window.eveState) window.eveState.links = nextLinks;
    const pending = window.saveData({
      immediate: true, skipRender: true, skipSuggestions: true, source: 'dirty-rebuild-drift'
    });
    // Capture the synchronous invalidation before waiting for asynchronous persistence.
    const dirtyState = window.EveOS.DatapackIndex.getBuildState();
    if (await pending !== true) throw new Error('Mutation persistence refused');
    if (typeof window.renderDashboard === 'function') window.renderDashboard();
    return dirtyState;
  });
}

// Wait for a quiet, clean revision rather than the first transient clean sample.
// This observes ordinary dashboard rebuilds; it never calls rebuild/ensureFresh.
async function waitForSettledIndex(page, requiredKeys, minimumRevision = 0) {
  return page.evaluate(async ({ requiredKeys, minimumRevision }) => {
    const deadline = performance.now() + 30000;
    let stableSince = null, stableRevision = null, lastKey = '', lastState = null;
    const transitions = [];
    while (performance.now() < deadline) {
      const api = window.EveOS.DatapackIndex;
      const state = api.getBuildState();
      const usable = api.hasUsableSnapshot();
      const key = JSON.stringify([state.revision, state.dirty, state.building, state.lastReason, usable]);
      if (key !== lastKey) {
        transitions.push({ atMs: Math.round(30000 - (deadline - performance.now())), revision: state.revision, dirty: state.dirty, building: state.building, reason: state.lastReason, usable });
        if (transitions.length > 40) transitions.shift();
        lastKey = key;
      }
      lastState = state;
      const summary = usable && !state.dirty && !state.building ? api.getStructureSummary() : null;
      const ready = !!summary && state.revision >= minimumRevision && requiredKeys.every(k => Object.hasOwn(summary.cards || {}, k));
      if (!ready || stableRevision !== state.revision) {
        stableSince = ready ? performance.now() : null;
        stableRevision = ready ? state.revision : null;
      }
      if (stableSince !== null && performance.now() - stableSince >= 1500) return { state, transitions };
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    throw new Error('Datapack index did not converge to a quiet clean revision: ' + JSON.stringify({ lastState, transitions, requiredKeys, minimumRevision }));
  }, { requiredKeys, minimumRevision });
}

async function runSmoke(page) {
  await page.waitForSelector('#dashboard-grid .category-card', { timeout: 15000 });

  const seedSettlement = await waitForSettledIndex(page, ['main::Alpha', 'main::Beta']);
  const initialCards = await page.evaluate(() => {
    return Array.from(document.querySelectorAll('#dashboard-grid .category-card')).map((card) => {
      const titleNode = card.querySelector('.category-title-text, .category-title, h2, h3');
      return String(titleNode?.textContent || '').trim();
    }).filter(Boolean);
  });

  if (!initialCards.includes('Alpha') || !initialCards.includes('Beta') || initialCards.includes('Gamma')) {
    throw new Error('Initial seeded dashboard cards incorrect: ' + JSON.stringify(initialCards));
  }

  const dirtyState = await mutateAndDirty(page);
  if (!dirtyState?.dirty) {
    throw new Error('Datapack index should be dirty immediately after mutation: ' + JSON.stringify(dirtyState));
  }

  const mutationSettlement = await waitForSettledIndex(page, ['main::Alpha', 'main::Beta', 'main::Gamma'], dirtyState.revision);

  const finalState = await page.evaluate(async () => {
    const snapshotProbe = window.EveOS?.SearchAdvanced?.IndexRecordBuildersSources?.buildSnapshot
      ? await window.EveOS.SearchAdvanced.IndexRecordBuildersSources.buildSnapshot('dirty-rebuild-probe')
      : null;
    // Read the final revision after the asynchronous probe, not before it.
    const buildState = window.EveOS?.DatapackIndex?.getBuildState?.() || null;
    const summary = window.EveOS?.DatapackIndex?.getStructureSummary?.() || null;
    const liveLinkIds = (Array.isArray(window.eveState?.links) ? window.eveState.links : []).map((link) => String(link?.id || ''));
    const cards = Array.from(document.querySelectorAll('#dashboard-grid .category-card')).map((card) => {
      const titleNode = card.querySelector('.category-title-text, .category-title, h2, h3');
      return String(titleNode?.textContent || '').trim();
    }).filter(Boolean);
    return {
      buildState,
      cards,
      summaryKeys: Object.keys(summary?.cards || {}),
      liveLinkIds,
      probeCardTitles: (snapshotProbe?.records || []).filter((record) => record?.type === 'card').map((record) => String(record?.title || ''))
    };
  });

  if (!finalState.buildState || finalState.buildState.dirty || finalState.buildState.building
      || finalState.buildState.revision !== mutationSettlement.state.revision) {
    throw new Error('Datapack index should have rebuilt back to a usable snapshot: ' + JSON.stringify(finalState));
  }
  if (!finalState.liveLinkIds.includes('gamma-1')) {
    throw new Error('Live state lost the mutated link before rebuild: ' + JSON.stringify(finalState));
  }
  if (!finalState.probeCardTitles.includes('Gamma')) {
    throw new Error('Direct snapshot builder should see Gamma after mutation: ' + JSON.stringify(finalState));
  }
  if (!finalState.summaryKeys.some((key) => key === 'main::Gamma')) {
    throw new Error('Datapack summary should include Gamma after dirty rebuild: ' + JSON.stringify(finalState));
  }
  if (!finalState.cards.includes('Gamma')) {
    throw new Error('Dashboard should reflect rebuilt datapack summary after mutation: ' + JSON.stringify(finalState));
  }

  return { initialCards, seedSettlement, dirtyState, mutationSettlement, finalState };
}

async function main() {
  const offline = process.env.EVE_GP4K_OFFLINE === '1';
  if (offline && ['PW_CDP_ENDPOINT', 'PLAYWRIGHT_CDP_ENDPOINT', 'PW_BROWSER_WS_ENDPOINT', 'PLAYWRIGHT_BROWSER_WS_ENDPOINT'].some(key => process.env[key])) {
    throw new Error('Offline fixture requires a fresh browser, not an attached session');
  }
  const { browser } = await launchChromiumOrConnect({ headless: true, launchOptions: offline ? { args: ['--disable-background-networking'] } : {} });
  const page = await browser.newPage({ viewport: { width: 1600, height: 1000 }, ...(offline ? { serviceWorkers: 'block' } : {}) });
  const consoleErrors = [];
  const pageErrors = [];

  page.on('console', (message) => {
    if (message.type() === 'error') consoleErrors.push(message.text());
  });
  page.on('pageerror', (error) => {
    pageErrors.push(String(error && error.message ? error.message : error));
  });

  try {
    if (offline) {
      await page.route(/^https?:\/\//, route => route.abort());
      if (typeof page.routeWebSocket !== 'function') throw new Error('Offline fixture requires WebSocket routing');
      await page.routeWebSocket(/.*/, route => route.close());
    }
    await page.goto(FILE_URL, { waitUntil: 'domcontentloaded', timeout: 120000 });
    await waitForEveCoreHydrated(page);
    await waitForApp(page);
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
