(() => {
  if (typeof window !== 'undefined' && globalThis.__browserAiBridgeHarkLoaded) return;
  if (typeof window !== 'undefined') globalThis.__browserAiBridgeHarkLoaded = true;

  const input = globalThis.BrowserAiBridgeHarkInput
    || (typeof module !== 'undefined' && module.exports ? require('./hark-input.js') : null);
  const answer = globalThis.BrowserAiBridgeHarkAnswer
    || (typeof module !== 'undefined' && module.exports ? require('./hark-answer.js') : null);
  const helpers = globalThis.BrowserAiBridgeProviderContentHelpers
    || (typeof module !== 'undefined' && module.exports ? require('./provider-content-helpers.js') : null);
  if (!input || !answer || !helpers) throw new Error('Hark bridge modules were not loaded in the expected order.');

  const active = new Map();
  const GENERATION_HEARTBEAT_MS = 15000;
  const emit = (payload) => { try { chrome.runtime.sendMessage(payload); } catch {} };

  function escapeRegExp(value) {
    return String(value || '').replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  }

  function stripPromptEcho(value, prompt) {
    const text = String(value || '').trim();
    const echo = String(prompt || '').trim();
    if (!text || !echo) return text;
    const pattern = escapeRegExp(echo).replace(/\s+/g, '\\s+');
    const match = text.match(new RegExp(`^${pattern}(?=$|\\s|[:—–-])`));
    if (!match) return text;
    return text.slice(match[0].length).replace(/^[\s:—–-]+/, '').trim();
  }

  function stopWatcher(requestId) {
    const watcher = active.get(requestId);
    if (!watcher) return;
    watcher.observer?.disconnect();
    clearInterval(watcher.timer);
    active.delete(requestId);
  }

  function stopStaleWatchers(exceptRequestId = null) {
    for (const requestId of [...active.keys()]) {
      if (requestId !== exceptRequestId) stopWatcher(requestId);
    }
  }

  function reportGenerationActivity(watcher, requestId, isGenerating, force = false) {
    const stamp = Date.now();
    const state = isGenerating ? 'active' : 'idle';
    if (isGenerating) {
      if (!force && watcher.lastGenerationState === 'active'
          && stamp - watcher.lastHeartbeatAt < GENERATION_HEARTBEAT_MS) return;
    } else if (!force && watcher.lastGenerationState !== 'active') return;
    watcher.lastGenerationState = state;
    watcher.lastHeartbeatAt = stamp;
    emit({ type: 'response_activity', requestId, isGenerating, generationState: state, observedAt: stamp });
  }

  function watchResponse(requestId, baseline, promptText = '') {
    const watcher = {
      baselineCount: baseline.count,
      baselineText: baseline.text,
      promptText: String(promptText || ''),
      lastText: '',
      lastChangedAt: Date.now(),
      started: false,
      sawGenerating: false,
      generatingEndedAt: 0,
      lastHeartbeatAt: 0,
      lastGenerationState: 'unknown',
      observer: null,
      timer: null
    };

    function current() {
      const nodes = answer.assistantNodes(document);
      const rawText = answer.getTurnAssistantText(nodes, watcher.baselineCount);
      return {
        nodes,
        text: stripPromptEcho(rawText, watcher.promptText)
      };
    }

    function finalize() {
      const sample = current();
      const text = sample.text || watcher.lastText;
      if (!text) return;
      emit({ type: 'response_final', requestId, text });
      stopWatcher(requestId);
    }

    function sample() {
      const isGenerating = input.generationLooksActive();
      reportGenerationActivity(watcher, requestId, isGenerating);
      if (isGenerating) {
        watcher.sawGenerating = true;
        watcher.generatingEndedAt = 0;
      } else if (watcher.sawGenerating && !watcher.generatingEndedAt) {
        watcher.generatingEndedAt = Date.now();
        reportGenerationActivity(watcher, requestId, false, true);
      }

      const { nodes, text } = current();
      if (!nodes.length || !text) return;
      const newNode = nodes.length > watcher.baselineCount;
      const changedExisting = text !== watcher.baselineText;
      if (!watcher.started && !newNode && !changedExisting) return;
      watcher.started = true;

      if (text !== watcher.lastText) {
        watcher.lastText = text;
        watcher.lastChangedAt = Date.now();
        emit({ type: 'response_partial', requestId, text });
        return;
      }
      if (isGenerating) return;

      const stableFor = Date.now() - watcher.lastChangedAt;
      if (watcher.sawGenerating && watcher.generatingEndedAt
          && Date.now() - watcher.generatingEndedAt >= 1500 && stableFor >= 1500) {
        finalize();
        return;
      }
      // Hark may not expose an explicit streaming/stop state. Stable text is a conservative fallback.
      if (!watcher.sawGenerating && stableFor >= 8000) finalize();
    }

    watcher.observer = new MutationObserver(sample);
    watcher.observer.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true });
    watcher.timer = setInterval(sample, 400);
    active.set(requestId, watcher);
  }

  const waitForComposerText = (composer, text, timeoutMs = 1000) => helpers.waitUntil(() => input.composerContainsText(composer, text), timeoutMs, 40);
  const waitForDeparture = (composer, text, timeoutMs = 1800) => helpers.waitUntil(() => !input.composerContainsText(composer, text), timeoutMs, 50);
  const waitForSendControl = (composer, timeoutMs = 1500) => helpers.waitUntil(() => input.findSendControl(composer), timeoutMs, 50);
  function dispatchEnter(composer) {
    composer.focus?.();
    helpers.dispatchComposerEnter(composer, { composed: true });
  }

  async function submitPrompt(requestId, text, { qualification = null } = {}) {
    stopStaleWatchers(requestId);
    const composer = input.findComposer();
    if (!composer) {
      throw new Error('Hark composer was not found on this chat/project page. Keep an authenticated Hark chat or project workspace open and retry.');
    }

    const beforeNodes = answer.assistantNodes(document);
    const baseline = {
      count: beforeNodes.length,
      text: answer.getTurnAssistantText(beforeNodes, beforeNodes.length)
    };

    input.setComposerText(composer, text);
    if (!(await waitForComposerText(composer, text))) {
      throw new Error('Hark composer did not retain the prompt text after insertion.');
    }

    watchResponse(requestId, baseline, text);
    const exactOnce = qualification?.exactOnce === true;
    const sendControl = await waitForSendControl(composer);
    if (sendControl) {
      sendControl.click();
      if (!exactOnce || await waitForDeparture(composer, text)) return;
      stopWatcher(requestId);
      throw new Error('Hark qualification prompt was not committed after the single allowed send-button click.');
    }

    dispatchEnter(composer);
    if (exactOnce && !(await waitForDeparture(composer, text))) {
      stopWatcher(requestId);
      throw new Error('Hark qualification prompt was not committed after the single allowed Enter submission.');
    }
  }

  helpers.attachStandardBridgeListener({
    adapter: 'hark',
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
      stripPromptEcho,
      watchResponse,
      submitPrompt,
      stopWatcher,
      stopStaleWatchers,
      waitForComposerText,
      waitForDeparture,
      waitForSendControl,
      dispatchEnter
    };
  }
})();
