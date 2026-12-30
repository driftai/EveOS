const vm = require('vm');
const { readRepoModule: readModule, createDataTransferVmContext } = require('./helpers/data-transfer-vm-fixture.cjs');

function createContext() {
    const metrics = {
        downloads: [], folderCaptures: [],
        toasts: [],
        folderFallbackCalls: 0,
        groupFolderFallbackCalls: 0,
        backupLayerCalls: 0
    };

    const context = createDataTransferVmContext({
        elementsExtra: { groupBackupSelect: { value: 'grp-1' } },
        workspaces: [{ id: 'main', name: 'Main', icon: 'folder', groupId: 'grp-1' }],
        sidebarGroups: [{ id: 'grp-1', name: 'Alpha Group', color: '#00d4ff' }],
        toasts: metrics.toasts,
        urlApi: {
            createObjectURL() { return `blob:${metrics.downloads.length + 1}`; },
            revokeObjectURL() {}
        },
        createElement(tagName) {
            if (String(tagName || '').toLowerCase() !== 'a') return {};
            return {
                href: '',
                download: '',
                click() { metrics.downloads.push({ href: this.href, download: this.download }); }
            };
        },
        store: {
            captureState() {
                return {
                    metadata: { type: 'store' },
                    bookmarks: {
                        links: [{ id: 'bookmark-1' }],
                        config: {
                            activeWorkspace: 'main',
                            workspaces: [{ id: 'main', name: 'Main', icon: 'folder', groupId: 'grp-1' }],
                            sidebarGroups: [{ id: 'grp-1', name: 'Alpha Group', color: '#00d4ff' }]
                        }
                    },
                    library: { categories: {}, connections: [] },
                    knowledge: { scopedStorage: {} }
                };
            },
            captureWorkspace(workspaceId) {
                return { metadata: { type: 'workspace', workspaceId }, bookmarks: { links: [{ id: 'bookmark-1' }] }, library: { categories: {}, connections: [] } };
            },
            captureGroup(groupId) {
                return { metadata: { type: 'group', groupId, groupName: 'Alpha Group' }, bookmarks: { links: [{ id: 'bookmark-1' }] }, library: { categories: {}, connections: [] } };
            },
            captureCard(workspaceId, categoryName) {
                return { metadata: { type: 'card', workspaceId, categoryName }, bookmarks: { links: [{ id: 'bookmark-1' }] }, library: { categories: {}, connections: [] } };
            },
            captureFolder(workspaceId, categoryName, folderId) {
                metrics.folderCaptures.push([workspaceId, categoryName, folderId]);
                return { metadata: { type: 'folder', workspaceId, categoryName, folderId }, bookmarks: { links: [{ id: 'bookmark-1', folderId }] }, library: { categories: {}, connections: [] } };
            },
            captureBookmark(workspaceId, categoryName, linkId) {
                return { metadata: { type: 'bookmark', workspaceId, categoryName, bookmarkId: linkId }, bookmarks: { links: [{ id: linkId, title: 'Bookmark One', url: 'https://example.com' }] }, library: { categories: {}, connections: [] } };
            }
        },
        modularSync: {
            async backupLayer() { metrics.backupLayerCalls += 1; return { ok: true }; }
        },
        eveDataTransfer: {
            sharedReady: true,
            exportUtilsReady: true,
            exportFolderReady: true,
            importReady: true,
            importActionsReady: true,
            buildFullBackupJsonName() { return 'full.json'; },
            buildWorkspaceBackupJsonName() { return 'workspace.json'; },
            buildGroupBackupJsonName() { return 'group.json'; },
            buildCardBackupJsonName() { return 'card.json'; },
            buildFolderBackupJsonName() { return 'folder.json'; },
            buildBookmarkBackupJsonName() { return 'bookmark.json'; },
            async exportFullBackupAsFolder() { metrics.folderFallbackCalls += 1; return { ok: true }; },
            async exportWorkspaceFolderFallback() { metrics.folderFallbackCalls += 1; return { ok: true }; },
            async exportCardFolderFallback() { metrics.folderFallbackCalls += 1; return { ok: true }; },
            async exportFolderFolderFallback() { metrics.folderFallbackCalls += 1; return { ok: true }; },
            async exportGroupFolderFallback() { metrics.groupFolderFallbackCalls += 1; return { ok: true, tabs: 1, cards: 1, bookmarks: 1 }; },
            async requireLayerDestinationPath() { throw new Error('JSON-only routes should not request server destination paths'); },
            persistLayerDestinationPath() { throw new Error('JSON-only routes should not persist server destination paths'); }
        }
    });
    return { context, metrics };
}

async function main() {
    const { context, metrics } = createContext();

    vm.runInContext(
        readModule('js/modules/features/data-transfer/data-transfer.shared.core.js'),
        context,
        { filename: 'js/modules/features/data-transfer/data-transfer.shared.core.js' }
    );
    vm.runInContext(
        readModule('js/modules/features/data-transfer/data-transfer.export.js'),
        context,
        { filename: 'js/modules/features/data-transfer/data-transfer.export.js' }
    );
    vm.runInContext(
        readModule('js/modules/features/data-transfer/data-transfer.core.js'),
        context,
        { filename: 'js/modules/features/data-transfer/data-transfer.core.js' }
    );

    const requiredFns = [
        'exportDataJsonOnly',
        'exportWorkspaceBackupJsonOnly',
        'exportGroupBackupJsonOnly',
        'exportCardBackupJsonOnly',
        'exportFolderBackupJsonOnly',
        'exportBookmarkBackupJsonOnly',
        'exportGroupBackup'
    ];
    requiredFns.forEach((fnName) => {
        if (typeof context.window[fnName] !== 'function') {
            throw new Error(`${fnName} did not initialize`);
        }
    });

    context.window.exportDataJsonOnly();
    context.window.exportWorkspaceBackupJsonOnly();
    context.window.exportGroupBackupJsonOnly();
    context.window.exportCardBackupJsonOnly();
    context.window.exportFolderBackupJsonOnly();
    context.window.exportBookmarkBackupJsonOnly();

    if (metrics.downloads.length !== 6) {
        throw new Error(`Expected 6 JSON downloads, saw ${metrics.downloads.length}`);
    }
    const downloadNames = metrics.downloads.map((entry) => entry.download).join('|');
    if (downloadNames !== 'full.json|workspace.json|group.json|card.json|folder.json|bookmark.json') {
        throw new Error(`Unexpected JSON download names: ${downloadNames}`);
    }
    if (metrics.folderFallbackCalls !== 0 || metrics.groupFolderFallbackCalls !== 0 || metrics.backupLayerCalls !== 0) {
        throw new Error(`JSON-only routes should not hit folder/server backup paths: ${JSON.stringify(metrics)}`);
    }

    await context.window.exportGroupBackup();
    if (metrics.groupFolderFallbackCalls !== 1) {
        throw new Error(`Expected one group folder fallback call, saw ${metrics.groupFolderFallbackCalls}`);
    }
    if (metrics.downloads.length !== 6) {
        throw new Error('Successful group folder backup should not fall back to JSON download');
    }

    context.window.exportFolderBackupJsonOnly({ workspaceId:'elsewhere', categoryName:'Different', folderId:'selected' });
    if (metrics.folderCaptures.at(-1).join('|') !== 'elsewhere|Different|selected' || metrics.downloads.length !== 7) {
        throw new Error('Context folder export must use its explicit scope, not settings selections');
    }
    context.window.exportFolderBackupJsonOnly({ workspaceId:'elsewhere', categoryName:'Different' });
    if (metrics.downloads.length !== 7) throw new Error('Incomplete explicit scope must not export a different folder');
    console.log(`DATA_TRANSFER_JSON_ONLY_ROUTES_OK ${JSON.stringify({
        downloads: metrics.downloads.map((entry) => entry.download),
        groupFolderFallbackCalls: metrics.groupFolderFallbackCalls,
        toasts: metrics.toasts
    })}`);
}

main().catch((error) => {
    console.error(error && error.stack ? error.stack : String(error));
    process.exit(1);
});
