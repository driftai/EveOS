const fs = require('fs');
const path = require('path');
const vm = require('vm');

const root = path.resolve(__dirname, '..', '..');
const sent = [];
const displayed = [];
const recognizers = [];
let now = 10000;

class FakeSpeechRecognition {
  constructor() {
    recognizers.push(this);
    this.continuous = false;
    this.interimResults = false;
    this.lang = 'en-US';
  }

  start() {
    if (typeof this.onstart === 'function') this.onstart();
  }

  stop() {
    if (typeof this.onend === 'function') this.onend();
  }
}

const context = {
  console,
  setTimeout,
  clearTimeout,
  Date: { now: () => now },
  window: {
    AudioProcessingControlsAgentic: {},
    webkitSpeechRecognition: FakeSpeechRecognition,
    displayMessage(message) {
      displayed.push(message);
    },
    sendTextMessage(message) {
      sent.push(message);
    }
  },
  document: {
    body: {},
    getElementById() {
      return null;
    }
  }
};
context.window.window = context.window;
context.webkitSpeechRecognition = FakeSpeechRecognition;

function runScript(relativePath) {
  const file = path.join(root, relativePath);
  vm.runInNewContext(fs.readFileSync(file, 'utf8'), context, { filename: file });
}

function assert(condition, message) {
  if (!condition) throw new Error(message);
}

(async function main() {
  runScript('js/modules/gemini/agentic/audio_proc/speech_recognition/speechRecognitionHandler.js');

  const handler = context.window.AudioProcessingControlsAgentic.SpeechRecognitionHandler;
  assert(handler.initialize(), 'speech recognition should initialize');
  handler.start();
  assert(recognizers.length === 1, 'recognizer should be created');

  async function emitFinal(transcript) {
    const finalResult = [{ transcript }];
    finalResult.isFinal = true;
    recognizers[0].onresult({ resultIndex: 0, results: [finalResult] });
    await new Promise((resolve) => setTimeout(resolve, 520));
  }

  await emitFinal('  hello   Gemini from  voice  ');

  assert(sent.length === 1, 'final transcript should be sent once');
  assert(sent[0] === 'hello Gemini from voice', 'final transcript should be normalized before sending');
  assert(displayed.includes('YOU: hello Gemini from voice'), 'sent speech should be visible as user chat');

  now += 600;
  await emitFinal('hello Gemini from voice');
  assert(sent.length === 1, 'a repeated final transcript inside the dedup window must not resend');
  assert(displayed.filter(message => message === 'YOU: hello Gemini from voice').length === 1,
    'a suppressed repeat must not appear again in chat');

  now += 3000;
  await emitFinal('hello Gemini from voice');
  assert(sent.length === 2 && sent[1] === 'hello Gemini from voice',
    'a repeat after the dedup window must be accepted');

  now += 600;
  await emitFinal('a different utterance');
  assert(sent.length === 3 && sent[2] === 'a different utterance',
    'a different final transcript inside the window must be accepted');

  console.log('GEMINI_SPEECH_RECOGNITION_AUTOSEND_SMOKE_OK');
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
