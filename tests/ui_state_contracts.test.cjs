'use strict';
// State and rendering contracts for classic scripts in an isolated browser realm.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const plain = (value) => JSON.parse(JSON.stringify(value));

function runFile(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

// Start the complete loader through DOMContentLoaded. Advance only timers the
// loader scheduled, keeping script completion independent of insertion order.
function boot(scripts, href = 'file:///fixture/EveOS.html') {
    const appended = [], timers = [], events = {}, idle = [];
    let now = 100, initializations = 0;
    const ctx = load('js/script-loader.js', {
        URL, location: new URL(href), Date: { now: () => now },
        EveModuleManifest: { scripts }, EveCoreStartupAdmission: () => true,
        EveScriptLoaderBootstrap: { getReloadAttempts: () => 0, clearReloadAttempts() {} },
        performance: { mark() {}, measure() {}, now: () => now },
        loadData: () => true, ScraperInit: { init() { initializations++; } },
        addEventListener(name, fn) { events[name] = fn; },
        requestIdleCallback(fn) { idle.push(fn); },
        setTimeout(fn, ms) { const task = { fn, ms }; timers.push(task); return task; },
        clearTimeout(task) { timers.splice(timers.indexOf(task), 1); },
        document: {
            readyState: 'loading', visibilityState: 'visible',
            addEventListener(name, fn) { events[name] = fn; },
            body: { addEventListener() {}, getElementsByTagName: () => [] },
            head: { appendChild: element => appended.push(element) },
            createElement: () => ({ async: true })
        }
    });
    const settle = () => new Promise(resolve => setImmediate(resolve));
    return { ctx, appended, events, timers, idle, settle, count: () => initializations,
        async advance(ms) {
            const task = timers.shift();
            assert.equal(task?.ms, ms);
            now += ms;
            task.fn();
            await settle();
        }
    };
}

test('file bootstrap yields between ordered batches and waits for the slowest script before advancing', async () => {
    const files = Array.from({ length: 80 }, (_, i) => 'js/part-' + i + '.js');
    const b = boot(files);
    const ready = b.events.DOMContentLoaded();
    for (let i = 0; i < files.length; i += 12) {
        const batch = b.appended.slice(i);
        assert.deepEqual(batch.map(s => s.src), files.slice(i, i + 12));
        assert.ok(batch.every(s => s.async === false));
        for (const script of batch.slice(1).reverse()) script.onload();
        await b.settle();
        assert.equal(b.timers.length, 0);
        assert.equal(b.count(), 0);
        batch[0].onload();
        await b.settle();
        if (i + 12 < files.length) await b.advance(3);
    }
    await ready;
    assert.equal(b.count(), 1);
    const remote = boot(files, 'https://example.test/');
    const done = remote.events.DOMContentLoaded();
    assert.deepEqual(remote.appended.map(s => s.src), files);
    remote.appended.forEach(s => s.onload());
    await done;
});

test('deferred loader pauses when hidden or rendering and resumes once with accurate failure counts', async () => {
    const files = Array.from({ length: 5 }, (_, i) => 'js/scraper/part-' + i + '.js');
    const b = boot([files[0], 'js/core.js', ...files.slice(1)]);
    const ready = b.events.DOMContentLoaded();
    assert.deepEqual(b.appended.map(s => s.src), ['js/core.js']);
    b.appended[0].onload();
    await ready;
    b.ctx.document.visibilityState = 'hidden';
    b.idle.shift()();
    const state = b.ctx.__EVE_DEFERRED_SCRIPT_STATE;
    assert.equal(state.pausedReason, 'hidden');
    b.ctx.document.visibilityState = 'visible';
    b.ctx._eveDashRenderPending = true;
    await b.advance(1200);
    assert.equal(state.pausedReason, 'dashboard-render');
    assert.equal(b.appended.length, 1);
    b.ctx._eveDashRenderPending = false;
    await b.advance(800);
    assert.equal(state.pausedReason, '');
    b.idle.shift()();
    await b.settle();
    assert.deepEqual(b.appended.slice(1).map(s => s.src), files.slice(0, 4));
    assert.deepEqual([state.batchSize, state.remaining, state.phase], [4, 5, 'normal']);
    b.appended[1].onerror({});
    b.appended.slice(2).forEach(s => s.onload());
    await b.settle();
    assert.deepEqual([state.loaded, state.failed, state.remaining, state.lastPauseMs], [3, 1, 1, 300]);
    assert.equal(b.count(), 0);
    const completion = b.ctx.__loadDeferredScriptsNow();
    await b.advance(300);
    assert.deepEqual(b.appended.slice(1).map(s => s.src), files);
    b.appended.at(-1).onload();
    await completion;
    assert.deepEqual([state.loaded, state.failed, state.remaining, b.count()], [4, 1, 0, 1]);
    assert.equal(b.ctx.__eveAllScriptsLoaded, true);
    assert.ok(state.completedAt > state.startedAt);
});

function load(rel, globals = {}) {
    const ctx = vm.createContext({ ...globals });
    ctx.window = ctx;
    runFile(ctx, rel);
    return ctx;
}

test('header controls normalize stored settings, clamp sizes and repair the header mode', () => {
    let saves = 0;
    const config = { headerMode: 'banner', headerControls: {
        showDate: 0, use24HourClock: 'yes', includeName: undefined, morningMessage: '   ', eveningMessage: ' Night ',
        fontFamily: '', fontSize: 500, letterSpacing: -3, textColor: '  #fff ', effect: '', effectColor: null
    } };
    const ctx = load('js/modules/features/header-controls/hc-state.js', { config, saveConfig: () => { saves += 1; } });
    const state = ctx.EveOS.HeaderControls.State;
    const s = plain(state.getSettings());
    assert.equal(config.headerMode, 'greeting', 'an unknown header mode falls back to greeting');
    assert.equal(s.showDate, true, 'only an explicit false hides the date');
    assert.equal(s.use24HourClock, true);
    assert.equal(s.includeName, true);
    assert.equal(s.morningMessage, 'Good Morning');
    assert.equal(s.eveningMessage, 'Night');
    assert.equal(s.fontFamily, state.DEFAULTS.fontFamily);
    assert.equal(s.fontSize, 120);
    assert.equal(s.letterSpacing, 0);
    assert.equal(s.textColor, '#fff');
    assert.equal(s.effect, 'none');
    assert.equal(s.effectColor, '#00d4ff');

    const updated = plain(state.updateSettings({ fontSize: 'big', showDate: false, letterSpacing: 7.5 }));
    assert.equal(updated.fontSize, 56, 'a non-numeric size falls back to the default');
    assert.equal(updated.showDate, false);
    assert.equal(updated.letterSpacing, 7.5);
    assert.equal(saves, 1);
    config.headerMode = 'clock';
    state.getSettings();
    assert.equal(config.headerMode, 'clock', 'clock is a valid mode and is kept');
    assert.deepEqual(plain(state.resetSettings()), plain(state.DEFAULTS));
    assert.equal(saves, 2);
});

test('workshop density resets spacing and a wider viewport seeds only new trails', () => {
    const { ctx, elements, evaluate, ink } = workshop();
    const controls = { style: {}, setAttribute(key, value) { this[key] = value; } };
    Object.assign(elements, {
        customCharSetControls: { style: {} }, customCharInput: { value: 'M' }, densityValue: {},
        characterGrid: { appendChild() {} }, characterChangeIntervalControls: controls
    });
    ctx.updateCharacterSet('custom');
    assert.equal(controls['aria-disabled'], 'true');
    assert.ok(elements.lineChangeSlider.disabled);
    assert.deepEqual(plain(evaluate('rainDropsChars')), Array(5).fill('M'));
    ctx.updateDensity('1');
    assert.deepEqual(plain(evaluate('columnGaps')), Array(5).fill(17));
    ctx.updateCharacterSet('binary');
    assert.equal(controls['aria-disabled'], 'false');
    assert.equal(elements.lineChangeSlider.disabled, false);
    assert.equal(elements.customCharSetControls.style.display, 'none');
    evaluate('Math.random = () => 42.5 / 64');
    ctx.innerWidth = 119;
    ctx.resizeCanvases();
    assert.deepEqual(plain(evaluate('rainDrops.slice(0, 5)')), [1, 1, 1, 1, 1]);
    assert.deepEqual(ink.map(({ x, y }) => [x, y]), [[93.5, 17], [93.5, 0], [110.5, 17], [110.5, 0]]);
});

test('file boot holds external scripts for a large live library until forced and times out the remote load', async () => {
    const b = boot(['https://cdn.example.test/plugin.js']);
    b.ctx.getLiveLinks = () => Array(3500);
    let onClick, closed = 0;
    b.ctx.closeAllMenus = () => { closed++; };
    b.ctx.document.body.addEventListener = (name, handler) => { if (name === 'click') onClick = handler; };
    b.ctx.loadData = () => { onClick(); return true; };
    const ready = b.events.DOMContentLoaded();
    assert.equal(b.appended.length, 0);
    await ready;
    assert.equal(closed, 1, 'the body listener is active before hydration');
    b.idle.shift()();
    const state = b.ctx.__EVE_DEFERRED_SCRIPT_STATE;
    assert.equal(state.pausedReason, 'large-pack-startup-hold');
    await b.advance(1200);
    assert.equal(b.appended.length, 0);
    const completion = b.ctx.__loadDeferredScriptsNow();
    await b.advance(800);
    assert.deepEqual(b.appended.map(s => s.src), ['https://cdn.example.test/plugin.js']);
    const script = b.appended[0];
    const removed = [];
    script.parentNode = { removeChild(node) { removed.push(node); } };
    await b.advance(45000);
    await completion;
    assert.deepEqual(removed, [script]);
    assert.deepEqual([script.onerror, script.onload], [null, null]);
    assert.deepEqual([state.loaded, state.failed, state.remaining], [0, 1, 0]);
    assert.equal(b.count(), 1);
});

function matrix(config) {
    return load('js/modules/features/matrix-workshop/matrix-workshop.scope.js', { config }).EveMatrixWorkshop;
}

function workshop() {
    const copies = [], ink = [];
    function canvas() {
        const stack = [];
        const pen = {
            setTransform(...values) { this.transform = values; },
            save() { stack.push({ transform: this.transform, textAlign: this.textAlign }); },
            restore() { Object.assign(this, stack.pop()); },
            drawImage(source, ...rect) { copies.push({ source, rect, transform: this.transform }); },
            createLinearGradient(...axis) {
                const stops = [];
                return { axis, stops, addColorStop: (at, color) => stops.push([at, color]) };
            },
            measureText: () => ({ actualBoundingBoxDescent: 3 }),
            fillText(char, x, y) { ink.push({ x, y, align: this.textAlign }); }
        };
        return { style: {}, getContext: () => pen };
    }
    const elements = {
        matrix: canvas(), gridCanvas: canvas(), interactiveParticleCanvas: canvas(),
        gradientPresetSelect: { value: 'cyber' }, minLineChange: { value: '3' },
        maxLineChange: { value: '10' }, lineChangeSlider: { value: '1', style: {} }
    };
    const script = name => 'tools/workshop/matrix-workshop.runtime.' + name + '.js';
    const ctx = load(script('core'), {
        innerWidth: 80, innerHeight: 64, devicePixelRatio: 2,
        document: { readyState: 'loading', getElementById: id => elements[id],
            createElement: canvas, addEventListener() {} },
        addEventListener() {}, startAnimation() {}, buildDotGrid() {}
    });
    for (const name of ['appearance', 'resize', 'movement']) runFile(ctx, script(name));
    return { ctx, elements, copies, ink, evaluate: code => vm.runInContext(code, ctx) };
}

test('workshop spacing scales with density and low-intensity sway groups three columns', () => {
    const { ctx, evaluate } = workshop();
    evaluate('density = 10; columnPhases = [0, Math.PI / 2, Math.PI, 0]');
    assert.equal(ctx.adjustDensity(4, 'continuous'), 8);
    assert.equal(ctx.adjustDensity(4, 'dense'), 24);
    evaluate('density = 1');
    assert.equal(ctx.adjustDensity(1, 'dense'), 3);
    assert.equal(ctx.calculateColumnMovement(1, 0, 0), 0);
    assert.deepEqual([0, 1, 2, 3].map(i => ctx.calculateColumnMovement(i, 0, 5)), [0, 0, 0, 15]);
    assert.equal(ctx.calculateColumnMovement(1, 0, 10), 15);
});

test('workshop preset gradients span CSS pixels and interval bounds update the live rate', () => {
    const { ctx, elements, evaluate } = workshop();
    const pen = elements.matrix.getContext('2d');
    ctx.toggleGradient(true);
    assert.deepEqual(pen.fillStyle.axis, [0, 0, 80, 64]);
    assert.deepEqual(pen.fillStyle.stops, [[0, '#ff00ff'], [0.5, '#00ffff'], [1, '#ff4500']]);
    ctx.updateGradientPreset('custom');
    assert.deepEqual(pen.fillStyle.stops, [[0, '#0f0'], [0.5, '#00ff88'], [1, '#0f0']]);
    ctx.toggleGradient(false);
    assert.deepEqual(ctx.createGradient(pen).stops, [[0, '#0f0'], [1, '#0f0']]);
    const slider = elements.lineChangeSlider;
    ctx.updateLineChangeRange();
    assert.deepEqual([slider.min, slider.max, slider.style.width, slider.value, evaluate('lineChangeRate')],
        [3, 10, '210px', 3, 3]);
    slider.value = '15';
    ctx.updateLineChangeRange();
    assert.deepEqual([slider.value, evaluate('lineChangeRate')], [10, 10]);
});

test('workshop resize crops native pixels, preserves heads and seeds centered rain only below the old view', () => {
    const { ctx, elements, copies, ink, evaluate } = workshop();
    evaluate("rainOpeningWave = false; rainDrops[0] = 3; selectedChars.add('M'); columnSpeeds[0] = 2");
    Object.assign(ctx, { innerWidth: 49, innerHeight: 128, devicePixelRatio: 1.5 });
    ctx.resizeCanvases();
    for (const canvas of [elements.matrix, elements.gridCanvas, elements.interactiveParticleCanvas]) {
        assert.deepEqual([canvas.width, canvas.height, canvas.style.width, canvas.style.height], [74, 192, '49px', '128px']);
        assert.deepEqual(canvas.getContext('2d').transform, [1.5, 0, 0, 1.5, 0, 0]);
    }
    assert.equal(copies.length, 2);
    assert.equal(copies[0].source, elements.matrix);
    assert.deepEqual([copies[1].source.width, copies[1].source.height], [160, 128]);
    assert.deepEqual(copies[1].rect, [0, 0, 98, 128, 0, 0, 74, 96]);
    assert.deepEqual(copies[1].transform, [1, 0, 0, 1, 0, 0]);
    assert.deepEqual(plain(evaluate('[rainDrops[0], rainDrops.length, columnSpeeds[0], columnSpeeds.length]')), [3, 4, 2, 4]);
    assert.ok(ink.length && ink.every(glyph => glyph.align === 'center' && glyph.y > 64 && glyph.y < 128));
    assert.ok(ink.some(glyph => glyph.x === 8 && glyph.y === 124.75));
    ctx.resizeCanvases();
    assert.equal(copies.length, 2, 'an unchanged buffer needs no snapshot');
});

const workspaces = [
    { id: 'main', name: 'Main', subTabs: [
        { id: 'kids', name: 'Kids', subTabs: [{ id: 'deep', name: 'Deep' }] },
        { id: 'secret', name: 'Secret', hiddenInParent: true }
    ] },
    { id: 'Short', name: 'Shortcut', linkedTo: 'loopA' },
    { id: 'loopA', name: 'Loop A', linkedTo: 'loopB', subTabs: [{ id: 'aChild' }] },
    { id: 'loopB', name: 'Loop B', linkedTo: 'LOOPA', hideSubTabs: true, subTabs: [{ id: 'bChild' }] }
];

test('matrix scope normalizes requests and labels each scope', () => {
    const m = matrix({ activeWorkspace: 'kids', workspaces });
    assert.deepEqual(plain(m.normalizeScope({ scope: 'bogus', workspaceIds: [' a ', 'a', '', 'b'] })),
        { scope: 'workspace', workspaceId: 'kids', workspaceIds: ['a', 'b'], categoryName: '', scopeLabel: '' });
    assert.equal(m.getScopeLabel({ scope: 'all' }), 'Whole Datapack');
    assert.equal(m.getScopeLabel({ scope: 'all', workspaceIds: ['main'] }), 'Selected Tabs');
    assert.equal(m.getScopeLabel({ scope: 'card', workspaceId: 'deep', categoryName: 'Manga' }), 'Deep / Manga');
    assert.equal(m.getScopeLabel({ scope: 'workspace', workspaceId: 'MAIN' }), 'Main / Tab Scope');
});

test('matrix scope shows visible descendants with relative depth and follows shortcuts without looping', () => {
    const m = matrix({ workspaces });
    const shown = plain(m.resolveDisplayWorkspaces({ scope: 'workspace', workspaceId: 'kids' }));
    assert.deepEqual(shown.map((w) => [w.id, w.depth]), [['kids', 0], ['deep', 1]]);
    assert.deepEqual(plain(m.resolveDisplayWorkspaces({ scope: 'workspace', workspaceId: 'main' })).map((w) => w.id),
        ['main', 'kids', 'deep'], 'tabs hidden in their parent stay out');
    assert.deepEqual(plain(m.resolveDisplayWorkspaces({ scope: 'all', workspaceIds: ['DEEP', 'short'] })).map((w) => w.id), ['deep', 'Short']);
    assert.equal(plain(m.resolveDisplayWorkspaces({ scope: 'workspace', workspaceId: 'gone' }))[0].name, 'gone');

    const shortcut = plain(m.resolveDisplayWorkspaces({ scope: 'all' })).find((w) => w.id === 'Short');
    assert.equal(shortcut.isShortcut, true);
    assert.deepEqual([...m.resolveContentWorkspaceIds(shortcut)].sort(), ['Short', 'aChild', 'loopA', 'loopB']);
    assert.deepEqual([...m.resolveContentWorkspaceIds({ id: 'main' })], ['main']);
});

test('matrix counts a visible tab only once when a sibling shortcut uses a different case', () => {
    const m = matrix({ workspaces: [{ id: 'root', subTabs: [
        { id: 'shortcut', linkedTo: 'BOOKS' }, { id: 'books' }
    ] }] });
    const ids = m.resolveContentWorkspaceIds({ id: 'view', linkedTo: 'root' });
    assert.deepEqual([...ids].sort(), ['books', 'root', 'shortcut', 'view']);
});

test('social manager helpers build safe popup targets and only embed local or proxied viewers', async () => {
    const warnings = [];
    const ctx = load('js/modules/features/social-manager/social-manager-modal.helpers.js', {
        atob: (s) => Buffer.from(s, 'base64').toString('latin1'), URL, console: { warn: (...a) => warnings.push(a) }
    });
    const h = ctx.EveSocialManagerModalHelpers;
    assert.equal(h.decodeBase64Utf8(Buffer.from('Café ☕').toString('base64')), 'Café ☕');
    assert.equal(h.decodeBase64Utf8(Buffer.from([0xff]).toString('base64')), '\u00ff', 'invalid UTF-8 falls back to raw bytes');
    assert.deepEqual(plain(h.buildSocialPopupDescriptor('12 34', 'x')),
        { title: 'X · 12 34', targetUrl: 'https://x.com/intent/user?user_id=12%2034', realLinkLabel: 'Open Real X' });
    assert.equal(h.buildSocialPopupDescriptor('a/b?c', 'instagram').targetUrl, 'https://instagram.com/a%2Fb%3Fc');
    assert.equal(h.canUseEmbeddedPopupViewer('https://x.com/a', 'http://127.0.0.1:3000/view?u=1'), true);
    assert.equal(h.canUseEmbeddedPopupViewer('http://localhost:3000/p', 'http://localhost:3000/p'), true);
    assert.equal(h.canUseEmbeddedPopupViewer('https://x.com/a', 'https://x.com/a'), false, 'a remote page is never embedded directly');
    assert.equal(h.canUseEmbeddedPopupViewer('', 'http://127.0.0.1/'), false);
    assert.equal(await h.resolvePopupViewerUrl(' https://x.com/a '), 'https://x.com/a');
    ctx.EveOS = { API: { Core: { getPopupViewerUrl: async (u) => 'http://127.0.0.1:3000/popup?u=' + u } } };
    assert.equal(await h.resolvePopupViewerUrl('https://x.com/a'), 'http://127.0.0.1:3000/popup?u=https://x.com/a');
    ctx.EveOS.API.Core.getPopupViewerUrl = async () => { throw new Error('down'); };
    assert.equal(await h.resolvePopupViewerUrl('https://x.com/a'), 'https://x.com/a');
    assert.equal(warnings.length, 1);
});

test('hydration memory markers toggle per kind, mirror to the body and save unless told not to', () => {
    const memory = {}, saves = [], classes = new Map();
    const body = { classList: { toggle: (name, on) => classes.set(name, on) } };
    const ctx = load('js/modules/features/dashboard-hydration-memory/dashboard-hydration-memory.markers.js', { document: { body } });
    const ns = ctx.EveDashboardHydrationMemory;
    assert.equal(ns.setMarkerVisibility('card', true), null, 'nothing happens before memory exists');
    Object.assign(ns, { ensureMemory: () => memory, scheduleSave: (reason) => saves.push(reason) });
    ns.setMarkerVisibility(' Cards ', 1);
    ns.setMarkerVisibility('bookmark', true, { skipSave: true });
    assert.deepEqual({ ...memory }, { showCardMarkers: true, showBookmarkMarkers: true });
    assert.equal(classes.get('show-hydration-card-markers'), true);
    assert.equal(classes.get('show-hydration-bookmark-markers'), true);
    assert.deepEqual(saves, ['dashboard-hydration-memory-markers']);
    ns.setMarkerVisibility('widgets', false);
    assert.equal(saves.length, 1, 'an unknown kind changes and saves nothing');
    ns.setMarkerVisibility('bookmarks', 0);
    assert.equal(ns.getMarkerVisibility('bookmark'), false);
    assert.equal(ns.getMarkerVisibility('cards'), true);
    assert.deepEqual({ ...ns.getMarkerVisibility() }, { card: true, bookmark: false });
    assert.equal(classes.get('show-hydration-bookmark-markers'), false);
});

test('scraped source and result cards keep hostile URLs and titles out of inline handlers', () => {
    const hostile = { source: 'MAL', title: '<b>x</b>', url: 'javascript:alert(1)', coverUrl: "x');alert(1);//",
        genres: ['Drama', 'drama', ' '], tags: [], synonyms: [] };
    const container = { innerHTML: '' }, toasts = [];
    const ctx = load('js/modules/features/sources/source-manager.js', {
        document: { getElementById: (id) => (id === 'link-sources-container' ? container : null) },
        showToast: (msg) => toasts.push(msg)
    });
    assert.equal(ctx.addSource(hostile), true);
    assert.equal(ctx.addSource({ ...hostile, title: 'other' }), false, 'same provider and URL is one source');
    assert.deepEqual(toasts, ['Source Added', 'Source already added']);
    const html = container.innerHTML;
    assert.match(html, /href="#"/, 'a non-http source link is not clickable script');
    assert.match(html, /setupProxiedImage\(this,this\.dataset\.coverUrl,/);
    assert.ok(!html.includes('alert(1);//\','), 'the cover URL never lands inside handler code');
    assert.match(html, /&lt;b&gt;x&lt;\/b&gt;/);
    assert.match(html, /Genre: Drama</);
    ctx.removeSource(0);
    assert.match(container.innerHTML, /No sources attached/);

    const grid = load('js/modules/features/scraper/ui/ui-result-display/components/urd-grid.js').URDGrid;
    const card = grid.createResultCard({ title: "a'); alert(2);//", url: 'javascript:alert(3)', thumbnail: "t');alert(4);//" });
    assert.match(card, /href="#"/);
    assert.match(card, /setupProxiedImage\(this,this\.dataset\.thumb,/);
    assert.match(card, /openPopup\(this\.getAttribute\('href'\), this\.dataset\.title\)/);
    assert.ok(!/alert\([234]\);\/\/'/.test(card), 'no field breaks out of a handler string');
    assert.match(grid.createResultCard({ url: 'https://ok.test/a', title: 'Ok' }), /href="https:\/\/ok\.test\/a"/);
    const list = load('js/modules/features/scraper/ui/ui-result-display/components/urd-list.js').URDList;
    const item = list.createResultListItem({ title: "<i>a'); alert(5);//", url: 'javascript:alert(6)' });
    assert.match(item, /href="#"/);
    assert.match(item, /&lt;i&gt;/);
    assert.ok(!/alert\([56]\);\/\/'/.test(item));
    for (const [api, show] of [[grid, 'displayGridResults'], [list, 'displayListResults']]) {
        const div = { innerHTML: '' };
        api[show]({ '<img src=x onerror=alert(7)>': [{ title: 'r', url: 'https://ok.test' }] }, 'source', div);
        assert.match(div.innerHTML, /&lt;img src=x onerror=alert\(7\)&gt;/, show + ' escapes group titles');
    }
});
