import test from 'node:test';
import assert from 'node:assert/strict';

const VOID = new Set(['input', 'img', 'br', 'hr', 'link']);

function makeEl(tag = 'div', id = '') {
    const attrs = new Map();
    const listeners = Object.create(null);
    const classes = new Set();
    const dataset = new Proxy(Object.create(null), {
        get(t, k) { return t[k]; },
        set(t, k, v) { t[k] = String(v); attrs.set('data-' + String(k).replace(/([A-Z])/g, '-$1').toLowerCase(), String(v)); return true; },
    });
    const el = {
        tagName: String(tag).toUpperCase(), id, type: '', value: '', disabled: false, open: false,
        textContent: '', rel: '', href: '', dataset, children: [], parentElement: null,
        _listeners: listeners,
        get className() { return [...classes].join(' '); },
        set className(v) { classes.clear(); String(v || '').split(/\s+/).filter(Boolean).forEach((c) => classes.add(c)); },
        classList: {
            add: (...xs) => xs.forEach((c) => classes.add(c)),
            remove: (...xs) => xs.forEach((c) => classes.delete(c)),
            contains: (c) => classes.has(c),
        },
        setAttribute(k, v) {
            const key = String(k).toLowerCase(); attrs.set(key, String(v));
            if (key === 'id') this.id = String(v);
            else if (key === 'class') { this.className = String(v); String(v).split(/\s+/).filter(Boolean).forEach((c) => classes.add(c)); }
            else if (key === 'value') this.value = String(v);
            else if (key.startsWith('data-')) dataset[key.slice(5).replace(/-([a-z0-9])/gi, (_, c) => c.toUpperCase())] = String(v);
        },
        getAttribute(k) { return attrs.get(String(k).toLowerCase()) ?? null; },
        appendChild(c) { if (c && typeof c === 'object') { c.parentElement = this; this.children.push(c); } return c; },
        append(...ns) { ns.forEach((n) => this.appendChild(n)); },
        insertBefore(n, ref) {
            n.parentElement = this;
            const i = ref ? this.children.indexOf(ref) : -1;
            if (i >= 0) this.children.splice(i, 0, n); else this.children.push(n);
            return n;
        },
        replaceChildren(...ns) { this.children = []; this.append(...ns); },
        addEventListener(t, fn) { (listeners[t] = listeners[t] || []).push(fn); },
        emit(t, ev = {}) { for (const fn of listeners[t] || []) fn({ target: this, preventDefault() {}, ...ev }); },
        click() { this._clicked = (this._clicked || 0) + 1; this.emit('click'); },
        matches(sel) {
            const s = sel.trim();
            const tagM = s.match(/^[a-z0-9-]+/i);
            if (tagM && this.tagName !== tagM[0].toUpperCase()) return false;
            for (const m of s.matchAll(/\.([a-z0-9_-]+)/gi)) if (!classes.has(m[1])) return false;
            for (const m of s.matchAll(/\[([^\]=]+)(?:="([^"]*)")?\]/g)) {
                const v = attrs.get(m[1].toLowerCase());
                if (v === undefined || (m[2] !== undefined && v !== m[2])) return false;
            }
            return true;
        },
        querySelectorAll(sel) {
            const out = [];
            const walk = (n) => { for (const c of n.children) { if (c.matches(sel)) out.push(c); walk(c); } };
            walk(this); return out;
        },
        querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
        set innerHTML(html) {
            this.children = [];
            const stack = [this];
            const re = /<(\/?)([a-z0-9-]+)([^>]*)>|([^<]+)/gi;
            let m;
            while ((m = re.exec(String(html || '')))) {
                const top = stack[stack.length - 1];
                if (m[4]) { if (m[4].trim()) top.textContent += m[4]; continue; }
                const t = m[2].toLowerCase();
                if (m[1] === '/') { if (stack.length > 1) stack.pop(); continue; }
                const node = makeEl(t);
                for (const a of (m[3] || '').matchAll(/([a-z0-9_-]+)(?:="([^"]*)")?/gi)) node.setAttribute(a[1], a[2] ?? '');
                top.appendChild(node);
                if (!VOID.has(t)) stack.push(node);
            }
        },
    };
    return el;
}

test('Piano web player_queue mounts workspace queue, manages playback lifecycle, reorders, duplicates, loops, and advances', async () => {
    const ls = new Map();
    const events = [];
    const ownerCalls = [];
    const songs = [
        { id: '101', title: 'Clair de Lune', artist: 'Debussy', source: 'Sheet' },
        { id: '102', title: 'Canon in D', artist: 'Pachelbel', performance: [{ t: 0, k: 'C4' }] },
        { id: '103', title: 'Gymnopedie', artist: 'Satie', source: 'Sheet' },
    ];

    const workspace = makeEl('section'); workspace.setAttribute('class', 'sheet-workspace');
    const staging = makeEl('div'); staging.setAttribute('class', 'sheet-workspace-staging');
    workspace.append(staging);
    const head = makeEl('head');
    const byId = Object.create(null);
    for (const id of ['libraryList', 'titleInput', 'playBtn', 'pauseBtn', 'stopBtn', 'statusText', 'statusChip', 'refreshLibraryBtn']) {
        byId[id] = makeEl('div', id);
    }
    for (const s of songs) {
        const card = makeEl('div');
        const title = makeEl('span'); title.setAttribute('class', 'result-title'); title.textContent = s.title;
        const actions = makeEl('div'); actions.setAttribute('class', 'result-actions');
        const loadBtn = makeEl('button'); loadBtn.textContent = 'Load';
        actions.append(loadBtn); card.append(title, actions); byId.libraryList.append(card);
    }

    const savedGlobals = {
        window: globalThis.window, document: globalThis.document, localStorage: globalThis.localStorage,
        MutationObserver: globalThis.MutationObserver, CustomEvent: globalThis.CustomEvent, fetch: globalThis.fetch,
        setInterval: globalThis.setInterval,
    };

    try {
        globalThis.setInterval = () => 1;
        globalThis.localStorage = { getItem: (k) => ls.get(k) ?? null, setItem: (k, v) => ls.set(k, String(v)) };
        globalThis.CustomEvent = function FakeCE(type, init) { this.type = type; this.detail = init?.detail; };
        globalThis.MutationObserver = function FakeMO() { this.observe = () => {}; };
        globalThis.document = {
            readyState: 'complete',
            visibilityState: 'visible',
            head,
            createElement: (tag) => makeEl(tag),
            getElementById: (id) => byId[id] || head.children.find((c) => c.id === id) || null,
            querySelector: (sel) => (sel === '.sheet-workspace' ? workspace : workspace.querySelector(sel)),
            addEventListener() {},
            removeEventListener() {},
        };
        globalThis.window = {
            scrollY: 0,
            addEventListener() {},
            dispatchEvent: (ev) => events.push(ev),
            PianoPlaybackOwner: {
                playSong: async (song, opts) => {
                    ownerCalls.push({ kind: 'play', id: song.id, opts });
                    byId.titleInput.value = `${song.title} — ${song.artist}`;
                },
                stop: async () => { ownerCalls.push({ kind: 'stop' }); },
                status: () => ({ status: 'complete' }),
            },
        };
        globalThis.fetch = async (url) => ({
            ok: true, status: 200,
            json: async () => {
                if (String(url).includes('/api/songs')) return { ok: true, songs };
                if (String(url).includes('/api/player-queue')) return { ok: true, active: false, items: [], cursor: 0, mode: 'ordered', loop: false };
                return { ok: true, state: 'idle' };
            },
        });

        const { installPlayerQueue } = await import('../tools/Piano-Auto-Player/web/player_queue.js');
        const q = await installPlayerQueue();
        assert.ok(q && globalThis.window.PianoPlayerQueue === q);
        assert.ok(workspace.querySelector('.sheet-workspace-queue'));

        // Add songs, check lookup helpers, manual reorder & duplicate
        assert.equal(await q.addSongs(songs, { replace: true }), 3);
        assert.equal(q.hasSong('101'), true);
        assert.equal(q.getSongPosition('102'), 1);
        q.setMode('manual');
        const firstId = q.getState().items[0].queueId;
        const thirdId = q.getState().items[2].queueId;
        assert.equal(q.duplicateQueueIdAfter(firstId), true);
        assert.equal(q.getState().items.length, 4);
        assert.equal(q.reorderQueueId(thirdId, firstId, false), true);

        // Play queue, step next/previous, advanceAfterComplete with loop, stop & clear
        q.setMode('ordered');
        q.setLoop(true);
        assert.equal(await q.playQueue(), true);
        assert.ok(ownerCalls.some((c) => c.kind === 'play'));
        assert.equal(await q.next(), true);
        assert.equal(await q.previous(), true);
        assert.equal(await q.advanceAfterComplete(), true);
        await q.stopQueue();
        assert.ok(ownerCalls.some((c) => c.kind === 'stop'));

        // playSongNow, removeSong, shuffleRemaining, clearQueue
        assert.equal(await q.playSongNow('103'), true);
        assert.equal(q.removeSong('101') >= 1, true);
        q.shuffleRemaining();
        q.clearQueue();
        assert.equal(q.getState().items.length, 0);
        assert.ok(events.some((e) => e.type === 'piano:player-queue-ready'));
    } finally {
        Object.assign(globalThis, savedGlobals);
    }
});
