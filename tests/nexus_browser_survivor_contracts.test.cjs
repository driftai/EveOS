const test = require('node:test');
const assert = require('node:assert/strict');
const { Readable } = require('node:stream');
const path = require('node:path');

const ROOT = path.resolve(__dirname, '..');
const NB = path.join(ROOT, 'tools', 'Nexus-Browser');

const { routeDoneWatch } = require(path.join(NB, 'dex', 'provider-control-done-watch.js'));
const { createTaskCompletionBridge } = require(path.join(NB, 'extension', 'task-completion-bridge.js'));
const { createTloBackendTransport, AUTH_HEADER } = require(path.join(NB, 'local-targets', 'tlo-backend-transport.js'));
const { createSupervisedJobProviderControl } = require(path.join(NB, 'machine-spaces', 'supervised-job-provider-control.js'));
const { createWorkspaceProvisionProviderControl } = require(path.join(NB, 'machine-spaces', 'workspace-provision-provider-control.js'));
const serviceBridge = require(path.join(NB, 'service-workspace-bridge.js'));

test('provider-control-done-watch fails closed when storage unavailable and arms/disarms room watches', () => {
    const failures = [];
    const results = [];
    const baseDeps = {
        broadcastState() {},
        commitOriginReceipt: () => ({ id: 'rcpt-1' }),
        sendResult: (_t, res) => results.push(res),
        fail: (_ws, _req, _src, code, msg) => failures.push({ code, msg }),
    };
    const source = { targetClassId: 'online-origin', targetId: 7, providerId: 'chatgpt', url: 'https://chatgpt.com/c/abc' };

    assert.equal(routeDoneWatch({ action: 'watch_done', source, command: {}, requestId: 'r1', ws: {}, origin: {} }, {
        ...baseDeps,
        getState: () => null,
        saveState: () => {},
    }), true);
    assert.equal(failures.at(-1).code, 'DEX_DONE_WATCH_UNAVAILABLE');

    assert.equal(routeDoneWatch({ action: 'watch_done', source, command: {}, requestId: 'r2', ws: {}, origin: {} }, {
        ...baseDeps,
        getState: () => ({ rooms: [] }),
        saveState: null,
    }), true);
    assert.equal(failures.at(-1).code, 'DEX_DONE_WATCH_UNAVAILABLE');

    const snapshot = {
        rooms: [{
            id: 'room-1',
            name: 'Alpha',
            doneWatches: [],
            members: [
                { id: 'm1', name: 'Eve', binding: { ...source } },
                { id: 'm2', name: 'Nova', binding: { targetClassId: 'online-origin', targetId: 8, providerId: 'codex', url: 'https://chatgpt.com/c/def' } },
            ],
        }],
    };
    assert.equal(routeDoneWatch({
        action: 'watch_done',
        source,
        command: { room: 'Alpha', member: 'Nova' },
        requestId: 'r3',
        ws: {},
        origin: {},
    }, { ...baseDeps, getState: () => snapshot, saveState: (s) => s }), true);
    assert.equal(results.at(-1).ok, true);
    assert.equal(snapshot.rooms[0].doneWatches.length, 1);

    assert.equal(routeDoneWatch({
        action: 'unwatch_done',
        source,
        command: { room: 'room-1' },
        requestId: 'r4',
        ws: {},
        origin: {},
    }, { ...baseDeps, getState: () => snapshot, saveState: (s) => s }), true);
    assert.equal(results.at(-1).data.removed, 1);
});

test('task-completion-bridge validates event IDs, deduplicates deliveries, and emits ok/error ACKs', async () => {
    const sent = [];
    const seen = new Set();
    const telemetry = { taskCompletionsReceived: 0, taskCompletionsConfirmed: 0, taskCompletionsFailed: 0, lastDeliveryError: '' };
    let ackResult = { ok: true };
    const prevChrome = globalThis.chrome;
    const prevFresh = globalThis.BrowserAiBridgeProviderAdapterFreshness;
    globalThis.chrome = {
        tabs: {
            get: async (id) => ({ id, url: 'https://chatgpt.com/c/1' }),
            sendMessage: async () => ackResult,
        },
    };
    globalThis.BrowserAiBridgeProviderAdapterFreshness = { ensure: async () => {} };
    try {
        const bridge = createTaskCompletionBridge({
            providerForUrl: () => ({ id: 'chatgpt' }),
            remember: (_map, key) => { if (seen.has(key)) return false; seen.add(key); return true; },
            deliveredResults: new Map(),
            telemetry,
            getSocket: () => ({ send: (raw) => sent.push(JSON.parse(raw)) }),
        });

        assert.equal(bridge.handle({ eventId: 'not-valid' }), false);
        const id1 = 'task-completion-11111111-2222-3333-4444-555555555555';
        const src = { targetId: 9, providerId: 'chatgpt', url: 'https://chatgpt.com/c/1' };
        assert.equal(bridge.handle({ kind: 'task-completion', eventId: id1, source: src, text: 'Done!' }), true);
        assert.equal(bridge.handle({ kind: 'task-completion', eventId: id1, source: src, text: 'Dup!' }), true);
        await new Promise((r) => setImmediate(r));
        assert.equal(telemetry.taskCompletionsReceived, 1);
        assert.equal(telemetry.taskCompletionsConfirmed, 1);
        assert.equal(sent.at(-1).ok, true);

        ackResult = { ok: false, error: 'Composer locked' };
        const id2 = 'task-completion-aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee';
        assert.equal(bridge.handle({ kind: 'task-completion', eventId: id2, source: src, text: 'Fail!' }), true);
        await new Promise((r) => setImmediate(r));
        assert.equal(telemetry.taskCompletionsFailed, 1);
        assert.equal(sent.at(-1).ok, false);
        assert.match(sent.at(-1).error, /Composer locked/);
    } finally {
        globalThis.chrome = prevChrome;
        globalThis.BrowserAiBridgeProviderAdapterFreshness = prevFresh;
    }
});

test('tlo-backend-transport validates scope/fields, signs HMAC envelopes, and parses SSE + capability context', async () => {
    let lastReq = null;
    const owner = { kind: 'backend', id: 'owner_1234', generation: 1 };
    const binding = { owner, scopeId: 'scope_valid', requestId: 'req_123456', roomId: 'room_1234', sourceMessageId: 'msg_12345', dispatchId: 'disp_1234' };
    const transport = createTloBackendTransport({
        baseUrl: 'http://127.0.0.1:8765',
        secret: 's'.repeat(40),
        serverSessionId: 'srv_123456',
        owner,
        nonce: () => 'nonce_1234',
        now: () => 1700000000000,
        fetchImpl: async (url, init) => {
            lastReq = { url, init };
            return new Response('data: {"choices":[{"delta":{"content":"Hi"}}]}\n\ndata: [DONE]\n\n', {
                status: 200,
                headers: { 'X-EveOS-Capability-Context': JSON.stringify({ cap: 'ok' }) },
            });
        },
    });

    await assert.rejects(
        () => transport.streamChat({
            scopeId: 'bad scope!!',
            requestId: 'req_123456',
            dispatchBinding: { ...binding, scopeId: 'bad scope!!' },
            message: 'hi',
        }),
        (err) => err.code === 'TLO_BACKEND_TRANSPORT_BINDING_INVALID'
    );

    const out = await transport.streamChat({
        scopeId: 'scope_valid',
        requestId: 'req_123456',
        dispatchBinding: binding,
        message: 'hello',
        history: [{ role: 'user', content: 'prev' }],
    });
    assert.equal(out.text, 'Hi');
    assert.deepEqual(out.capabilityContext, { cap: 'ok' });
    assert.ok(lastReq.init.headers[AUTH_HEADER]);
});

test('supervised-job-provider-control and workspace-provision-provider-control enforce room/space/receipt bounds', () => {
    const jobs = { create: (j) => ({ id: 'job-1', ...j }), list: () => [], get: () => null };
    const broker = { target: () => null };
    const ctrl = createSupervisedJobProviderControl({
        jobs,
        commandStore: {},
        broker,
        getState: () => ({ rooms: [{ id: 'r1', members: [] }] }),
        findSpace: () => null,
        repoRoot: ROOT,
    });
    const failed = [];
    const helpers = {
        sendResult: (_t, res) => failed.push(res),
        commitOriginReceipt: () => null,
    };

    ctrl.route({
        command: { action: 'job_list' },
        requestId: 'req-1',
        origin: {},
    }, helpers);
    assert.equal(failed.at(-1).code, 'MACHINE_ROOM_REQUIRED');

    ctrl.route({
        command: { action: 'job_list' },
        requestId: 'req-2',
        boundRoomId: 'r1',
        origin: { roomId: 'r1' },
    }, helpers);
    assert.equal(failed.at(-1).code, 'MACHINE_SPACE_REQUIRED');

    const existingReceipts = Array.from({ length: 35 }, (_, i) => ({
        schema: 'eveos.machine-spaces.workspace-provision.v1',
        requestId: `old-${i}`,
    }));
    const stopped = [];
    const src = { targetClassId: 'online-origin', targetId: 1, providerId: 'chatgpt', url: 'https://chatgpt.com/c/1' };
    const snapshot = {
        rooms: [{
            id: 'r1',
            name: 'DevRoom',
            members: [{ id: 'm1', engineeringRole: 'middle-agent', binding: { ...src } }],
            machineSpaces: {
                version: 1,
                spaces: [{ id: 'sp-1', name: 'Existing', archived: false, resourceIds: ['other-target'] }],
                provisionReceipts: existingReceipts,
            },
        }],
    };
    const prov = createWorkspaceProvisionProviderControl({
        broker: {
            target: () => null,
            createSession: () => ({ id: 'tmp-ps', processEpoch: 1, cwd: ROOT }),
            stopSession: (id) => stopped.push(id),
        },
        getState: () => snapshot,
        saveState: (s) => s,
        broadcastState() {},
        repoRoot: ROOT,
    });

    const conflictRes = prov.route({
        command: { action: 'workspace_ensure' },
        requestId: 'req-conflict',
        source: src,
        origin: { roomId: 'r1', executorMemberId: 'm1', agentMessageId: 'am-1' },
    }, {});
    assert.equal(conflictRes.ok, false);
    assert.equal(conflictRes.code, 'MACHINE_WORKSPACE_TARGET_CONFLICT');
    assert.deepEqual(stopped, ['tmp-ps']);

    snapshot.rooms[0].machineSpaces.spaces[0].resourceIds = [];
    const okRes = prov.route({
        command: { action: 'workspace_ensure' },
        requestId: 'req-ok',
        source: src,
        origin: { roomId: 'r1', executorMemberId: 'm1', agentMessageId: 'am-2' },
    }, {});
    assert.equal(okRes.ok, true);
    assert.equal(snapshot.rooms[0].machineSpaces.provisionReceipts.length, 32);
});

test('service-workspace-bridge fails pending requests when a newer host replaces an existing target owner', async () => {
    serviceBridge._resetForTests();
    const sock1 = { readyState: 1, send: () => {} };
    const sock2 = { readyState: 1, send: () => {} };
    serviceBridge.registerHost(sock1, { workspaceId: 'ws-a', targets: ['local:tlo-chat:default'] });
    const pendingPrompt = serviceBridge.sendPrompt({
        requestId: 'req-replace-1',
        text: 'hello',
        target: { id: 'local:tlo-chat:default', providerName: 'TLO' },
        timeoutMs: 5000,
        emit: () => {},
    });
    serviceBridge.registerHost(sock2, { workspaceId: 'ws-b', targets: ['local:tlo-chat:default'] });
    await assert.rejects(() => pendingPrompt, (err) => err.code === 'SEARCH_MONITOR_WORKSPACE_REPLACED');
    serviceBridge._resetForTests();
});
