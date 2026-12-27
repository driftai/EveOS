'use strict';
// Behavioral contracts for tools/Tab-Collector/extension/collector.js: reuses the browser harness's
// qualifyTabCollector (pure Node, mocked chrome API) and checks the UMD export both popup and Node rely on.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const COLLECTOR = path.join(ROOT, 'tools/Tab-Collector/extension/collector.js');
const { qualifyTabCollector } = require(path.join(ROOT, 'tools/extensions/tab-collector-regression.cjs'));

test('collect/open/parse contract from the tab-collector harness passes with a mocked chrome API', async () => {
  assert.strictEqual(await qualifyTabCollector(), 7);
});

test('CommonJS export is the frozen collector API', () => {
  const api = require(COLLECTOR);
  assert.deepStrictEqual(Object.keys(api).sort(), ['MAX_OPEN', 'collect', 'open', 'parseUrls']);
  assert.ok(Object.isFrozen(api));
  assert.strictEqual(api.MAX_OPEN, 100);
});

test('popup context (no module) gets the same API on the global root', async () => {
  const sandbox = {};
  vm.runInNewContext(fs.readFileSync(COLLECTOR, 'utf8'), sandbox);
  const api = sandbox.EveOSTabCollector;
  assert.ok(api, 'popup.js reads EveOSTabCollector from the window global');
  assert.strictEqual(typeof api.collect, 'function');
  const chrome = { tabs: { query: async () => [{ index: 1, url: 'https://b.test/' }, { index: 0, url: 'https://a.test/' }] } };
  const result = await api.collect(chrome, 3);
  assert.deepStrictEqual({ ...result }, { count: 2, total: 2, text: 'https://a.test/\nhttps://b.test/' });
  await assert.rejects(api.collect(chrome, 1.5), /No browser window selected/);
});
