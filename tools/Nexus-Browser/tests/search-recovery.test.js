const test = require('node:test');
const assert = require('node:assert/strict');
const { createMockNode } = require('./helpers/mock-dom.js');
const sw = require('../extension/service-worker.js');
const recovery = require('../extension/content/search-recovery.js');
const vm = require('node:vm');
const fs = require('node:fs');
const { createRequire } = require('node:module');
const targetState = require('../extension/target-state.js');

test('worker reconnects once, restores the saved search tab and drops it on unrelated navigation', async () => {
  const tab = { id: 42, url: 'https://chat.deepseek.com/a/chat/example', title: 'Research', status: 'complete' };
  const data = { [targetState.KEY]: { tabId: tab.id, providerId: 'deepseek', url: tab.url } };
  const storage = {
    get: async key => ({ [key]: data[key] }),
    set: async values => Object.assign(data, values),
    remove: async key => { delete data[key]; }
  };
  const event = () => ({ addListener(fn) { this.fire = fn; } });
  const chrome = {
    runtime: { onStartup: event(), onInstalled: event(), onMessage: event(), getManifest: () => ({ version: '1.0' }) },
    tabs: { onUpdated: event(), onRemoved: event(), get: async id => id === tab.id ? tab : null,
      query: async ({ url }) => url.some(pattern => pattern.includes('chat.deepseek.com')) ? [tab] : [] }
  };
  const sockets = [], sent = [], retries = new Map(), heartbeats = new Set();
  class Socket {
    static OPEN = 1;
    static CONNECTING = 0;
    constructor() { this.readyState = Socket.CONNECTING; sockets.push(this); }
    addEventListener(type, fn) { this[type] = fn; }
    send(raw) { sent.push(JSON.parse(raw)); }
  }
  const filename = require.resolve('../extension/service-worker.js');
  let online = false, checks = 0;
  const settle = () => new Promise(resolve => setImmediate(resolve));
  vm.runInNewContext(fs.readFileSync(filename, 'utf8'), {
    module: { exports: {} }, require: createRequire(filename), chrome, URL, WebSocket: Socket,
    BrowserAiBridgeTargetState: { createStore: () => targetState.createStore(storage) },
    BrowserAiBridgeDexFinalDeliveryWiring: {
      createForServiceWorker: () => ({ onReceipt: () => false, restoreSoon() {}, flush() {} })
    },
    fetch: async () => { checks++; if (!online) throw Error('fixture offline'); return { ok: true }; },
    setTimeout(fn, delay) { retries.set(fn, delay); return fn; },
    clearTimeout: id => retries.delete(id),
    setInterval(fn) { heartbeats.add(fn); return fn; },
    clearInterval: id => heartbeats.delete(id)
  }, { filename });
  await settle();
  assert.equal(sockets.length, 0);
  assert.deepEqual([...retries.values()], [1200]);
  online = true;
  const [retry] = retries.keys();
  await Promise.all([retry(), chrome.runtime.onStartup.fire()]);
  assert.equal(checks, 2);
  assert.equal(sockets.length, 1);
  assert.equal(retries.size, 0);
  const socket = sockets[0];
  socket.readyState = Socket.OPEN;
  socket.open();
  assert.equal(heartbeats.size, 1);
  assert.deepEqual(sent.map(m => m.type), ['hello', 'extension_hello']);
  socket.message({ data: JSON.stringify({ type: 'request_tabs' }) });
  await settle();
  const target = sent.find(m => m.type === 'tabs_update').target;
  assert.equal(target.id, tab.id);
  assert.equal(target.providerId, 'deepseek');
  chrome.tabs.onUpdated.fire(tab.id, { url: 'https://example.test/' }, tab);
  await settle();
  assert.equal(data[targetState.KEY], undefined);
  assert.equal(sent.filter(m => m.type === 'target_lost').length, 1);
  socket.close();
  assert.equal(heartbeats.size, 0);
  assert.deepEqual([...retries.values()], [1200]);
});

test('Search Recovery Routing Suite', async (t) => {
  await t.test('normal get_search_results succeeds without recovery', async () => {
    const calls = [];
    const mockSend = async (msg) => {
      calls.push(msg.type);
      return { ok: true, results: [{ title: 'Page 1' }] };
    };

    const result = await sw.getSearchResultsWithCollapsedRecovery('req-1', 0, mockSend);
    assert.equal(result.ok, true);
    assert.equal(result.results.length, 1);
    assert.deepEqual(calls, ['get_search_results']);
  });

  await t.test('failed search recovers, retries, then restores collapsed state', async () => {
    const calls = [];
    const mockSend = async (msg) => {
      calls.push(msg.type);
      if (msg.type === 'get_search_results' && calls.filter((type) => type === 'get_search_results').length === 1) {
        return { ok: false, error: 'The DeepSeek search stage is no longer available in the live page DOM.' };
      }
      if (msg.type === 'recover_search_stage') {
        return { ok: true, expanded: true, restoreToken: 'token-abc-123' };
      }
      if (msg.type === 'get_search_results') {
        return { ok: true, results: [{ title: 'Recovered Page' }] };
      }
      if (msg.type === 'restore_search_stage') {
        assert.equal(msg.restoreToken, 'token-abc-123');
        return { ok: true, restored: true };
      }
      return null;
    };

    const result = await sw.getSearchResultsWithCollapsedRecovery('req-2', 0, mockSend);
    assert.equal(result.ok, true);
    assert.equal(result.results[0].title, 'Recovered Page');
    assert.deepEqual(calls, [
      'get_search_results',
      'recover_search_stage',
      'get_search_results',
      'restore_search_stage'
    ]);
  });

  await t.test('recovery failure returns the clean search error', async () => {
    const calls = [];
    const mockSend = async (msg) => {
      calls.push(msg.type);
      if (msg.type === 'get_search_results') return { ok: false, error: 'search stage is missing' };
      if (msg.type === 'recover_search_stage') return { ok: false, error: 'Could not locate Thought toggle' };
      return null;
    };

    const result = await sw.getSearchResultsWithCollapsedRecovery('req-3', 0, mockSend);
    assert.equal(result.ok, false);
    assert.equal(result.error, 'Could not locate Thought toggle');
    assert.deepEqual(calls, ['get_search_results', 'recover_search_stage']);
  });

  await t.test('restore failure does not discard successful search results', async () => {
    const calls = [];
    const mockSend = async (msg) => {
      calls.push(msg.type);
      if (msg.type === 'get_search_results' && calls.filter((type) => type === 'get_search_results').length === 1) {
        return { ok: false, error: 'unmounted' };
      }
      if (msg.type === 'recover_search_stage') return { ok: true, restoreToken: 'tok-err' };
      if (msg.type === 'get_search_results') return { ok: true, results: [{ title: 'Keep this page' }] };
      if (msg.type === 'restore_search_stage') throw new Error('Network error during restore');
      return null;
    };

    const result = await sw.getSearchResultsWithCollapsedRecovery('req-4', 0, mockSend);
    assert.equal(result.ok, true);
    assert.equal(result.results[0].title, 'Keep this page');
  });

  await t.test('searchInfo and thoughtHeadingCandidates match DeepSeek patterns', () => {
    const info = recovery.searchInfo('Found 19 web pages');
    assert.ok(info);
    assert.equal(info.count, 19);
    assert.equal(info.label, 'Found 19 web pages');

    const mockTurn = createMockNode({
      tag: 'div',
      attrs: { class: 'chat-turn' },
      children: [
        {
          tag: 'button',
          attrs: { 'aria-expanded': 'false' },
          children: ['Thought for 3 seconds']
        }
      ]
    });

    const candidates = recovery.thoughtHeadingCandidates(mockTurn);
    assert.equal(candidates.length, 1);
    assert.equal(candidates[0].textContent, 'Thought for 3 seconds');
  });
});
