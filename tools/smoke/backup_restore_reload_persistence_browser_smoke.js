const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');
const os = require('os');
const { spawn } = require('child_process');
const { chromium, getFreePort, waitForStatus } = require('./playwright-browser');

const REPO_ROOT = path.resolve(__dirname, '..', '..');

const LOG_FILE = path.join(os.tmpdir(), 'eve-backup-restore-reload-persistence-browser-smoke.log');

function logStep(message) {
    fs.appendFileSync(LOG_FILE, `[${new Date().toISOString()}] ${message}\n`);
}

function buildSeedPayload() {
    return {
        links: [
            { id: 'old-link', title: 'Old Link', url: 'https://example.com/old', workspace: 'main', category: 'Reading' }
        ],
        bookmarkFolders: {},
        config: {
            activeWorkspace: 'main',
            workspaces: [{ id: 'main', name: 'Main', icon: 'folder', subTabs: [] }]
        },
        libraries: {
            'main::Reading': {
                dataType: 'graphicNovels',
                folderView: { root: 'all', chain: [], expanded: false },
                entries: [
                    { id: 'entry-old-link', title: 'Entry Old Link' }
                ]
            }
        },
        connections: [
            { id: 'conn-old-link', linkId: 'old-link', workspace: 'main', categoryName: 'Reading', libraryEntryId: 'entry-old-link' }
        ]
    };
}

function buildRestoreFixture() {
    const links = [
        { id: 'restored-link', title: 'Same Title', url: 'https://example.com/restored', workspace: 'main', category: 'Reading' },
        { id: 'restored-peer', title: 'Same Title', url: 'https://example.com/peer', workspace: 'main', category: 'Reference' }
    ];
    const libraries = Object.fromEntries(links.map((link) => [
        'main::' + link.category,
        {
            dataType: 'graphicNovels',
            folderView: { root: 'all', chain: [], expanded: false },
            entries: [{ id: 'entry-' + link.id, title: link.title }]
        }
    ]));
    const connections = links.map((link) => ({
        id: 'conn-' + link.id, linkId: link.id, workspace: link.workspace,
        categoryName: link.category, libraryEntryId: 'entry-' + link.id
    }));
    return { links, libraries, connections };
}

async function waitForAppReady(page) {
    await page.waitForFunction(() => (
        !!window.EveDataStore?.Store?.captureState
        && !!window.EveDataStore?.Store?.applyState
        && !!window.EveDataStore?.ModularSync?.syncNow
        && !!window.EveDataTransfer?.persistRestoredState
        && !!window.EveLibrary?.Storage?.loadLibrary
        && !!window.EveLibrary?.ConnectionsAPI?.loadConnections
        && typeof window.loadData === 'function'
    ), undefined, { timeout: 180000 });
}

async function applyRestoreAndPersist(page, fixture) {
    return page.evaluate(async (payload) => {
        const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
        const clone = (value) => JSON.parse(JSON.stringify(value));

        if (typeof window.loadData === 'function') {
            await window.loadData();
        }
        if (window.EveLibrary?.Storage?.loadLibrary) {
            window.EveLibrary.Storage.loadLibrary();
        }
        if (window.EveLibrary?.ConnectionsAPI?.loadConnections) {
            window.EveLibrary.ConnectionsAPI.loadConnections();
        }
        await wait(400);

        const Store = window.EveDataStore?.Store;
        const Transfer = window.EveDataTransfer;
        if (!Store?.captureState || !Store?.applyState || !Transfer?.persistRestoredState) {
            throw new Error('Restore helpers unavailable');
        }

        const seededSync = await window.EveDataStore.ModularSync.syncNow(true);
        if (!seededSync?.ok) {
            throw new Error(`Initial modular sync failed: ${JSON.stringify(seededSync || {})}`);
        }

        const restoredState = clone(Store.captureState());
        restoredState.metadata = {
            ...(restoredState.metadata || {}),
            generator: 'backup_restore_reload_persistence_browser_smoke'
        };
        restoredState.bookmarks.links = payload.links;
        restoredState.library.categories = payload.libraries;
        restoredState.library.connections = payload.connections;

        const applied = Store.applyState(restoredState);
        if (!applied) {
            throw new Error('applyState returned false for restored state');
        }

        const inMemoryLinks = (window.eveState?.links || []).map((link) => String(link.id)).sort();
        const appliedConnections = (window.EveLibrary?.ConnectionsAPI?.getAll?.() || [])
            .map((connection) => String(connection.linkId))
            .sort();
        const expectedIds = payload.links.map((link) => link.id).sort().join('|');
        if (inMemoryLinks.join('|') !== expectedIds) {
            throw new Error(`Restored state not applied in memory: ${inMemoryLinks.join('|')}`);
        }
        if (appliedConnections.join('|') !== expectedIds) {
            throw new Error(`Restored connections not applied in memory: ${appliedConnections.join('|')}`);
        }

        const persisted = await Transfer.persistRestoredState({
            skipRender: true,
            skipSuggestions: true
        });
        if (!persisted?.ok) {
            throw new Error(`persistRestoredState failed: ${JSON.stringify(persisted || {})}`);
        }

        const storedConnections = await window.EveCoreStorage?.loadJson?.(
            'eveLibraryConnections',
            [],
            { legacyKeys: ['eveLibraryConnections'] }
        );
        return {
            inMemoryLinks,
            appliedConnections,
            currentConnections: (window.EveLibrary?.ConnectionsAPI?.getAll?.() || [])
                .map((connection) => String(connection.linkId))
                .sort(),
            storedConnections: (Array.isArray(storedConnections) ? storedConnections : [])
                .map((connection) => String(connection.linkId))
                .sort(),
            localFallbackConnections: JSON.parse(localStorage.getItem('eveLibraryConnections') || '[]')
                .map((connection) => String(connection.linkId))
                .sort(),
            capturedConnections: (Store.captureState()?.library?.connections || [])
                .map((connection) => String(connection.linkId))
                .sort()
        };
    }, fixture);
}

async function readReloadedState(page) {
    return page.evaluate(async () => {
        const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

        if (typeof window.loadData === 'function') {
            await window.loadData();
        }
        if (window.EveLibrary?.Storage?.loadLibrary) {
            window.EveLibrary.Storage.loadLibrary();
        }
        if (window.EveLibrary?.ConnectionsAPI?.loadConnections) {
            window.EveLibrary.ConnectionsAPI.loadConnections();
        }
        await wait(400);

        const links = (window.eveState?.links || [])
            .map(({ id, title, url, workspace, category }) => [id, title, url, workspace, category]).sort();
        const connections = (window.EveLibrary?.ConnectionsAPI?.getAll?.() || [])
            .map(({ id, linkId, workspace, categoryName, libraryEntryId }) => [
                id, linkId, workspace, categoryName, libraryEntryId
            ]).sort();
        const libraries = window.EveLibrary?.State?.getAllLibraries?.() || {};
        const libraryEntries = Object.entries(libraries).flatMap(([scope, bucket]) =>
            (bucket.entries || []).map(({ id, title }) => [scope, id, title])).sort();
        return { links, connections, libraryEntries };
    });
}

async function main() {
    fs.writeFileSync(LOG_FILE, '');
    const port = await getFreePort();
    const modularRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'eve-backup-restore-reload-store-'));
    let browser = null;
    let beforeReload = null;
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
        const seed = buildSeedPayload();

        await page.addInitScript((payload) => {
            if (sessionStorage.getItem('eve-backup-restore-reload-seeded') === '1') {
                return;
            }
            sessionStorage.setItem('eve-backup-restore-reload-seeded', '1');
            localStorage.setItem('eveV22Data', JSON.stringify(payload.links));
            localStorage.setItem('eveV22Config', JSON.stringify(payload.config));
            localStorage.setItem('eveV22BookmarkFolders', JSON.stringify(payload.bookmarkFolders));
            localStorage.setItem('eveLibraryData', JSON.stringify(payload.libraries));
            localStorage.setItem('eveLibraryConnections', JSON.stringify(payload.connections));
        }, seed);

        await page.goto(`http://localhost:${port}/EveOS.html`, {
            waitUntil: 'domcontentloaded',
            timeout: 120000
        });
        await waitForAppReady(page);
        await page.waitForTimeout(1500);

        const fixture = buildRestoreFixture();
        beforeReload = await applyRestoreAndPersist(page, fixture);
        await page.reload({ waitUntil: 'domcontentloaded', timeout: 120000 });
        await waitForAppReady(page);
        await page.waitForTimeout(1500);

        const afterReload = await readReloadedState(page);
        assert.deepEqual(afterReload.links, [
            ['restored-link', 'Same Title', 'https://example.com/restored', 'main', 'Reading'],
            ['restored-peer', 'Same Title', 'https://example.com/peer', 'main', 'Reference']
        ], 'Both same-title bookmarks must reload with the original URL and scope');
        assert.deepEqual(afterReload.connections, [
            ['conn-restored-link', 'restored-link', 'main', 'Reading', 'entry-restored-link'],
            ['conn-restored-peer', 'restored-peer', 'main', 'Reference', 'entry-restored-peer']
        ], 'Reload must not drop or cross-wire the two Library connections');
        assert.deepEqual(afterReload.libraryEntries, [
            ['main::Reading', 'entry-restored-link', 'Same Title'],
            ['main::Reference', 'entry-restored-peer', 'Same Title']
        ], 'Reload must preserve both independent same-title Library entries');

        console.log(`BACKUP_RESTORE_RELOAD_PERSISTENCE_BROWSER_SMOKE_OK ${JSON.stringify({
            beforeReload,
            afterReload
        })}`);
    } catch (error) {
        console.error(error && error.stack ? error.stack : String(error));
        if (beforeReload) {
            console.error(`--- BEFORE RELOAD ---\n${JSON.stringify(beforeReload, null, 2)}`);
        }
        console.error('--- SERVER STDOUT ---');
        console.error(serverStdout);
        console.error('--- SERVER STDERR ---');
        console.error(serverStderr);
        process.exitCode = 1;
    } finally {
        if (browser) {
            try {
                await browser.close();
            } catch (error) {
                logStep(`browserClose:error:${String(error)}`);
            }
        }
        server.kill('SIGTERM');
        await new Promise((resolve) => setTimeout(resolve, 500));
        if (!server.killed) server.kill('SIGKILL');
        fs.rmSync(modularRoot, { recursive: true, force: true });
    }
}

main();
