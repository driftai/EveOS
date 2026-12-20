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
  if (!responseWatcher) throw new Error('Provider response watcher was not loaded in the expected order.');

  function emit(payload) {
    try { chrome.runtime.sendMessage(payload); } catch {}
  }

  const { watchResponse, stopWatcher } = responseWatcher.createResponseWatcher({ input, answer, emit });

  function dispatchComposerEnter(composer) {
    const keyOptions = {
      key: 'Enter',
      code: 'Enter',
      keyCode: 13,
      which: 13,
      bubbles: true,
      cancelable: true
    };
    composer.dispatchEvent(new KeyboardEvent('keydown', keyOptions));
    composer.dispatchEvent(new KeyboardEvent('keypress', keyOptions));
    composer.dispatchEvent(new KeyboardEvent('keyup', keyOptions));
  }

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
    let sendControl = null;
    const started = Date.now();
    while (Date.now() - started < 1500) {
      sendControl = input.findSendControl(composer);
      if (sendControl) break;
      await new Promise((resolve) => setTimeout(resolve, 50));
    }

    const exactOnce = qualification?.exactOnce === true;
    const composerText = () => String(composer?.value ?? composer?.innerText ?? composer?.textContent ?? '').replace(/\s+/g, ' ').trim();
    const departed = async () => {
      const wanted = String(text || '').replace(/\s+/g, ' ').trim();
      const deadline = Date.now() + 1500;
      while (Date.now() < deadline) {
        if (!composerText().includes(wanted)) return true;
        await new Promise((resolve) => setTimeout(resolve, 50));
      }
      return !composerText().includes(wanted);
    };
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

  if (typeof chrome !== 'undefined' && chrome.runtime?.onMessage) {
    chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
      if (msg.type === 'bridge_ping') {
        sendResponse({ ok: true, adapter: 'grok' });
        return;
      }
      if (msg.type === 'capture_latest') {
        const text = answer.latestAssistantText();
        const isGenerating = !!input.generationLooksActive();
        sendResponse({
          ok: true,
          text,
          isGenerating,
          generationState: isGenerating ? 'active' : 'idle',
          observedAt: Date.now(),
          completenessHint: isGenerating ? 'unknown' : 'settled'
        });
        return;
      }
      if (msg.type === 'send_prompt') {
        submitPrompt(msg.requestId, msg.text, { qualification: msg.qualification || null })
          .then(() => sendResponse({ ok: true }))
          .catch((error) => {
            stopWatcher(msg.requestId);
            emit({ type: 'adapter_error', requestId: msg.requestId, code: 'PROMPT_SEND_FAILED', message: error.message });
            sendResponse({ ok: false, error: error.message });
          });
        return true;
      }
    });
  }

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = { ...input, ...answer, watchResponse, submitPrompt, stopWatcher, dispatchComposerEnter };
  }
})();
