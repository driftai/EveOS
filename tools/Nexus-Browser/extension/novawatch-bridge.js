(() => {
  function createNovaWatchBridge({ backgroundDispatchApi, safeSend, getTarget, getChrome }) {
    const novaAutoChecks = new Map(), novaAutoPending = new Map();

    async function handleBridgeCommand(msg) {
      const chrome = getChrome();
      if (msg.type === 'novawatch_auto_gesture_result' || msg.type === 'novawatch_auto_revoked') {
        const p = novaAutoChecks.get(msg.requestId), reservation = novaAutoPending.get(msg.requestId);
        if (msg.type === 'novawatch_auto_revoked' && reservation?.id === msg.automaticAuthorizationId) {
          reservation.revoked = true;
          void chrome.tabs.sendMessage(reservation.exact.tabId, { type: msg.type, automaticAuthorizationId: reservation.id },
            { documentId: reservation.exact.documentId }).catch(() => {});
        }
        if (p) {
          novaAutoChecks.delete(msg.requestId);
          clearTimeout(p.timer);
          p.respond({ allow: msg.allow === true && reservation?.revoked !== true, expiresAt: msg.expiresAt });
        }
        return true;
      }
      if (msg.type === 'novawatch_manual_preflight' || msg.type === 'novawatch_manual_submit') {
        let result = null;
        try {
          const pin = await backgroundDispatchApi.bindExactDocument(msg.tabId, msg.url, chrome);
          const { tabId: targetTabId, providerId: targetProviderId } = getTarget();
          if (pin.documentId !== msg.documentId || targetTabId !== pin.tabId || targetProviderId !== 'chatgpt') throw Error('Pinned target changed');
          const exact = { ...pin, sessionId: msg.sessionId, ...(msg.turnId ? { turnId: msg.turnId } : {}) };
          if (msg.automaticAuthorizationId) novaAutoPending.set(msg.requestId, { exact, id: msg.automaticAuthorizationId });
          result = await backgroundDispatchApi.sendExactMessage(pin, {
            type: msg.type === 'novawatch_manual_submit' ? 'send_prompt' : 'novawatch_manual_preflight',
            requestId: msg.requestId, exact,
            ...(msg.type === 'novawatch_manual_submit' ? {
              text: msg.text,
              ...(msg.automaticAuthorizationId ? { automaticAuthorizationId: msg.automaticAuthorizationId } : {}),
              ...(msg.recurringReceipt === true ? { recurringReceipt: true, receiptUntil: msg.receiptUntil } : {})
            } : {})
          }, chrome);
          // Original gesture is never retried. Subsequent provider messages
          // are read-only receipt probes, each pinned to the original document.
          if (msg.recurringReceipt === true && result?.gestureAttempted === true && result.receiptPending === true) {
            const until = msg.receiptUntil - 1000;
            for (let i = 0; i < 10 && Number.isSafeInteger(until) && Date.now() < until; i++) {
              await new Promise((resolve) => setTimeout(resolve, Math.min(4500, until - Date.now())));
              const cur = getTarget();
              if (Date.now() >= until || cur.tabId !== pin.tabId || cur.providerId !== 'chatgpt') break;
              const late = await backgroundDispatchApi.sendExactMessage(pin, {
                type: 'novawatch_recurring_read_receipt', requestId: msg.requestId, exact
              }, chrome);
              if (late?.committed === true) { result = late; break; }
              if (late?.receiptPending !== true) break;
            }
          }
        } catch {} finally { novaAutoPending.delete(msg.requestId); }
        safeSend({ type: 'novawatch_manual_result', requestId: msg.requestId, sessionId: msg.sessionId, result });
        return true;
      }
      if (msg.type === 'novawatch_exact_inspect') {
        const pin = await backgroundDispatchApi.bindExactDocument(msg.tabId, msg.url, chrome);
        const rows = await chrome.scripting.executeScript({
          target: { tabId: pin.tabId, documentIds: [pin.documentId] }, args: [pin.url],
          func: (url) => {
            if (location.href !== url) return { verified: false };
            const conversation = document.querySelector('[aria-label="Conversation" i]') || document.querySelector('main,[role="main"]');
            const typing = Boolean(conversation && [...conversation.querySelectorAll('[role="status"]')].some((el) =>
              !el.closest('article,[role="article"],[hidden],[aria-hidden="true"]') && el.getClientRects().length > 0
              && /^Nova is typing(?:\u2026|\.{3})$/i.test(el.textContent.trim())));
            const main = document.querySelector('main,[role="main"]');
            const blocked = 'article,[role="article"],[aria-label="Conversation" i],[hidden],[aria-hidden="true"]';
            const visible = (el) => el.isConnected && !el.closest(blocked) && el.getClientRects().length > 0
              && getComputedStyle(el).visibility === 'visible' && getComputedStyle(el).opacity !== '0';
            const witnesses = new Set();
            if (main) for (const status of main.querySelectorAll('[role="status"]')) {
              if (!visible(status)) continue;
              for (const icon of status.querySelectorAll('svg,[role="img"],img')) {
                if (visible(icon) && [icon.getAttribute('aria-label'), icon.getAttribute('alt'),
                  icon.querySelector(':scope > title')?.textContent].some((label) => label?.trim() === 'Using browser')) witnesses.add(icon);
              }
            }
            const browserTool = (!main || witnesses.size > 1) ? 'unavailable' : witnesses.size === 1 ? 'present' : 'not-observed';
            const composers = main ? [...main.querySelectorAll('#prompt-textarea,textarea,[contenteditable="true"][role="textbox"]')]
              .filter((el) => visible(el) && (typeof el.value === 'string' || el.isContentEditable)) : [];
            const hasText = composers.some((el) => (typeof el.value === 'string' ? el.value : el.textContent)?.trim());
            return { verified: true, state: typing ? 'responding' : 'unknown', typing, browserTool, hasText, draftClear: 'unknown', canSubmit: false };
          }
        });
        const result = rows?.length === 1 && rows[0].documentId === pin.documentId ? rows[0].result : { verified: false };
        if (result?.verified === true && msg.manualStatus === true) {
          try { result.manualCode = (await backgroundDispatchApi.sendExactMessage(pin, { type: 'novawatch_manual_status' }, chrome))?.code; } catch {}
        }
        safeSend({ type: 'novawatch_exact_observation', requestId: msg.requestId, tabId: pin.tabId, url: pin.url, documentId: pin.documentId, result });
        return true;
      }
      return false;
    }

    function handleRuntimeMessage(msg, sender, sendResponse) {
      if (msg?.type !== 'novawatch_auto_gesture_check') return null;
      const p = novaAutoPending.get(msg.requestId), x = p?.exact;
      const { tabId: targetTabId, providerId: targetProviderId } = getTarget();
      if (!x || p.attempted || p.revoked || msg.automaticAuthorizationId !== p.id || sender?.tab?.id !== x.tabId
        || sender?.documentId !== x.documentId || sender?.url !== x.url || sender?.frameId !== 0
        || targetTabId !== x.tabId || targetProviderId !== 'chatgpt'
        || ['url', 'tabId', 'documentId', 'sessionId', 'turnId'].some((k) => x[k] !== msg.exact?.[k])) {
        sendResponse({ allow: false }); return false;
      }
      p.attempted = true;
      const timer = setTimeout(() => { novaAutoChecks.delete(msg.requestId); sendResponse({ allow: false }); }, 1600);
      novaAutoChecks.set(msg.requestId, { respond: sendResponse, timer });
      if (!safeSend({
        type: 'novawatch_auto_gesture_check', requestId: msg.requestId, automaticAuthorizationId: p.id,
        url: x.url, tabId: x.tabId, documentId: x.documentId, sessionId: x.sessionId, turnId: x.turnId
      })) {
        clearTimeout(timer); novaAutoChecks.delete(msg.requestId); sendResponse({ allow: false }); return false;
      }
      return true;
    }

    return { handleBridgeCommand, handleRuntimeMessage };
  }

  const api = { createNovaWatchBridge };
  globalThis.BrowserAiBridgeNovaWatchBridge = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})();
