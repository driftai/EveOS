'use strict';
// Behavioral contracts for tools/extensions assembly (throwaway git fixtures) and the popup corner check (fake page).
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { execFileSync, spawnSync } = require('node:child_process');

const ROOT = path.resolve(__dirname, '..');
const ASSEMBLE = path.join(ROOT, 'tools/extensions/assemble.cjs');
const { plan } = require(ASSEMBLE);

const write = (root, file, text) => {
  fs.mkdirSync(path.dirname(path.join(root, file)), { recursive: true });
  fs.writeFileSync(path.join(root, file), typeof text === 'string' ? text : JSON.stringify(text));
};

function fixture({ modules, tool = {}, files = { 'worker.js': '//w', 'popup.html': '<p>' } } = {}) {
  const root = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'eveos-assemble-')));
  execFileSync('git', ['init', '-q'], { cwd: root });
  write(root, 'extension/manifest.base.json', { manifest_version: 3, permissions: ['storage'], host_permissions: ['http://127.0.0.1/*'] });
  write(root, 'extension/modules.json', { modules: modules || [
    { id: 'alpha', source: 'tools/A/ext', entry: 'worker.js', popup: 'popup.html', label: 'Alpha' }] });
  write(root, 'tools/A/ext/manifest.json', { permissions: ['tabs', 'storage'],
    optional_host_permissions: ['http://127.0.0.1/*', 'https://x.test/*'], ...tool });
  for (const [name, text] of Object.entries(files)) write(root, `tools/A/ext/${name}`, text);
  return root;
}

test('plan merges permissions, prefixes module assets and emits the loader config', () => {
  const root = fixture({ tool: { content_scripts: [{ matches: ['<all_urls>'], js: ['cs.js'], css: ['cs.css'] }],
    web_accessible_resources: [{ resources: ['popup.html'], matches: ['<all_urls>'] }] },
  files: { 'worker.js': '//w', 'popup.html': '<p>', 'cs.js': '//c', 'cs.css': 'a{}', 'notes.txt': 'skip' } });
  const { manifest, files } = plan(root);
  assert.deepStrictEqual([...manifest.permissions], ['storage', 'tabs']);
  assert.deepStrictEqual([...manifest.optional_host_permissions], ['https://x.test/*']);
  assert.deepStrictEqual([...manifest.content_scripts[0].js], ['modules/alpha/cs.js']);
  assert.deepStrictEqual([...manifest.content_scripts[0].css], ['modules/alpha/cs.css']);
  assert.deepStrictEqual([...manifest.web_accessible_resources[0].resources], ['modules/alpha/popup.html']);
  assert.ok(files.has('modules/alpha/worker.js') && !files.has('modules/alpha/notes.txt'));
  const config = files.get('modules/config.js').toString();
  assert.match(config, /EveOSExtensionModuleRoots = \{"alpha":"modules\/alpha\/"\}/);
  assert.match(config, /"popup":"modules\/alpha\/popup.html","label":"Alpha"/);
  assert.match(config, /EveOSExtensionModuleBuilds = Object.freeze\(\{"alpha":"[0-9a-f]{64}"\}\)/);
});

test('plan rejects duplicate module IDs, missing entries and bad popups', () => {
  const dup = { id: 'alpha', source: 'tools/A/ext', entry: 'worker.js' };
  assert.throws(() => plan(fixture({ modules: [dup, dup] })), /Invalid\/duplicate extension module ID/);
  assert.throws(() => plan(fixture({ modules: [{ ...dup, entry: 'gone.js' }] })), /Missing module entry: alpha/);
  assert.throws(() => plan(fixture({ modules: [{ ...dup, popup: 'gone.html' }] })), /Missing\/invalid module popup: alpha/);
});

test('plan refuses symlinked module assets', () => {
  const root = fixture();
  fs.symlinkSync(path.join(root, 'extension/modules.json'), path.join(root, 'tools/A/ext/link.json'));
  assert.throws(() => plan(root), /Unsafe module asset/);
});

test('plan fails when a content script names an asset the module does not ship', () => {
  const root = fixture({ tool: { content_scripts: [{ matches: ['<all_urls>'], js: ['worker.js'], css: ['missing.css'] }] } });
  assert.throws(() => plan(root), /Missing extension content asset: modules\/alpha\/missing.css/);
});

test('CLI writes the official manifest and inventory, then audits staleness', () => {
  const root = fixture();
  write(root, 'tools/extensions/assemble.cjs', fs.readFileSync(ASSEMBLE, 'utf8'));
  const cli = (...args) => spawnSync(process.execPath, [path.join(root, 'tools/extensions/assemble.cjs'), ...args],
    { cwd: root, encoding: 'utf8' });
  let run = cli('--write');
  assert.equal(run.status, 0, run.stderr);
  assert.match(run.stdout, /EVEOS_EXTENSION_ASSEMBLY_OK modules=1 assets=4/);
  const manifest = JSON.parse(fs.readFileSync(path.join(root, 'extension/manifest.json'), 'utf8'));
  assert.deepStrictEqual(manifest.permissions, ['storage', 'tabs']);
  const inventory = JSON.parse(fs.readFileSync(path.join(root, 'extension/modules/assembly.json'), 'utf8'));
  assert.match(inventory['modules/alpha/worker.js'], /^[0-9a-f]{64}$/);
  assert.equal(cli('--assets').status, 0);
  fs.writeFileSync(path.join(root, 'extension/modules/alpha/worker.js'), '//tampered');
  run = cli('--assets');
  assert.equal(run.status, 1);
  assert.match(run.stderr, /asset is stale: modules\/alpha\/worker.js/);
  fs.writeFileSync(path.join(root, 'extension/manifest.json'), '{}');
  run = cli();
  assert.equal(run.status, 1);
  assert.match(run.stderr, /EVEOS_EXTENSION_ASSEMBLY_FAILED: Official manifest is stale/);
});

test('popup corner check passes a full-bleed finish and rejects cutouts or a separate rim', async () => {
  const { qualifyPopupCorners, qualifyPopupLayout } = require(path.join(ROOT, 'tools/extensions/bridge-popup-layout.cjs'));
  assert.equal(typeof qualifyPopupLayout, 'function');
  const page = pixels => ({ screenshot: async () => Buffer.from('png'), evaluate: async () => pixels });
  const flat = Array.from({ length: 8 }, () => [20, 30, 40, 255]);
  await qualifyPopupCorners(page(flat));
  await assert.rejects(qualifyPopupCorners(page(flat.map((p, i) => i === 2 ? [20, 30, 40, 0] : p))), /corner cutouts/);
  await assert.rejects(qualifyPopupCorners(page(flat.map((p, i) => i === 4 ? [200, 30, 40, 255] : p))), /separate rim/);
});
