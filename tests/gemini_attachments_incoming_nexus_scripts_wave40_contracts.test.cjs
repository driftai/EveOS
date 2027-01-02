'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { EventEmitter } = require('node:events');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function runVm(relPath, sandbox) {
  const full = path.join(ROOT, relPath);
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(full, 'utf8'), sandbox, { filename: full });
  return sandbox;
}

test('Gemini imageAttachmentHandler binds paste/drop, validates size/type/cap, removes, and consumes', async () => {
  const notes = [], headChildren = [];
  const makeEl = (tag) => {
    const cls = new Set(), attrs = {}, listeners = {};
    const el = {
      tagName: tag, id: '', className: '', innerHTML: '', textContent: '', dataset: {}, isConnected: true, firstChild: null, children: [],
      classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c), toggle: (c, v) => { if (v) cls.add(c); else cls.delete(c); }, has: (c) => cls.has(c) },
      setAttribute: (k, v) => { attrs[k] = v; },
      insertBefore: (n) => { el.children.unshift(n); el.firstChild = n; },
      appendChild: (n) => el.children.push(n),
      addEventListener: (ev, fn) => { listeners[ev] = fn; },
      emit: (ev, e = {}) => listeners[ev]?.({ preventDefault() {}, ...e }),
      focus() { el._focused = true; },
    };
    return el;
  };
  const shell = makeEl('div');
  const textInput = makeEl('textarea');
  textInput.closest = () => shell;
  const win = { displayMessage: (m) => notes.push(m) };
  const doc = {
    getElementById: (id) => (id === 'textInput' ? textInput : null),
    querySelector: () => shell,
    createElement: makeEl,
    head: { appendChild: (s) => headChildren.push(s) },
  };
  class FakeFileReader {
    readAsDataURL(file) {
      queueMicrotask(() => { this.result = `data:${file.type};base64,QUJD`; this.onload?.(); });
    }
  }
  runVm('js/modules/gemini/comm/input_attachments/imageAttachmentHandler.js', {
    window: win, document: doc, FileReader: FakeFileReader,
    Set, Array, String, Number, Math, Date, Promise, Error, console,
  });

  const api = win.LogInterfaceDisplay.MessagingInterface.ImageAttachments;
  api.bind(textInput);
  api.bind(textInput); // idempotent
  assert.equal(headChildren.length, 1);

  const added = await api.addFiles([
    { name: 'bad.gif', type: 'image/gif', size: 100 },
    { name: 'huge.png', type: 'image/png', size: 11 * 1024 * 1024 },
    { name: 'ok.png', type: 'image/png', size: 2048 },
    { name: 'ok2.webp', type: 'image/webp', size: 2 * 1024 * 1024 },
  ], 'drop');
  assert.equal(added, 2);
  assert.equal(api.hasAttachments(), true);
  assert.equal(api.count, 2);
  assert.ok(notes.some((m) => m.includes('not supported')));
  assert.ok(notes.some((m) => m.includes('too large')));

  // Drag/drop and paste wiring.
  shell.emit('dragenter', { dataTransfer: { types: ['Files'] } });
  assert.equal(shell.classList.has('gemini-image-drop-active'), true);
  await shell.emit('drop', { dataTransfer: { types: ['Files'], files: [{ name: 'drop.jpeg', type: 'image/jpeg', size: 512 }] } });
  assert.equal(api.count, 3);
  await textInput.emit('paste', { clipboardData: { items: [{ kind: 'file', type: 'image/png', getAsFile: () => ({ name: 'paste.png', type: 'image/png', size: 256 }) }] } });
  assert.equal(api.count, 4);

  const consumed = api.consume();
  assert.equal(consumed.length, 4);
  assert.equal(consumed[0].data, 'QUJD');
  assert.equal(api.hasAttachments(), false);
});

test('Gemini incomingMessageHandler streams into bubbles, respects audio queue, attaches player, and schedules selftalk', () => {
  const makeMsgNode = (cls = 'chat-message gemini-message', initialText = '') => {
    const attrs = { 'data-full-text': initialText };
    const children = [];
    const node = {
      className: cls, textContent: '', dataset: {}, scrollTop: 0, scrollHeight: 120, children,
      classList: { contains: (c) => String(node.className || '').split(/\s+/).includes(c) },
      getAttribute: (k) => attrs[k] ?? null,
      setAttribute: (k, v) => { attrs[k] = String(v); },
      appendChild: (c) => { children.push(c); return c; },
      prepend: (c) => { children.unshift(c); return c; },
      replaceChild: (next, old) => { const idx = children.indexOf(old); if (idx >= 0) children[idx] = next; },
      querySelector: (sel) => {
        if (sel === '.message-content') return children.find((c) => c.className === 'message-content') || null;
        if (sel === '.message-transcription-loading') return { remove() { node._spinnerRemoved = true; } };
        return null;
      },
      get lastElementChild() { return children.at(-1) || null; },
    };
    return node;
  };

  const chatLog = makeMsgNode('chat-log');
  chatLog.querySelector = () => null;
  const queuedAudio = { isPlaying: true, getAttribute: () => 'true' };
  const normalAudio = { isPlaying: true, isStartingPlayback: false, getAttribute: () => 'false' };
  const stoppedAudio = [], attachedPlayers = [], timers = [];
  let savedChat = 0, selftalkCalls = 0, displayed = [];

  const win = {
    isPlayingFromQueue: true,
    AudioProcessingControlsAgentic: {
      TranscriptionModeState: { isExtractionEnabled: () => true },
      TranscriptionTagHandler: { processTranscriptionTags: (t) => ({ cleanedText: t.replace('[TAG]', '').trim() }) },
    },
    MessagingLog: {
      AudioPlayerComponentCreator: { createAudioPlayer: (data) => ({ container: makeMsgNode('audio-player'), data }) },
      AudioPlayerEventHandler: { attachEvents: (c) => attachedPlayers.push(c) },
    },
  };
  const sandbox = {
    window: win,
    document: {
      querySelectorAll: () => [queuedAudio, normalAudio],
      getElementById: (id) => (id === 'chatLog' ? chatLog : null),
      createElement: () => makeMsgNode('div'),
    },
    stopAudioPlayback: (c) => stoppedAudio.push(c),
    saveChatToLocalStorage: () => { savedChat += 1; },
    displayMessage: (m) => displayed.push(m),
    playProcessedAudio: true,
    aiSelftalkEnabled: true,
    selftalkTimeout: false,
    initiateSelftalk: () => { selftalkCalls += 1; },
    setTimeout: (fn) => { timers.push(fn); return timers.length; },
    Date, console,
  };
  runVm('js/modules/gemini/logs/msg_log/msg_disp/incomingMessageHandler.js', sandbox);

  // First message creates new bubble + audio player + stops non-queued audio only.
  sandbox.showIncomingMessage('First chunk [TAG]', false, 'AUDIO_B64');
  assert.deepEqual(stoppedAudio, [normalAudio]);
  assert.equal(chatLog.children.length, 1);
  assert.equal(chatLog.lastElementChild.getAttribute('data-full-text'), 'First chunk');
  assert.equal(attachedPlayers.length, 1);
  assert.equal(savedChat, 1);
  while (timers.length) timers.shift()();
  assert.equal(selftalkCalls, 1);

  // Second message streams into existing Gemini bubble and clears transcription spinner.
  sandbox.showIncomingMessage('Second chunk', true, null);
  assert.equal(chatLog.children.length, 1);
  assert.equal(chatLog.lastElementChild.getAttribute('data-full-text'), 'First chunk\n\nSecond chunk');
  assert.equal(chatLog.lastElementChild._spinnerRemoved, true);
  assert.equal(chatLog.lastElementChild.dataset.transcriptState, 'ready');

  // Empty voice bubble appends without leading double-newline separator.
  const emptyVoice = makeMsgNode('chat-message gemini-message', '');
  chatLog.appendChild(emptyVoice);
  sandbox.showIncomingMessage('Delayed transcript', true, null);
  assert.equal(emptyVoice.getAttribute('data-full-text'), 'Delayed transcript');
});

test('Nexus restart-bridge verifies listener parsing, supervisor ownership, PID file I/O, and replacement polling', async (t) => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'nx-restart-w40-'));
  t.after(() => fs.rmSync(tmpDir, { recursive: true, force: true }));

  const diagSeq = [null, { serverSessionId: 'sess-new' }];
  const full = path.join(ROOT, 'tools/Nexus-Browser/scripts/restart-bridge.js');
  const mod = { exports: {} };
  const sandbox = {
    module: mod, exports: mod.exports,
    __dirname: path.dirname(full), __filename: full,
    process: { platform: 'win32', env: {} },
    require: (id) => {
      if (id === '../runtime-config') {
        return { urls: () => ({ diagnostics: 'http://127.0.0.1:41999/diag' }), servicePort: () => 41999, dataDir: () => tmpDir };
      }
      if (id === 'node:child_process') {
        return { execFile: (_f, _a, _o, cb) => cb(null, JSON.stringify({ ProcessId: 100, ParentProcessId: 50, ExecutablePath: 'C:\\node.exe', CommandLine: 'node server.js' }), '') };
      }
      return require(id);
    },
    fetch: async () => {
      const next = diagSeq.shift();
      return next ? { ok: true, json: async () => next } : { ok: false };
    },
    AbortController, setTimeout: (fn) => { fn(); return 1; }, clearTimeout() {},
    Date, Promise, Number, String, Boolean, JSON, Object, Array, RegExp, Error, console,
  };
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(full, 'utf8'), sandbox, { filename: full });
  const rb = mod.exports;

  assert.equal(rb.listenerPidFromNetstat('  TCP 127.0.0.1:41999 0.0.0.0:0 LISTENING 2222\n', 41999), 2222);
  assert.equal(rb.listenerPidFromNetstat('  TCP 127.0.0.1:9999 0.0.0.0:0 LISTENING 2222\n', 41999), null);
  assert.equal(rb.writeSupervisorPidFile(777), true);
  assert.equal(rb.readSupervisorPidFile(), 777);
  assert.equal(rb.writeSupervisorPidFile(-1), false);

  const nexusRoot = path.resolve(ROOT, 'tools/Nexus-Browser');
  const serverInfo = { ProcessId: 200, ParentProcessId: 100, ExecutablePath: 'C:\\node.exe', CommandLine: `node "${path.join(nexusRoot, 'server.js')}"` };
  const parentInfo = { ProcessId: 100, ExecutablePath: 'C:\\node.exe', CommandLine: `node "${path.join(nexusRoot, 'bridge-supervisor.js')}"` };
  const chosen = rb.chooseSupervisor({ server: serverInfo, parent: parentInfo, pidFile: 999 });
  assert.equal(chosen.source, 'parent');
  assert.equal(chosen.stalePidFile, true);
  assert.equal(rb.restartOwnershipVerified({ before: { supervised: true }, server: serverInfo, supervisor: parentInfo }), true);
  assert.equal(rb.restartOwnershipVerified({ before: { supervised: false }, server: serverInfo, supervisor: parentInfo }), false);

  const waited = await rb.waitForReplacement('sess-old', 500);
  assert.deepEqual({ ...waited }, { ok: true, sawOffline: true, sessionId: 'sess-new' });
});

test('Nexus headed-soak-prime validates conversation URLs, echo matching, target select, and prime handshake', async () => {
  const sentByClient = [];
  let wsBehavior = 'ok';
  class FakeWS extends EventEmitter {
    constructor() {
      super();
      this.sent = [];
      sentByClient.push(this.sent);
      queueMicrotask(() => this.emit('open'));
    }
    addEventListener(ev, fn) { this.on(ev, fn); }
    send(raw) {
      const msg = JSON.parse(raw);
      this.sent.push(msg);
      if (msg.type === 'select_target') {
        if (wsBehavior === 'select-err') {
          queueMicrotask(() => this.emit('message', { data: JSON.stringify({ type: 'error', requestId: msg.requestId, code: 'NO_TAB', message: 'no tab' }) }));
        } else {
          queueMicrotask(() => this.emit('message', { data: JSON.stringify({ type: 'target_selected', target: { id: msg.tabId, providerId: msg.providerId } }) }));
        }
      } else if (msg.type === 'send_prompt') {
        const echo = msg.text.split('repeat exactly: ')[1];
        queueMicrotask(() => {
          this.emit('message', { data: JSON.stringify({ type: 'prompt_accepted', requestId: msg.requestId }) });
          const reply = wsBehavior === 'bad-echo' ? 'wrong reply' : echo;
          this.emit('message', { data: JSON.stringify({ type: 'response_final', requestId: msg.requestId, text: reply }) });
        });
      } else if (msg.type === 'request_tabs') {
        const url = wsBehavior === 'bad-url' ? 'https://chatgpt.com/' : 'https://chatgpt.com/c/abc-123';
        queueMicrotask(() => this.emit('message', { data: JSON.stringify({ type: 'tabs_update', tabs: [{ id: 7, providerId: 'chatgpt', url }] }) }));
      }
    }
    close() {}
  }

  const full = path.join(ROOT, 'tools/Nexus-Browser/scripts/headed-soak-prime.js');
  const mod = { exports: {} };
  const sandbox = {
    module: mod, exports: mod.exports,
    __dirname: path.dirname(full), __filename: full,
    process: { env: {} },
    require: (id) => (id === 'ws' ? { WebSocket: FakeWS } : id === '../runtime-config' ? { urls: () => ({ websocket: 'ws://127.0.0.1:41999' }) } : require(id)),
    URL, setTimeout, clearTimeout, Promise, Number, String, JSON, Object, Array, Error,
  };
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(full, 'utf8'), sandbox, { filename: full });
  const sp = mod.exports;

  assert.equal(sp.establishedUrl('chatgpt', 'https://chatgpt.com/c/123'), true);
  assert.equal(sp.establishedUrl('chatgpt', 'https://chatgpt.com/'), false);
  assert.equal(sp.establishedUrl('muse', 'https://muse.ai/thread/abc'), true);
  assert.equal(sp.establishedUrl('muse', 'https://muse.ai/thread/new'), false);
  assert.equal(sp.primeEchoMatches('bluebird 123!', 'bluebird 123.'), true);

  const selected = await sp.selectTarget({ tabId: 7, providerId: 'chatgpt', timeoutMs: 2000 });
  assert.equal(selected.id, 7);
  const primed = await sp.primeTarget({ tabId: 7, providerId: 'chatgpt', timeoutMs: 2000 });
  assert.equal(primed.accepted, true);
  assert.equal(primed.target.url, 'https://chatgpt.com/c/abc-123');

  wsBehavior = 'select-err';
  await assert.rejects(() => sp.selectTarget({ tabId: 7, providerId: 'chatgpt', timeoutMs: 2000 }), /no tab/);
  wsBehavior = 'bad-echo';
  await assert.rejects(() => sp.primeTarget({ tabId: 7, providerId: 'chatgpt', timeoutMs: 2000 }), /unexpected response/);
  wsBehavior = 'bad-url';
  await assert.rejects(() => sp.primeTarget({ tabId: 7, providerId: 'chatgpt', timeoutMs: 2000 }), /did not stabilize/);
});
