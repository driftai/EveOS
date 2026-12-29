(() => {
  if (typeof window !== 'undefined' && globalThis.__browserAiBridgeChatGptLoaded) return;
  if (typeof window !== 'undefined') globalThis.__browserAiBridgeChatGptLoaded = true;
  const input = globalThis.BrowserAiBridgeChatGptInput || (typeof module !== 'undefined' && module.exports ? require('./chatgpt-input.js') : null);
  const deliveryWatchdogApi = globalThis.BrowserAiBridgeChatGptDeliveryWatchdog || (typeof require === 'function' && typeof module !== 'undefined' && module.exports ? require('./chatgpt-delivery-watchdog.js') : null);
  const answer = globalThis.BrowserAiBridgeChatGptAnswer || (typeof module !== 'undefined' && module.exports ? require('./chatgpt-answer.js') : null);
  const deadline = globalThis.BrowserAiBridgeResponseDeadline || (typeof module !== 'undefined' && module.exports ? require('./response-deadline.js') : null);
  const pageState = globalThis.BrowserAiBridgeChatGptPageState || (typeof module !== 'undefined' && module.exports ? require('./chatgpt-page-state.js') : null);
  const returnApi = globalThis.BrowserAiBridgeChatGptReturn || (typeof module !== 'undefined' && module.exports ? require('./chatgpt-return.js') : null);
  if (!input || !answer || !deadline || !pageState || !deliveryWatchdogApi || !returnApi) throw new Error('ChatGPT bridge modules were not loaded in the expected order.');
  const { DEFAULT_RESPONSE_DEADLINES, nextResponseDeadline, minutes } = deadline;
  const deliveryGuard = deliveryWatchdogApi.createDeliveryWatchdog({ input });
  deliveryWatchdogApi.active = deliveryGuard;
  const manualCommitApi = globalThis.BrowserAiBridgeChatGptManualCommit || (typeof require === 'function' && typeof module !== 'undefined' && module.exports ? require('./chatgpt-manual-commit.js') : null);
  const novaWatchApi = globalThis.BrowserAiBridgeChatGptNovaWatch || (typeof require === 'function' && typeof module !== 'undefined' && module.exports ? require('./chatgpt-novawatch.js') : null);
  const active = new Map(), manualCommit = manualCommitApi?.create({ active, stopWatcher: (id) => stopWatcher(id), emit: (payload) => emit(payload), timers: { setInterval, clearInterval, setTimeout, clearTimeout } });
  const RELIABLE_GENERATION_SETTLE_MS = 1500, STATUS_SIGNAL_SETTLE_MS = 3000, NO_SIGNAL_SETTLE_MS = 5000;
  const INCOMPLETE_NO_SIGNAL_SETTLE_MS = 60000, SUBMIT_ATTEMPT_SETTLE_MS = 2400, SUBMIT_FINAL_SETTLE_MS = 1200;
  const DEX_CONTROL_SEND_WAIT_MS = 12000, GENERATION_HEARTBEAT_MS = 15000;
  const isDexRelay = (id) => /^dex-turn-[A-Za-z0-9-]{8,128}$/.test(String(id || ''));
  const { transientStatusLine, substantiveAssistantText, looksCompleteAssistantText, obviouslyPartialAssistantText, exactReplyExpectation, matchesExactReplyRequest } = pageState;
  const malformedDexControl = (text) => !!globalThis.BrowserAiBridgeDexProviderControlContent?.malformedTrailingCommand?.(text);
  const generationSettleMs = (options) => pageState.generationSettleMs(options, { RELIABLE_GENERATION_SETTLE_MS, STATUS_SIGNAL_SETTLE_MS, INCOMPLETE_NO_SIGNAL_SETTLE_MS });
  function emit(payload) {
    try { return chrome.runtime.sendMessage(payload); } catch { return null; }
  }
  function stopWatcher(requestId) {
    const watcher = active.get(requestId);
    if (!watcher) return;
    watcher.observer?.disconnect();
    clearInterval(watcher.timer);
    clearTimeout(watcher.timeout); manualCommit?.release(watcher);
    active.delete(requestId);
  }
  function reportGenerationActivity(watcher, requestId, isGenerating, force = false) {
    if (watcher.outOfBand) return;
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
      assistantBaseline: baseline.assistantBaseline || null,
      promptCommitted: false,
      finalPending: false, notification: !!baseline.notification, outOfBand: !!baseline.outOfBand,
      deliveryKind: baseline.deliveryKind || null, deliveryTurnKey: baseline.deliveryTurnKey || null,
      deliveryOriginalRequestId: baseline.deliveryOriginalRequestId || null, deliveryReason: baseline.deliveryReason || null,
      baselineText: baseline.text,
      baselineIssues: baseline.issues || new Map(),
      userBaselineCount: Number(baseline.userCount || 0), prompt: String(baseline.prompt || ''),
      lastText: '',
      lastChangedAt: Date.now(),
      startedAt: Date.now(),
      started: false,
      sawGenerating: false,
      sawReliableGenerating: false,
      generatingEndedAt: 0,
      issueFingerprint: null,
      issueSince: 0,
      lastIssue: null,
      lastHeartbeatAt: 0,
      lastGenerationState: 'unknown',
      observer: null,
      timer: null,
      timeout: null
    };
    function finalize({ allowUnpunctuated = false } = {}) {
      const anchored = answer.responseTextForUserPrompt(watcher.prompt, watcher.userBaselineCount);
      const current = substantiveAssistantText(anchored || (watcher.promptCommitted
        ? returnApi.freshReply(answer, watcher.assistantBaseline) : ''));
      const finalText = current || watcher.lastText;
      if (returnApi.trailingReturn(finalText) && !returnApi.exactReturn(finalText, requestId)) return false;
      if (!finalText || (!looksCompleteAssistantText(finalText) && (!allowUnpunctuated || (obviouslyPartialAssistantText(finalText) && !malformedDexControl(finalText))))) return false;
      if (allowUnpunctuated && finalText !== watcher.lastText) { watcher.lastText = finalText; watcher.lastChangedAt = Date.now(); return false; }
      if (watcher.finalPending) return false;
      const observedAt = Date.now();
      watcher.finalPending = true;
      if (watcher.outOfBand) {
        if (watcher.deliveryKind === 'dex-stream-nudge')
          emit({ type: 'nexus_stream_nudge_reply_result', turnKey: watcher.deliveryTurnKey,
            originalRequestId: watcher.deliveryOriginalRequestId, reason: watcher.deliveryReason,
            ok: true, text: finalText });
        stopWatcher(requestId); return true;
      }
      const result = emit({ type: 'response_final', requestId, text: finalText, observedAt, detail: {
        adapterSettleMs: Math.max(0, observedAt - (watcher.generatingEndedAt || watcher.lastChangedAt)),
        stableForMs: Math.max(0, observedAt - watcher.lastChangedAt), reliableGeneration: watcher.sawReliableGenerating,
        returnRequested: returnApi.exactReturn(finalText, requestId)
      } });
      if (result?.then) result.then((receipt) => {
        if (receipt?.ok === true) stopWatcher(requestId);
        else watcher.finalPending = false;
      }).catch(() => { watcher.finalPending = false; });
      else if (result === null) watcher.finalPending = false;
      else stopWatcher(requestId);
      return true;
    }
    function emitProviderIssue(issue) {
      if (!watcher.outOfBand && ['CHATGPT_MESSAGE_STREAM_ERROR', 'CHATGPT_STREAM_CACHE_EXPIRED'].includes(issue.code))
        globalThis.BrowserAiBridgeChatGptStreamNudge?.reportDexError?.(requestId, issue.code);
      if (watcher.outOfBand) {
        if (watcher.deliveryKind === 'dex-stream-nudge')
          emit({ type: 'nexus_stream_nudge_reply_result', turnKey: watcher.deliveryTurnKey, ok: false });
        stopWatcher(requestId); return;
      }
      const observedForMs = watcher.issueSince ? Date.now() - watcher.issueSince : 0;
      if (!watcher.outOfBand) emit({
        type: 'adapter_error',
        requestId,
        code: issue.code || 'CHATGPT_PROVIDER_ERROR',
        message: issue.message || issue.providerText || 'ChatGPT reported an error.',
        detail: {
          category: issue.category || 'provider',
          phase: 'response-capture',
          providerText: issue.providerText || '',
          retryable: !!issue.retryable,
          rebindRecommended: !!issue.rebindRecommended,
          transient: !issue.terminal,
          observedForMs,
          elapsedMs: Date.now() - watcher.startedAt
        }
      });
      stopWatcher(requestId);
    }
    function providerIssueBlocksFinalization() {
      const issue = pageState.findChangedIssue(watcher.baselineIssues);
      if (!pageState.trustedStreamIssue(issue)) {
        if (watcher.issueFingerprint) {
          watcher.issueFingerprint = null;
          watcher.issueSince = 0;
          watcher.lastIssue = null;
          watcher.lastChangedAt = Date.now();
          watcher.generatingEndedAt = 0;
        }
        return false;
      }
      const now = Date.now();
      if (issue.fingerprint !== watcher.issueFingerprint) {
        watcher.issueFingerprint = issue.fingerprint;
        watcher.issueSince = now;
      }
      watcher.lastIssue = issue;
      const graceMs = Number.isFinite(issue.graceMs) ? issue.graceMs : 0;
      if (issue.terminal || now - watcher.issueSince >= graceMs) {
        emitProviderIssue(issue);
      }
      return true;
    }
    function sample() {
      if (watcher.finalPending) return;
      const reportedGenerating = input.generationLooksActive();
      if (reportedGenerating) {
        watcher.sawGenerating = true;
        watcher.sawReliableGenerating = true;
        watcher.generatingEndedAt = 0;
      }
      if (providerIssueBlocksFinalization()) return;
      const anchored = answer.responseTextForUserPrompt(watcher.prompt, watcher.userBaselineCount);
      const rawText = anchored || (watcher.promptCommitted
        ? returnApi.freshReply(answer, watcher.assistantBaseline) : '');
      const text = substantiveAssistantText(rawText);
      if (returnApi.trailingReturn(text) && !returnApi.exactReturn(text, requestId)) return;
      const transientOnly = !!String(rawText || '').trim() && !text;
      // Status-only text belongs to the current prompt: it is visible work,
      // even when ChatGPT's stop-button generation signal is temporarily absent.
      reportGenerationActivity(watcher, requestId, reportedGenerating || transientOnly);
      if (transientOnly) {
        watcher.sawGenerating = true;
        watcher.generatingEndedAt = 0;
        return;
      }
      if (!reportedGenerating && watcher.sawGenerating && !watcher.generatingEndedAt) {
        watcher.generatingEndedAt = Date.now();
      }
      if (!text) return;
      if (watcher.notification) returnApi.rememberNotificationReply(answer, text, watcher.assistantBaseline);
      watcher.started = true;
      if (text !== watcher.lastText) {
        watcher.lastText = text;
        watcher.lastChangedAt = Date.now();
        if (!watcher.outOfBand) emit({ type: 'response_partial', requestId, text });
        return;
      }
      if (reportedGenerating || (obviouslyPartialAssistantText(watcher.lastText) && !malformedDexControl(watcher.lastText))) return;
      const now = Date.now();
      if (returnApi.exactReturn(watcher.lastText, requestId)
          && now - watcher.lastChangedAt >= RELIABLE_GENERATION_SETTLE_MS) {
        finalize(); return;
      }
      const stableFor = now - watcher.lastChangedAt;
      if (watcher.sawGenerating) {
        const settleMs = malformedDexControl(watcher.lastText) ? STATUS_SIGNAL_SETTLE_MS : generationSettleMs({
          sawReliableGenerating: watcher.sawReliableGenerating,
          text: watcher.lastText
        });
        if (
          watcher.generatingEndedAt
          && now - watcher.generatingEndedAt >= settleMs
          && stableFor >= settleMs
        ) finalize({ allowUnpunctuated: !looksCompleteAssistantText(watcher.lastText) });
        return;
      }
      const settleMs = looksCompleteAssistantText(watcher.lastText) || malformedDexControl(watcher.lastText)
        || matchesExactReplyRequest(watcher.prompt, watcher.lastText)
        ? NO_SIGNAL_SETTLE_MS
        : INCOMPLETE_NO_SIGNAL_SETTLE_MS;
      if (stableFor >= settleMs) finalize({ allowUnpunctuated: !looksCompleteAssistantText(watcher.lastText) });
    }

    function handleDeadline() {
      const decision = nextResponseDeadline({
        startedAt: watcher.startedAt,
        isGenerating: input.generationLooksActive() || (watcher.lastGenerationState === 'active'
          && Date.now() - watcher.lastHeartbeatAt < 60000),
        hasText: !!watcher.lastText
      });
      if (decision.action === 'wait') {
        watcher.timeout = setTimeout(handleDeadline, decision.delayMs);
        return;
      }
      if (decision.action === 'finalize') {
        sample();
        if (active.has(requestId)) watcher.timeout = setTimeout(handleDeadline, 15000);
        return;
      }
      if (watcher.lastIssue) {
        emitProviderIssue(watcher.lastIssue);
        return;
      }
      const generating = input.generationLooksActive();
      if (generating) reportGenerationActivity(watcher, requestId, true, true);
      watcher.timeout = setTimeout(handleDeadline, 30000);
    }

    watcher.observer = new MutationObserver(sample);
    watcher.observer.observe(document.body, {
      subtree: true,
      childList: true,
      characterData: true,
      attributes: true,
      attributeFilter: ['aria-busy', 'data-testid', 'role', 'aria-live']
    });
    watcher.timer = setInterval(sample, 350);
    watcher.timeout = setTimeout(handleDeadline, DEFAULT_RESPONSE_DEADLINES.idleTimeoutMs);
    active.set(requestId, watcher);
    return watcher;
  }

  const dispatchComposerEnter = input.dispatchComposerEnter;

  async function waitForComposerText(composer, text, timeoutMs = 900) {
    const started = Date.now();
    while (Date.now() - started < timeoutMs) {
      if (input.composerContainsText(composer, text)) return true;
      await new Promise((resolve) => setTimeout(resolve, 40));
    }
    return input.composerContainsText(composer, text);
  }

  async function waitForPromptDeparture(composer, text, timeoutMs = SUBMIT_ATTEMPT_SETTLE_MS, isCommitted = null, requireCommit = false) {
    const started = Date.now(), gone = () => { const live = typeof document === 'undefined' ? composer : input.findComposer?.(); return !!isCommitted?.() || (!requireCommit && !!live && !input.composerText(live).trim() && !input.composerContainsText(composer, text)); };
    while (Date.now() - started < timeoutMs) {
      if (gone()) return true;
      await new Promise((resolve) => setTimeout(resolve, 40));
    }
    return gone();
  }
  async function waitForSendControl(composer, timeoutMs = 2000) {
    const started = Date.now();
    while (Date.now() - started < timeoutMs) {
      const control = input.findSendControl(composer);
      if (control) return control;
      await new Promise((resolve) => setTimeout(resolve, 50));
    }
    return input.findSendControl(composer);
  }
  async function waitForReadyComposer(composer, text, timeoutMs = 2000, requestId = null, isCommitted = null) {
    return deliveryGuard.ready(composer, text, timeoutMs, requestId, isCommitted);
  }
  function requestComposerSubmit(composer) {
    const form = composer?.closest?.('form');
    if (!form || typeof form.requestSubmit !== 'function') return false;
    try { form.requestSubmit(); return true; } catch { return false; }
  }

  async function submitComposer(composer, text, sendControl, { exactOnce = false, isCommitted = null, onGesture = null, requireCommit = false, confirmTimeoutMs = 8000, exactManual = null } = {}) {
    if (input.composerText?.(composer)?.trim() && input.composerText(composer).replace(/\s+/g, ' ').trim() !== String(text).replace(/\s+/g, ' ').trim()) throw new Error('ChatGPT draft changed; refusing automatic submission.');
    if (!exactManual && typeof document !== 'undefined' && input.generationLooksActive?.()) throw new Error('ChatGPT is still generating; preserving injected draft.');
    if (exactManual && (!sendControl || typeof exactManual.recheck !== 'function' || typeof isCommitted !== 'function' || !requireCommit)) throw new Error('Exact manual submission needs a scoped Send control and a message receipt; no fallback.');
    const settleMs = requireCommit ? confirmTimeoutMs : SUBMIT_ATTEMPT_SETTLE_MS;
    if (sendControl) {
      if (typeof window !== 'undefined') await new Promise((r) => setTimeout(r, 350));
      if (isCommitted?.()) return 'observed';
      if (exactManual?.authorizeGesture && await exactManual.authorizeGesture() !== true) throw new Error('Automatic reservation was cancelled or not cleared; no submission attempted.');
      if (exactManual?.reselectSend) sendControl = exactManual.reselectSend();
      if (composer?.isConnected === false || !sendControl || sendControl.isConnected === false || !input.composerContainsText(composer, text) || input.isDisabledControl?.(sendControl) || input.isUnsafeSendControl?.(sendControl) || (!exactManual && typeof document !== 'undefined' && input.generationLooksActive?.())) throw new Error('ChatGPT composer or Send control changed during staging; no submission attempted.');
      if (exactManual && (input.findSendControl(composer) !== sendControl || exactManual.recheck({ composer, sendControl }) !== true)) throw new Error('Exact manual preflight changed; no submission attempted.');
      onGesture?.('click'); sendControl.click();
      if (await waitForPromptDeparture(composer, text, settleMs, isCommitted, requireCommit)) return 'click';
      throw new Error('ChatGPT Send click unconfirmed; draft preserved; no automatic replay.');
    }
    if (composer?.closest?.('form')?.requestSubmit) {
      // requestSubmit may dispatch before throwing; mark the gesture first.
      onGesture?.('requestSubmit');
      if (requestComposerSubmit(composer)) {
        if (await waitForPromptDeparture(composer, text, settleMs, isCommitted, requireCommit)) return 'requestSubmit';
      }
      throw new Error('ChatGPT form submit unconfirmed; draft preserved; no automatic replay.');
    }
    if (!input.composerContainsText(composer, text)) throw new Error('ChatGPT composer changed before Enter; refusing submission.');
    onGesture?.('enter'); dispatchComposerEnter(composer);
    if (await waitForPromptDeparture(composer, text, requireCommit ? settleMs : SUBMIT_FINAL_SETTLE_MS, isCommitted, requireCommit)) return 'enter';
    throw new Error('ChatGPT Enter submit unconfirmed; draft preserved; no automatic replay.');
  }

  async function submitPrompt(requestId, text, { qualification = null, delivery = null } = {}) {
    let composer = input.findComposer();
    const beforeNodes = answer.assistantNodes(), userBaselineCount = answer.userNodes().length;
    const baseline = {
      count: beforeNodes.length,
      text: substantiveAssistantText(answer.getTurnAssistantText(beforeNodes, beforeNodes.length)),
      issues: pageState.issueSnapshot(), userCount: userBaselineCount, prompt: text,
      assistantBaseline: returnApi.baseline(beforeNodes), notification: ['dex-heads-up', 'dex-done-watch', 'dex-task-completion'].includes(delivery?.kind), outOfBand: ['dex-control-nudge', 'dex-stream-nudge'].includes(delivery?.kind),
      deliveryKind: delivery?.kind || null, deliveryTurnKey: delivery?.turnKey || null,
      deliveryOriginalRequestId: delivery?.originalRequestId || null, deliveryReason: delivery?.reason || null
    };

    // Server scheduler sends dex-turn-* without a delivery.kind. Its prompt
    // must get the same pre-gesture readiness and commit checks as Dex results.
    const dexDelivery = isDexRelay(requestId) || String(delivery?.kind || '').startsWith('dex-');
    const sendWaitMs = dexDelivery ? 30000 : 5000;
    const committed = () => answer.promptMatchesUserText(answer.getTurnUserText(answer.userNodes(), userBaselineCount), text);
    const ready = await waitForReadyComposer(composer, text, sendWaitMs, requestId, committed);
    let stage = 'post-ready';
    try {
      composer = ready.composer;
      if (ready.timedOut && dexDelivery) throw new Error('ChatGPT Dex composer pre-gesture readiness timed out; draft preserved; no submission attempted.');
      if (!ready.committed && (!composer || !input.composerContainsText(composer, text)))
        throw new Error('ChatGPT composer did not become ready with the prompt text after hydration/reseed.');
      stage = 'scoping-send'; deliveryGuard.checkpoint(requestId, stage);
      const sendControl = input.findSendControl(composer);
      if (!ready.committed && !sendControl && dexDelivery && !composer?.closest?.('form'))
        throw new Error('ChatGPT scoped Send button unavailable; preserving Dex draft instead of synthetic Enter.');
      if (sendControl && input.isUnsafeSendControl?.(sendControl))
        throw new Error('Refusing to click a ChatGPT voice/upload control as the send button.');
      stage = 'arming-watcher'; deliveryGuard.checkpoint(requestId, stage);
      const watcher = watchResponse(requestId, baseline);
      if (ready.committed) { watcher.promptCommitted = true; return 'observed'; }
      stage = 'pre-gesture'; deliveryGuard.checkpoint(requestId, stage);
      const mode = await submitComposer(composer, text, sendControl, { exactOnce: qualification?.exactOnce === true,
        isCommitted: committed, requireCommit: dexDelivery,
        onGesture: (kind) => deliveryGuard.gesture(requestId, kind) });
      deliveryGuard.finish(requestId, true, mode); watcher.promptCommitted = true; return mode;
    } catch (error) {
      deliveryGuard.finish(requestId, false, stage);
      if (manualCommitApi?.recoverable(error, stage, dexDelivery) && manualCommit.arm(requestId, committed)) Object.assign(error, { awaitingManualCommit: true, sendDiagnostics: manualCommitApi.sendDiagnostics(input, composer, input.findSendControl?.(composer)) }); else stopWatcher(requestId);
      throw error;
    }
  }

  const novaWatch = novaWatchApi ? novaWatchApi.createChatGptNovaWatch({ input, answer, submitComposer, waitForSendControl }) : null;
  const submitting = new Set();
  if (typeof chrome !== 'undefined' && chrome.runtime?.onMessage) {
    chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
      const novaHandled = novaWatch?.handleMessage(msg, sendResponse);
      if (novaHandled) return novaHandled === 'async' ? true : undefined;
      if (msg.type === 'bridge_ping') { sendResponse({ ok: true, adapter: 'chatgpt' }); return; }
      if (msg.type === 'capture_latest') {
        const anchored = msg.expectedPrompt ? answer.responseTextForUserPrompt(msg.expectedPrompt, 0) : answer.latestAssistantText();
        const latest = !anchored && msg.originalTurnRequestId ? answer.latestAssistantText() : '';
        const text = substantiveAssistantText(anchored || (returnApi.exactReturn(latest, msg.originalTurnRequestId) ? latest : ''));
        const isGenerating = !!input.generationLooksActive();
        sendResponse({
          ok: true, text, isGenerating, generationState: isGenerating ? 'active' : 'idle', observedAt: Date.now(),
          completenessHint: isGenerating ? 'unknown' : looksCompleteAssistantText(text) ? 'complete' : text && obviouslyPartialAssistantText(text) ? 'incomplete' : 'unknown',
          detail: { capture: answer.captureDiagnostics?.() || null }
        });
        return;
      }
      if (msg.type === 'send_prompt') {
        // A duplicate must never reach the failure cleanup for the original request.
        if (submitting.has(msg.requestId) || active.has(msg.requestId)) {
          sendResponse({ ok: false, code: 'PROMPT_ALREADY_PENDING', error: 'ChatGPT is already handling this request.' });
          return;
        }
        if (novaWatch?.isBusy()) { sendResponse({ ok: false, code: 'NOVA_MANUAL_SUBMISSION_BUSY' }); return; }
        novaWatch?.beginBaseManual();
        submitting.add(msg.requestId);
        submitPrompt(msg.requestId, msg.text, { qualification: msg.qualification || null, delivery: msg.delivery || null })
          .then((submissionMode) => sendResponse({ ok: true, submissionMode }))
          .catch((error) => {
            if (!error?.awaitingManualCommit) stopWatcher(msg.requestId);
            const last = deliveryGuard.diagnostics().last;
            const evidence = last?.requestId === msg.requestId && ['blocked', 'uncertain'].includes(last.phase)
              ? { requestId: msg.requestId, phase: last.phase, gestureAttempted: !!last.gesture } : null;
            if (!['dex-control-nudge', 'dex-stream-nudge'].includes(msg.delivery?.kind)) emit({ type: 'adapter_error', requestId: msg.requestId, code: 'PROMPT_SEND_FAILED', message: error.message, detail: (evidence || error?.awaitingManualCommit) ? { ...(evidence ? { deliveryEvidence: evidence } : {}), awaitingManualCommit: !!error?.awaitingManualCommit, sendDiagnostics: error?.sendDiagnostics || null } : null });
            sendResponse({ ok: false, error: error.message });
          }).finally(() => { submitting.delete(msg.requestId); novaWatch?.endBaseManual(); });
        return true;
      }
    });
  }

  // The command watcher must not dispatch a marker before response_final.
  globalThis.BrowserAiBridgeChatGptRuntime = { responsePending: () => active.size > 0 };

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {
      ...input, ...answer, ...pageState,
      RELIABLE_GENERATION_SETTLE_MS, STATUS_SIGNAL_SETTLE_MS, NO_SIGNAL_SETTLE_MS,
      INCOMPLETE_NO_SIGNAL_SETTLE_MS, SUBMIT_ATTEMPT_SETTLE_MS, SUBMIT_FINAL_SETTLE_MS,
      DEX_CONTROL_SEND_WAIT_MS, transientStatusLine, substantiveAssistantText,
      looksCompleteAssistantText, obviouslyPartialAssistantText, generationSettleMs,
      watchResponse, submitPrompt, submitComposer, requestComposerSubmit,
      waitForPromptDeparture, waitForSendControl, waitForReadyComposer,
      stopWatcher, dispatchComposerEnter, waitForComposerText,
      dotsRecurringReceipt: novaWatchApi?.dotsRecurringReceipt,
      dotsReceiptTag: novaWatchApi?.dotsReceiptTag,
      dotsRecurringPayload: novaWatchApi?.dotsRecurringPayload
    };
  }
})();

