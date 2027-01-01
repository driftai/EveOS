const fs = require('fs');
const path = require('path');
const vm = require('vm');

const root = path.resolve(__dirname, '..', '..');
const storage = new Map();
const sent = [];

const context = {
  console,
  Date,
  WebSocket: { OPEN: 1 },
  window: {
    ScreenShareMMCommunicationPanel: {},
    isScreenShared: true,
    currentFrameB64: null,
    webSocket: {
      readyState: 1,
      send(payload) {
        sent.push(JSON.parse(payload));
      }
    },
    localStorage: {
      getItem(key) {
        return storage.has(key) ? storage.get(key) : null;
      },
      setItem(key, value) {
        storage.set(key, String(value));
      }
    }
  }
};
context.window.window = context.window;
context.localStorage = context.window.localStorage;

function runScript(relativePath) {
  const file = path.join(root, relativePath);
  vm.runInNewContext(fs.readFileSync(file, 'utf8'), context, { filename: file });
}

function assert(condition, message) {
  if (!condition) throw new Error(message);
}

runScript('js/modules/gemini/comm/mm_panel/scr_share/screen_capture_functions/capturePreferences.js');
runScript('js/modules/gemini/comm/mm_panel/scr_share/screen_capture_functions/captureSender.js');

const prefsApi = context.window.ScreenShareMMCommunicationPanel.CapturePreferences;
prefsApi.save({
  intervalMs: 750,
  quality: 0.9,
  maxDimension: 2560,
  format: 'png',
  silentObservation: true
});

context.window.ScreenShareMMCommunicationPanel.CaptureSender.sendScreenCapture('abc123');

assert(sent.length === 1, 'screen capture payload should be sent once');
const payload = sent[0];
assert(payload.source === 'screen_share', 'payload source should identify screen share');
assert(payload.silent_response === true, 'silent_response should follow preferences');
assert(payload.screen_share?.silent === true, 'screen_share metadata should include silent flag');
assert(payload.screen_share?.interval_ms === 750, 'interval metadata should be included');
assert(payload.screen_share?.quality === 0.9, 'quality metadata should be included');
assert(payload.screen_share?.max_dimension === 2560, 'max dimension metadata should be included');
assert(payload.screen_share?.format === 'png', 'format metadata should be included');
assert(payload.realtime_input.media_chunks.length === 2, 'payload should include image and instruction chunks');
assert(payload.realtime_input.media_chunks[0].mime_type === 'image/jpeg', 'first chunk should be the image');
assert(payload.realtime_input.media_chunks[1].mime_type === 'text/plain', 'second chunk should be the screen instruction');
assert(/do not reply/i.test(payload.realtime_input.media_chunks[1].data), 'silent instruction should suppress passive replies');

context.window.ScreenShareMMCommunicationPanel.CaptureSender.sendScreenCapture({
  data: 'png-frame',
  mimeType: 'image/png',
  width: 2560,
  height: 1440,
  sourceWidth: 3840,
  sourceHeight: 2160,
  scale: 2 / 3,
  encodedBytes: 9,
  trackSettings: { width: 3840, height: 2160 }
});

assert(sent.length === 2, 'rich frame payload should also send');
const richPayload = sent[1];
assert(richPayload.realtime_input.media_chunks[0].mime_type === 'image/png', 'rich frame should preserve image MIME type');
assert(richPayload.screen_share?.width === 2560, 'rich frame width should be included');
assert(richPayload.screen_share?.source_width === 3840, 'rich frame source width should be included');
assert(richPayload.screen_share?.encoded_bytes === 9, 'rich frame encoded size should be included');
assert(richPayload.screen_share?.track_settings?.height === 2160, 'rich frame track settings should be included');

prefsApi.save({ silentObservation: false });
context.window.ScreenShareMMCommunicationPanel.CaptureSender.sendScreenCapture('non-silent-frame');

assert(sent.length === 3, 'turning off silent observation should send the next frame');
const nonSilent = sent[2];
assert(nonSilent.silent_response === false, 'silent_response should turn off with the preference');
assert(nonSilent.screen_share?.silent === false, 'screen_share silent metadata should turn off');
assert(nonSilent.screen_share?.interval_ms === 750, 'changing silence should preserve capture interval');
assert(nonSilent.screen_share?.quality === 0.9, 'changing silence should preserve capture quality');
assert(nonSilent.screen_share?.max_dimension === 2560, 'changing silence should preserve max dimension');
assert(nonSilent.screen_share?.format === 'png', 'changing silence should preserve format');
assert(nonSilent.realtime_input.media_chunks[0].data === 'non-silent-frame', 'next frame should preserve image data');
const instruction = nonSilent.realtime_input.media_chunks[1];
assert(instruction.mime_type === 'text/plain', 'non-silent frame should still include an instruction');
assert(/reply only when the user asks about the screen/i.test(instruction.data), 'non-silent instruction should permit requested replies');
assert(/clearly important issue/i.test(instruction.data), 'non-silent instruction should permit important observations');
assert(!/do not reply/i.test(instruction.data), 'non-silent instruction should not forbid all replies');

async function checkCaptureLifecycle() {
  const panel = context.window.ScreenShareMMCommunicationPanel;
  const requests = [], draws = [], encodings = [], timers = new Map();
  const constraintError = Error('unsupported constraints');
  context.console = {
    ...console,
    log() {},
    warn(message, error) { if (error !== constraintError) console.warn(message, error); }
  };
  const input = { disabled: true };
  const video = {
    style: {}, videoWidth: 2160, videoHeight: 3840,
    set onloadedmetadata(fn) { queueMicrotask(fn); }
  };
  const canvas = {
    toDataURL(type, quality) {
      encodings.push([type, quality]);
      return 'data:' + type + ';base64,YWJj';
    }
  };
  const drawing = { drawImage(...args) { draws.push(args); } };
  let stopCount = 0, onEnd, applied;
  const track = {
    stop() { stopCount++; },
    addEventListener(name, fn) { if (name === 'ended') onEnd = fn; },
    getSettings: () => ({ width: 2160, height: 3840 }),
    async applyConstraints(options) { applied = options; }
  };
  const stream = { getVideoTracks: () => [track], getTracks: () => [track] };
  context.navigator = { mediaDevices: {
    async getDisplayMedia(options) {
      requests.push(options);
      if (requests.length === 1) throw constraintError;
      return stream;
    }
  } };
  context.document = { getElementById: id => id === 'screenCaptureIntervalInput' ? input : null };
  context.setInterval = (fn, ms) => { timers.set(fn, ms); return fn; };
  context.clearInterval = fn => timers.delete(fn);
  panel.ScreenCaptureState = {
    getVideoElement: () => video, getCanvasElement: () => canvas,
    getContext: () => drawing, resetContext() {}
  };
  runScript('js/modules/gemini/comm/mm_panel/scr_share/screen_capture_functions/frameProcessor.js');
  runScript('js/modules/gemini/comm/mm_panel/scr_share/screen_capture_functions/captureStreamController.js');
  prefsApi.save({ maxDimension: 1920, intervalMs: 900, format: 'webp', quality: 0.85, silentObservation: true });
  const start = sent.length;
  await panel.CaptureStreamController.startScreenShare();
  assert(requests.length === 2 && requests.every(r => r.audio === false), 'capture must exclude audio on both attempts');
  assert(requests[0].video.width.ideal === 1920 && requests[1].video === true, 'retry should relax video constraints');
  assert(applied.height.ideal === 1920 && applied.frameRate.max === 2, 'track should regain the requested limits');
  assert(video.srcObject === stream && !input.disabled, 'capture should attach the stream and enable interval changes');
  assert(sent.length === start + 1, 'capture should send the first frame immediately');
  const { screen_share: meta, realtime_input: body } = sent[start];
  assert(meta.active && meta.silent && meta.scale === 0.5, 'first frame must report active silent downscaling');
  assert(meta.width === 1080 && meta.height === 1920 && meta.source_height === 3840, 'preserve portrait aspect ratio');
  assert(draws[0][0] === video && draws[0][3] === 1080 && draws[0][4] === 1920, 'canvas draw should match metadata');
  assert(encodings[0][0] === 'image/webp' && encodings[0][1] === 0.85, 'honor codec and quality');
  assert(body.media_chunks[0].data === 'YWJj' && meta.encoded_bytes === 3, 'strip the data URL header');
  const [tick] = timers.keys();
  assert(timers.size === 1 && timers.get(tick) === 900, 'use one timer at the configured interval');
  video.videoWidth = 0;
  tick();
  assert(sent.length === start + 1, 'ignore frames without metadata');
  video.videoWidth = 640;
  video.videoHeight = 360;
  tick();
  assert(sent.length === start + 2 && sent[start + 1].screen_share.scale === 1, 'never upscale smaller frames');
  onEnd();
  assert(!context.window.isScreenShared && video.srcObject === null && input.disabled, 'track end detaches capture');
  assert(stopCount === 1 && timers.size === 0 && !context.window.stream, 'track end releases the stream and timer');
  assert(panel.FrameProcessor.captureImage() === null, 'ended streams must not produce more frames');
}

const deadline = setTimeout(() => { throw Error('screen share lifecycle timed out'); }, 3000);
checkCaptureLifecycle().then(() => {
  console.log('GEMINI_SCREEN_SHARE_SILENT_PAYLOAD_SMOKE_OK');
}).catch(error => {
  console.error(error);
  process.exitCode = 1;
}).finally(() => clearTimeout(deadline));
