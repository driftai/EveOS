const test = require('node:test');
const assert = require('node:assert/strict');
const gemini = require('../extension/content/gemini.js');

test('AI Studio can finalize from DOM state without waiting on a foreground timer', () => {
  assert.equal(gemini.aiStudioCanFinalize({
    frontend: 'aistudio',
    isGenerating: false,
    submissionReady: true,
    hasResponse: true
  }), true);
});

test('AI Studio does not finalize while generating or before a response exists', () => {
  assert.equal(gemini.aiStudioCanFinalize({
    frontend: 'aistudio',
    isGenerating: true,
    submissionReady: false,
    hasResponse: true
  }), false);
  assert.equal(gemini.aiStudioCanFinalize({
    frontend: 'aistudio',
    isGenerating: false,
    submissionReady: true,
    hasResponse: false
  }), false);
  assert.equal(gemini.aiStudioCanFinalize({
    frontend: 'aistudio',
    isGenerating: false,
    submissionReady: true,
    hasResponse: true,
    sawGenerating: false
  }), false);
});

test('Gemini App keeps its normal settle path', () => {
  assert.equal(gemini.aiStudioCanFinalize({
    frontend: 'gemini',
    isGenerating: false,
    submissionReady: true,
    hasResponse: true
  }), false);
});

test('AI Studio Ctrl/Cmd+Enter fallback uses only the platform-appropriate modifier', () => {
  assert.deepEqual(gemini.aiStudioShortcutModifiers('Win32'), { ctrlKey: true, metaKey: false });
  assert.deepEqual(gemini.aiStudioShortcutModifiers('MacIntel'), { ctrlKey: false, metaKey: true });
});

test('Gemini waits for framework state to enable the send control after text insertion', async () => {
  const control = { click() {} };
  let attempts = 0;
  let refreshed = 0;
  const result = await gemini.waitForSendControl({}, 1000, {
    findImpl: () => (++attempts >= 3 ? control : null),
    refreshImpl: () => { refreshed += 1; },
    sleepImpl: async () => {}
  });
  assert.equal(result, control);
  assert.equal(attempts, 3);
  assert.equal(refreshed, 1);
});

function adapterFixture() {
  const filename = require.resolve('../extension/content/gemini.js');
  let now = 5000, bridge;
  const timers = new Set(), messages = [], events = [];
  const composer = { text: '', dispatchEvent(event) { events.push(event.type); } };
  const state = { generating: false, rows: ['old answer'], control: null };
  const input = {
    frontendFromUrl: () => 'gemini', generationLooksActive: () => state.generating,
    findComposer: () => composer, findSendControl: () => state.control,
    isUnsafeSendControl: control => !!control.voice,
    setComposerText: (el, value) => { el.text = value; }, composerContainsText: (el, value) => el.text === value
  };
  const observers = new Set();
  const context = {
    window: {}, document: { body: {} }, Date: { now: () => now },
    KeyboardEvent: class { constructor(type) { this.type = type; } },
    chrome: { runtime: { sendMessage(msg) { messages.push(msg); } } },
    BrowserAiBridgeGeminiInput: input,
    BrowserAiBridgeGeminiAnswer: { assistantNodes: () => state.rows, getTurnAssistantText: rows => rows.at(-1) },
    BrowserAiBridgeProviderContentHelpers: { attachStandardBridgeListener(api) { bridge = api; } },
    MutationObserver: class {
      constructor(fn) { this.fn = fn; }
      observe() { observers.add(this.fn); }
      disconnect() { observers.delete(this.fn); }
    },
    setInterval(fn) { timers.add(fn); return fn; }, clearInterval: fn => timers.delete(fn),
    setTimeout(fn, delay) { now += delay; fn(); }, clearTimeout() {}
  };
  require('node:vm').runInNewContext(require('node:fs').readFileSync(filename, 'utf8'), context, { filename });
  return {
    state, composer, messages, events, input, bridge,
    tick(ms) { now += ms; for (const fn of timers) fn(); },
    live() { return [timers.size, observers.size]; },
    submit(id) { return bridge.submitPrompt(id, 'offline fixture', { qualification: { exactOnce: true } }); }
  };
}

test('Gemini emits a single idle transition and waits for a stable final after the last edit', async () => {
  const f = adapterFixture();
  let clicks = 0;
  f.state.control = { click() { clicks++; f.composer.text = ''; } };
  await f.submit('turn');
  assert.equal(clicks, 1);
  f.tick(500);
  assert.deepEqual(f.messages, []);
  f.state.generating = true;
  f.tick(1);
  f.state.rows.push('draft');
  f.tick(14999);
  f.tick(1);
  f.state.generating = false;
  f.tick(10);
  f.tick(1400);
  f.state.rows[1] = 'complete';
  f.tick(100);
  f.tick(1499);
  assert.equal(f.messages.some(m => m.type === 'response_final'), false);
  f.tick(1);
  assert.deepEqual(f.messages.filter(m => m.type === 'response_activity').map(m => m.generationState), ['active', 'active', 'idle']);
  assert.deepEqual(f.messages.filter(m => m.text).map(m => [m.requestId, m.type, m.text]), [
    ['turn', 'response_partial', 'draft'], ['turn', 'response_partial', 'complete'], ['turn', 'response_final', 'complete']
  ]);
  assert.deepEqual(f.live(), [0, 0]);
});

test('Gemini exact-once failures never click voice controls, retry a stuck click or leave watchers running', async () => {
  const f = adapterFixture();
  let clicks = 0;
  f.state.control = { voice: true, click() { clicks++; } };
  await assert.rejects(f.submit('unsafe'), /voice\/upload/);
  assert.equal(clicks, 0);
  assert.deepEqual(f.live(), [0, 0]);
  f.state.control.voice = false;
  await assert.rejects(f.submit('stuck'), /single allowed send-button click/);
  assert.equal(clicks, 1);
  assert.deepEqual(f.events, []);
  assert.deepEqual(f.live(), [0, 0]);
  f.state.control = null;
  await assert.rejects(f.submit('key'), /single allowed Enter/);
  assert.deepEqual(f.events, ['keydown', 'keypress', 'keyup']);
  assert.deepEqual(f.live(), [0, 0]);
});

test('only the latest Gemini request can finalize when no generating indicator appears', async () => {
  const f = adapterFixture();
  f.state.control = { click() { f.composer.text = ''; } };
  await f.submit('first');
  await f.submit('second');
  assert.deepEqual(f.live(), [1, 1]);
  f.state.rows.push('answer');
  f.tick(1);
  f.tick(14999);
  assert.deepEqual(f.messages.map(m => m.type), ['response_partial']);
  f.tick(1);
  assert.deepEqual(f.messages.map(m => [m.requestId, m.type]), [['second', 'response_partial'], ['second', 'response_final']]);
  assert.deepEqual(f.live(), [0, 0]);
});
