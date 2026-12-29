'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const BRIDGE_FILE = path.resolve(__dirname, '../tools/Nexus-Browser/extension/dex-provider-control-bridge.js');

function loadBridge(overrides = {}) {
    const sockets = [];
    const wsSent = [];
    const tabMessages = [];
    const sessionStore = new Map();
    const providers = {
        providerForUrl: (url) => (String(url).includes('chatgpt.com') ? { id: 'chatgpt', name: 'ChatGPT' } : null),
    };

    class FakeWS {
        static OPEN = 1;
        constructor(url) {
            this.url = url;
            this.readyState = 0;
            this.listeners = Object.create(null);
            sockets.push(this);
            queueMicrotask(() => {
                this.readyState = FakeWS.OPEN;
                this.emit('open');
            });
        }
        addEventListener(t, fn) { (this.listeners[t] = this.listeners[t] || []).push(fn); }
        send(raw) { wsSent.push(JSON.parse(raw)); }
        emit(t, ev = {}) { for (const fn of this.listeners[t] || []) fn(ev); }
    }

    const chrome = {
        tabs: {
            sendMessage: async (tabId, payload) => {
                tabMessages.push({ tabId, payload });
                if (overrides.rejectSend) return { ok: false, error: 'Composer locked' };
                return { ok: true, submissionMode: 'enter' };
            },
            get: async (tabId) => ({ id: tabId, url: overrides.currentTabUrl || 'https://chatgpt.com/c/123' }),
        },
        storage: {
            session: {
                get: async (k) => ({ [k]: sessionStore.get(k) }),
                set: async (obj) => { for (const [k, v] of Object.entries(obj)) sessionStore.set(k, v); },
                remove: async (k) => { sessionStore.delete(k); },
            },
        },
    };

    const ctx = {
        console: { log() {}, warn() {}, error() {} },
        Map, Set, Date, Math, JSON, Number, String, Array, Object, Promise, Error,
        queueMicrotask,
        setTimeout: (fn, ms) => {
            if (ms <= 60) { queueMicrotask(fn); return 1; }
            return 2;
        },
        clearTimeout() {},
        setInterval: () => 1,
        clearInterval() {},
        WebSocket: FakeWS,
        fetch: async () => ({ ok: overrides.relayOffline !== true }),
        chrome,
        NexusBrowserRuntimeConfig: { websocketUrl: 'ws://127.0.0.1:9085/ws', healthUrl: 'http://127.0.0.1:9085/health' },
        BrowserAiBridgeDexToolResult: { formatResult: (res, id) => `FMT:${id}:${JSON.stringify(res)}` },
        BrowserAiBridgeProviders: providers,
        BrowserAiBridgeProviderAdapterFreshness: { ensure: async () => true },
        BrowserAiBridgeChatGptAppMirrorDedupe: { actionKey: async () => '', seen: async () => false, remember: async () => {} },
        BrowserAiBridgeTaskCompletionBridge: { createTaskCompletionBridge: () => ({ handle: (m) => ctx._tcEvents.push(m) }) },
        BrowserAiBridgeDexBoundTabWatchdog: { createBoundTabWatchdog: () => ({ handleServerMessage: () => false, request() {}, disconnected() {} }) },
        _tcEvents: [],
        ...overrides,
    };
    ctx.globalThis = ctx;
    ctx.window = ctx;
    vm.createContext(ctx);
    vm.runInContext(fs.readFileSync(BRIDGE_FILE, 'utf8'), ctx, { filename: BRIDGE_FILE });
    return { api: ctx.BrowserAiBridgeDexProviderControlBridge, ctx, sockets, wsSent, tabMessages };
}

test('dex-provider-control-bridge handles commands, admission, deduplication, results, done-watch, and stream nudges', async () => {
    const env = loadBridge();
    const { api, sockets, wsSent, tabMessages } = env;
    const sender = { tab: { id: 7, url: 'https://chatgpt.com/c/123', title: 'Chat' } };

    // Bad message / bad source rejected cleanly
    assert.equal((await api.handleContentMessage({ type: 'other' }, sender)).code, 'DEX_CONTROL_BAD_MESSAGE');
    assert.equal((await api.handleContentMessage({ type: 'dex_provider_command', providerId: 'claude' }, sender)).code, 'DEX_CONTROL_BAD_SOURCE');

    // Valid command connects WS, sends provider_control_request, resolves on provider_control_received
    const cmdPromise = api.handleContentMessage({
        type: 'dex_provider_command', providerId: 'chatgpt', clientActionId: 'act-100001',
        command: { action: 'status' },
    }, sender);
    await new Promise((r) => setTimeout(r, 10));
    const reqMsg = wsSent.find((m) => m.type === 'provider_control_request');
    assert.ok(reqMsg);
    sockets[0].emit('message', { data: JSON.stringify({ type: 'provider_control_received', requestId: reqMsg.requestId }) });
    const receipt = await cmdPromise;
    assert.equal(receipt.ok, true);
    assert.equal(receipt.accepted, true);

    // Duplicate clientActionId is suppressed without hitting WS again
    const dup = await api.handleContentMessage({
        type: 'dex_provider_command', providerId: 'chatgpt', clientActionId: 'act-100001',
        command: { action: 'status' },
    }, sender);
    assert.equal(dup.deduplicated, true);
    assert.equal(api.diagnostics().duplicateCommandsSuppressed, 1);

    // Result delivery injects formatted reply + origin receipt to distinct target, suppresses duplicate results
    const otherTarget = { targetClassId: 'online-origin', targetId: 8, providerId: 'chatgpt', url: 'https://chatgpt.com/c/999' };
    api.handleServerMessage(JSON.stringify({
        type: 'provider_control_result', requestId: reqMsg.requestId,
        result: { ok: true, value: 42 },
        originReceipt: { originTarget: otherTarget, text: 'Receipt delivered' },
    }));
    await new Promise((r) => setTimeout(r, 15));
    assert.equal(api.diagnostics().deliveriesAccepted, 1);
    assert.equal(tabMessages.length, 2);
    assert.match(tabMessages[0].payload.text, /^FMT:/);
    assert.equal(tabMessages[1].tabId, 8);

    api.handleServerMessage(JSON.stringify({ type: 'provider_control_result', requestId: reqMsg.requestId, result: { ok: true } }));
    assert.equal(api.diagnostics().duplicateResultsSuppressed, 1);

    // DONE watch + heads-up event delivery and ack
    const src = api.sourceFromSender(sender, { id: 'chatgpt', name: 'ChatGPT' });
    api.handleServerMessage(JSON.stringify({ type: 'dex_done_watch_event', eventId: 'ev-1', kind: 'heads-up', source: src, text: 'Heads up' }));
    await new Promise((r) => setTimeout(r, 15));
    assert.equal(api.diagnostics().headsUpsConfirmed, 1);
    assert.ok(wsSent.some((m) => m.type === 'dex_done_watch_ack' && m.eventId === 'ev-1' && m.ok === true));

    // Stream nudge authorization + final ack round-trips
    const authP = api.authorizeStreamNudge(src, 'turn-1');
    await new Promise((r) => setTimeout(r, 5));
    const authReq = wsSent.find((m) => m.type === 'dex_stream_nudge_authorize');
    api.handleServerMessage(JSON.stringify({ type: 'dex_stream_nudge_authorization', requestId: authReq.requestId, result: { ok: true, allow: true } }));
    assert.equal((await authP).allow, true);

    const finalP = api.submitStreamNudgeFinal(src, { originalRequestId: 'r0', turnKey: 'turn-1', text: 'done' });
    await new Promise((r) => setTimeout(r, 5));
    const finalReq = wsSent.find((m) => m.type === 'dex_stream_nudge_final');
    api.handleServerMessage(JSON.stringify({ type: 'dex_stream_nudge_final_ack', requestId: finalReq.requestId, result: { ok: true } }));
    assert.equal((await finalP).ok, true);

    // Malformed command one-shot nudge delivers once and enforces cooldown on second attempt
    const nudged1 = await api.handleMalformedMessage({
        type: 'dex_provider_command_malformed', providerId: 'chatgpt', code: 'INVALID_JSON', clientActionId: 'malformed-0001',
    }, sender);
    assert.equal(nudged1, true);
    assert.equal(api.diagnostics().repairNudgesAccepted, 1);
    const nudged2 = await api.handleMalformedMessage({
        type: 'dex_provider_command_malformed', providerId: 'chatgpt', code: 'INVALID_JSON', clientActionId: 'malformed-0002',
    }, sender);
    assert.equal(nudged2, false);

    // Socket close clears pending stream promises cleanly; prunePending cleans expired maps
    const lostAuth = api.authorizeStreamNudge(src, 'turn-2');
    await new Promise((r) => setTimeout(r, 5));
    sockets[0].emit('close');
    assert.equal((await lostAuth).code, 'STREAM_NUDGE_AUTH_SOCKET_LOST');
    api.prunePending(-1);
    assert.equal(api.diagnostics().pending, 0);
});

test('dex-provider-control-bridge handles offline relay and navigation mismatch on malformed nudge', async () => {
    const offline = loadBridge({ relayOffline: true });
    const sender = { tab: { id: 9, url: 'https://chatgpt.com/c/123', title: 'Chat' } };
    assert.equal(await offline.api.localRelayReady(), false);
    const res = await offline.api.handleContentMessage({
        type: 'dex_provider_command', providerId: 'chatgpt', clientActionId: 'off-1', command: {},
    }, sender);
    assert.equal(res.code, 'DEX_CONTROL_OFFLINE');
    assert.equal(res.retryable, true);

    const moved = loadBridge({ currentTabUrl: 'https://chatgpt.com/c/other-thread' });
    const ok = await moved.api.handleMalformedMessage({
        type: 'dex_provider_command_malformed', providerId: 'chatgpt', code: 'MISSING_CLOSER', clientActionId: 'moved-00001',
    }, sender);
    assert.equal(ok, false);
    assert.equal(moved.api.diagnostics().repairNudgesRejected, 1);
});
