'use strict';

const path = require('path');
const fs = require('node:fs');
const { launchChromiumOrConnect } = require('./playwright-browser');

const ROOT = path.resolve(__dirname, '..', '..');
const feature = (...parts) => path.join(ROOT, 'js', 'modules', 'features', 'world-book', ...parts);
const expect = (value, message) => { if (!value) throw new Error(message); };

// Supply named scripts for browser coverage without a live HTTP server.
async function loadFeature(page, file) {
    const url = 'http://localhost/js/modules/features/world-book/' + file;
    await page.route(url, route => route.fulfill({
        contentType: 'application/javascript', body: fs.readFileSync(feature(file), 'utf8')
    }));
    await page.addScriptTag({ url });
}

async function checkCompanion(page, errors) {
    page.on('pageerror', error => errors.push(error.message));
    page.on('popup', popup => popup.on('pageerror', error => errors.push(error.message)));
    await loadFeature(page, 'world-book.narration.companion.js');
    await page.evaluate(() => {
        Object.defineProperty(window, 'documentPictureInPicture', { value: undefined });
        window.__smoke = { commands: [] };
        window.EveWorldBookNarrationBridge = {
            broadcastCommand(action, options) { window.__smoke.commands.push([action, options]); }
        };
    });
    const [popup, mode] = await Promise.all([
        page.waitForEvent('popup', { timeout: 5000 }),
        page.evaluate(() => window.EveWorldBookNarrationCompanion.open({
            source: { title: 'Field notes' }, passageCount: 2, index: 1, status: 'playing',
            overallRatio: 1.2, passageDuration: 150, passageRatio: 0.5, output: 'audioflix'
        }))
    ]);
    expect(mode === 'popup', 'Companion did not use the popup fallback');
    const play = popup.locator('[data-reader-action="play"]');
    expect(await play.textContent() === 'Pause', 'A playing passage should offer Pause');
    expect(await popup.locator('[data-reader-time]').textContent() === '1:15 / 2:30', 'Wrong passage clock');
    expect(await popup.locator('[data-reader-progress]').inputValue() === '1000', 'Progress exceeded the slider');
    expect(await popup.locator('[data-reader-route]').textContent() === 'Audioflix native output', 'Wrong reader output');
    await play.click();
    const commands = await page.evaluate(() => window.__smoke.commands);
    expect(commands.length === 1 && commands[0][0] === 'pause' && commands[0][1].queueIfUnavailable === false,
        'Playback click must send one immediate pause');
    await popup.locator('[data-reader-action="collapse"]').click();
    expect(await popup.locator('[data-reader-time]').isHidden(), 'Collapse did not hide the timeline');
    await Promise.all([
        popup.waitForEvent('close', { timeout: 3000 }),
        popup.locator('[data-reader-action="close"]').click()
    ]);
    expect(await page.evaluate(() => window.EveWorldBookNarrationCompanion.getMode() === ''), 'Stale companion surface');
}

async function main() {
    const launched = await launchChromiumOrConnect({ headless: true });
    const page = await launched.browser.newPage({ viewport: { width: 1024, height: 768 } });
    const pageErrors = [];
    page.on('pageerror', error => pageErrors.push(error.message));
    try {
        await page.route('http://127.0.0.1:8766/**', route => route.fulfill({ contentType: 'text/html', body: '<!doctype html>' }));
        await page.setContent('<!doctype html><html><body><textarea id="notes-area"></textarea><button class="topbar-notes-world-book-btn"></button></body></html>');
        await page.addStyleTag({ path: feature('world-book.css') });
        await page.addStyleTag({ path: feature('world-book.offline.css') });
        await page.addStyleTag({ path: feature('world-book.notes.workspace.css') });
        await page.evaluate(() => {
            let worldRunning = false;
            let notesRunning = false;
            let saved = '';
            let writeRequests = 0;
            const writePaths = [];
            let spatialFolderCreated = false;
            let spatialNoteCreated = false;
            let spatialNoteRenamed = false;
            const requests = [];
            window.__smoke = {
                requests, writePaths,
                prompt: '',
                get worldRunning() { return worldRunning; },
                get notesRunning() { return notesRunning; },
                get saved() { return saved; },
                get writeRequests() { return writeRequests; },
                confirm: true
            };
            window.config = { bridges: { worldBookPort: 8766, notesPort: 8767, localControlPort: 9082 } };
            window.showConfirm = async () => window.__smoke.confirm;
            window.showPrompt = async (_message, value) => {
                const answer = window.__smoke.prompt;
                window.__smoke.prompt = '';
                return answer || value || '';
            };
            window.EveOSLocalControl = {
                baseUrl: () => 'http://127.0.0.1:9082',
                ensure: async () => ({ baseUrl: 'http://127.0.0.1:9082' })
            };
            window.fetch = async (url, options = {}) => {
                requests.push(url);
                const reply = (payload, ok = true, status = 200) => ({ ok, status, json: async () => payload });
                if (url.includes(':8766/api/health')) {
                    if (!worldRunning) throw new TypeError('offline');
                    return reply({ ok: true, service: 'world-book', appVersion: 'smoke', instanceId: 'world-1' });
                }
                if (url.endsWith('/api/world-book/status')) return reply({ ok: true, controllerAvailable: true, installed: true,
                    running: worldRunning, state: worldRunning ? 'running' : 'stopped', url: 'http://127.0.0.1:8766/', message: worldRunning ? 'World Book online.' : 'World Book stopped.' });
                if (url.endsWith('/api/world-book/start')) { worldRunning = true; return window.fetch('http://127.0.0.1:9082/api/world-book/status'); }
                if (url.endsWith('/api/world-book/stop')) { worldRunning = false; return window.fetch('http://127.0.0.1:9082/api/world-book/status'); }
                if (url.includes(':8767/api/health')) {
                    if (!notesRunning) throw new TypeError('offline');
                    return reply({ ok: true, service: 'eveos-notes', appVersion: '1.0', port: 8767 });
                }
                if (url.endsWith('/api/notes-service/status')) return reply({ ok: true, service: 'eveos-notes', controllerAvailable: true,
                    running: notesRunning, state: notesRunning ? 'running' : 'stopped', port: 8767, url: 'http://127.0.0.1:8767', message: notesRunning ? 'EveOS Notes is ready.' : 'EveOS Notes is stopped.' });
                if (url.endsWith('/api/notes-service/start')) { notesRunning = true; return window.fetch('http://127.0.0.1:9082/api/notes-service/status'); }
                if (url.endsWith('/api/notes-service/stop')) { notesRunning = false; return window.fetch('http://127.0.0.1:9082/api/notes-service/status'); }
                if (url.endsWith('/api/notes/workspace')) {
                    if (!notesRunning) throw new Error('Notes workspace used while stopped');
                    return reply({ ok: true, roots: [{ id: 'files', name: 'Notes', kind: 'folder', available: true }, { id: 'spatial', name: 'Spatial Notes', kind: 'folder', available: true }] });
                }
                if (url.endsWith('/api/notes/list')) {
                    const body = JSON.parse(options.body);
                    if (body.rootId === 'spatial') {
                        const inIdeas = body.path === 'Ideas';
                        const noteName = spatialNoteRenamed ? 'renamed.md' : 'world.md';
                        const entries = inIdeas
                            ? (spatialNoteCreated && body.includeMarkdown ? [{ name: noteName, path: 'Ideas/' + noteName, kind: 'file', extension: '.md', size: 5, revision: 'r1', favorite: false, linkCount: 1, noteRef: 'spatial:Ideas/' + noteName }] : [])
                            : (spatialFolderCreated ? [{ name: 'Ideas', path: 'Ideas', kind: 'folder', extension: '', size: null, revision: 'r-folder', favorite: false, linkCount: 0, noteRef: '' }] : []);
                        return reply({ ok: true, path: body.path || '', entries });
                    }
                    return reply({ ok: true, path: body.path || '', entries: [{ name: 'test.txt', path: 'test.txt', kind: 'file', extension: '.txt', size: 5, revision: 'r1', favorite: false, linkCount: 1, noteRef: 'files:test.txt' }] });
                }
                if (url.endsWith('/api/notes/create')) {
                    const body = JSON.parse(options.body);
                    if (body.rootId !== 'spatial') throw new Error('Smoke create expected Spatial Notes');
                    if (body.kind === 'folder' && !body.path && body.name === 'Ideas') spatialFolderCreated = true;
                    else if (body.kind === 'file' && body.path === 'Ideas' && body.name === 'world.md') spatialNoteCreated = true;
                    else throw new Error(`Unexpected create: ${JSON.stringify(body)}`);
                    return reply({ ok: true, message: body.kind === 'folder' ? 'Folder created.' : 'Note created.' });
                }
                if (url.endsWith('/api/notes/read')) {
                    const body = JSON.parse(options.body);
                    const spatial = body.rootId === 'spatial';
                    return reply({ ok: true, entry: { name: body.path.split('/').at(-1), path: body.path, kind: 'file', extension: spatial ? '.md' : '.txt', size: 5, revision: 'r1', favorite: false, noteRef: `${body.rootId}:${body.path}` }, content: spatial ? 'world lore' : 'hello' });
                }
                if (url.endsWith('/api/notes/write')) {
                    const body = JSON.parse(options.body); writeRequests += 1; writePaths.push(body.path); saved = body.content;
                    return reply({ ok: true, entry: { name: body.path.split('/').pop(), path: body.path, extension: body.path.endsWith('.md') ? '.md' : '.txt', size: saved.length, revision: `r${writeRequests + 1}`, noteRef: `${body.rootId}:${body.path}` }, message: 'Saved.' });
                }
                if (url.endsWith('/api/notes/rename')) {
                    const body = JSON.parse(options.body);
                    if (body.rootId !== 'spatial' || body.path !== 'Ideas/world.md' || body.name !== 'renamed.md') {
                        throw new Error('Unexpected rename request');
                    }
                    spatialNoteRenamed = true;
                    return reply({ ok: false, code: 'NOTES_RENAME_INCOMPLETE', oldPath: 'Ideas/world.md', newPath: 'Ideas/renamed.md',
                        message: 'Rename incomplete: the file moved from "Ideas/world.md" to "Ideas/renamed.md". Open the new location.' }, false, 409);
                }
                if (url.endsWith('/api/notes/related')) return reply({ ok: true, entries: [{ rootId: 'spatial', name: 'world.md', path: 'Ideas/world.md', kind: 'file', noteRef: 'spatial:Ideas/world.md' }] });
                throw new Error(`Unexpected request: ${url}`);
            };
        });
        await page.addScriptTag({ path: path.join(ROOT,'js/modules/core/utils.js') });
        for (const file of [
            'world-book.client.js', 'world-book.detach.js', 'world-book.notes.client.js',
            'world-book.notes.lifecycle.js', 'world-book.notes.backup.js', 'world-book.notes.editor-tools.js',
            'world-book.notes.operations.js', 'world-book.notes.workspace.js', 'world-book.overlay.template.js',
            'world-book.overlay.js'
        ]) await loadFeature(page, file);

        await page.evaluate(() => window.EveWorldBook.open('world'));
        await page.locator('[data-world-book-server-toggle]').click();
        expect(await page.evaluate(() => window.__smoke.worldRunning), 'Visible Start World Book button did not start World Book');
        await page.locator('[data-world-book-server-toggle]').click();
        expect(!await page.evaluate(() => window.__smoke.worldRunning), 'Visible Stop World Book button did not stop World Book');

        await page.locator('[data-world-book-view="notes"]').click();
        const scratchpad = page.locator('[data-world-book-notes]');
        await scratchpad.fill('unsaved local typing');
        await page.evaluate(async () => {
            document.querySelector('#notes-area').value = 'stale copy';
            await window.EveWorldBook.rehydrate();
        });
        expect(await scratchpad.inputValue() === 'unsaved local typing', 'Resume replaced focused scratchpad text');
        expect(await scratchpad.evaluate(node => node === document.activeElement), 'Resume lost scratchpad focus');
        const handoff = await page.evaluate(() => {
            const writes = [], editor = document.querySelector('[data-world-book-notes]');
            const write = label => ({saveText:(key,text) => { writes.push([label,key,text]); return true; }});
            const realTimer = window.setTimeout;
            let delayed;
            window.setTimeout = (task,ms,...args) => {
                if (ms===220) { delayed = task; return 0; }
                return realTimer(task,ms,...args);
            };
            try {
                window.EveCoreStorage = write('original');
                editor.value = 'old request';
                editor.dispatchEvent(new Event('input',{bubbles:true}));
                window.EveCoreStorage = write('replacement');
                delayed();
                editor.value = 'fresh request';
                editor.dispatchEvent(new Event('input',{bubbles:true}));
                delayed();
                return writes;
            } finally { window.setTimeout = realTimer; delete window.EveCoreStorage; }
        });
        expect(JSON.stringify(handoff)===JSON.stringify([['replacement','eveV22Notes','fresh request']]),
            'A debounced scratchpad write adopted a replacement owner');

        // The two file-backed Notes tabs are user-initiated workspaces. They should start their
        // independent Notes service themselves instead of looking dead until another button is found.
        await page.locator('button[data-eve-notes-mode="files"]').click();
        await page.waitForFunction(() => window.__smoke.notesRunning && document.querySelector('[data-eve-notes-list] [data-path="test.txt"]'));
        expect(await page.locator('button[data-eve-notes-mode="files"]').getAttribute('aria-selected') === 'true', 'Notepad files tab did not activate');
        await page.locator('[data-eve-notes-track]').click();
        expect(await page.locator('[data-eve-notes-track-path]').evaluate(node => node === document.activeElement),
            'An empty path should focus the path field');
        expect(await page.locator('[data-eve-notes-status-toast]').textContent() === 'Enter a .txt, .md, or folder path first.',
            'Track path did not explain the missing input');

        await page.locator('button[data-eve-notes-mode="spatial"]').click();
        expect(await page.locator('button[data-eve-notes-mode="spatial"]').getAttribute('aria-selected') === 'true', 'Spatial Notes tab did not activate');
        await page.evaluate(() => { window.__smoke.prompt = 'Ideas'; });
        await page.locator('[data-eve-notes-create="folder"]').click();
        await page.waitForFunction(() => document.querySelector('[data-eve-notes-list] [data-path="Ideas"][data-kind="folder"]'));
        await page.locator('[data-eve-notes-list] [data-path="Ideas"]').click();
        await page.waitForFunction(() => window.EveWorldBook.notesWorkspace.context().path === 'Ideas');
        await page.evaluate(() => { window.__smoke.prompt = 'world.md'; });
        await page.locator('[data-eve-notes-create="file"]').click();
        await page.waitForFunction(() => document.querySelector('[data-eve-notes-list] [data-path="Ideas/world.md"]'));
        expect(await page.locator('[data-eve-notes-markdown]').isChecked(), 'Creating a Markdown note left it hidden behind the Markdown filter');
        await page.locator('[data-eve-notes-list] [data-path="Ideas/world.md"]').click();
        await page.waitForFunction(() => document.querySelector('[data-eve-notes-title]')?.textContent === 'world.md');
        expect(await page.evaluate(() => window.EveWorldBook.notesWorkspace.context().path) === 'Ideas', 'Opening a nested Spatial Note lost its folder path');
        await page.locator('button[data-eve-notes-mode="spatial"]').click();
        await page.waitForFunction(() => window.EveWorldBook.notesWorkspace.context().path === 'Ideas');
        expect(await page.locator('[data-eve-notes-title]').textContent() === 'world.md', 'Re-entering active Spatial Notes kicked the user out of the open note');
        expect(await page.locator('[data-eve-notes-path]').textContent() === 'Ideas', 'Re-entering active Spatial Notes reset the folder to root');

        // Parent navigation must use the same guarded folder lifecycle as entering a folder. This
        // covers the live failure where a saved nested note left the Up arrow stuck in that folder.
        await page.locator('[data-eve-notes-editor]').fill('saved nested note');
        await page.locator('[data-eve-notes-save]').click();
        await page.waitForFunction(() => window.__smoke.saved === 'saved nested note');
        await page.locator('[data-eve-notes-up]').click();
        await page.waitForFunction(() => window.EveWorldBook.notesWorkspace.context().path === '');
        expect(await page.locator('[data-eve-notes-title]').textContent() === 'Select a note', 'Parent navigation did not clear the nested editor');
        expect(await page.locator('[data-eve-notes-list] [data-path="Ideas"]').count() === 1, 'Parent navigation did not restore the Spatial Notes root');

        await page.locator('button[data-eve-notes-mode="files"]').click();
        await page.waitForFunction(() => document.querySelector('[data-eve-notes-list] [data-path="test.txt"]'));
        await page.locator('[data-eve-notes-list] [data-path="test.txt"]').click();
        await page.waitForFunction(() => !document.querySelector('[data-eve-notes-editor]')?.disabled, null, { timeout: 3000 }).catch(async () => {
            const detail = await page.locator('.notes-world-book-overlay').evaluate(node => ({
                status: node.querySelector('[data-eve-notes-status]')?.textContent,
                root: node.querySelector('[data-eve-notes-root]')?.value,
                list: node.querySelector('[data-eve-notes-list]')?.textContent,
                requests: window.__smoke.requests.slice(-8)
            }));
            throw new Error(`Note did not open: ${JSON.stringify(detail)} errors=${JSON.stringify(pageErrors)}`);
        });
        expect(await page.evaluate(() => window.__smoke.notesRunning && !window.__smoke.worldRunning), 'Notes did not run independently with World Book stopped');

        const longDraft = `long note\n${'0123456789abcdef'.repeat(32768)}`;
        await page.locator('[data-eve-notes-editor]').fill(longDraft);
        await page.locator('[data-eve-notes-save]').click();
        await page.waitForFunction(expected => window.__smoke.saved === expected, longDraft, { timeout: 3000 });
        expect(await page.evaluate(() => window.__smoke.writeRequests) === 2, 'Save button sent a duplicate write request');
        expect(await page.locator('[data-eve-notes-status]').textContent().then(text => /Saved|item/.test(text)), 'Successful disk write was not reflected in Notes UI');

        await page.locator('[data-eve-notes-editor]').fill('saved independently');
        await page.locator('[data-eve-notes-editor]').press('Control+s');
        await page.waitForFunction(() => window.__smoke.saved === 'saved independently');
        expect(await page.evaluate(() => window.__smoke.writeRequests) === 3, 'Ctrl+S did not perform exactly one write');
        await page.locator('[data-eve-notes-related]').click();
        await page.locator('[data-eve-notes-related-panel] button').nth(1).click();
        await page.waitForFunction(() => document.querySelector('[data-eve-notes-title]')?.textContent === 'world.md');
        expect(await page.locator('button[data-eve-notes-mode="spatial"]').getAttribute('aria-selected') === 'true', 'Cross-root note link did not switch to Spatial Notes');
        expect(await page.evaluate(() => window.EveWorldBook.notesWorkspace.context().path) === 'Ideas', 'Cross-root note link lost its containing Spatial Notes folder');

        for (const size of [{ width: 1920, height: 1080 }, { width: 1366, height: 768 }, { width: 1024, height: 768 }, { width: 725, height: 720 }]) {
            await page.setViewportSize(size);
            const geometry = await page.evaluate(() => {
                const overlay = document.querySelector('.notes-world-book-overlay').getBoundingClientRect();
                const browser = document.querySelector('.eve-notes-browser').getBoundingClientRect();
                const save = document.querySelector('[data-eve-notes-save]').getBoundingClientRect();
                const search = document.querySelector('[data-eve-notes-search-all]').getBoundingClientRect();
                const firstEntry = document.querySelector('[data-eve-notes-list] .eve-notes-entry')?.getBoundingClientRect() || null;
                return { overlay, browser, save, search, firstEntry };
            });
            expect(geometry.browser.width > 250 && geometry.browser.height > 180, `Notes browser collapsed at ${size.width}x${size.height}`);
            expect(geometry.save.right <= geometry.overlay.right && geometry.save.bottom <= geometry.overlay.bottom, `Save button clipped at ${size.width}x${size.height}`);
            expect(!geometry.firstEntry || geometry.search.bottom <= geometry.firstEntry.top + 0.5, `Search all overlaps note rows at ${size.width}x${size.height}`);
        }

        await page.locator('[data-eve-notes-editor]').fill('unsaved draft');
        await page.evaluate(() => { window.__smoke.confirm = false; });
        await page.locator('[data-world-book-close]').click();
        expect(await page.locator('.notes-world-book-overlay').evaluate(node => node.classList.contains('is-open')), 'Dirty note closed without confirmation');
        await page.evaluate(() => { window.__smoke.confirm = true; window.__smoke.prompt = 'renamed.md'; });
        await page.locator('[data-eve-notes-rename]').click();
        await page.waitForFunction(() => {
            const status = document.querySelector('[data-eve-notes-status-toast]');
            return status?.hidden === false && status.dataset.state === 'error' && status.textContent.includes('Ideas/world.md')
                && status.textContent.includes('Ideas/renamed.md') && status.textContent.includes('Copy your unsaved edits before opening the renamed note.');
        }, null, { timeout: 5000 }).catch(async () => {
            const info = await page.evaluate(() => ({status:document.querySelector('[data-eve-notes-status]')?.textContent,
                toast:document.querySelector('[data-eve-notes-status-toast]')?.textContent, context:window.EveWorldBook.notesWorkspace.context(),requests:window.__smoke.requests.slice(-6)}));
            throw new Error('Incomplete rename did not reach its recovery UI: ' + JSON.stringify(info));
        });
        expect(await page.locator('[data-eve-notes-list] [data-path="Ideas/renamed.md"]').count() === 1, 'Incomplete rename did not refresh the actual file list');
        expect(await page.locator('[data-eve-notes-editor]').inputValue() === 'unsaved draft', 'Incomplete rename discarded unsaved edits');

        const held = await page.evaluate(() => window.EveWorldBook.notesWorkspace.context().opened?.renameHold);
        expect(held?.oldPath === 'Ideas/world.md' && held.newPath === 'Ideas/renamed.md', 'Draft lost exact rename locations');
        const heldRoutes = await page.evaluate(async () => {
            const selectors = ['save','revert','rename','move','delete','favorite','link','related'];
            const prior = window.__smoke.requests.length;
            const allDisabled = selectors.every(key => document.querySelector('[data-eve-notes-' + key + ']')?.disabled === true);
            // Explicit dispatch also exercises handler fences, not just disabled button semantics.
            for (const key of selectors) document.querySelector('[data-eve-notes-' + key + ']')
                ?.dispatchEvent(new MouseEvent('click', {bubbles:true}));
            await new Promise(resolve => setTimeout(resolve, 0));
            return {allDisabled, requests:window.__smoke.requests.slice(prior)};
        });
        expect(heldRoutes.allDisabled && !heldRoutes.requests.some(url => /api\/notes\/(write|read|rename|move|delete|favorite|link|related)$/.test(url)),
            'A stale path operation escaped the editor hold: ' + JSON.stringify(heldRoutes));
        await page.locator('[data-eve-notes-editor]').press('Control+s');
        expect(await page.evaluate(() => window.__smoke.writeRequests) === 3, 'Ctrl+S wrote the stale note path');
        await page.evaluate(() => { window.__smoke.confirm = false; });
        await page.locator('[data-eve-notes-list] [data-path="Ideas/renamed.md"]').click();
        expect(await page.locator('[data-eve-notes-editor]').inputValue() === 'unsaved draft', 'Declining explicit reopen discarded the draft');
        await page.evaluate(() => { window.__smoke.confirm = true; });
        await page.locator('[data-eve-notes-list] [data-path="Ideas/renamed.md"]').click();
        await page.waitForFunction(() => {
            const ctx = window.EveWorldBook.notesWorkspace.context();
            return ctx.opened?.path === 'Ideas/renamed.md' && !ctx.opened.renameHold;
        });
        await page.locator('[data-eve-notes-editor]').fill('saved only after explicit reopen');
        await page.locator('[data-eve-notes-save]').click();
        await page.waitForFunction(() => window.__smoke.saved === 'saved only after explicit reopen');
        expect(await page.evaluate(() => window.__smoke.writeRequests === 4 && window.__smoke.writePaths.at(-1) === 'Ideas/renamed.md'),
            'Explicitly reopened note did not save through its fresh new-path identity');
        await page.evaluate(() => window.EveWorldBook.close());
        expect(await page.locator('#notes-world-book-overlay').getAttribute('aria-hidden') === 'true', 'Notes stayed open');
        // Finish the Notes context before the popup starts its own renderer coverage.
        await page.context().close();
        const companion = await launched.browser.newPage();
        try { await checkCompanion(companion, pageErrors); }
        finally { await companion.context().close(); }
        expect(pageErrors.length === 0, `Notes browser emitted page errors: ${pageErrors.join(' | ')}`);
        console.log('NOTES_WORLDBOOK_BROWSER_SMOKE_OK');
    } finally {
        if (!page.isClosed()) await page.context().close();
        await launched.browser.close();
    }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
