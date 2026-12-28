'use strict';
// Behavioural contracts for Nexus-Browser lines the DEX usefulness sample
// showed no existing check would notice if they were removed.
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');

const NB = path.resolve(__dirname, '..', 'tools', 'Nexus-Browser');
const load = (rel) => require(path.join(NB, rel));
const plain = (value) => JSON.parse(JSON.stringify(value));

test('runtime-config portFor prefers a valid env port and falls back to the registry', () => {
    const config = load('runtime-config.js');
    assert.equal(config.portFor('NEXUS_BROWSER_PORT', { NEXUS_BROWSER_PORT: '4321' }), 4321);
    const registry = config.portFor('NEXUS_BROWSER_PORT', { NEXUS_BROWSER_PORT: 'nope' });
    assert.equal(Number.isInteger(registry) && registry > 0, true);
    assert.equal(config.portFor('NEXUS_BROWSER_PORT', {}), registry);
});

test('provider-control provenance fails closed when the trusted room has no matching intent', () => {
    const provenance = load('dex/provider-control-provenance.js');
    const result = provenance.authorize({
        snapshot: { rooms: [{ id: 'room-1', members: [] }] },
        source: { targetClassId: 'local-origin' },
        command: { action: 'send', text: 'hi' },
        requestId: 'req-1',
        trusted: { roomId: 'room-1', controlRequestId: 'req-1' },
    });
    assert.equal(result.ok, false);
    assert.equal(result.code, 'DEX_CONTROL_ORIGIN_UNCORRELATED');
    assert.equal(result.origin, null);
});

test('final-control evidence marks a reply malformed when transport evidence disagrees', () => {
    const evidence = load('dex/server-final-control-evidence.js');
    const text = 'Done.\n[[DEX:CMD {"action":"send","text":"x"}]]';
    const honest = evidence.parse(text, evidence.transport(text));
    assert.equal(honest.transportMatch, true);
    assert.notEqual(honest.parsed.malformedCommand, true);
    const tampered = { ...evidence.transport(text), payloadChars: 1 };
    const result = evidence.parse(text, tampered);
    assert.equal(result.transportMatch, false);
    assert.deepEqual(plain(result.parsed), {
        text, done: false, needsUser: false, note: false, malformedCommand: true,
    });
});

test('member turn starter queues the pending turn for the chosen member and saves it', () => {
    const { createMemberTurnStarter } = load('dex/server-scheduler-member-turn.js');
    const snapshot = { rooms: [{
        id: 'room-1',
        members: [{ id: 'm1', binding: { providerId: 'chatgpt' } }],
        messages: [{ id: 'msg-1', text: 'go' }],
    }] };
    const saved = [];
    const start = createMemberTurnStarter({
        load: () => snapshot, save: (s) => saved.push(plain(s)), currentRoomId: () => null,
        maintenanceBusy: () => false, processSoon() {}, now: () => 1234,
    });
    const result = start({ roomId: 'room-1', sourceMessageId: 'msg-1', memberId: 'm1' });
    assert.equal(result.ok, true);
    assert.equal(saved.length, 1);
    const room = saved[0].rooms[0];
    assert.equal(room.pendingTurn.memberId, 'm1');
    assert.equal(room.pendingTurn.sourceMessageId, 'msg-1');
    assert.equal(room.pendingTurn.queuedAt, 1234);
    assert.equal(room.relay.waitingFor, 'm1');
});

test('stream nudge bridge aborts when the chat navigates during adapter hydration', async () => {
    const { createStreamNudgeBridge } = load('extension/chatgpt-stream-nudge-bridge.js');
    const url = 'https://chatgpt.com/c/abc';
    let gets = 0;
    const sent = [];
    const writes = [];
    const chromeApi = {
        runtime: { id: 'ext' },
        storage: { local: { get: async () => ({}), set: async (v) => { writes.push(v); } } },
        tabs: {
            get: async () => ({ url: ++gets === 1 ? url : 'https://chatgpt.com/c/other' }),
            sendMessage: async (id, msg) => { sent.push(msg); return { ok: true }; },
        },
    };
    const bridge = createStreamNudgeBridge({
        chromeApi,
        freshness: { ensure: async () => true },
        authorize: async () => ({ ok: true, authorized: true, roomIds: ['room-1'] }),
        now: () => 1000,
        wait: async () => {},
    });
    const handled = await bridge.handle(
        { type: 'nexus_chatgpt_stream_error', reason: 'CHATGPT_MESSAGE_STREAM_ERROR', turnKey: 'dex-abcdef123' },
        { id: 'ext', tab: { id: 7, url } },
    );
    assert.equal(handled, false);
    assert.equal(bridge.diagnostics().lastError, 'ChatGPT tab navigated before nudge.');
    assert.deepEqual(sent, []);
    assert.deepEqual(writes, []);
});
