const test = require('node:test');
const assert = require('node:assert/strict');
const geminiAnswer = require('../extension/content/gemini-answer.js');

test('Gemini answer adapter distinguishes both Google frontends', () => {
  assert.equal(geminiAnswer.frontendFromUrl('https://gemini.google.com/app/abc'), 'gemini');
  assert.equal(geminiAnswer.frontendFromUrl('https://aistudio.google.com/prompts/new_chat'), 'aistudio');
});

test('Gemini app ownership rejects user-query and accepts model-response ancestry', () => {
  const user = { tagName: 'USER-QUERY', className: '', parentElement: null, getAttribute() { return null; } };
  const assistantTurn = { tagName: 'MODEL-RESPONSE', className: '', parentElement: null, getAttribute() { return null; } };
  const assistantText = { tagName: 'DIV', className: '', parentElement: assistantTurn, getAttribute() { return null; } };

  assert.equal(geminiAnswer.isUserOwned(user, 'gemini'), true);
  assert.equal(geminiAnswer.isAssistantOwned(assistantText, 'gemini'), true);
  assert.equal(geminiAnswer.isAssistantOwned(user, 'gemini'), false);
});

test('AI Studio ownership uses the surrounding model turn and rejects user turns', () => {
  const modelTurn = {
    tagName: 'MS-CHAT-TURN',
    className: 'model render',
    parentElement: null,
    matches() { return false; },
    querySelector() { return null; },
    getAttribute() { return null; }
  };
  const userTurn = {
    tagName: 'MS-CHAT-TURN',
    className: 'user render',
    parentElement: null,
    matches() { return false; },
    querySelector(selector) { return selector.includes('User') ? {} : null; },
    getAttribute() { return null; }
  };
  const modelNode = { tagName: 'DIV', className: '', parentElement: modelTurn, getAttribute() { return null; } };
  const userNode = { tagName: 'DIV', className: '', parentElement: userTurn, getAttribute() { return null; } };

  assert.equal(geminiAnswer.isAssistantOwned(modelNode, 'aistudio'), true);
  assert.equal(geminiAnswer.isUserOwned(userNode, 'aistudio'), true);
  assert.equal(geminiAnswer.isAssistantOwned(userNode, 'aistudio'), false);
});

test('AI Studio ownership normalizes lowercase role attributes used by the live UI', () => {
  const makeTurn = (role) => ({
    tagName: 'MS-CHAT-TURN',
    className: 'ng-star-inserted',
    parentElement: null,
    querySelector() { return null; },
    getAttribute(name) { return name === 'data-turn-role' ? role : null; }
  });
  const modelTurn = makeTurn('model');
  const userTurn = makeTurn('user');
  const modelNode = { tagName: 'DIV', className: '', parentElement: modelTurn, getAttribute() { return null; } };
  const userNode = { tagName: 'DIV', className: '', parentElement: userTurn, getAttribute() { return null; } };

  assert.equal(geminiAnswer.aiStudioTurnRole(modelTurn), 'model');
  assert.equal(geminiAnswer.isAssistantOwned(modelNode, 'aistudio'), true);
  assert.equal(geminiAnswer.isUserOwned(userNode, 'aistudio'), true);
  assert.equal(geminiAnswer.isAssistantOwned(userNode, 'aistudio'), false);
});

test('Gemini answer normalization strips Gemini said even after rendered leading whitespace', () => {
  assert.equal(
    geminiAnswer.normalizeText('\n   Gemini said\nHey Drift! What are you working on today?'),
    'Hey Drift! What are you working on today?'
  );
});

test('AI Studio fallback cleanup removes model timestamp and timing artifacts', () => {
  assert.equal(
    geminiAnswer.cleanAiStudioFallbackText('Model 6:00 AM\nI am doing well, thank you!\n2s\n2s'),
    'I am doing well, thank you!'
  );
  assert.equal(geminiAnswer.cleanAiStudioFallbackText('2s'), '');
  assert.equal(geminiAnswer.isTimingOnlyText(' 2s '), true);
  assert.equal(geminiAnswer.cleanAiStudioFallbackText('Model 6:53 AM\nThinking'), '');
  assert.equal(geminiAnswer.cleanAiStudioFallbackText('Thinking...'), '');
  assert.equal(geminiAnswer.cleanAiStudioFallbackText('Thinking\n\nActual response here'), 'Actual response here');
  assert.equal(
    geminiAnswer.cleanAiStudioFallbackText(
      'Model 7:10 AM\nTest successful! All systems operational.\ninfo\nGoogle AI models may make mistakes, so double-check outputs.\nUse Arrow Up and Arrow Down to select a turn, Enter to jump to it, and Escape to return to the chat.'
    ),
    'Test successful! All systems operational.'
  );
});

test('AI Studio thought nodes are excluded from answer candidates', () => {
  const thoughtNode = {
    innerText: 'Interpreting the Discrepancy',
    closest(selector) {
      return selector.includes('ms-thought-viewer') ? {} : null;
    }
  };
  const answerNode = {
    innerText: 'Final answer only',
    closest() { return null; }
  };

  assert.equal(geminiAnswer.isAiStudioThoughtNode(thoughtNode), true);
  assert.equal(geminiAnswer.isAiStudioThoughtNode(answerNode), false);
});

test('Gemini captures only new assistant turns and preserves the language of fenced code', () => {
  const { createMockNode } = require('./helpers/mock-dom.js');
  const turn = (...children) => createMockNode({ tag: 'model-response', children });
  const old = turn('previous result');
  const user = createMockNode({ tag: 'user-query', children: ['private prompt'] });
  const answer = turn('Gemini said: First part', { tag: 'button', children: ['Copy'] },
    { tag: 'span', attrs: { 'aria-hidden': 'true' }, children: ['Hidden'] });
  const code = turn({ tag: 'pre', children: [
    { tag: 'code', attrs: { class: 'language-js' }, children: ['const x = 2;'] }
  ] });
  const root = { querySelectorAll: () => [old, user, answer, code] };
  const nodes = geminiAnswer.assistantNodes(root, 'gemini');
  assert.deepEqual(nodes, [old, answer, code]);
  assert.equal(geminiAnswer.getTurnAssistantText([], 1, 'gemini'), '');
  assert.equal(geminiAnswer.getTurnAssistantText(null, 1, 'gemini'), '');
  const fenced = '```js\nconst x = 2;\n```';
  assert.equal(geminiAnswer.getTurnAssistantText(nodes, 1, 'gemini'), 'First part\n\n' + fenced);
  assert.equal(geminiAnswer.getTurnAssistantText(nodes, 0, 'gemini'), fenced);
  assert.equal(geminiAnswer.getTurnAssistantText(nodes, nodes.length, 'gemini'), fenced);
  assert.equal(geminiAnswer.assistantText(user, 'gemini'), '');
});

test('AI Studio reads nested output once, excludes thought and timing rows, and cleans fallback text', () => {
  const { createMockNode } = require('./helpers/mock-dom.js');
  const paragraph = text => createMockNode({ tag: 'p', children: [text] });
  const wrapper = createMockNode({ tag: 'div' });
  const result = wrapper.appendChild(paragraph('First result'));
  const thought = paragraph('internal content');
  thought.closest = selector => selector === geminiAnswer.AISTUDIO_THOUGHT_ANCESTOR ? {} : null;
  const fallback = paragraph('Model 10:15 AM\nFallback answer\n1.3s');
  let rows = [wrapper, result, thought, paragraph('2.8s'), paragraph('Second result')];
  const turn = { querySelectorAll: () => rows, querySelector: () => fallback };
  assert.equal(geminiAnswer.aiStudioTurnText(turn), 'First result\n\nSecond result');
  rows = [thought, paragraph('2.8s')];
  assert.equal(geminiAnswer.aiStudioTurnText(turn), 'Fallback answer');
});
