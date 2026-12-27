'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const WF_DIR = path.join(ROOT, 'js/modules/features/watchfusion');

function matchSimple(el, sel) {
    if (!sel) return false;
    let rest = sel;
    const idm = rest.match(/#([A-Za-z0-9_-]+)/);
    if (idm) { if (el.id !== idm[1]) return false; rest = rest.replace(idm[0], ''); }
    for (const m of rest.matchAll(/\[([a-zA-Z0-9_-]+)(?:="([^"]*)")?\]/g)) {
        rest = rest.replace(m[0], '');
        const key = m[1], val = m[2];
        const camel = key.startsWith('data-') ? key.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase()) : null;
        const has = (key in el.attrs) || (camel && camel in el.dataset);
        const actual = key in el.attrs ? el.attrs[key] : (camel ? String(el.dataset[camel]) : null);
        if (!has || (val !== undefined && actual !== val)) return false;
    }
    for (const m of rest.matchAll(/\.([A-Za-z0-9_-]+)/g)) {
        rest = rest.replace(m[0], '');
        if (!el.classList.contains(m[1])) return false;
    }
    return !rest || el.tagName === rest.toUpperCase();
}

function makeEl(tag, opts = {}) {
    const classes = new Set((opts.className || '').split(/\s+/).filter(Boolean));
    return {
        tagName: tag.toUpperCase(), id: opts.id || '', type: '', rel: '', href: '', src: opts.src || '',
        title: '', textContent: opts.textContent || '', innerHTML: '', hidden: Boolean(opts.hidden),
        disabled: false, isConnected: true, dataset: { ...(opts.dataset || {}) }, attrs: { ...(opts.attrs || {}) },
        children: [], parent: null, _listeners: {},
        classList: {
            add: (...c) => c.forEach((x) => classes.add(x)),
            remove: (...c) => c.forEach((x) => classes.delete(x)),
            toggle: (c, f) => (f === undefined ? (classes.has(c) ? classes.delete(c) : classes.add(c)) : (f ? classes.add(c) : classes.delete(c))),
            contains: (c) => classes.has(c)
        },
        get className() { return [...classes].join(' '); },
        set className(v) { classes.clear(); String(v || '').split(/\s+/).filter(Boolean).forEach((x) => classes.add(x)); },
        setAttribute(k, v) { this.attrs[k] = String(v); },
        getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
        addEventListener(ev, fn) { (this._listeners[ev] = this._listeners[ev] || []).push(fn); },
        removeEventListener(ev, fn) { if (this._listeners[ev]) this._listeners[ev] = this._listeners[ev].filter((f) => f !== fn); },
        dispatch(ev, payload = {}) { (this._listeners[ev] || []).slice().forEach((f) => f(payload)); },
        append(...nodes) { for (const n of nodes) { n.parent = this; this.children.push(n); } },
        prepend(...nodes) { for (const n of nodes.reverse()) { n.parent = this; this.children.unshift(n); } },
        appendChild(n) { n.parent = this; this.children.push(n); return n; },
        insertBefore(n, ref) { n.parent = this; const i = this.children.indexOf(ref); if (i >= 0) this.children.splice(i, 0, n); else this.children.push(n); return n; },
        insertAdjacentElement(pos, n) { if (pos === 'afterend' && this.parent) { n.parent = this.parent; this.parent.children.splice(this.parent.children.indexOf(this) + 1, 0, n); } },
        replaceChildren(...nodes) { this.children = []; this.append(...nodes); },
        remove() { if (this.parent) this.parent.children = this.parent.children.filter((c) => c !== this); this.isConnected = false; },
        get lastElementChild() { return this.children[this.children.length - 1] || null; },
        matches(sel) {
            return sel.split(',').some((part) => {
                const tokens = part.trim().split(/\s+/);
                if (!matchSimple(this, tokens[tokens.length - 1])) return false;
                let cur = this.parent;
                for (let idx = tokens.length - 2; idx >= 0; idx--) {
                    while (cur && !matchSimple(cur, tokens[idx])) cur = cur.parent;
                    if (!cur) return false;
                    cur = cur.parent;
                }
                return true;
            });
        },
        closest(sel) { let cur = this; while (cur) { if (cur.matches(sel)) return cur; cur = cur.parent; } return null; },
        querySelectorAll(sel) {
            const out = [];
            const walk = (node) => { for (const c of node.children) { if (c.matches(sel)) out.push(c); walk(c); } };
            walk(this);
            return out;
        },
        querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
    };
}

function makeEnv(extra = {}) {
    const docRoot = makeEl('html'), head = makeEl('head'), body = makeEl('body');
    docRoot.append(head, body);
    const winListeners = {}, docListeners = {}, timers = [], observers = [];
    const env = {
        window: null,
        document: {
            readyState: 'complete', baseURI: 'http://127.0.0.1:8765/EveOS.html',
            documentElement: docRoot, head, body, fullscreenElement: null, fullscreenEnabled: true,
            createElement: (tag) => makeEl(tag),
            getElementById: (id) => docRoot.querySelector(`#${id}`),
            querySelector: (sel) => docRoot.querySelector(sel),
            querySelectorAll: (sel) => docRoot.querySelectorAll(sel),
            addEventListener: (ev, fn) => { (docListeners[ev] = docListeners[ev] || []).push(fn); },
            dispatch: (ev, payload = {}) => (docListeners[ev] || []).slice().forEach((f) => f(payload))
        },
        location: { protocol: 'http:', hostname: '127.0.0.1', href: 'http://127.0.0.1:8765/EveOS.html' },
        navigator: { userActivation: { isActive: true } },
        CustomEvent: class CustomEvent { constructor(type, init = {}) { this.type = type; this.detail = init.detail; } },
        MutationObserver: class MutationObserver {
            constructor(cb) { this.cb = cb; this.disconnected = false; observers.push(this); }
            observe(target, options) { if (options?.attributeFilter?.includes('hidden')) (this.hiddenTargets ??= new Set()).add(target); }
            disconnect() { this.disconnected = true; }
        },
        AbortController, AbortSignal, URL, Date, performance, JSON, Promise, Error,
        Object, Array, Set, Map, Number, String, Boolean, Math, Uint8Array,
        crypto: require('node:crypto').webcrypto,
        setTimeout: (fn, ms) => { timers.push({ fn, ms, cleared: false }); return timers.length; },
        clearTimeout: (id) => { if (timers[id - 1]) timers[id - 1].cleared = true; },
        setInterval: (fn, ms) => { timers.push({ fn, ms, interval: true, cleared: false }); return timers.length; },
        clearInterval: (id) => { if (timers[id - 1]) timers[id - 1].cleared = true; },
        addEventListener: (ev, fn) => { (winListeners[ev] = winListeners[ev] || []).push(fn); },
        dispatchEvent: (ev) => { (winListeners[ev.type] || []).slice().forEach((f) => f(ev)); },
        emitWin: (ev, payload) => { (winListeners[ev] || []).slice().forEach((f) => f(payload)); },
        _timers: timers, _observers: observers,
        ...extra
    };
    env.window = env;
    vm.createContext(env);
    return env;
}

function loadWf(env, file) {
    const full = path.join(WF_DIR, file);
    vm.runInContext(fs.readFileSync(full, 'utf8'), env, { filename: full });
}

test('watchfusion.bootstrap loads companions/styles and wires top-bar button via observer', async () => {
    let opened = 0, prepared = 0;
    const env = makeEnv({ EveWatchFusion: { prepareOpen: () => { prepared++; }, open: () => { opened++; } } });
    loadWf(env, 'watchfusion.bootstrap.js');
    const links = env.document.head.querySelectorAll('link');
    const scripts = env.document.head.querySelectorAll('script');
    assert.equal(links.length, 2);
    assert.deepEqual(links.map(link => link.rel), ['stylesheet', 'stylesheet']);
    assert.equal(scripts.length, 4);
    links[0].dispatch('load');
    links[1].dispatch('error');
    scripts.forEach((s) => s.dispatch('load'));
    await new Promise((r) => setImmediate(r));
    assert.equal(env.document.querySelector('.topbar-watchfusion-btn'), null);

    env.document.body.append(makeEl('button', { className: 'topbar-audioflix-btn' }));
    env._observers.forEach((o) => o.cb());
    const wfBtn = env.document.querySelector('.topbar-watchfusion-btn');
    assert.ok(wfBtn);
    assert.equal(wfBtn.getAttribute('aria-controls'), 'watchfusion-overlay');
    wfBtn.dispatch('click');
    assert.equal(prepared, 1);
    assert.equal(opened, 1);
    assert.equal(env._observers.some((o) => o.disconnected), true);
});

test('watchfusion.runtime-sensing resolves exposure origins, workspace URLs, probe cooldowns, and heartbeats', async () => {
    const fetchLog = [];
    let failProbe = false;
    const env = makeEnv({
        EveOSPortRegistry: { get: (k) => (k === 'WATCHFUSION_PORT' ? 9095 : 0) },
        fetch: async (url) => {
            fetchLog.push(url);
            if (failProbe) throw new Error('offline');
            return { ok: true, json: async () => ({ ok: true, app: 'WatchFusion', port: 9095 }) };
        }
    });
    loadWf(env, 'watchfusion.runtime-sensing.js');
    loadWf(env, 'watchfusion.js');
    const sensor = env.EveWatchFusionRuntimeSensor;
    assert.equal(sensor.port(), 9095);
    assert.equal(sensor.matchesControlStatus({ port: 9095 }), true);
    assert.equal(sensor.matchesControlStatus({ port: 9999 }), false);

    const lanOrigin = sensor.configureExposure({
        port: 9095, exposureMode: 'lan', publicUrl: 'http://192.168.1.44:9095/', running: true
    });
    assert.equal(lanOrigin, 'http://192-168-1-44.sslip.io:9095');
    assert.equal(sensor.isCandidateOrigin('http://192-168-1-44.sslip.io:9095'), true);
    assert.equal(sensor.isCandidateOrigin('http://192.168.1.44:9095'), true);
    assert.equal(sensor.isCandidateOrigin('https://evil.example:9095'), false);

    const embedUrl = sensor.workspaceUrl({ exposureMode: 'lan', publicUrl: 'http://192.168.1.44:9095/' });
    assert.equal(embedUrl.searchParams.get('eveos'), '1');
    assert.equal(embedUrl.searchParams.get('eveosShareMode'), 'lan');

    const [p1, p2] = await Promise.all([
        sensor.probeOrigin('http://192-168-1-44.sslip.io:9095'),
        sensor.probeOrigin('http://192-168-1-44.sslip.io:9095')
    ]);
    assert.equal(p1.origin, 'http://192-168-1-44.sslip.io:9095');
    assert.equal(p2.origin, p1.origin);
    assert.equal(fetchLog.length, 1);
    await sensor.probeOrigin(p1.origin);
    assert.equal(fetchLog.length, 2, 'a completed check must not mask a later runtime change');

    failProbe = true;
    assert.equal(await sensor.probeOrigin('http://127.0.0.1:9095'), null);
    const countAfterFail = fetchLog.length;
    assert.equal(await sensor.probeOrigin('http://127.0.0.1:9095'), null);
    assert.equal(fetchLog.length, countAfterFail);

    const presenceEvents = [];
    env.addEventListener('eve:watchfusion-presence', (e) => presenceEvents.push(e.detail));
    env.emitWin('message', {
        origin: 'https://evil.example',
        data: { source: 'WatchFusion', version: 1, type: 'watchfusion:embedded-presence', url: 'https://evil.example/' }
    });
    assert.equal(presenceEvents.length, 0);
    env.emitWin('message', {
        origin: 'http://192-168-1-44.sslip.io:9095',
        data: { source: 'WatchFusion', version: 1, type: 'watchfusion:embedded-presence', url: 'http://192-168-1-44.sslip.io:9095/?eveos=1', storageAccess: true }
    });
    assert.equal(sensor.heartbeatState().embedded, true);
    assert.equal(sensor.heartbeatState().embeddedStorageAccess, true);
    env.emitWin('message', { data: { source: 'WatchFusion', version: 1, type: 'watchfusion:origin-idle-ready', idle: true } });
    assert.equal(env.EveWatchFusion.getState().open, false);
    assert.equal(env.EveWatchFusion.getState().presence.embeddedStorageAccess, true);
    sensor.configureExposure({ port: 9095, exposureMode: 'cloudflare', publicUrl: 'https://watch.example/' });
    assert.equal(sensor.isCandidateOrigin('https://watch.example'), true);
    assert.equal(sensor.isCandidateOrigin('https://other.example'), false);
    sensor.configureExposure({ port: 9095, exposureMode: 'local' });
    assert.equal(sensor.isCandidateOrigin('https://watch.example'), false);
});

test('watchfusion.continuity registers roles, queues handoffs until embedded mounts, and focuses detached owner', () => {
    const embeddedMsgs = [], detachedMsgs = [];
    let reopened = 0, focused = 0;
    const embeddedWin = { postMessage: (msg, origin) => embeddedMsgs.push({ msg, origin }) };
    const detachedWin = { closed: false, focus: () => { focused++; }, postMessage: (msg, origin) => detachedMsgs.push({ msg, origin }) };
    const env = makeEnv({
        EveWatchFusionRuntimeSensor: { isCandidateOrigin: (o) => o === 'http://127.0.0.1:9095' },
        EveWatchFusion: { getDetachedWindow: () => detachedWin, open: () => { reopened++; } }
    });
    const overlay = makeEl('div', { id: 'watchfusion-overlay' });
    const frame = makeEl('iframe', { className: 'watchfusion-frame' });
    frame.contentWindow = embeddedWin;
    overlay.append(frame);
    const topBtn = makeEl('button', { className: 'topbar-watchfusion-btn' });
    env.document.body.append(overlay, topBtn);

    loadWf(env, 'watchfusion.continuity.js');
    const sid = env.EveWatchFusionContinuity.sessionId();
    env.emitWin('message', {
        source: detachedWin, origin: 'http://127.0.0.1:9095',
        data: { source: 'WatchFusion', version: 1, type: 'watchfusion:detached-presence', detached: true, windowName: 'eveWatchFusionWindow' }
    });
    assert.equal(detachedMsgs[0].msg.type, 'watchfusion:continuity-config');
    env.emitWin('message', {
        source: detachedWin, origin: 'http://127.0.0.1:9095',
        data: { source: 'WatchFusion', version: 2, sessionId: sid, role: 'detached', type: 'watchfusion:continuity-handoff', targetRole: 'embedded', requestId: 'req-1' }
    });
    assert.equal(embeddedMsgs.length, 0);

    env.emitWin('message', {
        source: embeddedWin, origin: 'http://127.0.0.1:9095',
        data: { source: 'WatchFusion', version: 1, type: 'watchfusion:embedded-presence', embedded: true }
    });
    assert.equal(embeddedMsgs.some((m) => m.msg.type === 'watchfusion:continuity-handoff' && m.msg.requestId === 'req-1'), true);

    env.emitWin('message', {
        source: embeddedWin, origin: 'http://127.0.0.1:9095',
        data: { source: 'WatchFusion', version: 2, sessionId: sid, role: 'embedded', type: 'watchfusion:continuity-applied', sourceRole: 'detached', targetRole: 'detached', requestId: 'req-1' }
    });
    assert.equal(env.EveWatchFusionContinuity.ownerRole(), 'detached');
    env.document.dispatch('click', { target: frame, preventDefault: () => assert.fail('unrelated click intercepted') });
    assert.equal(focused, 0);
    let prevented = false;
    env.document.dispatch('click', { target: topBtn, preventDefault: () => { prevented = true; }, stopImmediatePropagation: () => {} });
    assert.equal(prevented, true);
    assert.equal(focused, 1);

    env.emitWin('message', {
        source: detachedWin, origin: 'http://127.0.0.1:9095',
        data: { source: 'WatchFusion', version: 2, sessionId: sid, role: 'detached', type: 'watchfusion:reattach-request' }
    });
    assert.equal(reopened, 1);
});

test('watchfusion.frame-capabilities patches allow permissions, tracks presence, reloads, and handles FS22 presentation', async () => {
    const childMsgs = [], fetchCalls = [];
    const frameWin = { postMessage: (msg, origin) => childMsgs.push({ msg, origin }) };
    const env = makeEnv({
        EveWatchFusion: { getState: () => ({ exposureMode: 'local' }), getDetachedWindow: () => null },
        EveWatchFusionRuntimeSensor: { isCandidateOrigin: (o) => o === 'http://127.0.0.1:9095', probe: async () => ({ ok: true }) },
        EveOSLocalControl: { baseUrl: () => 'http://127.0.0.1:9082' },
        fetch: async (url, opts) => { fetchCalls.push({ url, opts }); return { ok: true, json: async () => ({ ok: true, opened: true }) }; }
    });
    const overlay = makeEl('div', { id: 'watchfusion-overlay' });
    const wrap = makeEl('div', { className: 'watchfusion-frame-wrap' });
    const frame = makeEl('iframe', { className: 'watchfusion-frame', src: 'http://127.0.0.1:9095/?eveos=1' });
    frame.contentWindow = frameWin;
    wrap.requestFullscreen = async () => { env.document.fullscreenElement = wrap; };
    env.document.exitFullscreen = async () => { env.document.fullscreenElement = null; };
    wrap.append(frame);
    overlay.append(makeEl('div', { className: 'watchfusion-head-actions' }), wrap);
    env.document.body.append(overlay);

    loadWf(env, 'watchfusion.frame-capabilities.js');
    assert.match(frame.getAttribute('allow'), /webgpu/);
    assert.match(frame.getAttribute('allow'), /fullscreen/);
    assert.equal(wrap.dataset.frameState, 'loading');
    assert.equal(env.EveWatchFusionFrameCapabilities.established(), false);

    env.emitWin('message', {
        source: frameWin, origin: 'http://127.0.0.1:9095',
        data: { source: 'WatchFusion', version: 1, type: 'watchfusion:embedded-presence', time: Date.now(), url: frame.src }
    });
    assert.equal(env.EveWatchFusionFrameCapabilities.established(), true);
    assert.equal(wrap.dataset.frameState, 'ready');
    assert.equal(env.EveWatchFusionFrameCapabilities.reload(true), true);
    assert.match(frame.src, /_wfReload=/);
    assert.equal(env.EveWatchFusionFrameCapabilities.established(), false);

    env.emitWin('message', {
        source: frameWin, origin: 'http://127.0.0.1:9095',
        data: { type: 'watchfusion:extension-folder', package: 'watchfusion', requestId: 'ext-1' }
    });
    await new Promise((r) => setImmediate(r));
    assert.equal(fetchCalls.length, 1);
    assert.equal(childMsgs.some((m) => m.msg.type === 'watchfusion:extension-folder-result' && m.msg.ok === true), true);

    const token = 'token-1234567890abcdef';
    env.emitWin('message', { source: frameWin, origin: 'http://127.0.0.1:9095', data: { channel: 'watchfusion:embedded-presentation-v1', kind: 'hello', token } });
    env.emitWin('message', { source: frameWin, origin: 'http://127.0.0.1:9095', data: { channel: 'watchfusion:embedded-presentation-v1', kind: 'request', token } });
    await new Promise((r) => setImmediate(r));
    assert.equal(env.EveWatchFusionEmbeddedPresentation.evidence().mode, 'native-shell');
    const latestState = childMsgs.filter((m) => m.msg.kind === 'state').pop().msg;
    env.emitWin('message', { source: frameWin, origin: 'http://127.0.0.1:9095', data: { channel: 'watchfusion:embedded-presentation-v1', kind: 'layout', token, seq: latestState.seq, ready: true } });
    assert.equal(env.EveWatchFusionEmbeddedPresentation.evidence().layoutReady, true);
    frame.dispatch('load');
    assert.equal(env.EveWatchFusionEmbeddedPresentation.evidence().childLoads, 1);
    assert.equal(env.EveWatchFusionEmbeddedPresentation.evidence().layoutReady, false);
    env.emitWin('message', { source: frameWin, origin: 'http://127.0.0.1:9095', data: { channel: 'watchfusion:embedded-presentation-v1', kind: 'exit', token } });
    await new Promise((r) => setImmediate(r));
    assert.equal(env.EveWatchFusionEmbeddedPresentation.evidence().mode, 'windowed');
    overlay.hidden = true;
    env._observers.filter(o => !o.disconnected && o.hiddenTargets?.has(overlay)).forEach(o => o.cb());
    assert.equal(env.EveWatchFusionEmbeddedPresentation.evidence().childLoads, 0);
    assert.equal(wrap.dataset.wfFs22Ready, undefined);
});

test('watchfusion.reload, resilience, selective-start, and audioflix-link enforce lifecycle and media contracts', async () => {
    let restartCalls = 0, wfRefreshed = 0, launchPosts = 0, peerInstance = null, tapReleased = 0, muteReleased = 0;
    const overlay = makeEl('div', { id: 'watchfusion-overlay' });
    const actions = makeEl('div', { className: 'watchfusion-head-actions' });
    const startBtn = makeEl('button', { dataset: { wfAction: 'start' }, textContent: 'Start WatchFusion' });
    const msgEl = makeEl('div', { dataset: { wfMessage: '1' }, textContent: 'Failed to fetch' });
    const idle = makeEl('div', { className: 'watchfusion-idle' });
    const frame = makeEl('iframe', { className: 'watchfusion-frame' });
    const peerReplies = [], transportLog = [];
    const frameWin = { postMessage: (msg, origin) => peerReplies.push({ msg, origin }) };
    frame.contentWindow = frameWin;
    actions.append(makeEl('button', { dataset: { wfAction: 'stop' } }), startBtn);
    overlay.append(actions, msgEl, idle, frame);

    const env = makeEnv({
        EveWatchFusion: { ready: true, getState: () => ({ running: true, port: 9095 }), open: async () => {}, refresh: async () => { wfRefreshed++; }, getDetachedWindow: () => null },
        EveOSLocalControl: { baseUrl: () => 'http://127.0.0.1:9082', ensure: async () => ({ ok: true }) },
        EveOSServiceReload: { restart: async (svc, opts) => { restartCalls++; return { serviceRestarted: true, message: `${svc} restarted on ${opts.port}` }; } },
        EveWatchFusionRuntimeSensor: { isCandidateOrigin: (o) => o === 'http://127.0.0.1:9095' },
        WatchFusionLivePeer: class { constructor(cfg) { this.cfg = cfg; this.meta = []; peerInstance = this; } metadata(m) { this.meta.push(m); } stop() {} },
        EveAudioflixAudio: {
            getPlaybackState: () => ({ item: { id: 't1', title: 'Track 1', volume: 0.7 }, paused: true, currentTime: 10, duration: 120, provider: 'direct' }),
            getWaveformController: () => ({
                getActivePlayer: () => ({ playbackRate: 1, volume: 0.7 }),
                createLiveTap: async () => ({ stream: { id: 's1' }, release: () => { tapReleased++; } }),
                acquireSpeakerMute: () => () => { muteReleased++; }
            })
        },
        EveAudioflixTransportControl: {
            resume: async () => transportLog.push('resume'), pause: async () => transportLog.push('pause'),
            seek: async (t) => transportLog.push(`seek:${t}`), setRate: (r) => transportLog.push(`rate:${r}`),
            setVolume: (v) => transportLog.push(`vol:${v}`)
        },
        EveAudioflix: {
            queueConnection: {
                snapshot: () => ({ groupName: 'Mix', entries: [{ id: 't1' }], currentIndex: 0, shuffle: false, loop: false, actions: [] }),
                step: async (d) => transportLog.push(`step:${d}`), jump: async (i) => transportLog.push(`jump:${i}`),
                move: (a, b) => transportLog.push(`move:${a}->${b}`), action: async (a) => transportLog.push(`action:${a}`)
            }
        },
        fetch: async (url) => (url.endsWith('/launch')
            ? (launchPosts++, { ok: true, json: async () => ({ message: 'Terminal open' }) })
            : { ok: true, json: async () => ({ running: true, exposureMode: 'local', message: 'Online now' }) })
    });
    env.document.body.append(overlay);

    loadWf(env, 'watchfusion.reload.js');
    const restartBtn = actions.querySelector('[data-wf-shared-restart]');
    assert.ok(restartBtn && restartBtn.hidden === false);
    restartBtn.dispatch('click');
    assert.equal(restartBtn.textContent, 'Confirm restart');
    assert.equal(restartCalls, 0);
    restartBtn.dispatch('click');
    assert.equal(restartBtn.disabled, true);
    await new Promise((r) => setImmediate(r));
    assert.equal(restartBtn.disabled, false);
    assert.equal(restartCalls, 1);
    assert.equal(wfRefreshed, 1);
    assert.match(msgEl.textContent, /restarted on 9095/);

    loadWf(env, 'watchfusion.resilience.js');
    env.emitWin('eve:watchfusion-status', { detail: { state: 'blocked', port: 9095, components: { nuvio: { ready: true, message: 'Nuvio ok' } } } });
    assert.match(msgEl.textContent, /Port 9095 is currently occupied/);
    idle.querySelector('[data-wf-offline-tab="nuvio"]').dispatch('click');
    assert.match(idle.querySelector('[data-wf-offline-panel]').querySelector('strong').textContent, /Nuvio/);
    const panel = idle.querySelector('[data-wf-offline-panel]');
    assert.equal(panel.querySelector('[data-wf-action="refresh"]').textContent, 'Refresh status');
    assert.equal(panel.querySelector('[data-wf-action="start"]').textContent, 'Start WatchFusion');

    loadWf(env, 'watchfusion.selective-start.js');
    env.document.dispatch('click', { target: startBtn, preventDefault: () => {}, stopImmediatePropagation: () => {} });
    await new Promise((r) => setImmediate(r));
    await new Promise((r) => setImmediate(r));
    assert.equal(launchPosts, 1);
    assert.equal(wfRefreshed, 2);
    assert.equal(msgEl.textContent, 'Online now');
    assert.equal(startBtn.disabled, false);
    assert.equal(startBtn.textContent, 'Start WatchFusion');

    loadWf(env, 'watchfusion.audioflix-link.js');
    env.emitWin('message', { source: frameWin, origin: 'http://127.0.0.1:9095', data: { type: 'watchfusion:audioflix-probe', requestId: 'af-1' } });
    assert.equal(peerReplies.some((r) => r.msg.type === 'watchfusion:audioflix-ready' && r.msg.requestId === 'af-1'), true);
    env.emitWin('message', { source: frameWin, origin: 'http://127.0.0.1:9095', data: { type: 'watchfusion:audioflix-start', requestId: 'af-1', config: { id: 'live-1', base: 'http://127.0.0.1:9095/api' } } });
    await new Promise((r) => setImmediate(r));
    assert.equal(env.EveWatchFusionAudioflixLink.active(), true);
    await peerInstance.cfg.onControl('toggle');
    await peerInstance.cfg.onControl('seek', 42);
    await peerInstance.cfg.onControl('rate', 1.25);
    await peerInstance.cfg.onControl('volume', 0.5);
    await peerInstance.cfg.onControl('next');
    await peerInstance.cfg.onControl('queue-move-down', 0);
    await peerInstance.cfg.onControl('shuffle');
    assert.deepEqual(transportLog, ['resume', 'seek:42', 'rate:1.25', 'vol:0.5', 'step:1', 'move:0->1', 'action:shuffle-music-group']);
    env.EveWatchFusionAudioflixLink.stop();
    assert.equal(tapReleased, 1);
    assert.equal(muteReleased, 1);
    assert.equal(env.EveWatchFusionAudioflixLink.active(), false);
});
