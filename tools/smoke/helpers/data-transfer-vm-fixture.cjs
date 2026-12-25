'use strict';
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const REPO_ROOT = path.resolve(__dirname, '..', '..', '..');

function readRepoModule(relativePath) {
    return fs.readFileSync(path.join(REPO_ROOT, relativePath), 'utf8');
}

function createDataTransferVmContext({
    elementsExtra = {},
    workspaces = [{ id: 'main', name: 'Main', icon: 'folder' }],
    sidebarGroups = null,
    urlApi = {},
    createElement = () => ({}),
    extraGlobals = {},
    extraWindow = {},
    store = {},
    modularSync = {},
    eveDataTransfer = {},
    toasts = []
}) {
    const elements = {
        tabBackupSelect: { value: 'main' },
        cardBackupWorkspaceSelect: { value: 'main' },
        cardBackupCategorySelect: { value: 'Alpha' },
        bookmarkBackupWorkspaceSelect: { value: 'main' },
        bookmarkBackupCategorySelect: { value: 'Alpha' },
        bookmarkBackupLocationSelect: { value: 'root' },
        bookmarkBackupLinkSelect: { value: 'bookmark-1' },
        folderBackupWorkspaceSelect: { value: 'main' },
        folderBackupCategorySelect: { value: 'Alpha' },
        folderBackupFolderSelect: { value: 'folder-1' },
        modularLayerPathInput: { value: '' },
        ...elementsExtra
    };

    const config = {
        activeWorkspace: 'main',
        workspaces,
        ...(sidebarGroups ? { sidebarGroups } : {})
    };

    const context = {
        console, Date, JSON, Math, Object, Array, String, Number, Boolean, RegExp, Promise, Blob,
        setTimeout, clearTimeout,
        URL: urlApi,
        showToast(message, type) {
            toasts.push([String(message || ''), String(type || '')]);
        },
        document: {
            getElementById(id) { return elements[id] || null; },
            createElement
        },
        ...extraGlobals,
        window: {
            location: { protocol: 'file:', hostname: '' },
            eveState: {
                config,
                links: [{
                    id: 'bookmark-1',
                    workspace: 'main',
                    category: 'Alpha',
                    title: 'Bookmark One',
                    url: 'https://example.com',
                    folderId: ''
                }],
                bookmarkFolders: {
                    'main::Alpha': [{ id: 'folder-1', name: 'Folder One', parentId: '' }]
                }
            },
            EveLibrary: {
                State: {
                    getBookmarkFolderNodes(categoryName, workspaceId) {
                        if (String(workspaceId) !== 'main' || String(categoryName) !== 'Alpha') return [];
                        return [{ id: 'folder-1', name: 'Folder One', parentId: '' }];
                    }
                }
            },
            EveDataStore: { Store: store, ModularSync: modularSync },
            EveDataTransfer: eveDataTransfer,
            ...extraWindow
        }
    };
    context.window.window = context.window;
    context.window.document = context.document;
    context.globalThis = context;
    context.self = context.window;
    return vm.createContext(context);
}

function runRepoModules(context, relativePaths) {
    for (const rel of relativePaths) {
        vm.runInContext(readRepoModule(rel), context, { filename: rel });
    }
}

module.exports = { REPO_ROOT, readRepoModule, createDataTransferVmContext, runRepoModules };
