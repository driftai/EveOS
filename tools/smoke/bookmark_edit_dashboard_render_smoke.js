const path = require('path');
const { chromium } = require('playwright');

const REPO_ROOT = path.resolve(__dirname, '..', '..');
const FILE_URL = 'file:///' + path.join(REPO_ROOT, 'EveOS.html').replace(/\\/g, '/');

async function waitForApp(page) {
    await page.waitForFunction(() => (
        typeof window.renderDashboard === 'function'
        && typeof window.openEdit === 'function'
        && typeof window.saveLink === 'function'
        && typeof window.saveData === 'function'
        && !!window.EveLinkForm?.ready
        && !!window.eveState
        && window.__eveCoreDataLoaded === true
        && !window.__eveCoreStartupHold
    ), undefined, { timeout: 180000 });
}

async function waitForCards(page, editedTitle) {
    await page.waitForFunction((title) => {
        const grid = document.getElementById('dashboard-grid');
        return !window._eveDashRenderPending
            && grid?.querySelector('[data-link-id="edit-me"]')?.textContent.includes(title)
            && grid?.querySelector('[data-link-id="stay"]')?.textContent.includes('Stay Here');
    }, editedTitle, { timeout: 15000 });
}

async function main() {
    const browser = await chromium.launch({ headless: true });
    const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    const pageErrors = [];
    page.on('pageerror', (error) => {
        pageErrors.push(error && error.message ? error.message : String(error));
    });

    try {
        await page.goto(FILE_URL, { waitUntil: 'load', timeout: 180000 });
        await waitForApp(page);
        await page.evaluate(() => {
            const testConfig = Object.assign({}, window.eveState.config || {}, {
                activeWorkspace: 'main',
                viewMode: 'grid',
                showInactiveTabs: true,
                workspaces: [{ id: 'main', name: 'Main', icon: 'home', subTabs: [] }],
                categoryOrder: ['Alpha', 'Beta'],
                categoryOrderByWorkspace: { main: ['Alpha', 'Beta'] },
                hideStats: [],
                collapsedTabs: [],
                sidebarGroups: [],
                sidebarManualOrder: { root: [], parents: {} }
            });
            const testLinks = [
                {
                    id: 'edit-me',
                    title: 'Old Title',
                    url: 'https://old.example/one',
                    category: 'Alpha',
                    workspace: 'main',
                    done: false,
                    priority: '',
                    sources: []
                },
                {
                    id: 'stay',
                    title: 'Stay Here',
                    url: 'https://example.com/stay',
                    category: 'Beta',
                    workspace: 'main',
                    done: false,
                    priority: '',
                    sources: []
                }
            ];

            window.config = config = testConfig;
            window.links = links = testLinks;
            window.bookmarkFolders = bookmarkFolders = {};
            window.eveState.config = testConfig;
            window.eveState.links = testLinks;
            window.eveState.bookmarkFolders = {};
            window.currentCategoryCtx = 'Alpha';
            window.focusCategory = 'Alpha';

            window.renderDashboard();
        });
        await waitForCards(page, 'Old Title');

        await page.evaluate(() => {
            window.openEdit('edit-me');
            const editId = document.getElementById('editId')?.value || '';
            if (editId !== 'edit-me') {
                throw new Error(`Expected edit modal for edit-me, saw ${editId || '(empty)'}`);
            }

            document.getElementById('newTitle').value = 'New Title';
            document.getElementById('newUrl').value = 'https://new.example/two';
            window.saveLink();
        });
        // The normal save is debounced and rendering is scheduled asynchronously.
        // Wait for observable behavior instead of assuming either finishes in 1.2s.
        await waitForCards(page, 'New Title');

        const result = await page.evaluate(() => {
            const grid = document.getElementById('dashboard-grid');
            const editedLink = window.links.find(item => String(item.id) === 'edit-me') || null;
            return {
                gridChildren: grid ? grid.children.length : -1,
                gridText: grid ? grid.textContent : '',
                modalDisplay: document.getElementById('addModal')?.style.display || '',
                renderPending: !!window._eveDashRenderPending,
                editedLink: editedLink ? JSON.parse(JSON.stringify(editedLink)) : null
            };
        });

        if (pageErrors.length) {
            throw new Error(`Page errors after bookmark edit: ${pageErrors.join(' | ')}`);
        }
        if (result.gridChildren < 2) {
            throw new Error(`Expected dashboard cards to render after edit, saw ${result.gridChildren}`);
        }
        if (!result.gridText.includes('New Title') || !result.gridText.includes('Stay Here')) {
            throw new Error(`Expected edited and sibling cards to render, saw ${JSON.stringify(result)}`);
        }
        if (!result.editedLink || result.editedLink.title !== 'New Title') {
            throw new Error(`Expected edited link title to persist, saw ${JSON.stringify(result.editedLink)}`);
        }
        if (result.editedLink.url !== 'https://new.example/two') {
            throw new Error(`Expected edited link URL to persist, saw ${JSON.stringify(result.editedLink)}`);
        }
        if (result.modalDisplay !== 'none') {
            throw new Error(`Expected bookmark edit modal to close after save, saw ${result.modalDisplay}`);
        }
        if (result.renderPending) {
            throw new Error('Expected dashboard render queue to settle after bookmark edit');
        }

        console.log('BOOKMARK_EDIT_DASHBOARD_RENDER_SMOKE_OK ' + JSON.stringify(result));
    } finally {
        await browser.close();
    }
}

main().catch((error) => {
    console.error(error && error.stack ? error.stack : error);
    process.exit(1);
});
