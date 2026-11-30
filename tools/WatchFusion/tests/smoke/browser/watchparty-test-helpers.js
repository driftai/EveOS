import { test, expect } from '@playwright/test';
// Test the existing controls in both actual UI states; do not force hidden controls.
export async function assertCanonicalClipboard(page, runtime, expected, phase, idle) {
  await page.bringToFront();
  await expect(runtime.locator('#roomIdleOptions')).toBeVisible();
  if (idle) await expect(runtime.locator('.media-status-row')).toBeHidden();
  else await expect(runtime.locator('.media-status-row')).toBeVisible();
  if (!(await runtime.locator('#roomIdleOptions').evaluate(node => node.open))) {
    await runtime.locator('#roomIdleOptions > summary').click();
  }
  for (const id of ['copyBtn', 'copyLanBtn']) {
    const selector = '#' + id;
    await test.step(phase + ':' + id, async () => {
      const control = runtime.locator(selector);
      await expect(control).toBeVisible();
      const sentinel = 'FS21 clipboard sentinel:' + phase + ':' + id;
      await page.evaluate(value => navigator.clipboard.writeText(value), sentinel);
      await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toBe(sentinel);
      await control.click();
      await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toBe(expected);
    });
  }
}

// FS21: canonical shared rooms keep the room runtime inside a persistent owner.
// Require the real public route and actual frame, never bypass with a test URL.
export async function canonicalRoomRuntime(page) {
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
