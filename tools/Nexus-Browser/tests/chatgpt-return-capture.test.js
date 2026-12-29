'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const returnApi = require('../extension/content/chatgpt-return');
const pageState = require('../extension/content/chatgpt-page-state');
const source = fs.readFileSync(path.resolve(__dirname, '../extension/content/chatgpt.js'), 'utf8');
const ID = 'dex-turn-9a8c763f-ec15-43b4-833d-da5aac447fb6';

function headed({ taggedId = ID, addNewTurn = true, splitNewTurn = false, commandOnly = false,
  baseline = {}, issue = pageState.findChangedIssue } = {}) {
  let now = 1000, tick, listener;
  const events = [];
  const old = { text: 'Old reply.', getAttribute: (name) =>
    name === 'data-chatgpt-selection-message-id' ? 'msg-old' : null };
  const fresh = { text: 'ASTRO_QUAL_ACK.\n[[DEX:RETURN:' + taggedId + ']]',
    getAttribute: (name) => name === 'data-chatgpt-selection-message-id' ? 'msg-new' : null };
  const opener = { text: 'Dex report qualified.', getAttribute: (name) =>
    name === 'data-chatgpt-selection-message-id' ? 'msg-new' : null };
  if (commandOnly) fresh.text = '[[DEX:CMD {"action":"status","room":"room-eve"}]]';
  const nodes = [old];
  const answer = {
    assistantNodes: () => nodes,
    assistantText: (node) => node.text,
    latestAssistantText: () => nodes.at(-1).text,
    responseTextForUserPrompt: () => '', // the observed DIL user-node failure
    userNodes: () => [], normalizeText: String
  };
  const ctx = {
    module: { exports: {} }, BrowserAiBridgeChatGptInput: { generationLooksActive: () => false },
    BrowserAiBridgeChatGptDeliveryWatchdog: require('../extension/content/chatgpt-delivery-watchdog'),
    BrowserAiBridgeChatGptAnswer: answer, BrowserAiBridgeChatGptReturn: returnApi,
    BrowserAiBridgeChatGptPageState: { ...pageState, findChangedIssue: issue },
    BrowserAiBridgeResponseDeadline: {
      DEFAULT_RESPONSE_DEADLINES: { idleTimeoutMs: 240000 },
      nextResponseDeadline: () => ({ action: 'wait', delayMs: 240000 }), minutes: () => 4
    },
    Date: { now: () => now },
    MutationObserver: class { observe() {} disconnect() {} },
    chrome: { runtime: {
      onMessage: { addListener(fn) { listener = fn; } },
      sendMessage(event) { events.push(event); return Promise.resolve({ ok: true, queued: true }); }
    } },
    document: { body: {} },
    setInterval(fn) { tick = fn; return 1; }, clearInterval() {},
    setTimeout() { return 1; }, clearTimeout() {}
  };
  vm.runInNewContext(source, ctx, { filename: require.resolve('../extension/content/chatgpt.js') });
  const watcher = ctx.module.exports.watchResponse(ID, {
    count: 1, text: '', userCount: 0, prompt: 'Astro qualification report',
    assistantBaseline: returnApi.baseline(nodes), ...baseline
  });
  watcher.promptCommitted = true;
  if (addNewTurn) nodes.push(...(splitNewTurn ? [opener, fresh] : [fresh]));
  return { ctx, events, nodes, answer, sample() { tick(); },
    advance(ms) { now += ms; }, capture(requestId) {
      let response = null;
      listener({ type: 'capture_latest', expectedPrompt: 'Astro qualification report',
        originalTurnRequestId: requestId }, null, (value) => { response = value; });
      return response;
    } };
}

test('RETURN finalizes the exact newly rendered DIL assistant turn without a discoverable user node', async () => {
  const h = headed();
  h.sample();
  h.advance(1600);
  h.sample();
  await Promise.resolve();
  const result = h.events.filter((event) => event.type === 'response_final');
  assert.equal(result.length, 1);
  assert.equal(result[0].requestId, ID);
  assert.equal(result[0].detail.returnRequested, true);
  assert.match(result[0].text, /ASTRO_QUAL_ACK/);
  assert.equal(h.ctx.BrowserAiBridgeChatGptRuntime.responsePending(), false);
  assert.match(h.capture(ID).text, /ASTRO_QUAL_ACK/);
  assert.equal(h.capture('dex-turn-wrong12345678').text, '');
});

test('split DIL RETURN finalizes this exact relay without a discoverable user turn', async () => {
  const h = headed({ splitNewTurn: true });
  h.sample();
  h.advance(1600);
  h.sample();
  await Promise.resolve();
  const finals = h.events.filter(e => e.type === 'response_final');
  assert.equal(finals.length, 1);
  assert.equal(finals[0].requestId, ID);
  assert.equal(finals[0].detail.returnRequested, true);
  assert.match(finals[0].text, /Dex report qualified\./);
  assert.equal(h.ctx.BrowserAiBridgeChatGptRuntime.responsePending(), false);
});
test('split DIL command reply finalizes instead of leaving its CMD stuck behind origin timeout', async () => {
  const h = headed({ splitNewTurn: true, commandOnly: true });
  h.sample();
  h.advance(5100);
  h.sample();
  await Promise.resolve();
  const finals = h.events.filter(e => e.type === 'response_final');
  assert.equal(finals.length, 1);
  assert.match(finals[0].text, /\[\[DEX:CMD/);
  assert.equal(h.ctx.BrowserAiBridgeChatGptRuntime.responsePending(), false);
});

test('wrong exact-turn return marker or unchanged historical reply never finalizes a new turn', () => {
  for (const h of [headed({ taggedId: 'dex-turn-wrong12345678' }), headed({ addNewTurn: false })]) {
    h.sample(); h.advance(10000); h.sample();
    assert.equal(h.events.some((event) => event.type === 'response_final'), false);
  }
});

test('rollout message identities stay exact and ambiguous identity lists fail closed', () => {
  const exact = { getAttribute: (name) => name === 'data-chatgpt-search-message-ids' ? 'assistant-1' : null };
  exact.closest = () => exact;
  const ambiguous = { getAttribute: (name) => name === 'data-chatgpt-search-message-ids' ? 'assistant-1 assistant-2' : null };
  ambiguous.closest = () => ambiguous;
  assert.equal(returnApi.nodeIdentity(exact), 'assistant-1');
  assert.equal(returnApi.nodeIdentity(ambiguous), null);
});

test('synchronous extension transport failure retains the exact final until delivery can be queued', async () => {
  const h = headed();
  let unavailable = true;
  const send = h.ctx.chrome.runtime.sendMessage;
  h.ctx.chrome.runtime.sendMessage = (event) => {
    if (unavailable && event.type === 'response_final') throw new Error('extension unavailable');
    return send(event);
  };
  h.sample();
  h.advance(1600);
  h.sample();
  assert.equal(h.ctx.BrowserAiBridgeChatGptRuntime.responsePending(), true,
    'an unqueued final must not be marked complete');
  assert.equal(h.events.filter((item) => item.type === 'response_final').length, 0);
  unavailable = false;
  h.advance(1600);
  h.sample();
  await Promise.resolve();
  assert.equal(h.events.filter((item) => item.type === 'response_final').length, 1);
  assert.equal(h.ctx.BrowserAiBridgeChatGptRuntime.responsePending(), false);
});

test('an outstanding final blocks duplicate deliveries and a negative receipt keeps the exact reply pending', async () => {
  const h = headed();
  const receipts = [], finals = [];
  const pending = h.ctx.BrowserAiBridgeChatGptRuntime.responsePending;
  h.ctx.chrome.runtime.sendMessage = event => {
    if (event.type !== 'response_final') return;
    finals.push(event);
    return new Promise(resolve => receipts.push(resolve));
  };
  h.sample();
  h.advance(1500); h.sample();
  h.advance(10000); h.sample();
  assert.equal(pending(), true);
  assert.equal(finals.length, 1);
  receipts.shift()({ ok: false });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(pending(), true);
  h.sample();
  assert.deepEqual(finals.map(event => [event.requestId, event.text]), [[ID, h.nodes.at(-1).text], [ID, h.nodes.at(-1).text]]);
  receipts.shift()({ ok: true });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(pending(), false);
});

test('a transient stream banner must persist for its full grace period after recovery', () => {
  const banner = { fingerprint: 'stream', code: 'CHATGPT_MESSAGE_STREAM_ERROR',
    providerText: 'Interrupted', retryable: true, terminal: false, graceMs: 5000 };
  let issue = banner;
  const h = headed({ issue: () => issue });
  const nudges = [];
  h.ctx.BrowserAiBridgeChatGptStreamNudge = { reportDexError: (...args) => nudges.push(args) };
  h.sample(); h.advance(4999); h.sample();
  assert.equal(h.events.length, 0);
  issue = null;
  h.sample();
  assert.deepEqual(h.events.map(m => m.type), ['response_partial']);
  issue = banner;
  h.advance(1); h.sample();
  h.advance(4999); h.sample();
  assert.deepEqual(nudges, []);
  h.advance(1); h.sample();
  assert.deepEqual(nudges, [[ID, banner.code]]);
  const error = h.events.at(-1);
  assert.deepEqual([error.type, error.code, error.requestId, error.message], ['adapter_error', banner.code, ID, 'Interrupted']);
  assert.deepEqual([error.detail.observedForMs, error.detail.elapsedMs, error.detail.retryable, error.detail.transient],
    [5000, 10000, true, true]);
  assert.equal(h.ctx.BrowserAiBridgeChatGptRuntime.responsePending(), false);
});

test('stream nudge replies and errors stay out of the primary response channel', () => {
  const baseline = { outOfBand: true, deliveryKind: 'dex-stream-nudge', deliveryTurnKey: 'turn-1',
    deliveryOriginalRequestId: 'original', deliveryReason: 'stream' };
  const h = headed({ baseline });
  h.sample(); h.advance(1500); h.sample();
  assert.deepEqual(h.events.map(m => [m.type, m.turnKey, m.originalRequestId, m.ok, m.text]),
    [['nexus_stream_nudge_reply_result', 'turn-1', 'original', true, h.nodes.at(-1).text]]);
  const failed = headed({ baseline, issue: () => ({ terminal: true, fingerprint: 'terminal', code: 'AUTH_REQUIRED' }) });
  failed.sample();
  assert.deepEqual(failed.events.map(m => [m.type, m.turnKey, m.ok]), [['nexus_stream_nudge_reply_result', 'turn-1', false]]);
  for (const run of [h, failed]) assert.equal(run.ctx.BrowserAiBridgeChatGptRuntime.responsePending(), false);
});

test('the final DOM read cannot substitute another request after a matching RETURN settled', () => {
  const h = headed();
  h.sample();
  const matching = h.nodes.at(-1).text;
  const other = matching.replace(ID, 'dex-turn-other12345678');
  const reads = [matching, other];
  h.answer.responseTextForUserPrompt = () => reads.shift() || matching;
  h.advance(1500);
  h.sample();
  assert.equal(reads.length, 0);
  assert.equal(h.events.some(m => m.type === 'response_final'), false);
  assert.equal(h.ctx.BrowserAiBridgeChatGptRuntime.responsePending(), true);
  h.sample();
  assert.deepEqual(h.events.filter(m => m.type === 'response_final').map(m => m.text), [matching]);
});

test('settle time after a stream interruption excludes the period when the banner blocked delivery', () => {
  let issue = null;
  const h = headed({ issue: () => issue });
  let busy = true;
  h.ctx.BrowserAiBridgeChatGptInput.generationLooksActive = () => busy;
  h.sample();
  busy = false;
  h.advance(100); h.sample();
  issue = { fingerprint: 'stream', graceMs: 5000 };
  h.advance(200); h.sample();
  issue = null;
  h.advance(4000); h.sample();
  h.advance(1499); h.sample();
  assert.equal(h.events.some(m => m.type === 'response_final'), false);
  h.advance(1); h.sample();
  const final = h.events.find(m => m.type === 'response_final');
  assert.equal(final.detail.adapterSettleMs, 1500);
  assert.equal(final.detail.stableForMs, 1500);
  assert.equal(final.detail.reliableGeneration, true);
});

test('an incomplete ChatGPT injection fails before registering a bridge or starting delivery', () => {
  let registered = 0, started = 0;
  const ctx = {
    window: {}, BrowserAiBridgeChatGptInput: {}, BrowserAiBridgeChatGptAnswer: {},
    BrowserAiBridgeChatGptPageState: pageState, BrowserAiBridgeResponseDeadline: {},
    BrowserAiBridgeChatGptDeliveryWatchdog: { createDeliveryWatchdog() { started++; return {}; } },
    chrome: { runtime: { onMessage: { addListener() { registered++; } } } }
  };
  assert.throws(() => vm.runInNewContext(source, ctx, { filename: require.resolve('../extension/content/chatgpt.js') }),
    /ChatGPT bridge modules were not loaded/);
  assert.equal(started, 0);
  assert.equal(registered, 0);
});
