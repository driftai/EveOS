const { launchChromiumOrConnect } = require('./playwright-browser');
const { loadSidebarRuntime, buildDeepSidebarConfig } = require('./helpers/sidebar-runtime-fixture.cjs');

async function runSmoke(page) {
    return page.evaluate(async () => {
        window.EveSidebarGroups.ensureConfigDefaults(window.config);
        window.renderSidebar();
        await new Promise(resolve => requestAnimationFrame(resolve));

        const source = document.querySelector('.ws-node-wrapper[data-ws-id="deep"] > .ws-item');
        const groupHeader = document.querySelector('.ws-group-section[data-group-id="groupA"] > .ws-group-header');
        if (!source || !groupHeader) {
            return {
                ok: false,
                reason: 'Missing deep source or group header',
                sourceFound: !!source,
                groupHeaderFound: !!groupHeader
            };
        }
        if (typeof groupHeader.__eveSidebarApplyPointerDrop !== 'function') {
            return { ok: false, reason: 'Group header lacks pointer drop handler' };
        }

        const originalElementFromPoint = document.elementFromPoint.bind(document);
        document.elementFromPoint = function () { return groupHeader; };

        source.dispatchEvent(new PointerEvent('pointerdown', {
            bubbles: true,
            pointerId: 9,
            button: 0,
            clientX: 30,
            clientY: 220
        }));
        await new Promise(resolve => setTimeout(resolve, 380));
        source.dispatchEvent(new PointerEvent('pointermove', {
            bubbles: true,
            pointerId: 9,
            button: 0,
            clientX: 80,
            clientY: 120
        }));
        // Workspaces use pointer gestures, not native HTML drag. A delayed native
        // dragend from this row must not clear a live pointer ownership lease.
        source.dispatchEvent(new DragEvent('dragend', {bubbles:true, clientX:80, clientY:120}));
        const pointerStillOwned = window.EveSidebarRuntime._isDraggingWorkspace === true;
        source.dispatchEvent(new PointerEvent('pointerup', {
            bubbles: true,
            pointerId: 9,
            button: 0,
            clientX: 80,
            clientY: 120
        }));

        document.elementFromPoint = originalElementFromPoint;

        const helpers = window.EveWorkspaceHelpers;
        const groups = window.EveSidebarGroups;
        const deep = helpers.findById(window.config.workspaces, 'deep');
        const deepParent = helpers.findParent(window.config.workspaces, 'deep');
        const grand = helpers.findById(window.config.workspaces, 'grand');
        const groupRoots = groups.getGroupRoots('groupA', window.config).map(workspace => workspace.id);
        const rootOrder = window.config.workspaces.map(workspace => workspace.id);
        const staleGrandOrder = window.config.sidebarManualOrder.parents.grand || [];

        const result = {
            rootOrder,
            groupRoots,
            deepGroupId: deep ? deep.groupId || '' : '',
            deepParentId: deepParent ? deepParent.id || '' : '',
            grandChildren: grand && Array.isArray(grand.subTabs) ? grand.subTabs.map(workspace => workspace.id) : [],
            staleGrandOrder,
            pointerStillOwned,
            sourceDraggable: source.draggable,
            sourceHasPointerMove: typeof source.onpointermove === 'function',
            groupHeaderHasPointerDrop: typeof groupHeader.__eveSidebarApplyPointerDrop === 'function'
        };

        result.ok = rootOrder.join('|') === 'groupTop|nextGroupTop|deep|outside'
            && groupRoots.join('|') === 'groupTop|nextGroupTop|deep'
            && result.deepGroupId === 'groupA'
            && !result.deepParentId
            && result.grandChildren.length === 0
            && !staleGrandOrder.includes('workspace:deep')
            && result.pointerStillOwned
            && !result.sourceDraggable
            && result.sourceHasPointerMove
            && result.groupHeaderHasPointerDrop;

        return result;
    });
}

(async () => {
    const { browser } = await launchChromiumOrConnect({ headless: true });
    const page = await browser.newPage({ viewport: { width: 900, height: 900 } });

    try {
        await loadSidebarRuntime(page, buildDeepSidebarConfig());
        const result = await runSmoke(page);
        if (!result.ok) {
            throw new Error(`Sidebar deep pointer drag smoke failed: ${JSON.stringify(result, null, 2)}`);
        }
        console.log('SIDEBAR_DEEP_POINTER_DRAG_BROWSER_SMOKE_OK');
        console.log(JSON.stringify(result, null, 2));
    } finally {
        await browser.close();
    }
})().catch(error => {
    console.error(error && error.stack ? error.stack : error);
    process.exit(1);
});
