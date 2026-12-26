'use strict';
const { createHash } = require('node:crypto');

const notBlank = (s, max) => typeof s === 'string' && s.trim().length > 0 && s.length <= max;
const same = (a, b) => !!a && !!b && ['url', 'tabId', 'documentId', 'sessionId'].every((k) => a[k] === b[k]);

function fixtureNexusReservation({ durability, withExactOwner, ownerContext, simulateExact } = {}) {
  if (!durability || [withExactOwner, ownerContext, simulateExact].some((fn) => typeof fn !== 'function')) {
    throw Error('Missing fixture owner');
  }
  return async function reserveAndSubmitExact({ authorization: a, preflight, atCommit }) {
    const requestId = 'nova-auto-' + createHash('sha256').update(JSON.stringify([a.binding.url, a.id])).digest('hex');
    const meta = { targetClassId: 'online-origin', targetId: a.binding.tabId, providerId: 'chatgpt' };
    const refused = () => ({ authorizationId: a.id, outcome: 'not-submitted', gestureAttempted: false });
    return withExactOwner(async () => {
      const prior = durability.query(requestId);
      if (prior.reliable !== true || prior.entry) return refused();
      const claim = await durability.beforeDispatch({ type: 'send_prompt', requestId }, meta);
      if (!claim.ok) return refused();
      let passed = false;
      const result = await simulateExact({
        authorization: a,
        preflight,
        requestId,
        beforeGesture() {
          if (passed) return false;
          passed = atCommit(ownerContext(), preflight);
          return passed;
        }
      });
      if (result?.gestureAttempted === false) return refused();
      if (!passed || result?.requestId !== requestId || result?.authorRole !== 'user' || result?.observedInConversation !== true
        || !same(result.binding, a.binding) || !notBlank(result.messageId, 512)) return null;
      const entry = await durability.observe({ type: 'prompt_accepted', requestId }, meta);
      if (entry?.state !== 'accepted') return null;
      return { authorizationId: a.id, consumed: true, outcome: 'accepted', authorRole: 'user', messageId: result.messageId, binding: a.binding };
    });
  };
}

module.exports = { fixtureNexusReservation };
