'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function runVm(relPath, sandbox) {
  const full = path.join(ROOT, relPath);
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(full, 'utf8'), sandbox, { filename: full });
  return sandbox;
}

test('constellation-map DOM FX effects initialize layers, sync CSS properties, and stop on dispose', () => {
  const makeCssNode = () => {
    const props = {};
    return {
      id: '', className: '', innerHTML: '',
      style: { cssText: '', props, setProperty: (k, v) => { props[k] = v; } },
    };
  };
  const bodyChildren = [];
  const containerChildren = [];
  const svgIds = new Map();
  let rafCount = 0;

  class BaseEffect {
    constructor() { this.running = false; this.pointer = { x: 0.75, y: 0.25 }; }
    init() { this.running = true; }
    createDivLayer(container, cls) {
      this.div = makeCssNode();
      this.div.className = cls;
      container.appendChild(this.div);
    }
    bindPointer() {}
    getFxValue() { return 0.5; }
    dispose() { this.running = false; }
  }

  const win = { EveConstellationMap: { _fxBase: { BaseEffect } } };
  const doc = {
    getElementById: (id) => svgIds.get(id) || null,
    createElement: () => makeCssNode(),
    createElementNS: () => makeCssNode(),
    body: {
      appendChild: (el) => { bodyChildren.push(el); if (el.id) svgIds.set(el.id, el); },
    },
  };
  runVm('js/modules/features/constellation-map/constellation-map.fx.effects.dom.js', {
    window: win, document: doc,
    requestAnimationFrame: () => { rafCount += 1; return rafCount; },
    Math, String, Array, Object,
  });

  const container = {
    appendChild: (el) => containerChildren.push(el),
    prepend: (el) => containerChildren.unshift(el),
  };
  const { BlurredLoaderEffect, SVGFiltersEffect, NeuralNexusHUD } = win.EveConstellationMap._fxDom;

  const blurred = new BlurredLoaderEffect();
  blurred.init(container);
  assert.ok(blurred.div.style.props['--fx-blur-strength']);
  assert.ok(blurred.div.style.props['--fx-hue-shift']);
  blurred.dispose();

  const svgFx = new SVGFiltersEffect();
  svgFx.init(container);
  assert.equal(bodyChildren.length, 1);
  assert.ok(svgFx.el.style.props['--fx-svg-glow']);
  // Second SVGFiltersEffect reuses #fx-svg-defs without duplicating it.
  const svgFx2 = new SVGFiltersEffect();
  svgFx2.init(container);
  assert.equal(bodyChildren.length, 1);
  svgFx.dispose(); svgFx2.dispose();

  const hud = new NeuralNexusHUD();
  hud.init(container);
  assert.ok(hud.el.style.props['--fx-hud-contrast']);
  hud.dispose();
  assert.equal(rafCount, 4);
});

test('Gemini audioPlayerEventHandler switches active clips, pauses safely, seeks, and adjusts volume and speed', () => {
  const makeControl = (initialVal = '1') => {
    const listeners = {};
    const icon = { textContent: 'play_arrow' };
    return {
      value: initialVal,
      icon,
      addEventListener: (ev, fn) => { listeners[ev] = fn; },
      emit: (ev, payload = {}) => listeners[ev]?.call(this, payload),
      querySelector: () => icon,
      getBoundingClientRect: () => ({ left: 100, width: 200 }),
    };
  };

  let otherStopped = 0;
  const otherBtn = makeControl();
  otherBtn.icon.textContent = 'pause';
  const otherContainer = {
    isPlaying: true,
    audioSource: { stop: () => { otherStopped += 1; } },
    querySelector: () => otherBtn,
  };
  const container = {
    isPlaying: false,
    audioSource: null,
    audioData: 'BASE64PCM',
    audioDuration: 10,
    gainNode: { gain: { value: 1 } },
    audioContext: { currentTime: 5 },
    playbackStartTime: 2,
    playbackStartPosition: 1,
  };
  const playButton = makeControl();
  const progressContainer = makeControl();
  const volumeSlider = makeControl('0.4');
  const speedSelector = makeControl('1.5');
  // Ensure `this` inside input/change handlers binds to the control.
  for (const ctrl of [playButton, progressContainer, volumeSlider, speedSelector]) {
    const origAdd = ctrl.addEventListener;
    const map = {};
    ctrl.addEventListener = (ev, fn) => { map[ev] = fn; };
    ctrl.emit = (ev, e = {}) => map[ev]?.call(ctrl, e);
  }

  const played = [], nativeChunks = [], stopped = [], sought = [];
  const win = {
    playAudioFromBase64: (...args) => { played.push(args); container.audioSource = { stop() {} }; },
    EveAudioflixNative: { sendGeminiChunk: (...args) => nativeChunks.push(args) },
    stopAudioPlayback: (c) => { stopped.push(c); c.audioSource = null; c.isPlaying = false; },
    seekAudio: (...args) => sought.push(args),
  };
  runVm('js/modules/gemini/logs/msg_log/msg_disp/audio_player/audioPlayerEventHandler.js', {
    window: win,
    document: { querySelectorAll: () => [otherContainer, container] },
    parseFloat, console,
  });

  win.MessagingLog.AudioPlayerEventHandler.attachEvents({
    container, playButton, progressContainer, progressBar: {}, timeDisplay: {}, volumeSlider, speedSelector,
  });

  // Play stops other container and starts this clip + native bridge chunk.
  playButton.emit('click');
  assert.equal(otherStopped, 1);
  assert.equal(otherContainer.isPlaying, false);
  assert.equal(otherBtn.icon.textContent, 'play_arrow');
  assert.equal(playButton.icon.textContent, 'pause');
  assert.equal(played.length, 1);
  assert.equal(nativeChunks.length, 1);

  // Progress seek, volume update, speed change re-seek.
  progressContainer.emit('click', { clientX: 200 }); // 50%
  assert.equal(sought[0][1], 0.5);
  volumeSlider.emit('input');
  assert.equal(container.gainNode.gain.value, 0.4);
  speedSelector.emit('change');
  assert.equal(container.playbackRate, 1.5);
  assert.equal(sought.length, 2);

  // Pause stops playback cleanly via stopAudioPlayback and fallback.
  playButton.emit('click');
  assert.equal(stopped.length, 1);
  assert.equal(playButton.icon.textContent, 'play_arrow');
  assert.equal(container.isPlaying, false);
});

test('Gemini newChatHandler confirms via fallback modal, archives past chats, resets connection, and reconnects', async () => {
  const ls = new Map([['geminiChatHistory', 'old']]);
  const docListeners = new Map();
  let removedOverlay = false;
  let overlayNode = null;
  const newChatBtn = {
    dataset: {}, listeners: {},
    addEventListener(ev, fn) { this.listeners[ev] = fn; },
    click() { return this.listeners.click?.(); },
  };
  const chatLog = { innerHTML: '<div>Hello world</div>' };
  const prevLog = { style: { display: 'block' } };
  const voiceSelect = { value: 'Aoede' };
  const byId = { newChatButton: newChatBtn, chatLog, previousConversationLog: prevLog, voiceSelect };

  const timers = [];
  let updatedPast = 0, resetCalls = 0, connectCalls = 0;
  const displayed = [];
  const win = {
    pastChats: [],
    updatePastChatsDisplay: () => { updatedPast += 1; },
    resetConnection: () => { resetCalls += 1; },
    displayMessage: (m) => displayed.push(m),
    connect: () => { connectCalls += 1; },
  };
  const doc = {
    getElementById: (id) => (id === 'gemini-new-chat-confirm' ? overlayNode : byId[id] || null),
    createElement: () => {
      const listeners = {};
      overlayNode = {
        id: '', innerHTML: '', style: {},
        addEventListener: (ev, fn) => { listeners[ev] = fn; },
        emit: (ev, payload) => listeners[ev]?.(payload),
        remove: () => { removedOverlay = true; overlayNode = null; },
        querySelector: () => ({ focus() {} }),
      };
      return overlayNode;
    },
    body: { appendChild() {} },
    addEventListener: (ev, fn) => docListeners.set(ev, fn),
    removeEventListener: (ev) => docListeners.delete(ev),
  };

  runVm('js/modules/gemini/comm/new_chat/new_chat_operations/newChatHandler.js', {
    window: win, document: doc,
    localStorage: { removeItem: (k) => ls.delete(k) },
    setTimeout: (fn) => { timers.push(fn); return timers.length; },
    Date, Promise, console,
  });

  // Auto-bound on load; re-init is idempotent.
  assert.equal(newChatBtn.dataset.newChatBound, '1');
  win.CommunicationPanel.StartNewChatCommunicationPanel.initializeNewChatHandler();

  // Escape cancels built-in modal without clearing chat.
  const cancelP = newChatBtn.click();
  docListeners.get('keydown')({ key: 'Escape' });
  await cancelP;
  assert.equal(win.pastChats.length, 0);
  assert.equal(removedOverlay, true);

  // Confirm via built-in modal archives chat, clears storage, resets, and reconnects.
  const confirmP = newChatBtn.click();
  overlayNode.emit('click', { target: { dataset: { action: 'confirm' } } });
  await confirmP;
  assert.equal(win.pastChats.length, 1);
  assert.equal(win.pastChats[0].voice, 'Aoede');
  assert.equal(chatLog.innerHTML, '');
  assert.equal(prevLog.style.display, 'none');
  assert.equal(ls.has('geminiChatHistory'), false);
  assert.equal(updatedPast, 1);
  assert.equal(resetCalls, 1);
  assert.ok(displayed.some((m) => m.includes('Starting new chat')));
  while (timers.length) timers.shift()();
  assert.equal(connectCalls, 1);

  // Custom confirm helper path (`showConfirmWithTitle`).
  win.showConfirmWithTitle = async () => false;
  await newChatBtn.click();
  assert.equal(resetCalls, 1);
});
