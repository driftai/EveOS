(() => {
  // Share capture lifecycle, not provider input or submission decisions.
  function createResponseWatcher({
    input,
    answer,
    emit,
    readTurn = null,
    isGenerating: checkGenerating = null,
    observerOptions = null,
    reliableSettleMs = 1500,
    noSignalSettleMs = 15000,
    onFinalize = null
  }) {
    const active = new Map();
    const GENERATION_HEARTBEAT_MS = 15000;

    function stopWatcher(requestId) {
      const watcher = active.get(requestId);
      if (!watcher) return;
      watcher.observer?.disconnect();
      clearInterval(watcher.timer);
      clearTimeout(watcher.timeout);
      active.delete(requestId);
    }

    function reportGenerationActivity(watcher, requestId, isGenerating, force = false) {
      const stamp = Date.now();
      const state = isGenerating ? 'active' : 'idle';
      if (isGenerating) {
        if (!force && watcher.lastGenerationState === 'active'
            && stamp - watcher.lastHeartbeatAt < GENERATION_HEARTBEAT_MS) return;
      } else if (!force && watcher.lastGenerationState !== 'active') {
        return;
      }
      watcher.lastGenerationState = state;
      watcher.lastHeartbeatAt = stamp;
      emit({ type: 'response_activity', requestId, isGenerating, generationState: state, observedAt: stamp });
    }

    function watchResponse(requestId, baseline) {
      const watcher = {
        baselineCount: baseline.count,
        baselineText: baseline.text,
        baseline,
        lastText: '',
        lastChangedAt: Date.now(),
        started: false,
        sawGenerating: false,
        generatingEndedAt: 0,
        lastHeartbeatAt: 0,
        lastGenerationState: 'unknown',
        observer: null,
        timer: null,
        timeout: null
      };

      function currentTurn() {
        if (typeof readTurn === 'function') return readTurn(watcher);
        const nodes = answer.assistantNodes();
        const text = nodes.length ? answer.getTurnAssistantText(nodes, watcher.baselineCount) : '';
        return { nodes, text };
      }

      function finalize() {
        const finalText = currentTurn().text || watcher.lastText;
        if (typeof onFinalize === 'function') onFinalize(requestId, finalText, watcher);
        else emit({ type: 'response_final', requestId, text: finalText });
        stopWatcher(requestId);
      }

      function sample() {
        const { nodes, text } = currentTurn();
        const isGenerating = typeof checkGenerating === 'function'
          ? !!checkGenerating({ nodes, text, watcher })
          : !!input.generationLooksActive();
        reportGenerationActivity(watcher, requestId, isGenerating);
        if (isGenerating) {
          watcher.sawGenerating = true;
          watcher.generatingEndedAt = 0;
        } else if (watcher.sawGenerating && !watcher.generatingEndedAt) {
          watcher.generatingEndedAt = Date.now();
          reportGenerationActivity(watcher, requestId, false, true);
        }

        if (!nodes.length) return;
        const isNewNode = nodes.length > watcher.baselineCount;
        const changedExisting = text && text !== watcher.baselineText;
        if (!isNewNode && !changedExisting && !watcher.started) return;
        if (!text) return;

        watcher.started = true;
        if (text !== watcher.lastText) {
          watcher.lastText = text;
          watcher.lastChangedAt = Date.now();
          emit({ type: 'response_partial', requestId, text });
          return;
        }

        if (isGenerating) return;
        const now = Date.now();
        const stableFor = now - watcher.lastChangedAt;
        if (watcher.sawGenerating) {
          if (watcher.generatingEndedAt && now - watcher.generatingEndedAt >= reliableSettleMs && stableFor >= reliableSettleMs) return finalize();
          return;
        }
        const settleLimit = typeof noSignalSettleMs === 'function' ? noSignalSettleMs(watcher.lastText, watcher) : noSignalSettleMs;
        if (stableFor >= settleLimit) finalize();
      }

      watcher.observer = new MutationObserver(sample);
      watcher.observer.observe(document.body, observerOptions || { subtree: true, childList: true, characterData: true });
      watcher.timer = setInterval(sample, 400);
      watcher.timeout = null;
      active.set(requestId, watcher);
    }
    return { watchResponse, stopWatcher };
  }

  const api = { createResponseWatcher };
  globalThis.BrowserAiBridgeProviderResponseWatcher = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})();
