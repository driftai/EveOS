(() => {
  if (typeof window !== 'undefined' && globalThis.__browserAiBridgeDeepSeekLoaded) return;
  if (typeof window !== 'undefined') globalThis.__browserAiBridgeDeepSeekLoaded = true;

  const input = globalThis.BrowserAiBridgeDeepSeekInput
    || (typeof module !== 'undefined' && module.exports ? require('./deepseek-input.js') : null);
  const answer = globalThis.BrowserAiBridgeDeepSeekAnswer
    || (typeof module !== 'undefined' && module.exports ? require('./deepseek-answer.js') : null);

  if (!input || !answer) throw new Error('DeepSeek bridge modules were not loaded in the expected order.');

  const responseWatcher = globalThis.BrowserAiBridgeProviderResponseWatcher
    || (typeof module !== 'undefined' && module.exports ? require('./provider-response-watcher.js') : null);
  const helpers = globalThis.BrowserAiBridgeProviderContentHelpers
    || (typeof module !== 'undefined' && module.exports ? require('./provider-content-helpers.js') : null);
  if (!responseWatcher || !helpers) throw new Error('Provider response watcher was not loaded in the expected order.');

  const emit = (payload) => { try { chrome.runtime.sendMessage(payload); } catch {} };
  const { watchResponse, stopWatcher } = responseWatcher.createResponseWatcher({ input, answer, emit });

  async function submitPrompt(requestId, text, { qualification = null } = {}) {
    const composer = input.findComposer();
    if (!composer) {
      throw new Error('DeepSeek composer was not found. Expected #chat-input, a visible textarea, or a contenteditable textbox.');
    }

    const beforeNodes = answer.assistantNodes();
    const baseline = {
      count: beforeNodes.length,
      text: answer.getTurnAssistantText(beforeNodes, beforeNodes.length)
    };

    input.setComposerText(composer, text);
    const sendControl = await helpers.waitUntil(() => input.findSendControl(composer), 1200, 50);

    const exactOnce = qualification?.exactOnce === true;
    const wanted = String(text || '').replace(/\s+/g, ' ').trim();
    const departed = () => helpers.waitUntil(() => !helpers.normalizedComposerText(composer).includes(wanted), 1500, 50);
    watchResponse(requestId, baseline);

    if (sendControl) {
      sendControl.click();
      if (!exactOnce || await departed()) return;
      stopWatcher(requestId);
      throw new Error('DeepSeek qualification prompt was not committed after the single allowed send-button click.');
    }

    helpers.dispatchComposerEnter(composer);
    if (exactOnce && !(await departed())) {
      stopWatcher(requestId);
      throw new Error('DeepSeek qualification prompt was not committed after the single allowed Enter submission.');
    }
  }

  helpers.attachStandardBridgeListener({
    adapter: 'deepseek',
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
      stopWatcher
    };
  }
})();
