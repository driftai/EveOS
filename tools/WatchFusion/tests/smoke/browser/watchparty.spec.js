import { test, expect } from '@playwright/test';
import { assertCanonicalClipboard, canonicalRoomRuntime } from './watchparty-test-helpers.js';
import { YOUTUBE_FIXTURES } from '../fixtures/youtube.js';

test.describe('WatchFusion Multi-Client Suite', () => {

  test('Lobby renders with expected initial controls', async ({ page }) => {
    await page.goto('/');

    await expect(page.locator('#app')).toBeVisible();
    await expect(page.locator('#partyPanel')).toBeHidden();
    await expect(page.locator('#headerActions')).toBeHidden();
    await page.click('#headerToggleBtn');
    await expect(page.locator('#startPartyBtn')).toBeVisible();
    await page.click('#startPartyBtn');

    await expect(page.locator('#lobby')).toBeVisible();
    await expect(page.locator('#nameInput')).toBeVisible();
    await expect(page.locator('#createBtn')).toBeVisible();
    await expect(page.locator('#roomInput')).toBeVisible();
    await expect(page.locator('#joinBtn')).toBeVisible();
    await page.click('#closeLobbyBtn');
    await expect(page.locator('#lobby')).toBeHidden();
  });

  test('Create room establishes host room session', async ({ page }) => {
    await page.goto('/');

    await page.click('#headerToggleBtn');
    await page.click('#startPartyBtn');
    await page.fill('#nameInput', 'HostSmoke');
    await page.fill('#roomInput', '901');
    await page.click('#createBtn');

    // App should become visible and URL updated to /watch/...
    await expect(page.locator('#app')).toBeVisible({ timeout: 5000 });
    await expect(page.locator('#lobby')).toBeHidden();
    await expect(page.locator('#partyPanel')).toBeVisible();
    await expect(page).toHaveURL(/\/watch\//);

    // Host badge and room pill
    await expect(page.locator('#hostBadge')).toHaveText('YOU ARE HOST');
    await expect(page.locator('#roomPill')).toContainText('901');
    await expect(page.locator('#members')).toContainText('HostSmoke');
    await expect(page.locator('#members')).toContainText('★');
    const roomTools = page.locator('#roomIdleOptions');
    await expect(roomTools).toBeVisible();
    await roomTools.locator('summary').click();
    const leaveAction = roomTools.locator('[data-room-idle-action="leaveRoomBtn"]');
    await expect(leaveAction).toBeVisible();
    await leaveAction.click();
    await expect(page.locator('#partyPanel')).toBeHidden();
  });

  test('Embedded room creation preserves EveOS mode and reveals the party UI', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 720 });
    await page.goto('/?eveos=1');
    await page.click('#headerToggleBtn');
    await page.click('#startPartyBtn');
    await page.fill('#nameInput', 'EmbeddedHost');
    await page.fill('#roomInput', '905');
    await page.click('#createBtn');

    await expect(page).toHaveURL(/\/watch\/905\?eveos=1$/);
    await expect(page.locator('html')).toHaveClass(/watchfusion-room-active/);
    await expect(page.locator('#partyPanel')).toBeVisible();
    await expect(page.locator('html')).toHaveClass(/watchfusion-party-side/);
    await expect(page.locator('#roomSplitter')).toHaveAttribute('aria-orientation', 'vertical');
    const columns = await page.locator('.grid').evaluate(element => getComputedStyle(element).gridTemplateColumns);
    expect(columns.trim().split(/\s+/)).toHaveLength(3);

    await page.fill('#chatInput', Array.from({ length: 400 }, (_, index) => `scroll-line-${index}`).join('\n'));
    await page.press('#chatInput', 'Enter');
    await expect(page.locator('.msg')).toHaveCount(1);
    const scrollState = await page.locator('#chat').evaluate(chat => {
      const scrollable = chat.scrollHeight > chat.clientHeight;
      chat.scrollTop = 0;
      window.render();
      return { scrollable, scrollTop: chat.scrollTop };
    });
    expect(scrollState.scrollable).toBe(true);
    expect(scrollState.scrollTop).toBe(0);
  });

  test('Detached desktop media and chat share one dynamic row height', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 720 });
    await page.goto('/?eveosDetached=1');
    await page.click('#headerToggleBtn');
    await page.click('#startPartyBtn');
    await page.fill('#nameInput', 'DetachedHost');
    await page.fill('#roomInput', '907');
    await page.click('#createBtn');
    await page.fill('#chatInput', Array.from({ length: 400 }, (_, index) => `detached-line-${index}`).join('\n'));
    await page.press('#chatInput', 'Enter');
    await expect(page.locator('.msg')).toHaveCount(1);

    const geometry = await page.locator('#partyPanel').evaluate(panel => {
      const chat = panel.querySelector('#chat');
      const form = panel.querySelector('#chatForm');
      const panelRect = panel.getBoundingClientRect();
      const mainRect = document.querySelector('.maincol').getBoundingClientRect();
      const formRect = form.getBoundingClientRect();
      return {
        panelHeight: panelRect.height,
        mainHeight: mainRect.height,
        formInsidePanel: formRect.bottom <= panelRect.bottom,
        chatOverflow: getComputedStyle(chat).overflowY,
        chatScrollable: chat.scrollHeight > chat.clientHeight
      };
    });
    expect(Math.abs(geometry.panelHeight - geometry.mainHeight)).toBeLessThanOrEqual(1);
    expect(geometry.formInsidePanel).toBe(true);
    expect(geometry.chatOverflow).toBe('auto');
    expect(geometry.chatScrollable).toBe(true);
  });

  test('LAN share link uses the physical address and visible join code', async ({ browser }) => {
    const hostContext = await browser.newContext({ permissions: ['clipboard-read', 'clipboard-write'] });
    const hostPage = await hostContext.newPage();
    await hostPage.route('**/api/network-info', route => route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        ok: true,
        localMode: false,
        localOnly: false,
        requestIsVirtual: false,
        preferredLanAddress: 'http://192.168.50.7:9087',
        lanAddresses: ['http://192.168.50.7:9087'],
        preferredLanHost: 'http://192-168-50-7.sslip.io:9087'
      })
    }));
    await hostPage.goto('/?eveos=1');
    await hostPage.click('#headerToggleBtn');
    await hostPage.click('#startPartyBtn');
    await hostPage.fill('#nameInput', 'LanHost');
    await hostPage.fill('#roomInput', '906');
    await hostPage.click('#createBtn');
    await expect(hostPage).toHaveURL(/\/watch\//, { timeout: 5000 });

    const shareLink = await hostPage.evaluate(() => shareRoomLink());
    expect(shareLink).toBe('http://192-168-50-7.sslip.io:9087/watch/906');
    // Exercise the actual buttons, not merely their URL helper.
    await assertCanonicalClipboard(hostPage, hostPage, shareLink, 'host-idle', true);

    const viewerContext = await browser.newContext({ permissions: ['clipboard-read', 'clipboard-write'] });
    await viewerContext.route('**/api/network-info', route => route.fulfill({
      status: 200, contentType: 'application/json', body: JSON.stringify({ok:true, localMode:false, localOnly:false, requestIsVirtual:false, preferredLanAddress:'http://192.168.50.7:9087', lanAddresses:['http://192.168.50.7:9087'], preferredLanHost:'http://192-168-50-7.sslip.io:9087'})
    }));
    await viewerContext.addInitScript(() => localStorage.setItem('wp-name', 'LanViewer'));
    const viewerPage = await viewerContext.newPage();
    await viewerPage.goto('/watch/906');
    const viewerPageRoom = await canonicalRoomRuntime(viewerPage);
    await expect(viewerPageRoom.locator('#partyPanel')).toBeVisible();
    await expect(viewerPageRoom.locator('#members')).toContainText('LanHost');
    await expect(viewerPageRoom.locator('#members')).toContainText('LanViewer');
    await assertCanonicalClipboard(viewerPage, viewerPageRoom, shareLink, 'viewer-idle', true);
    // Same synthetic live source used by the existing media-unload test. No external media or live room.
    await hostPage.evaluate(async () => {
      await command('source', { source: { kind: 'live', type: 'live', streamId: '00000000-0000-4000-8000-000000000906', viewerToken: 'synthetic-test-token', title: 'Synthetic live source', mode: 'tab' } });
    });
    await expect(hostPage.locator('#sourceModeLabel')).toHaveText('Live media');
    await expect(viewerPageRoom.locator('#sourceModeLabel')).toHaveText('Live media');
    await assertCanonicalClipboard(hostPage, hostPage, shareLink, 'host-media', false);
    await assertCanonicalClipboard(viewerPage, viewerPageRoom, shareLink, 'viewer-media', false);
    await hostContext.close();
    await viewerContext.close();
  });

  test('Two-browser host and viewer synchronization, chat, and source load', async ({ browser }) => {
    // 1. Host creates room
    const hostContext = await browser.newContext({ permissions: ['clipboard-read', 'clipboard-write'] });
    const hostPage = await hostContext.newPage();
    await hostPage.goto('/');
    await hostPage.click('#headerToggleBtn');
    await hostPage.click('#startPartyBtn');
    await hostPage.fill('#nameInput', 'HostAlice');
    await hostPage.fill('#roomInput', '902');
    await hostPage.click('#createBtn');
    await expect(hostPage).toHaveURL(/\/watch\//, { timeout: 5000 });
    await expect(hostPage.locator('#roomPill')).not.toHaveText('Solo');

    const hostUrl = hostPage.url();

    // 2. Viewer joins via direct room link with custom name
    const viewerContext = await browser.newContext({ permissions: ['clipboard-read', 'clipboard-write'] });
    await viewerContext.addInitScript(() => {
      localStorage.setItem('wp-name', 'ViewerBob');
    });
    const viewerPage = await viewerContext.newPage();
    await viewerPage.goto(hostUrl);
    const viewerPageRoom = await canonicalRoomRuntime(viewerPage);

    await expect(viewerPageRoom.locator('#app')).toBeVisible();
    await expect(viewerPageRoom.locator('#partyPanel')).toBeVisible();
    await expect(viewerPageRoom.locator('#hostBadge')).toHaveText('');

    // Verify both members show in both browsers
    await expect(hostPage.locator('#members')).toContainText('ViewerBob');
    await expect(viewerPageRoom.locator('#members')).toContainText('HostAlice');

    // 3. Chat: Host sends message, viewer receives in real time
    await hostPage.fill('#chatInput', 'Welcome to the party!');
    await hostPage.press('#chatInput', 'Enter');

    await expect(viewerPageRoom.locator('#chat')).toContainText('Welcome to the party!');
    await expect(viewerPageRoom.locator('#chat')).toContainText('HostAlice');
    await expect(viewerPageRoom.locator('[data-copy-message]')).toHaveCount(1);
    await viewerPageRoom.locator('[data-copy-message]').first().click();
    await expect(viewerPageRoom.locator('[data-copy-message]').first()).toHaveText('Copied ✓');

    // Viewer replies
    await viewerPageRoom.fill('#chatInput', 'Thanks Alice!');
    await viewerPageRoom.press('#chatInput', 'Enter');

    await expect(hostPage.locator('#chat')).toContainText('Thanks Alice!');
    await expect(hostPage.locator('#chat')).toContainText('ViewerBob');

    const pixelPng = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=', 'base64');
    await viewerPageRoom.locator('#chatImageInput').setInputFiles({ name: 'relay.png', mimeType: 'image/png', buffer: pixelPng });
    await expect(hostPage.locator('.message-image')).toHaveCount(1);
    await expect(hostPage.locator('.message-file-name')).toHaveText('relay.png');
    await expect(hostPage.locator('[data-copy-image]')).toHaveCount(1);
    await expect(hostPage.locator('[data-copy-image]')).toHaveText('Copy');

    let nativeClipboardRequests = 0;
    await hostPage.route('**/attachments/*/copy-local', route => {
      nativeClipboardRequests += 1;
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, copied: 'image' }) });
    });
    await hostPage.evaluate(() => {
      try { Object.defineProperty(window, 'ClipboardItem', { configurable: true, value: undefined }); } catch {}
      document.execCommand = () => false;
    });
    await hostPage.locator('[data-copy-image]').click();
    await expect(hostPage.locator('[data-copy-image]')).toHaveText('Copied ✓');
    await expect(hostPage.locator('#syncStatus')).toHaveText('Image copied');
    expect(nativeClipboardRequests).toBe(1);

    await viewerPageRoom.evaluate(() => {
      const bytes = Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='), char => char.charCodeAt(0));
      const transfer = new DataTransfer();
      transfer.items.add(new File([bytes], 'clipboard.png', { type: 'image/png' }));
      document.getElementById('chatInput').dispatchEvent(new ClipboardEvent('paste', { bubbles: true, cancelable: true, clipboardData: transfer }));
    });
    await expect(hostPage.locator('.message-image')).toHaveCount(2);
    await expect(hostPage.locator('.message-file-name').last()).toHaveText('clipboard.png');

    const mobileContext = await browser.newContext({ isMobile: true, hasTouch: true, viewport: { width: 390, height: 844 } });
    await mobileContext.addInitScript(() => {
      localStorage.setItem('wp-name', 'MobileCopyViewer');
      try { Object.defineProperty(window, 'ClipboardItem', { configurable: true, value: undefined }); } catch {}
      try { Object.defineProperty(navigator, 'clipboard', { configurable: true, value: undefined }); } catch {}
    });
    const mobilePage = await mobileContext.newPage();
    await mobilePage.goto(hostUrl);
    const mobilePageRoom = await canonicalRoomRuntime(mobilePage);
    await expect(mobilePageRoom.locator('.message-image')).toHaveCount(2);
    await mobilePageRoom.locator('[data-copy-image]').first().click();
    await expect(mobilePageRoom.locator('.image-copy-assist')).toBeVisible();
    await expect(mobilePageRoom.locator('.image-copy-assist')).toContainText('Press and hold the image');
    await expect(mobilePageRoom.locator('[data-copy-image]').first()).toHaveText('Hold image');
    await mobileContext.close();

    // 4. Source loading & ready state transition via Find Media
    const sampleVideoUrl = YOUTUBE_FIXTURES.valid[0].input;
    await hostPage.click('#resolveTabBtn');
    await hostPage.fill('#sourceInput', sampleVideoUrl);
    await hostPage.click('#loadBtn');

    // Verify UI transitions to "Video ready" (not the stale "Loading new video…")
    await expect(hostPage.locator('#syncStatus')).toHaveText('Video ready', { timeout: 5000 });

    // Any member can leave without deleting the room. The remaining host keeps the room alive.
    if (!(await viewerPageRoom.locator('#roomIdleOptions').evaluate(node => node.open))) {
      await viewerPageRoom.locator('#roomIdleOptions > summary').click();
    }
    await expect(viewerPageRoom.locator('#leaveRoomBtn')).toBeVisible();
    await viewerPageRoom.locator('#leaveRoomBtn').click();
    await expect(viewerPageRoom.locator('#roomPill')).toHaveText('Solo');
    await expect(hostPage.locator('#members')).not.toContainText('ViewerBob');
    await expect(hostPage.locator('#hostBadge')).toHaveText('YOU ARE HOST');

    const roomToken = new URL(hostUrl).pathname.split('/').filter(Boolean).at(-1);
    await viewerPageRoom.click('#headerToggleBtn');
    await viewerPageRoom.click('#openRoomBtn');
    await viewerPageRoom.fill('#roomInput', roomToken);
    await viewerPageRoom.click('#joinBtn');
    await expect(viewerPageRoom.locator('#partyDetails')).toBeVisible();
    await expect(viewerPageRoom.locator('#chat')).toContainText('Welcome to the party!');
    await expect(viewerPageRoom.locator('#chatForm')).toBeVisible();

    await hostContext.close();
    await viewerContext.close();
  });

  test('Returning to a room immediately refreshes state missed in the background', async ({ browser }) => {
    const hostContext = await browser.newContext();
    const viewerContext = await browser.newContext();
    await viewerContext.addInitScript(() => localStorage.setItem('wp-name', 'ResumeViewer'));
    const hostPage = await hostContext.newPage();
    const viewerPage = await viewerContext.newPage();

    await hostPage.goto('/');
    await hostPage.click('#headerToggleBtn');
    await hostPage.click('#startPartyBtn');
    await hostPage.fill('#nameInput', 'ResumeHost');
    await hostPage.fill('#roomInput', '908');
    await hostPage.click('#createBtn');
    await expect(hostPage).toHaveURL(/\/watch\//, { timeout: 5000 });
    await viewerPage.goto(hostPage.url());
    const viewerPageRoom = await canonicalRoomRuntime(viewerPage);
    await expect(viewerPageRoom.locator('#members')).toContainText('ResumeHost');

    await viewerPageRoom.evaluate(() => window.watchPartyRealtime.stop());
    await hostPage.fill('#chatInput', 'Missed while backgrounded');
    await hostPage.press('#chatInput', 'Enter');
    await viewerPageRoom.evaluate(() => window.dispatchEvent(new Event('pageshow')));

    await expect(viewerPageRoom.locator('#chat')).toContainText('Missed while backgrounded');
    await expect(viewerPageRoom.locator('#partyDetails')).toBeVisible();
    await hostContext.close();
    await viewerContext.close();
  });
  test('Regression: Client does not issue periodic 5-second forced seeks', async ({ browser }) => {
    const context = await browser.newContext();
    const page = await context.newPage();

    let seekCommandCount = 0;

    // Monitor API commands
    await page.route('**/api/rooms/*/command', async (route) => {
      const postData = route.request().postDataJSON();
      if (postData?.type === 'seek') {
        seekCommandCount++;
      }
      await route.continue();
    });

    await page.goto('/');
    await page.click('#headerToggleBtn');
    await page.click('#startPartyBtn');
    await page.fill('#nameInput', 'SeekTester');
    await page.fill('#roomInput', '903');
    await page.click('#createBtn');
    await expect(page).toHaveURL(/\/watch\//, { timeout: 5000 });

    // Load video via Find Media
    await page.click('#resolveTabBtn');
    await page.fill('#sourceInput', YOUTUBE_FIXTURES.valid[0].input);
    await page.click('#loadBtn');
    await expect(page.locator('#syncStatus')).toHaveText('Video ready');

    // Wait 11 seconds (which previously fired at least 2 forced seek commands)
    await page.waitForTimeout(11000);

    // Verify no automatic continuous seek commands were fired
    expect(seekCommandCount).toBe(0);

    await context.close();
  });

  test('Late joiner receives active room and video state', async ({ browser }) => {
    // 1. Host creates room and sets video
    const hostContext = await browser.newContext();
    const hostPage = await hostContext.newPage();
    await hostPage.goto('/');
    await hostPage.click('#headerToggleBtn');
    await hostPage.click('#startPartyBtn');
    await hostPage.fill('#nameInput', 'LateHost');
    await hostPage.fill('#roomInput', '904');
    await hostPage.click('#createBtn');
    await expect(hostPage).toHaveURL(/\/watch\//, { timeout: 5000 });

    await hostPage.click('#resolveTabBtn');
    await hostPage.fill('#sourceInput', YOUTUBE_FIXTURES.valid[0].input);
    await hostPage.click('#loadBtn');
    await expect(hostPage.locator('#syncStatus')).toHaveText('Video ready');

    const roomUrl = hostPage.url();

    // 2. Late joiner connects after video was already loaded
    const lateContext = await browser.newContext();
    await lateContext.addInitScript(() => {
      localStorage.setItem('wp-name', 'LateJoiner');
    });
    const latePage = await lateContext.newPage();
    await latePage.goto(roomUrl);
    const latePageRoom = await canonicalRoomRuntime(latePage);

    await expect(latePageRoom.locator('#app')).toBeVisible();
    await expect(latePageRoom.locator('#partyPanel')).toBeVisible();
    await expect(latePageRoom.locator('#members')).toContainText('LateJoiner');
    await expect(latePageRoom.locator('#members')).toContainText('LateHost');

    // Late joiner should see the room is connected
    await expect(latePageRoom.locator('#syncStatus')).toContainText(/Connected|Joining/);

    await hostContext.close();
    await lateContext.close();
  });

  test('Page reload recovers active room session without destroying room', async ({ page }) => {
    await page.goto('/');
    await page.click('#headerToggleBtn');
    await page.click('#startPartyBtn');
    await page.fill('#nameInput', 'ReloadHost');
    await page.fill('#roomInput', '910');
    await page.click('#createBtn');
    await expect(page).toHaveURL(/\/watch\//, { timeout: 5000 });

    const initialPillText = await page.locator('#roomPill').textContent();

    await page.reload();
    const pageRoom = await canonicalRoomRuntime(page);

    // After reload, app should resume connected state with the same room
    await expect(pageRoom.locator('#app')).toBeVisible({ timeout: 5000 });
    await expect(pageRoom.locator('#partyPanel')).toBeVisible();
    await expect(pageRoom.locator('#roomPill')).toHaveText(initialPillText);
    await expect(pageRoom.locator('#hostBadge')).toHaveText('YOU ARE HOST');
    await expect(pageRoom.locator('#members .member')).toHaveCount(1);
  });



});
