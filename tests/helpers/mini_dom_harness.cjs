'use strict';

const VOID_TAGS = new Set(['input', 'img', 'br', 'hr', 'meta', 'link']);

function camel(attr) {
    return String(attr).replace(/-([a-z0-9])/gi, (_, c) => c.toUpperCase());
}

function kebab(prop) {
    return String(prop).replace(/([A-Z])/g, '-$1').toLowerCase();
}

function matchSimple(el, raw) {
    let s = String(raw || '').trim();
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
        if (val === null || (m[2] !== undefined && val !== m[2])) return false;
    }
    return true;
}

function parseHtmlInto(root, html, factory) {
    const stack = [root];
    const re = /<(\/?)([a-z0-9-]+)([^>]*)>|([^<]+)/gi;
    let m;
    while ((m = re.exec(String(html || '')))) {
        const top = stack[stack.length - 1];
        if (m[4]) {
            if (m[4].trim()) top.textContent += m[4];
            continue;
        }
        const tag = m[2].toLowerCase();
        if (m[1] === '/') {
            if (stack.length > 1) stack.pop();
            continue;
        }
        const node = factory(tag);
        for (const a of (m[3] || '').matchAll(/([a-z0-9_-]+)(?:="([^"]*)")?/gi)) {
            node.setAttribute(a[1], a[2] ?? '');
        }
        top.appendChild(node);
        if (!VOID_TAGS.has(tag) && !(m[3] || '').trim().endsWith('/')) stack.push(node);
    }
}

function makeMiniEl(tag = 'div', id = '', extra = {}) {
    const attrs = new Map();
    const listeners = Object.create(null);
    const classes = new Set();
    const styleProps = Object.create(null);
    let hiddenFlag = false;
    const dataset = new Proxy(Object.create(null), {
        get(t, k) { return typeof k === 'string' ? (attrs.get('data-' + kebab(k)) ?? t[k]) : undefined; },
        set(t, k, v) { t[k] = String(v); attrs.set('data-' + kebab(k), String(v)); return true; },
        deleteProperty(t, k) { delete t[k]; attrs.delete('data-' + kebab(k)); return true; },
    });
    const el = {
        tagName: String(tag).toUpperCase(), id, type: '', name: '', value: '', checked: false,
        disabled: false, open: false, selectedIndex: 0, title: '', textContent: '', rel: '', href: '',
        width: 640, height: 360, videoWidth: 640, videoHeight: 360, srcObject: null,
        isConnected: true, dataset, children: [], parentElement: null, _listeners: listeners,
        style: { setProperty: (k, v) => { styleProps[k] = v; }, removeProperty: (k) => { delete styleProps[k]; }, _props: styleProps },
        get options() { return this.children.filter((c) => c.tagName === 'OPTION'); },
        get childElementCount() { return this.children.length; },
        get parentNode() { return this.parentElement; },
        get hidden() { return hiddenFlag; },
        set hidden(v) { hiddenFlag = !!v; if (hiddenFlag) attrs.set('hidden', ''); else attrs.delete('hidden'); },
        get className() { return [...classes].join(' '); },
        set className(v) { classes.clear(); String(v || '').split(/\s+/).filter(Boolean).forEach((c) => classes.add(c)); },
        classList: {
            add: (...xs) => xs.forEach((c) => classes.add(String(c))),
            remove: (...xs) => xs.forEach((c) => classes.delete(String(c))),
            contains: (c) => classes.has(String(c)),
            toggle(c, f) { const n = f === undefined ? !classes.has(c) : !!f; n ? classes.add(c) : classes.delete(c); return n; },
        },
        setAttribute(k, v) {
            const key = String(k).toLowerCase(); attrs.set(key, String(v));
            if (key === 'id') this.id = String(v);
            else if (key === 'class') this.className = String(v);
            else if (key === 'value') this.value = String(v);
            else if (key === 'hidden') hiddenFlag = true;
            else if (key === 'disabled') this.disabled = true;
            else if (key.startsWith('data-')) dataset[camel(key.slice(5))] = String(v);
        },
        getAttribute(k) { return attrs.get(String(k).toLowerCase()) ?? null; },
        hasAttribute(k) { return attrs.has(String(k).toLowerCase()); },
        removeAttribute(k) { attrs.delete(String(k).toLowerCase()); if (k === 'hidden') hiddenFlag = false; },
        appendChild(c) { if (c && typeof c === 'object') { c.parentElement = this; this.children.push(c); } return c; },
        append(...ns) { ns.forEach((n) => this.appendChild(n)); },
        prepend(...ns) { for (let i = ns.length - 1; i >= 0; i -= 1) { ns[i].parentElement = this; this.children.unshift(ns[i]); } },
        insertBefore(n, ref) {
            n.parentElement = this;
            const i = ref ? this.children.indexOf(ref) : -1;
            if (i >= 0) this.children.splice(i, 0, n); else this.children.push(n);
            return n;
        },
        replaceChildren(...ns) { this.children = []; this.append(...ns); },
        after(...ns) { const p = this.parentElement; if (!p) return; const i = p.children.indexOf(this); ns.forEach((n, o) => { n.parentElement = p; p.children.splice(i + 1 + o, 0, n); }); },
        before(...ns) { const p = this.parentElement; if (!p) return; const i = p.children.indexOf(this); ns.forEach((n, o) => { n.parentElement = p; p.children.splice(i + o, 0, n); }); },
        replaceWith(...ns) { const p = this.parentElement; if (!p) return; const i = p.children.indexOf(this); ns.forEach((n) => { n.parentElement = p; }); p.children.splice(i, 1, ...ns); },
        remove() { if (this.parentElement) this.parentElement.children = this.parentElement.children.filter((x) => x !== this); },
        contains(n) { return n === this || this.children.some((c) => c === n || c.contains?.(n)); },
        focus() { this._focused = true; },
        getBoundingClientRect: () => ({ left: 0, top: 0, width: 640, height: 360 }),
        getContext: () => ({ drawImage() {} }),
        play: async () => {},
        pause() {},
        addEventListener(t, fn) { (listeners[t] = listeners[t] || []).push(fn); },
        removeEventListener(t, fn) { if (listeners[t]) listeners[t] = listeners[t].filter((x) => x !== fn); },
        dispatchEvent(ev) { this.dispatch(ev?.type, ev); return true; },
        dispatch(type, ev = {}) {
            const event = { type, target: this, preventDefault() {}, stopPropagation() {}, ...ev };
            let cur = this;
            while (cur) { for (const fn of cur._listeners[type] || []) fn(event); cur = cur.parentElement; }
        },
        emit(t, ev = {}) { this.dispatch(t, ev); },
        click() { this._clicked = (this._clicked || 0) + 1; this.dispatch('click', { target: this }); },
        matches(sel) { return String(sel).split(',').some((part) => matchSimple(this, part.trim().split(/\s+/).at(-1))); },
        closest(sel) { let cur = this; while (cur) { if (cur.matches(sel)) return cur; cur = cur.parentElement; } return null; },
        querySelectorAll(sel) {
            const out = [];
            const walk = (n) => { for (const c of n.children || []) { if (typeof c.matches === 'function' && c.matches(sel)) out.push(c); if (c.children) walk(c); } };
            walk(this); return out;
        },
        querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
        set innerHTML(html) { this.children = []; parseHtmlInto(this, html, makeMiniEl); },
    };
    if (extra && typeof extra === 'object') Object.assign(el, extra);
    return el;
}

module.exports = { makeMiniEl };
