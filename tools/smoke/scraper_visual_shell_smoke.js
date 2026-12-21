const path = require('path');
const { launchChromiumOrConnect, waitForEveCoreHydrated } = require('./playwright-browser');

const REPO_ROOT = path.resolve(__dirname, '..', '..');
const FILE_URL = 'file:///' + path.join(REPO_ROOT, 'EveOS.html').replace(/\\/g, '/');

function isBenignConsoleError(entry) {
    return /Tracking Prevention blocked access to storage/i.test(entry)
        || /Failed to load resource/i.test(entry)
        || /Access to fetch at/i.test(entry)
        || /QuotaExceededError/i.test(entry)
        || /Critical module CacheManager is missing/i.test(entry)
        || /ERR_FAILED 200 \(OK\)/i.test(entry)
        || /ERR_CONNECTION_RESET/i.test(entry)
        || /ERR_FAILED 403 \(Forbidden\)/i.test(entry);
}

async function waitForApp(page) {
    await page.waitForFunction(() => (
        typeof window.openCategorySettings === 'function'
        && typeof window.switchCategoryTab === 'function'
        && !!document.getElementById('categorySettingsModal')
    ), undefined, { timeout: 180000 });
}

async function waitForScraperShell(page, timeoutMs) {
    const started = Date.now();
    while (Date.now() - started < timeoutMs) {
        const state = await page.evaluate(() => ({
            hero: !!document.querySelector('.scraper-sidebar-hero'),
            wikiPanel: !!document.querySelector('#wikipediaManagement.scraper-management-panel'),
            apiProviderTabs: document.querySelectorAll('#apiSourceToggleCluster .source-toggle-btn').length
        }));

        if (state.hero && state.wikiPanel && state.apiProviderTabs > 0) {
            return state;
        }

        await page.waitForTimeout(250);
    }

    throw new Error('Timed out waiting for scraper shell to render');
}

async function assertGoogleEmptyStateColors(page) {
    for (const [colorScheme, background, heading] of [
        ['light', 'rgb(248, 249, 250)', 'rgb(32, 33, 36)'],
        ['dark', 'rgb(45, 45, 45)', 'rgb(232, 234, 237)']
    ]) {
        await page.emulateMedia({ colorScheme });
        await page.evaluate(async ({ colorScheme, background, heading }) => {
            const frame = document.createElement('iframe');
            document.body.append(frame);
            try {
                const link = frame.contentDocument.createElement('link');
                link.rel = 'stylesheet';
                link.href = Array.from(document.styleSheets)
                    .find(sheet => sheet.href?.includes('/google-search-scraper.css?'))?.href;
                const loaded = new Promise((resolve, reject) => {
                    link.onload = resolve;
                    link.onerror = () => reject(new Error('Could not load Google search stylesheet'));
                });
                frame.contentDocument.head.append(link);
                await loaded;
                for (const hostDocument of [document, frame.contentDocument]) {
                    const host = hostDocument.createElement('div');
                    hostDocument.body.append(host);
                    try {
                        window.GSURendering.renderGoogleStyleResults([], 'smoke probe', host);
                        const card = host.querySelector('.google-no-results');
                        const css = node => hostDocument.defaultView.getComputedStyle(node);
                        const actual = [css(card).backgroundColor, css(card.querySelector('h3')).color];
                        if (actual[0] !== background || actual[1] !== heading) {
                            const scope = hostDocument === document ? 'app' : 'stylesheet import';
                            throw new Error(`Google empty state ${scope} ${colorScheme}: ${actual.join(' / ')}`);
                        }
                    } finally {
                        host.remove();
                    }
                }
            } finally {
                frame.remove();
            }
        }, { colorScheme, background, heading });
    }
    await page.emulateMedia({ colorScheme: null });
}

async function main() {
    const { browser } = await launchChromiumOrConnect({ headless: true });
    const page = await browser.newPage({ viewport: { width: 1680, height: 1280 } });
    const pageErrors = [];
    const consoleErrors = [];

    page.on('pageerror', (error) => {
        pageErrors.push(error && error.stack ? error.stack : String(error));
    });
    page.on('console', (msg) => {
        if (msg.type() === 'error') consoleErrors.push(msg.text());
    });

    try {
        await page.goto(FILE_URL, { waitUntil: 'load', timeout: 240000 });
        await waitForEveCoreHydrated(page);
        await waitForApp(page);
        await page.waitForTimeout(2000);

        await page.evaluate(() => {
            window.currentCategoryCtx = 'Alpha';
            if (window.StorageManager?.setCategoryContext) {
                window.StorageManager.setCategoryContext('Alpha');
            }
            window.openCategorySettings('Alpha', 'scraper');
        });
        await page.waitForTimeout(500);
        await page.evaluate(() => {
            if (typeof window.switchCategoryTab === 'function') {
                window.switchCategoryTab('scraper');
            }
        });

        await waitForScraperShell(page, 180000);
        await assertGoogleEmptyStateColors(page);

        await page.evaluate(() => {
            const result = {
                source: 'wikipedia',
                categories: ['One & Two', 'Three', 'Four', 'Five', 'Six', 'Seven']
            };
            for (const mode of ['grid', 'list']) {
                const host = document.createElement('div');
                host.id = 'category-probe-' + mode;
                document.body.append(host);
                if (mode === 'grid') window.VGCDetails.renderCategories(host, result);
                else window.VLContent._addCategories(host, result);
                const first = host.querySelector('a.category-tag');
                if (first?.textContent !== 'One & Two'
                    || first.getAttribute('href') !== 'https://en.wikipedia.org/wiki/Category:One_%26_Two') {
                    throw new Error('Result category label or link was not preserved');
                }
            }
        });
        for (const mode of ['grid', 'list']) {
            const host = page.locator('#category-probe-' + mode);
            const toggle = host.getByRole('button');
            await toggle.waitFor({ state: 'visible', timeout: 3000 });
            await toggle.focus();
            for (const [count, label, expanded, key] of [[5, '+1 more', 'false', 'Enter'],
                [6, 'Show less', 'true', 'Space'], [5, '+1 more', 'false', null]]) {
                if (await host.locator('a.category-tag').count() !== count
                    || await toggle.textContent() !== label || await toggle.getAttribute('aria-expanded') !== expanded
                    || !(await toggle.evaluate((node) => node === document.activeElement))) {
                    throw new Error('Category toggle count, label, state or focus changed in ' + mode);
                }
                if (key) await page.keyboard.press(key);
            }
            await host.evaluate((node) => node.remove());
        }

        await page.evaluate(() => {
            const result = { description: 'Long result text. '.repeat(18) };
            for (const mode of ['grid', 'list']) {
                const host = document.createElement('div');
                host.id = 'snippet-probe-' + mode;
                host.style.width = '150px';
                host.style.position = 'absolute';
                document.body.append(host);
                if (mode === 'grid') window.VGCDetails.renderSnippet(host, result, {}, null);
                else window.VLContent._addSnippet(host, result, {}, null);
                Object.assign(host.querySelector('.result-snippet').style, { maxHeight: '24px', overflow: 'hidden' });
            }
        });
        for (const mode of ['grid', 'list']) {
            const host = page.locator('#snippet-probe-' + mode);
            const button = host.getByRole('button', { name: 'View More' });
            const snippet = host.locator('.result-snippet');
            await button.waitFor({ state: 'visible', timeout: 3000 });
            await button.focus();
            await page.keyboard.press('Enter');
            const expanded = host.getByRole('button', { name: 'Show Less' });
            if (await expanded.getAttribute('aria-expanded') !== 'true'
                || !(await snippet.evaluate((node) => node.classList.contains('expanded')))) {
                throw new Error('Enter did not expand the ' + mode + ' result');
            }
            await page.keyboard.press('Space');
            if (await button.getAttribute('aria-expanded') !== 'false'
                || await snippet.evaluate((node) => node.classList.contains('expanded'))) {
                throw new Error('Space did not collapse the ' + mode + ' result');
            }
            await host.evaluate((node) => node.remove());
        }

        const initialResult = await page.evaluate(() => {
            function style(selector) {
                const el = document.querySelector(selector);
                if (!el) return null;
                const cs = window.getComputedStyle(el);
                return {
                    display: cs.display,
                    borderRadius: cs.borderRadius,
                    backgroundImage: cs.backgroundImage,
                    borderColor: cs.borderColor
                };
            }

            return {
                heroText: document.querySelector('.scraper-sidebar-hero h2')?.textContent?.trim() || '',
                panelCount: document.querySelectorAll('.scraper-management-panel').length,
                apiProviderTabs: document.querySelectorAll('#apiSourceToggleCluster .source-toggle-btn').length,
                wikiPanel: style('#wikipediaManagement'),
                actionsBar: style('#wikipediaManagement .domain-actions-container'),
                discoveryBlock: style('#wikipediaManagement .wiki-discovery'),
                fandomHidden: window.getComputedStyle(document.getElementById('fandomManagement')).display
            };
        });

        if (initialResult.heroText !== 'Knowledge Sources') {
            throw new Error(`Scraper hero did not render updated copy: ${JSON.stringify(initialResult)}`);
        }
        if (initialResult.panelCount < 3 || initialResult.apiProviderTabs < 13) {
            throw new Error(`Scraper management shell did not render all updated panels: ${JSON.stringify(initialResult)}`);
        }
        if (!initialResult.wikiPanel || Number.parseFloat(initialResult.wikiPanel.borderRadius) < 18) {
            throw new Error(`Wikipedia management panel did not get modern shell styling: ${JSON.stringify(initialResult)}`);
        }
        if (!initialResult.actionsBar || Number.parseFloat(initialResult.actionsBar.borderRadius) < 14) {
            throw new Error(`Wikipedia action bar did not get modern chip styling: ${JSON.stringify(initialResult)}`);
        }
        if (!initialResult.discoveryBlock || Number.parseFloat(initialResult.discoveryBlock.borderRadius) < 14) {
            throw new Error(`Discovery block did not get modern styling: ${JSON.stringify(initialResult)}`);
        }
        if (initialResult.fandomHidden === 'none') {
            await page.click('.source-toggle-btn[data-source="fandom"]');
        }

        await page.waitForFunction(() => {
            const fandomPanel = document.getElementById('fandomManagement');
            return !!fandomPanel && window.getComputedStyle(fandomPanel).display !== 'none';
        }, undefined, { timeout: 15000 });

        const fandomResult = await page.evaluate(() => {
            const fandomPanel = document.getElementById('fandomManagement');
            const fandomResults = document.getElementById('fandom-results');
            const pagination = document.getElementById('fandom-pagination');
            const panelStyle = window.getComputedStyle(fandomPanel);
            const paginationStyle = window.getComputedStyle(pagination);
            return {
                panelDisplay: panelStyle.display,
                panelRadius: panelStyle.borderRadius,
                paginationRadius: paginationStyle.borderRadius,
                hasDiscoveryBlock: !!fandomPanel.querySelector('.scraper-management-block'),
                fandomResultsExists: !!fandomResults
            };
        });

        if (fandomResult.panelDisplay === 'none' || Number.parseFloat(fandomResult.panelRadius) < 18) {
            throw new Error(`Fandom panel did not switch into the updated shell: ${JSON.stringify(fandomResult)}`);
        }
        if (!fandomResult.hasDiscoveryBlock || !fandomResult.fandomResultsExists) {
            throw new Error(`Fandom discovery shell is missing required updated structure: ${JSON.stringify(fandomResult)}`);
        }

        const criticalConsoleErrors = consoleErrors.filter((entry) => !isBenignConsoleError(entry));
        if (pageErrors.length) {
            throw new Error(`Page errors detected:\n${pageErrors.join('\n\n')}`);
        }
        if (criticalConsoleErrors.length) {
            throw new Error(`Console errors detected:\n${criticalConsoleErrors.join('\n')}`);
        }

        console.log(`SCRAPER_VISUAL_SHELL_SMOKE_OK ${JSON.stringify({ initialResult, fandomResult })}`);
    } finally {
        await browser.close();
    }
}

main().catch((error) => {
    console.error(error && error.stack ? error.stack : String(error));
    process.exitCode = 1;
});
