const test = require('node:test');
const assert = require('node:assert/strict');
const pageState = require('../extension/content/chatgpt-page-state.js');

test('conversation-limit errors request explicit participant rebinding', () => {
  const issue = pageState.classifyIssueText("You've reached the maximum length for this conversation. Start a new chat to continue.");
  assert.equal(issue.code, 'CHATGPT_CONVERSATION_LIMIT');
  assert.equal(issue.terminal, true);
  assert.equal(issue.rebindRecommended, true);
  assert.match(issue.message, /replacement ChatGPT chat/i);
});

test('connection interruption is transient before the grace period expires', () => {
  const issue = pageState.classifyIssueText('Connection interrupted. Waiting for the complete answer...');
  assert.equal(issue.code, 'CHATGPT_CONNECTION_INTERRUPTED');
  assert.equal(issue.terminal, false);
  assert.equal(issue.retryable, true);
  assert.equal(issue.graceMs, 60000);
});

test('rate limits and response generation failures surface as terminal turn errors', () => {
  assert.equal(pageState.classifyIssueText('Too many requests. Please try again later.').code, 'CHATGPT_RATE_LIMIT');
  assert.equal(pageState.classifyIssueText('There was an error generating a response.').code, 'CHATGPT_RESPONSE_FAILED');
});

test('conversation-unavailable errors recommend rebinding but ordinary prose is ignored', () => {
  const missing = pageState.classifyIssueText('Unable to load conversation 123.');
  assert.equal(missing.code, 'CHATGPT_CONVERSATION_UNAVAILABLE');
  assert.equal(missing.rebindRecommended, true);
  assert.equal(pageState.classifyIssueText('I fixed an error in my code yesterday.'), null);
});

test('trusted error surfaces preserve unknown provider failures without making all page text an error', () => {
  const issue = pageState.classifyIssueText('Upload failed. Please retry.', { trustedSurface: true });
  assert.equal(issue.code, 'CHATGPT_PROVIDER_ERROR');
  assert.equal(issue.terminal, true);
  assert.equal(pageState.classifyIssueText('Upload failed. Please retry.'), null);
});

test('NovaWatch accepts one new, timely receipt in the same room after a retained conversation anchor', () => {
  const { dotsRecurringPayload, dotsRecurringReceipt } = require('../extension/content/chatgpt-novawatch.js');
  const request = 'request-42';
  const text = dotsRecurringPayload(request, '  fixture  ');
  assert.equal(text, 'NovaWatch delivery reference: request-42 | fixture');
  const anchor = { id: 'b', room: 'room', text: 'Earlier' };
  const receipt = { id: 'c', room: 'room', at: 10000, text };
  const read = rows => dotsRecurringReceipt(rows, ['a', 'b'], 'room', 10000, 10500, request);
  assert.equal(read([anchor, receipt, { ...receipt, id: 'd', text: 'Later' }]), receipt);
  for (const rows of [
    [receipt], [{ ...anchor, id: 'unexpected' }, anchor, receipt],
    [{ ...anchor, text }, receipt], [anchor, receipt, { ...receipt, id: 'd' }],
    [anchor, { ...receipt, id: 'a' }], [anchor, { ...receipt, room: 'other' }],
    [anchor, { ...receipt, at: 8999 }], [anchor, { ...receipt, at: 11501 }],
    [anchor, { ...receipt, text: 'quoted\n' + text }], [anchor, { ...receipt, text: text.replace('42', '420') }]
  ]) assert.equal(read(rows), null);
});

test('NovaWatch inspection stays read-only and invalidates preflight when composer ownership changes', async () => {
  const filename = require.resolve('../extension/content/chatgpt-novawatch.js');
  const exact = { url: 'https://chatgpt.com/dots/fixture', documentId: 'doc', sessionId: 'session', tabId: 7 };
  const requestId = '8f362169-25ab-47a9-857a-55b1fde172ed';
  const element = label => ({
    isConnected: true, closest: () => null, getClientRects: () => [{}], getAttribute: key => key === 'aria-label' ? label : null
  });
  let draft = '', modal = false, blocked = false, pending = false, writes = 0;
  const buttons = [element('Send message')], editors = [element('Message')], statuses = [];
  const form = {
    isConnected: true, querySelector: () => pending ? {} : null,
    querySelectorAll: selector => selector.startsWith('textarea') ? editors : selector.startsWith('button') ? buttons : []
  };
  editors[0].closest = selector => selector === 'form' ? form : null;
  const document = {
    visibilityState: 'visible',
    querySelector: () => ({ querySelectorAll: () => statuses }),
    querySelectorAll: selector => selector.startsWith('[aria-label') ? editors :
      selector.startsWith('[aria-modal') ? (modal ? [element('Dialog')] : []) : buttons
  };
  const ctx = {
    document, location: { href: exact.url }, getComputedStyle: () => ({ display: 'block', visibility: 'visible' }),
    BrowserAiBridgeProviderHealthContent: { currentHealth: () => ({ state: 'ready', blocking: blocked }) }
  };
  require('node:vm').runInNewContext(require('node:fs').readFileSync(filename, 'utf8'), ctx, { filename });
  const adapter = ctx.BrowserAiBridgeChatGptNovaWatch.createChatGptNovaWatch({
    input: { findComposer: () => editors[0], composerText: () => draft, isDisabledControl: () => false,
      setComposerText() { writes++; } },
    answer: { userNodes: () => [] }
  });
  const query = (type, overrides = {}) => {
    let result;
    const message = { type, exact, exactConversationUrl: exact.url, requestId, ...overrides };
    assert.equal(adapter.handleMessage(message, reply => { result = reply; }), 'handled');
    return result;
  };
  const status = () => query('novawatch_manual_status').code;
  const preflight = () => query('novawatch_manual_preflight');
  assert.equal(query('novawatch_recurring_read_receipt'), null);
  assert.equal(status(), 'preflight-ready');
  assert.equal(query('novawatch_exact_inspect', { exactConversationUrl: exact.url + '-other' }).verified, false);
  statuses.push({ ...element(), textContent: 'Nova is typing…' });
  const inspection = query('novawatch_exact_inspect');
  assert.equal(inspection.state, 'responding');
  assert.equal(inspection.canSubmit, false);
  statuses[0].closest = () => ({});
  assert.equal(query('novawatch_exact_inspect').typing, false);
  draft = 'owner draft';
  assert.equal(status(), 'draft-present');
  assert.equal(preflight(), null);
  draft = '';
  blocked = true; assert.equal(status(), 'provider-health-hold'); blocked = false;
  pending = true; assert.equal(status(), 'attachments-or-pending'); pending = false;
  modal = true; assert.equal(status(), 'provider-modal-hold'); modal = false;
  editors.push(element('Message')); assert.equal(status(), 'composer-scope-unverified'); editors.pop();
  adapter.beginBaseManual(); assert.equal(status(), 'context-unavailable'); adapter.endBaseManual();
  const ticket = preflight();
  assert.equal(ticket.turnId, 'nova-preflight-' + requestId);
  editors[0] = { ...editors[0] };
  const result = await new Promise(resolve => {
    const response = adapter.handleMessage({ type: 'send_prompt', exact: ticket, exactConversationUrl: exact.url,
      requestId, text: 'fixture' }, resolve);
    assert.equal(response, 'async');
  });
  assert.equal(result.committed, false);
  assert.equal(result.gestureAttempted, false);
  assert.equal(query('novawatch_recurring_read_receipt', { exact: ticket }), null);
  assert.equal(writes, 0);
});
