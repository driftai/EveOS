'use strict';
const fs = require('fs');
const path = require('path');
const os = require('os');
const { spawn } = require('child_process');
const { chromium, getFreePort, waitForStatus } = require('../playwright-browser');

const REPO_ROOT = path.resolve(__dirname, '..', '..', '..');

async function runModularBrowserSmoke({
    logName,
    storePrefix,
    seed,
    sessionGuardKey = '',
    extraInit = null,
    extraCleanup = null,
    onError = null,
    run
}) {
    const logFile = path.join(os.tmpdir(), logName);
    const logStep = (message) => fs.appendFileSync(logFile, `[${new Date().toISOString()}] ${message}\n`);
    fs.writeFileSync(logFile, '');
    const port = await getFreePort();
    const modularRoot = fs.mkdtempSync(path.join(os.tmpdir(), storePrefix));
    let browser = null;
    const server = spawn('python', ['server/python-server.py', String(port), '--no-browser', '--modular-root', modularRoot], {
        cwd: REPO_ROOT,
        stdio: ['ignore', 'pipe', 'pipe']
    });

    let serverStdout = '';
    let serverStderr = '';
    server.stdout.on('data', (chunk) => { serverStdout += String(chunk); });
    server.stderr.on('data', (chunk) => { serverStderr += String(chunk); });

    try {
        logStep('main:waitForStatus:start');
        await waitForStatus(`http://localhost:${port}/api/status`);
        logStep('main:waitForStatus:done');

        browser = await chromium.launch({ headless: true });
        const page = await browser.newPage();

        await page.addInitScript(({ payload, guardKey }) => {
            if (guardKey) {
                if (sessionStorage.getItem(guardKey) === '1') return;
                sessionStorage.setItem(guardKey, '1');
            }
            localStorage.setItem('eveV22Data', JSON.stringify(payload.links));
            localStorage.setItem('eveV22Config', JSON.stringify(payload.config));
            if (payload.bookmarkFolders !== undefined) {
                localStorage.setItem('eveV22BookmarkFolders', JSON.stringify(payload.bookmarkFolders));
            }
            if (payload.libraries !== undefined) {
                localStorage.setItem('eveLibraryData', JSON.stringify(payload.libraries));
            }
            if (payload.connections !== undefined) {
                localStorage.setItem('eveLibraryConnections', JSON.stringify(payload.connections));
            }
            if (payload.quickPins !== undefined) {
                localStorage.setItem('eveV22QuickPins', JSON.stringify(payload.quickPins));
            }
        }, { payload: seed, guardKey: sessionGuardKey });

        if (typeof extraInit === 'function') {
            await extraInit(page, seed);
        }

        await page.goto(`http://localhost:${port}/EveOS.html`, {
            waitUntil: 'domcontentloaded',
            timeout: 120000
        });

        await run({ page, port, modularRoot, logStep });
    } catch (error) {
        console.error(error && error.stack ? error.stack : String(error));
        if (typeof onError === 'function') onError(error);
        console.error('--- SERVER STDOUT ---');
        console.error(serverStdout);
        console.error('--- SERVER STDERR ---');
        console.error(serverStderr);
        process.exitCode = 1;
    } finally {
        if (browser) {
            try { await browser.close(); } catch (error) { logStep(`browserClose:error:${String(error)}`); }
        }
        server.kill('SIGTERM');
        await new Promise((resolve) => setTimeout(resolve, 500));
        if (!server.killed) server.kill('SIGKILL');
        fs.rmSync(modularRoot, { recursive: true, force: true });
        if (typeof extraCleanup === 'function') extraCleanup();
    }
}

module.exports = { REPO_ROOT, runModularBrowserSmoke };
