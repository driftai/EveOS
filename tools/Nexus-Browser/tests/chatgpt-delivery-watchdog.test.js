'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { createDeliveryWatchdog } = require('../extension/content/chatgpt-delivery-watchdog.js');

function rig({ initial = '', available = false, generatingUntil = 0,
  mutateOnWait = null, buttonAfterSeeds = Infinity } = {}) {
  let time = 0, draft = initial, seeds = 0;
  const composer = { tagName: 'TEXTAREA', closest: () => null }, send = { click() {} };
  const input = {
    findComposer: () => composer,
    composerText: () => draft,
    composerContainsText: (_element, text) => draft === text,
    setComposerText: (_element, text) => { draft = text; seeds++; },
    findSendControl: () => available || seeds >= buttonAfterSeeds ? send : null,
    generationLooksActive: () => time < generatingUntil
  };
  const guard = createDeliveryWatchdog({ input, now: () => time,
    wait: async (ms) => { time += ms; mutateOnWait?.({ time, setDraft: (value) => { draft = value; } }); },
    pollMs: 120, staleAfterMs: 240, maxReseeds: 2 });
  return { guard, composer, send, get draft() { return draft; }, get seeds() { return seeds; } };
}
test('stalled exact Dex draft is reseeded safely before gesture, then scoped Send appears', async () => {
  const h = rig({ buttonAfterSeeds: 2 });
  const ready = await h.guard.ready(h.composer, 'Dex payload', 1000, 'r-safe');
  assert.equal(ready.control, h.send);
  assert.equal(h.seeds, 2);
  assert.equal(h.guard.diagnostics().safeReseeds, 1);
  assert.equal(h.guard.diagnostics().staleDrafts, 1);
  assert.equal(h.guard.diagnostics().pending[0].gesture, null);
});
test('active ChatGPT generation defers delivery without clicking or reseeding', async () => {
  const h = rig({ available: true, generatingUntil: 360 });
  const ready = await h.guard.ready(h.composer, 'Dex payload', 1000, 'r-generation');
  assert.equal(ready.control, h.send);
  assert.equal(h.seeds, 1);
  assert.equal(h.guard.diagnostics().pending[0].gesture, null);
});
test('a changed or foreign draft is preserved instead of overwritten', async () => {
  const h = rig({ initial: 'Dex payload',
    mutateOnWait: ({ setDraft }) => setDraft('Human draft') });
  await assert.rejects(h.guard.ready(h.composer, 'Dex payload', 1000, 'r-foreign'),
    /different draft/);
  assert.equal(h.draft, 'Human draft');
  assert.equal(h.seeds, 0);
  assert.equal(h.guard.diagnostics().foreignDrafts, 1);
});
test('an uncertain Send click is terminal for this request, not an automatic retry', async () => {
  const h = rig({ available: true });
  await h.guard.ready(h.composer, 'Dex payload', 1000, 'r-uncertain');
  h.guard.gesture('r-uncertain', 'click');
  h.guard.finish('r-uncertain', false, 'click-unconfirmed');
  await assert.rejects(h.guard.ready(h.composer, 'Dex payload', 1000, 'r-uncertain'),
    /never replay/);
  assert.equal(h.guard.diagnostics().uncertain, 1);
  assert.equal(h.guard.diagnostics().terminalCount, 1);
});
test('committed user turn cancels pre-gesture resend and rejects duplicate request', async () => {
  const h = rig();
  const result = await h.guard.ready(h.composer, 'Dex payload', 1000,
    'r-already', () => true);
  assert.equal(result.committed, true);
  assert.equal(h.seeds, 0);
  await assert.rejects(h.guard.ready(h.composer, 'Dex payload', 1000, 'r-already'),
    /never replay/);
});
test('exhausted preflight reports blockage and keeps exact draft without a gesture', async () => {
  const h = rig({ buttonAfterSeeds: Infinity });
  const result = await h.guard.ready(h.composer, 'Dex payload', 480, 'r-blocked');
  assert.equal(result.timedOut, true);
  assert.equal(h.draft, 'Dex payload');
  assert.equal(h.guard.diagnostics().blocked, 1);
  assert.equal(h.guard.diagnostics().last.reason, 'pre-gesture-timeout');
  assert.equal(h.guard.diagnostics().last.gesture, null);
});
test('extension registers watchdog before ChatGPT adapter in both script paths', () => {
  const root = path.join(__dirname, '..'), read = (file) =>
    fs.readFileSync(path.join(root, file), 'utf8');
  const manifest = JSON.parse(read('extension/manifest.json'));
  const files = manifest.content_scripts.find((g) => g.matches.includes('https://chatgpt.com/*')).js;
  const dynamic = require('../extension/providers.js').getProvider('chatgpt').contentScripts;
  for (const group of [files, dynamic]) {
    assert.ok(group.indexOf('content/chatgpt-delivery-watchdog.js') >
      group.indexOf('content/chatgpt-input.js'));
    assert.ok(group.indexOf('content/chatgpt-delivery-watchdog.js') <
      group.indexOf('content/chatgpt.js'));
  }
  const adapter = read('extension/content/chatgpt.js');
  assert.match(adapter, /deliveryGuard\.gesture\(requestId, kind\)/);
  assert.match(adapter, /deliveryGuard\.finish\(requestId, false/);
  assert.match(adapter, /30000 : 5000/);
});

test('Dex delivery never calls a cleared editor a successful submission without a user turn', async () => {
  const chat = require('../extension/content/chatgpt.js');
  let clicks = 0;
  const composer = { tagName: 'TEXTAREA', value: 'Dex payload', closest: () => null };
  await assert.rejects(chat.submitComposer(composer, 'Dex payload', {
    click() { clicks++; composer.value = ''; }
  }, { requireCommit: true, confirmTimeoutMs: 100, isCommitted: () => false }), /unconfirmed/);
  assert.equal(clicks, 1, 'uncertain delivery cannot click again');
});
test('Dex delivery waits for a committed user turn after one successful click', async () => {
  const chat = require('../extension/content/chatgpt.js');
  let clicks = 0, committed = false;
  const composer = { tagName: 'TEXTAREA', value: 'Dex payload', closest: () => null };
  const mode = await chat.submitComposer(composer, 'Dex payload', {
    click() { clicks++; composer.value = ''; setTimeout(() => { committed = true; }, 80); }
  }, { requireCommit: true, confirmTimeoutMs: 400, isCommitted: () => committed });
  assert.equal(mode, 'click');
  assert.equal(clicks, 1);
});

test('pre-gesture checkpoints identify stalled delivery without disclosing its draft', async () => {
  const h = rig({ available: true });
  await h.guard.ready(h.composer, 'private Dex draft', 1000, 'r-stalled');
  h.guard.checkpoint('r-stalled', 'scoping-send');
  h.guard.checkpoint('r-stalled', 'arming-watcher');
  assert.equal(h.guard.diagnostics().pending[0].phase, 'arming-watcher');
  assert.equal(JSON.stringify(h.guard.diagnostics()).includes('private Dex draft'), false);
  h.guard.finish('r-stalled', false, 'arming-watcher');
  assert.equal(h.guard.diagnostics().pending.length, 0);
  assert.equal(h.guard.diagnostics().last.reason, 'arming-watcher');
  assert.equal(h.guard.diagnostics().last.gesture, null);
});

function deliveryFixture({ failObserver = false } = {}) {
  const vm = require('node:vm');
  const source = fs.readFileSync(path.join(__dirname, '../extension/content/chatgpt.js'), 'utf8');
  const original = 'Existing Dex draft';
  const composer = { tagName: 'TEXTAREA', value: original, closest: () => null };
  let clicks = 0, listener, posted = '';
  const events = [];
  const control = { click() { clicks++; posted = original; composer.value = ''; } };
  const input = {
    findComposer: () => composer,
    composerText: () => composer.value,
    composerContainsText: (_field, value) => composer.value === value,
    setComposerText: () => { throw Error('Must preserve the existing draft'); },
    findSendControl: () => control,
    isUnsafeSendControl: () => false,
    generationLooksActive: () => false
  };
  const watchdog = createDeliveryWatchdog({ input });
  const ctx = {
    module: { exports: {} },
    BrowserAiBridgeChatGptInput: input,
    BrowserAiBridgeChatGptDeliveryWatchdog: { createDeliveryWatchdog: () => watchdog },
    BrowserAiBridgeChatGptAnswer: {
      assistantNodes: () => [], userNodes: () => [],
      getTurnAssistantText: () => '', getTurnUserText: () => posted, normalizeText: String,
      promptMatchesUserText: (observed, expected) => String(observed || '') === String(expected || '')
    },
    BrowserAiBridgeResponseDeadline: {
      DEFAULT_RESPONSE_DEADLINES: { idleTimeoutMs: 240000 },
      nextResponseDeadline: () => ({ action: 'wait', delayMs: 240000 }),
      minutes: (n) => n
    },
    BrowserAiBridgeChatGptPageState: {
      issueSnapshot: () => new Map(), transientStatusLine: () => false,
      substantiveAssistantText: (value) => String(value || ''),
      looksCompleteAssistantText: () => true, obviouslyPartialAssistantText: () => false
    },
    BrowserAiBridgeChatGptReturn: { baseline: () => ({}) },
    chrome: { runtime: { onMessage: { addListener(fn) { listener = fn; } }, sendMessage(e) { events.push(e); } } },
    document: { body: {} },
    MutationObserver: class {
      constructor() { if (failObserver) throw Error('observer setup failed'); }
      observe() {}
      disconnect() {}
    },
    setTimeout: () => 1, clearTimeout() {}, setInterval: () => 2, clearInterval() {}
  };
  vm.runInNewContext(source, ctx, { filename: require.resolve('../extension/content/chatgpt.js') });
  const send = () => new Promise((resolve, reject) => {
    const asyncReply = listener({ type: 'send_prompt', requestId: 'dex-turn-delivery', text: original }, null, resolve);
    if (asyncReply !== true) reject(new Error('No synchronous reply or asynchronous message channel'));
  });
  return { ctx, watchdog, composer, original, send, events, clicks: () => clicks };
}

test('failed response watcher after ready releases the request without clicking or overwriting the draft', async () => {
  const { ctx, watchdog, composer, original, clicks } = deliveryFixture({ failObserver: true });
  await assert.rejects(ctx.module.exports.submitPrompt('r-watch-throw', original,
    { delivery: { kind: 'dex-control-result' } }), /observer setup failed/);
  assert.equal(clicks(), 0);
  assert.equal(composer.value, original);
  assert.equal(watchdog.diagnostics().pending.length, 0);
  assert.equal(watchdog.diagnostics().last.reason, 'arming-watcher');
  assert.equal(watchdog.diagnostics().last.gesture, null);
});

test('a duplicate prompt must not cancel the original live ChatGPT reply watcher', async () => {
  const h = deliveryFixture();
  const result = await h.send();
  assert.equal(result.ok, true);
  assert.equal(result.submissionMode, 'click');
  assert.equal(h.ctx.BrowserAiBridgeChatGptRuntime.responsePending(), true);
  await new Promise(resolve => setImmediate(resolve));
  const duplicate = await h.send();
  assert.equal(duplicate.ok, false);
  assert.equal(duplicate.code, 'PROMPT_ALREADY_PENDING');
  assert.equal(h.clicks(), 1);
  assert.equal(h.ctx.BrowserAiBridgeChatGptRuntime.responsePending(), true);
  assert.equal(h.watchdog.diagnostics().confirmed, 1);
  assert.equal(h.events.length, 0);
});

test('overlapping ChatGPT deliveries cannot trigger another click or fail the original request', async () => {
  const h = deliveryFixture();
  const [first, duplicate] = await Promise.all([h.send(), h.send()]);
  assert.equal(first.ok, true);
  assert.equal(duplicate.ok, false);
  assert.equal(duplicate.code, 'PROMPT_ALREADY_PENDING');
  assert.equal(h.clicks(), 1);
  assert.equal(h.events.length, 0);
  assert.equal(h.ctx.BrowserAiBridgeChatGptRuntime.responsePending(), true);
});

test('unsafe controls fail before a gesture and preserve the draft for an explicit retry', async () => {
  const h = deliveryFixture();
  h.ctx.BrowserAiBridgeChatGptInput.isUnsafeSendControl = () => true;
  const refused = await h.send();
  assert.equal(refused.ok, false);
  assert.equal(h.clicks(), 0);
  assert.equal(h.composer.value, h.original);
  assert.equal(h.watchdog.diagnostics().last.reason, 'scoping-send');
  assert.equal(h.ctx.BrowserAiBridgeChatGptRuntime.responsePending(), false);
  assert.equal(h.events.length, 1);
  const error = h.events[0];
  assert.equal(error.code, 'PROMPT_SEND_FAILED');
  assert.equal(error.detail.deliveryEvidence.phase, 'blocked');
  assert.equal(error.detail.deliveryEvidence.gestureAttempted, false);
  assert.equal(JSON.stringify(error).includes(h.original), false);
  await Promise.resolve();
  h.ctx.BrowserAiBridgeChatGptInput.isUnsafeSendControl = () => false;
  assert.equal((await h.send()).ok, true);
  assert.equal(h.clicks(), 1);
});
