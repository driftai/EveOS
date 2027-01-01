'use strict';
// Quick Pins store, context and dock-visibility contracts in an isolated realm.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const plain = (value) => JSON.parse(JSON.stringify(value));
const FILES = ['core.base', 'core.store', 'core.context', 'core.actions', 'core',
    'main.presentation', 'main.collection', 'main.activation', 'main'];

function realm(pins = [], document) {
    const events = [], saves = [], renders = [];
    const lifecycle = new EventTarget();
    const win = {
        EveQuickPins: {},
        eveState: {
            config: { activeWorkspace: 'main' },
            links: [{ id: 'link-1', title: 'Live Link', url: 'https://live.test', workspace: 'main', category: 'Books' }],
            quickPins: pins
        },
        setTimeout: () => 0,
        clearTimeout() {},
        addEventListener: lifecycle.addEventListener.bind(lifecycle),
        dispatchEvent(event) { events.push(event); }
    };
    win.window = win;
    const ctx = vm.createContext({
        console, window: win, document,
        renderDashboard() { renders.push(win.eveState.quickPins.map(pin => pin.id)); },
        saveData(options) { saves.push(options); },
        CustomEvent: class { constructor(type, init = {}) { this.type = type; this.detail = init.detail; } }
    });
    FILES.forEach((name) => {
        const abs = path.join(ROOT, 'js/modules/features/quick-pins/quick-pins.' + name + '.js');
        vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
    });
    return { qp: win.EveQuickPins, win, lifecycle, events, saves, renders };
}

test('target context rejects missing and non-object pins', () => {
    const { qp } = realm();
    assert.equal(qp.getTargetContext(null), null);
    assert.equal(qp.getTargetContext('pin-1'), null);
});

test('store writes return the stored pins and announce only real changes', () => {
    const { qp, events } = realm();
    const pin = { id: 'p1', targetType: 'bookmark', targetId: 'link-1', scopeType: 'tab', order: 0 };
    const stored = qp._core.writeStore([pin]);
    assert.equal(stored.length, 1);
    assert.equal(stored[0].targetId, 'link-1');
    qp._core.writeStore([pin]);
    qp._core.writeStore([]);
    const updates = events.filter((event) => event.type === 'eve:quick-pins-updated');
    assert.deepEqual(plain(updates.map((event) => event.detail.count)), [1, 0]);
    assert.equal(updates[0].detail.source, 'quick-pins-store');
});

test('removePin returns the remaining pins', () => {
    const { qp } = realm([
        { id: 'p1', targetType: 'bookmark', targetId: 'link-1', scopeType: 'tab', order: 0 },
        { id: 'p2', targetType: 'card', targetId: qpCard('main', 'Books'), scopeType: 'tab', order: 1 }
    ]);
    const remaining = qp.removePin('p1');
    assert.ok(Array.isArray(remaining));
    assert.deepEqual(plain(remaining.map((pin) => pin.id)), ['p2']);
});

function qpCard(workspace, category) {
    return realm().qp.buildCardTargetId(workspace, category);
}

test('card-scoped card pins show only on their own card', () => {
    const target = qpCard('main', 'Books');
    const { qp } = realm([{ id: 'c1', targetType: 'card', targetId: target, scopeType: 'card', order: 0 }]);
    const ids = (focusCategory) => qp.getActiveDockPins({ activeWorkspace: 'main', focusCategory })
        .map((pin) => pin.id);
    assert.deepEqual(plain(ids('Books')), ['c1']);
    assert.deepEqual(plain(ids('Movies')), []);
    assert.equal(qp.setCardScopeType('main', 'Movies', 'tab'), false);
    assert.equal(qp.setCardScopeType('main', 'Books', 'tab'), true);
    assert.deepEqual(plain(ids('Movies')), ['c1']);
});

test('pin edits render immediately and pagehide flushes pending writes exactly once', () => {
    const { qp, lifecycle, saves, renders } = realm();
    const target = qp.buildCardTargetId('main', 'Books');
    qp._core.writeStore([{ id: 'p1', targetType: 'card', targetId: target }]);
    qp.removePin('p1');
    assert.deepEqual(plain(renders), [['p1'], []]);
    assert.equal(saves.length, 0);
    lifecycle.dispatchEvent(new Event('pagehide'));
    assert.equal(saves.length, 1);
    assert.equal(saves[0].source, 'quick-pins-flush');
    assert.equal(saves[0].skipRender, true);
    lifecycle.dispatchEvent(new Event('beforeunload'));
    assert.equal(saves.length, 1);
});

test('the dock inherits only bookmarks from visible children and opens the live link', () => {
    const { qp, win } = realm([
        { id: 'book', targetType: 'bookmark', targetId: 'link-1', scopeType: 'tab' },
        { id: 'card', targetType: 'card', targetId: qpCard('child', 'Books'), scopeType: 'tab' }
    ]);
    const live = { id: 'link-1', title: 'Revised', url: 'https://new.test', workspace: 'child', category: 'Books' };
    win.getLiveLinks = () => [live];
    win.eveState.config.workspaces = [{ id: 'main', subTabs: [{ id: 'child' }] }];
    win.EveWorkspaceHelpers = {
        findById: (items, id) => items.find(item => item.id === id),
        getVisibleDescendantIds: item => item.subTabs.map(child => child.id)
    };
    const pins = qp.getActiveDockPins({ activeWorkspace: 'main' });
    assert.deepEqual(plain(pins.map(pin => [pin.id, pin.label, pin.inheritedFromWorkspaceId])),
        [['book', 'Revised', 'child']]);
    assert.equal(qp.getActiveDockPins({ activeWorkspace: 'main', includeDescendantPins: false }).length, 0);
    const opened = [];
    win.EveBookmarkClickBehavior = { resolveBehaviorForLink: () => ({ openTarget: 'internal' }) };
    win.EveBookmarkFocus = { openInternalView: (url, title) => opened.push([url, title]) };
    assert.equal(qp.activatePin('book'), true);
    assert.deepEqual(opened, [[live.url, live.title]]);
});

test('a folder pin follows the live bookmark across cards and disappears when moved to the root', () => {
    const { qp, win } = realm([{ id: 'p1', targetType: 'bookmark', targetId: 'link-1', scopeType: 'folder' }]);
    const link = { ...win.eveState.links[0], folderId: 'f1', icon: '  B  ' };
    win.getLiveLinks = () => [link];
    win.EveBookmarkFolders = { buildFolderPathLabel: (ws, card, id) => [ws, card, id].join('/') };
    const dock = focusCategory => qp.getActiveDockPins({ activeWorkspace: 'main', focusCategory });
    const [original] = dock('Books');
    assert.equal(original.meta, 'Books | main/Books/f1 | Folder scoped');
    assert.equal(original.icon, 'B');
    Object.assign(link, { title: 'Moved', category: 'Notes', folderId: 'f2', icon: '' });
    assert.equal(dock('Books').length, 0);
    const [moved] = dock('Notes');
    assert.equal(moved.label, 'Moved');
    assert.equal(moved.meta, 'Notes | main/Notes/f2 | Folder scoped');
    assert.equal(moved.icon, '🔗');
    link.folderId = '';
    assert.equal(dock('Notes').length, 0);
    assert.equal(win.eveState.quickPins.length, 1);
});

test('missing bookmark targets have no context or label and cannot be opened', () => {
    const stale = { id: 'old', targetType: 'bookmark', targetId: 'deleted' };
    const { qp } = realm([stale]);
    assert.equal(qp._core.getBookmarkContextFromLink(null), null);
    assert.equal(qp._main.getPinLabel(stale), '');
    assert.equal(qp._main.getPinIcon({ targetType: 'unknown' }), '📌');
    assert.equal(qp.getActiveDockPins().length, 0);
    assert.equal(qp.activatePin('old'), false);
});

test('card toggles report the stored scope and malformed folder targets have no destination', () => {
    const { qp } = realm();
    assert.equal(qp.toggleCardPin('main', 'Books', { scopeType: 'card' }), true);
    assert.equal(qp.getCardScopeType('main', 'Books'), 'card');
    assert.match(qp.describeTargetVisibilityScope('card'), /only while the card is focused/i);
    assert.equal(qp.toggleCardPin('main', 'Books'), false);
    assert.equal(qp.isCardPinned('main', 'Books'), false);
    assert.deepEqual(plain(qp.parseFolderTargetId('work::Books')),
        { workspaceId: 'main', categoryName: 'Unsorted', folderId: '' });
    assert.deepEqual(plain(qp.parseFolderTargetId('work::Books::f::4')),
        { workspaceId: 'work', categoryName: 'Books', folderId: 'f::4' });
});

test('revealing a bookmark clears the previous highlight and scrolls only the current target', () => {
    const highlighted = new Set(), timers = [], scrolled = [];
    const node = id => ({
        dataset: {}, getAttribute: () => id, scrollIntoView: () => scrolled.push(id),
        classList: { add: () => highlighted.add(id), remove: () => highlighted.delete(id) }
    });
    const old = node('old'), target = node('link-1');
    highlighted.add('old');
    old.dataset.quickPinRevealToken = 'old-token';
    const document = { querySelectorAll(selector) {
        if (selector === '[data-link-id]') return [old, target];
        if (selector === '.quick-pin-reveal-target') return [old];
        return [];
    } };
    const { qp, win } = realm([{ id: 'pin', targetType: 'bookmark', targetId: 'link-1' }], document);
    win.setTimeout = fn => timers.push(fn);
    assert.equal(qp.revealBookmarkInCard('pin'), true);
    for (let i = 0; i < 10 && timers.length && !scrolled.length; i++) timers.shift()();
    assert.deepEqual(scrolled, ['link-1']);
    assert.deepEqual([...highlighted], ['link-1']);
    assert.equal(old.dataset.quickPinRevealToken, undefined);
    timers.shift()();
    assert.equal(highlighted.size, 0);
});

test('focus actions persist bookmark pin scope and refresh only the currently linked record', () => {
    const modal = {style:{display:'flex'}};
    const select = {value:'tab', options:[{text:'Tab'}], selectedIndex:0};
    const elements = {focus:modal, bookmarkFocusPinScope:select, bookmarkFocusPinSummary:{}, bookmarkFocusPinHint:{}};
    const document = {getElementById: key => elements[key] || null};
    const {win, qp, lifecycle} = realm([], document);
    const link = win.eveState.links[0], loaded = [], updates = [], messages = [], done = [];
    const entry = {title:'Old'};
    const focus = win.EveBookmarkFocus = {
        helpersReady:true, MODAL_ID:'focus', toId:String, getCurrentLinkId:() => link.id,
        findLinkById: id => win.eveState.links.find(item => item.id === id),
        refreshHeader(){}, refreshActionButtons(){}, loadLinkedRecord:id => loaded.push(id),
        buildLibraryPatch: current => ({title:current.title + ' edited'}),
        buildMetadataPatch: (item, current) => ({title:current.title, source:item.sources[0].name})
    };
    const filename = path.join(ROOT, 'js/modules/modals/modal-bookmark-focus.js');
    vm.runInNewContext(fs.readFileSync(filename, 'utf8'), {
        window:win, document, showToast:(text, level) => messages.push(level), toggleDone:id => done.push(id)
    }, {filename});

    win.bookmarkFocusTogglePin();
    assert.equal(qp.isBookmarkPinned(link.id), true);
    win.bookmarkFocusSavePinScope(' card ');
    assert.equal(qp.getBookmarkScopeType(link.id), 'card');
    win.bookmarkFocusTogglePin();
    win.bookmarkFocusSavePinScope('tab');
    assert.equal(qp.isBookmarkPinned(link.id), false);
    win.EveBookmarkFolders = {isTaskEnabledForLink: item => item.task};
    win.bookmarkFocusToggleDone();
    link.task = true;
    win.bookmarkFocusToggleDone();
    assert.deepEqual(done, [link.id]);

    win.bookmarkFocusSaveLibrary();
    assert.equal(messages.at(-1), 'error');
    win.bookmarkFocusRecalibrateMetadata();
    assert.equal(messages.at(-1), 'warning');
    link.sources = [{name:'api'}];
    win.bookmarkFocusRecalibrateMetadata();
    assert.equal(messages.at(-1), 'error');
    let linked = null, allow = false;
    win.EveLibrary = {ConnectionsAPI:{
        getLinkedEntry: id => id === link.id ? linked : null,
        updateLinkedEntry(id, patch) { updates.push([id, patch]); return allow; }
    }};
    win.bookmarkFocusSaveLibrary();
    win.bookmarkFocusRecalibrateMetadata();
    assert.deepEqual(messages.slice(-2), ['warning', 'warning']);
    assert.deepEqual(updates, []);
    linked = {entry};
    win.bookmarkFocusSaveLibrary();
    win.bookmarkFocusRecalibrateMetadata();
    assert.deepEqual(messages.slice(-2), ['error', 'error']);
    assert.deepEqual(loaded, []);
    allow = true;
    win.bookmarkFocusSaveLibrary();
    win.bookmarkFocusRecalibrateMetadata();
    assert.deepEqual(updates.slice(-2), [[link.id, {title:'Old edited'}], [link.id, {title:'Old', source:'api'}]]);
    assert.deepEqual(messages.slice(-2), ['success','success']);
    const notify = id => lifecycle.dispatchEvent(new CustomEvent('eve:library-link-updated', {detail:{linkId:id}}));
    notify('unrelated');
    assert.deepEqual(loaded, [link.id, link.id]);
    notify(link.id);
    assert.equal(loaded.length, 3);
    focus.currentTargetOverride = {linkId: link.id};
    lifecycle.dispatchEvent(Object.assign(new Event('keydown'), {key:'Escape'}));
    assert.equal(modal.style.display, 'none');
    assert.equal(focus.currentTargetOverride, null);
    notify(link.id);
    assert.equal(loaded.length, 3);
});
