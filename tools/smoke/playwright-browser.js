const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const net = require('node:net');
const { fileURLToPath } = require('node:url');
const { chromium, firefox, webkit } = require('playwright');
const { instrumentBrowser } = require('./renderer_watchdog');

function getCdpEndpoint() {
    return process.env.PW_CDP_ENDPOINT
        || process.env.PLAYWRIGHT_CDP_ENDPOINT
        || process.env.PW_BROWSER_WS_ENDPOINT
        || process.env.PLAYWRIGHT_BROWSER_WS_ENDPOINT
        || '';
}

function getBrowserChannel() {
    return process.env.PW_BROWSER_CHANNEL
        || process.env.PLAYWRIGHT_BROWSER_CHANNEL
        || '';
}

function getBrowserName() {
    const name = String(
        process.env.PW_BROWSER_NAME
        || process.env.PLAYWRIGHT_BROWSER_NAME
        || 'chromium'
    ).trim().toLowerCase();
    if (name === 'firefox' || name === 'webkit') return name;
    return 'chromium';
}

function getExecutablePath() {
    return process.env.PW_EXECUTABLE_PATH
        || process.env.PLAYWRIGHT_EXECUTABLE_PATH
        || '';
}

function getBrowserType(browserName) {
    if (browserName === 'firefox') return firefox;
    if (browserName === 'webkit') return webkit;
    return chromium;
}

function addBlockedLaunchHint(error) {
    if (!error || !error.message) return error;
    if (!/spawn EPERM|EACCES/i.test(error.message)) return error;
    if (getCdpEndpoint()) return error;

    var hint = 'Browser launch was blocked by this shell. Start a browser with remote debugging and set PW_CDP_ENDPOINT or PLAYWRIGHT_CDP_ENDPOINT, or run from a shell that can launch Playwright browsers.';
    error.message += '\n\n' + hint;
    if (error.stack && !error.stack.includes(hint)) {
        error.stack += '\n\n' + hint;
    }
    return error;
}

function watchedBrowser(browser) {
    return instrumentBrowser(browser);
}

// File-origin qualification owns its Chromium and cannot attach to another browser.
function privateFileExecutable(opts) {
    const overrides = ['PW_CDP_ENDPOINT','PLAYWRIGHT_CDP_ENDPOINT','PW_BROWSER_WS_ENDPOINT',
        'PLAYWRIGHT_BROWSER_WS_ENDPOINT','PW_BROWSER_CHANNEL','PLAYWRIGHT_BROWSER_CHANNEL',
        'PW_BROWSER_NAME','PLAYWRIGHT_BROWSER_NAME','PW_EXECUTABLE_PATH','PLAYWRIGHT_EXECUTABLE_PATH',
        'PLAYWRIGHT_BROWSERS_PATH'];
    if (overrides.some(key => process.env[key]?.trim()) ||
        opts.cdpEndpoint || opts.channel || opts.browserName || opts.executablePath || opts.launchOptions)
        throw Error('Owned file smoke refuses browser attachment and executable overrides');
    if (require('playwright/package.json').version !== '1.58.2')
        throw Error('Owned file smoke requires Playwright 1.58.2');
    const executable = chromium.executablePath();
    if (!fs.existsSync(executable) || fs.realpathSync(executable) !== executable || !fs.statSync(executable).isFile())
        throw Error('Owned file smoke requires the installed pinned Chromium executable');
    return executable;
}

async function offlineFileContext(browser, sourceRoot, options) {
    const context = await browser.newContext({...options, serviceWorkers: 'block'});
    try {
        const source = fs.realpathSync(sourceRoot);
        await context.route('**/*', route => {
            const request = route.request();
            try {
                if (request.method() === 'GET' && request.url().startsWith('file:')) {
                    const file = fs.realpathSync(fileURLToPath(request.url()));
                    const relative = path.relative(source, file);
                    if (relative && !path.isAbsolute(relative) && relative !== '..' &&
                        !relative.startsWith('..'+path.sep) && fs.statSync(file).isFile()) return route.continue();
                }
            } catch (_) { /* Invalid or unavailable file requests stay blocked. */ }
            return route.abort('blockedbyclient');
        });
        await context.routeWebSocket('**/*', socket => socket.close({code: 1008, reason: 'Offline file smoke'}));
    } catch (error) { await context.close(); throw error; }
    return context;
}

async function launchChromiumOrConnect(options) {
    const opts = options && typeof options === 'object' ? options : {};
    const ownedExecutable = opts.ownedFile ? privateFileExecutable(opts) : '';
    const headless = opts.ownedFile || opts.headless !== false;
    const browserName = String(opts.browserName || getBrowserName()).trim().toLowerCase();
    const browserType = getBrowserType(browserName);
    const launchOptions = Object.assign({}, opts.launchOptions || {}, { headless: headless });
    const cdpEndpoint = String(opts.cdpEndpoint || getCdpEndpoint()).trim();
    const channel = String(opts.channel || getBrowserChannel()).trim();
    const executablePath = ownedExecutable || String(opts.executablePath || getExecutablePath()).trim();

    if (cdpEndpoint) {
        return {
            browser: watchedBrowser(await chromium.connectOverCDP(cdpEndpoint)),
            mode: 'connectOverCDP',
            endpoint: cdpEndpoint
        };
    }

    if (channel) {
        launchOptions.channel = channel;
    }
    if (executablePath) {
        launchOptions.executablePath = executablePath;
    }

    try {
        const browser = await browserType.launch(launchOptions);
        if (ownedExecutable && browser.version() !== '145.0.7632.6') {
            await browser.close();
            throw Error('Owned file smoke Chromium version differs from the pinned browser');
        }
        return {
            browser: watchedBrowser(browser),
            mode: 'launch',
            endpoint: ''
        };
    } catch (error) {
        if (cdpEndpoint) {
            return {
                browser: watchedBrowser(await chromium.connectOverCDP(cdpEndpoint)),
                mode: 'connectOverCDP',
                endpoint: cdpEndpoint
            };
        }
        throw addBlockedLaunchHint(error);
    }
}

async function waitForEveCoreHydrated(page, timeoutMs) {
    const timeout = Math.max(1000, Number(timeoutMs || 0) || 180000);
    await page.waitForFunction(() => {
        const summary = window.__eveLastCoreDataLoadSummary;
        return !!summary && Number(summary.completedAt || 0) > 0;
    }, undefined, { timeout });
    await page.evaluate(() => new Promise((resolve) => {
        requestAnimationFrame(() => requestAnimationFrame(resolve));
    }));
}

async function getFreePort() {
    return new Promise((resolve, reject) => {
        const server = net.createServer();
        server.unref();
        server.on('error', reject);
        server.listen(0, '127.0.0.1', () => {
            const { port } = server.address();
            server.close((error) => error ? reject(error) : resolve(port));
        });
    });
}

async function waitForStatus(url, timeoutMs = 30000) {
    const started = Date.now();
    let delay = 25;
    while (Date.now() - started < timeoutMs) {
        const ok = await new Promise((resolve) => {
            const request = http.get(url, (response) => {
                response.resume();
                resolve(response.statusCode === 200);
            });
            request.on('error', () => resolve(false));
            request.setTimeout(1000, () => {
                request.destroy();
                resolve(false);
            });
        });
        if (ok) return;
        await new Promise((resolve) => setTimeout(resolve, delay));
        delay = Math.min(100, Math.round(delay * 1.5));
    }
    throw new Error(`Timed out waiting for ${url}`);
}

async function stopServerGracefully(server, timeoutMs = 2000) {
    if (!server || server.exitCode !== null || server.signalCode !== null) return;
    const exited = new Promise((resolve) => server.once('exit', resolve));
    if (server.stdin && !server.stdin.destroyed) {
        try { server.stdin.end(); } catch (_) {}
        await Promise.race([exited, new Promise((resolve) => setTimeout(resolve, timeoutMs))]);
    }
    if (server.exitCode === null && server.signalCode === null) {
        server.kill('SIGTERM');
        await Promise.race([exited, new Promise((resolve) => setTimeout(resolve, 500))]);
        if (server.exitCode === null && server.signalCode === null) server.kill('SIGKILL');
    }
}

module.exports = {
    getFreePort,
    waitForStatus,
    stopServerGracefully,
    chromium,
    firefox,
    webkit,
    launchChromiumOrConnect,
    offlineFileContext,
    waitForEveCoreHydrated,
    getCdpEndpoint,
    getBrowserChannel,
    getBrowserName,
    getExecutablePath
};
