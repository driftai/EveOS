const path = require('path');
const { launchChromiumOrConnect, waitForEveCoreHydrated } = require('./playwright-browser');

const REPO_ROOT = path.resolve(__dirname, '..', '..');
const FILE_URL = 'file:///' + path.join(REPO_ROOT, 'EveOS.html').replace(/\\/g, '/');

async function waitForApp(page) {
    await page.waitForFunction(() => (
        typeof window.openAddModal === 'function'
        && typeof window.openEdit === 'function'
        && typeof window.saveLink === 'function'
        && typeof window.addBookmarkCoverImageCandidate === 'function'
        && typeof window.setBookmarkFixedCoverImage === 'function'
        && !!window.EveLinkForm?.ready
    ), undefined, { timeout: 180000 });
}

async function main() {
    const { browser } = await launchChromiumOrConnect({ headless: true });
    const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });

    try {
        await page.goto(FILE_URL, { waitUntil: 'load', timeout: 180000 });
        await waitForEveCoreHydrated(page);
        await waitForApp(page);
        await page.waitForFunction(() => typeof window.EveLibrary?.BulkAutoModules?.createTextUtils === 'function');
        const languages = await page.evaluate(() => {
            const bulk = window.EveLibrary.BulkAutoModules.createTextUtils();
            return ['', ' jp ', 'HK', 'zh', 'xyz', '  Portuguese (Brazil)  '].map((value) => [
                window.EveLinkForm.normalizeLanguageFromCountryCode(value),
                bulk.normalizeLanguageFromCountryCode(value)
            ]);
        });
        const expected = ['', 'Japanese', 'Chinese (Traditional)', 'Chinese', 'XYZ', 'Portuguese (Brazil)'];
        if (languages.some(([linkForm, bulk], index) => linkForm !== expected[index] || bulk !== expected[index])) {
            throw new Error('Link form and Bulk Auto language metadata changed: ' + JSON.stringify(languages));
        }


        const result = await page.evaluate(() => {
            const originalSaveData = window.saveData;
            const originalShowToast = window.showToast;
            const originalCloseModals = window.closeModals;
            const toasts = [];
            let saveCalls = 0;
            let lastSaveOptions = null;

            window.links = links = [];
            window.config = config = Object.assign({}, window.config || {}, {
                activeWorkspace: 'main'
            });
            if (window.eveState) {
                window.eveState.links = links;
                window.eveState.config = config;
            }

            window.saveData = function (options) {
                lastSaveOptions = options;
                saveCalls += 1;
            };
            window.showToast = function (message, type) {
                toasts.push({ message, type });
            };
            window.closeModals = function () {
                const modal = document.getElementById('addModal');
                if (modal) modal.style.display = 'none';
            };

            try {
                window.openAddModal('Alpha');

                document.getElementById('newTitle').value = 'Example Title';
                document.getElementById('newUrl').value = 'https://example.com/watch/1';
                document.getElementById('newCategory').value = 'Alpha';
                document.getElementById('newCoverImage').value = 'https://example.com/images/primary.jpg';
                document.getElementById('newCoverImageCandidate').value = 'https://example.com/images/alt.jpg';
                window.addBookmarkCoverImageCandidate();
                window.setBookmarkFixedCoverImage(0);
                window.saveLink();

                if (!Array.isArray(window.links) || !window.links.length) {
                    throw new Error('Link was not saved');
                }

                const saved = JSON.parse(JSON.stringify(window.links[0]));
                window.openEdit(saved.id);
                const modal = document.getElementById('addModal');
                const modalInner = modal?.querySelector('.modal');
                if (!modal || !modalInner || modal.style.display !== 'flex') {
                    throw new Error('Edit modal was not open before overlay assertions');
                }

                modalInner.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
                const displayAfterInsideClick = modal.style.display;

                modal.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, cancelable: true }));
                modal.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
                const displayAfterOverlayClick = modal.style.display;

                const initial = {
                    saveCalls,
                    saved,
                    modalTitle: document.getElementById('modalTitle')?.innerText || '',
                    editTitle: document.getElementById('newTitle')?.value || '',
                    editUrl: document.getElementById('newUrl')?.value || '',
                    editCategory: document.getElementById('newCategory')?.value || '',
                    editCover: document.getElementById('newCoverImage')?.value || '',
                    editCoverImages: document.getElementById('newCoverImages')?.value || '',
                    editFixedCover: document.getElementById('newFixedCoverImage')?.value || '',
                    displayAfterInsideClick,
                    displayAfterOverlayClick,
                    lastToast: toasts[toasts.length - 1] || null
                };

                // Exercise the actual edit commit, not only opening its form.
                window.openEdit(saved.id);
                document.getElementById('newTitle').value = 'Edited title';
                document.getElementById('newCategory').value = 'Beta';
                window.saveLink();
                const edited = { link: JSON.parse(JSON.stringify(window.getLiveLinks?.()[0] || window.links[0])),
                    saveCalls, meta: lastSaveOptions?.meta };
                // The record can be removed by another ordinary action while its edit is open.
                window.openEdit(saved.id);
                if (typeof window.setLiveLinks === 'function') window.setLiveLinks([]);
                else {
                    window.links = links = [];
                    if (window.eveState) window.eveState.links = links;
                }
                document.getElementById('newTitle').value = 'Unsaved edit';
                window.saveLink();
                return { ...initial, edited, stale: {
                    saveCalls, display: modal.style.display,
                    title: document.getElementById('newTitle').value,
                    toast: toasts[toasts.length - 1] || null
                } };
            } finally {
                window.saveData = originalSaveData;
                window.showToast = originalShowToast;
                window.closeModals = originalCloseModals;
            }
        });

        if (result.saveCalls !== 1) {
            throw new Error(`Expected one saveData call, saw ${result.saveCalls}`);
        }
        if (result.saved.title !== 'Example Title') {
            throw new Error(`Expected saved title to persist, saw ${result.saved.title}`);
        }
        if (result.saved.url !== 'https://example.com/watch/1') {
            throw new Error(`Expected saved URL to persist, saw ${result.saved.url}`);
        }
        if (result.saved.category !== 'Alpha') {
            throw new Error(`Expected saved category Alpha, saw ${result.saved.category}`);
        }
        if (result.saved.coverImage !== 'https://example.com/images/primary.jpg') {
            throw new Error(`Expected primary cover to persist, saw ${result.saved.coverImage}`);
        }
        if (!Array.isArray(result.saved.coverImages) || result.saved.coverImages.length !== 1) {
            throw new Error(`Expected one stored cover image candidate, saw ${JSON.stringify(result.saved.coverImages)}`);
        }
        if (result.saved.coverImages[0] !== 'https://example.com/images/alt.jpg') {
            throw new Error(`Expected saved cover image candidate to persist, saw ${JSON.stringify(result.saved.coverImages)}`);
        }
        if (result.saved.fixedCoverImage !== 'https://example.com/images/alt.jpg') {
            throw new Error(`Expected fixed cover to persist, saw ${result.saved.fixedCoverImage}`);
        }
        if (result.modalTitle !== 'Edit Link') {
            throw new Error(`Expected edit modal title, saw ${result.modalTitle}`);
        }
        if (result.editTitle !== 'Example Title' || result.editUrl !== 'https://example.com/watch/1') {
            throw new Error('Edit modal did not repopulate title/url correctly');
        }
        if (result.editCategory !== 'Alpha') {
            throw new Error(`Expected edit category Alpha, saw ${result.editCategory}`);
        }
        if (result.editCover !== 'https://example.com/images/primary.jpg') {
            throw new Error(`Expected edit cover primary image, saw ${result.editCover}`);
        }
        if (!result.editCoverImages.includes('https://example.com/images/alt.jpg')) {
            throw new Error(`Expected edit modal cover list to include alt image, saw ${result.editCoverImages}`);
        }
        if (result.editFixedCover !== 'https://example.com/images/alt.jpg') {
            throw new Error(`Expected edit fixed cover to repopulate, saw ${result.editFixedCover}`);
        }
        if (result.displayAfterInsideClick !== 'flex') {
            throw new Error(`Expected inside modal click to keep edit panel open, saw ${result.displayAfterInsideClick}`);
        }
        if (result.displayAfterOverlayClick !== 'none') {
            throw new Error(`Expected overlay click to cancel edit panel, saw ${result.displayAfterOverlayClick}`);
        }
        if (!result.lastToast || result.lastToast.message !== 'Link Saved') {
            throw new Error(`Expected Link Saved toast, saw ${JSON.stringify(result.lastToast)}`);
        }

        if (result.edited.saveCalls !== 2 || result.edited.link.title !== 'Edited title' ||
            result.edited.link.category !== 'Beta' || result.edited.link.id !== result.saved.id ||
            result.edited.meta?.previousCategoryName !== 'Alpha' ||
            !result.edited.meta?.dataDelta?.updatedLinkIds.includes(String(result.saved.id)) ||
            !['Alpha','Beta'].every(name => result.edited.meta?.dataDelta?.categoryNames.includes(name))) {
            throw new Error('Ordinary edit failed or omitted affected old/new scope: ' + JSON.stringify(result.edited));
        }
        if (result.stale.saveCalls !== 2 || result.stale.display !== 'flex' ||
            result.stale.title !== 'Unsaved edit' || result.stale.toast?.type !== 'warning' ||
            !result.stale.toast.message.includes('not saved')) {
            throw new Error('Missing edit target was reported as saved or its draft discarded: ' + JSON.stringify(result.stale));
        }
        console.log('LINK_FORM_MODAL_BROWSER_SMOKE_OK ' + JSON.stringify(result));
    } finally {
        await browser.close();
    }
}

main().catch((error) => {
    console.error(error && error.stack ? error.stack : error);
    process.exit(1);
});
