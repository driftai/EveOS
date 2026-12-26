(() => {
  'use strict';

  function emitRuntimeMessage(payload) {
    try { chrome.runtime.sendMessage(payload); } catch {}
  }

  function dispatchComposerEnter(composer, extra = {}) {
    const keyOptions = {
      key: 'Enter',
      code: 'Enter',
      keyCode: 13,
      which: 13,
      bubbles: true,
      cancelable: true,
      ...extra
    };
    composer.dispatchEvent(new KeyboardEvent('keydown', keyOptions));
    composer.dispatchEvent(new KeyboardEvent('keypress', keyOptions));
    composer.dispatchEvent(new KeyboardEvent('keyup', keyOptions));
  }

  async function waitUntil(check, timeoutMs = 1500, intervalMs = 50) {
    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
      const value = check();
      if (value) return value;
      await new Promise((resolve) => setTimeout(resolve, intervalMs));
    }
    return check();
  }

  function normalizedComposerText(composer) {
    return String(composer?.value ?? composer?.innerText ?? composer?.textContent ?? '').replace(/\s+/g, ' ').trim();
  }

  function setComposerTextValue(composer, text, { errorLabel = 'Unsupported composer element.', clearValueTracker = false, dispatchChangeOnEditable = false } = {}) {
    composer.focus();
    const isTextarea = composer.tagName === 'TEXTAREA' || (typeof HTMLTextAreaElement !== 'undefined' && composer instanceof HTMLTextAreaElement);
    const isInput = composer.tagName === 'INPUT' || (typeof HTMLInputElement !== 'undefined' && composer instanceof HTMLInputElement);
    const fireInput = () => {
      try {
        composer.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'insertText', data: text }));
      } catch {
        composer.dispatchEvent(new Event('input', { bubbles: true }));
      }
    };

    if (isTextarea || isInput) {
      const proto = Object.getPrototypeOf(composer);
      const fallbackProto = isTextarea ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set
        || Object.getOwnPropertyDescriptor(fallbackProto, 'value')?.set;
      if (setter) setter.call(composer, text);
      else composer.value = text;
      if (clearValueTracker && composer._valueTracker) {
        try { composer._valueTracker.setValue(''); } catch {}
      }
      fireInput();
      composer.dispatchEvent(new Event('change', { bubbles: true }));
      return;
    }

    if (composer.isContentEditable) {
      const range = document.createRange();
      range.selectNodeContents(composer);
      const selection = getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      let inserted = false;
      try { inserted = document.execCommand('insertText', false, text); } catch {}
      if (!inserted) composer.textContent = text;
      fireInput();
      if (dispatchChangeOnEditable) composer.dispatchEvent(new Event('change', { bubbles: true }));
      return;
    }

    throw new Error(errorLabel);
  }

  function renderedDisplay(node) {
    if (!node || typeof getComputedStyle === 'undefined') return '';
    try { return String(getComputedStyle(node).display || '').toLowerCase(); } catch { return ''; }
  }

  function emojiAlt(node) {
    if (!node || node.nodeType !== 1) return '';
    const tag = String(node.tagName || '').toUpperCase();
    const role = String(node.getAttribute?.('role') || '').toLowerCase();
    if (tag !== 'IMG' && role !== 'img') return '';
    const alt = String(node.getAttribute?.('alt') || node.getAttribute?.('aria-label') || '').trim();
    if (!alt || alt.length > 32) return '';
    try {
      return /[\p{Extended_Pictographic}\p{Emoji_Presentation}]/u.test(alt) ? alt : '';
    } catch {
      return alt.length <= 4 ? alt : '';
    }
  }

  function normalizeAnswerText(value) {
    return String(value || '')
      .replace(/\u00a0/g, ' ')
      .replace(/[ \t]+\n/g, '\n')
      .replace(/\n[ \t]+/g, '\n')
      .replace(/\n{3,}/g, '\n\n')
      .trim();
  }

  function pruneNestedNodes(nodes) {
    return nodes.filter((node) => !nodes.some((other) => other !== node && other.contains?.(node)));
  }

  function extractStructuralText(root, {
    shouldSkip = () => false,
    codeLanguage = null,
    fencePre = true,
    listItemContext = false,
    normalize = normalizeAnswerText
  } = {}) {
    if (!root) return '';
    if (!root.childNodes || typeof root.childNodes[Symbol.iterator] !== 'function') {
      return normalize(root.innerText || root.textContent || '');
    }

    const paragraphTags = new Set(['P', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6', 'BLOCKQUOTE']);
    const blockTags = new Set(fencePre
      ? ['DIV', 'SECTION', 'ARTICLE', 'TABLE', 'TR', 'UL', 'OL']
      : ['DIV', 'SECTION', 'ARTICLE', 'PRE', 'TABLE', 'TR', 'UL', 'OL']);
    const blockDisplays = new Set(['block', 'flex', 'grid', 'list-item', 'table', 'flow-root']);
    let out = '';

    function newline(count = 1) {
      if (!out) return;
      const current = (out.match(/\n+$/) || [''])[0].length;
      if (current < count) out += '\n'.repeat(count - current);
    }

    function walk(node, context = {}) {
      if (!node) return;
      if (node.nodeType === 3) { out += node.nodeValue || ''; return; }
      if (node.nodeType !== 1 || shouldSkip(node)) return;

      const emoji = emojiAlt(node);
      if (emoji) { out += emoji; return; }

      const tag = String(node.tagName || '').toUpperCase();
      if (tag === 'BR') { newline(1); return; }
      if (fencePre && tag === 'PRE') {
        const code = node.querySelector?.('code') || node;
        const text = String(code.innerText || code.textContent || '').replace(/^\n+|\n+$/g, '');
        if (!text) return;
        newline(2);
        const lang = typeof codeLanguage === 'function' ? codeLanguage(code) : '';
        out += `\`\`\`${lang}\n${text}\n\`\`\``;
        newline(2);
        return;
      }
      if (tag === 'LI') {
        if (!String(node.textContent || '').trim()) return;
        newline(1);
        out += '• ';
        const childCtx = listItemContext ? { ...context, listItemText: true } : context;
        for (const child of node.childNodes) walk(child, childCtx);
        newline(1);
        return;
      }

      const display = renderedDisplay(node);
      const atListItemStart = listItemContext && !!context.listItemText && /(?:^|\n)• $/.test(out);
      const paragraph = paragraphTags.has(tag) && !atListItemStart;
      const block = !atListItemStart
        && (blockTags.has(tag) || blockDisplays.has(display) || display.startsWith('table-'));
      if (paragraph) newline(2);
      else if (block) newline(1);
      for (const child of node.childNodes) walk(child, context);
      if (paragraph) newline(2);
      else if (block) newline(1);
    }

    walk(root);
    return normalize(out);
  }

  function attachActivitySessionRuntime({
    assistantTurns, snapshot, emit = emitRuntimeMessage, pingType, adapterName, attributeFilter = ['aria-expanded']
  }) {
    const sessions = new Map();

    function stopSession(requestId, emitFinal = true) {
      const session = sessions.get(requestId);
      if (!session) return;
      if (emitFinal) session.sample(true);
      session.observer?.disconnect();
      clearInterval(session.timer);
      clearTimeout(session.timeout);
      sessions.delete(requestId);
    }

    function startSession(requestId) {
      for (const existing of [...sessions.keys()]) stopSession(existing, false);
      const baselineTurns = new Set(assistantTurns());
      const session = { baselineTurns, lastSignature: '', observer: null, timer: null, timeout: null, sample: null };
      session.sample = (final = false) => {
        const activity = snapshot(baselineTurns);
        const signature = JSON.stringify(activity);
        if (!final && signature === session.lastSignature) return;
        session.lastSignature = signature;
        if (!activity.events.length && !final) return;
        emit({ type: 'activity_update', requestId, activity, final });
      };
      session.observer = new MutationObserver(() => session.sample(false));
      session.observer.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter });
      session.timer = setInterval(() => session.sample(false), 500);
      session.timeout = setTimeout(() => stopSession(requestId, true), 300000);
      sessions.set(requestId, session);
    }

    if (typeof chrome !== 'undefined' && chrome.runtime?.onMessage) {
      chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
        if (msg.type === pingType) { sendResponse({ ok: true, adapter: adapterName }); return; }
        if (msg.type === 'send_prompt' && msg.requestId) { startSession(msg.requestId); return; }
        if (msg.type === 'activity_stop' && msg.requestId) stopSession(msg.requestId, true);
      });
    }
    return { startSession, stopSession };
  }

  function attachStandardBridgeListener({
    adapter, answer, isGenerating, submitPrompt, stopWatcher, emit = emitRuntimeMessage
  }) {
    if (typeof chrome === 'undefined' || !chrome.runtime?.onMessage) return;
    chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
      if (msg.type === 'bridge_ping') { sendResponse({ ok: true, adapter }); return; }
      if (msg.type === 'capture_latest') {
        const text = answer.latestAssistantText();
        const generating = !!isGenerating();
        sendResponse({
          ok: true,
          text,
          isGenerating: generating,
          generationState: generating ? 'active' : 'idle',
          observedAt: Date.now(),
          completenessHint: generating ? 'unknown' : 'settled'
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

  const api = {
    emitRuntimeMessage,
    dispatchComposerEnter,
    waitUntil,
    normalizedComposerText,
    setComposerTextValue,
    renderedDisplay,
    emojiAlt,
    normalizeAnswerText,
    pruneNestedNodes,
    extractStructuralText,
    attachActivitySessionRuntime,
    attachStandardBridgeListener
  };

  globalThis.BrowserAiBridgeProviderContentHelpers = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})();
