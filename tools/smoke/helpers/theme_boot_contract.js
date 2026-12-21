const assert = require('node:assert/strict');

async function observeSavedThemeAtBoot(page) {
    const legacy = await page.evaluate(() => window.EveCoreStorage.getThemeBootConfig({ theme: 'custom' }).theme);
    assert.equal(legacy, 'custom', 'Legacy theme-only configs should still populate the boot mirror');
    await page.addInitScript(() => {
        const observer = new MutationObserver(() => {
            if (!document.getElementById('theme-boot-styles')) return;
            window.__smokeBootTheme = document.documentElement.dataset.nativeScheme;
            window.__smokeBootHadLiveRenderer = typeof window.applySettings === 'function';
            observer.disconnect();
        });
        observer.observe(document, { subtree: true, childList: true });
    });
}

async function assertSavedThemeAtBoot(page) {
    const themes = await page.evaluate(() => ({
        boot: window.__smokeBootTheme,
        live: document.documentElement.dataset.nativeScheme
    }));
    assert.deepEqual(themes, { boot: 'light', live: 'light' },
        'Saved light theme must agree at boot and after hydration');
}

async function reloadWithLegacyThemeConfig(page, waitForApp) {
    await observeSavedThemeAtBoot(page);
    await page.evaluate(() => {
        localStorage.setItem('eveV22Config', JSON.stringify({ ...config, themeMode: 'light', theme: 'custom' }));
        localStorage.removeItem('eveV22ThemeBoot');
    });
    await page.reload({ waitUntil: 'load', timeout: 240000 });
    await waitForApp(page);
    await assertSavedThemeAtBoot(page);

    const transition = await page.evaluate(() => {
        const atBoot = window.__smokeBootHadLiveRenderer;
        const bootStyleRetired = !document.getElementById('theme-boot-styles');
        window.saveSettingsTheme('dark');
        return { atBoot, bootStyleRetired, liveAfterChange: document.documentElement.dataset.nativeScheme };
    });
    assert.deepEqual(transition, { atBoot: false, bootStyleRetired: true, liveAfterChange: 'dark' },
        'First paint must precede the live renderer, and Settings must update the theme without reload');
}

module.exports = { observeSavedThemeAtBoot, assertSavedThemeAtBoot, reloadWithLegacyThemeConfig };
