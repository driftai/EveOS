const test = require('node:test');
const assert = require('node:assert/strict');
const EventEmitter = require('node:events');
const path = require('node:path');

const ROOT = path.resolve(__dirname, '..');
const NB = path.join(ROOT, 'tools', 'Nexus-Browser');

const dexHumanControl = require(path.join(NB, 'public', 'dex-human-control.js'));
const provenance = require(path.join(NB, 'dex', 'provider-control-provenance.js'));
const { createStreamNudgeBridge } = require(path.join(NB, 'extension', 'chatgpt-stream-nudge-bridge.js'));
const dexControlBoot = require(path.join(NB, 'extension', 'dex-provider-control-boot.js'));
const dexStateSync = require(path.join(NB, 'public', 'dex-state-sync.js'));
const { createQualificationSupervisorControl } = require(path.join(NB, 'scripts', 'qualification-supervisor.js'));
const { createServerSchedulerRecovery } = require(path.join(NB, 'dex', 'server-scheduler-recovery.js'));
const { attachSupervisorHealth } = require(path.join(NB, 'server-supervisor-health.js'));

test('dex-human-control clears active expiry timer on disable/relock', () => {
    const cleared = [];
    const sent = [];
    let timerSeq = 100;
    let toggleClick = null;
    const toggle = {
        disabled: false,
        textContent: '',
        classList: { toggle() {} },
        setAttribute() {},
        addEventListener(type, fn) { if (type === 'click') toggleClick = fn; },
    };
    const controls = {
        dexNewRoom: { disabled: false },
        dexClearChat: { disabled: false },
        dexStopRelay: { disabled: false },
        dexContinueRelay: { disabled: false },
    };
    const ctrl = dexHumanControl.createController({
        panel: { dataset: {} },
        label: { textContent: '' },
        hint: { textContent: '' },
        toggle,
        controls,
        send: (msg) => { sent.push(msg); return true; },
        uid: (p) => `${p}-1`,
        now: () => 1_000_000,
        setTimer: () => ++timerSeq,
        clearTimer: (id) => cleared.push(id),
    });
    ctrl.render({ connected: true, controller: true, roomId: 'r1', hasRoom: true });
    toggleClick();
    const reqMsg = sent.find((m) => m.type === 'dex_human_input_request');
    assert.ok(reqMsg);
    ctrl.handleMessage({
        type: 'dex_human_input_status',
        status: 'active',
        requestId: reqMsg.requestId,
        lease: {
            roomId: 'r1',
            token: 'tok',
            actorId: 'u1',
            serverEpoch: 'e1',
            generation: 1,
            kind: 'human',
            operations: ['machine:control'],
            expiresAt: new Date(1_060_000).toISOString(),
        },
    });
    assert.equal(ctrl.isEnabled(), true);
    toggleClick();
    assert.deepEqual(cleared, [101]);
    assert.equal(ctrl.isEnabled(), false);
});

test('provider-control-provenance rejects non-local-origin trusted provenance and boot exposes global API', () => {
    const res = provenance.authorize({
        snapshot: { rooms: [] },
        source: { targetClassId: 'online-origin', targetId: 1, providerId: 'chatgpt', url: 'https://chatgpt.com/c/1' },
        command: { action: 'status' },
        requestId: 'req-1',
        trusted: { roomId: 'r1', controlRequestId: 'req-1', agentMessageId: 'am-1', executorMemberId: 'm1' },
    });
    assert.equal(res.ok, false);
    assert.equal(res.code, 'DEX_CONTROL_PROVENANCE_INVALID');

    assert.equal(globalThis.BrowserAiBridgeDexProviderControlBoot, dexControlBoot);
    assert.equal(typeof dexControlBoot.ensureOpenProviderTabs, 'function');
    assert.equal(typeof dexControlBoot.scheduleBootstrap, 'function');
});

test('chatgpt-stream-nudge-bridge suppresses concurrent in-flight nudges for the same tab', async () => {
    let releaseGet;
    const chromeApi = {
        runtime: { id: 'ext-1' },
        storage: {
            local: {
                get: () => new Promise((resolve) => { releaseGet = () => resolve({}); }),
                set: async () => {},
            },
        },
        tabs: {
            get: async () => ({ id: 9, url: 'https://chatgpt.com/c/abc' }),
            sendMessage: async () => ({ ok: true }),
        },
    };
    const bridge = createStreamNudgeBridge({
        chromeApi,
        authorize: async () => ({ ok: false, code: 'DENIED' }),
        freshness: { ensure: async () => {} },
        now: () => 10_000,
    });
    const msg = { type: 'nexus_chatgpt_stream_error', reason: 'CHATGPT_MESSAGE_STREAM_ERROR', turnKey: 'dex-12345678' };
    const sender = { id: 'ext-1', tab: { id: 9, url: 'https://chatgpt.com/c/abc' } };

    const first = bridge.handle(msg, sender);
    const second = await bridge.handle(msg, sender);
    assert.equal(second, false);
    assert.equal(bridge.diagnostics().suppressed, 1);
    releaseGet();
    await first;
});

test('dex-state-sync marks local rooms persisted so stale remotes cannot overwrite newer local state', () => {
    const saved = new Map();
    const sent = [];
    const state = {
        rooms: [{ id: 'r1', name: 'Local', updatedAt: '2026-12-28T20:00:00.000Z', messages: [] }],
        activeRoomId: 'r1',
    };
    const sync = dexStateSync.createSync({
        state,
        storage: { getItem: (k) => saved.get(k) || null, setItem: (k, v) => saved.set(k, v) },
        storageKey: 'dex-rooms',
        normalizeRoom: (room) => room,
        defaultRoom: (idx) => ({ id: `r-${idx}`, name: 'Default', messages: [] }),
        send: (msg) => sent.push(msg),
        now: () => '2026-12-28T20:00:00.000Z',
    });

    sync.persist({ remote: false });
    const olderRemote = {
        savedAt: '2026-12-28T19:00:00.000Z',
        activeRoomId: 'r1',
        rooms: [{ id: 'r1', name: 'StaleRemote', updatedAt: '2026-12-28T19:00:00.000Z', messages: [] }],
    };
    const decision = sync.applyRemote(olderRemote);
    assert.equal(decision.applied, false);
    assert.equal(decision.reason, 'local-newer');
    assert.equal(state.rooms[0].name, 'Local');
});

test('qualification-supervisor records consumed runId so duplicate restarts cannot execute twice', () => {
    const killed = [];
    const child = { pid: 42 };
    const sup = createQualificationSupervisorControl({ isCurrent: () => true, kill: (c) => killed.push(c) });

    assert.equal(sup.handle(child, { type: 'qualification_restart_arm', runId: 'run-7', requestId: 'req-7' }), true);
    assert.equal(sup.handle(child, { type: 'qualification_restart', runId: 'run-7', requestId: 'req-7' }), true);
    assert.equal(killed.length, 1);
    // Re-arming and replaying the same runId must be blocked by consumed set
    assert.equal(sup.handle(child, { type: 'qualification_restart_arm', runId: 'run-7', requestId: 'req-7' }), false);
    assert.equal(sup.handle(child, { type: 'qualification_restart', runId: 'run-7', requestId: 'req-7' }), false);
    assert.equal(killed.length, 1);
});

test('server-scheduler-recovery schedules processSoon(0) upon authoritative recovery completion', () => {
    const scheduled = [];
    let settled = 0;
    const messages = [];
    const snapshot = {
        rooms: [{
            id: 'r1',
            name: 'Dev',
            relay: { active: true, remaining: 2, waitingFor: 'm1' },
            members: [{ id: 'm1', name: 'Nova', relayEnabled: true }],
            messages: [{ id: 'src-1', senderKind: 'user', text: 'go' }],
            recovery: {
                requestId: 'turn-1',
                memberId: 'm1',
                sourceMessageId: 'src-1',
                interruptedAt: '2026-12-28T20:00:00.000Z',
                relayActive: true,
                relayRemaining: 2,
            },
        }],
    };
    const rec = createServerSchedulerRecovery({
        load: () => snapshot,
        save() {},
        uid: (p) => `${p}-1`,
        nowMs: () => Date.parse('2026-12-28T20:01:00.000Z'),
        addMessage: (room, msg) => {
            const full = { id: 'msg-new', ...msg };
            room.messages.push(full);
            messages.push(full);
            return full;
        },
        enqueueNext() {},
        setStopped() {},
        processSoon: (ms) => scheduled.push(ms),
        onTurnSettled: () => { settled += 1; },
    });

    const handled = rec.handleEvent({
        type: 'response_final',
        requestId: 'turn-1',
        text: 'Recovered answer from Nova',
        observedAt: '2026-12-28T20:01:00.000Z',
    });
    assert.equal(handled, true);
    assert.equal(messages.length, 1);
    assert.equal(scheduled.includes(0), true);
    assert.equal(settled, 1);
});

test('server-supervisor-health ignores probes when disconnected and replies with ack when connected', () => {
    const proc = new EventEmitter();
    const sent = [];
    proc.connected = false;
    proc.send = (m) => sent.push(m);
    const server = { listening: true, address: () => ({ port: 9095 }) };
    const detach = attachSupervisorHealth({ server, sessionId: 'sess-1', processRef: proc });

    proc.emit('message', { type: 'supervisor_health_probe', nonce: 'n1' });
    assert.equal(sent.length, 0);

    proc.connected = true;
    proc.emit('message', { type: 'supervisor_health_probe', nonce: 'n2' });
    assert.equal(sent.length, 1);
    assert.equal(sent[0].type, 'supervisor_health_ack');
    assert.equal(sent[0].nonce, 'n2');
    assert.equal(sent[0].sessionId, 'sess-1');
    assert.equal(sent[0].address.port, 9095);
    detach();
});
