const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { createRequire } = require('node:module');
const { PROVIDERS } = require('../extension/providers.js');

const watcherPath = require.resolve('../extension/content/provider-response-watcher.js');

function fixture(name) {
  const adapterPath = require.resolve('../extension/content/' + name + '.js');
  const provider = { claude: 'Claude', grok: 'Grok', deepseek: 'DeepSeek' }[name];
  const sent = [], observers = [], timers = new Set();
  let now = 100, generating = false, nodes = ['answer before this request'];
  const sandbox = {
    Date: { now: () => now },
    window: {},
    chrome: { runtime: { onMessage: { addListener() {} }, sendMessage(payload) { sent.push(payload); } } },
    [`BrowserAiBridge${provider}Input`]: { generationLooksActive: () => generating },
    [`BrowserAiBridge${provider}Answer`]: {
      assistantNodes: () => nodes,
      getTurnAssistantText: (rows, count) => rows.slice(count).join('\n')
    },
    document: { body: {} },
    MutationObserver: class {
      constructor(sample) { this.sample = sample; observers.push(this); }
      observe() {}
      disconnect() { this.disconnected = true; }
    },
    setInterval(fn) { timers.add(fn); return fn; },
    clearInterval(fn) { timers.delete(fn); },
    clearTimeout() {},
    module: { exports: {} },
    require: createRequire(adapterPath)
  };
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(watcherPath, 'utf8'), sandbox, { filename: watcherPath });
  vm.runInContext(fs.readFileSync(adapterPath, 'utf8'), sandbox, { filename: adapterPath });
  return {
    adapter: sandbox.module.exports, sent, observers, timers,
    sample(clock, active, answerText) {
      now = clock;
      generating = active;
      if (answerText !== undefined) nodes = [nodes[0], answerText];
      for (const fn of timers) fn();
    }
  };
}

for (const name of ['claude', 'grok', 'deepseek']) {
  test(`${name} uses the shared watcher in its registered capture lane`, () => {
    const group = PROVIDERS.find((p) => p.id === name).groups.find((g) => g.pingType === 'bridge_ping');
    assert.deepEqual(group.files.slice(-2), ['content/provider-response-watcher.js', `content/${name}.js`]);
    assert.ok(group.globals.includes('BrowserAiBridgeProviderResponseWatcher'));

    const f = fixture(name);
    f.adapter.watchResponse('fixture-turn', { count: 1, text: 'answer before this request' });
    f.sample(200, false);
    assert.equal(f.sent.length, 0, 'never capture the prior answer on a new turn');
    f.sample(300, true, 'current text');
    f.sample(700, true);
    assert.equal(f.sent.filter((m) => m.type === 'response_activity').length, 1, 'throttle heartbeats');
    f.sample(1000, false);
    f.sample(2499, false);
    assert.equal(f.sent.filter((m) => m.type === 'response_final').length, 0);
    f.sample(2500, false);
    assert.deepEqual(f.sent.filter((m) => m.type === 'response_final').map((m) => [m.requestId, m.text]),
      [['fixture-turn', 'current text']]);
    assert.ok(f.observers[0].disconnected);
    assert.equal(f.timers.size, 0);
  });
}

test('a quiet result waits fifteen seconds; explicit cancellation stops capture', () => {
  const f = fixture('grok');
  f.adapter.watchResponse('quiet', { count: 1, text: 'answer before this request' });
  f.sample(200, false, 'quiet result');
  f.sample(15199, false);
  assert.equal(f.sent.filter((m) => m.type === 'response_final').length, 0);
  f.sample(15200, false);
  assert.equal(f.sent.filter((m) => m.type === 'response_final').length, 1);
  f.adapter.watchResponse('cancel', { count: 1, text: 'quiet result' });
  f.adapter.stopWatcher('cancel');
  assert.ok(f.observers[1].disconnected);
  assert.equal(f.timers.size, 0);
});
