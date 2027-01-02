'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function runInVm(relPath, sandbox) {
  const absPath = path.join(ROOT, relPath);
  const code = fs.readFileSync(absPath, 'utf8');
  const ctx = vm.createContext(sandbox);
  vm.runInContext(code, ctx, { filename: absPath });
  return ctx;
}

test('monitor_checker_loader loads monitor scripts strictly sequentially and reports errors', () => {
  const appended = [];
  const logs = [];
  const errors = [];
  const document = {
    createElement(tag) {
      assert.equal(tag, 'script');
      return { tag, src: '', onload: null, onerror: null };
    },
    body: {
      appendChild(el) {
        appended.push(el);
      },
    },
  };
  runInVm('server/server_monitor_files/js/monitor_checker_modules/monitor_checker_loader.js', {
    document,
    console: {
      log: (...args) => logs.push(args.join(' ')),
      error: (...args) => errors.push(args.join(' ')),
    },
  });

  assert.equal(appended.length, 1);
  assert.match(appended[0].src, /^server_monitor_files\/js\/monitor_checker_modules\/monitor_status_check\.js\?v=/);

  // Firing onload advances to module 2
  appended[0].onload();
  assert.equal(appended.length, 2);
  assert.match(appended[1].src, /^server_monitor_files\/js\/monitor_checker_modules\/monitor_server_actions\.js\?v=/);

  // Error callback reports failure without loading a third script
  appended[1].onerror(new Error('network-fail'));
  assert.equal(errors.length, 1);
  assert.match(errors[0], /Failed to load monitor_server_actions\.js/);

  // Completing second script logs completion
  appended[1].onload();
  assert.ok(logs.some((line) => line.includes('All Monitor Checker modules loaded.')));
});

test('previousChatEditor handles confirmation fallback, clearing, inline editing, and saving', async () => {
  const notices = [];
  const messages = [
    { contentEditable: false, style: { border: '', padding: '' } },
    { contentEditable: false, style: { border: '', padding: '' } },
  ];
  const controlButtons = [];
  const controls = {
    get firstChild() {
      return controlButtons[0] || null;
    },
    insertBefore(btn) {
      btn.remove = () => {
        const idx = controlButtons.indexOf(btn);
        if (idx >= 0) controlButtons.splice(idx, 1);
      };
      controlButtons.unshift(btn);
    },
  };
  const content = {
    innerHTML: '<div class="chat-message">Old chat</div>',
    getElementsByClassName(cls) {
      assert.equal(cls, 'chat-message');
      return messages;
    },
    querySelector(sel) {
      if (sel === '.previous-chat-controls') return controls;
      if (sel === '.previous-chat-controls button:first-child') return controlButtons[0] || null;
      return null;
    },
  };
  const windowObj = {};
  const ctx = runInVm(
    'js/modules/gemini/comm/past_chats/previous_chat_display_management/previousChatEditor.js',
    {
      window: windowObj,
      document: {
        getElementById(id) {
          assert.equal(id, 'previousConversationContent');
          return content;
        },
        createElement(tag) {
          assert.equal(tag, 'button');
          return { tag, className: '', style: {}, innerHTML: '', onclick: null };
        },
      },
      displayMessage: (msg, isError) => notices.push({ msg, isError: Boolean(isError) }),
      Array,
      Promise,
    },
  );

  // Fallback when neither confirm helper exists
  assert.equal(await ctx.confirmPreviousChatAction('Confirm?'), false);
  assert.equal(notices.at(-1).isError, true);

  // Fallback to showConfirm when showConfirmWithTitle missing
  let showConfirmCalls = 0;
  windowObj.showConfirm = async (msg) => {
    showConfirmCalls += 1;
    assert.match(msg, /Clear/);
    return false;
  };
  await ctx.clearPreviousChat();
  assert.equal(showConfirmCalls, 1);
  assert.notEqual(content.innerHTML, '');

  // Prefer showConfirmWithTitle and clear HTML when confirmed
  windowObj.showConfirmWithTitle = async (title, msg, opts) => {
    assert.equal(title, 'Gemini Previous Chat');
    assert.equal(opts.confirmText, 'Clear');
    return true;
  };
  await ctx.clearPreviousChat();
  assert.equal(content.innerHTML, '');
  assert.match(notices.at(-1).msg, /cleared/i);

  // Edit makes messages editable and adds Save button; clicking saves and removes button
  ctx.editPreviousChat();
  assert.equal(messages[0].contentEditable, true);
  assert.equal(messages[1].style.padding, '15px');
  assert.equal(controlButtons.length, 1);
  assert.match(controlButtons[0].innerHTML, /save/);

  controlButtons[0].onclick();
  assert.equal(messages[0].contentEditable, false);
  assert.equal(messages[0].style.border, '');
  assert.equal(messages[1].style.padding, '12px 16px');
  assert.equal(controlButtons.length, 0);
  assert.match(notices.at(-1).msg, /edits saved/i);
});

test('WatchFusion browser-extension offscreen manages peer lifecycle, metadata, controls, and terminal status', async () => {
  let listener = null;
  const sent = [];
  const createdPeers = [];
  class FakePeer {
    constructor(opts) {
      if (opts.id === 'boom') throw new Error('peer-init-failed');
      this.opts = opts;
      this.closed = false;
      this.stopped = false;
      this.metadatas = [];
      createdPeers.push(this);
    }
    metadata(m) {
      this.metadatas.push(m);
    }
    stop() {
      this.stopped = true;
      this.closed = true;
    }
  }

  runInVm('tools/WatchFusion/browser-extension/offscreen.js', {
    WatchFusionLivePeer: FakePeer,
    chrome: {
      runtime: {
        id: 'ext-1',
        sendMessage: (msg) => {
          sent.push(msg);
          return Promise.resolve();
        },
        onMessage: {
          addListener: (fn) => {
            listener = fn;
          },
        },
      },
    },
    Promise,
  });

  const dispatch = (msg, senderId = 'ext-1') =>
    new Promise((resolve) => {
      const keptOpen = listener(msg, { id: senderId }, resolve);
      if (!keptOpen) resolve(undefined);
    });

  // Wrong target or sender is ignored
  assert.equal(await dispatch({ to: 'worker', type: 'status' }), undefined);
  assert.equal(await dispatch({ to: 'offscreen', type: 'status' }, 'other-ext'), undefined);

  // Initial status unlinked
  assert.deepEqual(JSON.parse(JSON.stringify(await dispatch({ to: 'offscreen', type: 'status' }))), {
    linked: false,
    relayVideoMode: 'state-only',
    captureSettings: null,
    diagnostics: [],
  });

  // Unknown message returns ok:false
  assert.deepEqual({ ...(await dispatch({ to: 'offscreen', type: 'noop' })) }, { ok: false });

  // Start creates peer, notifies popup, relays metadata/control/terminal status
  const started = await dispatch({
    to: 'offscreen',
    type: 'start',
    base: 'http://127.0.0.1:4100',
    id: 'room-1',
    token: 'tok',
    initialMetadata: { title: 'Track A' },
  });
  assert.equal(started.ok, true);
  assert.equal(createdPeers.length, 1);
  assert.equal((await dispatch({ to: 'offscreen', type: 'status' })).linked, true);

  createdPeers[0].opts.onReady();
  assert.deepEqual({ ...createdPeers[0].metadatas[0] }, { title: 'Track A' });

  const sampleRes = await dispatch({ to: 'offscreen', type: 'sample', metadata: { title: 'Track B' } });
  assert.equal(sampleRes.ok, true);
  assert.deepEqual({ ...createdPeers[0].metadatas[1] }, { title: 'Track B' });

  createdPeers[0].opts.onControl('seek', 42);
  createdPeers[0].opts.onStatus('connected'); // non-terminal ignored
  createdPeers[0].opts.onStatus('replaced by another tab'); // terminal emits source-ended
  assert.ok(sent.some((m) => m.to === 'worker' && m.type === 'control' && m.action === 'seek' && m.value === 42));
  assert.equal(sent.filter((m) => m.to === 'worker' && m.type === 'source-ended').length, 1);

  // Constructor failure replies with error
  const failed = await dispatch({ to: 'offscreen', type: 'start', id: 'boom' });
  assert.equal(failed.error, 'peer-init-failed');
  assert.equal(createdPeers[0].stopped, true);

  // Explicit stop clears peer and notifies popup
  const stopped = await dispatch({ to: 'offscreen', type: 'stop' });
  assert.equal(stopped.ok, true);
  assert.equal((await dispatch({ to: 'offscreen', type: 'status' })).linked, false);
});

test('WatchFusion acoustic-microphone worklet captures 5000ms RMS envelope and posts transferable buffer', () => {
  const registered = {};
  class BaseProcessor {
    constructor() {
      this.posted = [];
      this.port = {
        onmessage: null,
        postMessage: (msg, transfer) => this.posted.push({ msg, transfer }),
      };
    }
  }
  const sandbox = {
    AudioWorkletProcessor: BaseProcessor,
    registerProcessor: (name, Ctor) => {
      registered[name] = Ctor;
    },
    currentFrame: 4000,
    sampleRate: 2000,
    Float32Array,
    Math,
  };
  runInVm('tools/WatchFusion/public/client/acoustic-microphone.worklet.js', sandbox);
  const WorkletCtor = registered['watchfusion-microphone'];
  assert.equal(typeof WorkletCtor, 'function');

  const proc = new WorkletCtor();
  // Idle returns true without emitting
  assert.equal(proc.process([[new Float32Array([0.5, 0.5])]]), true);
  assert.equal(proc.posted.length, 0);

  // Ignore unknown message, then arm recording
  proc.port.onmessage({ data: 'ignore' });
  assert.equal(proc.buffer, undefined);
  proc.port.onmessage({ data: 'record' });
  const initialBuf = proc.buffer;
  // Duplicate 'record' while recording must not reset buffer
  proc.port.onmessage({ data: 'record' });
  assert.strictEqual(proc.buffer, initialBuf);

  // At sampleRate=2000, 2 samples = 1 bin (1ms); 5000 bins = 10000 samples
  const chunk = new Float32Array(10000).fill(0.25);
  assert.equal(proc.process([[chunk]]), true);
  assert.equal(proc.posted.length, 1);
  assert.equal(proc.buffer, null);
  const { msg, transfer } = proc.posted[0];
  assert.equal(msg.time, 4000 / 2000);
  assert.equal(msg.envelope.length, 5000);
  assert.ok(Math.abs(msg.envelope[0] - Math.log1p(30 * 0.25)) < 1e-5);
  assert.equal(transfer.length, 1);
  assert.strictEqual(transfer[0], msg.envelope.buffer);
});
