const path = require('path');
const { launchChromiumOrConnect, waitForEveCoreHydrated } = require('./playwright-browser');

const REPO_ROOT = path.resolve(__dirname, '..', '..');
const FILE_URL = 'file:///' + path.join(REPO_ROOT, 'EveOS.html').replace(/\\/g, '/');

async function waitForApp(page) {
    await page.waitForFunction(() => (
        typeof window.openSettings === 'function'
        && typeof window.toggleBulkMode === 'function'
        && !!document.getElementById('settingsModal')
        && !!document.getElementById('search')
    ), undefined, { timeout: 180000 });
}

async function main() {
    const { browser } = await launchChromiumOrConnect({ headless: true });
    const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });

    try {
        await page.goto(FILE_URL, { waitUntil: 'load', timeout: 180000 });
        await waitForEveCoreHydrated(page);
        await waitForApp(page);

        const result = await page.evaluate(() => {
            const body = document.body;
            const search = document.getElementById('search');
            if (!search) throw new Error('Missing search input');

            const dispatchAltB = (target) => {
                (target || document).dispatchEvent(new KeyboardEvent('keydown', {
                    key: 'b',
                    altKey: true,
                    bubbles: true
                }));
            };

            body.classList.remove('bulk-active');
            if (typeof window.setBulkMode === 'function') {
                window.setBulkMode(false);
            }

            dispatchAltB(document);
            const bulkEnabledAfterShortcut = body.classList.contains('bulk-active');
            if (!bulkEnabledAfterShortcut) {
                throw new Error('Alt+B did not enable bulk mode');
            }

            search.focus();
            dispatchAltB(search);
            const bulkDisabledAfterSecondShortcut = !body.classList.contains('bulk-active');
            if (!bulkDisabledAfterSecondShortcut) {
                throw new Error('Alt+B did not toggle bulk mode while a field was focused');
            }

            function keyboard(target, options) {
                const event = new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...options });
                target.dispatchEvent(event);
                return event.defaultPrevented;
            }

            const realOpenAdd = window.openAddModal;
            let addOpens = 0;
            window.openAddModal = () => { addOpens += 1; };
            try {
                for (const modifier of [{ ctrlKey: true }, { metaKey: true }, { altKey: true }]) {
                    if (keyboard(body, { key: 'n', ...modifier }) || addOpens) {
                        throw new Error('The site consumed a modified N keystroke');
                    }
                    search.blur();
                    if (keyboard(body, { key: '/', ...modifier }) || document.activeElement === search) {
                        throw new Error('The site consumed a modified slash keystroke');
                    }
                }
                keyboard(body, { key: 'n' });
                if (addOpens !== 1) throw new Error('Plain N did not open Add Link');
            } finally {
                window.openAddModal = realOpenAdd;
            }

            search.focus();
            search.value = 'composing text';
            keyboard(search, { key: 'Escape', isComposing: true });
            if (search.value !== 'composing text' || document.activeElement !== search) {
                throw new Error('Escape interrupted text composition in search');
            }
            keyboard(search, { key: 'Escape' });
            if (search.value !== '' || document.activeElement === search) throw new Error('Plain Escape did not clear search');
            keyboard(body, { key: '/' });
            if (document.activeElement !== search) throw new Error('Plain slash did not focus search');
            search.blur();

            const submitSearch = window.performWebSearch;
            const openExpanded = window.openExpandedSearchFromMain;
            let searches = 0;
            const expanded = [];
            window.performWebSearch = () => { searches += 1; };
            window.openExpandedSearchFromMain = auto => { expanded.push(auto); };
            try {
                const enter = options => search.dispatchEvent(new KeyboardEvent('keypress', {
                    key: 'Enter', bubbles: true, cancelable: true, ...options
                }));
                search.value = 'fixture query';
                for (const options of [{ isComposing: true }, { isComposing: true, shiftKey: true },
                    { ctrlKey: true }, { metaKey: true }, { altKey: true }, { repeat: true }]) enter(options);
                if (searches || expanded.length) throw new Error('Composition or modified/repeated Enter submitted search');
                enter({});
                enter({ shiftKey: true });
                search.value = ' ';
                enter({ shiftKey: true });
                if (searches !== 1 || expanded.join(',') !== 'true,false') {
                    throw new Error('Plain Enter and Shift+Enter no longer reach their respective search modes');
                }
            } finally {
                search.value = '';
                window.performWebSearch = submitSearch;
                window.openExpandedSearchFromMain = openExpanded;
            }

            window.openSettings();
            const shortcutRows = Array.from(document.querySelectorAll('#settingsShortcutList > div')).map((row) => row.textContent.replace(/\s+/g, ' ').trim());

            return {
                shortcuts: shortcutRows,
                hasAltB: shortcutRows.some((text) => text.includes('Alt+B') && text.includes('Toggle Select mode')),
                hasSlash: shortcutRows.some((text) => text.includes('/') && text.includes('Focus the main search field')),
                hasEscape: shortcutRows.some((text) => text.includes('Escape') && text.includes('exit Select mode'))
            };
        });

        if (!result.hasAltB) {
            throw new Error(`Settings shortcut list missing Alt+B entry: ${JSON.stringify(result.shortcuts)}`);
        }
        if (!result.hasSlash) {
            throw new Error(`Settings shortcut list missing / entry: ${JSON.stringify(result.shortcuts)}`);
        }
        if (!result.hasEscape) {
            throw new Error(`Settings shortcut list missing Escape entry: ${JSON.stringify(result.shortcuts)}`);
        }

        console.log('SETTINGS_SHORTCUTS_BROWSER_SMOKE_OK ' + JSON.stringify(result));
    } finally {
        await browser.close();
    }
}

main().catch((error) => {
    console.error(error && error.stack ? error.stack : error);
    process.exit(1);
});
