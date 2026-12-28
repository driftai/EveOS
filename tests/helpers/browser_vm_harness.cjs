'use strict';

const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..', '..');

function makeFakeElement(tagOrId = 'div', overrides = {}) {
    const classes = new Set();
    const attrs = new Map();
    const listeners = Object.create(null);
    const styleProps = Object.create(null);
    const style = new Proxy(
        {
            display: '',
            left: '0px',
            top: '0px',
            width: '',
            height: '',
            backgroundImage: '',
            setProperty(name, value) { styleProps[String(name)] = String(value); },
            getPropertyValue(name) { return styleProps[String(name)] || ''; },
            removeProperty(name) { delete styleProps[String(name)]; },
        },
        {
            get(target, prop) { return prop in target ? target[prop] : styleProps[prop]; },
            set(target, prop, value) { target[prop] = value; return true; },
        }
    );

    const el = {
        id: overrides.id ?? String(tagOrId || ''),
        tagName: String(overrides.tagName || tagOrId || 'div').toUpperCase(),
        type: '',
        value: '',
        checked: false,
        disabled: false,
        hidden: false,
        textContent: '',
        innerHTML: '',
        className: '',
        href: '',
        src: '',
        download: '',
        accept: '',
        dataset: Object.create(null),
        style,
        children: [],
        parentElement: null,
        listeners,
        classList: {
            add: (...names) => names.forEach((c) => classes.add(String(c))),
            remove: (...names) => names.forEach((c) => classes.delete(String(c))),
            contains: (c) => classes.has(String(c)),
            toggle(c, force) {
                const key = String(c);
                const next = force === undefined ? !classes.has(key) : Boolean(force);
                if (next) classes.add(key); else classes.delete(key);
                return next;
            },
        },
        setAttribute(name, value) { attrs.set(String(name), String(value)); },
        getAttribute(name) { return attrs.has(String(name)) ? attrs.get(String(name)) : null; },
        removeAttribute(name) { attrs.delete(String(name)); },
        hasAttribute(name) { return attrs.has(String(name)); },
        addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
        removeEventListener(type, fn) {
            if (!listeners[type]) return;
            listeners[type] = listeners[type].filter((item) => item !== fn);
        },
        dispatchEvent(ev) {
            for (const fn of listeners[ev?.type] || []) fn(ev);
            return true;
        },
        appendChild(child) {
            if (child && typeof child === 'object') child.parentElement = this;
            this.children.push(child);
            return child;
        },
        append(...nodes) { nodes.forEach((n) => this.appendChild(n)); },
        prepend(...nodes) {
            for (let i = nodes.length - 1; i >= 0; i -= 1) {
                const n = nodes[i];
                if (n && typeof n === 'object') n.parentElement = this;
                this.children.unshift(n);
            }
        },
        removeChild(child) { this.children = this.children.filter((c) => c !== child); return child; },
        replaceChildren(...nodes) { this.children = []; this.append(...nodes); },
        remove() {
            this._removed = true;
            if (this.parentElement) this.parentElement.removeChild(this);
        },
        contains(node) { return node === this || this.children.some((c) => c === node || c?.contains?.(node)); },
        querySelector: () => null,
        querySelectorAll: () => [],
        closest: () => null,
        click() { this._clicked = (this._clicked || 0) + 1; this.dispatchEvent({ type: 'click', target: this }); },
        focus() { this._focused = true; },
        scrollIntoView() {},
        ...overrides,
    };
    return el;
}

function makeFakeStorage(initial = {}) {
    const store = new Map(Object.entries(initial).map(([k, v]) => [String(k), String(v)]));
    return {
        getItem: (k) => (store.has(String(k)) ? store.get(String(k)) : null),
        setItem: (k, v) => { store.set(String(k), String(v)); },
        removeItem: (k) => { store.delete(String(k)); },
        clear: () => { store.clear(); },
        get length() { return store.size; },
        key: (i) => Array.from(store.keys())[i] ?? null,
        _map: store,
    };
}

function createBrowserVm(options = {}) {
    const logs = { log: [], warn: [], error: [] };
    const winListeners = Object.create(null);
    const docListeners = Object.create(null);
    const elements = new Map();
    const audioInstances = [];
    const dispatches = [];
    const localStorage = options.localStorage || makeFakeStorage(options.storage || {});
    const body = makeFakeElement('body');

    const getEl = (id) => {
        if (options.autoCreateElements) {
            if (!elements.has(id)) elements.set(id, makeFakeElement(id));
            return elements.get(id);
        }
        return elements.get(id) || null;
    };

    const FakeEvent = function FakeEvent(type, init = {}) {
        this.type = type;
        this.detail = init?.detail;
        this.defaultPrevented = false;
        this.preventDefault = () => { this.defaultPrevented = true; };
        this.stopPropagation = () => {};
    };

    const FakeAudio = function FakeAudio(src = '') {
        this.src = src;
        this.preload = '';
        this.crossOrigin = '';
        this.volume = 1;
        this.currentTime = 0;
        this.duration = NaN;
        this.paused = true;
        this.sinkId = '';
        this.listeners = Object.create(null);
        this.addEventListener = (t, fn) => { (this.listeners[t] = this.listeners[t] || []).push(fn); };
        this.removeAttribute = (k) => { if (k === 'src') this.src = ''; };
        this.load = () => {};
        this.play = async () => { this.paused = false; };
        this.pause = () => { this.paused = true; };
        this.setSinkId = async (id) => { this.sinkId = id; };
        audioInstances.push(this);
    };

    const win = Object.assign({
        location: { origin: 'http://127.0.0.1:8765', hostname: '127.0.0.1', protocol: 'http:' },
        localStorage,
        performance: { now: () => Date.now() },
        addEventListener: (t, fn) => { (winListeners[t] = winListeners[t] || []).push(fn); },
        removeEventListener: (t, fn) => {
            if (winListeners[t]) winListeners[t] = winListeners[t].filter((f) => f !== fn);
        },
        dispatchEvent: (ev) => {
            dispatches.push(ev);
            for (const fn of winListeners[ev?.type] || []) fn(ev);
            return true;
        },
        setTimeout,
        clearTimeout,
        setInterval,
        clearInterval,
    }, options.window || {});

    const doc = Object.assign({
        readyState: 'complete',
        body,
        activeElement: null,
        getElementById: getEl,
        createElement: (tag) => makeFakeElement(tag),
        querySelector: () => null,
        querySelectorAll: () => [],
        addEventListener: (t, fn) => { (docListeners[t] = docListeners[t] || []).push(fn); },
        removeEventListener: (t, fn) => {
            if (docListeners[t]) docListeners[t] = docListeners[t].filter((f) => f !== fn);
        },
    }, options.document || {});

    const ctx = vm.createContext({
        window: win,
        self: win,
        document: doc,
        localStorage,
        performance: win.performance,
        CustomEvent: FakeEvent,
        Event: FakeEvent,
        Audio: options.Audio || FakeAudio,
        Blob: function FakeBlob(parts = [], opts = {}) { this.parts = parts; this.type = opts.type || ''; },
        URL: { createObjectURL: () => 'blob:vm-mock', revokeObjectURL() {} },
        CSS: { escape: (s) => String(s) },
        navigator: options.navigator || { mediaDevices: {} },
        Date,
        Map,
        Set,
        WeakMap,
        Proxy,
        AbortController,
        setTimeout: options.setTimeout || setTimeout,
        clearTimeout: options.clearTimeout || clearTimeout,
        setInterval: options.setInterval || setInterval,
        clearInterval: options.clearInterval || clearInterval,
        console: {
            log: (...a) => logs.log.push(a.join(' ')),
            warn: (...a) => logs.warn.push(a.join(' ')),
            error: (...a) => logs.error.push(a.join(' ')),
        },
        ...(options.globals || {}),
    });
    win.window = win;
    win.document = doc;

    return { ctx, win, doc, elements, logs, winListeners, docListeners, audioInstances, dispatches, localStorage };
}

function loadIntoVm(ctxOrHarness, relPath) {
    const ctx = ctxOrHarness?.ctx || ctxOrHarness;
    const abs = path.isAbsolute(relPath) ? relPath : path.join(ROOT, relPath);
    return vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

module.exports = { ROOT, makeFakeElement, makeFakeStorage, createBrowserVm, loadIntoVm };
