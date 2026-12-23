const fs = require('fs');
const path = require('path');
const vm = require('vm');

const root = path.resolve(__dirname, '..', '..');
const sent = [];

const context = {
  console,
  Date,
  window: {
    TimePerceptionAgentic: null,
    AudioProcessingControlsAgentic: null,
    isScreenShared: false
  },
  isScreenShared: false,
  WebSocket: { OPEN: 1 },
  webSocket: {
    readyState: 1,
    send(payload) {
      sent.push(JSON.parse(payload));
    }
  },
  waitForConnection(callback) {
    callback();
  },
  saveChatToLocalStorage() {},
  displayMessage() {}
};
context.window.window = context.window;
context.window.webSocket = context.webSocket;
context.window.waitForConnection = context.waitForConnection;
context.window.saveChatToLocalStorage = context.saveChatToLocalStorage;
context.window.displayMessage = context.displayMessage;

function runScript(relativePath) {
  const file = path.join(root, relativePath);
  vm.runInNewContext(fs.readFileSync(file, 'utf8'), context, { filename: relativePath });
}

function assert(condition, message) {
  if (!condition) throw new Error(message);
}

runScript('js/modules/gemini/logs/msg_int/text_message_operations/textMessageSender.js');

context.window.sendTextMessage('what is in these?', false, {
  attachments: [
    { name: 'a.png', mimeType: 'image/png', data: 'png-data', bytes: 7, source: 'paste' },
    { name: 'b.webp', mimeType: 'image/webp', data: 'webp-data', bytes: 9, source: 'drop' }
  ]
});

assert(sent.length === 1, 'one chat payload should be sent');
const payload = sent[0];
assert(payload.source === 'chat_image_attachment', 'payload should identify chat image attachment source');
assert(payload.chat_attachments.length === 2, 'payload should include two attachment metadata entries');
assert(payload.realtime_input.media_chunks.length === 3, 'payload should contain two image chunks and one text chunk');
assert(payload.realtime_input.media_chunks[0].mime_type === 'image/png', 'first image MIME should be preserved');
assert(payload.realtime_input.media_chunks[1].mime_type === 'image/webp', 'second image MIME should be preserved');
assert(payload.realtime_input.media_chunks[2].mime_type === 'text/plain', 'text chunk should follow images');
assert(payload.realtime_input.media_chunks[2].data === 'what is in these?', 'text should be preserved');

context.isScreenShared = true;
context.window.isScreenShared = true;
context.window.captureScreenFrame = () => ({
  data: 'screen-frame', mimeType: 'image/png', width: 1280, height: 720
});
context.window.ScreenShareMMCommunicationPanel = {
  CapturePreferences: { get: () => ({
    silentObservation: true, intervalMs: 750, quality: 0.9, maxDimension: 2560, format: 'png'
  }) }
};
context.window.sendTextMessage('what is on my screen?', false, {
  attachments: [{ name: 'extra.png', mimeType: 'image/png', data: 'extra-data' }]
});

assert(sent.length === 2, 'screen-share user message should send exactly once');
const question = sent[1];
assert(question.source === 'screen_share_user_message', 'direct question should keep its user-message source');
assert(question.is_system_message === false, 'direct question should not be classified as system context');
assert(question.screen_share?.active === true, 'screen-share metadata should stay active');
assert(question.screen_share?.silent === false && question.silent_response !== true,
  'direct question should remain answerable even when passive observation is silent');
assert(question.screen_share?.interval_ms === 750, 'screen-share preference metadata should be kept');
assert(question.screen_share?.width === 1280 && question.screen_share?.height === 720, 'screen frame dimensions should be retained');
const chunks = question.realtime_input.media_chunks;
assert(chunks.length === 3, 'screen frame, attachment and question should share one payload');
assert(chunks[0].mime_type === 'image/png' && chunks[0].data === 'screen-frame', 'screen frame should be preserved');
assert(chunks[1].mime_type === 'image/png' && chunks[1].data === 'extra-data', 'extra chat attachment should be preserved');
assert(chunks[2].mime_type === 'text/plain' && chunks[2].data.startsWith('[USER asks while sharing screen]: what is on my screen?'),
  'question should retain explicit user role and text');

console.log('GEMINI_CHAT_IMAGE_ATTACHMENT_SMOKE_OK');
