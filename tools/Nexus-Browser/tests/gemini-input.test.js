const test = require('node:test');
const assert = require('node:assert/strict');
const geminiInput = require('../extension/content/gemini-input.js');

function control(attrs = {}, className = '') {
  return {
    className,
    disabled: false,
    textContent: attrs.textContent || '',
    getAttribute(name) { return attrs[name] ?? null; },
    matches(selector) { return selector.includes('button'); },
    closest(selector) {
      if (attrs.inPromptBox && selector === 'ms-prompt-box') return {};
      if (attrs.inTestingRequest && selector === '.testing-request') return {};
      return null;
    }
  };
}

test('Gemini provider distinguishes Gemini app and AI Studio frontends', () => {
  assert.equal(geminiInput.frontendFromUrl('https://gemini.google.com/app/abc'), 'gemini');
  assert.equal(geminiInput.frontendFromUrl('https://aistudio.google.com/prompts/new_chat'), 'aistudio');

  const appSelectors = geminiInput.composerSelectors('gemini');
  const studioSelectors = geminiInput.composerSelectors('aistudio');
  assert.ok(appSelectors.some((selector) => selector.includes('ql-editor')));
  assert.ok(studioSelectors.some((selector) => selector.includes('aria-label="Enter a prompt"')));
});

test('AI Studio selectors prioritize current Type something composer and exact Run control', () => {
  const composerSelectors = geminiInput.composerSelectors('aistudio');
  const sendSelectors = geminiInput.sendSelectors('aistudio');
  assert.ok(composerSelectors.indexOf('textarea[aria-label="Type something"]') <= 1);
  assert.ok(sendSelectors.slice(0, 3).some((selector) => selector.includes('button.run-button[aria-label="Run"]')));
});

test('Gemini app send scoring prefers Send and rejects voice/upload controls', () => {
  const send = control({ 'aria-label': 'Send message' }, 'send-button');
  const mic = control({ 'aria-label': 'Microphone' });
  const upload = control({ 'aria-label': 'Upload file' });

  assert.ok(geminiInput.sendControlScore(send, 'gemini') >= 200);
  assert.equal(geminiInput.sendControlScore(mic, 'gemini'), -1000);
  assert.equal(geminiInput.sendControlScore(upload, 'gemini'), -1000);
});

test('AI Studio send scoring prefers enabled Run and rejects disabled Run', () => {
  const run = control({ 'aria-label': 'Run', type: 'submit', inPromptBox: true }, 'run-button');
  const disabledRun = control({ 'aria-label': 'Run', inPromptBox: true }, 'run-button');
  disabledRun.disabled = true;
  const camera = control({ 'aria-label': 'Webcam' });

  assert.ok(geminiInput.sendControlScore(run, 'aistudio') >= 300);
  assert.equal(geminiInput.sendControlScore(disabledRun, 'aistudio'), -1000);
  assert.equal(geminiInput.sendControlScore(camera, 'aistudio'), -1000);
});

test('AI Studio testing-request Run control gets stronger local score', () => {
  const localRun = control({ 'aria-label': 'Run', inTestingRequest: true }, 'run-button');
  const globalRun = control({ 'aria-label': 'Run' }, 'run-button');
  assert.ok(
    geminiInput.sendControlScore(localRun, 'aistudio')
      > geminiInput.sendControlScore(globalRun, 'aistudio')
  );
});

test('AI Studio user turn counting recognizes stable User ownership markers', () => {
  const turns = [
    {
      className: '',
      getAttribute: () => null,
      querySelector: (selector) => selector.includes('data-turn-role="User"') ? {} : null
    },
    {
      className: 'model',
      getAttribute: () => null,
      querySelector: () => null
    }
  ];
  assert.equal(geminiInput.aiStudioUserTurnCount({ querySelectorAll: () => turns }), 1);
});

test('Gemini input visible allows elements without geometry in hidden tabs', () => {
  const previousDocument = global.document;
  global.document = { hidden: true };
  const element = {
    getBoundingClientRect: () => ({ width: 0, height: 0 })
  };
  try {
    assert.equal(geminiInput.visible(element), true);
  } finally {
    global.document = previousDocument;
  }
});

function composerFixture() {
  const filename = require.resolve('../extension/content/gemini-input.js');
  const events = [], selected = [];
  const range = { selectNodeContents(el) { selected.push(el); } };
  const document = {
    createRange: () => range, createElement: tag => ({ tag }), execCommand: () => false,
    querySelectorAll: () => []
  };
  const ctx = {
    document, window: {}, location: { href: 'https://gemini.google.com/app/example' }, URL,
    getComputedStyle: el => ({ display: el.hidden ? 'none' : 'block' }),
    getSelection: () => ({ removeAllRanges() { selected.length = 1; }, addRange(r) { selected.push(r); } }),
    InputEvent: class { constructor(type, options) { this.type = type; Object.assign(this, options); } },
    Event: class { constructor(type) { this.type = type; } }
  };
  require('node:vm').runInNewContext(require('node:fs').readFileSync(filename, 'utf8'), ctx, { filename });
  const editor = {
    focus() {}, children: [], appendChild(p) { this.children.push(p); },
    dispatchEvent(event) { events.push([event.type, event.data]); }
  };
  return { api: ctx.BrowserAiBridgeGeminiInput, editor, ctx, events, selected, range };
}

test('Gemini rich text preserves blank lines and literal markup when native insertion fails', () => {
  const { api, editor, ctx, selected, range, events } = composerFixture();
  const text = 'one\n\n<tag> & two\n';
  editor.isContentEditable = true;
  editor.textContent = 'stale';
  api.setComposerText(editor, text);
  assert.deepEqual(selected, [editor, range]);
  assert.equal(editor.textContent, '');
  assert.deepEqual(editor.children.map(child => [child.tag, child.textContent]),
    [['p', 'one'], ['p', ''], ['p', '<tag> & two'], ['p', '']]);
  assert.deepEqual(events, [['beforeinput', text], ['input', text], ['change', undefined]]);
  ctx.document.execCommand = (op, ui, value) => {
    assert.deepEqual([op, ui, value], ['insertText', false, 'native']);
    return true;
  };
  editor.children = [];
  api.setComposerText(editor, 'native');
  assert.equal(editor.children.length, 0);
  editor.isContentEditable = false;
  assert.throws(() => api.setComposerText(editor, 'ignored'), /Unsupported/);
});

test('Gemini uses the native textarea setter and still signals a change without InputEvent', () => {
  const { api, editor, ctx, events } = composerFixture();
  const writes = [];
  Object.setPrototypeOf(editor, {
    set value(text) { writes.push(text); this.stored = text; }, get value() { return this.stored; }
  });
  editor.tagName = 'textarea';
  delete ctx.InputEvent;
  api.setComposerText(editor, 'first\nsecond');
  assert.deepEqual(writes, ['first\nsecond']);
  assert.deepEqual(events.map(([type]) => type), ['input', 'change']);
  assert.equal(api.composerContainsText(editor, 'first   second'), true);
  assert.equal(api.composerContainsText(editor, '  '), false);
  assert.equal(api.composerContainsText(editor, 'wrong'), false);
});

test('AI Studio prefers the local enabled Run over page-wide controls and skips hidden composers', () => {
  const { api, editor, ctx } = composerFixture();
  ctx.location.href = 'https://aistudio.google.com/prompts/new_chat';
  const local = control({ 'aria-label': 'Run prompt' });
  const other = control({ 'aria-label': 'Run', inTestingRequest: true }, 'run-button');
  const voice = control({ 'aria-label': 'Run voice' });
  const scope = { querySelectorAll: () => [voice, local, local] };
  editor.closest = selector => selector === '.testing-request' ? scope : null;
  ctx.document.querySelectorAll = () => [{ hidden: true }, editor];
  assert.equal(api.findComposer(), editor);
  ctx.document.querySelectorAll = () => [voice, other, other];
  assert.equal(api.findSendControl(editor), local);
  local.disabled = true;
  assert.equal(api.findSendControl(editor), other);
  assert.equal(api.rankedSendControls().length, 1);
  other.disabled = true;
  assert.equal(api.findSendControl(editor), null);
  const run = control({ 'aria-label': 'Run prompt' }, 'run-button');
  const generic = control({ 'aria-label': 'Run' });
  scope.querySelectorAll = () => [generic, run];
  assert.equal(api.findSendControl(editor), run);
});

test('AI Studio generation detection does not use page-wide aria-busy state', () => {
  const previousDocument = global.document;
  const seen = [];
  global.document = {
    querySelectorAll(selector) {
      seen.push(selector);
      return [];
    }
  };
  try {
    assert.equal(geminiInput.generationLooksActive('aistudio'), false);
    assert.equal(seen.some((selector) => selector.includes('aria-busy')), false);
    assert.equal(seen.some((selector) => selector.includes('ms-run-button')), true);
  } finally {
    global.document = previousDocument;
  }
});

test('AI Studio completion can detect an enabled Run control without foreground geometry', () => {
  const previousDocument = global.document;
  const run = control({ 'aria-label': 'Run', type: 'submit', inPromptBox: true }, 'run-button');
  run.getBoundingClientRect = () => ({ width: 0, height: 0 });
  global.document = {
    querySelectorAll(selector) {
      return selector.includes('Run') ? [run] : [];
    }
  };
  try {
    assert.equal(geminiInput.submissionReady('aistudio'), true);
  } finally {
    global.document = previousDocument;
  }
});

test('AI Studio completion recognizes Run control presence even when disabled due to empty composer', () => {
  const previousDocument = global.document;
  const run = control({ 'aria-label': 'Run', inPromptBox: true }, 'run-button');
  run.disabled = true;
  global.document = {
    querySelectorAll(selector) {
      return selector.includes('Run') ? [run] : [];
    },
    querySelector() { return run; }
  };
  try {
    assert.equal(geminiInput.submissionReady('aistudio'), true);
  } finally {
    global.document = previousDocument;
  }
});
