const test = require('node:test');
const assert = require('node:assert/strict');
const { createServerDurability } = require('../dex/server-durability.js');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { createTurnLedger } = require('../dex/turn-ledger.js');

test('concurrent identical dispatches acquire the durable boundary only once', async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'dex-dispatch-race-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const ledger = createTurnLedger({ filePath: path.join(dir, 'turns.jsonl') });
  const durability = createServerDurability({ ledger, incidents: { record() {}, stats() { return {}; } } });
  const results = await Promise.all(Array.from({ length: 12 }, () =>
    durability.beforeDispatch({ type: 'send_prompt', requestId: 'same-turn' })));
  assert.equal(results.filter(result => result.ok).length, 1);
  assert.equal(results.filter(result => result.duplicate).length, 11);
  assert.equal(ledger.entry('same-turn').dispatchAttempts, 1);
  assert.equal((await durability.beforeDispatch({ type: 'send_prompt', requestId: 'next-turn' })).ok, true);
});

function fakeLedger() {
  const values = new Map();
  return {
    entry(id) { return values.get(id) || null; },
    async record(id, state, meta = {}) {
      const value = { requestId: id, state, ...meta };
      values.set(id, value);
      return value;
    },
    status(id) { return { reliable: true, entry: values.get(id) || null }; },
    stats() { return { reliable: true, entries: values.size, active: values.size }; }
  };
}

test('localhost durability marks the dispatch boundary before provider side effects', async () => {
  const ledger = fakeLedger();
  const durability = createServerDurability({
    ledger,
    incidents: { record() {}, stats: () => ({ count: 0, last: null }) }
  });
  const first = await durability.beforeDispatch(
    { type: 'send_prompt', requestId: 'dex-1' },
    { targetClassId: 'online-origin', targetId: 3, providerId: 'muse' }
  );
  assert.equal(first.ok, true);
  assert.equal(ledger.entry('dex-1').state, 'dispatching');

  await durability.observe({ type: 'prompt_accepted', requestId: 'dex-1' });
  await durability.observe({ type: 'response_final', requestId: 'dex-1' });
  assert.equal(durability.query('dex-1').entry.state, 'completed');
});

test('localhost durability blocks an identical request id after dispatch may have occurred', async () => {
  const ledger = fakeLedger();
  const durability = createServerDurability({
    ledger,
    incidents: { record() {}, stats: () => ({ count: 0, last: null }) }
  });
  await durability.beforeDispatch({ type: 'send_prompt', requestId: 'dex-1' });
  const duplicate = await durability.beforeDispatch({ type: 'send_prompt', requestId: 'dex-1' });
  assert.equal(duplicate.ok, false);
  assert.equal(duplicate.duplicate, true);
});

test('ledger-only timeout failure does not duplicate incidents and can later complete', async () => {
  const ledger = fakeLedger();
  const incidentRows = [];
  const durability = createServerDurability({
    ledger,
    incidents: { record(value) { incidentRows.push(value); }, stats: () => ({ count: incidentRows.length, last: incidentRows.at(-1) || null }) }
  });
  await durability.beforeDispatch({ type: 'send_prompt', requestId: 'dex-timeout' });
  await durability.markFailed('dex-timeout', 'RECOVERY_TIMEOUT', { providerId: 'muse' });
  assert.equal(durability.query('dex-timeout').entry.state, 'failed');
  assert.equal(incidentRows.length, 0);

  await durability.observe({ type: 'response_final', requestId: 'dex-timeout' }, { providerId: 'muse' });
  assert.equal(durability.query('dex-timeout').entry.state, 'completed');
});

test('configureDurability returns previous stores for clean restoration', () => {
  const { configureDurability } = require('../server.js');
  const dummy1 = { id: 'dummy-1' };
  const dummy2 = { id: 'dummy-2' };
  const initial = configureDurability({ durability: dummy1, dexStateStore: dummy1 });
  const restored = configureDurability({ durability: dummy2, dexStateStore: dummy2 });
  assert.equal(restored.durability, dummy1);
  assert.equal(restored.dexStateStore, dummy1);
  configureDurability(initial);
});

test('bounded recurring owner can durably use 500 attempts in 24 hours, never beyond the approved ceiling', async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'novawatch-recurring-cap-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const filePath=path.join(dir, 'turns.jsonl');
  const load=()=>createServerDurability({ ledger:createTurnLedger({filePath,maxBytes:32768}), incidents:{record(){}} });
  let durability=load();
  const armedAt = Date.now() - 1000, expires = armedAt + 1440*60*1000;
  const url = 'https://chatgpt.com/dots/test~room';
  const grantId = '464a9694-846f-4914-bea9-58c21a7af34c', tabId = 9;
  const base = { grantId, limit: 500, url, expires, armedAt, initialExpires: expires, tabId };
  const owner = () => true;
  const claim = (ordinal, changes = {}, check = owner) =>
    durability.claimRecurring({ ...base, ordinal, ...changes }, check);
  assert.equal((await claim(1, { limit: 501 })).ok, false);
  assert.equal((await claim(1, { expires: expires+1, initialExpires: expires+1 })).ok, false);
  assert.equal((await claim(1, { armedAt: undefined, initialExpires: undefined })).ok, false);
  assert.equal((await claim(1, {}, () => false)).ok, false);
  assert.equal((await claim(500)).ok, false);
  for (let ordinal = 1; ordinal <= 500; ordinal++) {
    if (ordinal === 251) {
      durability=load(); // Exact ordinal history survives restart and compaction.
      assert.equal((await claim(ordinal, { limit: 499 })).ok, false);
      assert.equal((await claim(ordinal-1)).ok, false);
    }
    const result = await claim(ordinal);
    assert.equal(result.ok, true, 'ordinal ' + ordinal);
    assert.equal(await durability.confirmRecurring(result.requestId, 'fixture-message-' + ordinal, owner), true);
  }
  assert.equal((await claim(500)).ok, false);
  assert.equal((await claim(501)).ok, false);
});
