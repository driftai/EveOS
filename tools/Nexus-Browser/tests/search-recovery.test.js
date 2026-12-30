const test = require('node:test');
const assert = require('node:assert/strict');
const { createMockNode } = require('./helpers/mock-dom.js');
const sw = require('../extension/service-worker.js');
const recovery = require('../extension/content/search-recovery.js');
const vm = require('node:vm');
const fs = require('node:fs');
const { createRequire } = require('node:module');
const targetState = require('../extension/target-state.js');

async function workerFixture() {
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
  async function command(msg) {
    const offset = sent.length;
    socket.message({ data: JSON.stringify(msg) });
    await settle();
    return sent.slice(offset);
  }
  return { tab, chrome, socket, command, sent, data, heartbeats, retries, settle };
}

test('worker reconnects once, restores the saved search tab and drops it on unrelated navigation', async () => {
  const { chrome, socket, tab, sent, data, heartbeats, retries, settle } = await workerFixture();
  chrome.tabs.onUpdated.fire(tab.id, { url: 'https://example.test/' }, tab);
  await settle();
  assert.equal(data[targetState.KEY], undefined);
  assert.equal(sent.filter(m => m.type === 'target_lost').length, 1);
  socket.close();
  assert.equal(heartbeats.size, 0);
  assert.deepEqual([...retries.values()], [1200]);
});

async function providerFixture() {
  const fixture = await workerFixture();
  const { tab, chrome } = fixture;
  const { ADAPTER_REVISION } = require('../extension/provider-adapter-freshness.js');
  const groups = sw.getProvider('deepseek').groups;
  const messages = [], responses = {}, reloads = [];
  Object.assign(tab, { windowId: 7, active: true, autoDiscardable: false });
  chrome.windows = { get: async () => ({ state: 'normal' }) };
  chrome.permissions = { contains: async () => true };
  const query = chrome.tabs.query;
  chrome.tabs.query = options => options.active ? [tab] : query(options);
  chrome.tabs.reload = async (...args) => reloads.push(args);
  chrome.tabs.sendMessage = async (id, msg) => {
    messages.push({ id, ...msg });
    if (responses[msg.type]) return responses[msg.type](msg);
    if (msg.type === 'provider_adapter_revision_ping') {
      return { ok: true, adapter: 'provider-adapter-revision', revision: ADAPTER_REVISION };
    }
    if (msg.type === 'provider_health_snapshot') return { ok: true, health: { state: 'ready' } };
    const group = groups.find(g => g.pingType === msg.type);
    if (!group) throw Error('Unexpected tab command ' + msg.type);
    return { ok: true, adapter: group.expectedAdapter };
  };
  return { ...fixture, messages, responses, reloads, ADAPTER_REVISION };
}

test('worker checks target origin and permission before saving a new selection and forgets closed tabs', async () => {
  const { command, chrome, tab, data, sent, messages, reloads } = await providerFixture();
  await chrome.tabs.onRemoved.fire(99);
  assert.equal(data[targetState.KEY].tabId, tab.id);
  await chrome.tabs.onRemoved.fire(tab.id);
  assert.equal(data[targetState.KEY], undefined);
  assert.equal(sent.filter(m => m.type === 'target_lost').length, 1);
  const select = { type: 'select_target', tabId: tab.id, providerId: 'deepseek', requestId: 'choose' };
  const [wrong] = await command({ ...select, providerId: 'chatgpt' });
  assert.match(wrong.message, /does not match/);
  chrome.permissions.contains = async () => false;
  const [denied] = await command(select);
  assert.equal(denied.code, 'HOST_ACCESS_REQUIRED');
  assert.equal(data[targetState.KEY], undefined);
  assert.equal(messages.length, 0);
  chrome.permissions.contains = async () => true;
  const [selected] = await command(select);
  assert.equal(selected.type, 'target_selected');
  assert.deepEqual([selected.requestId, selected.target.id, selected.target.providerId], ['choose', tab.id, 'deepseek']);
  const { savedAt, ...stored } = data[targetState.KEY];
  assert.ok(Number.isSafeInteger(savedAt) && savedAt > 0);
  assert.deepEqual(stored, { tabId: tab.id, providerId: 'deepseek', url: tab.url });
  assert.deepEqual(reloads, []);
});

test('worker routes a collapsed search through the selected tab and invalidates readiness on navigation', async () => {
  const { command, chrome, tab, messages, responses, ADAPTER_REVISION } = await providerFixture();
  let expanded = false;
  responses.get_search_results = () => expanded
    ? { ok: true, label: 'Sources', expectedCount: 1, results: [{ title: 'Report' }] } : { ok: false };
  responses.recover_search_stage = () => { expanded = true; return { ok: true, restoreToken: 'restore-7' }; };
  responses.restore_search_stage = () => ({ ok: true });
  const [search] = await command({ type: 'request_search_results', requestId: 'search', searchIndex: '2' });
  assert.deepEqual(search, { type: 'search_results_result', requestId: 'search', searchIndex: 2, providerId: 'deepseek',
    providerName: 'DeepSeek', ok: true, label: 'Sources', expectedCount: 1, results: [{ title: 'Report' }], error: null });
  assert.deepEqual(messages.slice(-4), [
    { id: tab.id, type: 'get_search_results', requestId: 'search', searchIndex: 2 },
    { id: tab.id, type: 'recover_search_stage', requestId: 'search', searchIndex: 2 },
    { id: tab.id, type: 'get_search_results', requestId: 'search', searchIndex: 2 },
    { id: tab.id, type: 'restore_search_stage', restoreToken: 'restore-7' }
  ]);
  const probes = () => messages.filter(m => m.type === 'provider_adapter_revision_ping').length;
  assert.equal(probes(), 1);
  chrome.tabs.onUpdated.fire(tab.id, { status: 'loading' }, tab);
  responses.capture_latest = () => ({ text: 'draft', isGenerating: true, observedAt: 321 });
  const capture = { type: 'capture_latest', requestId: 'snapshot', originalTurnRequestId: 'turn', expectedPrompt: 'fixture' };
  const [answer] = await command(capture);
  assert.deepEqual(messages.at(-1), { id: tab.id, ...capture });
  assert.equal(probes(), 2);
  assert.deepEqual([answer.type, answer.text, answer.isGenerating, answer.generationState, answer.observedAt,
    answer.adapterRevision, answer.tabId], ['capture_result', 'draft', true, 'active', 321, ADAPTER_REVISION, tab.id]);
});

test('worker withholds acceptance on a provider block or uncommitted proof and accepts a committed reply once', async t => {
  const { command, messages, responses, tab } = await providerFixture();
  t.after(() => require('../extension/provider-health-state.js').forget(tab.id));
  const send = requestId => command({ type: 'send_prompt', text: 'offline fixture', requestId });
  responses.provider_health_snapshot = () => ({ ok: true, health: { state: 'rate_limited' } });
  const blocked = await send('blocked');
  assert.deepEqual(blocked.map(m => m.code), ['PROVIDER_RATE_LIMITED']);
  assert.equal(messages.some(m => m.type === 'send_prompt'), false);
  delete responses.provider_health_snapshot;
  responses.send_prompt = () => ({ ok: true, deliveryProof: { committed: false } });
  const refused = await send('no-proof');
  assert.deepEqual(refused.map(m => m.code), ['PROMPT_DELIVERY_UNCOMMITTED']);
  responses.send_prompt = () => ({ ok: true, deliveryProof: { committed: true }, submissionMode: 'fixture' });
  const accepted = await send('ok');
  assert.deepEqual(accepted.map(m => [m.type, m.requestId, m.tabId, m.providerId, m.submissionMode, m.deliveryProof.committed]),
    [['prompt_accepted', 'ok', tab.id, 'deepseek', 'fixture', true]]);
  assert.deepEqual(messages.filter(m => m.type === 'send_prompt').map(m => m.requestId), ['no-proof', 'ok']);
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

test('content recovery tracks only new results, restores the matching remounted heading once and releases observers', async () => {
  const root = createMockNode({ tag: 'main' });
  const toggled = [], gestures = [], timers = new Map();
  let now = 1000, onMessage, sample, disconnected = 0;
  const schedule = (fn, delay) => {
    if (delay < 400) { now += delay; fn(); return; }
    timers.set(fn, delay);
    return fn;
  };
  const filename = require.resolve('../extension/content/search-recovery.js');
  vm.runInNewContext(fs.readFileSync(filename, 'utf8'), {
    chrome: { runtime: { onMessage: { addListener(fn) { onMessage = fn; } } } },
    document: root, window: {}, Node: { DOCUMENT_POSITION_FOLLOWING: 4, DOCUMENT_POSITION_PRECEDING: 2 },
    MouseEvent: class { constructor(type) { this.type = type; } },
    MutationObserver: class {
      constructor(fn) { sample = fn; }
      observe(target) { assert.equal(target, root.body); }
      disconnect() { disconnected++; }
    },
    setTimeout: schedule, setInterval: schedule, clearTimeout: id => timers.delete(id),
    clearInterval: id => timers.delete(id), Date: { now: () => now }
  }, { filename });
  root.body = root;
  const message = { requestId: 'turn-1' };
  const invoke = (type, extra) => new Promise(resolve => {
    assert.equal(onMessage({ ...message, ...extra, type }, {}, resolve), true);
  });
  const mount = (index, count, expanded) => {
    const turn = root.appendChild(createMockNode({ tag: 'section' }));
    const node = (tag, text, order) => {
      const el = createMockNode({ tag, children: [text] });
      el.order = order;
      el.compareDocumentPosition = other => el.order < other.order ? 4 : 2;
      el.closest = () => turn;
      return el;
    };
    const heading = turn.appendChild(node('button', 'Thought for ' + index + ' seconds', index * 2));
    const marker = node('p', 'Found ' + count + ' web pages', index * 2 + 1);
    const display = open => {
      heading.setAttribute('aria-expanded', String(open));
      if (open && count) turn.appendChild(marker); else marker.remove();
    };
    heading.dispatchEvent = event => gestures.push([index, event.type]);
    heading.click = () => {
      gestures.push([index, 'click']);
      toggled.push(index);
      display(heading.getAttribute('aria-expanded') !== 'true');
    };
    display(expanded);
    return { turn, display };
  };
  mount(1, 7, true);
  onMessage({ ...message, type: 'send_prompt' });
  assert.deepEqual([...timers.values()], [400, 300000]);
  const current = mount(2, 7, true);
  sample();
  onMessage({ ...message, type: 'activity_stop' });
  assert.equal(disconnected, 1);
  assert.equal(timers.size, 0);
  assert.equal((await invoke('recover_search_stage')).strategy, 'live-marker');
  current.display(false);
  const other = mount(3, 7, true);
  const result = await invoke('recover_search_stage');
  assert.equal(result.strategy, 'thought-heading');
  assert.equal(result.expanded, true);
  assert.ok(result.restoreToken);
  assert.deepEqual(toggled, [2]);
  current.turn.remove();
  const replacement = mount(2, 7, true);
  assert.equal((await invoke('recover_search_stage')).strategy, 'remounted-marker');
  assert.equal((await invoke('restore_search_stage', result)).restored, true);
  assert.equal((await invoke('restore_search_stage', result)).restored, false);
  assert.deepEqual(toggled, [2, 2]);
  assert.ok(other.turn.contains(other.turn.querySelector('p')));
  replacement.turn.remove();
  mount(4, 0, false);
  const missing = await invoke('recover_search_stage', { requestId: 'no-marker' });
  assert.equal(missing.ok, false);
  assert.match(missing.error, /did not reappear/);
  assert.deepEqual(toggled, [2, 2, 4, 4]);
  assert.deepEqual(gestures, toggled.flatMap(index =>
    ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click'].map(type => [index, type])));
});

test('search results UI only settles the currently open request and exact search stage', () => {
  function element(tag) {
    return { tag, children: [], dataset: {}, listeners: {}, hidden: false, textContent: '',
      setAttribute(key, value) { this[key] = value; },
      append(...nodes) { this.children.push(...nodes); },
      replaceChildren(...nodes) { this.children = nodes; },
      addEventListener(type, handler) { this.listeners[type] = handler; }
    };
  }
  const body = element('body'), context = { globalThis: {}, URL, document: { body, createElement: element } };
  const filename = require('node:path').join(__dirname, '..', 'public', 'search-results.js');
  vm.runInNewContext(fs.readFileSync(filename, 'utf8'), context, { filename });
  const ui = context.globalThis.BrowserAiBridgeSearchResultsUi;
  const response = (requestId, searchIndex, title) => ({ requestId, searchIndex, ok: true,
    expectedCount: 2, results: [{ title, domain: 'example.test', href: 'https://example.test/a', snippet: 'Summary' }] });
  ui.render(response('unrequested', 0, 'Unrequested'));
  assert.equal(body.children.length, 0, 'unsolicited response cannot open the modal');
  ui.showLoading('r1', 1, { label: 'First stage', count: 2 });
  const backdrop = body.children[0], dialog = backdrop.children[0], header = dialog.children[0];
  const heading = header.children[0].children[1], meta = header.children[0].children[2], content = dialog.children[1];
  assert.equal(ui.isOpenForRequest('r1'), true);
  ui.render(response('r1', 1, 'First page'));
  assert.equal(meta.textContent, '1 of 2 pages captured');
  assert.equal(content.children[0].children[1].textContent, 'First page');
  assert.equal(content.children[0].children[1].href, 'https://example.test/a');
  ui.showLoading('r1', 2, { label: 'Second stage' });
  ui.render(response('r1', 1, 'Late first page'));
  ui.render(response('r2', 2, 'Foreign response'));
  assert.equal(heading.textContent, 'Second stage');
  assert.equal(content.children[0].className, 'search-results-loading');
  ui.render(response('r1', 2, 'Second page'));
  assert.equal(content.children[0].children[1].textContent, 'Second page');
  header.children[1].listeners.click();
  assert.equal(backdrop.hidden, true);
  ui.render(response('r1', 2, 'After dismiss'));
  assert.equal(backdrop.hidden, true, 'late response cannot reopen dismissed modal');
  ui.showLoading('r3', 0, { label: 'New request' });
  ui.render({ requestId: 'r3', searchIndex: 0, ok: false, error: 'Synthetic failure' });
  assert.equal(content.children[0].textContent, 'Synthetic failure');
  ui.showLoading('r4', 0, { label: 'Link validation' });
  ui.render({ requestId: 'r4', searchIndex: 0, ok: true, results: [
    { title: 'Unusable result', href: 'javascript:unwanted()' },
    { title: 'Relative result', href: '/not-local' }
  ] });
  assert.ok(content.children.every(card => card.children[0].tag === 'div'));
  assert.equal(content.children[0].children[0].textContent, 'Unusable result');
  ui.close();
  assert.equal(ui.isOpenForRequest('r4'), false);
});
