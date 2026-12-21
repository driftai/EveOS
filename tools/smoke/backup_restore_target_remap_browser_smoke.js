const fs = require('fs');
const path = require('path');
const os = require('os');
const { spawn } = require('child_process');
const { chromium, getFreePort, waitForStatus } = require('./playwright-browser');

const REPO_ROOT = path.resolve(__dirname, '..', '..');

const LOG_FILE = path.join(os.tmpdir(), 'eve-backup-restore-target-remap-browser-smoke.log');

function logStep(message) {
    fs.appendFileSync(LOG_FILE, `[${new Date().toISOString()}] ${message}\n`);
}

function buildSeedPayload() {
    return {
        links: [
            { id: 'main-root', title: 'Main Root', url: 'https://example.com/main-root', workspace: 'main', category: 'Reading' },
            { id: 'main-folder-root', title: 'Main Folder Root', url: 'https://example.com/main-folder-root', workspace: 'main', category: 'Reading', folderId: 'f-a' },
            { id: 'main-folder-child', title: 'Main Folder Child', url: 'https://example.com/main-folder-child', workspace: 'main', category: 'Reading', folderId: 'f-b' },
            { id: 'target-root', title: 'Target Root', url: 'https://example.com/target-root', workspace: 'targetspace', category: 'Target' },
            { id: 'target-folder-old', title: 'Target Folder Old', url: 'https://example.com/target-folder-old', workspace: 'targetspace', category: 'Target', folderId: 'f-target' },
            { id: 'target-other', title: 'Target Other', url: 'https://example.com/target-other', workspace: 'targetspace', category: 'Target', folderId: 'f-else' }
        ],
        bookmarkFolders: {
            'main::Reading': {
                nodes: [
                    { id: 'f-a', parentId: null, name: 'Source Root', order: 1 },
                    { id: 'f-b', parentId: 'f-a', name: 'Source Child', order: 1 }
                ]
            },
            'targetspace::Target': {
                nodes: [
                    { id: 'f-target', parentId: null, name: 'Target Root', order: 1 },
                    { id: 'f-else', parentId: null, name: 'Keep Root', order: 2 }
                ]
            }
        },
        config: {
            activeWorkspace: 'main',
            workspaces: [
                { id: 'main', name: 'Main', icon: 'folder', subTabs: [] },
                { id: 'targetspace', name: 'Target Space', icon: 'folder', subTabs: [] }
            ]
        },
        libraries: {
            'main::Reading': {
                dataType: 'graphicNovels',
                folderView: { root: 'all', chain: [], expanded: false },
                entries: [
                    { id: 'entry-main-root', title: 'Entry Main Root' },
                    { id: 'entry-main-folder-root', title: 'Entry Main Folder Root' },
                    { id: 'entry-main-folder-child', title: 'Entry Main Folder Child' }
                ]
            },
            'targetspace::Target': {
                dataType: 'graphicNovels',
                folderView: { root: 'all', chain: [], expanded: false },
                entries: [
                    { id: 'entry-target-root', title: 'Entry Target Root' },
                    { id: 'entry-target-folder-old', title: 'Entry Target Folder Old' },
                    { id: 'entry-target-other', title: 'Entry Target Other' }
                ]
            }
        },
        connections: [
            { id: 'conn-main-root', linkId: 'main-root', workspace: 'main', categoryName: 'Reading', libraryEntryId: 'entry-main-root' },
            { id: 'conn-main-folder-root', linkId: 'main-folder-root', workspace: 'main', categoryName: 'Reading', libraryEntryId: 'entry-main-folder-root' },
            { id: 'conn-main-folder-child', linkId: 'main-folder-child', workspace: 'main', categoryName: 'Reading', libraryEntryId: 'entry-main-folder-child' },
            { id: 'conn-target-root', linkId: 'target-root', workspace: 'targetspace', categoryName: 'Target', libraryEntryId: 'entry-target-root' },
            { id: 'conn-target-folder-old', linkId: 'target-folder-old', workspace: 'targetspace', categoryName: 'Target', libraryEntryId: 'entry-target-folder-old' },
            { id: 'conn-target-other', linkId: 'target-other', workspace: 'targetspace', categoryName: 'Target', libraryEntryId: 'entry-target-other' }
        ]
    };
}

async function runBrowserSmoke(page) {
    return page.evaluate(async () => {
        const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
        const normalize = (value) => JSON.parse(JSON.stringify(value));

        if (typeof window.loadData === 'function') {
            window.loadData();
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
        const LibraryState = window.EveLibrary?.State;
        if (
            !Store?.captureState
            || !Store?.applyState
            || !Store?.captureWorkspace
            || !Store?.captureCard
            || !Store?.captureFolder
            || !Store?.applyWorkspaceState
            || !Store?.applyCardState
            || !Store?.applyFolderState
            || !Transfer?.remapWorkspaceStateForRestore
            || !Transfer?.remapCardStateForRestore
            || !Transfer?.remapFolderStateForRestore
            || !LibraryState?.getAllLibraries
        ) {
            throw new Error('Required store or transfer helpers are unavailable');
        }

        const sourceKnowledge = { liveResults: false, hybridResults: true, ttlMs: 86400000 };
        const targetKnowledge = { liveResults: true, hybridResults: false, ttlMs: 3600000 };
        localStorage.setItem('reading_apiSearchPrefs', JSON.stringify(sourceKnowledge));
        localStorage.setItem('imported_reading_apiSearchPrefs', JSON.stringify(targetKnowledge));
        localStorage.setItem('target_apiSearchPrefs', JSON.stringify(targetKnowledge));
        const initialState = normalize(Store.captureState());
        const resetState = () => {
            const resetOk = Store.applyState(normalize(initialState));
            if (!resetOk) throw new Error('Failed to reset initial state');
        };

        const readRestoreState = () => {
            const state = Store.captureState();
            return JSON.stringify({ bookmarks: state.bookmarks, library: state.library });
        };
        const assertCollisionRejected = (label, apply) => {
            const before = readRestoreState();
            let error;
            try {
                apply();
            } catch (caught) {
                error = caught;
            }
            if (!error?.message.includes('duplicate a bookmark ID') || readRestoreState() !== before) {
                throw new Error(label + ' restore must reject a bookmark ID collision without changing existing data');
            }
        };
        const externalBackup = (state) => {
            const copy = normalize(state);
            for (const link of copy.bookmarks.links) link.id = 'external-' + link.id;
            for (const bucket of Object.values(copy.library.categories || {})) {
                for (const entry of bucket.entries || []) entry.id = 'external-' + entry.id;
            }
            for (const conn of copy.library.connections || []) {
                conn.id = 'external-' + conn.id;
                conn.linkId = 'external-' + conn.linkId;
                conn.libraryEntryId = 'external-' + conn.libraryEntryId;
            }
            return copy;
        };

        const workspaceBackup = normalize(Store.captureWorkspace('main'));
        const remappedWorkspace = Transfer.remapWorkspaceStateForRestore(workspaceBackup, 'targetspace');
        assertCollisionRejected('Workspace', () => Store.applyWorkspaceState(remappedWorkspace));
        if (!Store.applyWorkspaceState(workspaceBackup) || !Store.applyWorkspaceState(externalBackup(remappedWorkspace))) {
            throw new Error('Workspace restore must allow same-scope or disjoint IDs');
        }
        const workspaceLinks = (window.eveState?.links || [])
            .filter((link) => link.workspace === 'targetspace' && link.category === 'Reading')
            .map((link) => String(link.id))
            .sort();
        const workspaceLibraries = Object.keys(LibraryState.getAllLibraries() || {}).sort();
        if (workspaceLinks.join('|') !== ['external-main-folder-child', 'external-main-folder-root', 'external-main-root'].join('|')) {
            throw new Error(`Workspace remap failed: ${workspaceLinks.join('|')}`);
        }
        if (!workspaceLibraries.includes('targetspace::Reading')) {
            throw new Error(`Workspace library remap missing targetspace::Reading: ${workspaceLibraries.join('|')}`);
        }

        resetState();

        const cardBackup = normalize(Store.captureCard('main', 'Reading'));
        const remappedCard = Transfer.remapCardStateForRestore(cardBackup, {
            workspaceId: 'targetspace',
            categoryName: 'Imported Reading',
            createUniqueCategory: false
        });
        assertCollisionRejected('Card', () => Store.applyCardState(remappedCard));

        if (!Store.applyCardState(cardBackup)) {
            throw new Error('Restoring back to the original card must keep its bookmark IDs');
        }
        const sameScopeIds = window.eveState.links.filter((link) => link.workspace === 'main' && link.category === 'Reading')
            .map((link) => String(link.id)).sort();
        if (sameScopeIds.join('|') !== ['main-folder-child', 'main-folder-root', 'main-root'].join('|')) {
            throw new Error('Same-card restore changed original bookmark IDs: ' + sameScopeIds.join('|'));
        }
        if (!Store.applyCardState(externalBackup(remappedCard))) {
            throw new Error('A card backup with disjoint IDs should still restore to another card');
        }
        const cardLinks = (window.eveState?.links || [])
            .filter((link) => link.workspace === 'targetspace' && link.category === 'Imported Reading')
            .map((link) => String(link.id))
            .sort();
        const cardTreeNodes = (((window.eveState?.bookmarkFolders || {})['targetspace::Imported Reading'] || {}).nodes || [])
            .map((node) => String(node.id))
            .sort();
        if (cardLinks.join('|') !== ['external-main-folder-child', 'external-main-folder-root', 'external-main-root'].join('|')) {
            throw new Error(`Card remap failed: ${cardLinks.join('|')}`);
        }
        if (cardTreeNodes.join('|') !== ['f-a', 'f-b'].join('|')) {
            throw new Error(`Card folder tree remap failed: ${cardTreeNodes.join('|')}`);
        }

        const assertRestoredKnowledge = (targetContext, label) => {
            const { scopedStorage } = Store.captureState().knowledge;
            const expected = JSON.stringify(sourceKnowledge);
            if (JSON.stringify(scopedStorage.reading?.apiSearchPrefs) !== expected
                || JSON.stringify(scopedStorage[targetContext]?.apiSearchPrefs) !== expected) {
                throw new Error(label + ' restore must copy the source Knowledge preferences to the target category without changing the source');
            }
        };
        assertRestoredKnowledge('imported_reading', 'Card');
        resetState();

        const folderBackup = normalize(Store.captureFolder('main', 'Reading', 'f-a'));
        const remappedFolder = Transfer.remapFolderStateForRestore(folderBackup, {
            workspaceId: 'targetspace',
            categoryName: 'Target',
            folderId: 'f-target'
        });
        assertCollisionRejected('Folder', () => Store.applyFolderState(remappedFolder));
        if (!Store.applyFolderState(folderBackup) || !Store.applyFolderState(externalBackup(remappedFolder))) {
            throw new Error('Folder restore must allow same-scope or disjoint IDs');
        }
        assertRestoredKnowledge('target', 'Folder');
        const sourceFolderIds = window.eveState.links.filter((link) => link.workspace === 'main' && link.category === 'Reading')
            .map((link) => String(link.id)).sort();
        if (sourceFolderIds.join('|') !== ['main-folder-child', 'main-folder-root', 'main-root'].join('|')) {
            throw new Error('Folder restore removed bookmarks from the source card: ' + sourceFolderIds.join('|'));
        }
        const targetLinks = (window.eveState?.links || [])
            .filter((link) => link.workspace === 'targetspace' && link.category === 'Target')
            .map((link) => ({
                id: String(link.id),
                folderId: String(link.folderId || '')
            }))
            .sort((a, b) => a.id.localeCompare(b.id));
        const targetTreeNodes = (((window.eveState?.bookmarkFolders || {})['targetspace::Target'] || {}).nodes || [])
            .map((node) => ({
                id: String(node.id),
                parentId: String(node.parentId || '')
            }))
            .sort((a, b) => a.id.localeCompare(b.id));

        const linkIds = targetLinks.map((link) => link.id).sort();
        if (linkIds.join('|') !== ['external-main-folder-child', 'external-main-folder-root', 'target-other', 'target-root'].join('|')) {
            throw new Error(`Folder remap link set failed: ${JSON.stringify(targetLinks)}`);
        }
        const importedRootLink = targetLinks.find((link) => link.id === 'external-main-folder-root');
        const importedChildLink = targetLinks.find((link) => link.id === 'external-main-folder-child');
        if (!importedRootLink || importedRootLink.folderId !== 'f-target') {
            throw new Error(`Folder remap root link failed: ${JSON.stringify(targetLinks)}`);
        }
        if (!importedChildLink || importedChildLink.folderId !== 'f-b') {
            throw new Error(`Folder remap child link failed: ${JSON.stringify(targetLinks)}`);
        }
        if (targetLinks.some((link) => link.folderId === 'f-a')) {
            throw new Error(`Folder remap leaked source root folder id: ${JSON.stringify(targetLinks)}`);
        }
        if (!targetTreeNodes.some((node) => node.id === 'f-target' && node.parentId === '')) {
            throw new Error(`Folder remap missing target root node: ${JSON.stringify(targetTreeNodes)}`);
        }
        if (!targetTreeNodes.some((node) => node.id === 'f-b' && node.parentId === 'f-target')) {
            throw new Error(`Folder remap missing child node under target root: ${JSON.stringify(targetTreeNodes)}`);
        }
        if (targetTreeNodes.some((node) => node.id === 'f-a')) {
            throw new Error(`Folder remap leaked source root node id: ${JSON.stringify(targetTreeNodes)}`);
        }

        return {
            workspaceLinks,
            cardLinks,
            folderLinks: targetLinks,
            folderTreeNodes: targetTreeNodes
        };
    });
}

async function main() {
    fs.writeFileSync(LOG_FILE, '');
    const port = await getFreePort();
    const modularRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'eve-backup-restore-remap-store-'));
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
        const seed = buildSeedPayload();

        await page.addInitScript((payload) => {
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
        await page.waitForFunction(() => (
            !!window.EveDataStore?.Store?.captureState
            && !!window.EveDataStore?.Store?.captureWorkspace
            && !!window.EveDataStore?.Store?.captureCard
            && !!window.EveDataStore?.Store?.captureFolder
            && !!window.EveDataStore?.Store?.applyState
            && !!window.EveDataStore?.Store?.applyWorkspaceState
            && !!window.EveDataStore?.Store?.applyCardState
            && !!window.EveDataStore?.Store?.applyFolderState
            && !!window.EveDataTransfer?.remapWorkspaceStateForRestore
            && !!window.EveDataTransfer?.remapCardStateForRestore
            && !!window.EveDataTransfer?.remapFolderStateForRestore
            && !!window.EveLibrary?.State?.getAllLibraries
            && typeof window.loadData === 'function'
        ), undefined, { timeout: 180000 });
        await page.waitForTimeout(1500);

        const result = await runBrowserSmoke(page);
        console.log(`BACKUP_RESTORE_TARGET_REMAP_BROWSER_SMOKE_OK ${JSON.stringify(result)}`);
    } catch (error) {
        console.error(error && error.stack ? error.stack : String(error));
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
