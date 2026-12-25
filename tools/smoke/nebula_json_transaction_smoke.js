const { createNebulaContext, loadNebulaJsonModules } = require('./helpers/nebula-json-fixture.cjs');

function assert(condition, message) {
    if (!condition) throw new Error(message);
}

function createContext() {
    const config = {
        activeWorkspace: 'main',
        workspaces: [{ id: 'main', name: 'Main', icon: 'home', subTabs: [] }],
        categoryOrderByWorkspace: {
            main: ['Reading', 'Archive']
        }
    };
    const links = [
        {
            id: 'b-root',
            title: 'Root Bookmark',
            url: 'https://example.test/root',
            workspace: 'main',
            category: 'Reading',
            notes: 'Old notes',
            identifiers: ['reading']
        },
        {
            id: 'b-folder',
            title: 'Folder Bookmark',
            url: 'https://example.test/folder',
            workspace: 'main',
            category: 'Reading',
            folderId: 'f_123'
        }
    ];
    const bookmarkFolders = {
        'main::Reading': {
            nodes: [{ id: 'f_123', name: 'Folder One', parentId: '' }]
        }
    };
    const ctx = createNebulaContext({
        config,
        links,
        bookmarkFolders,
        extraWindow: {
            EveOS: { SearchAdvanced: {} },
            getLiveLinks() { return links; },
            setLiveLinks(nextLinks) {
                links.splice(0, links.length, ...nextLinks);
                ctx.window.links = links;
                ctx.window.eveState.links = links;
                return links;
            }
        },
        extraGlobal: {
            renderDashboard() {},
            renderSidebar() {}
        }
    });
    return ctx;
}

function main() {
    const context = createContext();
    loadNebulaJsonModules(context);

    const linkApi = context.window.EveOS.NebulaJsonLink;
    const patchApi = context.window.EveOS.NebulaJsonPatch;
    const bookmarkLink = linkApi.createLink({ type: 'bookmark', workspaceId: 'main', categoryName: 'Reading', bookmarkId: 'b-root' });
    const cardLink = linkApi.createLink({ type: 'card', workspaceId: 'main', categoryName: 'Reading' });

    const tx = patchApi.buildTransaction([
        patchApi.buildPatch('reorder-card', cardLink, { order: 2 }, { source: 'smoke' }),
        patchApi.buildPatch('rename-bookmark', bookmarkLink, { title: 'Renamed Root' }, { source: 'smoke' }),
        patchApi.buildPatch('set-bookmark-url', bookmarkLink, { url: 'https://example.test/new-root' }, { source: 'smoke' }),
        patchApi.buildPatch('set-bookmark-notes', bookmarkLink, { notes: 'New notes' }, { source: 'smoke' }),
        patchApi.buildPatch('set-bookmark-identifiers', bookmarkLink, { identifiers: ['reading', 'favorite'] }, { source: 'smoke' }),
        patchApi.buildPatch('set-bookmark-folder', bookmarkLink, { folderId: 'f_123' }, { source: 'smoke' })
    ], { source: 'smoke-transaction' });

    const preview = patchApi.previewTransaction(tx);
    assert(preview.valid && preview.previews.length === 6, `Transaction preview should be valid: ${JSON.stringify(preview)}`);
    const result = patchApi.applyTransaction(tx, { persist: false, skipRender: true });
    assert(result.ok && result.applied, `Transaction should apply: ${JSON.stringify(result)}`);
    assert(context.window.config.categoryOrderByWorkspace.main.join('|') === 'Archive|Reading', 'Card order should update');
    assert(context.window.links[0].title === 'Renamed Root', 'Bookmark title should update');
    assert(context.window.links[0].url === 'https://example.test/new-root', 'Bookmark URL should update');
    assert(context.window.links[0].notes === 'New notes', 'Bookmark notes should update');
    assert(context.window.links[0].identifiers.join('|') === 'reading|favorite', 'Bookmark identifiers should update');
    assert(context.window.links[0].folderId === 'f_123', 'Bookmark folder should update');

    const movedLink = linkApi.createLink({ type: 'bookmark', workspaceId: 'main', categoryName: 'Reading', folderId: 'f_123', bookmarkId: 'b-root' });
    context.window.config.smartCardWeights = ['main::Reading'];
    const beforeRename = JSON.stringify([context.window.config, context.window.links, context.window.bookmarkFolders]);
    const renameTx = patchApi.buildTransaction([
        patchApi.buildPatch('rename-card', cardLink, { name: 'Renamed Reading' }, { source: 'smoke' }),
        patchApi.buildPatch('set-bookmark-url', movedLink, { url: 'https://example.test/stale-card' }, { source: 'smoke' })
    ]);
    const reverted = patchApi.applyTransaction(renameTx, { persist: false, skipRender: true });
    assert(!reverted.ok && reverted.rolledBack && JSON.stringify([context.window.config, context.window.links,
        context.window.bookmarkFolders]) === beforeRename, 'Rollback must restore renamed card settings, links and folders');

    const rollbackTx = patchApi.buildTransaction([
        patchApi.buildPatch('set-bookmark-folder', movedLink, { folderId: '' }, { source: 'smoke' }),
        patchApi.buildPatch('set-bookmark-url', movedLink, { url: 'https://example.test/should-rollback' }, { source: 'smoke' })
    ], { source: 'smoke-rollback' });
    const rollbackResult = patchApi.applyTransaction(rollbackTx, { persist: false, skipRender: true });
    assert(!rollbackResult.ok && rollbackResult.rolledBack, `Transaction should rollback on sequential mismatch: ${JSON.stringify(rollbackResult)}`);
    assert(context.window.links[0].folderId === 'f_123', 'Rollback should restore bookmark folder');
    assert(context.window.links[0].url === 'https://example.test/new-root', 'Rollback should restore bookmark URL');

    context.window.EveOS.SearchAdvanced.Navigation = {
        goToPath(result) {
            context.window.__lastGoToPath = result.path;
            return true;
        }
    };
    const actionResult = linkApi.executeAction('go-to-path', movedLink);
    assert(actionResult.ok && context.window.__lastGoToPath.linkId === 'b-root', 'Entity link action should route through navigation');

    console.log('NEBULA_JSON_TRANSACTION_SMOKE_OK');
}

main();
