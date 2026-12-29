'use strict';
// Opt-in only. The timed runner owns the console and still captures normal stdio.
const fs = require('node:fs');
const { tracingChannel } = require('node:diagnostics_channel');
const visible = process.platform === 'win32' && process.env.EVEOS_VISIBLE_TEST_CONSOLE === '1';
const preload = visible ? ['--require', __filename] : [];
const path = require('node:path');
const entry = path.basename(process.argv[1] || '');
const owner = ['recurring-http.test.cjs', 'settings.test.cjs'].includes(entry) ? 'NovaWatch'
  : entry === 'piano_layout_preference_smoke.cjs' ? 'Piano'
  : entry.startsWith('world_book_') ? 'World Book' : 'Nexus';
const logName = owner === 'Nexus' ? 'nexus-browser-listeners.jsonl' : 'fixture-listeners.jsonl';
const record = path.resolve(__dirname, '../../../data/runtime/smoke-results', logName);
const fd = visible ? fs.openSync('\\\\.\\CONOUT$', 'w') : null;

function write(message) {
  if (visible) fs.writeSync(fd, message);
}

if (visible) {
  fs.mkdirSync(path.dirname(record), { recursive: true });
  // Observe the real ephemeral port after bind, including in node --test workers.
  tracingChannel('net.server.listen').asyncEnd.subscribe(({ server }) => {
    const address = server.address();
    if (!address || typeof address === 'string') return;
    const log = (state) => {
      write('[' + owner + ' test] pid=' + process.pid + ' port=' + address.port + ' ' + state + '\n');
      const row = { owner, pid: process.pid, port: address.port, state, time: new Date().toISOString() };
      fs.appendFileSync(record, JSON.stringify(row) + '\n');
    };
    log('listening');
    server.once('close', () => log('closed'));
  });
}
module.exports = { visible, preload, write };
