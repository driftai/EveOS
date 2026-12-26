(() => {
  if (typeof window !== 'undefined' && globalThis.__browserAiBridgeGrokLoaded) return;
  if (typeof window !== 'undefined') globalThis.__browserAiBridgeGrokLoaded = true;

  const input = globalThis.BrowserAiBridgeGrokInput
    || (typeof module !== 'undefined' && module.exports ? require('./grok-input.js') : null);
  const answer = globalThis.BrowserAiBridgeGrokAnswer
    || (typeof module !== 'undefined' && module.exports ? require('./grok-answer.js') : null);

  if (!input || !answer) throw new Error('Grok bridge modules were not loaded in the expected order.');

  const responseWatcher = globalThis.BrowserAiBridgeProviderResponseWatcher
    || (typeof module !== 'undefined' && module.exports ? require('./provider-response-watcher.js') : null);
  const helpers = globalThis.BrowserAiBridgeProviderContentHelpers
    || (typeof module !== 'undefined' && module.exports ? require('./provider-content-helpers.js') : null);
  if (!responseWatcher || !helpers) throw new Error('Provider response watcher was not loaded in the expected order.');

  const emit = (payload) => { try { chrome.runtime.sendMessage(payload); } catch {} };
  const { watchResponse, stopWatcher } = responseWatcher.createResponseWatcher({ input, answer, emit });
  const dispatchComposerEnter = (composer) => helpers.dispatchComposerEnter(composer);

  async function submitPrompt(requestId, text, { qualification = null } = {}) {
    const composer = input.findComposer();
    if (!composer) {
      throw new Error('Grok composer was not found. Expected the Ask Grok anything editor or another visible contenteditable textbox.');
    }

    const beforeNodes = answer.assistantNodes();
    const baseline = {
      count: beforeNodes.length,
      text: answer.getTurnAssistantText(beforeNodes, beforeNodes.length)
    };

    input.setComposerText(composer, text);
    const sendControl = await helpers.waitUntil(() => input.findSendControl(composer), 1500, 50);

    const exactOnce = qualification?.exactOnce === true;
    const wanted = String(text || '').replace(/\s+/g, ' ').trim();
    const departed = () => helpers.waitUntil(() => !helpers.normalizedComposerText(composer).includes(wanted), 1500, 50);
    watchResponse(requestId, baseline);
    if (sendControl) {
      if (input.isUnsafeSendControl?.(sendControl)) {
        stopWatcher(requestId);
        throw new Error('Refusing to click a Grok microphone/voice control as the send button.');
      }
      sendControl.click();
      if (!exactOnce || await departed()) return;
      stopWatcher(requestId);
      throw new Error('Grok qualification prompt was not committed after the single allowed send-button click.');
    }

    dispatchComposerEnter(composer);
    if (exactOnce && !(await departed())) {
      stopWatcher(requestId);
      throw new Error('Grok qualification prompt was not committed after the single allowed Enter submission.');
    }
  }

  helpers.attachStandardBridgeListener({
    adapter: 'grok',
    answer,
    isGenerating: () => input.generationLooksActive(),
    submitPrompt,
    stopWatcher,
    emit
  });

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = { ...input, ...answer, watchResponse, submitPrompt, stopWatcher, dispatchComposerEnter };
  }
})();
