'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { makeMiniEl } = require('./helpers/mini_dom_harness.cjs');

const ROOT = path.resolve(__dirname, '..');

test('WatchFusion nuvio-native-viewport-connector.js: viewport scale, QR bridge, stream failover & sidebar click shield', () => {
    const openedUrls = [];
    const navigated = [];
    const playedStreams = [];
    const failedMarked = [];
    let timeoutQueue = [];
    let tid = 0;

    // Build inner iframe DOM
    const innerHead = makeMiniEl('head');
    const innerBody = makeMiniEl('body');
    const qrContainer = makeMiniEl('div', 'qr-container');
    const qrImg = makeMiniEl('img');
    qrImg.src = 'https://api.qrserver.com/v1/create-qr-code/?data=old';
    qrImg.naturalWidth = 0;
    qrContainer.appendChild(qrImg);
    const qrCodeText = makeMiniEl('div', 'qr-code-text');
    qrCodeText.innerText = 'Code: deadbeef0123456789abcdef';
    const qrActions = makeMiniEl('div', 'qr-actions');
    qrActions.className = 'qr-actions';
    qrActions.insertBefore = function (child, ref) {
        const idx = this.children.indexOf(ref);
        if (idx >= 0) this.children.splice(idx, 0, child);
        else this.children.push(child);
        child.parentElement = this;
        return child;
    };
    Object.defineProperty(qrActions, 'firstChild', { get() { return this.children[0] || null; } });

    const errOverlay = makeMiniEl('div', 'playerStartupErrorOverlay');
    const shell = makeMiniEl('div');
    shell.className = 'modern-sidebar-shell';
    const panel = makeMiniEl('div');
    panel.className = 'modern-sidebar-panel';
    const pill = makeMiniEl('button');
    pill.className = 'modern-sidebar-pill focusable';
    pill.dataset.action = 'expandSidebar';
    const navBtn = makeMiniEl('button');
    navBtn.className = 'modern-sidebar-nav-item focusable';
    navBtn.dataset.action = 'gotoSettings';
    let navBtnOnClick = 0;
    navBtn.onclick = () => { navBtnOnClick += 1; };
    shell.appendChild(panel);
    shell.appendChild(pill);
    shell.appendChild(navBtn);
    const legacySidebar = makeMiniEl('div');
    legacySidebar.className = 'home-sidebar';
    const outsideEl = makeMiniEl('div', 'outside-stage');

    [qrContainer, qrCodeText, qrActions, errOverlay, shell, legacySidebar, outsideEl].forEach((n) => innerBody.appendChild(n));

    const innerListeners = {};
    const innerWin = {
        Set,
        open: (url, target) => openedUrls.push([url, target]),
        qrcode: () => ({
            data: '',
            addData(d) { this.data = d; },
            make() {},
            createDataURL() { return `data:image/png;base64,LOCAL_${this.data.slice(-6)}`; },
        }),
        Router: {
            current: { sidebarExpanded: false, closeCalls: 0, closeSidebarToContent() { this.closeCalls += 1; } },
            getCurrentScreen() { return this.current; },
            navigate: (route) => navigated.push(route),
        },
        PlayerScreen: {
            streamCandidates: [
                { id: 's0', url: 'https://bad.invalid/0.m3u8', title: 'Bad Stream' },
                { id: 's1', url: 'https://good.invalid/1.m3u8', title: 'Good Stream' },
            ],
            currentStreamIndex: 0,
            activePlaybackUrl: 'https://bad.invalid/0.m3u8',
            mountToken: 42,
            getCurrentStreamCandidate() { return this.streamCandidates[this.currentStreamIndex]; },
            markPlaybackSourceFailed: (u, c) => failedMarked.push([u, c?.id]),
            clearPlaybackStallGuard: () => {},
            playStreamCandidate: (cand, opts) => playedStreams.push([cand.id, opts.mountToken]),
        },
        addEventListener: (t, fn) => { (innerListeners[t] ||= []).push(fn); },
    };

    const innerDocListeners = {};
    const innerDoc = {
        readyState: 'complete',
        defaultView: innerWin,
        head: innerHead,
        body: innerBody,
        documentElement: innerBody,
        getElementById: (id) => innerBody.querySelector(`#${id}`) || innerHead.querySelector(`#${id}`),
        querySelector: (sel) => innerBody.querySelector(sel),
        querySelectorAll: (sel) => innerBody.querySelectorAll(sel),
        createElement: (tag) => makeMiniEl(tag),
        addEventListener: (t, fn) => { (innerDocListeners[t] ||= []).push(fn); },
    };

    class FakeIFrame {
        constructor(id) {
            this.id = id;
            this.nodeType = 1;
            this.style = {};
            this.dataset = {};
            this.parentElement = { clientWidth: 960, clientHeight: 540, style: {} };
            this.contentDocument = innerDoc;
            this.contentWindow = innerWin;
            this._listeners = {};
        }
        addEventListener(t, fn) { (this._listeners[t] ||= []).push(fn); }
    }

    const frame = new FakeIFrame('nuvioFrame');
    let resizeCb = null;
    class FakeResizeObserver {
        constructor(cb) { resizeCb = cb; }
        observe() {}
        disconnect() {}
    }
    const mutationCbs = [];
    class FakeMutationObserver {
        constructor(cb) { mutationCbs.push(cb); }
        observe() {}
        disconnect() {}
    }

    const ctx = vm.createContext({
        Object, Array, Set, Map, String, Number, Boolean, Math, Date, RegExp,
        HTMLIFrameElement: FakeIFrame,
        Node: { ELEMENT_NODE: 1 },
        ResizeObserver: FakeResizeObserver,
        MutationObserver: FakeMutationObserver,
        setInterval: () => ++tid,
        clearInterval: () => {},
        setTimeout: (fn) => { const id = ++tid; timeoutQueue.push([id, fn]); return id; },
        clearTimeout: (id) => { timeoutQueue = timeoutQueue.filter(([x]) => x !== id); },
        Hls: { version: '1.0' },
        document: {
            documentElement: makeMiniEl('html'),
            querySelectorAll: (sel) => (sel === '#nuvioFrame' ? [frame] : []),
        },
    });
    ctx.window = ctx;

    const abs = path.join(ROOT, 'tools/WatchFusion/public/client/nuvio-native-viewport-connector.js');
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });

    // 1. Viewport scaling (960x540 -> 0.5 of 1920x1080) + Hls injection + resize rescale
    assert.equal(ctx.watchFusionNuvioNativeViewport.scale, 0.5);
    assert.equal(frame.dataset.watchfusionNuvioScale, '0.5');
    assert.equal(frame.dataset.watchfusionNuvioNativeViewport, '1920x1080');
    assert.equal(innerWin.Hls.version, '1.0');
    frame.parentElement.clientWidth = 480;
    frame.parentElement.clientHeight = 270;
    resizeCb();
    assert.equal(frame.dataset.watchfusionNuvioScale, '0.25');

    // 2. QR bridge replaces external qrserver image, binds click, injects Open in Browser button
    mutationCbs.forEach((cb) => cb([]));
    assert.match(qrImg.src, /^data:image\/png;base64,LOCAL_/);
    const openBtn = innerDoc.getElementById('qr-browser-open-btn');
    assert.ok(openBtn);
    openBtn.onclick({ preventDefault() {}, stopPropagation() {} });
    assert.equal(openedUrls[0][0], 'https://nuvio.tv/tv-login?code=deadbeef0123456789abcdef');

    // 3. Stream failover bridge advances from s0 to s1, hides overlay, records history, and resets
    innerWin.watchFusionStreamFailover.checkAndAutoAdvanceFailedStream(true);
    assert.equal(innerWin.PlayerScreen.currentStreamIndex, 1);
    assert.deepEqual(playedStreams, [['s1', 42]]);
    assert.deepEqual(failedMarked, [['https://bad.invalid/0.m3u8', 's0']]);
    assert.equal(errOverlay.classList.contains('hidden'), true);
    assert.equal(innerWin.watchFusionStreamFailover.attempts, 1);
    assert.equal(innerWin.watchFusionStreamFailover.history.length, 1);
    innerWin.watchFusionStreamFailover.reset();
    assert.equal(innerWin.watchFusionStreamFailover.attempts, 0);

    // 4. Sidebar click shield injects style once, expands on pill click, navigates on settings click, collapses on outside move
    assert.ok(innerDoc.getElementById('__watchfusion_sidebar_shield_style'));
    const mkEv = (type, target) => ({ type, target, stopPropagation() {}, stopImmediatePropagation() {}, preventDefault() {} });
    innerDocListeners.click[0](mkEv('click', pill));
    assert.equal(shell.classList.contains('expanded'), true);
    assert.equal(innerWin.Router.current.sidebarExpanded, true);

    innerDocListeners.click[0](mkEv('click', navBtn));
    assert.equal(navBtnOnClick, 1);
    assert.deepEqual(navigated, ['settings']);

    innerDocListeners.pointermove[0](mkEv('pointermove', outsideEl));
    assert.ok(timeoutQueue.length >= 1);
    const pending = [...timeoutQueue];
    timeoutQueue = [];
    pending.forEach(([, fn]) => fn());
    assert.equal(shell.classList.contains('expanded'), false);
    assert.equal(innerWin.Router.current.closeCalls, 1);
});
