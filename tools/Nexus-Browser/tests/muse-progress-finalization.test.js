const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { createRequire } = require('node:module');
const muse = require('../extension/content/muse.js');

const source = fs.readFileSync(path.join(__dirname, '..', 'extension', 'content', 'muse.js'), 'utf8');
const watcherPath = require.resolve('../extension/content/provider-response-watcher.js');
const helpersPath = require.resolve('../extension/content/provider-content-helpers.js');
const musePath = require.resolve('../extension/content/muse.js');

function museWatcherFixture() {
  const sent = [], timers = new Set();
  let now = 100, generating = false, nodes = ['prior answer'];
  const sandbox = {
    Date: { now: () => now },
    window: {},
    chrome: { runtime: { onMessage: { addListener() {} }, sendMessage(payload) { sent.push(payload); } } },
    BrowserAiBridgeMuseInput: { generationLooksActive: () => generating },
    BrowserAiBridgeMuseAnswer: {
      assistantNodes: () => nodes,
      getTurnAssistantText: (rows, count) => rows.slice(count).join('\n'),
      latestAssistantText: () => nodes[nodes.length - 1] || ''
    },
    BrowserAiBridgePromptDelivery: { create: () => ({}), markSeeded() {}, attemptOnce() {}, verifyCommitted: async () => true },
    document: { body: {} },
    MutationObserver: class { constructor(cb) { this.cb = cb; } observe() {} disconnect() {} },
    setInterval(fn) { timers.add(fn); return fn; },
    clearInterval(fn) { timers.delete(fn); },
    clearTimeout() {},
    module: { exports: {} },
    require: createRequire(musePath)
  };
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(helpersPath, 'utf8'), sandbox, { filename: helpersPath });
  vm.runInContext(fs.readFileSync(watcherPath, 'utf8'), sandbox, { filename: watcherPath });
  vm.runInContext(fs.readFileSync(musePath, 'utf8'), sandbox, { filename: musePath });
  return {
    adapter: sandbox.module.exports,
    sent,
    sample(clock, active, text) {
      now = clock;
      generating = active;
      if (text !== undefined) nodes = [nodes[0], text];
      for (const fn of timers) fn();
    }
  };
}

test('Muse recognizes explicit async progress-only relay status', () => {
  const status = "Multi-artifact workload is running as one autonomous pass — 8–10 implementations, three artifacts plus hash sidecar, full re-verification before reporting. I'll return only the compact audit report when it lands.";
  assert.equal(muse.asyncProgressText(status), true);
  assert.equal(muse.isDexRelayPrompt('[DEX ROOM RELAY]\nRoom: Stress'), true);
});

test('Muse async progress guard stays narrow and respects explicit terminal markers', () => {
  assert.equal(muse.asyncProgressText('The workload is running.'), false);
  assert.equal(muse.asyncProgressText('I will return the final result tomorrow.'), false);
  assert.equal(muse.asyncProgressText("Still working; I'll return when it is done. [[DEX:NOTE]]"), false);
  assert.equal(muse.asyncProgressText('Completed verification and the final report is attached.'), false);
});

test('Muse watcher and recovery capture both preserve unfinished async work as active', () => {
  const f = museWatcherFixture();
  const progress = "Progress (not final): workload is still running. I'll return when it lands.";
  f.adapter.watchResponse('relay-1', { count: 1, text: 'prior answer', holdAsyncProgress: true });
  f.sample(200, false, progress);
  f.sample(20000, false);
  assert.equal(f.sent.filter((m) => m.type === 'response_final').length, 0, 'async progress must not finalize early');
  f.sample(21000, false, 'Completed verification and the final report is attached.');
  f.sample(22499, false);
  assert.equal(f.sent.filter((m) => m.type === 'response_final').length, 0);
  f.sample(22500, false);
  const finals = f.sent.filter((m) => m.type === 'response_final');
  assert.equal(finals.length, 1);
  assert.equal(finals[0].text, 'Completed verification and the final report is attached.');
  assert.match(source, /const isGenerating = nativeGenerating \|\| asyncProgressText\(text\);/);
  assert.match(source, /completenessHint: isGenerating \? 'unknown' : \(looksCompleteAssistantText\(text\) \? 'complete' : 'unknown'\)/);
});

test('Muse recognizes Recovery Test C explicit non-final progress status without a future-result clause', () => {
  const status = 'Progress (not final): Recovery Test C workload is underway and still active — 6-technique research plus the 120-marker artifact build in flight. No final audit yet; still working.';
  assert.equal(muse.asyncProgressText(status), true);
});

