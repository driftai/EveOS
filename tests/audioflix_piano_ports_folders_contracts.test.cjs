'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const AF = 'js/modules/features/audioflix';
const VOID_TAGS = new Set(['input', 'img', 'br', 'hr', 'meta', 'link']);

function camel(attr) {
    return attr.replace(/-([a-z0-9])/gi, (_, c) => c.toUpperCase());
}
function kebab(prop) {
    return String(prop).replace(/([A-Z])/g, '-$1').toLowerCase();
}

function makeEl(tag = 'div') {
    const attrs = new Map();
    const listeners = Object.create(null);
    const classes = new Set();
    let hiddenFlag = false;
    const dataset = new Proxy(Object.create(null), {
        get(t, k) {
            if (typeof k !== 'string') return undefined;
            const a = 'data-' + kebab(k);
            return attrs.has(a) ? attrs.get(a) : t[k];
        },
        set(t, k, v) {
            t[k] = String(v);
            attrs.set('data-' + kebab(k), String(v));
            return true;
        },
        deleteProperty(t, k) {
            delete t[k];
            attrs.delete('data-' + kebab(k));
            return true;
        },
    });

    const el = {
        tagName: String(tag).toUpperCase(),
        id: '',
        type: '',
        name: '',
        value: '',
        checked: false,
        disabled: false,
        selectedIndex: 0,
        draggable: false,
        title: '',
        textContent: '',
        style: Object.create(null),
        dataset,
        children: [],
        parentElement: null,
        isConnected: true,
        get childElementCount() { return this.children.length; },
        get hidden() { return hiddenFlag; },
        set hidden(v) { hiddenFlag = !!v; if (hiddenFlag) attrs.set('hidden', ''); else attrs.delete('hidden'); },
        get className() { return [...classes].join(' '); },
        set className(v) { classes.clear(); String(v || '').split(/\s+/).filter(Boolean).forEach((c) => classes.add(c)); },
        classList: {
            add: (...xs) => xs.forEach((c) => classes.add(String(c))),
            remove: (...xs) => xs.forEach((c) => classes.delete(String(c))),
            contains: (c) => classes.has(String(c)),
            toggle(c, force) {
                const next = force === undefined ? !classes.has(c) : !!force;
                if (next) classes.add(c); else classes.delete(c);
                return next;
            },
        },
        setAttribute(k, v) {
            const key = String(k).toLowerCase();
            attrs.set(key, String(v));
            if (key === 'id') this.id = String(v);
            else if (key === 'class') this.className = String(v);
            else if (key === 'value') this.value = String(v);
            else if (key === 'hidden') hiddenFlag = true;
            else if (key === 'disabled') this.disabled = true;
            else if (key.startsWith('data-')) dataset[camel(key.slice(5))] = String(v);
        },
        getAttribute(k) { return attrs.has(String(k).toLowerCase()) ? attrs.get(String(k).toLowerCase()) : null; },
        hasAttribute(k) { return attrs.has(String(k).toLowerCase()); },
        removeAttribute(k) { attrs.delete(String(k).toLowerCase()); if (k === 'hidden') hiddenFlag = false; },
        appendChild(c) { if (c && typeof c === 'object') { c.parentElement = this; this.children.push(c); } return c; },
        append(...ns) { ns.forEach((n) => this.appendChild(n)); },
        replaceChildren(...ns) { this.children = []; this.append(...ns); },
        after(...ns) {
            const p = this.parentElement; if (!p) return;
            const i = p.children.indexOf(this);
            ns.forEach((n, off) => { n.parentElement = p; p.children.splice(i + 1 + off, 0, n); });
        },
        before(...ns) {
            const p = this.parentElement; if (!p) return;
            const i = p.children.indexOf(this);
            ns.forEach((n, off) => { n.parentElement = p; p.children.splice(i + off, 0, n); });
        },
        remove() { if (this.parentElement) this.parentElement.children = this.parentElement.children.filter((x) => x !== this); },
        contains(n) { return n === this || this.children.some((c) => c === n || c.contains(n)); },
        focus() { this._focused = true; },
        getBoundingClientRect: () => ({ top: 0, height: 40 }),
        addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
        dispatch(type, ev = {}) {
            const event = { type, target: this, preventDefault() {}, stopPropagation() {}, ...ev };
            let cur = this;
            while (cur) {
                for (const fn of cur._listeners[type] || []) fn(event);
                cur = cur.parentElement;
            }
        },
        click() { this.dispatch('click', { target: this }); },
        _listeners: listeners,
        matches(sel) {
            return String(sel).split(',').some((part) => matchSimple(this, part.trim().split(/\s+/).at(-1)));
        },
        closest(sel) {
            let cur = this;
            while (cur) { if (cur.matches(sel)) return cur; cur = cur.parentElement; }
            return null;
        },
        querySelectorAll(sel) {
            const out = [];
            const walk = (n) => {
                for (const c of n.children) {
                    if (c.matches(sel)) out.push(c);
                    walk(c);
                }
            };
            walk(this);
            return out;
        },
        querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
        set innerHTML(html) {
            this.children = [];
            parseHtmlInto(this, String(html || ''));
        },
    };
    return el;
}

function matchSimple(el, raw) {
    let s = raw;
    if (!s) return false;
    const notMatch = s.match(/:not\(([^)]+)\)/);
    if (notMatch) {
        if (matchSimple(el, notMatch[1])) return false;
        s = s.replace(notMatch[0], '');
    }
    const tagMatch = s.match(/^[a-z0-9-]+/i);
    if (tagMatch && el.tagName !== tagMatch[0].toUpperCase()) return false;
    for (const m of s.matchAll(/\.([a-z0-9_-]+)/gi)) {
        if (!el.classList.contains(m[1])) return false;
    }
    for (const m of s.matchAll(/#([a-z0-9_-]+)/gi)) {
        if (el.id !== m[1]) return false;
    }
    for (const m of s.matchAll(/\[([^\]=]+)(?:="([^"]*)")?\]/g)) {
        const attr = m[1].toLowerCase();
        if (attr === 'disabled') { if (!el.disabled) return false; continue; }
        if (attr === 'hidden') { if (!el.hidden) return false; continue; }
        const val = el.getAttribute(attr);
        if (val === null) return false;
        if (m[2] !== undefined && val !== m[2]) return false;
    }
    return true;
}

function parseHtmlInto(root, html) {
    const stack = [root];
    const re = /<(\/?)([a-z0-9-]+)([^>]*)>|([^<]+)/gi;
    let m;
    while ((m = re.exec(html))) {
        const top = stack[stack.length - 1];
        if (m[4]) {
            if (m[4].trim()) top.textContent += m[4];
            continue;
        }
        const closing = m[1] === '/';
        const tag = m[2].toLowerCase();
        if (closing) {
            if (stack.length > 1) stack.pop();
            continue;
        }
        const node = makeEl(tag);
        const attrText = m[3] || '';
        for (const a of attrText.matchAll(/([a-z0-9_-]+)(?:="([^"]*)")?/gi)) {
            node.setAttribute(a[1], a[2] ?? '');
        }
        top.appendChild(node);
        if (!VOID_TAGS.has(tag) && !attrText.trim().endsWith('/')) stack.push(node);
    }
}

function loadScript(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

test('AudioFlix piano frontend ports and v9d folder-manager filter, sort, decorate, queue, and edit scopes', async () => {
    const posted = [];
    const winListeners = Object.create(null);
    const docListeners = Object.create(null);
    const repaints = [];
    const libraryRequests = [];
    const focusCycles = [];
    const settingsOpened = [];
    const songs = [
        { id: '1', title: 'Moonlight Sonata', artist: 'Beethoven', updatedAt: 100, kind: 'sheet',
          source: 'https://www.musescore.com/s1',
          identifiers: { author: 'L. Beethoven', genre: ['Classical'], tags: ['favorite', 'night'], custom: { piano_folders_v1: ['Recital'], piano_groups_v1: ['Favorites'] }, personal_rating: 5 },
          automatic_identifiers: { source_host: 'musescore.com', kind: 'sheet', tags: ['slow-tempo'], duration_ms: 300000, event_count: 420, conversion_rating: 4.8 } },
        { id: '2', title: 'River Flows', artist: 'Yiruma', updatedAt: 200, kind: 'recording',
          source: 'local',
          identifiers: { genre: ['Modern'], tags: ['calm'], custom: { piano_folders_v1: ['Study'], piano_groups_v1: [] }, personal_rating: 4.0 },
          automatic_identifiers: { source_host: 'local', kind: 'performance', tags: ['modern-auto'], duration_ms: 180000, event_count: 250, conversion_rating: 4.2 } },
    ];

    const host = makeEl('div');
    const panel = makeEl('section');
    panel.setAttribute('data-audioflix-piano', '1');
    panel.dataset.pianoView = 'frontend';
    panel.dataset.running = 'true';
    const canvas = makeEl('div');
    canvas.setAttribute('data-piano-frontend', '1');
    const header = makeEl('div'); header.className = 'piano-frontend-header';
    const libHead = makeEl('div'); libHead.className = 'piano-frontend-library-head';
    const sortSel = makeEl('select'); sortSel.setAttribute('data-pf-sort', '1');
    const actionsBar = makeEl('div'); actionsBar.className = 'piano-pfo-actions';
    const orgBtn = makeEl('button'); orgBtn.setAttribute('data-pfo-action', 'organize');
    actionsBar.appendChild(orgBtn);
    const libScopes = makeEl('div'); libScopes.className = 'piano-pfo-library-scopes';
    const manager = makeEl('div'); manager.setAttribute('data-pfo-manager', '1');
    const frameWin = { postMessage: (msg, dest) => posted.push({ msg, dest }) };
    const frame = makeEl('iframe'); frame.setAttribute('data-piano-frame', '1'); frame.setAttribute('src', 'http://127.0.0.1:8788/'); frame.contentWindow = frameWin;
    canvas.append(header, actionsBar, libScopes, manager, libHead, sortSel);
    host.append(panel, canvas, frame);

    const front = {
        ready: true,
        bridgeReady: () => true,
        serviceOrigin: () => 'http://127.0.0.1:8788',
        getSongs: () => songs,
        repaint: () => repaints.push(1),
        requestLibrary: () => libraryRequests.push(1),
        syncControls() {},
        syncPlayback() {},
        mount() {},
        sync() {},
        handleAction: () => false,
        refresh() {},
    };
    const organizer = {
        ready: true,
        focusState: (_k, label) => (label === 'slow-tempo' ? 1 : 0),
        cycleFocus: (k, v) => focusCycles.push({ k, v }),
    };
    const win = {
        EveAudioflixPianoFrontend: front,
        EveAudioflixPianoFrontendOrganize: organizer,
        EveAudioflixPianoFrontendSettings: { open: (id, tab) => settingsOpened.push({ id, tab }) },
        EveAudioflixPianoUi: {
            engineChoice: () => ({ selected: 'server', available: true, attached: false, message: 'Server ready' }),
            chooseEngine: () => ({ ok: true, message: 'ok' }),
        },
        confirm: () => true,
        addEventListener(type, fn) { (winListeners[type] = winListeners[type] || []).push(fn); },
    };
    const doc = {
        activeElement: null,
        createElement: (tag) => makeEl(tag),
        addEventListener(type, fn) { (docListeners[type] = docListeners[type] || []).push(fn); },
    };
    const ctx = vm.createContext({
        window: win,
        document: doc,
        URL,
        Map,
        Set,
        Date,
        setTimeout: () => 1,
        clearTimeout() {},
        console: { log() {}, warn() {}, error() {} },
    });

    loadScript(ctx, `${AF}/audioflix.piano.frontend.taxonomy.js`);
    loadScript(ctx, `${AF}/audioflix.piano.frontend.ports.js`);
    loadScript(ctx, `${AF}/audioflix.piano.v9d.folder-manager.js`);

    const ports = win.EveAudioflixPianoFrontendPorts;
    const folders = win.EveAudioflixPianoV9DFolders;
    assert.equal(ports.ready, true);
    assert.equal(folders.ready, true);

    // Mount both ports and folder manager onto host
    front.mount(host);
    front.sync(host);
    assert.ok(posted.some((p) => p.msg.action === 'controls:get'));
    assert.ok(posted.some((p) => p.msg.action === 'queue:get'));

    // Subscribe + process incoming port update & response messages
    const snapshots = [];
    const unsub = ports.subscribe((snap) => snapshots.push(snap));
    const emitMsg = (data) => winListeners.message.forEach((fn) => fn({ source: frameWin, origin: 'http://127.0.0.1:8788', data }));
    emitMsg({
        type: 'piano:eveos-port-update',
        controls: { internal: false, target: { value: 'w1' }, targets: [{ value: 'w1', label: 'Win 1' }], layout: { value: '88' }, layouts: [{ value: '88', label: '88-key' }], sound: { value: 'grand' }, sounds: [{ value: 'grand', label: 'Grand' }] },
        queue: { mode: 'manual', active: true, currentId: 'q1', cursor: 0, items: [{ queueId: 'q1', songId: '1', label: 'Moonlight Sonata' }, { queueId: 'q2', songId: '2', label: 'River Flows' }] },
        progress: { status: 'playing', total: 420, index: 42, token: 'C4' },
        media: { ok: true },
    });
    assert.equal(ports.snapshot().queue.items.length, 2);

    // matches & sortSongs across scopes and orders
    assert.equal(ports.matches(songs[0], 'beethoven'), true);
    assert.equal(ports.matches(songs[1], 'beethoven'), false);
    for (const order of ['rating', 'conversion', 'longest', 'shortest', 'events', 'az', 'za', 'type', 'updated']) {
        const sorted = ports.sortSongs([...songs], order);
        assert.equal(sorted.length, 2);
    }

    // decorateSongs attaches badges and queue buttons
    const listTarget = makeEl('div');
    for (const s of songs) {
        const row = makeEl('div'); row.className = 'piano-frontend-song'; row.dataset.songId = s.id;
        const info = makeEl('div'); info.className = 'piano-frontend-song-info';
        row.appendChild(info); listTarget.appendChild(row);
    }
    ports.decorateSongs(listTarget, songs, songs);
    assert.equal(listTarget.querySelectorAll('.piano-pxp-add').length, 2);

    // Handle queue actions, filter changes, progress seek, and request/response flow
    for (const act of ['queue-add', 'queue-remove-song', 'queue-duplicate', 'queue-play-item', 'queue-play', 'queue-stop', 'queue-next', 'queue-clear', 'controls-refresh', 'filters-clear']) {
        const btn = makeEl('button');
        btn.dataset.afAction = `piano-frontend-port-${act}`;
        btn.dataset.songId = '1'; btn.dataset.queueId = 'q1';
        assert.equal(front.handleAction(btn), true);
    }
    const seekBtn = canvas.querySelector('[data-pxp-event-seek="10"]');
    seekBtn.click();
    assert.ok(posted.some((p) => p.msg.action === 'progress:seek' && p.msg.eventIndex === 52));
    const internalToggle = canvas.querySelector('[data-pxp-internal]');
    internalToggle.checked = true;
    internalToggle.dispatch('change');
    assert.ok(posted.some((p) => p.msg.action === 'controls:set' && p.msg.field === 'internal' && p.msg.value === true));

    // Folder manager: pure helpers + interactive folder/facet/create/rename/remove/classifier flows
    assert.deepEqual(Array.from(folders.classifierSets(songs).custom), ['Classical', 'Modern']);
    assert.deepEqual(Array.from(folders.classifierSets(songs).auto), ['modern-auto', 'slow-tempo']);
    assert.equal(folders.autoOnly('slow-tempo', songs), true);
    assert.equal(folders.canAddFor(songs[1], 'folder', 'Recital'), true);
    assert.equal(folders.canAddFor(songs[0], 'folder', 'Recital'), false);
    assert.deepEqual(Array.from(folders.payloadFor(songs[1], 'folder', 'Recital', 'add').folders), ['Study', 'Recital']);
    assert.deepEqual(Array.from(folders.swapPayload(songs[0], 'folder', 'Recital', 'Concert').folders), ['Concert']);

    // Click folder scope, open create-scope dialog, pick song, create, and resolve song:update response
    const recitalBtn = manager.querySelector('[data-p9d-action="folder"][data-p9d-value="Recital"]');
    recitalBtn.click();
    const createBtn = manager.querySelector('[data-p9d-action="create-scope"][data-p9d-value="folder"]');
    createBtn.click();
    const newName = manager.querySelector('[data-p9d-new-name]');
    newName.value = 'Encore';
    newName.dispatch('input');
    const choiceSearch = manager.querySelector('[data-p9d-choice-search]');
    choiceSearch.dispatch('focus');
    const pick = manager.querySelector('[data-p9d-action="pick-song"]');
    assert.ok(pick);
    pick.click();
    const confirmCreate = manager.querySelector('[data-p9d-action="create"]');
    confirmCreate.click();
    const updateMsg = posted.findLast((p) => p.msg.action === 'song:update');
    assert.ok(updateMsg);
    emitMsg({ type: 'piano:eveos-frontend-port-response', id: updateMsg.msg.id, ok: true });
    await new Promise((r) => setImmediate(r));
    assert.ok(libraryRequests.length >= 1);

    // Filter classifier chip & edit-scope rename + remove-scope
    const chip = libScopes.querySelector('[data-p9d-action="filter-classifier"]');
    if (chip) chip.click();
    assert.ok(focusCycles.length >= 1);
    const editFolder = manager.querySelector('[data-p9d-action="edit-scope"]');
    editFolder.click();
    const renameInput = manager.querySelector('[data-p9d-rename-name]');
    renameInput.value = 'Showcase';
    manager.querySelector('[data-p9d-action="rename"]').click();
    const renameMsg = posted.findLast((p) => p.msg.action === 'song:update');
    assert.ok(renameMsg);
    emitMsg({ type: 'piano:eveos-frontend-port-response', id: renameMsg.msg.id, ok: true });
    await new Promise((r) => setImmediate(r));

    ports.invalidate('reset');
    unsub();
    assert.equal(ports.snapshot().queue, null);
});
