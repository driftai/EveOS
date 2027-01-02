'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');

const ROOT = path.resolve(__dirname, '..');

test('sync-nexus-browser-port validates runtime-config.js against config/eveos-ports.json', () => {
  const scriptPath = path.join(ROOT, 'tools', 'audit', 'sync-nexus-browser-port.js');
  const out = execFileSync(process.execPath, [scriptPath], {
    cwd: ROOT,
    encoding: 'utf8',
    timeout: 8000,
  });
  assert.match(out, /NEXUS_BROWSER_PORT_CONFIG_OK/);

  const registry = JSON.parse(fs.readFileSync(path.join(ROOT, 'config', 'eveos-ports.json'), 'utf8'));
  const runtimeCfg = require('../tools/Nexus-Browser/extension/runtime-config.js');
  assert.equal(runtimeCfg.port, Number(registry.ports.NEXUS_BROWSER_PORT.port));
  assert.equal(
    runtimeCfg.controlOrigin,
    `http://127.0.0.1:${Number(registry.ports.GEMINI_CONTROL_PORT.port)}`,
  );
  assert.equal(runtimeCfg.healthUrl, `http://127.0.0.1:${runtimeCfg.port}/health`);
});
