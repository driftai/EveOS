'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const watcherSource = fs.readFileSync(path.join(__dirname, '..', 'extension/content/dex-provider-control.js'), 'utf8');
const bridgeSource = fs.readFileSync(path.join(__dirname, '..', 'extension/dex-provider-control-bridge.js'), 'utf8');
const MARKER = '[[DEX:CMD {"action":"status","room":"room-eve-astro"}]]';

test('one DIL assistant turn dispatches once despite late content-block reflow', async () => {
  let now = 10000;
  const timers = [], sent = [];
  let onMutation;
  const originalTurn = {
    getAttribute(name) { return name === 'data-chatgpt-selection-message-id' ? 'turn-one' : null; }
  };
  let nodes = [
    { innerText: 'Ready.', closest: () => originalTurn },
    { innerText: MARKER, closest: () => originalTurn }
  ];
  const context = {
    window: {},
    document: { body: {} },
    Date: { now: () => now },
    setTimeout(fn, delay) { timers.push({ fn, delay }); return timers.length; },
    MutationObserver: class {
      constructor(callback) { onMutation = callback; }
      observe() {}
    },
    chrome: { runtime: {
      onMessage: { addListener() {} },
      sendMessage(msg) { sent.push(msg); return Promise.resolve({ ok: true, accepted: true, dispatched: true }); }
    } },
    BrowserAiBridgeChatGptAnswer: {
      assistantNodes: () => nodes,
      latestAssistantText: () => MARKER
    },
    BrowserAiBridgeChatGptInput: { generationLooksActive: () => false }
  };
  vm.runInNewContext(watcherSource, context, { filename: require.resolve('../extension/content/dex-provider-control.js') });
  const flush = () => {
    const next = timers.shift();
    assert.ok(next, 'watcher timer is scheduled');
    now += Math.max(next.delay, 451);
    next.fn();
  };
  flush();
  flush();
  assert.equal(sent.length, 1);
  assert.equal(sent[0].clientActionId, 'chatgpt:message:turn-one');
  // Let the mocked localhost-admission promise move the turn from in-flight
  // into durable dispatched state before simulating late DIL reflow.
  await new Promise((resolve) => setImmediate(resolve));

  nodes.push({ innerText: 'Copy', closest: () => originalTurn });
  onMutation();
  flush();
  assert.equal(sent.length, 1, 'DIL content-block growth cannot replay the same command');
  assert.equal(context.BrowserAiBridgeDexProviderControlContent.diagnostics().duplicateTurnsSuppressed, 1);

  const secondTurn = {
    getAttribute(name) { return name === 'data-chatgpt-selection-message-id' ? 'turn-two' : null; }
  };
  nodes = [{ innerText: MARKER, closest: () => secondTurn }];
  onMutation();
  flush();
  flush();
  assert.equal(sent.length, 2, 'a genuinely new assistant turn can issue the same read-only command');
  assert.equal(sent[1].clientActionId, 'chatgpt:message:turn-two');
});

test('background sends each content action once and injects each result ID once', async () => {
  const outbound = [], injected = [];
  class Socket {
    static OPEN = 1;
    constructor() {
      this.readyState = 1;
      this.listeners = new Map();
      queueMicrotask(() => this.listeners.get('open')?.());
    }
    addEventListener(event, fn) { this.listeners.set(event, fn); }
    send(text) { outbound.push(JSON.parse(text)); }
  }
  const context = {
    NexusBrowserRuntimeConfig: { websocketUrl: 'ws://localhost/ws', healthUrl: 'http://localhost/health' },
    BrowserAiBridgeProviders: { providerForUrl: () => ({ id: 'chatgpt', name: 'ChatGPT' }) },
    BrowserAiBridgeProviderAdapterFreshness: { ensure: async () => {} },
    chrome: { tabs: { async sendMessage(tabId, payload) { injected.push({ tabId, payload }); return { ok: true, submissionMode: 'click' }; } } },
    fetch: async () => ({ ok: true }),
    WebSocket: Socket,
    // vm contexts do not inherit Node timers; ensureSocket needs both.
    setTimeout,
    clearTimeout,
    setInterval: () => 0
  };
  vm.runInNewContext(bridgeSource, context, { filename: require.resolve('../extension/dex-provider-control-bridge.js') });
  const bridge = context.BrowserAiBridgeDexProviderControlBridge;
  const sender = { tab: { id: 42, url: 'https://chatgpt.com/c/eve' } };
  const command = {
    type: 'dex_provider_command', providerId: 'chatgpt',
    clientActionId: 'chatgpt:message:turn-one', command: { action: 'status' }
  };
  const firstRun = bridge.handleContentMessage(command, sender);
  await new Promise(resolve => setImmediate(resolve));
  const requests = outbound.filter(msg => msg.type === 'provider_control_request');
  assert.equal(requests.length, 1);
  bridge.handleServerMessage(JSON.stringify({
    type: 'provider_control_received', requestId: requests[0].requestId
  }));
  await firstRun;
  const duplicate = await bridge.handleContentMessage(command, sender);
  assert.equal(duplicate.deduplicated, true);

  const response = JSON.stringify({
    type: 'provider_control_result',
    requestId: requests[0].requestId,
    source: { targetId: 42, url: sender.tab.url },
    result: { ok: true, message: 'Status read.' }
  });
  const stray = JSON.parse(response);
  bridge.handleServerMessage(JSON.stringify({ ...stray, type: 'tabs_update' }));
  bridge.handleServerMessage(JSON.stringify({ ...stray, requestId: null }));
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(injected.length, 0);
  assert.equal(bridge.diagnostics().deliveriesAttempted, 0);
  bridge.handleServerMessage(response);
  bridge.handleServerMessage(response);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(injected.length, 1);
  assert.equal(bridge.diagnostics().duplicateCommandsSuppressed, 1);
  assert.equal(bridge.diagnostics().duplicateResultsSuppressed, 1);
  assert.equal(bridge.diagnostics().lastDeliveryError, null);
  assert.equal(bridge.diagnostics().lastSubmission?.mode, 'click');
  assert.equal(bridge.diagnostics().lastSubmission?.ok, true);
});

test('provider negative send acknowledgement is reported rather than mistaken for delivered Dex result', async () => {
  const outbound = [], injected = [];
  class Socket {
    static OPEN = 1;
    constructor() {
      this.readyState = 1;
      this.listeners = new Map();
      queueMicrotask(() => this.listeners.get('open')?.());
    }
    addEventListener(event, fn) { this.listeners.set(event, fn); }
    send(text) { outbound.push(JSON.parse(text)); }
  }
  const context = {
    NexusBrowserRuntimeConfig: { websocketUrl: 'ws://localhost/ws', healthUrl: 'http://localhost/health' },
    BrowserAiBridgeProviders: { providerForUrl: () => ({ id: 'chatgpt', name: 'ChatGPT' }) },
    BrowserAiBridgeProviderAdapterFreshness: { ensure: async () => {} },
    chrome: { tabs: { async sendMessage(tabId, payload) {
      injected.push({ tabId, payload });
      return { ok: false, error: 'ChatGPT composer remained populated after submission attempts.' };
    } } },
    fetch: async () => ({ ok: true }),
    WebSocket: Socket,
    setTimeout,
    clearTimeout,
    setInterval: () => 0
  };
  vm.runInNewContext(bridgeSource, context, { filename: require.resolve('../extension/dex-provider-control-bridge.js') });
  const bridge = context.BrowserAiBridgeDexProviderControlBridge;
  const run = bridge.handleContentMessage({
    type: 'dex_provider_command', providerId: 'chatgpt',
    clientActionId: 'chatgpt:message:turn-negative-ack', command: { action: 'targets' }
  }, { tab: { id: 42, url: 'https://chatgpt.com/c/eve' } });
  await new Promise(resolve => setImmediate(resolve));
  const requests = outbound.filter(msg => msg.type === 'provider_control_request');
  assert.equal(requests.length, 1);
  bridge.handleServerMessage(JSON.stringify({
    type: 'provider_control_received', requestId: requests[0].requestId
  }));
  await run;
  const response = JSON.stringify({
    type: 'provider_control_result', requestId: requests[0].requestId,
    source: { targetId: 42, url: 'https://chatgpt.com/c/eve' },
    result: { ok: true, message: 'Targets returned.' }
  });
  bridge.handleServerMessage(response);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(injected.length, 1);
  assert.equal(bridge.diagnostics().deliveriesRejected, 1);
  assert.equal(bridge.diagnostics().deliveriesAccepted, 0);
  assert.equal(bridge.diagnostics().lastSubmission?.ok, false);
  assert.match(bridge.diagnostics().lastDeliveryError, /DEX_RESULT_SUBMISSION_FAILED: ChatGPT composer remained populated/);
  bridge.handleServerMessage(response);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(injected.length, 1, 'negative acknowledgement must not trigger unsafe replay');
});

test('missing or ambiguous provider submission ACK is not mistaken for a delivered result', async () => {
  const outbound = [], injected = [];
  class Socket {
    static OPEN = 1;
    constructor() {
      this.readyState = 1;
      this.listeners = new Map();
      queueMicrotask(() => this.listeners.get('open')?.());
    }
    addEventListener(event, fn) { this.listeners.set(event, fn); }
    send(text) { outbound.push(JSON.parse(text)); }
  }
  const context = {
    NexusBrowserRuntimeConfig: { websocketUrl: 'ws://localhost/ws', healthUrl: 'http://localhost/health' },
    BrowserAiBridgeProviders: { providerForUrl: () => ({ id: 'chatgpt', name: 'ChatGPT' }) },
    BrowserAiBridgeProviderAdapterFreshness: { ensure: async () => {} },
    chrome: { tabs: { async sendMessage(tabId, payload) {
      injected.push({ tabId, payload });
      return undefined; // MV3 messaging may resolve without a content-script ACK.
    } } },
    fetch: async () => ({ ok: true }),
    WebSocket: Socket, setTimeout, clearTimeout, setInterval: () => 0
  };
  vm.runInNewContext(bridgeSource, context, { filename: require.resolve('../extension/dex-provider-control-bridge.js') });
  const bridge = context.BrowserAiBridgeDexProviderControlBridge;
  const run = bridge.handleContentMessage({
    type: 'dex_provider_command', providerId: 'chatgpt',
    clientActionId: 'chatgpt:message:turn-no-ack', command: { action: 'status' }
  }, { tab: { id: 42, url: 'https://chatgpt.com/c/eve' } });
  await new Promise(resolve => setImmediate(resolve));
  const request = outbound.find(msg => msg.type === 'provider_control_request');
  assert.ok(request);
  bridge.handleServerMessage(JSON.stringify({
    type: 'provider_control_received', requestId: request.requestId
  }));
  await run;
  const response = JSON.stringify({
    type: 'provider_control_result', requestId: request.requestId,
    source: { targetId: 42, url: 'https://chatgpt.com/c/eve' },
    result: { ok: true, message: 'Status.' }
  });
  bridge.handleServerMessage(response);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(bridge.diagnostics().deliveriesAccepted, 0);
  assert.equal(bridge.diagnostics().deliveriesRejected, 1);
  assert.equal(bridge.diagnostics().lastSubmission?.ok, false);
  assert.match(bridge.diagnostics().lastDeliveryError, /No positive provider submission acknowledgement/);
  bridge.handleServerMessage(response);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(injected.length, 1, 'unknown admission must never cause an automatic replay');
});

function geminiScanner() {
  let now = 5000, active = false, listener, disconnected = false;
  const pending = new Map(), sent = [], replies = [];
  const node = { id: 'one', innerText: MARKER, getAttribute(key) { return key === 'data-message-id' ? this.id : null; } };
  const context = {
    window: {}, document: { body: {} }, Date: { now: () => now },
    setTimeout(fn, delay) { pending.set(fn, delay); return fn; }, clearTimeout: fn => pending.delete(fn),
    MutationObserver: class { observe() {} disconnect() { disconnected = true; } },
    BrowserAiBridgeGeminiAnswer: { assistantNodes: () => [node], latestAssistantText: () => node.innerText },
    BrowserAiBridgeGeminiInput: { generationLooksActive: () => active },
    chrome: { runtime: {
      onMessage: { addListener(fn) { listener = fn; }, removeListener(fn) { if (listener === fn) listener = null; } },
      sendMessage(msg) {
        sent.push(msg);
        return new Promise((resolve, reject) => replies.push({ resolve, reject }));
      }
    } }
  };
  vm.runInNewContext(watcherSource, context, { filename: require.resolve('../extension/content/dex-provider-control.js') });
  const api = context.BrowserAiBridgeDexProviderControlContent;
  function tick(delay) {
    assert.deepEqual([...pending.values()], [delay]);
    const [run] = pending.keys();
    pending.delete(run);
    now += delay;
    run();
  }
  return { api, node, sent, pending, tick, phase: () => api.diagnostics().phase,
    generating(value) { active = value; },
    request: msg => new Promise(resolve => listener(msg, {}, resolve)),
    async reply(value) {
      const { resolve, reject } = replies.shift();
      if (value instanceof Error) reject(value); else resolve(value);
      await new Promise(done => setImmediate(done));
    },
    dispose() {
      api.dispose();
      assert.equal(listener, null);
      assert.equal(disconnected, true);
      assert.equal(pending.size, 0);
    }
  };
}

test('Gemini scanner retries only confirmed non-dispatch and holds ambiguous deliveries across rescans', async () => {
  const f = geminiScanner();
  f.generating(true);
  f.tick(250); f.tick(450);
  assert.equal(f.sent.length, 0);
  f.generating(false);
  f.tick(500);
  f.api.sample();
  assert.equal(f.phase(), 'delivery-pending');
  assert.equal(f.sent.length, 1);
  await f.reply({ ok: false, retryable: true, dispatched: false });
  f.tick(1200); f.tick(450);
  assert.deepEqual(f.sent.map(m => [m.type, m.providerId, m.clientActionId]), [
    ['dex_provider_command', 'gemini', 'gemini:message:one'],
    ['dex_provider_command', 'gemini', 'gemini:message:one']
  ]);
  await f.reply({ ok: false, retryable: true, dispatched: true, code: 'RECEIPT_UNKNOWN' });
  assert.equal(f.phase(), 'delivery-outcome-uncertain');
  assert.equal(f.api.diagnostics().lastError, 'RECEIPT_UNKNOWN');
  await f.request({ type: 'dex_provider_control_rescan' });
  f.tick(25);
  assert.equal(f.phase(), 'duplicate-suppressed');
  f.node.id = 'two';
  f.api.sample(); f.tick(450);
  await f.reply(Error('relay disconnected'));
  assert.equal(f.phase(), 'background-delivery-uncertain');
  f.api.sample();
  assert.equal(f.phase(), 'duplicate-suppressed');
  assert.equal(f.sent.length, 3);
  f.dispose();
});

test('scanner rejects an old worker epoch and never loops on a malformed repair reply', async () => {
  const f = geminiScanner();
  const ping = f.request({ type: 'dex_provider_control_worker_ping', workerEpoch: 'new' });
  assert.equal(f.sent[0].workerEpoch, 'new');
  await f.reply({ ok: true, workerEpoch: 'old' });
  assert.equal((await ping).ok, false);
  f.node.innerText = 'Ordinary answer without a command';
  f.tick(250);
  assert.equal(f.phase(), 'no-trailing-command');
  assert.equal(f.sent.length, 1);
  f.node.innerText = '[[DEX:CMD {broken}]]';
  f.api.sample(); f.tick(1800);
  assert.equal(f.sent[1].type, 'dex_provider_command_malformed');
  await f.reply({ ok: false, error: 'wrong tab' });
  assert.equal(f.api.diagnostics().lastError, 'wrong tab');
  f.node.id = 'repair';
  f.api.sample(); f.tick(1800);
  assert.equal(f.phase(), 'repair-followup-suppressed');
  assert.equal(f.sent.length, 2);
  f.node.id = 'corrected';
  f.node.innerText = MARKER;
  f.api.sample(); f.tick(450);
  assert.equal(f.sent[2].clientActionId, 'gemini:message:corrected');
  await f.reply({ ok: true, accepted: true });
  assert.equal(f.phase(), 'localhost-admitted');
  await f.request({ type: 'dex_provider_control_rescan' });
  f.dispose();
});
