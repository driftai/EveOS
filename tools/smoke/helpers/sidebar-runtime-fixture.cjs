// Shared test-only runtime initialization; each smoke owns its own assertions.
const path = require('path');
const REPO_ROOT = path.resolve(__dirname, '..', '..', '..');
const repoPath = relativePath => path.join(REPO_ROOT, relativePath);

function buildDeepSidebarConfig(browser = true) {
    return {
        activeWorkspace: 'groupTop',
        viewMode: 'grid',
        sidebarExpanded: true,
        ...(browser ? { sidebarHidden: false } : {}),
        sidebarOrderMode: 'manual',
        sidebarManualOrder: {
            root: ['group:groupA', 'workspace:outside'],
            parents: {
                grand: ['workspace:deep']
            }
        },
        sidebarGroups: [
            {
                id: 'groupA',
                name: 'Group A',
                color: '#00d4ff',
                collapsed: false,
                hidden: false,
                parentWorkspaceId: ''
            }
        ],
        collapsedTabs: [],
        showHiddenSidebarGroups: false,
        showInactiveTabs: false,
        workspaces: [
            {
                id: 'groupTop',
                name: 'Group Top',
                icon: 'G',
                groupId: 'groupA',
                subTabs: [
                    {
                        id: 'child',
                        name: 'Child',
                        icon: 'C',
                        subTabs: [
                            {
                                id: 'grand',
                                name: 'Grand',
                                icon: 'N',
                                subTabs: [
                                    {
                                        id: 'deep',
                                        name: 'Deep',
                                        icon: 'D',
                                        subTabs: [
                                            { id: 'deepChild', name: 'Deep Child', icon: 'd', subTabs: [] }
                                        ]
                                    }
                                ]
                            }
                        ]
                    }
                ]
            },
            { id: 'nextGroupTop', name: 'Next Group Top', icon: 'N', groupId: 'groupA', subTabs: [] },
            { id: 'outside', name: 'Outside', icon: 'O', subTabs: [] }
        ]
    };
}

async function loadSidebarRuntime(page, config) {
    await page.setContent('<!doctype html><html><body><div id="sidebar"></div></body></html>');

    for (const cssPath of [
        'js/modules/ui/sidebar.base.css',
        'js/modules/ui/sidebar.tree.css'
    ]) {
        await page.addStyleTag({ path: repoPath(cssPath) });
    }

    await page.evaluate((config) => {
        window.config = config;
        window.links = [];
        window.bookmarkFolders = {};
        window.saveConfig = function () {};
        window.renderDashboard = function () {};
        window.switchWorkspace = function (id) { window.config.activeWorkspace = id; };
        window.openWorkspaceModal = function () {};
        window.showUnidexContextMenu = function () {};
        window.showWsContext = function () {};
        window.showWsPopout = function () {};
        window.hideWsPopout = function () {};
        window.showToast = function () {};
    }, config);

    for (const modulePath of [
        'js/modules/core/workspace-helpers.js',
        'js/modules/ui/sidebar-groups.shared.js',
        'js/modules/ui/sidebar-groups.order.js',
        'js/modules/ui/sidebar-groups.mutations.js',
        'js/modules/ui/sidebar-groups.js',
        'js/modules/ui/sidebar.runtime.view-state.js',
        'js/modules/ui/sidebar.runtime.shared.js',
        'js/modules/ui/sidebar.runtime.interactions.js',
        'js/modules/ui/sidebar.runtime.groups.js',
        'js/modules/ui/sidebar.runtime.workspace.pointer-drag.js',
        'js/modules/ui/sidebar.runtime.workspace.item.js',
        'js/modules/ui/sidebar.runtime.workspace.js',
        'js/modules/ui/sidebar.popout.js',
        'js/modules/ui/sidebar.scaffold.js',
        'js/modules/ui/sidebar.js'
    ]) {
        await page.addScriptTag({ path: repoPath(modulePath) });
    }
}

module.exports = { buildDeepSidebarConfig, loadSidebarRuntime };
