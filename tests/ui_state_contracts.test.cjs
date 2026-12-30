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

test('header controls preserve zero spacing through reopening and changing another setting', () => {
    const fields = {};
    const config = { headerMode: 'greeting', headerControls: {} };
    const document = {
        getElementById: id => fields[id],
        body: { insertAdjacentHTML(where, markup) {
            for (const [, id] of markup.matchAll(/id="([^"]+)"/g)) {
                fields[id] = {
                    style: { setProperty() {} }, classList: { add() {}, remove() {} },
                    addEventListener(name, callback) { this[name] = callback; }
                };
            }
        } }
    };
    const folder = 'js/modules/features/header-controls/';
    const ctx = load(folder + 'hc-state.js', { config, document, console: { warn() {} } });
    runFile(ctx, folder + 'hc-ui.js');
    assert.equal(ctx.openHeaderControlsModal, undefined);
    runFile(ctx, folder + 'hc-ui.form.js');
    runFile(ctx, folder + 'hc-ui.js');
    ctx.openHeaderControlsModal();
    const { hcLetterSpacing, hcLetterSpacingValue, hcShowDate, hcPreview, headerControlsModal } = fields;
    assert.equal(headerControlsModal.style.display, 'flex');
    hcLetterSpacing.value = '0';
    hcLetterSpacing.input();
    assert.equal(config.headerControls.letterSpacing, 0);
    ctx.closeHeaderControlsModal();
    assert.equal(headerControlsModal.style.display, 'none');
    ctx.openHeaderControlsModal();
    assert.equal(hcLetterSpacing.value, '0');
    assert.equal(hcLetterSpacingValue.textContent, '0px');
    assert.equal(hcPreview.style.letterSpacing, '0px');
    hcShowDate.checked = false;
    hcShowDate.change();
    assert.equal(config.headerControls.showDate, false);
    assert.equal(config.headerControls.letterSpacing, 0);
});

test('header controls can be read before the config arrives without retaining temporary edits', () => {
    const ctx = load('js/modules/features/header-controls/hc-state.js');
    const state = ctx.EveOS.HeaderControls.State;
    const early = state.getSettings();
    assert.equal(early.afternoonMessage, 'Good Afternoon');
    early.afternoonMessage = 'changed by caller';
    assert.equal(state.updateSettings({ afternoonMessage: ' Preview ' }).afternoonMessage, 'Preview');
    assert.equal(state.getSettings().afternoonMessage, 'Good Afternoon');
    ctx.config = { headerMode: 'clock', headerControls: { afternoonMessage: '  Welcome back  ' } };
    assert.equal(state.getSettings().afternoonMessage, 'Welcome back');
    assert.equal(ctx.config.headerMode, 'clock');
    assert.equal(state.updateSettings({ afternoonMessage: '  ' }).afternoonMessage, 'Good Afternoon');
    assert.equal(ctx.config.headerControls.afternoonMessage, 'Good Afternoon');
});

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

test('hydration marker preferences survive startup before the body is mounted', () => {
    const ctx = load('js/modules/features/dashboard-hydration-memory/dashboard-hydration-memory.markers.js',
        { document: { body: null } });
    const ns = ctx.EveDashboardHydrationMemory;
    assert.deepEqual(plain(ns.getMarkerVisibility()), { card: false, bookmark: false });
    const memory = {};
    ns.ensureMemory = () => memory;
    assert.equal(ns.setMarkerVisibility('cards', true), memory);
    assert.equal(ns.getMarkerVisibility('card'), true);
    const classes = new Map();
    ctx.document.body = { classList: { toggle: (name, on) => classes.set(name, on) } };
    ns.applyMarkerPreferences(memory);
    assert.equal(classes.get('show-hydration-card-markers'), true);
    assert.equal(classes.get('show-hydration-bookmark-markers'), false);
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

test('bookmark popup bootstrap retires failed owned scripts and allows a bounded retry', async () => {
    const scripts = [], timers = new Set();
    const element = tag => ({tag,dataset:{},removed:false,
        remove(){this.removed=true;},
        getAttribute(key){return this[key]||'';},
        handlers:new Map(),addEventListener(name,fn){this.handlers.set(name,fn);},
        removeEventListener(name,fn){if(this.handlers.get(name)===fn)this.handlers.delete(name);}});
    const page = {
        querySelector:()=>null,
        querySelectorAll:selector=>selector.startsWith('script')?scripts.filter(s=>!s.removed):[],
        createElement:element,
        head:{appendChild(node){if(node.tag==='script')scripts.push(node);}}
    };
    const schedule = fn => { const task={fn}; timers.add(task); return task; };
    const ctx = load('js/modules/modals/modal-bookmark-focus.view.core.js',{
        document:page,console:{warn(){}},
        setTimeout:schedule,clearTimeout:task=>timers.delete(task),
        setInterval:schedule,clearInterval:task=>timers.delete(task)
    });
    const api = ctx.EveBookmarkFocus;
    const first = api.ensurePopupViewerRuntime();
    assert.equal(api.ensurePopupViewerRuntime(),first,'Concurrent requests should share bootstrap');
    scripts[0].onerror();
    assert.equal(await first,false);
    assert.equal(scripts[0].removed,true,'A failed owned script must not block retry');
    const second = api.ensurePopupViewerRuntime();
    assert.equal(scripts.length,2,'Retry should load immediately, not wait on a failed script');
    assert.equal(timers.size,1,'A stalled owned script needs a bounded timeout');
    for(const timer of [...timers])timer.fn();
    assert.equal(await second,false);
    assert.equal(scripts[1].removed,true);
    assert.equal(timers.size,0);
    const third=api.ensurePopupViewerRuntime();
    Object.assign(ctx,{PopupHistory:{},PopupConfirmation:{},PVUI:{},PVLoader:{},PVState:{},PopupViewer:{},
        PopupManager:{_initialized:true,openPopup(){return true;}}});
    scripts[2].onload();
    assert.equal(await third,true,'A later valid load must recover');
    assert.equal(timers.size,0,'Successful script must release its deadline');
    assert.equal(scripts.filter(s=>!s.removed).length,1);
    delete ctx.PopupHistory; delete ctx.PopupManager;
    const fourth=api.ensurePopupViewerRuntime(), existing=scripts[2];
    const queuedPoll=[...timers][0], queuedError=existing.handlers.get('error');
    queuedError(); queuedError(); queuedPoll.fn();
    assert.equal(scripts.length,4,'Queued timeout/error must share one recovery injection');
    assert.equal(existing.handlers.size,0);
    assert.equal(existing.removed,false,'Do not delete an existing script owned by another loader');
    scripts[3].onerror();
    assert.equal(await fourth,false);
    assert.equal(scripts[3].removed,true);
    assert.equal(timers.size,0);
});
