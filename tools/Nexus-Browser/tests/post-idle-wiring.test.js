'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '..');
const read = (file) => fs.readFileSync(path.join(root, file), 'utf8');
const protocol = require('../public/dex-protocol');
const browser = require('../public/dex-provider-control');
const content = require('../extension/content/dex-provider-control');
const routing = require('../dex/provider-control-routing');
const revision = require('../extension/content/provider-adapter-revision');
const cli = require('../scripts/dexctl');
const names = ['arm_post_idle', 'post_idle_status', 'cancel_post_idle', 'report_post_idle'];

test('provider/extension/browser registries all recognize exact post-idle commands', () => {
  for (const name of names) {
    assert.equal(protocol.PROVIDER_CONTROL_ACTIONS.has(name), true, name);
    assert.equal(browser.ACTIONS.has(name), true, name);
    assert.equal(content.ACTIONS.has(name), true, name);
  }
  assert.deepEqual([...routing.MUTATING_ACTIONS].sort(), [...browser.MUTATING_ACTIONS].sort());
  assert.ok(revision.ADAPTER_REVISION >= 54);
});
test('localhost owns authorization, global idleness and atomic one-shot dispatch', () => {
  const server = read('server.js');
  const router = read('dex/provider-control-routing.js');
  const scheduler = read('dex/server-scheduler.js');
  const helper = read('dex/post-idle-maintenance.js');
  const runtime = read('dex/server-post-idle.js');
  const ui = read('dex/server-ensure-ui.js');
  assert.match(server, /startPostIdleMaintenance/);
  assert.match(runtime, /createPostIdleMaintenance/);
  assert.match(ui, /ensure_dex_ui/);
  assert.match(runtime, /getState: \(\) => dexStateStore\.load\(\)/);
  assert.match(runtime, /getTarget: \(id\) => localTargets\.getLocalTarget\(id\)/);
  assert.match(server, /maintenanceBusy: \(\) => !!postIdleMaintenance\?\.leaseActive\(\)/);
  assert.match(router, /POST_IDLE_ACTIONS\.has\(action\)/);
  assert.match(router, /commitOriginReceipt\(origin, result, requestId\)/);
  assert.match(scheduler, /if \(maintenanceBusy\(\)\) return/);
  assert.match(helper, /job\.state = 'claimed'; save\(\)/);
  assert.match(helper, /job\.state = job\.deliveryAcceptedAt \? 'awaiting_report' : 'outcome_unknown'/);
  assert.match(helper, /readGit/);
  assert.match(helper, /readyRooms\(/);
});
test('existing Astro can return an authenticated report without another Dex turn', () => {
  const parsed = cli.commandFrom({ commandName: 'report-post-idle',
    positionals: ['post-idle-abc'], options: { result: 'success', doctorOk: 'true',
      globalIdle: 'true', adapterRevision: '38', newSession: 'fresh',
      summary: 'All checks green.' } });
  assert.equal(parsed.action, 'report_post_idle');
  assert.equal(parsed.jobId, 'post-idle-abc');
  assert.equal(parsed.doctorOk, true);
  assert.equal(parsed.adapterRevision, 38);
  assert.match(read('DEX-MODE.md'), /Durable post-idle maintenance handoff/);
  assert.match(read('dex/post-idle-maintenance.js'), /no acknowledgement loop/i);
});

test('post-idle dispatch preserves the source and command and refuses unsupported actions', () => {
  const { runPostIdleCommand } = require('../dex/post-idle-control.js');
  const source = { targetId: 17 };
  for (const [action, method] of Object.entries({
    arm_post_idle: 'arm', post_idle_status: 'status', cancel_post_idle: 'cancel', report_post_idle: 'report'
  })) {
    const command = { action };
    const service = { [method]: input => input };
    const result = runPostIdleCommand(service, action, source, command);
    assert.equal(result.source, source);
    assert.equal(result.command, command);
  }
  assert.equal(runPostIdleCommand(null, 'arm_post_idle').code, 'POST_IDLE_UNAVAILABLE');
  assert.equal(runPostIdleCommand({}, 'unsupported').code, 'POST_IDLE_BAD_ACTION');
});

test('a post-idle lease blocks a new relay before any room lookup', () => {
  const { createDexServerScheduler } = require('../dex/server-scheduler.js');
  let busy = true, reads = 0;
  const scheduler = createDexServerScheduler({
    maintenanceBusy: () => busy, stateStore: { load() { reads++; return { rooms: [] }; } }
  });
  const input = { roomId: 'missing', sourceMessageId: 'message' };
  assert.equal(scheduler.startRelay(input).code, 'POST_IDLE_LEASE_BUSY');
  assert.equal(reads, 0);
  busy = false;
  assert.equal(scheduler.startRelay(input).code, 'DEX_RELAY_SOURCE_NOT_FOUND');
  assert.equal(reads, 1);
});
