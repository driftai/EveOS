const path = require('path');
const { openGeminiWorkspace } = require('./helpers/gemini-workspace.cjs');
const { launchChromiumOrConnect, waitForEveCoreHydrated } = require('./playwright-browser');

const REPO_ROOT = path.resolve(__dirname, '..', '..');
const FILE_URL = 'file:///' + path.join(REPO_ROOT, 'EveOS.html').replace(/\\/g, '/');

async function main() {
  const { browser } = await launchChromiumOrConnect({ headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 1912, height: 913 } });
    await page.addInitScript(() => {
      localStorage.setItem('eve.geminiMonitorView', 'full');
      localStorage.setItem('geminiConnectionEnabled', 'false');
    });
    await page.route(/http:\/\/127\.0\.0\.1:(?:3000|8765)\/api\/gemini-server\/status/, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ running: true, state: 'running' })
      });
    });
    await page.route('http://127.0.0.1:9084/status', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ status: 'running', port: 9084 })
      });
    });
    await page.goto(FILE_URL, { waitUntil: 'load', timeout: 240000 });
    await waitForEveCoreHydrated(page);
    await page.waitForFunction(() => (
      !!window.SearchMonitorBoot
      && !!document.querySelector('[data-gemini-monitor-view-btn="full"]')
      && !!document.querySelector('[data-ai-provider="gemini"] > summary')
    ), undefined, { timeout: 120000 });
    await openGeminiWorkspace(page);
    await page.waitForFunction(() => (
      document.querySelector('[data-ai-provider="gemini"]')?.open === true
      && !!window.__GEMINI_WORKSPACE_READY
      && !!document.getElementById('geminiLiveLinkDataStreamToggle')
    ), undefined, { timeout: 180000 });
    const metrics = await page.evaluate(() => {
      const indicator = document.getElementById('loadingIndicator');
      indicator?.classList.add('wide-mode', 'gemini-monitor-workspace-active');
      const root = document.getElementById('gemini-ui-root');
      if (root) {
        root.scrollTop = root.scrollHeight;
      }
      const target = document.getElementById('geminiLiveLinkSettingsButton');
      const agentic = document.querySelector('.agentic-functions');
      const read = (element) => {
        if (!element) return null;
        const rect = element.getBoundingClientRect();
        const style = getComputedStyle(element);
        return {
          top: Math.round(rect.top),
          bottom: Math.round(rect.bottom),
          height: Math.round(rect.height),
          scrollHeight: Math.round(element.scrollHeight),
          clientHeight: Math.round(element.clientHeight),
          overflowY: style.overflowY
        };
      };
      return {
        root: read(root),
        target: read(target),
        agentic: read(agentic),
        cardHeights: Array.from(document.querySelectorAll('.gemini-agentic-card'))
          .slice(0, 6)
          .map((card) => Math.round(card.getBoundingClientRect().height)),
        cardRects: Array.from(document.querySelectorAll('.gemini-agentic-grid > div'))
          .slice(0, 8)
          .map((card) => {
            const rect = card.getBoundingClientRect();
            return {
              left: Math.round(rect.left),
              top: Math.round(rect.top),
              bottom: Math.round(rect.bottom),
              height: Math.round(rect.height)
            };
          })
      };
    });
    if (!metrics.root || !metrics.target || !metrics.agentic) {
      throw new Error(`Missing scroll target metrics: ${JSON.stringify(metrics)}`);
    }
    if (metrics.agentic.overflowY === 'hidden' && metrics.agentic.scrollHeight > metrics.agentic.clientHeight) {
      throw new Error(`Agentic functions are clipping content: ${JSON.stringify(metrics)}`);
    }
    if (!metrics.cardHeights.length || Math.max(...metrics.cardHeights) > 180) {
      throw new Error(`Standard agentic cards are stretched too tall: ${JSON.stringify(metrics)}`);
    }
    const grouped = new Map();
    for (const rect of metrics.cardRects) {
      const key = String(rect.left);
      if (!grouped.has(key)) grouped.set(key, []);
      grouped.get(key).push(rect);
    }
    for (const rects of grouped.values()) {
      rects.sort((a, b) => a.top - b.top);
      for (let i = 1; i < rects.length; i += 1) {
        const gap = rects[i].top - rects[i - 1].bottom;
        if (gap > 18) {
          throw new Error(`Agentic masonry column has an excessive vertical gap: ${JSON.stringify(metrics)}`);
        }
      }
    }
    if (!metrics.target.height || metrics.target.bottom > metrics.root.bottom + 8) {
      throw new Error(`EveOS Relay settings opener is not reachable after scroll: ${JSON.stringify(metrics)}`);
    }
    await page.locator('#geminiLiveLinkSettingsButton').click();
    const relay = page.locator('#geminiLiveLinkSettingsDialog');
    await relay.waitFor({ state: 'visible' });
    const stream = relay.locator('label[for="geminiLiveLinkDataStreamToggle"]');
    await stream.scrollIntoViewIfNeeded();
    const reachable = await stream.evaluate(node => {
      const rect = node.getBoundingClientRect();
      const dialog = node.closest('dialog').getBoundingClientRect();
      return rect.height > 0 && rect.width > 0 && rect.top >= dialog.top && rect.bottom <= dialog.bottom + 1
        && rect.top >= 0 && rect.bottom <= innerHeight;
    });
    if (!reachable) throw new Error('Lower EveOS Relay Data Stream control is not reachable in its settings dialog.');
    console.log(`GEMINI_WORKSPACE_SCROLL_REACH_BROWSER_SMOKE_OK ${JSON.stringify(metrics)}`);
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  console.error(error && error.stack ? error.stack : String(error));
  process.exitCode = 1;
});
