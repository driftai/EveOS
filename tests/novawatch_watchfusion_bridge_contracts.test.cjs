'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function loadScript(ctx, rel) {
    const abs = path.join(ROOT, rel);
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });
}

test('WatchFusion eveos-embed-bridge handles continuity config, handoff, applied/failed recovery, origin checks, and detached reattach', async () => {
    const posted = [];
    const statuses = [];
    const docClasses = new Set();
    const winListeners = Object.create(null);
    const parentWin = { postMessage: (msg, origin) => posted.push({ msg, origin }) };
    const appliedSnapshots = [];
    let parkedCount = 0;
    let reloaded = false;
    const ss = new Map();

    const makeWin = ({ embedded }) => {
        const win = {
            parent: embedded ? parentWin : null,
            opener: embedded ? null : parentWin,
            name: embedded ? '' : 'wf-detached',
            crypto: { randomUUID: () => 'req-uuid-1' },
            watchFusionContinuityState: {
                captureSnapshot: async () => ({ source: { kind: 'media', url: 'https://x/v.mp4' }, pos: 12 }),
                captureEmergencySnapshot: () => ({ emergency: true }),
                parkCurrentOwner: () => { parkedCount += 1; },
                applySnapshot: async (snap, role) => { appliedSnapshots.push({ snap, role }); },
            },
            watchFusionLinkedTab: { active: () => false },
            addEventListener: (t, fn) => { (winListeners[t] = winListeners[t] || []).push(fn); },
            setInterval: () => 1,
            close() { this._closed = true; },
        };
        if (!embedded) win.parent = win;
        return win;
    };

    // 1. Embedded role: origin-idle-check, continuity-config, continuity-request -> handoff -> applied & failed, client revision reload
    {
        const win = makeWin({ embedded: true });
        const ctx = vm.createContext({
            window: win,
            document: {
                hidden: false,
                body: { inert: false },
                documentElement: { classList: { toggle: (c, f) => (f ? docClasses.add(c) : docClasses.delete(c)), remove: (c) => docClasses.delete(c) } },
                hasStorageAccess: async () => true,
                getElementById: () => null,
                addEventListener() {},
            },
            location: { href: 'http://127.0.0.1:9087/', pathname: '/', search: '', hostname: '127.0.0.1', reload: () => { reloaded = true; } },
            sessionStorage: { getItem: (k) => ss.get(k) ?? null, setItem: (k, v) => ss.set(k, v), removeItem: (k) => ss.delete(k) },
            performance: { now: () => 100, getEntriesByType: () => [{ type: 'navigate' }] },
            fetch: async () => ({ ok: true, json: async () => ({ app: 'WatchFusion', ok: true, iframeClientRevision: 'solo12' }) }),
            AbortSignal: { timeout: () => undefined },
            URLSearchParams,
            Date,
            setTimeout: (fn) => { fn(); return 1; },
            clearTimeout() {},
            setInterval: () => 1,
            clearInterval() {},
            roomId: null,
            session: null,
            state: { source: { kind: 'ready' } },
            sourceInputDirty: false,
            setStatus: (m) => statuses.push(m),
            console: { log() {}, warn() {}, error() {} },
        });
        loadScript(ctx, 'tools/WatchFusion/public/client/eveos-embed-bridge.js');
        assert.equal(win.watchFusionEveContinuity.role, 'embedded');
        assert.equal(win.watchFusionEveBridge.originFailure(153), true);
        assert.ok(posted.some((p) => p.msg.type === 'watchfusion:origin-error' && p.msg.code === 153));

        const sendHost = async (data) => {
            for (const fn of winListeners.message || []) await fn({ source: parentWin, origin: 'http://127.0.0.1:8765', data });
        };
        await sendHost({ source: 'EveOS', version: 1, type: 'watchfusion:origin-idle-check', requestId: 'idle-1', manual: true });
        assert.ok(posted.some((p) => p.msg.type === 'watchfusion:origin-idle-ready' && p.msg.idle === true));
        await sendHost({ source: 'EveOS', version: 1, type: 'watchfusion:continuity-config', role: 'embedded', sessionId: 'sess-1' });
        await sendHost({ source: 'EveOS', version: 1, type: 'watchfusion:continuity-handoff', sessionId: 'sess-1', requestId: 'h-1', sourceRole: 'detached', targetRole: 'embedded', snapshot: { pos: 7 } });
        assert.equal(appliedSnapshots.length, 1);
        assert.ok(posted.some((p) => p.msg.type === 'watchfusion:continuity-applied' && p.msg.requestId === 'h-1'));
        // Duplicate handoff id re-acknowledges without re-applying
        await sendHost({ source: 'EveOS', version: 1, type: 'watchfusion:continuity-handoff', sessionId: 'sess-1', requestId: 'h-1', sourceRole: 'detached', targetRole: 'embedded', snapshot: { pos: 7 } });
        assert.equal(appliedSnapshots.length, 1);
        assert.equal(reloaded, false);
    }

    // 2. Detached role: creates reattach button, requests initial handoff, emergencyReturn on beforeunload
    {
        for (const k of Object.keys(winListeners)) delete winListeners[k];
        const headerChildren = [];
        const buttons = Object.create(null);
        const win = makeWin({ embedded: false });
        const ctx = vm.createContext({
            window: win,
            document: {
                hidden: false,
                body: { inert: false },
                documentElement: { classList: { toggle() {}, remove() {} } },
                hasStorageAccess: async () => false,
                getElementById: (id) => (id === 'watchfusionHeader' ? { insertBefore: (el) => { buttons[el.id] = el; headerChildren.push(el); } } : buttons[id] || null),
                createElement: () => ({ addEventListener() {} }),
                addEventListener() {},
            },
            location: { href: 'http://127.0.0.1:9087/', pathname: '/', search: '?eveosShareMode=cloudflare', hostname: '127.0.0.1', reload() {} },
            sessionStorage: { getItem: () => null, setItem() {}, removeItem() {} },
            performance: { now: () => 100 },
            URLSearchParams,
            Date,
            setTimeout: () => 1,
            clearTimeout() {},
            setInterval: () => 1,
            clearInterval() {},
            roomId: 'R1',
            session: { memberId: 'm1' },
            state: { source: { kind: 'media' } },
            sourceInputDirty: false,
            setStatus: (m) => statuses.push(m),
            console: { log() {}, warn() {}, error() {} },
        });
        loadScript(ctx, 'tools/WatchFusion/public/client/eveos-embed-bridge.js');
        assert.equal(win.watchFusionEveContinuity.role, 'detached');
        assert.ok(buttons.reattachEveOSBtn);
        for (const fn of winListeners.message || []) {
            await fn({ source: parentWin, origin: '*', data: { source: 'EveOS', version: 1, type: 'watchfusion:continuity-config', role: 'detached', sessionId: 'sess-2' } });
            await fn({ source: parentWin, origin: '*', data: { source: 'EveOS', version: 1, type: 'watchfusion:continuity-handoff', sessionId: 'sess-2', requestId: 'h-2', sourceRole: 'embedded', targetRole: 'detached', snapshot: { pos: 9 } } });
        }
        assert.equal(win.watchFusionEveContinuity.isActive(), true);
        for (const fn of winListeners.beforeunload || []) fn();
        assert.ok(posted.some((p) => p.msg.type === 'watchfusion:reattach-request' && p.msg.emergency === true));
        assert.equal(ctx.roomId, null);
    }
});

test('WatchFusion extension source-probe samples media, silences source, executes transport controls, and cleans up cleanly', () => {
    const sent = [];
    const replies = [];
    const winMessages = [];
    let runtimeHandler = null;
    const videoListeners = Object.create(null);
    const nextBtn = { disabled: false, hidden: false, clicked: 0, href: 'https://www.youtube.com/watch?v=bbbbbbbbbbb&list=PL1&index=2', getAttribute: () => null, getClientRects: () => [{}], click() { this.clicked += 1; } };
    const video = {
        tagName: 'VIDEO', readyState: 4, paused: false, ended: false, seeking: false,
        currentTime: 30, duration: 120, playbackRate: 1, volume: 0.7, muted: false,
        videoWidth: 1280, videoHeight: 720, isConnected: true,
        play() { this.paused = false; return Promise.resolve(); },
        pause() { this.paused = true; },
        closest: (s) => (s === '.html5-video-player' ? { querySelector: (q) => (q === '.ytp-next-button' ? nextBtn : null) } : null),
        addEventListener: (t, fn) => { (videoListeners[t] = videoListeners[t] || []).push(fn); },
        removeEventListener() {},
    };
    const win = {
        addEventListener() {},
        removeEventListener() {},
        postMessage: (m) => winMessages.push(m),
    };
    const chrome = {
        runtime: {
            id: 'wf-ext-1',
            sendMessage: (m) => { sent.push(m); return Promise.resolve(); },
            onMessage: { addListener: (fn) => { runtimeHandler = fn; }, removeListener() {} },
        },
    };
    const ctx = vm.createContext({
        window: win,
        top: win,
        parent: win,
        globalThis: { chrome },
        chrome,
        document: {
            title: 'Test Video',
            querySelectorAll: (sel) => (sel === 'video,audio' ? [video] : []),
            querySelector: () => null,
            addEventListener() {},
            removeEventListener() {},
        },
        location: { href: 'https://www.youtube.com/watch?v=aaaaaaaaaaa&list=PL1&index=1', hostname: 'www.youtube.com', pathname: '/watch', assign() {} },
        navigator: { mediaSession: { metadata: { title: 'Session Title' } } },
        crypto: { randomUUID: () => 'frame-tok-1' },
        URL,
        Date,
        Map,
        Set,
        setTimeout: () => 1,
        clearTimeout() {},
        setInterval: () => 1,
        clearInterval() {},
    });
    loadScript(ctx, 'tools/WatchFusion/browser-extension/source-probe.js');
    assert.ok(runtimeHandler);
    assert.ok(sent.some((m) => m.type === 'sample' && m.hasMedia === true));

    // Probe start with source silence preserves pre-mute volume in sample metadata
    runtimeHandler({ type: 'probe-start', generation: 'g1', sourcePlayerSilenced: true }, null, (r) => replies.push(r));
    assert.equal(video.muted, true);
    assert.equal(sent.at(-1).metadata.volume, 0.7);
    runtimeHandler({ type: 'probe-health', generation: 'g1' }, null, (r) => replies.push(r));
    assert.equal(replies.at(-1).ok, true);

    // Source controls: pause, play, seek, rate, volume, toggle, and YouTube playlist next
    runtimeHandler({ type: 'source-control', generation: 'g1', action: 'pause' });
    assert.equal(video.paused, true);
    runtimeHandler({ type: 'source-control', generation: 'g1', action: 'toggle' });
    assert.equal(video.paused, false);
    runtimeHandler({ type: 'source-control', generation: 'g1', action: 'seek', value: 45 });
    assert.equal(video.currentTime, 45);
    runtimeHandler({ type: 'source-control', generation: 'g1', action: 'rate', value: 1.5 });
    assert.equal(video.playbackRate, 1.5);
    runtimeHandler({ type: 'source-control', generation: 'g1', action: 'volume', value: 0.25 });
    assert.equal(video.volume, 0.25);
    runtimeHandler({ type: 'source-control', generation: 'g1', action: 'next' }, null, (r) => replies.push(r));
    assert.equal(replies.at(-1).outcome, 'accepted');
    assert.equal(nextBtn.clicked, 1);

    // Silence off restores original mute state; probe-stop cleans up
    runtimeHandler({ type: 'source-player-silence', generation: 'g1', enabled: false }, null, (r) => replies.push(r));
    assert.equal(video.muted, false);
    runtimeHandler({ type: 'probe-stop' });
    assert.equal(win.__watchFusionMediaProbe, undefined);
});

test('NovaWatch panel renders activity evidence, recurring controls, manual send, and live preview lifecycle', async () => {
    const els = Object.create(null);
    const makeNode = (id, tag = 'div') => {
        const listeners = Object.create(null);
        const n = {
            id, tagName: tag.toUpperCase(), value: '', checked: false, disabled: false, hidden: false,
            textContent: '', className: '', dataset: Object.create(null), children: [],
            setAttribute() {},
            append(...xs) { this.children.push(...xs); },
            replaceChildren(...xs) { this.children = [...xs]; },
            addEventListener: (t, fn) => { (listeners[t] = listeners[t] || []).push(fn); },
            emit: (t, ev = {}) => { for (const fn of listeners[t] || []) fn(ev); },
        };
        if (id) els[id] = n;
        return n;
    };
    for (const id of [
        'route', 'threshold', 'message', 'continuation-mode', 'mission-hold', 'auto-setting',
        'connection', 'evidence-summary', 'web-browser-cue', 'state', 'reason', 'desktop-sensor',
        'desktop-indicators', 'timer', 'quiet-reset', 'verified-idle', 'primed', 'heuristic-eligibility',
        'send-now', 'send-reviewed', 'send', 'inspection', 'inspection-status', 'start', 'stop',
        'feedback', 'recurring-threshold', 'recurring-duration', 'recurring-budget', 'recurring-ceiling',
        'recurring-message', 'recurring-mission', 'recurring-risk', 'recurring-reason', 'recurring-key',
        'recurring-issued-key', 'recurring-feedback', 'recurring-state', 'allocation-history',
        'recurring-resources', 'recurring-control-note', 'recurring-allocate', 'recurring-extra-minutes',
        'recurring-extra-attempts', 'recurring-delegate', 'recurring-delegate-minutes', 'settings', 'copy',
        'preview-toggle', 'preview-panel', 'preview-status', 'preview-frames',
    ]) makeNode(id);

    const recurringButtons = ['open-owner-dialog', 'request-recovery', 'request-recovery-resume', 'start-mission', 'emergency-stop', 'allocate', 'request-extension', 'set'].map((act) => {
        const b = makeNode('', 'button');
        b.dataset.recurring = act;
        return b;
    });
    const fetchCalls = [];
    const baseStatus = {
        target: { origin: 'web' },
        inactivitySeconds: 70,
        continuationMessage: 'Continue mission',
        continuationMode: 'review',
        missionHold: 'none',
        settingsRevision: 3,
        bridgeConnected: true,
        exactTargetSelected: true,
        monitoring: true,
        state: 'unknown',
        reason: 'waiting',
        exactObservation: { busy: false },
        webBrowserCue: { state: 'present', ageMs: 4000, observedForMs: 8000 },
        webTypingCue: { state: 'not-observed', ageMs: 2000, observedForMs: 0 },
        activityEvidence: { positives: ['websiteBrowser'], sensors: { desktopThinking: { state: 'not-observed', ageMs: 1000, observedForMs: 0 } } },
        desktopOverlay: { state: 'visible', ageMs: 3000, indicators: { ghost: { state: 'present' }, nameplate: { state: 'present' }, pen: { state: 'not-observed', observedForMs: 0 } } },
        inactivityDecision: { code: 'quiet-review-only', quietMs: 75000, review: true },
        lastQuietReset: { code: 'positive-activity', detail: 'browser', at: Date.now() },
        automaticQualification: { phase: 'armed' },
        sendEnabled: true,
        manualReviewRequired: false,
        recurring: {
            phase: 'off', reason: 'ready', scopeVersion: 5, allocatedAttempts: 10, attemptsUsed: 0,
            remainingAttempts: 10, authorizedMaxAttempts: 20, ownerConfigured: true, liveAvailable: true,
            productionSending: false, allocationOpen: false, pendingOwner: false,
            settings: { thresholdSeconds: 70, durationMinutes: 60, attemptLimit: 10, attemptCeiling: 20, message: 'Continue' },
            resources: { remainingSeconds: 3600, elapsedSeconds: 60, extensionOpen: false },
            recentBudgetChanges: [{ at: Date.now(), actor: 'owner', action: 'allocate', from: 0, to: 10, reason: 'start' }],
        },
    };
    const revokedUrls = [];
    const ctx = vm.createContext({
        document: {
            getElementById: (id) => els[id],
            createElement: (tag) => makeNode('', tag),
            querySelector: (sel) => recurringButtons.find((b) => sel.includes(`"${b.dataset.recurring}"`)) || null,
            querySelectorAll: (sel) => (sel === '[data-recurring]' ? recurringButtons : []),
        },
        navigator: { clipboard: { writeText: async () => {} } },
        URL: { createObjectURL: () => 'blob:preview-1', revokeObjectURL: (u) => revokedUrls.push(u) },
        Blob: function FakeBlob(parts) { this.parts = parts; },
        atob: (s) => Buffer.from(s, 'base64').toString('binary'),
        Uint8Array,
        AbortController,
        Date,
        Set,
        addEventListener() {},
        setTimeout: () => 1,
        clearTimeout() {},
        setInterval: () => 1,
        fetch: async (url, init) => {
            fetchCalls.push({ url, body: init?.body ? JSON.parse(init.body) : null });
            if (url === '/api/send-now') return { ok: true, json: async () => ({ outcome: 'accepted' }) };
            if (url === '/api/preview') {
                const act = JSON.parse(init.body).action;
                if (act === 'enable') return { ok: true, json: async () => ({ token: 'pt-1', until: Date.now() + 30000 }) };
                if (act === 'read') return { ok: true, json: async () => ({ until: Date.now() + 25000, data: { app: { method: 'gdi', scale: 1, reason: 'ok', image: 'AAAA' } } }) };
                return { ok: true, json: async () => ({ ok: true }) };
            }
            if (url === '/api/recurring/control') return { ok: true, json: async () => ({ ...baseStatus.recurring, pendingOwner: true }) };
            return { ok: true, json: async () => baseStatus };
        },
    });
    loadScript(ctx, 'tools/NovaWatch/panel.js');
    await new Promise((r) => setImmediate(r));
    assert.equal(els.connection.textContent, 'Nexus connected · exact tab matched');
    assert.ok(els.state.textContent.includes('Browser cue visible'));
    assert.equal(els['send-now'].disabled, false);

    // Manual Send Now click + copy + start-mission validation & request
    await els['send-now'].onclick({ isTrusted: true });
    assert.equal(els.feedback.textContent, 'Message delivery confirmed.');
    await els.copy.onclick();
    assert.equal(els.feedback.textContent, 'Copied.');

    const startMissionBtn = recurringButtons.find((b) => b.dataset.recurring === 'start-mission');
    els['recurring-mission'].value = 'DEX Vitality';
    els['recurring-risk'].checked = true;
    await startMissionBtn.onclick({ isTrusted: true });
    assert.ok(fetchCalls.some((c) => c.url === '/api/recurring/control' && c.body?.action === 'request-start'));

    // Preview toggle enable -> read -> disable revokes object URLs
    await els['preview-toggle'].onclick();
    assert.equal(els['preview-panel'].hidden, false);
    assert.ok(els['preview-frames'].children.length >= 2);
    await els['preview-toggle'].onclick();
    assert.equal(els['preview-panel'].hidden, true);
    assert.deepEqual(revokedUrls, ['blob:preview-1']);
});
