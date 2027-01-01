'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function makeElement(tag, attrs = {}, opts = {}) {
  const listeners = new Map();
  const children = opts.children || [];
  const el = {
    tagName: tag.toUpperCase(),
    className: attrs.class || '',
    disabled: Boolean(opts.disabled),
    isContentEditable: Boolean(opts.contentEditable),
    value: opts.value || '',
    textContent: opts.textContent || '',
    innerText: opts.innerText || '',
    parentElement: opts.parentElement || null,
    _attrs: { ...attrs },
    _clicked: 0,
    _focused: 0,
    _events: [],
    getAttribute: (k) => (k in el._attrs ? el._attrs[k] : null),
    setAttribute: (k, v) => { el._attrs[k] = String(v); },
    getBoundingClientRect: () => opts.rect || { width: 320, height: 48 },
    matches: (sel) => Boolean(opts.matches?.includes(sel)),
    closest: (sel) => opts.closest?.[sel] || null,
    contains: (node) => node === el || children.includes(node),
    querySelectorAll: (sel) => opts.queryAll?.[sel] || [],
    focus: () => { el._focused += 1; },
    click: () => { el._clicked += 1; opts.onClick?.(); },
    dispatchEvent: (ev) => { el._events.push(ev); opts.onDispatch?.(ev); return true; },
    addEventListener: (ev, fn) => {
      if (!listeners.has(ev)) listeners.set(ev, []);
      listeners.get(ev).push(fn);
    },
    emit: (ev, payload) => { for (const fn of listeners.get(ev) || []) fn(payload); },
  };
  return el;
}

test('Nexus Hark input helper scores composers/send buttons, sets text, and tracks trusted human submissions', () => {
  const hidden = makeElement('textarea', { placeholder: 'message' }, { rect: { width: 0, height: 0 }, matches: ['textarea'] });
  const search = makeElement('textarea', { placeholder: 'search chats' }, { matches: ['textarea'] });
  const form = makeElement('form');
  const sendBtn = makeElement('button', { 'aria-label': 'Send message', 'data-testid': 'send-btn', type: 'submit' });
  const stopBtn = makeElement('button', { 'aria-label': 'Stop generating' });
  const micBtn = makeElement('button', { 'aria-label': 'Microphone' });
  form._attrs = {};
  form.querySelectorAll = (sel) => (sel.includes('send') || sel.includes('submit') ? [stopBtn, micBtn, sendBtn] : []);
  form.contains = (n) => [sendBtn, stopBtn, micBtn, composer].includes(n);

  const composer = makeElement('textarea', { placeholder: 'Ask a message', 'data-testid': 'prompt-textarea' }, {
    matches: ['textarea'],
    closest: { form },
  });
  composer._valueTracker = { cleared: false, setValue(v) { this.cleared = v === ''; } };
  const editable = makeElement('div', { role: 'textbox', 'contenteditable': 'true' }, {
    contentEditable: true,
    matches: ['[contenteditable="true"][role="textbox"]'],
  });
  const docListeners = new Map();
  const doc = {
    querySelectorAll: (sel) => (sel.includes('textarea') ? [hidden, search, composer] : []),
    createRange: () => ({ selectNodeContents() {} }),
    execCommand: () => false,
    addEventListener: (ev, fn) => docListeners.set(ev, fn),
  };
  const sandbox = {
    globalThis: {},
    module: { exports: {} },
    document: doc,
    getComputedStyle: () => ({ display: 'block', visibility: 'visible', opacity: '1' }),
    getSelection: () => ({ removeAllRanges() {}, addRange() {} }),
    Event: class Event { constructor(t, o) { this.type = t; this.opts = o; } },
    InputEvent: class InputEvent { constructor(t, o) { this.type = t; this.opts = o; } },
    Date, Math, Set, Map, Array, String, Number, Boolean, Object, RegExp, Error,
  };
  sandbox.globalThis = sandbox;
  const full = path.join(ROOT, 'tools/Nexus-Browser/extension/content/hark-input.js');
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(full, 'utf8'), sandbox, { filename: full });
  const api = sandbox.module.exports;

  assert.equal(api.findComposer(), composer);
  assert.equal(api.findSendControl(composer), sendBtn);

  api.setComposerText(composer, 'Hello   Hark');
  assert.equal(composer.value, 'Hello   Hark');
  assert.equal(composer._valueTracker.cleared, true);
  assert.equal(api.composerContainsText(composer, 'hello   hark'), false);
  assert.equal(api.composerContainsText(composer, 'Hello Hark'), true);

  api.setComposerText(editable, 'Editable text');
  assert.equal(editable.textContent, 'Editable text');
  assert.throws(() => api.setComposerText(null, 'x'), /missing/);
  assert.throws(() => api.setComposerText(makeElement('div'), 'x'), /Unsupported/);

  // Trusted submission tracking + TTL/cap eviction.
  assert.equal(api.recordTrustedSubmission({ isTrusted: false, type: 'keydown', key: 'Enter', target: composer }), false);
  assert.equal(api.recordTrustedSubmission({ isTrusted: true, type: 'keydown', key: 'Enter', shiftKey: true, target: composer }), false);
  assert.equal(api.recordTrustedSubmission({ isTrusted: true, type: 'keydown', key: 'Enter', target: composer, at: 1000 }, { composer, at: 1000 }), true);
  assert.equal(api.wasHumanSubmittedText('Hello Hark', 1500), true);
  assert.equal(api.wasHumanSubmittedText('Hello Hark', 1000 + 6 * 60 * 1000), false); // expired

  composer.value = 'Click send';
  assert.equal(api.recordTrustedSubmission({ isTrusted: true, type: 'click', target: sendBtn }, { composer, sendControl: sendBtn, at: 2000 }), true);
  assert.equal(api.wasHumanSubmittedText('Click send', 2100), true);

  composer.value = 'Form submit';
  assert.equal(api.recordTrustedSubmission({ isTrusted: true, type: 'submit', target: form }, { composer, at: 2200 }), true);
  assert.equal(api.wasHumanSubmittedText('Form submit', 2300), true);

  assert.ok(docListeners.has('keydown') && docListeners.has('click') && docListeners.has('submit'));
  assert.equal(api.installHumanSubmissionTracking(doc), false); // already installed on load
  for (let i = 0; i < 40; i += 1) api.rememberHumanSubmission(`msg-${i}`, 3000 + i);
  assert.equal(api.wasHumanSubmittedText('msg-0', 3050), false);
  assert.equal(api.wasHumanSubmittedText('msg-39', 3050), true);
});

test('Nexus Hark content adapter strips prompt echoes, streams partials/finals, and submits exact-once', async () => {
  let fakeNow = 50_000;
  let generating = true;
  let assistantText = '';
  let assistantCount = 0;
  const sentMessages = [];
  const intervals = [];
  let composerTextVal = '';
  let sendBtnAvailable = true;
  let clearOnClick = true;

  const sendBtn = { clicks: 0, click() { this.clicks += 1; if (clearOnClick) composerTextVal = ''; } };
  const composer = { focused: 0, focus() { this.focused += 1; } };
  const fakeInput = {
    findComposer: () => composer,
    setComposerText: (_, txt) => { composerTextVal = txt; },
    composerContainsText: (_, txt) => composerTextVal.includes(txt),
    findSendControl: () => (sendBtnAvailable ? sendBtn : null),
    generationLooksActive: () => generating,
  };
  const fakeAnswer = {
    assistantNodes: () => Array.from({ length: assistantCount }, (_, i) => ({ i })),
    getTurnAssistantText: () => assistantText,
  };
  const fakeHelpers = {
    waitUntil: async (fn) => fn(),
    dispatchComposerEnter: () => { composerTextVal = ''; },
    attachStandardBridgeListener: () => {},
  };

  let observerCallback = null;
  const sandbox = {
    globalThis: {},
    module: { exports: {} },
    BrowserAiBridgeHarkInput: fakeInput,
    BrowserAiBridgeHarkAnswer: fakeAnswer,
    BrowserAiBridgeProviderContentHelpers: fakeHelpers,
    document: { body: {} },
    chrome: { runtime: { sendMessage: (msg) => sentMessages.push(msg) } },
    MutationObserver: class MutationObserver {
      constructor(cb) { observerCallback = cb; }
      observe() {}
      disconnect() {}
    },
    setInterval: (fn) => { intervals.push(fn); return intervals.length; },
    clearInterval: () => {},
    Date: { now: () => fakeNow },
    Map, Array, String, Number, Boolean, Object, RegExp, Error, Promise,
  };
  sandbox.globalThis = sandbox;
  const full = path.join(ROOT, 'tools/Nexus-Browser/extension/content/hark.js');
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(full, 'utf8'), sandbox, { filename: full });
  const hark = sandbox.module.exports;

  assert.equal(hark.stripPromptEcho('Build it — Sure thing!', 'Build it'), 'Sure thing!');
  assert.equal(hark.stripPromptEcho('Unrelated answer', 'Build it'), 'Unrelated answer');

  // Exact-once submit via send button + streaming response lifecycle -> partial -> final.
  await hark.submitPrompt('req-1', 'Build it', { qualification: { exactOnce: true } });
  assert.equal(sendBtn.clicks, 1);

  assistantCount = 1;
  assistantText = 'Build it: Working on it';
  observerCallback();
  assert.ok(sentMessages.some((m) => m.type === 'response_activity' && m.isGenerating === true));
  assert.ok(sentMessages.some((m) => m.type === 'response_partial' && m.text === 'Working on it'));

  generating = false;
  fakeNow += 500;
  observerCallback();
  assert.ok(sentMessages.some((m) => m.type === 'response_activity' && m.isGenerating === false));

  fakeNow += 2000;
  observerCallback();
  assert.ok(sentMessages.some((m) => m.type === 'response_final' && m.text === 'Working on it'));

  // Exact-once failure when send click fails to depart text.
  clearOnClick = false;
  await assert.rejects(() => hark.submitPrompt('req-2', 'Stuck', { qualification: { exactOnce: true } }), /not committed/);

  // Enter fallback when send button is absent.
  sendBtnAvailable = false;
  await hark.submitPrompt('req-3', 'Via Enter', { qualification: { exactOnce: true } });
  hark.stopStaleWatchers();
});

test('WatchFusion sync-center qualifies sustained player/source progression, group alignment, and peer cards', () => {
  let fakeNow = 20_000;
  const makeNode = (tag = 'div') => {
    const attrs = {}, listeners = {};
    const node = {
      tagName: tag.toUpperCase(), hidden: false, open: true, value: '', valueAsNumber: 0,
      className: '', textContent: '', children: [],
      setAttribute: (k, v) => { attrs[k] = String(v); },
      getAttribute: (k) => attrs[k] ?? null,
      append: (...items) => node.children.push(...items),
      replaceChildren: (...items) => { node.children = [...items]; },
      addEventListener: (ev, fn) => { listeners[ev] = fn; },
      emit: (ev) => listeners[ev]?.(),
    };
    return node;
  };
  const nodes = {
    watchSyncCenter: makeNode('details'),
    syncCenterMore: makeNode('details'),
    devicePlaybackTiming: makeNode('details'),
    presentationPanel: makeNode('details'),
    deviceTimingSlider: makeNode('input'),
    deviceTimingInput: makeNode('input'),
  };
  const win = {
    watchFusionPlayout: {
      status: () => ({ source: 'live', reference: 'linked-tab', authorityBuffering: false, uncertaintyMs: 40, sourceReferenceAt: fakeNow - 200 }),
      sourceErrorMs: (peer) => peer.positionMs - peer.roomPositionMs,
    },
    watchFusionLinkedTab: {
      active: () => true,
      metadata: () => ({ paused: false, ended: false, sampledAt: fakeNow - 50, currentTime: fakeNow / 1000, rate: 1, tabMuted: true }),
    },
    WatchFusionPrecisionPolicy: {
      comparisonPosition: (p) => p.positionMs - p.roomPositionMs,
      label: ({ errorMs }) => (errorMs !== null && errorMs <= 50 ? 'Locked' : 'Offset'),
    },
    WatchFusionFullscreenObservation: { label: () => 'Windowed' },
    watchFusionSyncDiagnostics: () => ({ arbiter: { seeks: 2 } }),
  };
  const state = { hostId: 'm1', presentationEpoch: 1, playoutSegment: 1, linkedSourceActive: true, source: { videoId: 'v1' }, playback: { paused: false, rate: 1 } };
  const sandbox = {
    window: win,
    document: { activeElement: null, createElement: (t) => makeNode(t) },
    $: (id) => nodes[id],
    state,
    session: { publicId: 'm1' },
    isHost: () => true,
    estimatedServerNow: () => fakeNow,
    Date: { now: () => fakeNow },
    Map, Set, Array, String, Number, Boolean, Math, Object, JSON, RegExp, Infinity, NaN,
  };
  const full = path.join(ROOT, 'tools/WatchFusion/public/client/sync-center.js');
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(full, 'utf8'), sandbox, { filename: full });

  const sc = win.watchFusionSyncCenter;
  sc.setVisible(false);
  assert.equal(nodes.watchSyncCenter.hidden, true);
  assert.equal(nodes.watchSyncCenter.open, false);
  sc.renderOffset(25, '+25 ms');
  assert.equal(nodes.deviceTimingSlider.value, '25');
  assert.equal(nodes.deviceTimingInput.value, '25');

  let staged = null;
  sc.bindOffset((v) => { staged = v; }, () => 30);
  nodes.deviceTimingInput.valueAsNumber = 35;
  nodes.deviceTimingInput.emit('input');
  assert.equal(staged, 35);
  nodes.deviceTimingInput.emit('blur');
  assert.equal(nodes.deviceTimingInput.value, '30');

  // Verify sustained progression across 4 ticks qualifies both peers and aligns the group.
  const list = makeNode('ul');
  const members = [{ id: 'm1', name: 'Host' }, { id: 'm2', name: 'Guest' }];
  const makePeer = (id, pos) => ({
    member: id, ready: true, playing: true, buffering: false, correcting: false, rate: 1,
    sampledAt: fakeNow, positionMs: pos, roomPositionMs: pos - 10, targetPositionMs: pos - 10,
    rttMs: 14, sourceAgeMs: 45, adjustmentMs: 5, corrections: 1, videoFrameOffsetMs: 3,
    timingReference: 'linked-tab', hostCorrection: 'none', recentCorrection: 'steady',
    hostRecovery: { outcome: 'no-healthy-peer-witness', hostErrorMs: 10, peerCount: 1 },
    sensor: { clockState: 'bounded', clockBoundMs: 15, heldMs: 0, timelineState: 'advancing', audibleOutput: 'player' },
  });
  for (let i = 0; i < 8; i += 1) {
    fakeNow += 600;
    sc.renderPeers(list, [makePeer('m1', 10000 + i * 600), makePeer('m2', 10012 + i * 600)], members);
  }
  assert.equal(list.children.length, 2);
  const renderedText = JSON.stringify(list.children);
  assert.match(renderedText, /Player timelines aligned/);
  assert.match(renderedText, /Native tab mute confirmed/);

  // Non-qualified / stalled / host-inactive peer classification branches.
  assert.match(sc.classifyPeer({ member: 'm1', playing: false, ready: true }, 0), /Host player inactive/);
  assert.match(sc.classifyPeer({ member: 'm2', playing: true, ready: true, sampledAt: fakeNow, sensor: { clockState: 'thin' } }, 0, { state: 'advancing', qualified: true }), /thin-clock/);
  assert.match(sc.classifyPeer({ member: 'm2', playing: true, ready: true }, 0, { state: 'stalled', qualified: false }), /Decoder stalled/);
});
