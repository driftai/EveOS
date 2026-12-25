#!/usr/bin/env node
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

const repo = path.resolve(__dirname, '../..');
const ui = fs.readFileSync(path.join(repo, 'js/modules/features/audioflix/audioflix.piano.ui.js'), 'utf8');
const mode = fs.readFileSync(path.join(repo, 'js/modules/features/audioflix/audioflix.piano.views.js'), 'utf8');
const css = fs.readFileSync(path.join(repo, 'js/modules/features/audioflix/audioflix.piano.css'), 'utf8');
const html = fs.readFileSync(path.join(repo, 'EveOS.html'), 'utf8');
assert(html.indexOf('audioflix.piano.views.js') < html.indexOf('audioflix.piano.ui.js'), 'mode controller must precede host UI');
assert(ui.includes('data-piano-backend') && ui.includes('data-piano-frontend'), 'both view surfaces must exist');
assert(!ui.includes('window.EveAudioflixPiano.stop() : window.EveAudioflixPiano.start());\n            window.EveAudioflixPianoViews'), 'view switch must not dispatch service lifecycle');

async function probe(browser, width) {
    const page = await browser.newPage({ viewport: { width, height: 850 } });
    try {
        await page.setContent('<!doctype html><html><head></head><body style="background:#090f12;margin:0"><main id="test-root"></main></body></html>');
        await page.addStyleTag({ content: css });
        await page.addScriptTag({ content: mode });
        await page.addScriptTag({ content: fs.readFileSync(path.join(repo, 'js/modules/features/audioflix/audioflix.piano.frontend.js'), 'utf8') });
        await page.addScriptTag({ content: ui });
        await page.evaluate(() => {
            window.EveAudioflixPiano = {
                state: { running: true, installed: true, phase: 'running', url: 'about:blank', message: 'Piano Auto Player is online locally.' },
                serviceUrl: () => 'about:blank',
                refresh: async () => {},
                start: async () => { throw new Error('view switch unexpectedly started service'); },
                stop: async () => { throw new Error('view switch unexpectedly stopped service'); },
                setup: async () => { throw new Error('view switch unexpectedly ran setup'); }
            };
            window.EveAudioflixState = { getSnapshot: () => ({}) };
            const root = document.getElementById('test-root');
            root.innerHTML = window.EveAudioflixPianoUi.render();
            window.EveAudioflixPianoUi.afterRender(root);
            root.addEventListener('click', event => {
                const action = event.target.closest('[data-af-action]');
                if (action) void window.EveAudioflixPianoUi.handleAction(action);
            });
            window.__firstFrame = root.querySelector('[data-piano-frame]');
        });
        await page.waitForFunction(() => document.querySelector('[data-piano-frame]')?.contentWindow?.document?.readyState === 'complete');
        await page.evaluate(() => { window.__firstFrame.contentWindow.keepAliveMarker = 421; });
        const state = () => page.evaluate(() => {
            const panel = document.querySelector('[data-audioflix-piano]');
            const backend = panel.querySelector('[data-piano-backend]');
            const frontend = panel.querySelector('[data-piano-frontend]');
            const frame = panel.querySelector('[data-piano-frame]');
            const stage = panel.querySelector('.audioflix-piano-stage');
            const toggle = panel.querySelector('[data-piano-view-switch]');
            return {
                view: panel.dataset.pianoView, title: panel.querySelector('[data-piano-view-title]').textContent,
                backendHidden: backend.getAttribute('aria-hidden'), backendInert: backend.inert,
                backendOpacity: getComputedStyle(backend).opacity, backendEvents: getComputedStyle(backend).pointerEvents,
                frontendHidden: frontend.hidden, frontendVisible: !!frontend.getClientRects().length,
                frontendChildren: frontend.children.length, frontendInert: frontend.inert,
                buttonText: toggle.textContent, buttonLabel: toggle.getAttribute('aria-label'),
                iframeSame: frame === window.__firstFrame, frameSource: frame.getAttribute('src'),
                iframeMarker: frame.contentWindow.keepAliveMarker, frameHidden: frame.hidden,
                offlineHidden: panel.querySelector('[data-piano-offline]').hidden,
                stageWidth: stage.clientWidth, stageScrollWidth: stage.scrollWidth,
                pageWidth: document.documentElement.clientWidth, pageScroll: document.documentElement.scrollWidth
            };
        });
        let initial = await state();
        assert.equal(initial.view, 'backend');
        assert.match(initial.title, /Backend$/);
        assert.equal(initial.frontendHidden, true);
        assert.equal(initial.iframeMarker, 421);
        assert.equal(initial.backendInert, false);
        await page.locator('[data-piano-view-switch]').click();
        let front = await state();
        assert.equal(front.view, 'frontend');
        assert.equal(front.title, 'Piano Library');
        assert.equal(front.frontendHidden, false);
        assert.equal(front.frontendVisible, true);
        assert.ok(front.frontendChildren > 0, 'frontend must contain the new library surface');
        assert.equal(front.backendHidden, 'true');
        assert.equal(front.backendInert, true);
        assert.equal(front.backendOpacity, '0');
        assert.equal(front.backendEvents, 'none');
        assert.equal(front.iframeSame, true, 'switch may not recreate backend iframe');
        assert.equal(front.iframeMarker, 421, 'switch must not reload backend document');
        assert.equal(front.frameSource, initial.frameSource);
        assert.equal(front.buttonText, 'Backend tools');
        assert(front.pageScroll <= front.pageWidth + 2, `horizontal overflow at ${width}px`);
        // Service changes must still be reflected while viewing the song-first frontend.
        await page.evaluate(() => {
            window.EveAudioflixPiano.state = {
                running: false, installed: true, phase: 'stopped', message: 'Piano Auto Player is stopped.'
            };
            window.EveAudioflixPianoUi.afterRender(document.getElementById('test-root'));
        });
        const offlineFront = await state();
        assert.equal(offlineFront.view, 'frontend');
        assert.equal(offlineFront.frameHidden, true);
        assert.equal(offlineFront.offlineHidden, false);
        assert.equal(offlineFront.frontendVisible, true);
        await page.locator('[data-piano-view-switch]').click();
        const offlineBackend = await state();
        assert.equal(offlineBackend.view, 'backend');
        assert.equal(offlineBackend.offlineHidden, false);
        assert.equal(offlineBackend.frontendHidden, true);
        // Return online; the view must not reset the service or share a second iframe.
        await page.evaluate(() => {
            window.EveAudioflixPiano.state = { running: true, installed: true, phase: 'running', url: 'about:blank' };
            window.EveAudioflixPianoUi.afterRender(document.getElementById('test-root'));
        });
        assert.equal((await state()).iframeSame, true);
        assert.equal((await state()).frameHidden, false);
        await page.locator('[data-piano-view-switch]').click();
        // Ordinary outer UI re-render is allowed to remount, but must restore the selected view.
        await page.evaluate(() => {
            const root = document.getElementById('test-root');
            root.innerHTML = window.EveAudioflixPianoUi.render();
            window.EveAudioflixPianoUi.afterRender(root);
        });
        let remount = await state();
        assert.equal(remount.view, 'frontend', 'view state must survive an ordinary Audioflix rerender');
        assert.ok(remount.frontendChildren > 0);
        console.log(`PIANO_VIEW_SPLIT_BROWSER_OK viewport=${width} backend=PASS song-frontend=PASS iframe-preserved=PASS offline=PASS remount=PASS`);
    } finally {
        await page.close();
    }
}


async function probeProgressChurn(browser) {
    const page = await browser.newPage();
    try {
        await page.setContent('<main id="host"><div data-piano-frontend><header class="piano-frontend-header"></header></div></main>');
        await page.evaluate(() => {
            window.EveAudioflixPianoFrontend = { mount() {}, handleAction() {}, getSongs: () => [] };
            window.EveAudioflixPianoFrontendPorts = { subscribe: receive => { window.sendPianoSnapshot = receive; } };
        });
        await page.addScriptTag({ content: fs.readFileSync(path.join(repo, 'js/modules/features/audioflix/audioflix.piano.frontend.media.js'), 'utf8') });
        const result = await page.evaluate(() => {
            const workspace = { history: [{ id: 'h1', label: 'Fixture replay' }], staging: [{ id: 's1', label: 'Fixture inbox' }] };
            const media = { workspace };
            window.EveAudioflixPianoFrontend.mount(document.querySelector('#host'));
            const history = document.querySelector('[data-pxm-history-list]');
            const inbox = document.querySelector('[data-pxm-inbox-list]');
            window.sendPianoSnapshot({ media });
            const historyButton = history.firstElementChild;
            const inboxRow = inbox.firstElementChild;
            for (let index = 1; index <= 30; index += 1) {
                window.sendPianoSnapshot({ media, progress: { status: 'playing', index, total: 100 } });
            }
            const stable = history.firstElementChild === historyButton && inbox.firstElementChild === inboxRow;
            const timelineMoved = document.querySelector('[data-pxm-seek]').value === '30';
            window.sendPianoSnapshot({ media: { workspace: { ...workspace, staging: [] } } });
            return { stable, historyStable: history.firstElementChild === historyButton, inboxUpdated: !inbox.contains(inboxRow),
                timelineMoved };
        });
        assert.equal(result.stable, true, 'progress-only updates must preserve the history and inbox nodes');
        assert.equal(result.historyStable, true, 'an inbox change must not rebuild history');
        assert.equal(result.inboxUpdated, true, 'a real inbox change must still render');
        assert.equal(result.timelineMoved, true, 'the seek position must keep advancing');
        console.log('PIANO_FRONTEND_PROGRESS_DOM_OK unchanged_list_rebuilds=0 real_inbox_update=PASS');
    } finally { await page.close(); }
}


async function probeSheetOverlayChurn(browser) {
    const page = await browser.newPage();
    try {
        await page.setContent('<textarea id="sheetInput" data-timing-profile="youtube_basic_pitch">abc [de]</textarea>');
        await page.addScriptTag({ type: 'module', content: fs.readFileSync(path.join(repo, 'tools/Piano-Auto-Player/web/sheet_progress.js'), 'utf8') });
        await page.waitForSelector('.sheet-progress-event');
        const snapshot = await page.evaluate(async () => {
            const node = document.querySelector('[data-event-index="1"]');
            function status(index) {
                window.dispatchEvent(new CustomEvent('piano:sheet-progress-status', {
                    detail: { status: 'playing', total_events: 999, current_index: index, timing_profile: 'youtube_basic_pitch' }
                }));
                return new Promise(resolve => requestAnimationFrame(() => resolve()));
            }
            await status(1);
            const settledNode = document.querySelector('[data-event-index="1"]');
            await status(2);
            await status(3);
            const layer = document.querySelector('.sheet-progress-layer');
            const stable = settledNode === document.querySelector('[data-event-index="1"]');
            const current = layer.querySelector('.current')?.dataset.eventIndex;
            const played = [...layer.querySelectorAll('.played')].map(n => n.dataset.eventIndex);
            await status(1);
            return { stable, current, played, seekBack: layer.querySelector('.current')?.dataset.eventIndex,
                playedAfterSeek: layer.querySelectorAll('.played').length, initialNode: Boolean(node) };
        });
        assert.equal(snapshot.stable, true, 'ordinary status and mismatched timed totals must not recreate notation');
        assert.equal(snapshot.current, '3');
        assert.deepEqual(snapshot.played, ['1', '2']);
        assert.equal(snapshot.seekBack, '1');
        assert.equal(snapshot.playedAfterSeek, 0);
        console.log('PIANO_SHEET_OVERLAY_INCREMENTAL_OK');
    } finally { await page.close(); }
}


async function probeProgressDispatch(browser) {
    const page = await browser.newPage();
    try {
        await page.setContent('<main id="host"><section data-audioflix-piano data-piano-view="frontend" data-running="true"><div data-piano-frontend><header class="piano-frontend-header"></header></div><iframe data-piano-frame></iframe></section></main>');
        await page.evaluate(() => {
            window.transportScans = 0;
            window.baseRefreshCalls = 0;
            window.EveAudioflixPianoFrontend = {
                mount() {}, sync() {}, handleAction() {},
                refresh(force) { window.baseRefreshCalls += force ? 10 : 1; },
                serviceOrigin: () => 'http://127.0.0.1:8771',
                syncControls() { window.transportScans += 1; }, syncPlayback() { window.transportScans += 1; }
            };
        });
        await page.addScriptTag({ content: fs.readFileSync(path.join(repo, 'js/modules/features/audioflix/audioflix.piano.frontend.ports.js'), 'utf8') });
        const result = await page.evaluate(() => {
            Object.defineProperty(document, 'hasFocus', { value: () => false });
            window.EveAudioflixPianoFrontend.mount(document.querySelector('#host'));
            const ports = window.EveAudioflixPianoFrontendPorts;
            const live = [];
            let staticUpdates = 0;
            ports.subscribe(({ progress }) => { if (progress) live.push(progress.index); });
            ports.subscribe(() => { staticUpdates += 1; }, { progress: false });
            const send = data => window.dispatchEvent(new MessageEvent('message', {
                source: document.querySelector('iframe').contentWindow, origin: 'http://127.0.0.1:8771',
                data: { type:'piano:eveos-port-update', ...data }
            }));
            send({ progress: { status:'playing', index:1, total:100 }, controls: { internal:false } });
            staticUpdates = 0; window.transportScans = 0;
            for(let index=2;index<=30;index++)send({ progress: { status:'playing', index, total:100 } });
            const during = { staticUpdates, scans:window.transportScans, live:live.slice(),
                label:document.querySelector('[data-pxp-event-count]').textContent,
                visible:getComputedStyle(document.querySelector('[data-piano-frontend] > header')).display !== 'none' };
            send({ queue:{ items:[{ queueId:'fixture', label:'Fixture' }] } });
            send({ progress: { status:'complete', index:100, total:100 } });
            const controlsMounted = Boolean(document.querySelector('[data-pxp-workspace-body] > details.piano-pxp-controls'));
            const workspaceSummary = document.querySelector('details.piano-pxp-workspace > summary')?.textContent || '';
            const eventsAriaLabel = document.querySelector('details.piano-pxp-events')?.getAttribute('aria-label') || '';
            const sentActions = [];
            const refreshActions = [];
            const origPost = document.querySelector('iframe').contentWindow.postMessage;
            document.querySelector('iframe').contentWindow.postMessage = (msg) => {
                if (msg && msg.type === 'eveos:piano-frontend-port-command') sentActions.push(msg.action);
            };
            window.EveAudioflixPianoFrontend.sync(document.querySelector('#host'));
            document.querySelector('iframe').contentWindow.postMessage = (msg) => {
                if (msg && msg.type === 'eveos:piano-frontend-port-command') refreshActions.push(msg.action);
            };
            window.EveAudioflixPianoFrontend.refresh(true);
            document.querySelector('iframe').contentWindow.postMessage = origPost;
            return { during, finalStatic:staticUpdates, finalIndex:live.at(-1), finalState:ports.snapshot().progress.status,
                controlsMounted, workspaceSummary, eventsAriaLabel, syncActions:sentActions,
                refreshActions, baseRefreshCalls:window.baseRefreshCalls };
        });
        assert.deepEqual(result.during, {
            staticUpdates:0, scans:0, live:Array.from({length:30},(_,index)=>index+1),
            label:'30 / 100 events', visible:true,
        });
        assert.equal(result.controlsMounted, true, 'extended controls details panel must mount in workspace body');
        assert.match(result.workspaceSummary, /Player controls & library tools/, 'workspace summary label must render');
        assert.equal(result.eventsAriaLabel, 'Live Piano event progress', 'events details panel must preserve aria-label');
        assert.ok(result.syncActions.includes('controls:get') && result.syncActions.includes('queue:get'),
            'front.sync must refresh controls and queue from the iframe');
        assert.equal(result.baseRefreshCalls, 10, 'front.refresh(true) must forward force to base refresh');
        assert.ok(result.refreshActions.includes('controls:get') && result.refreshActions.includes('queue:get'),
            'front.refresh(true) must re-request controls and queue from the iframe');
        assert.equal(result.finalStatic, 2, 'queue updates and completion must still reach static consumers');
        assert.equal(result.finalIndex, 100);
        assert.equal(result.finalState, 'complete');
        console.log('PIANO_PROGRESS_DISPATCH_OK foreground_independent_live_ticks=29 repeated_static_renders=0');
    } finally { await page.close(); }
}

async function probeFrontendPageAndQueueIsolation(browser) {
    const page = await browser.newPage();
    const source = (name, pathName) => fs.readFileSync(process.env.PIANO_PRE_FIX
        ? path.join(process.env.PIANO_PRE_FIX, name) : path.join(repo, pathName), 'utf8');
    try {
        await page.setContent('<main id="host"><div data-piano-frontend><header class="piano-frontend-header"></header></div></main>'
            + '<ol class="audioflix-provider-queue-list"><li>First</li><li>Second</li></ol>');
        await page.evaluate(() => {
            window.EveAudioflixPianoFrontend = { mount() {}, handleAction() {}, getSongs: () => [] };
            window.EveAudioflixPianoFrontendPorts = { subscribe: receive => { window.progressUpdate = receive; } };
            window.queueScans = 0;
            const query = document.querySelectorAll.bind(document);
            document.querySelectorAll = selector => {
                if (selector === '.audioflix-provider-queue-list') window.queueScans++;
                return query(selector);
            };
        });
        await page.addScriptTag({ type: 'module', content: source('sheet_progress.js', 'tools/Piano-Auto-Player/web/sheet_progress.js') });
        await page.waitForFunction(() => window.PianoSheetProgressProjection);
        await page.addScriptTag({ content: source('audioflix.queue.reorder.js', 'js/modules/features/audioflix/audioflix.queue.reorder.js') });
        await page.addScriptTag({ content: fs.readFileSync(path.join(repo, 'js/modules/features/audioflix/audioflix.piano.frontend.media.js'), 'utf8') });
        const result = await page.evaluate(async () => {
            window.EveAudioflixPianoFrontend.mount(document.querySelector('#host'));
            const preview = document.querySelector('[data-pxm-sheet-preview]');
            // 1,954 playable events and a long sheet, with the notation actively open.
            preview.closest('details').open = true;
            preview.closest('.piano-pxm-now').open = true;
            const sheet = 'abcd  efgh  ijkl  mnop  '.repeat(122) + 'ab';
            const total = 1954;
            const patches = { pages: 0, highlighted: 0, seekStable: false };
            const build = window.PianoSheetProgressProjection.buildPreview;
            const send = index => {
                const p = build(sheet, 'letter_grid', index, total, 600);
                window.progressUpdate({ media:{ current:{id:'fixture'}, durationMs:200000 },
                    progress:{status:'playing', index, total, sheetPreview:p.text,
                        sheetHighlight:{start:p.currentStart,end:p.currentEnd}, sheetEvents:p.events} });
            };
            send(235);
            await Promise.resolve();
            window.queueScans = 0;
            const counter = new MutationObserver(records => {
                patches.pages += records.filter(r => r.target === preview && r.removedNodes.length).length;
            });
            counter.observe(preview, { childList: true });
            const selected = preview.querySelector('[data-pxm-event-index="235"]');
            selected?.focus();
            for(let index=236;index<=250;index++){
                send(index);
                await Promise.resolve();
                if (Number(preview.querySelector('.piano-pxm-sheet-current')?.dataset.pxmEventIndex) === index) patches.highlighted++;
            }
            patches.seekStable = !!selected && document.activeElement === selected;
            const globalScans = window.queueScans;
            const queue = document.querySelector('.audioflix-provider-queue-list');
            const item = document.createElement('li'); item.textContent = 'Third'; queue.append(item);
            await Promise.resolve();
            return { ...patches, globalScans, addedItemHasControls: !!item.querySelector('[data-queue-move]'),
                priorItemCanMoveDown: !queue.children[1].querySelector('[data-queue-move="1"]').disabled };
        });
        console.log('PIANO_FRONTEND_PAGE_CHURN', JSON.stringify(result));
        assert.deepEqual(result, { pages:0, highlighted:15, seekStable:true, globalScans:0,
            addedItemHasControls:true, priorItemCanMoveDown:true });
    } finally { await page.close(); }
}

async function probeUnchangedLibraryRefresh(browser) {
    const page = await browser.newPage();
    try {
        await page.route('http://127.0.0.1:8765/*', r => r.fulfill({contentType:'text/html',body:'<main id="host"><div data-audioflix-piano data-running="true" data-piano-view="frontend"><section data-piano-frontend></section><iframe data-piano-frame src="http://127.0.0.1:8771/piano-test"></iframe></div></main>'}));
        await page.route('http://127.0.0.1:8771/piano-test', r => r.fulfill({contentType:'text/html',body:`<script>
          let title = 'Song';
          window.renameFixture = () => { title = 'Renamed song'; };
          addEventListener('message', e => {
            if (e.data?.type !== 'eveos:piano-frontend-command') return;
            e.source.postMessage({type:'piano:eveos-frontend-response',id:e.data.id,status:'idle',
              songs:[{id:'fixture',title}],authoritative:true},e.origin);
          });
        </script>`}));
        await page.goto('http://127.0.0.1:8765/piano-test');
        const pathName = process.env.PIANO_LIBRARY_BEFORE || path.join(repo, 'js/modules/features/audioflix/audioflix.piano.frontend.js');
        await page.addScriptTag({ content: fs.readFileSync(pathName, 'utf8') });
        await page.evaluate(() => {
            window.listReplies = 0;
            window.cacheWrites = 0;
            window.IDBStore = {set: () => { window.cacheWrites++; }};
            addEventListener('message', e => {if(e.data?.songs)window.listReplies++;});
            window.EveAudioflixPianoFrontend.mount(document.querySelector('#host'));
            window.EveAudioflixPianoFrontend.refresh(true);
        });
        await page.waitForFunction(() => document.querySelector('.piano-frontend-song'));
        await page.evaluate(() => {
            window.firstSong = document.querySelector('.piano-frontend-song');
            window.EveAudioflixPianoFrontend.refresh(true);
        });
        await page.waitForFunction(() => window.listReplies >= 2);
        const same = await page.evaluate(() => ({
            preserved: window.firstSong === document.querySelector('.piano-frontend-song'),
            writes: window.cacheWrites
        }));
        assert.deepEqual(same,{preserved:true,writes:1},'unchanged library reply keeps existing cards and offline cache');
        await page.frame({url:'http://127.0.0.1:8771/piano-test'}).evaluate(() => window.renameFixture());
        await page.evaluate(() => window.EveAudioflixPianoFrontend.refresh(true));
        await page.waitForFunction(() => document.querySelector('.piano-frontend-song strong')?.textContent === 'Renamed song');
        assert.equal(await page.evaluate(() => window.cacheWrites),2);
        console.log('PIANO_LIBRARY_REFRESH_OK identical_card_retained=true repeated_cache_writes=0 real_rename=PASS');
    } finally { await page.close(); }
}

(async () => {
    const browser = await chromium.launch({ headless: true, executablePath: process.env.PW_EXECUTABLE_PATH });
    try {
        await probeUnchangedLibraryRefresh(browser);
        await probeFrontendPageAndQueueIsolation(browser);
        await probeProgressChurn(browser);
        await probeSheetOverlayChurn(browser);
        await probeProgressDispatch(browser);
        for (const width of [1600, 1080, 760, 480]) await probe(browser, width);
        console.log('EVEOS_PIANO_VIEW_SPLIT_BROWSER_PASS');
    } finally {
        await browser.close();
    }
})().catch(err => { console.error(err.stack || err); process.exitCode = 1; });
