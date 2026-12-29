'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const ROOT = path.resolve(__dirname, '..');
const read = (relative) => fs.readFileSync(path.join(ROOT, relative), 'utf8');

test('Gemini Link preserves live audio and exposes replay with the shared waveform treatment', () => {
  const target = read('local-targets/gemini-link-chat.js');
  const common = read('local-targets/service-chat-common.js');
  const socket = read('public/ui-socket.js');
  const audio = read('public/gemini-link-audio.js');

  assert.match(target, /'response_audio'/);
  assert.match(target, /targetEvent\(target, requestId, 'response_audio'/);
  assert.match(common, /providerId: target\.providerId/);
  assert.match(socket, /gemini-link-audio\.js/);
  assert.match(socket, /BrowserAiBridgeGeminiLinkAudio\?\.handle/);

  // Keep the existing immediate Gemini voice stream while also retaining the same PCM
  // chunks for explicit user replay from the normal assistant message bubble.
  assert.match(audio, /schedulePcm\(message, bytes\)/);
  assert.match(audio, /state\.chunks\.push\(bytes\)/);
  assert.match(audio, /nexus-gemini-audio-player/);
  assert.match(audio, /Replay Gemini voice reply/);

  // Match Gemini Link's normal voice-player visual language: 16 live analyser bars and
  // the same purple waveform accent used by the existing Gemini audio player.
  assert.match(audio, /BAR_COUNT = 16/);
  assert.match(audio, /WAVE_ACCENT = '#b39dff'/);
  assert.match(audio, /getByteFrequencyData/);
  assert.match(audio, /requestAnimationFrame/);
});

function replayFixture() {
  const sources = [], frames = new Map(), bars = [], warnings = [];
  let seq = 0;
  const clock = {
    currentTime: 10, destination: {},
    createBuffer(channels, frames, rate) {
      const data = Array.from({ length: channels }, () => new Float32Array(frames));
      return { data, duration: frames / rate, getChannelData: i => data[i] };
    },
    createBufferSource() {
      const source = {
        connect(node) { this.output = node; },
        start(when, offset) { this.startAt = [when, offset]; },
        stop() { this.stopped = true; }
      };
      sources.push(source);
      return source;
    },
    createAnalyser() {
      return { frequencyBinCount: 64, connect(node) { this.output = node; },
        getByteFrequencyData(values) { values.fill(255); } };
    }
  };
  function element(tag) {
    return {
      tag, dataset: {}, style: {}, children: [], isConnected: true,
      append(...items) { this.children.push(...items); },
      addEventListener(type, fn) { this[type] = fn; },
      setAttribute(name, value) { this[name] = value; },
      getBoundingClientRect() { return { left: 20, width: 100 }; },
      getContext() {
        return { clearRect() { bars.length = 0; }, fillRect(x, y, width, height) { bars.push(height); } };
      },
      querySelector(selector) {
        const key = selector.match(/^\[data-gemini-audio-(\w+)\]$/)?.[1];
        for (const child of this.children) {
          if (child.tag === selector || '.' + child.className === selector) return child;
          if (key && child.dataset['geminiAudio' + key[0].toUpperCase() + key.slice(1)]) return child;
          const nested = child.querySelector(selector);
          if (nested) return nested;
        }
        return null;
      }
    };
  }
  const context = {
    atob, document: { createElement: element }, console: { warn: (...args) => warnings.push(args) },
    AudioContext: function () { return clock; },
    requestAnimationFrame(fn) { frames.set(++seq, fn); return seq; },
    cancelAnimationFrame(id) { frames.delete(id); }
  };
  const filename = path.join(ROOT, 'public/gemini-link-audio.js');
  require('node:vm').runInNewContext(fs.readFileSync(filename, 'utf8'), context, { filename });
  const host = element('article');
  const api = context.BrowserAiBridgeGeminiLinkAudio;
  const chunks = [Buffer.alloc(8000), Buffer.alloc(8000)];
  chunks[0].writeInt16LE(16384);
  chunks[1].writeInt16LE(-16384);
  const attachment = { chunks: chunks.map(c => c.toString('base64')), sampleRate: 8000, channels: 1 };
  const attach = (input = attachment) => api.attachManual(host, input, 'reply');
  return { host, sources, frames, warnings, bars, clock, attach, attachment };
}

test('a late ended event after seeking cannot cancel a newer Gemini replay', () => {
  const { attach, host, sources, frames, clock, bars, warnings } = replayFixture();
  assert.equal(attach(), true);
  assert.equal(attach(), true);
  assert.equal(host.children.length, 1);
  assert.equal(sources.length, 0);
  const [button, track, , time] = host.children[0].children;
  const progress = track.children[0];
  assert.equal(time.textContent, '00:00.0 / 00:01.0');
  button.click();
  assert.equal(sources[0].buffer.data[0][0], 0.5);
  assert.equal(sources[0].buffer.data[0][4000], -0.5);
  assert.equal(sources[0].output.output, clock.destination);
  assert.deepEqual(bars, Array(16).fill(42));
  track.click({ clientX: 95 });
  assert.equal(sources[0].stopped, true);
  assert.deepEqual(sources[1].startAt, [0, 0.75]);
  assert.equal(progress.style.width, '75%');
  sources[0].onended();
  assert.equal(button.textContent, '❚❚');
  assert.equal(frames.size, 1);
  clock.currentTime += 0.125;
  button.click();
  assert.equal(sources[1].stopped, true);
  assert.equal(frames.size, 0);
  assert.equal(progress.style.width, '87.5%');
  button.click();
  assert.deepEqual(sources[2].startAt, [0, 0.875]);
  sources[1].onended();
  assert.equal(button['aria-label'], 'Pause Gemini voice reply');
  sources[2].onended();
  assert.equal(button['aria-label'], 'Play Gemini voice reply');
  assert.equal(button.textContent, '▶');
  assert.equal(progress.style.width, '0%');
  assert.equal(frames.size, 0);
  assert.deepEqual(warnings, []);
});

test('invalid chunk sequences cannot leave partial audio in a later manual replay', () => {
  const { attach, host, attachment, sources, warnings } = replayFixture();
  assert.equal(attach({ ...attachment, encoding: 'bad' }), false);
  assert.equal(attach({ chunks: [attachment.chunks[0], '???'] }), false);
  assert.equal(warnings.length, 1);
  assert.equal(host.children.length, 0);
  assert.equal(attach({ base64: attachment.chunks[1], sampleRate: 8000 }), true);
  const [button, track, , time] = host.children[0].children;
  assert.equal(time.textContent, '00:00.0 / 00:00.5');
  track.click({ clientX: 150 });
  assert.equal(track.children[0].style.width, '100%');
  assert.equal(sources.length, 0);
  button.click();
  assert.deepEqual(sources[0].startAt, [0, 0]);
  assert.equal(sources[0].buffer.data[0][0], -0.5);
});
