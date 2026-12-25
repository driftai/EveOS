const { FILE_URL, buildGridSeedPayload, openSeededDashboardContext } = require('./helpers/file-url-seed-smoke.cjs');

function buildPayload() {
    const links = [];
    const categoryOrder = [];
    for (let categoryIndex = 1; categoryIndex <= 10; categoryIndex += 1) {
        const category = `Delayed Unload Guard ${categoryIndex}`;
        categoryOrder.push(category);
        for (let linkIndex = 1; linkIndex <= 420; linkIndex += 1) {
            links.push({
                id: `delayed-unload-${categoryIndex}-${linkIndex}`,
                title: `${category} Link ${linkIndex}`,
                url: `https://delayed-unload-${categoryIndex}-${linkIndex}.example/item/${linkIndex}`,
                workspace: 'main',
                category,
                done: false,
                identifiers: linkIndex % 11 === 0 ? ['reading'] : [],
                notes: linkIndex % 37 === 0 ? 'Synthetic note' : ''
            });
        }
    }

    return buildGridSeedPayload(links, categoryOrder);
}

(async () => {
    const payload = buildPayload();
    const { browser, context, page, warnings } = await openSeededDashboardContext({
        payload,
        viewport: { width: 1500, height: 1000 },
        initScript: () => {
        window.__delayedUnloadRenderEvents = [];
        window.__delayedUnloadGridEvents = [];
        const start = Date.now();

        const renderWrapTimer = setInterval(() => {
            if (typeof window.renderDashboard !== 'function' || window.renderDashboard.__delayedUnloadWrapped) return;
            const originalRenderDashboard = window.renderDashboard;
            window.renderDashboard = function wrappedRenderDashboard() {
                const stack = (new Error()).stack || '';
                window.__delayedUnloadRenderEvents.push({
                    t: Date.now() - start,
                    hint: window.__eveDashboardRenderHint || null,
                    cards: document.querySelectorAll('.category-card').length,
                    gen: window._eveDashRenderGen || 0,
                    stack: stack.split('\n').slice(1, 5).map((line) => line.trim())
                });
                return originalRenderDashboard.apply(this, arguments);
            };
            window.renderDashboard.__delayedUnloadWrapped = true;
            clearInterval(renderWrapTimer);
        }, 5);

        const gridWrapTimer = setInterval(() => {
            const grid = document.getElementById('dashboard-grid');
            if (!grid || grid.__delayedUnloadObserved) return;
            grid.__delayedUnloadObserved = true;
            const observer = new MutationObserver(() => {
                window.__delayedUnloadGridEvents.push({
                    t: Date.now() - start,
                    cards: document.querySelectorAll('.category-card').length,
                    links: document.querySelectorAll('[data-link-id]').length,
                    deferred: document.querySelectorAll('.category-card[data-card-deferred="1"]').length,
                    gen: window._eveDashRenderGen || 0
                });
            });
            observer.observe(grid, { childList: true, subtree: false });
            clearInterval(gridWrapTimer);
        }, 5);
        }
    });

    try {
        await page.goto(FILE_URL, { waitUntil: 'domcontentloaded', timeout: 120000 });
        await page.waitForFunction(() => (
            window.__eveCoreDataLoaded === true
            && document.querySelectorAll('.category-card').length > 0
        ), undefined, { timeout: 180000 });

        await page.evaluate(() => {
            if (typeof window.queueDashboardCategorySummaryWarmup === 'function') {
                window.queueDashboardCategorySummaryWarmup();
            }
        });

        await page.waitForTimeout(9000);

        const result = await page.evaluate(() => {
            const gridEvents = window.__delayedUnloadGridEvents || [];
            const firstPaintIndex = gridEvents.findIndex((event) => Number(event.cards || 0) > 0);
            const blankAfterPaint = firstPaintIndex >= 0
                ? gridEvents.slice(firstPaintIndex + 1).filter((event) => Number(event.cards || 0) === 0)
                : [];
            return {
                cards: document.querySelectorAll('.category-card').length,
                links: document.querySelectorAll('[data-link-id]').length,
                shells: document.querySelectorAll('.category-card[data-card-deferred="1"]').length,
                gen: window._eveDashRenderGen || 0,
                skippedWarmup: window.__eveDashboardSummaryWarmupSkippedRefresh || null,
                delayedWarmup: window.__eveDashboardSummaryWarmupDelayed || null,
                suppressedWarmup: window.__eveDashboardSummaryWarmupSuppressed || null,
                renderEvents: window.__delayedUnloadRenderEvents || [],
                blankAfterPaint,
                gridEvents: gridEvents.slice(-40),
                liveLinks: window.eveState?.links?.length || 0
            };
        });

        if (result.cards !== payload.config.categoryOrder.length) {
            throw new Error(`Expected all card shells to remain visible, got ${JSON.stringify(result)}`);
        }
        if (result.blankAfterPaint.length > 0) {
            throw new Error(`Dashboard grid went blank after first paint: ${JSON.stringify(result)}`);
        }
        if (!result.skippedWarmup && !result.delayedWarmup && !result.suppressedWarmup) {
            throw new Error(`Expected summary warmup refresh to be skipped, delayed, or suppressed over painted dashboard: ${JSON.stringify(result)}`);
        }

        console.log('DASHBOARD_DELAYED_UNLOAD_GUARD_BROWSER_SMOKE_OK', JSON.stringify({
            cards: result.cards,
            shells: result.shells,
            gen: result.gen,
            skippedWarmup: result.skippedWarmup,
            delayedWarmup: result.delayedWarmup,
            suppressedWarmup: result.suppressedWarmup,
            renderEvents: result.renderEvents.length,
            warnings: warnings.slice(-5)
        }));
    } finally {
        await context.close();
        await browser.close();
    }
})().catch((error) => {
    console.error(error && error.stack ? error.stack : error);
    process.exit(1);
});
