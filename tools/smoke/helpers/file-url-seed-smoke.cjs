'use strict';
const http = require('http');
const net = require('net');
const path = require('path');
const { chromium, launchChromiumOrConnect } = require('../playwright-browser');

async function getFreePort() {
    return new Promise((resolve, reject) => {
        const probe = net.createServer();
        probe.unref();
        probe.once('error', reject);
        probe.listen(0, '127.0.0.1', () => {
            const { port } = probe.address();
            probe.close((error) => (error ? reject(error) : resolve(port)));
        });
    });
}

async function waitForStatus(url, timeoutMs = 30000) {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
        const ok = await new Promise((resolve) => {
            const req = http.get(url, (res) => { res.resume(); resolve(res.statusCode === 200); });
            req.on('error', () => resolve(false));
            req.setTimeout(1000, () => { req.destroy(); resolve(false); });
        });
        if (ok) return;
        await new Promise((resolve) => setTimeout(resolve, 500));
    }
    throw new Error(`Timed out waiting for ${url}`);
}

function buildGridSeedPayload(links, categoryOrder) {
    return {
        links,
        bookmarkFolders: {},
        config: {
            activeWorkspace: 'main',
            viewMode: 'grid',
            workspaces: [{ id: 'main', name: 'Main', icon: 'M', subTabs: [] }],
            categoryOrder,
            collapsed: [],
            collapsedTabs: [],
            foldersCollapsed: [],
            linksCollapsed: [],
            hideStats: [],
            scrollableCategories: false
        }
    };
}

async function openSeededDashboardContext({ payload, viewport = { width: 1500, height: 1000 }, initScript = null } = {}) {
    const { browser } = await launchChromiumOrConnect({ headless: true });
    const context = await browser.newContext({ viewport });
    await context.addInitScript((seed) => {
        localStorage.setItem('eveV22Data', JSON.stringify(seed.links));
        localStorage.setItem('eveV22Config', JSON.stringify(seed.config));
        localStorage.setItem('eveV22BookmarkFolders', JSON.stringify(seed.bookmarkFolders));
    }, payload);
    if (typeof initScript === 'function') await context.addInitScript(initScript, payload);
    const page = await context.newPage();
    const warnings = [];
    page.on('console', (message) => {
        if (['error', 'warning'].includes(message.type())) warnings.push(`${message.type()}: ${message.text()}`);
    });
    page.on('pageerror', (error) => warnings.push(`pageerror: ${error.message}`));
    return { browser, context, page, warnings };
}

async function openNexusFilePage({ viewport = { width: 1320, height: 900 }, requireCategoryOrder = false } = {}) {
    const { browser } = await launchChromiumOrConnect({ headless: true });
    const page = await browser.newPage({ viewport });
    const pageErrors = [];
    page.on('pageerror', (error) => {
        pageErrors.push(error && error.message ? error.message : String(error));
    });
    await page.goto(FILE_URL, { waitUntil: 'load', timeout: 180000 });
    await page.waitForFunction((needOrder) => (
        typeof window.openExpandedSearchModal === 'function'
        && typeof window.renderDashboard === 'function'
        && !!window.EveOS?.SearchAdvanced?.DatapackView
        && !!window.EveOS?.SearchAdvanced?.Index
        && (!needOrder || (!!window.EveCategoryOrder && !!window.EveLibrary?.State))
    ), requireCategoryOrder, { timeout: 180000 });
    return { browser, page, pageErrors };
}

const REPO_ROOT = path.resolve(__dirname, '..', '..', '..');
const FILE_URL = 'file:///' + path.join(REPO_ROOT, 'EveOS.html').replace(/\\/g, '/');

async function seedFileOriginState(page, seed, options = {}) {
    await page.evaluate(async ({ payload, opts }) => {
        config = JSON.parse(JSON.stringify(payload.config));
        links = JSON.parse(JSON.stringify(payload.links));
        window.config = config;
        window.links = links;
        if (window.eveState) {
            window.eveState.config = config;
            window.eveState.links = links;
        }
        if (opts.includeFolders) {
            bookmarkFolders = JSON.parse(JSON.stringify(payload.bookmarkFolders || {}));
            window.bookmarkFolders = bookmarkFolders;
            if (window.eveState) window.eveState.bookmarkFolders = bookmarkFolders;
        }
        try {
            localStorage.removeItem('eve.nexusIndex.v1');
            localStorage.removeItem('eve.nexusIndex.v2');
            localStorage.setItem('eveV22Data', JSON.stringify(links));
            localStorage.setItem('eveV22Config', JSON.stringify(config));
            if (opts.includeFolders) {
                localStorage.setItem('eveV22BookmarkFolders', JSON.stringify(bookmarkFolders));
            }
        } catch (error) {
            // file:// can reject localStorage writes
        }
        if (opts.setLibraries && window.EveLibrary?.State?.setAllLibraries) {
            window.EveLibrary.State.setAllLibraries(JSON.parse(JSON.stringify(payload.libraries || {})));
        }
        if (opts.mutationSource) {
            window.dispatchEvent(new CustomEvent('eve:state-mutated', { detail: { source: opts.mutationSource } }));
        }
        if (opts.rebuildDatapack) {
            await window.EveOS.DatapackIndex.rebuild({ reason: opts.rebuildDatapack });
        }
        if (opts.renderSidebar && typeof window.renderSidebar === 'function') window.renderSidebar();
        if (opts.renderDashboard && typeof window.renderDashboard === 'function') window.renderDashboard();
        if (opts.rebuildSearch) {
            await window.EveOS.SearchAdvanced.Index.rebuild({ reason: opts.rebuildSearch });
        }
    }, { payload: seed, opts: options });
}

async function appendDriftLink(page, driftLink, mutationSource = '') {
    await page.evaluate(({ link, source }) => {
        const nextLinks = Array.isArray(window.links) ? window.links.slice() : [];
        nextLinks.push(link);
        links = nextLinks;
        window.links = nextLinks;
        if (window.eveState) window.eveState.links = nextLinks;
        if (source) {
            window.dispatchEvent(new CustomEvent('eve:state-mutated', { detail: { source } }));
        }
        if (typeof window.renderDashboard === 'function') window.renderDashboard();
    }, { link: driftLink, source: mutationSource });
}

async function runFileUrlSmoke({
    viewport = { width: 1600, height: 1000 },
    useConnect = false,
    captureWarnings = false,
    beforeGoto = null,
    onFailure = null,
    run
}) {
    const browser = useConnect
        ? (await launchChromiumOrConnect({ headless: true })).browser
        : await chromium.launch({ headless: true });
    const page = await browser.newPage({ viewport });
    const consoleErrors = [];
    const pageErrors = [];
    page.on('console', (message) => {
        if (message.type() === 'error' || (captureWarnings && message.type() === 'warning')) {
            const text = captureWarnings ? `${message.type()}: ${message.text()}`.slice(0, 600) : message.text();
            consoleErrors.push(text);
        }
    });
    page.on('pageerror', (error) => {
        const text = String(error && error.message ? error.message : error);
        pageErrors.push(captureWarnings ? text.slice(0, 600) : text);
    });
    try {
        const context = typeof beforeGoto === 'function' ? await beforeGoto(page) : null;
        await page.goto(FILE_URL, { waitUntil: 'domcontentloaded', timeout: 120000 });
        return await run({ page, consoleErrors, pageErrors, context });
    } catch (error) {
        if (typeof onFailure === 'function') await onFailure({ page, error, consoleErrors, pageErrors });
        throw error;
    } finally {
        await browser.close();
    }
}

async function runJsonFileUrlSmoke({ waitForApp, seed, seedState, runSmoke }) {
    try {
        await runFileUrlSmoke({
            onFailure: ({ error, consoleErrors, pageErrors }) => {
                console.error(JSON.stringify({
                    ok: false,
                    error: String(error && error.stack ? error.stack : error),
                    consoleErrors,
                    pageErrors
                }, null, 2));
                process.exitCode = 1;
            },
            run: async ({ page, consoleErrors, pageErrors }) => {
                await waitForApp(page);
                await seedState(page, seed);
                const smoke = await runSmoke(page);
                console.log(JSON.stringify({ ok: true, smoke, consoleErrors, pageErrors }, null, 2));
            }
        });
    } catch {
        process.exitCode = 1;
    }
}

module.exports = {
    REPO_ROOT, FILE_URL, getFreePort, waitForStatus, buildGridSeedPayload,
    openSeededDashboardContext, openNexusFilePage, seedFileOriginState, appendDriftLink, runFileUrlSmoke, runJsonFileUrlSmoke
};
