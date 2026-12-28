'use strict';
// Runs World Book's own codebase check (line cap, syntax, runtime checks, CSS, HTML ids) in every domain-contract pass.
const test = require('node:test');
const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const path = require('node:path');

const root = path.resolve(__dirname, '..', 'tools', 'World-Book');
const python = process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3');

test('World Book codebase check passes', () => {
  const run = spawnSync(python, ['-B', 'tools/check_codebase.py'], { cwd: root, encoding: 'utf8', timeout: 120000 });
  assert.equal(run.error, undefined, String(run.error));
  assert.equal(run.status, 0, `check_codebase.py failed:\n${run.stdout}\n${run.stderr}`);
  assert.match(run.stdout, /CODEBASE CHECK PASSED/);
});
