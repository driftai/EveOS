import { test, expect } from '@playwright/test';
import { canonicalRoomRuntime } from './watchparty-test-helpers.js';
async function create(page,code){
  await page.goto('/?eveos=1');
  await page.click('#headerToggleBtn'); await page.click('#startPartyBtn');
  await page.fill('#nameInput','FS23Fixture'); await page.fill('#roomInput',code); await page.click('#createBtn');
  await expect(page.locator('#partyPanel')).toBeVisible();
  await expect(page.locator('#hostBadge')).toHaveText('YOU ARE HOST');
}
test('FS23 ordinary room reconnect preserves identity and retries failure',async({page})=>{
  await page.setViewportSize({width:1280,height:720});
  await create(page,'FS23RECONNECT1');
  const identity=await page.evaluate(()=>({room:roomId,member:session.memberId,publicId:session.publicId}));
  const same=()=>page.evaluate(i=>roomId===i.room&&session.memberId===i.member&&session.publicId===i.publicId,identity);
  const settings=page.locator('#roomReconnectSettings'),result=page.locator('#roomReconnectResult'),button=page.locator('#roomReconnectDeviceBtn');
  await expect(settings).toBeVisible(); await settings.locator('summary').click();
  await expect(page.locator('#roomReconnectRequirements')).toContainText('does not require Nexus');
  let calls=0,fail=true;
  await page.route('**/api/rooms/*/join',async route=>{calls++; if(fail)await route.fulfill({status:503,contentType:'application/json',body:'{"error":"fixture outage"}'}); else await route.continue();});
  await button.click(); await expect(result).toContainText('Reconnect not verified'); await expect(button).toBeEnabled();
  expect(await same()).toBe(true); expect(calls).toBe(1);
  fail=false; await button.click(); await expect(result).toHaveText('Device session reconnected.');
  expect(await same()).toBe(true); expect(calls).toBe(2); await expect(page.locator('#members .member')).toHaveCount(1);
  await expect(page.locator('#hostBadge')).toHaveText('YOU ARE HOST');
});
test('FS23 room tools and settings persist across media and solo transitions',async({page})=>{
  await page.setViewportSize({width:390,height:844}); await create(page,'FS23TOOLS1');
  const tools=page.locator('#roomIdleOptions'),settings=page.locator('#roomReconnectSettings');
  await expect(tools).toBeVisible(); await expect(settings).toBeVisible();
  await tools.locator('summary').click(); await expect(tools.locator('#leaveRoomBtn')).toBeVisible();
  await expect(tools.locator('#deleteRoomBtn')).toBeVisible(); await expect(page.locator('#copyBtn')).toHaveCount(1);
  await page.evaluate(async()=>{await command('source',{source:{kind:'live',type:'live',streamId:'00000000-0000-4000-8000-000000002301',viewerToken:'synthetic-test-token',title:'Synthetic live source',mode:'tab'}});});
  await expect(page.locator('#sourceModeLabel')).toHaveText('Live media'); await expect(tools).toBeVisible();
  await expect(tools.locator('#leaveRoomBtn')).toBeVisible(); await expect(settings).toBeVisible();
  await expect(page.locator('.media-status-row')).toBeVisible();
  await tools.locator('#leaveRoomBtn').click(); await expect(page.locator('#partyPanel')).toBeHidden(); await expect(tools).toBeHidden(); await expect(settings).toBeHidden();
});

test('FS23 room tools keep accessible copy feedback and host-only deletion',async({page,browser})=>{
  await page.addInitScript(()=>{
    // Record writes at the browser clipboard boundary without touching the desktop clipboard.
    window.fs23Copies=[];
    window.fs23CopyDenied=false;
    Object.defineProperty(navigator,'clipboard',{configurable:true,value:{
      writeText:async(value)=>{
        if(window.fs23CopyDenied)throw new Error('fixture clipboard denied');
        window.fs23Copies.push(value);
      }
    }});
    const exec=document.execCommand.bind(document);
    document.execCommand=(name,...args)=>name==='copy'?false:exec(name,...args);
  });
  await create(page,'906');
  await page.locator('#roomIdleOptions > summary').click();
  const copy=page.locator('#copyBtn');
  const expected=new URL('/watch/906',page.url());
  expected.hostname='127-0-0-1.sslip.io';
  await expect(copy).toHaveAccessibleName('Copy room link');
  await copy.click();
  await expect(copy).toHaveAccessibleName('Copied to clipboard');
  expect(await page.evaluate(()=>window.fs23Copies)).toEqual([expected.href]);
  await expect(copy).toHaveText('Copy room link');
  await expect(copy).toHaveAccessibleName('Copy room link',{timeout:1000});
  await page.evaluate(()=>{window.fs23CopyDenied=true;});
  await copy.click();
  await expect(copy).toHaveAccessibleName('Copy failed');
  await expect(copy).toHaveText('Copy room link');
  await expect(copy).toHaveAccessibleName('Copy room link',{timeout:1000});
  expect(await page.evaluate(()=>window.fs23Copies)).toEqual([expected.href]);
  // A viewer opens the same public room route, with a separate session.
  const viewerContext=await browser.newContext();
  try {
    await viewerContext.addInitScript(()=>localStorage.setItem('wp-name','FS23Viewer'));
    const viewer=await viewerContext.newPage();
    await viewer.goto('/watch/906');
    const room=await canonicalRoomRuntime(viewer);
    const checkRoles=async()=>{
      for(const runtime of [page,room]){
        const tools=runtime.locator('#roomIdleOptions');
        await expect(tools).toBeVisible();
        if(!(await tools.evaluate(element=>element.open)))await tools.locator('summary').click();
      }
      await expect(page.locator('#deleteRoomBtn')).toBeVisible();
      await expect(room.locator('#deleteRoomBtn')).toBeHidden();
      await expect(room.locator('#leaveRoomBtn')).toBeVisible();
    };
    await expect(room.locator('#members')).toContainText('FS23Viewer');
    await checkRoles();
    await page.evaluate(async()=>{await command('source',{source:{kind:'live',type:'live',streamId:'00000000-0000-4000-8000-000000002306',viewerToken:'synthetic-test-token',title:'Synthetic live source',mode:'tab'}});});
    await expect(page.locator('#sourceModeLabel')).toHaveText('Live media');
    await expect(room.locator('#sourceModeLabel')).toHaveText('Live media');
    await checkRoles();
  } finally {
    await viewerContext.close();
  }
});
