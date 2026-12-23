'use strict';
// Ordinary Search Monitor entry points: opening the provider is not permission to load it.
async function openGeminiProvider(page) {
  await page.evaluate(() => window.SearchMonitorBoot.expand());
  await page.click('[data-gemini-monitor-view-btn="full"]');
  await page.waitForFunction(() => document.getElementById('gemini-ui-root')?.dataset.geminiMonitorView === 'full', null, { timeout: 10000 });
  const summary = page.locator('[data-ai-provider="gemini"] > summary');
  await summary.waitFor({ state: 'visible', timeout: 30000 });
  if (!await summary.evaluate(node => node.parentElement?.open)) await summary.click();
}
async function loadGeminiWorkspace(page) {
  await page.locator('[data-gemini-monitor-load]').click();
  await page.locator('[data-gemini-runtime-shell]').waitFor({ state: 'visible', timeout: 10000 });
}
async function openGeminiWorkspace(page) {
  await openGeminiProvider(page);
  await loadGeminiWorkspace(page);
}
module.exports = { openGeminiProvider, loadGeminiWorkspace, openGeminiWorkspace };
