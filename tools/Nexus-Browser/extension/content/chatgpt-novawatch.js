(() => {
  function dotsTypingVisible(root) {
    const conversation = root.querySelector('[aria-label="Conversation"]');
    return Boolean(conversation && [...conversation.querySelectorAll('[role="status"]')].some((el) =>
      !el.closest('article,[role="article"],[hidden],[aria-hidden="true"]') && el.getClientRects().length > 0
      && /^Nova is typing(?:…|\.{3})$/i.test(el.textContent.trim())
    ));
  }

  function dotsReceiptTag(requestId) {
    return 'NovaWatch delivery reference: ' + requestId;
  }

  function dotsRecurringPayload(requestId, text) {
    return dotsReceiptTag(requestId) + ' | ' + text.trim();
  }

  function dotsRecurringReceipt(rows, baseIds, room, gestureAt, now, requestId) {
    if (!Array.isArray(rows) || !Array.isArray(baseIds) || !baseIds.length || !room
      || !Number.isFinite(gestureAt) || gestureAt <= 0 || !Number.isFinite(now) || now < gestureAt) return null;
    if (baseIds.some((id) => typeof id !== 'string' || !id) || new Set(baseIds).size !== baseIds.length
      || rows.some((row) => !row || typeof row.id !== 'string' || !row.id || row.room !== room)
      || new Set(rows.map((row) => row.id)).size !== rows.length) return null;
    const anchor = rows.findIndex((row) => row.id === baseIds.at(-1));
    if (anchor < 0 || anchor >= baseIds.length || rows.slice(0, anchor + 1).some((row, i) => row.id !== baseIds[baseIds.length - anchor - 1 + i])) return null;
    const tag = dotsReceiptTag(requestId), matches = (row) => {
      const first = row.text?.split(/\r?\n/, 1)[0].trim();
      return first === tag || first?.startsWith(tag + ' | ');
    };
    const tail = rows.slice(anchor + 1);
    if (rows.slice(0, anchor + 1).some(matches) || !tail.length
      || tail.some((row) => baseIds.includes(row.id) || !Number.isFinite(row.at) || row.at < gestureAt - 1000 || row.at > now + 1000)) return null;
    const receipts = tail.filter(matches);
    return receipts.length === 1 ? receipts[0] : null;
  }

  function createChatGptNovaWatch({ input, answer, submitComposer, waitForSendControl }) {
    let exactManualBusy = false, baseManualPending = 0, exactManualTicket = null, lateRecurring = null;
    const manualSeen = new Set(), revokedAutomatic = new Set();

    function dotsManualWitness(pin, expectedText = '', allowOwnReservation = false, report = () => {}) {
      const deny = (code) => { report(code); return null; };
      if (!pin || typeof location === 'undefined' || location.href !== pin.url || baseManualPending
        || (exactManualBusy && !allowOwnReservation) || document.visibilityState !== 'visible') return deny('context-unavailable');
      const health = globalThis.BrowserAiBridgeProviderHealthContent?.currentHealth?.();
      if (health?.state !== 'ready' || health.blocking !== false) return deny('provider-health-hold');
      const visible = (n) => n.isConnected && !n.closest('[hidden],[aria-hidden="true"],[inert]') && n.getClientRects().length > 0
        && getComputedStyle(n).visibility === 'visible' && getComputedStyle(n).display !== 'none';
      const label = (n) => String(n.getAttribute('aria-label') || n.getAttribute('title') || n.textContent || '').trim().toLowerCase();
      const editorSelector = 'textarea,[contenteditable="true"]';
      const validEditor = (n) => visible(n) && !n.closest('article,[role="article"],[aria-label="Conversation"]');
      const named = [...document.querySelectorAll('[aria-label="Message"][contenteditable="true"],textarea[aria-label="Message"]')].filter(validEditor);
      if (named.length > 1) return deny('composer-scope-unverified');
      const composer = named[0] || input.findComposer();
      if (!composer?.isConnected || !validEditor(composer)) return deny('composer-scope-unverified');
      if (input.composerText(composer).trim() !== expectedText) return deny('draft-present');
      let form = composer.closest('form');
      if (!form) {
        for (let scope = composer.parentElement, depth = 0; scope && depth < 7; scope = scope.parentElement, depth++) {
          if (scope.matches('body,main,[role="main"]')) break;
          const editors = [...scope.querySelectorAll(editorSelector)].filter(visible);
          if (editors.length !== 1 || editors[0] !== composer) break;
          const labels = [...scope.querySelectorAll('button,[role="button"]')].filter(visible).map(label);
          if (labels.includes('add files and more') && labels.filter((x) => x === 'send' || x === 'send message').length === 1) { form = scope; break; }
        }
      }
      if (!form?.isConnected) return deny('composer-scope-unverified');
      if ([...document.querySelectorAll('[aria-modal="true"],[role="alertdialog"],dialog[open]')].some(visible)) return deny('provider-modal-hold');
      const editors = [...form.querySelectorAll('textarea,[contenteditable="true"]')].filter(visible);
      if (editors.length !== 1 || editors[0] !== composer) return deny('composer-scope-unverified');
      if ([...form.querySelectorAll('input[type=file]')].some((n) => n.files?.length)
        || form.querySelector('img,video,[data-testid*="attachment" i],[data-testid*="file-chip" i],[aria-busy="true"]')) return deny('attachments-or-pending');
      const controls = [...form.querySelectorAll('button,[role="button"]')].filter(visible);
      const send = controls.filter((n) => ['send', 'send message'].includes(label(n)));
      if (send.length !== 1 || controls.some((n) => !['send', 'send message', 'add files and more', 'dictate'].includes(label(n)))) return deny('send-scope-unverified');
      const held = [...document.querySelectorAll('button,[role="button"]')].filter(visible)
        .some((n) => !input.isDisabledControl(n) && /^(approve|approve once|allow once|always allow|resume|confirm|retry send|cancel upload|stop sending)$/i.test(label(n)));
      if (held) return deny('provider-action-hold');
      report('preflight-ready');
      return { composer, send: send[0] };
    }

    function dotsManualPreflight(msg) {
      exactManualTicket = null;
      const pin = msg.exact;
      if (!/^[0-9a-f-]{36}$/.test(msg.requestId || '') || pin?.url !== msg.exactConversationUrl) return null;
      const native = dotsManualWitness(pin);
      if (!native) return null;
      const turnId = 'nova-preflight-' + msg.requestId, at = Date.now();
      exactManualTicket = { pin, turnId, at, composer: native.composer };
      return {
        ...pin, turnId, at, ready: true, manualSubmission: 'accepts-manual-now', hasDraft: false,
        pendingSend: false, approvalPending: false, blocked: false, paused: false
      };
    }

    function dotsUserRows() {
      const roots = [...document.querySelectorAll('[role="group"][aria-label="Conversation"][data-role="messages-scroll"]')];
      if (roots.length > 1) return null;
      if (roots.length === 1) {
        const root = roots[0], rows = [];
        for (const node of root.querySelectorAll('article.message-row.self[data-message-id]')) {
          if (node.closest('[data-role="messages-scroll"]') !== root || node.getAttribute('data-dot-message') === 'true') continue;
          const id = node.getAttribute('data-message-id');
          const pieces = /^([a-zA-Z0-9_-]{16,100})~([a-zA-Z0-9_-]{16,100})~CalpicoMessage~Sentinel_[a-f0-9]{32}$/.exec(id || '');
          const caption = document.getElementById(node.getAttribute('aria-labelledby') || '');
          const time = document.getElementById(node.getAttribute('aria-describedby') || '');
          if (!pieces || pieces[1] !== pieces[2] || !caption || !node.contains(caption) || caption.textContent.trim() !== 'You'
            || !time || !node.contains(time) || !time.matches('time[data-message-timestamp="true"]')) continue;
          const at = Date.parse(time.getAttribute('datetime') || '');
          const body = node.querySelector('.message-body[data-message-id]'), text = body?.querySelector('.message-text[data-content-search-unit-key]');
          if (!Number.isFinite(at) || !text || body.getAttribute('data-message-id') !== id
            || text.getAttribute('data-content-search-unit-key') !== id + ':message') continue;
          rows.push({ id, room: pieces[1], at, text: (text.innerText || text.textContent || '').trim() });
        }
        if (rows.length && rows.every((r) => r.room === rows[0].room) && new Set(rows.map((r) => r.id)).size === rows.length) return rows;
        return null;
      }
      const nodes = answer.userNodes();
      const pairs = nodes.map((n) => ({ id: n.getAttribute('data-message-id') || n.querySelector('[data-message-id]')?.getAttribute('data-message-id'), node: n }));
      if (pairs.some((r) => typeof r.id !== 'string' || !/^[a-zA-Z0-9_-]{8,160}$/.test(r.id))
        || new Set(pairs.map((r) => r.id)).size !== pairs.length) return null;
      return pairs;
    }

    function readLateRecurring(msg) {
      const p = lateRecurring;
      if (!p || Date.now() >= p.until) { lateRecurring = null; return null; }
      if (msg.requestId !== p.requestId || location.href !== p.exact.url || msg.exactConversationUrl !== p.exact.url
        || !['url', 'tabId', 'documentId', 'sessionId', 'turnId'].every((k) => msg.exact?.[k] === p.exact[k])) return null;
      if (!p.check()) return { receiptPending: true };
      lateRecurring = null;
      return p.receipt(true);
    }

    async function dotsExactManual(msg) {
      const exact = msg.exact, requestId = msg.requestId;
      let gestureAttempted = false, gestureAt = 0, messageId = null, autoPermitUntil = 0;
      const recurring = msg.recurringReceipt === true && typeof msg.automaticAuthorizationId === 'string';
      let payloadIntegrity = 'not-established';
      const receipt = (committed = false) => ({
        requestId, exact, committed, gestureAttempted,
        ...(committed ? { observedInConversation: true, authorRole: 'user', messageId, ...(recurring ? { receiptReference: requestId, payloadIntegrity } : {}) } : {})
      });
      if (!/^[0-9a-f-]{36}$/.test(requestId || '') || !exact || location.href !== msg.exactConversationUrl
        || exact.url !== msg.exactConversationUrl || !exact.turnId || manualSeen.has(requestId)
        || typeof msg.text !== 'string' || !msg.text.trim() || msg.text.length > 16000) return receipt();
      const ticket = exactManualTicket;
      if (!ticket || ticket.turnId !== exact.turnId || Date.now() < ticket.at || Date.now() - ticket.at > 5000
        || ['url', 'tabId', 'documentId', 'sessionId'].some((key) => ticket.pin[key] !== exact[key])) return receipt();
      exactManualTicket = null;
      const initial = dotsManualWitness(exact);
      if (!initial || initial.composer !== ticket.composer) return receipt();
      const baseline = dotsUserRows(), baseIds = baseline?.map((r) => r.id), baseRoom = baseline?.at(-1)?.room;
      if (msg.automaticAuthorizationId && (!baseRoom || !baseIds?.length)) return receipt();
      const wanted = recurring ? dotsRecurringPayload(requestId, msg.text) : msg.text.trim();
      if (wanted.length > 16000) return { ...receipt(), code: 'recurring-message-too-long' };
      if (recurring && (!Number.isSafeInteger(msg.receiptUntil) || msg.receiptUntil <= Date.now())) return receipt();
      exactManualBusy = true; manualSeen.add(requestId);
      if (manualSeen.size > 128) manualSeen.delete(manualSeen.values().next().value);
      const composer = initial.composer;
      const userEvents = ['beforeinput', 'input', 'paste', 'drop', 'keydown', 'pointerdown'];
      let touched = false, tracking = false;
      const touch = (e) => { if (e.isTrusted) touched = true; };
      const stopTracking = () => {
        if (tracking) for (const event of userEvents) document.removeEventListener(event, touch, true);
        tracking = false;
      };
      const sameAnchor = () => {
        const rows = dotsUserRows();
        return !!rows && rows.length === baseIds.length && baseIds.every((id, i) => rows[i].id === id);
      };
      const ownsDraft = () => tracking && !touched && location.href === exact.url && composer.isConnected
        && document.visibilityState === 'visible' && input.findComposer() === composer
        && input.composerText(composer) === wanted && sameAnchor();
      try {
        input.setComposerText(composer, wanted);
        if (recurring && input.composerText(composer) === wanted) {
          for (const event of userEvents) document.addEventListener(event, touch, true);
          tracking = true;
        }
        const send = await waitForSendControl(composer, recurring ? 2400 : 1000);
        const isCommitted = () => {
          if (!gestureAttempted || location.href !== exact.url || !baseline) return false;
          const rows = dotsUserRows();
          if (recurring) {
            const row = dotsRecurringReceipt(rows, baseIds, baseRoom, gestureAt, Date.now(), requestId);
            messageId = row?.id ?? null;
            if (row?.text === wanted) payloadIntegrity = 'exact-rendered';
            return !!messageId;
          }
          if (!rows || !baseIds.length) return false;
          const last = rows.at(-1), unseen = rows.filter((row) => !baseIds.includes(row.id));
          if (unseen.length !== 1 || unseen[0] !== last || rows.at(-2)?.id !== baseIds.at(-1)) return false;
          if (baseRoom && (last.room !== baseRoom || last.at < gestureAt - 1000 || last.at > Date.now() + 1000)) return false;
          const actual = last.text ?? answer.userText(last.node);
          if (actual.trim() !== wanted) return false;
          messageId = last.id; return true;
        };
        try {
          await submitComposer(initial.composer, wanted, send, {
            requireCommit: true, isCommitted, confirmTimeoutMs: baseline ? 4800 : 1,
            onGesture: () => { gestureAt = Date.now(); gestureAttempted = true; },
            exactManual: {
              ...(recurring ? { reselectSend: () => input.findSendControl(composer) } : {}),
              ...(msg.automaticAuthorizationId ? {
                authorizeGesture: async () => {
                  try {
                    const r = await chrome.runtime.sendMessage({ type: 'novawatch_auto_gesture_check', requestId, automaticAuthorizationId: msg.automaticAuthorizationId, exact });
                    autoPermitUntil = r?.expiresAt ?? 0;
                    return r?.allow === true && Number.isFinite(autoPermitUntil) && Date.now() < autoPermitUntil && !revokedAutomatic.has(msg.automaticAuthorizationId);
                  } catch { return false; }
                }
              } : {}),
              recheck: ({ composer: c, sendControl }) => {
                if (recurring && !ownsDraft()) return false;
                if (msg.automaticAuthorizationId && (Date.now() >= autoPermitUntil || revokedAutomatic.has(msg.automaticAuthorizationId) || input.generationLooksActive?.() === true || dotsTypingVisible(document))) return false;
                const fresh = dotsManualWitness(exact, wanted, true);
                const rows = baseline ? dotsUserRows() : null;
                return !!fresh && fresh.composer === c && fresh.send === sendControl
                  && (!baseIds || (!!rows && rows.length === baseIds.length && baseIds.every((id, i) => rows[i].id === id)));
              }
            }
          });
        } catch (error) {
          if (!recurring || !gestureAttempted) throw error;
          if (!isCommitted()) {
            const pending = { requestId, exact, until: Math.min(msg.receiptUntil, gestureAt + 56000), check: isCommitted, receipt };
            lateRecurring = pending;
            if (typeof window !== 'undefined') setTimeout(() => { if (lateRecurring === pending) lateRecurring = null; }, 56000);
            return { ...receipt(), receiptPending: true };
          }
        }
        return receipt(!!messageId);
      } catch {
        if (recurring && !gestureAttempted && ownsDraft() && !input.generationLooksActive?.() && !dotsTypingVisible(document)) {
          try {
            stopTracking();
            input.setComposerText(composer, '');
            if (!input.composerText(composer).trim() && !touched && location.href === exact.url && sameAnchor()
              && !revokedAutomatic.has(msg.automaticAuthorizationId) && Date.now() < msg.receiptUntil)
              return { ...receipt(), code: 'staged-send-not-clicked' };
          } catch {}
        }
        return receipt();
      } finally {
        stopTracking();
        exactManualBusy = false;
      }
    }

    function handleMessage(msg, sendResponse) {
      if (msg.type === 'novawatch_auto_revoked') {
        if (typeof msg.automaticAuthorizationId === 'string') revokedAutomatic.add(msg.automaticAuthorizationId);
        if (revokedAutomatic.size > 128) revokedAutomatic.delete(revokedAutomatic.values().next().value);
        sendResponse({ acknowledged: true }); return 'handled';
      }
      if (msg.type === 'novawatch_exact_inspect') {
        if (location.href !== msg.exactConversationUrl) { sendResponse({ verified: false, reason: 'CONVERSATION_CHANGED' }); return 'handled'; }
        const composer = input.findComposer(), hasText = !!(composer && input.composerText?.(composer)?.trim());
        const typing = dotsTypingVisible(document), busy = typing || input.generationLooksActive?.() === true;
        sendResponse({ verified: true, state: busy ? 'responding' : 'unknown', hasText, typing, composerPresent: !!composer, approvals: 'unknown', draftClear: 'unknown', canSubmit: false });
        return 'handled';
      }
      if (msg.type === 'novawatch_recurring_read_receipt') { sendResponse(readLateRecurring(msg)); return 'handled'; }
      if (msg.type === 'novawatch_manual_status') {
        let code = 'context-unavailable';
        if (location.href === msg.exactConversationUrl) dotsManualWitness({ url: msg.exactConversationUrl }, '', false, (result) => { code = result; });
        sendResponse({ code }); return 'handled';
      }
      if (msg.type === 'novawatch_manual_preflight') { sendResponse(dotsManualPreflight(msg)); return 'handled'; }
      if (msg.type === 'send_prompt' && Object.hasOwn(msg, 'exactConversationUrl')) {
        dotsExactManual(msg).then(sendResponse, () => sendResponse(null)); return 'async';
      }
      return null;
    }

    return {
      handleMessage,
      isBusy: () => exactManualBusy,
      beginBaseManual: () => { baseManualPending++; },
      endBaseManual: () => { baseManualPending--; }
    };
  }

  const api = { createChatGptNovaWatch, dotsTypingVisible, dotsRecurringReceipt, dotsReceiptTag, dotsRecurringPayload };
  globalThis.BrowserAiBridgeChatGptNovaWatch = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})();
