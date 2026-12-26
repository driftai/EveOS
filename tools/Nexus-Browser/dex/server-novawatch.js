'use strict';
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const runtimeConfig = require('../runtime-config');
const { createLegacyRoute } = require('./novawatch-legacy-route');
const { createArchivedRoute } = require('./novawatch-archived-route');
const { createAutomaticAuthorization } = require('../novawatch-auto-authorization.js');

const LOCAL_ADDRS = new Set(['127.0.0.1', '::1', '::ffff:127.0.0.1']);
const MANUAL_CODES = new Set([
  'context-unavailable', 'provider-health-hold', 'provider-modal-hold', 'provider-action-hold',
  'composer-scope-unverified', 'draft-present', 'attachments-or-pending', 'send-scope-unverified',
  'message-identity-unverified', 'preflight-ready'
]);

function createServerNovaWatch({
  SERVER_SESSION_ID, safeSend, forwardToExtension, getExtensionSocket, getExtensionSession,
  getLastTarget, getLastTabs, getDurability, isMaintenanceBusy, WebSocket
}) {
  const novaReadRequests = new Map();
  const novaManualRequests = new Map();
  let novaManualConsumed = false, novaManualPreflight = null, novaArchivedExactWitness = null;
  const novaManualEnvironmentToken = /^[a-f0-9]{64}$/.test(process.env.NOVAWATCH_MANUAL_TOKEN || '')
    ? process.env.NOVAWATCH_MANUAL_TOKEN : null;
  const novaDataDir = process.env.NOVAWATCH_DATA_DIR
    ? path.resolve(process.env.NOVAWATCH_DATA_DIR)
    : path.join(runtimeConfig.EVEOS_ROOT, 'data', 'runtime', 'novawatch');
  const novaManualGrantPath = path.join(novaDataDir, 'manual-qualification.json');

  function novaManualGrant(url) {
    if (novaManualEnvironmentToken) return { token: novaManualEnvironmentToken };
    try {
      const g = JSON.parse(fs.readFileSync(novaManualGrantPath, 'utf8')), now = Date.now();
      if (g.url === url && /^[a-f0-9]{64}$/.test(g.token || '')
        && (g.mode === 'manual' || g.expires > now && g.expires - now <= 600000)) return { ...g, file: true };
    } catch {}
    return null;
  }

  function writeNovaManualHold(grant, expected, hold) {
    const current = novaManualGrant(grant.url);
    if (current?.mode !== 'manual' || current.token !== grant.token || (current.pending?.id ?? null) !== expected) return false;
    const { file, ...next } = current;
    if (hold) next.pending = hold; else delete next.pending;
    const tmp = novaManualGrantPath + '.' + crypto.randomUUID() + '.tmp';
    try { fs.writeFileSync(tmp, JSON.stringify(next), { flag: 'wx', mode: 384 }); fs.renameSync(tmp, novaManualGrantPath); return true; }
    finally { try { fs.unlinkSync(tmp); } catch {} }
  }

  const novaAutoGrantPath = path.join(path.dirname(novaManualGrantPath), 'automatic-qualification.json');
  const novaAuto = createAutomaticAuthorization({
    file: novaAutoGrantPath,
    readEvidence: async (token) => {
      const r = await fetch('http://127.0.0.1:9091/api/qualification-evidence', {
        headers: { Authorization: 'Bearer ' + token }, redirect: 'error', signal: AbortSignal.timeout(1200)
      });
      return r.ok ? r.json() : null;
    }
  });

  async function novaRecurringAuthority(msg, phase) {
    if (msg.recurring !== true || !/^[a-f0-9]{64}$/.test(msg.autoToken || '')
      || !/^[a-f0-9-]{36}$/.test(msg.authorizationId || '') || !/^[a-f0-9-]{36}$/.test(msg.requestId || '')) return null;
    const q = new URLSearchParams({ phase, id: msg.authorizationId, request: msg.requestId });
    try {
      const res = await fetch('http://127.0.0.1:9091/api/recurring-authorization?' + q, {
        headers: { Authorization: 'Bearer ' + msg.autoToken }, redirect: 'error', signal: AbortSignal.timeout(1200)
      });
      if (!res.ok) return null;
      const a = await res.json();
      return a?.recurring === true && a.id === msg.authorizationId && a.expires > Date.now()
        && ['url', 'tabId', 'documentId', 'sessionId'].every((k) => a[k] === msg[k]) ? a : null;
    } catch { return null; }
  }

  function novaArchivedBinding(url) {
    const p = novaArchivedExactWitness, target = getLastTarget();
    return p && p.url === url && Date.now() - p.observedAt <= 8000 && p.tabId === target?.id && target?.url === url
      && target?.providerId === 'chatgpt' && getExtensionSession().ready && !novaManualRequests.size
      && !isMaintenanceBusy() ? { url: p.url, tabId: p.tabId, documentId: p.documentId, sessionId: SERVER_SESSION_ID } : null;
  }

  const legacyRoute = createLegacyRoute({
    durability: getDurability,
    readGrant: novaManualGrant,
    releaseGrant: writeNovaManualHold,
    bound: (b) => b?.sessionId === SERVER_SESSION_ID && !!b.documentId && getExtensionSession().ready
      && !novaManualRequests.size && !isMaintenanceBusy() && getLastTabs().some((t) => t.id === b.tabId && t.url === b.url)
  });

  const archivedReceiptRoute = createArchivedRoute({
    directory: path.dirname(novaManualGrantPath),
    durability: getDurability,
    readGrant: novaManualGrant,
    binding: novaArchivedBinding,
    stillBound: (b) => JSON.stringify(novaArchivedBinding(b?.url)) === JSON.stringify(b)
  });

  function handleHttp(req, res) {
    if (req.url === '/novawatch/legacy-recovery') { void legacyRoute(req, res); return true; }
    if (req.url.startsWith('/novawatch/archived-receipt?')) { void archivedReceiptRoute(req, res); return true; }
    return false;
  }

  function isAutoSendPending() {
    const target = getLastTarget();
    return [...novaManualRequests.values()].some((p) => p.autoId !== null && p.submit && p.expires > Date.now() && p.url === target?.url)
      || novaManualGrant(target?.url)?.pending?.origin === 'automatic';
  }

  async function handleUiMessage(ws, msg) {
    const target = getLastTarget(), owner = getExtensionSocket();
    if (msg.type === 'novawatch_exact_inspect') {
      const { requestId, tabId, url } = msg, authority = getExtensionSession();
      for (const [id, p] of novaReadRequests) if (p.expires <= Date.now() || p.client === ws) novaReadRequests.delete(id);
      if (!LOCAL_ADDRS.has(ws.remoteAddress) || ws.terminalOperatorOrigin
        || ws.clientKind !== 'browser' || !authority.ready || !/^novawatch-exact-[0-9a-f-]{36}$/.test(requestId)
        || novaReadRequests.has(requestId) || novaReadRequests.size >= 16
        || target?.id !== tabId || target?.url !== url || target?.providerId !== 'chatgpt') {
        safeSend(ws, { type: 'error', requestId, code: 'NOVA_EXACT_TARGET_NOT_VERIFIED' }); return true;
      }
      novaReadRequests.set(requestId, { client: ws, owner, tabId, url, expires: Date.now() + 12000 });
      forwardToExtension({ type: msg.type, requestId, tabId, url, manualStatus: msg.manualStatus === true }, ws);
      return true;
    }
    if (!['novawatch_manual_preflight', 'novawatch_manual_submit', 'novawatch_manual_reviewed',
      'novawatch_auto_preflight', 'novawatch_auto_submit', 'novawatch_auto_cancel'].includes(msg.type)) return false;

    const sessionId = SERVER_SESSION_ID, requestId = msg.requestId, requestedAt = Date.now(), durability = getDurability();
    const deny = () => { safeSend(ws, { type: 'novawatch_manual_result', requestId, sessionId, result: null }); return true; };
    const automatic = msg.type.startsWith('novawatch_auto_'), recurrence = automatic && msg.recurring === true;
    if (recurrence && (!LOCAL_ADDRS.has(ws.remoteAddress) || ws.terminalOperatorOrigin
      || ws.clientKind !== 'browser' || msg.sessionId !== sessionId || !owner)) return deny();
    const auto = recurrence ? await novaRecurringAuthority(msg, msg.type === 'novawatch_auto_cancel' ? 'cancel' : 'identify')
      : automatic ? novaAuto.validate(msg) : null;
    const submit = msg.type === 'novawatch_manual_submit' || msg.type === 'novawatch_auto_submit';
    const grant = novaManualGrant(msg.url), novaManualSecret = grant?.token, reusable = grant?.mode === 'manual';
    if (!novaManualSecret || (automatic ? (!auto || !reusable) : ((!reusable && novaManualConsumed) || typeof msg.token !== 'string'
      || !/^[a-f0-9]{64}$/.test(msg.token) || !crypto.timingSafeEqual(Buffer.from(msg.token), Buffer.from(novaManualSecret))))
      || !LOCAL_ADDRS.has(ws.remoteAddress) || ws.terminalOperatorOrigin || ws.clientKind !== 'browser'
      || !owner || getExtensionSocket() !== owner || !getExtensionSession().ready || isMaintenanceBusy()
      || msg.sessionId !== sessionId || !/^[0-9a-f-]{36}$/.test(requestId || '') || typeof msg.documentId !== 'string' || !msg.documentId
      || msg.tabId !== getLastTarget()?.id || msg.url !== getLastTarget()?.url || getLastTarget()?.providerId !== 'chatgpt') return deny();
    for (const [key, p] of novaManualRequests) if (p.expires <= Date.now()) novaManualRequests.delete(key);
    if (msg.type === 'novawatch_auto_cancel') {
      const cancelled = recurrence ? !!auto : novaAuto.cancel(msg);
      if (cancelled) for (const [id, p] of novaManualRequests) if (p.client === ws && p.owner === owner && p.autoId === auto.id) {
        safeSend(owner, { type: 'novawatch_auto_revoked', requestId: id, automaticAuthorizationId: auto.id });
      }
      safeSend(ws, { type: 'novawatch_manual_result', requestId, sessionId, result: { cancelled } }); return true;
    }
    if (automatic && (auto.consumed !== undefined || (submit && msg.text !== auto.text))) return deny();
    if (msg.type === 'novawatch_manual_reviewed') {
      const prev = grant.pending;
      const cleared = reusable && prev?.id === msg.reviewedId && Number.isFinite(prev.at) && Date.now() - prev.at >= 15000
        && !novaManualRequests.size && writeNovaManualHold(grant, prev.id, null);
      safeSend(ws, { type: 'novawatch_manual_result', requestId, sessionId, result: { reviewed: cleared === true } }); return true;
    }
    if ((reusable && novaManualGrant(msg.url)?.pending) || novaManualRequests.size
      || !/^https:\/\/chatgpt\.com\/dots\/[A-Za-z0-9_-]+~[A-Za-z0-9_-]+$/.test(msg.url)
      || (submit && (typeof msg.turnId !== 'string' || !msg.turnId || typeof msg.text !== 'string' || !msg.text.trim() || msg.text.length > 16000))) return deny();
    const permit = novaManualPreflight;
    if (submit && (!permit || permit.client !== ws || permit.owner !== owner || Date.now() > permit.expires
      || permit.tabId !== msg.tabId || permit.url !== msg.url || permit.documentId !== msg.documentId
      || permit.turnId !== msg.turnId || permit.autoId !== (auto?.id ?? null))) return deny();
    novaManualPreflight = null;
    const pending = {
      client: ws, owner, expires: requestedAt + (recurrence && submit ? 58000 : 11000), gestureExpires: requestedAt + 11000,
      submit, tabId: msg.tabId, url: msg.url, documentId: msg.documentId, turnId: msg.turnId, autoId: auto?.id ?? null
    };
    novaManualRequests.set(requestId, pending);
    if (submit) {
      if (automatic && (!await (recurrence ? novaRecurringAuthority(msg, 'reserve') : novaAuto.eligible(msg, auto, 'reserve'))
        || novaManualRequests.get(requestId) !== pending || (!recurrence && !novaAuto.claim(msg, auto)))) {
        novaManualRequests.delete(requestId); return deny();
      }
      if (automatic) pending.auto = { grant: auto, message: msg, gateUsed: false, recurrence };
      if (reusable) {
        if (!writeNovaManualHold(grant, null, { id: requestId, at: Date.now(), ...(automatic ? { origin: 'automatic' } : {}) })) {
          novaManualRequests.delete(requestId); return deny();
        }
        pending.grant = grant;
      } else novaManualConsumed = true;
      const tokenKey = recurrence ? null : automatic ? novaAuto.replayKey(auto)
        : 'nova-manual-' + crypto.createHash('sha256').update(novaManualSecret + (reusable ? ':' + requestId : '')).digest('hex');
      pending.tokenKey = tokenKey;
      const claim = recurrence ? await durability.claimRecurring({
        grantId: auto.armId, ordinal: auto.ordinal, limit: auto.limit, expires: auto.expires, armedAt: auto.armedAt,
        initialExpires: auto.initialExpires, firstExtensionAt: auto.firstExtensionAt, url: msg.url, tabId: msg.tabId,
        payload: 'NovaWatch delivery reference: ' + requestId + ' | ' + auto.text.trim()
      }, () => novaManualRequests.get(requestId) === pending && getExtensionSocket() === owner
        && getLastTarget()?.id === msg.tabId && getLastTarget()?.url === msg.url && !isMaintenanceBusy())
        : await durability.beforeDispatch({ type: 'send_prompt', requestId: tokenKey }, { targetClassId: 'online-origin', targetId: msg.tabId, providerId: 'chatgpt' });
      if (recurrence) pending.tokenKey = claim.requestId;
      if (grant.file && !reusable && novaManualGrant(msg.url)?.token === novaManualSecret) { try { fs.unlinkSync(novaManualGrantPath); } catch {} }
      if (!claim.ok || getExtensionSocket() !== owner || !getExtensionSession().ready || isMaintenanceBusy()
        || getLastTarget()?.id !== msg.tabId || getLastTarget()?.url !== msg.url) {
        const settled = !recurrence || !claim.ok || await durability.closeRecurringWithoutGesture(pending.tokenKey, true);
        const released = settled && pending.grant && writeNovaManualHold(pending.grant, requestId, null);
        novaManualRequests.delete(requestId);
        if (recurrence && !claim.ok && claim.code === 'prior-recurring-delivery-unsettled' && released === true) {
          const exact = { url: pending.url, tabId: pending.tabId, documentId: pending.documentId, sessionId, turnId: pending.turnId };
          safeSend(ws, { type: 'novawatch_manual_result', requestId, sessionId, result: { requestId, exact, committed: false, gestureAttempted: false, code: claim.code } });
          return true;
        }
        return deny();
      }
    }
    if (!safeSend(owner, {
      type: automatic ? (submit ? 'novawatch_manual_submit' : 'novawatch_manual_preflight') : msg.type,
      requestId, sessionId, tabId: msg.tabId, url: msg.url, documentId: msg.documentId,
      ...(submit ? { turnId: msg.turnId, text: automatic ? auto.text : msg.text, ...(automatic ? { automaticAuthorizationId: auto.id } : {}), ...(recurrence ? { recurringReceipt: true, receiptUntil: pending.expires } : {}) } : {})
    })) {
      const settled = !recurrence || await durability.closeRecurringWithoutGesture(pending.tokenKey, true);
      if (settled && pending.grant) writeNovaManualHold(pending.grant, requestId, null);
      novaManualRequests.delete(requestId);
      return deny();
    }
    return true;
  }

  async function handleExtensionMessage(ws, msg) {
    const durability = getDurability();
    if (msg.type === 'novawatch_auto_gesture_check') {
      const p = novaManualRequests.get(msg.requestId), a = p?.auto;
      const bound = () => p?.owner === ws && getExtensionSocket() === ws && getExtensionSession().ready
        && p.client?.readyState === WebSocket.OPEN && msg.sessionId === SERVER_SESSION_ID && msg.automaticAuthorizationId === p.autoId
        && msg.url === p.url && msg.tabId === p.tabId && msg.documentId === p.documentId && msg.turnId === p.turnId
        && getLastTarget()?.id === p.tabId && getLastTarget()?.url === p.url && p.gestureExpires > Date.now() && !isMaintenanceBusy();
      let allow = false;
      if (a && !a.gateUsed && bound()) {
        a.gateUsed = true;
        allow = !!await (a.recurrence ? novaRecurringAuthority(a.message, 'gesture') : novaAuto.eligible(a.message, a.grant, 'gesture'))
          && bound() && novaManualRequests.get(msg.requestId) === p;
        a.gateAllowed = allow;
      }
      safeSend(ws, { type: 'novawatch_auto_gesture_result', requestId: msg.requestId, allow, expiresAt: allow ? Date.now() + 250 : null });
      return true;
    }
    if (msg.type === 'novawatch_manual_result') {
      const p = novaManualRequests.get(msg.requestId), r = msg.result;
      if (!p || p.owner !== ws || msg.sessionId !== SERVER_SESSION_ID) return true;
      novaManualRequests.delete(msg.requestId);
      const x = p.submit ? r?.exact : r;
      const matching = p.expires >= Date.now() && x?.sessionId === SERVER_SESSION_ID && x.documentId === p.documentId
        && x.url === p.url && x.tabId === p.tabId && (!p.submit || (x.turnId === p.turnId && r.requestId === msg.requestId))
        && (!p.auto?.recurrence || (getLastTarget()?.id === p.tabId && getLastTarget()?.url === p.url));
      if (matching && !p.submit && r.ready === true && typeof r.turnId === 'string' && r.turnId) {
        novaManualPreflight = { ...p, turnId: r.turnId, expires: Date.now() + 4500 };
      }
      let recurringSettled = false;
      if (matching && p.submit && (!p.auto || p.auto.gateAllowed === true) && r.committed === true && r.observedInConversation === true
        && r.authorRole === 'user' && (!p.auto?.recurrence || r.receiptReference === msg.requestId)
        && typeof r.messageId === 'string' && r.messageId
        && (!p.auto || /^([A-Za-z0-9_-]{16,100})~\1~CalpicoMessage~Sentinel_[a-f0-9]{32}$/.test(r.messageId))) {
        if (p.auto?.recurrence) {
          recurringSettled = await durability.confirmRecurring(p.tokenKey, r.messageId, () => true);
          if (!recurringSettled) { safeSend(p.client, { type: msg.type, requestId: msg.requestId, sessionId: SERVER_SESSION_ID, result: null }); return true; }
        } else {
          await durability.observe({ type: 'prompt_accepted', requestId: p.tokenKey }, { targetClassId: 'online-origin', targetId: p.tabId, providerId: 'chatgpt' });
        }
        if (p.grant) writeNovaManualHold(p.grant, msg.requestId, null);
      } else if (matching && p.grant && r.committed === false && r.gestureAttempted === false) {
        if (p.auto?.recurrence && !await durability.closeRecurringWithoutGesture(p.tokenKey, true, r.code)) {
          safeSend(p.client, { type: msg.type, requestId: msg.requestId, sessionId: SERVER_SESSION_ID, result: null }); return true;
        }
        writeNovaManualHold(p.grant, msg.requestId, null);
      }
      const currentReceipt = !p.auto?.recurrence || !r?.committed || recurringSettled;
      safeSend(p.client, {
        type: msg.type, requestId: msg.requestId, sessionId: SERVER_SESSION_ID,
        result: matching && currentReceipt && (!p.auto || r?.gestureAttempted === false || p.auto.gateAllowed === true)
          ? { ...r, ...(recurringSettled ? { recurringSettled: true } : {}) } : null
      });
      return true;
    }
    if (msg.type === 'novawatch_exact_observation') {
      const p = novaReadRequests.get(msg.requestId), result = msg.result, target = getLastTarget();
      if (!p || p.owner !== ws) return true;
      novaReadRequests.delete(msg.requestId);
      if (p.expires < Date.now() || p.tabId !== msg.tabId || p.url !== msg.url
        || target?.id !== p.tabId || target?.url !== p.url || typeof msg.documentId !== 'string'
        || result?.verified !== true) return true;
      novaArchivedExactWitness = { url: p.url, tabId: p.tabId, documentId: msg.documentId, observedAt: Date.now() };
      safeSend(p.client, {
        type: msg.type, requestId: msg.requestId, tabId: p.tabId, url: p.url, documentId: msg.documentId,
        result: {
          manualCode: MANUAL_CODES.has(result.manualCode) ? result.manualCode : null,
          verified: true, state: result.state === 'responding' ? 'responding' : 'unknown',
          typing: result.typing === true, hasText: result.hasText === true,
          browserTool: ['present', 'not-observed'].includes(result.browserTool) ? result.browserTool : 'unavailable'
        }
      });
      return true;
    }
    return false;
  }

  return { handleHttp, handleUiMessage, handleExtensionMessage, isAutoSendPending };
}

module.exports = { createServerNovaWatch };
