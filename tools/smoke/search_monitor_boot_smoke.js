const path = require('path');
const { runBrowserSmoke } = require('./browser-smoke-diagnostics.shared');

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

async function main() {
    await runBrowserSmoke({
        name: 'search-monitor-boot',
        isolateAudioFlixLoopback: true,
        viewport: { width: 1600, height: 1200 }
    }, async ({ page, events }) => {
        const pageErrors = events.pageErrors;
        const consoleErrors = [];
        page.on('console', (msg) => {
            if (msg.type() === 'error') consoleErrors.push(msg.text());
        });
        await page.goto(FILE_URL, { waitUntil: 'load', timeout: 240000 });

        await page.waitForFunction(() => {
            const indicator = document.getElementById('loadingIndicator');
            const geminiRoot = document.getElementById('gemini-ui-root');
            const bootHelperReady = !!window.SearchMonitorBoot;
            const loadingIndicatorReady = !!window.LoadingIndicator?._initialized;
            if (!indicator || !geminiRoot || !bootHelperReady || loadingIndicatorReady) {
                return false;
            }
            const style = window.getComputedStyle(indicator);
            return indicator.classList.contains('visible') && style.display !== 'none';
        }, undefined, { timeout: 120000 });

        const preClickState = await page.evaluate(() => ({
            compact: document.getElementById('loadingIndicator')?.classList.contains('compact') || false,
            geminiVisible: !!document.getElementById('gemini-ui-root'),
            loadingIndicatorReady: !!window.LoadingIndicator?._initialized
        }));

        if (!preClickState.compact || !preClickState.geminiVisible || preClickState.loadingIndicatorReady) {
            throw new Error(`Unexpected pre-click early-boot state: ${JSON.stringify(preClickState)}`);
        }

        await page.evaluate(() => {
            document.getElementById('loadingIndicator')?.click();
        });

        await page.waitForFunction(() => {
            const indicator = document.getElementById('loadingIndicator');
            return !!indicator && !indicator.classList.contains('compact');
        }, undefined, { timeout: 10000 });

        const result = await page.evaluate(() => {
            const indicator = document.getElementById('loadingIndicator');
            const geminiRoot = document.getElementById('gemini-ui-root');
            return {
                compact: indicator?.classList.contains('compact') || false,
                ariaLabel: indicator?.getAttribute('aria-label') || '',
                geminiRootPresent: !!geminiRoot,
                geminiInsideIndicator: !!geminiRoot && indicator?.contains(geminiRoot),
                loadingIndicatorReady: !!window.LoadingIndicator?._initialized,
                searchMonitorBootReady: !!window.SearchMonitorBoot
            };
        });

        if (result.compact) {
            throw new Error(`Search Monitor stayed compact after early click: ${JSON.stringify(result)}`);
        }
        if (!result.geminiRootPresent || !result.geminiInsideIndicator) {
            throw new Error(`Gemini shell missing from Search Monitor: ${JSON.stringify(result)}`);
        }
        if (result.ariaLabel !== 'Toggle Search Monitor') {
            throw new Error(`Search Monitor boot helper did not set accessibility metadata: ${JSON.stringify(result)}`);
        }

        await page.waitForFunction(() => !!window.LoadingIndicator?._initialized, undefined, { timeout: 120000 });

        await page.evaluate(() => window.SearchMonitorBoot?.collapse?.());
        await page.waitForFunction(() => {
            const indicator = document.getElementById('loadingIndicator');
            return !!indicator && indicator.classList.contains('compact');
        }, undefined, { timeout: 10000 });

        await page.evaluate(() => window.SearchMonitorBoot?.expand?.());
        await page.waitForFunction(() => {
            const indicator = document.getElementById('loadingIndicator');
            return !!indicator && !indicator.classList.contains('compact');
        }, undefined, { timeout: 10000 });

        const postModuleState = await page.evaluate(() => ({
            compact: document.getElementById('loadingIndicator')?.classList.contains('compact') || false,
            loadingIndicatorReady: !!window.LoadingIndicator?._initialized,
            geminiRootPresent: !!document.getElementById('gemini-ui-root')
        }));

        if (postModuleState.compact || !postModuleState.loadingIndicatorReady || !postModuleState.geminiRootPresent) {
            throw new Error(`Search Monitor did not stay functional after LoadingIndicator init: ${JSON.stringify(postModuleState)}`);
        }

        const modeControlState = await page.evaluate(() => {
            const indicator = document.getElementById('loadingIndicator');
            const wideButton = indicator?.querySelector('.monitor-wide-toggle');
            const fullscreenButton = indicator?.querySelector('.monitor-fullscreen-toggle');
            if (!indicator || !wideButton || !fullscreenButton) return null;

            // Late DOM reconstruction can preserve attributes while dropping
            // element-bound handlers. Delegation must keep both controls alive.
            wideButton.onclick = null;
            fullscreenButton.onclick = null;
            wideButton.click();
            const wideEnabled = indicator.classList.contains('wide-mode');
            wideButton.click();
            fullscreenButton.click();
            const fullscreenEnabled = indicator.classList.contains('fullscreen-mode');
            fullscreenButton.click();
            return {
                wideEnabled,
                fullscreenEnabled,
                restored: !indicator.classList.contains('wide-mode')
                    && !indicator.classList.contains('fullscreen-mode')
            };
        });

        if (!modeControlState?.wideEnabled
            || !modeControlState.fullscreenEnabled
            || !modeControlState.restored) {
            throw new Error(`Search Monitor sizing controls are not stable: ${JSON.stringify(modeControlState)}`);
        }

        const firstLayerClick = await page.evaluate(() => {
            const underlay = document.createElement('button');
            underlay.id = 'search-monitor-underlay-smoke';
            underlay.addEventListener('click', () => {
                window.__searchMonitorUnderlayClicks = (window.__searchMonitorUnderlayClicks || 0) + 1;
            });
            document.body.appendChild(underlay);
            underlay.click();
            return {
                compact: document.getElementById('loadingIndicator')?.classList.contains('compact'),
                underlayClicks: window.__searchMonitorUnderlayClicks || 0
            };
        });
        if (!firstLayerClick.compact || firstLayerClick.underlayClicks !== 0) {
            throw new Error(`Top-layer outside click leaked through Search Monitor: ${JSON.stringify(firstLayerClick)}`);
        }
        const secondLayerClick = await page.evaluate(() => {
            document.getElementById('search-monitor-underlay-smoke')?.click();
            return window.__searchMonitorUnderlayClicks || 0;
        });
        if (secondLayerClick !== 1) {
            throw new Error(`Underlying surface did not receive the next click: ${secondLayerClick}`);
        }

        await page.waitForFunction(() => typeof window.EveAudioflix?.open === 'function');
        const audioflixLayering = await page.evaluate(async () => {
            document.getElementById('search-monitor-underlay-smoke')?.remove();
            window.EveAudioflix.open();
            const indicator = document.getElementById('loadingIndicator');
            if (indicator?.classList.contains('compact')) indicator.click();
            await new Promise((resolve) => setTimeout(resolve, 50));
            const overlay = document.getElementById('audioflix-overlay');
            overlay?.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
            const first = {
                monitorCompact: indicator?.classList.contains('compact') === true,
                audioflixOpen: overlay?.hidden === false
            };
            overlay?.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
            return {
                first,
                audioflixClosedAfterSecondClick: overlay?.hidden === true
            };
        });
        if (!audioflixLayering.first.monitorCompact
            || !audioflixLayering.first.audioflixOpen
            || !audioflixLayering.audioflixClosedAfterSecondClick) {
            throw new Error(`Search Monitor/Audioflix layer order failed: ${JSON.stringify(audioflixLayering)}`);
        }

        const criticalConsoleErrors = consoleErrors.filter((entry) => !isBenignConsoleError(entry));
        if (pageErrors.length) {
            throw new Error(`Page errors detected:\n${pageErrors.join('\n\n')}`);
        }
        if (criticalConsoleErrors.length) {
            throw new Error(`Console errors detected:\n${criticalConsoleErrors.join('\n')}`);
        }

        console.log(`SEARCH_MONITOR_BOOT_SMOKE_OK ${JSON.stringify({ ...result, modeControlState })}`);
    });
}

main().catch((error) => {
    console.error(error && error.stack ? error.stack : String(error));
    process.exitCode = 1;
});
