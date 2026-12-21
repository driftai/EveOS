const assert = require('node:assert/strict');

async function observeSavedThemeAtBoot(page) {
    const legacy = await page.evaluate(() => window.EveCoreStorage.getThemeBootConfig({ theme: 'custom' }).theme);
    assert.equal(legacy, 'custom', 'Legacy theme-only configs should still populate the boot mirror');
    await page.addInitScript(() => {
        const observer = new MutationObserver(() => {
            if (!document.getElementById('theme-boot-styles')) return;
            window.__smokeBootTheme = document.documentElement.dataset.nativeScheme;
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

module.exports = { observeSavedThemeAtBoot, assertSavedThemeAtBoot };
