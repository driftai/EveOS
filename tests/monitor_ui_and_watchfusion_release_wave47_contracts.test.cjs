'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

test('server/server_monitor_files/js/monitor_ui.js: log cap, service cards, busy state, and frame load/refresh', async () => {
    const els = new Map();
    const mkEl = (id = '') => {
        const classes = new Set();
        const children = [];
        const el = {
            id,
            textContent: '',
            innerHTML: '',
            className: '',
            disabled: false,
            dataset: {},
            scrollHeight: 200,
            scrollTop: 180,
            clientHeight: 100,
            src: '',
            onload: null,
            onerror: null,
            children,
            get firstElementChild() { return children[0] || null; },
            classList: { toggle: (c, f) => { if (f) classes.add(c); else classes.delete(c); }, has: (c) => classes.has(c) },
            appendChild: (child) => { child._parent = el; children.push(child); return child; },
            remove: () => {
                if (!el._parent) return;
                const idx = el._parent.children.indexOf(el);
                if (idx >= 0) el._parent.children.splice(idx, 1);
            },
            querySelector: (sel) => (sel === 'strong' ? el._strong || null : null)
        };
        if (id) els.set(id, el);
        return el;
    };

    const logEl = mkEl('messageLog');
    for (const cid of ['serviceControl', 'serviceGemini', 'serviceWeb']) {
        const card = mkEl(cid);
        card._strong = mkEl();
    }
    const statusEl = mkEl('serverStatus');
    const toggleEl = mkEl('toggleGeminiBtn');
    const webAddrEl = mkEl('serviceWebAddress');
    const detailEl = mkEl('status');
    let frameEl = mkEl('serverFrame');

    const doc = {
        getElementById: (id) => els.get(id) || null,
        createElement: () => mkEl()
    };
    const win = {
        MonitorState: { EVEOS_URL: 'http://127.0.0.1:8765', INTERFACE_URL: 'http://127.0.0.1:8765/gemini' }
    };
    const abs = path.join(ROOT, 'server/server_monitor_files/js/monitor_ui.js');
    vm.runInNewContext(fs.readFileSync(abs, 'utf8'), { window: win, document: doc, Date, Promise, Error }, { filename: abs });

    // displayMessage enforces MAX_MESSAGES=100 cap & error styling.
    for (let i = 0; i < 105; i += 1) win.MonitorUI.displayMessage('msg ' + i, i === 104);
    assert.equal(logEl.children.length, 100);
    assert.equal(logEl.children.at(-1).className, 'error-message');
    assert.equal(logEl.scrollTop, 200);

    // renderSnapshot online and offline branches.
    win.MonitorUI.renderSnapshot({ control: true, gemini: true, web: true, webLabel: 'Running' });
    assert.equal(statusEl.className, 'status-running');
    assert.match(toggleEl.innerHTML, /Stop Gemini/);
    assert.equal(webAddrEl.textContent, 'http://127.0.0.1:8765');
    assert.match(detailEl.textContent, /Gemini Live: online/);

    win.MonitorUI.renderSnapshot({ control: false, gemini: false, web: false, webLabel: 'Down' });
    assert.equal(statusEl.className, 'status-stopped');
    assert.match(toggleEl.innerHTML, /Start Gemini/);

    const btn = mkEl();
    win.MonitorUI.setBusy(btn, true);
    assert.equal(btn.disabled, true);
    assert.equal(btn.classList.has('loading'), true);
    win.MonitorUI.setBusy(btn, false);
    assert.equal(btn.disabled, false);

    // initUI, loadFrame & refreshFrame (onload success, onerror failure, missing frame).
    win.MonitorUI.initUI();
    assert.equal(frameEl.src, 'http://127.0.0.1:8765/gemini');
    const pOk = win.refreshFrame();
    assert.match(frameEl.src, /\?t=/);
    frameEl.onload();
    await pOk;
    assert.match(logEl.children.at(-1).textContent, /refreshed/);

    win.MonitorState.INTERFACE_URL = 'http://127.0.0.1:8765/gemini?mode=1';
    const pErr = win.refreshFrame();
    assert.match(frameEl.src, /&t=/);
    frameEl.onerror();
    await pErr;
    assert.equal(logEl.children.at(-1).className, 'error-message');

    els.delete('serverFrame');
    await assert.rejects(() => win.MonitorUI.loadFrame(), /Frame element not found/);
});

test('WatchFusion viewer-release-evidence.js: release proof, fine/plateau/late/rate-recheck gates, recovery owner, and probes', () => {
    const abs = path.join(ROOT, 'tools/WatchFusion/public/client/viewer-release-evidence.js');
    const sandbox = {
        globalThis: null,
        watchFusionPlayout: { status: () => ({ source: 'live', reference: 'linked-tab', authorityBuffering: false, sourcePhaseMs: 5, uncertaintyMs: 12 }) },
        Math, Number, Array, Object, Set, Map, String, Boolean
    };
    sandbox.globalThis = sandbox;
    vm.runInNewContext(fs.readFileSync(abs, 'utf8'), sandbox, { filename: abs });
    const ev = sandbox.WatchFusionReleaseEvidence;

    // 1) Release evidence progression -> qualified + canRetry + snapshot + interruption.
    const rel = ev.createReleaseEvidence();
    rel.start(1000);
    let cur = 10.0;
    const baseIo = {
        state: () => 1, current: () => cur, baseRate: 1, hostLinked: false, follower: true,
        referenceTrusted: () => true, sourceBuffering: () => false, mirrorContradicted: () => false,
        sourceReferenceQualified: () => true, referenceUncertaintyMs: () => 15,
        linkedSourceActive: () => true, valid: () => true, availableRates: () => [1],
        target: (t) => 10.0 + (t - 1000) / 1000, buffered: () => true, now: () => 20000
    };
    for (let i = 0; i <= 10; i += 1) {
        cur = 10.0 + i * 0.25;
        rel.observe(1000 + i * 250, baseIo);
    }
    const corr = { releaseVerified: true, releasedAt: 1000, automaticRelease: true, releaseLeadSec: 0.4, releaseTarget: 10.0 };
    assert.equal(rel.qualified(corr, 3600), true);
    assert.equal(rel.canRetry(corr), true);
    assert.equal(rel.snapshot(corr, 3600).qualified, true);
    rel.observe(3700, { ...baseIo, state: () => 3 }); // buffering interrupts
    assert.equal(rel.qualified(corr, 3800), false);
    rel.reset();
    assert.equal(rel.snapshot(corr, 3800), null);

    // 2) SourceRecoveryGate dwells 1500ms then fires once per recovery sequence.
    const recGate = ev.createSourceRecoveryGate();
    const recIo = {
        ...baseIo,
        recentSourceRecovery: () => ({ sequence: 3, ageMs: 2000, source: 'live', reference: 'linked-tab', authorityBuffering: false, uncertaintyMs: 20 })
    };
    assert.equal(recGate.consider({ error: -0.30, io: recIo, scope: 'r:v:1:2', nowMs: 1000 }), false);
    assert.equal(recGate.consider({ error: -0.30, io: recIo, scope: 'r:v:1:2', nowMs: 2600 }), true);
    assert.equal(recGate.consider({ error: -0.30, io: recIo, scope: 'r:v:1:2', nowMs: 5000 }), false);
    assert.equal(recGate.count(), 1);

    // 3) FixedRateFineGate: qualified hold AND mirror-isolated model learning refine().
    const fine = ev.createFixedRateFineGate();
    for (let i = 0; i < 16; i += 1) {
        const res = fine.consider({ scope: 'r:v1:1:1', nowMs: 10000 + i * 900, error: -0.22, io: baseIo, releaseLatencyMs: 60, quietStallMs: 30000 });
        if (i === 14) assert.equal(res?.action, 'hold');
    }
    const model = { releaseLatencySec: 0.30 };
    let saved = 0;
    const noted = [];
    const isoIo = { ...baseIo, mirrorContradicted: () => true };
    let action = null;
    for (let i = 0; i < 16; i += 1) {
        action = fine.refine(
            { scope: 'r:v2:1:1', nowMs: 50000 + i * 900, error: 0.16, io: isoIo },
            model, 0, () => { saved += 1; }, (c) => noted.push(c)
        );
        if (action) break;
    }
    assert.equal(action, 'learn');
    assert.equal(saved, 1);
    assert.equal(noted[0].reason, 'next-release-mirror-isolated-model-only');

    // 4) FixedRatePlateauRecoveryGate: unbuffered rejected, buffered 12s dwell -> rejoin.
    const plat = ev.createFixedRatePlateauRecoveryGate();
    assert.equal(plat.consider({ scope: 'bad', nowMs: 1, error: 0.3, io: baseIo }), null);
    assert.equal(plat.consider({ scope: 'r:v1:1:1', nowMs: 1000, error: 0.32, io: { ...baseIo, buffered: () => false }, quietStallMs: 30000, quietRejoinMs: 40000, leadSec: 0.8 }), null);
    let rejoined = null;
    for (let i = 0; i < 16; i += 1) {
        rejoined = plat.consider({ scope: 'r:v1:1:1', nowMs: 1000 + i * 900, error: 0.32, io: baseIo, quietStallMs: 30000, quietRejoinMs: 40000, leadSec: 0.8 });
        if (rejoined) break;
    }
    assert.equal(rejoined?.action, 'rejoin');
    assert.equal(plat.snapshot().attempts, 1);

    // 5) TvRecoveryOwner: post-release duplicate blocked -> 4-read buffered retry allowed + motion decoder witness.
    const owner = ev.tvRecoveryOwner;
    owner.release('r:v9:1:1', 10000);
    let unblocked = false;
    for (let i = 0; i < 5; i += 1) {
        const at = 13000 + i * 600;
        const pos = 20 + i * 0.6;
        const blk = owner.block('r:v9:1:1', at, 3.0, 'drift', { ...baseIo, current: () => pos, target: () => pos + 3.0 });
        if (!blk) { unblocked = true; break; }
    }
    assert.equal(unblocked, true);
    assert.equal(owner.motion({ value: 'r:v9:1:1', at: 20000, playing: true, buffering: false, ready: false, hidden: false, state: 'advancing', rate: 100, stalledMs: 0, sourceLive: true }), 'advancing');
    let decRes = '';
    for (let i = 0; i < 5; i += 1) {
        decRes = owner.motion({ value: 'r:v9:1:1', at: 21000 + i * 500, playing: true, buffering: false, ready: false, hidden: false, state: 'held', rate: 0, stalledMs: 7000, sourceLive: true });
    }
    assert.equal(decRes, 'decoder');
    assert.ok(owner.heldMs(24000) >= 2000);

    // 6) LateReleaseRetryGate + TvRateRecheckGate + viewerRateBrake + classifyRateProbe + timedCompletion.
    const late = ev.createLateReleaseRetryGate();
    let lat = null;
    for (let i = 0; i < 5; i += 1) {
        lat = late.consider({ scope: 'r:v1:1:1', nowMs: 5500 + i * 700, error: 1.0, io: baseIo, correction: corr });
    }
    assert.ok(lat >= 0.35);
    late.spend('r:v1:1:1');
    assert.equal(late.consider({ scope: 'r:v1:1:1', nowMs: 9000, error: 1.0, io: baseIo, correction: corr }), null);

    const recheck = ev.createTvRateRecheckGate();
    let trial = null;
    const rateIo = { ...baseIo, availableRates: () => [0.75, 1, 1.15, 1.25], now: () => 25000 };
    for (let i = 0; i < 10; i += 1) {
        const at = 20000 + i * 300;
        const pos = 30 + i * 0.3;
        trial = recheck.consider({
            scope: 'r:v7:1:1', nowMs: at, error: 0.50, rateHonored: false, quietStallMs: 30000, quietRejoinMs: 30000,
            io: { ...rateIo, current: () => pos, target: () => pos + 0.50 }
        });
        if (trial) break;
    }
    assert.equal(trial?.rate, 1.15);
    const job = { recheck: true, before: 0.50, rate: 1.15, dueAt: 24950, valid: () => true, probe: { nowMs: 21500, current: 31.5 } };
    recheck.settle('r:v7:1:1', 'honored', job, { ...rateIo, now: () => 23500, current: () => 33.8, target: () => 34.0 });
    for (let i = 0; i < 20; i += 1) {
        const at = 24000 + i * 900;
        const p = 35 + i * 0.9;
        recheck.observeLock('r:v7:1:1', at, 0.01, { ...rateIo, current: () => p, target: () => p + 0.01 });
    }
    assert.equal(recheck.snapshot().reason, 'healthy-lock-rearmed');

    assert.equal(ev.viewerRateBrake(job, { ...rateIo, current: () => 33.99, target: () => 34.0 }, 24000), true);
    assert.equal(ev.classifyRateProbe(job, { ...rateIo, current: () => 33.8 }, 23500), 'honored');
    assert.equal(ev.classifyRateProbe(job, { ...rateIo, current: () => 33.5 }, 23500), 'rejected');
    assert.equal(ev.timedCompletion(job, job, { now: () => 25000, valid: () => true }), 'on-time');
    assert.equal(ev.timedCompletion(job, job, { now: () => 25300, valid: () => true }), 'late');
    assert.equal(ev.timedCompletion(job, {}, { now: () => 25000, valid: () => true }), 'stale');
});
