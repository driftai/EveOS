const fs = require('fs');
const path = require('path');
const vm = require('vm');
const { ImportDirectoryHandle } = require('./helpers/import-directory-fixture.cjs');

const repoRoot = path.resolve(__dirname, '..', '..');

function readModule(relativePath) {
    return fs.readFileSync(path.join(repoRoot, relativePath), 'utf8');
}

function buildCardHandle() {
    const card = new ImportDirectoryHandle('renamed-card-folder');
    card.addJsonFile('card.json', {
        schema: 'eveos.card.v2',
        entityLink: 'eve://workspace/main/card/Reading%20List',
        entityId: 'Reading List',
        displayName: 'Reading List',
        bookmarkFolder: 'entries'
    });
    const entries = card.addDirectory('entries');
    entries.addJsonFile('root.json', {
        schema: 'eveos.bookmark.v1',
        entityLink: 'eve://workspace/main/card/Reading%20List/bookmark/b_root',
        displayName: 'Root Bookmark',
        bookmark: {
            title: 'Root Bookmark',
            url: 'https://example.test/root'
        }
    });

    const folders = card.addDirectory('folders');
    const folder = folders.addDirectory('renamed-folder-dir');
    folder.addJsonFile('folder.json', {
        schema: 'eveos.bookmark-folder.v1',
        entityLink: 'eve://workspace/main/card/Reading%20List/folder/f_1',
        displayName: 'Folder One'
    });
    const folderEntries = folder.addDirectory('entries');
    folderEntries.addJsonFile('folder-bookmark.json', {
        schema: 'eveos.bookmark.v1',
        entityLink: 'eve://workspace/main/card/Reading%20List/folder/f_1/bookmark/b_folder',
        displayName: 'Folder Bookmark',
        bookmark: {
            title: 'Folder Bookmark',
            url: 'https://example.test/folder'
        }
    });
    return card;
}

function createContext() {
    const context = {
        console,
        Date,
        JSON,
        Math,
        Object,
        Array,
        String,
        Number,
        Boolean,
        RegExp,
        Promise,
        decodeURIComponent,
        encodeURIComponent,
        document: {
            getElementById() {
                return null;
            }
        },
        window: {
            EveOS: {},
            eveState: {
                config: {
                    activeWorkspace: 'main',
                    workspaces: [{ id: 'main', name: 'Main', icon: 'folder', subTabs: [] }]
                },
                links: []
            },
            EveDataTransfer: {}
        }
    };
    context.window.window = context.window;
    context.window.document = context.document;
    context.globalThis = context;
    context.self = context.window;
    return vm.createContext(context);
}

async function main() {
    const context = createContext();
    [
        'js/modules/features/search-advanced/sa-nebula-json-link.shared.js',
        'js/modules/features/search-advanced/sa-nebula-json-link.runtime.js',
        'js/modules/features/search-advanced/sa-nebula-json-link.js',
        'js/modules/features/data-transfer/data-transfer.shared.core.js',
        'js/modules/features/data-transfer/data-transfer.shared.restore.js',
        'js/modules/features/data-transfer/data-transfer.shared.remap.js',
        'js/modules/features/data-transfer/data-transfer.shared.js',
        'js/modules/features/data-transfer/data-transfer.export.naming.js',
        'js/modules/features/data-transfer/data-transfer.export.library.js',
        'js/modules/features/data-transfer/data-transfer.export.utils.js',
        'js/modules/features/data-transfer/data-transfer.folder-import.state.infer.js',
        'js/modules/features/data-transfer/data-transfer.folder-import.state.build.js',
        'js/modules/features/data-transfer/data-transfer.folder-import.state.js',
        'js/modules/features/data-transfer/data-transfer.folder-import.fs.js',
        'js/modules/features/data-transfer/data-transfer.folder-import.parse.handles.js'
    ].forEach((relativePath) => {
        vm.runInContext(readModule(relativePath), context, { filename: relativePath });
    });

    const parsed = await context.window.EveDataTransfer.parseCardFolderHandle(buildCardHandle(), {});
    if (parsed.workspaceId !== 'main' || parsed.categoryName !== 'Reading List') {
        throw new Error(`Card entity metadata not applied: ${JSON.stringify(parsed)}`);
    }
    const folders = parsed.folderTree.nodes.map(({ id, entityLink, name, parentId }) => ({ id, entityLink, name, parentId }));
    const expectedFolders = [
        { id: 'f_1', entityLink: 'eve://workspace/main/card/Reading%20List/folder/f_1', name: 'Folder One', parentId: null }
    ];
    if (JSON.stringify(folders) !== JSON.stringify(expectedFolders)) {
        throw new Error(`Folder entity metadata not preserved exactly: ${JSON.stringify(folders)}`);
    }
    const actualLinks = parsed.links.map(({ id, title, url, folderId, workspace, category }) =>
        ({ id, title, url, folderId: folderId || '', workspace, category })).sort((a, b) => String(a.id).localeCompare(String(b.id)));
    const expectedLinks = [
        { id: 'b_folder', title: 'Folder Bookmark', url: 'https://example.test/folder', folderId: 'f_1', workspace: 'main', category: 'Reading List' },
        { id: 'b_root', title: 'Root Bookmark', url: 'https://example.test/root', folderId: '', workspace: 'main', category: 'Reading List' }
    ];
    if (JSON.stringify(actualLinks) !== JSON.stringify(expectedLinks)) {
        throw new Error(`Bookmark identities and folder placement not preserved exactly: ${JSON.stringify(actualLinks)}`);
    }

    console.log('NEBULA_FOLDER_IMPORT_ENTITY_LINKS_SMOKE_OK');
}

main().catch((error) => {
    console.error(error && error.stack ? error.stack : String(error));
    process.exit(1);
});
