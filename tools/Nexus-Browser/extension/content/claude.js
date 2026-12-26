(() => {
  if (typeof window !== 'undefined' && globalThis.__browserAiBridgeClaudeLoaded) return;
  if (typeof window !== 'undefined') globalThis.__browserAiBridgeClaudeLoaded = true;

  const input = globalThis.BrowserAiBridgeClaudeInput
    || (typeof module !== 'undefined' && module.exports ? require('./claude-input.js') : null);
  const answer = globalThis.BrowserAiBridgeClaudeAnswer
    || (typeof module !== 'undefined' && module.exports ? require('./claude-answer.js') : null);

  if (!input || !answer) throw new Error('Claude bridge modules were not loaded in the expected order.');

  const responseWatcher = globalThis.BrowserAiBridgeProviderResponseWatcher
    || (typeof module !== 'undefined' && module.exports ? require('./provider-response-watcher.js') : null);
  const helpers = globalThis.BrowserAiBridgeProviderContentHelpers
    || (typeof module !== 'undefined' && module.exports ? require('./provider-content-helpers.js') : null);
  if (!responseWatcher || !helpers) throw new Error('Provider response watcher was not loaded in the expected order.');

  const emit = (payload) => { try { chrome.runtime.sendMessage(payload); } catch {} };
  const { watchResponse, stopWatcher } = responseWatcher.createResponseWatcher({ input, answer, emit });
  const dispatchComposerEnter = (composer) => helpers.dispatchComposerEnter(composer);
  const waitForComposerText = (composer, text, timeoutMs = 700) => helpers.waitUntil(() => input.composerContainsText(composer, text), timeoutMs, 40);
  const waitForPromptDeparture = (composer, text, timeoutMs = 1600) => helpers.waitUntil(() => !input.composerContainsText(composer, text), timeoutMs, 50);

  async function submitPrompt(requestId, text, { qualification = null } = {}) {
    const composer = input.findComposer();
    if (!composer) {
      throw new Error('Claude composer was not found. Expected [data-testid="chat-input"] or a visible ProseMirror textbox.');
    }

    const beforeNodes = answer.assistantNodes();
    const baseline = {
      count: beforeNodes.length,
      text: answer.getTurnAssistantText(beforeNodes, beforeNodes.length)
    };

    input.setComposerText(composer, text);
    if (!(await waitForComposerText(composer, text))) {
      throw new Error('Claude composer did not retain the prompt text after insertion.');
    }

    const sendControl = await helpers.waitUntil(() => input.findSendControl(composer), 1500, 50);

    const exactOnce = qualification?.exactOnce === true;
    watchResponse(requestId, baseline);
    if (sendControl) {
      if (input.isUnsafeSendControl?.(sendControl)) {
        stopWatcher(requestId);
        throw new Error('Refusing to click a Claude voice/upload control as the send button.');
      }
      sendControl.click();
      if (!exactOnce) return;
      const departed = await waitForPromptDeparture(composer, text);
      if (departed) return;
      stopWatcher(requestId);
      throw new Error('Claude qualification prompt was not committed after the single allowed send-button click.');
    }

    dispatchComposerEnter(composer);
    if (exactOnce) {
      const departed = await waitForPromptDeparture(composer, text);
      if (!departed) {
        stopWatcher(requestId);
        throw new Error('Claude qualification prompt was not committed after the single allowed Enter submission.');
      }
    }
  }

  helpers.attachStandardBridgeListener({
    adapter: 'claude',
    answer,
    isGenerating: () => input.generationLooksActive(),
    submitPrompt,
    stopWatcher,
    emit
  });

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {
      ...input,
      ...answer,
      watchResponse,
      submitPrompt,
      stopWatcher,
      dispatchComposerEnter,
      waitForComposerText,
      waitForPromptDeparture
    };
  }
})();
