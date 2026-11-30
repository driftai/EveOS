import { test, expect } from '@playwright/test';
// FS21: canonical shared rooms keep the room runtime inside a persistent owner.
// Require the real public route and actual frame, never bypass with a test URL.
async function canonicalRoomRuntime(page) {
  await expect(page).toHaveURL(/\/watch\/[A-Za-z0-9_-]+/);
  await expect(page.locator('#roomFrame')).toBeVisible();
  const handle = await page.locator('#roomFrame').elementHandle();
  const frame = await handle.contentFrame();
  if (!frame) throw new Error('Canonical room runtime missing');
  await expect(frame.locator('#app')).toBeVisible();
  const route = new URL(frame.url());
  expect(route.origin).toBe(new URL(page.url()).origin);
  expect(route.pathname).toMatch(/^\/watch\//);
  expect(route.searchParams.get('wf-runtime')).toBe('1');
  expect(new URL(page.url()).searchParams.has('wf-runtime')).toBe(false);
  return frame;
}


test.describe('WatchFusion room media unload', () => {

  test('Host unloads media for every room tab without deleting the room', async ({ browser }) => {
    const hostContext = await browser.newContext();
    const viewerContext = await browser.newContext();
    await viewerContext.addInitScript(() => localStorage.setItem('wp-name', 'UnloadViewer'));
    const hostPage = await hostContext.newPage();
    const viewerPage = await viewerContext.newPage();

    await hostPage.goto('/');
    await hostPage.click('#headerToggleBtn');
    await hostPage.click('#startPartyBtn');
    await hostPage.fill('#nameInput', 'UnloadHost');
    await hostPage.fill('#roomInput', '909');
    await hostPage.click('#createBtn');
    await expect(hostPage).toHaveURL(/\/watch\//, { timeout: 5000 });
    await viewerPage.goto(hostPage.url());
    const viewerPageRoom = await canonicalRoomRuntime(viewerPage);
    await expect(viewerPageRoom.locator('#members')).toContainText('UnloadHost');

    await hostPage.evaluate(async () => {
      await command('source', {
        source: {
          kind: 'live',
          type: 'live',
          streamId: '00000000-0000-4000-8000-000000000909',
          viewerToken: 'synthetic-test-token',
          title: 'Synthetic live source',
          mode: 'tab'
        }
      });
    });
    await expect(hostPage.locator('#sourceModeLabel')).toHaveText('Live media');
    await expect(viewerPageRoom.locator('#sourceModeLabel')).toHaveText('Live media');
    await expect(hostPage.locator('#unloadMediaBtn')).toBeVisible();
    await expect(viewerPageRoom.locator('#unloadMediaBtn')).toBeHidden();

    await hostPage.click('#unloadMediaBtn');

    await expect(hostPage.locator('#sourceModeLabel')).toHaveText('Ready');
    await expect(viewerPageRoom.locator('#sourceModeLabel')).toHaveText('Ready');
    await expect(hostPage.locator('#mediaStage')).toHaveClass(/media-stage-empty/);
    await expect(viewerPageRoom.locator('#mediaStage')).toHaveClass(/media-stage-empty/);
    await expect(hostPage.locator('#partyPanel')).toBeVisible();
    await expect(viewerPageRoom.locator('#partyPanel')).toBeVisible();
    await expect(hostPage.locator('#members')).toContainText('UnloadViewer');

    await hostContext.close();
    await viewerContext.close();
  });

});
