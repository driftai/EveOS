import json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

import execution_observations as eo


def git(root, *args):
    return subprocess.run(['git', *args], cwd=root, check=True, capture_output=True).stdout


class ExecutionObservations(unittest.TestCase):
    def repo(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        git(root, 'init', '-q')
        git(root, 'config', 'user.name', 'Fixture')
        git(root, 'config', 'user.email', 'fixture@example.invalid')
        (root / '.gitignore').write_text('/data/runtime/\n__pycache__/\n')
        (root / 'lib.py').write_text('def used():\n    return 1\n\n\ndef unused():\n    return 2\n\n\nused()\n')
        (root / 'check.py').write_text('import lib\nassert lib.used() == 1\nraise SystemExit(3)\n')
        git(root, 'add', '.')
        git(root, 'commit', '-qm', 'base')
        return str(root.resolve())

    def observe(self, root):
        from freshness import Snapshot
        code, py, js = eo.run(root, [sys.executable, 'check.py'])
        return code, eo.merge(root, Snapshot(root, 'HEAD'), None, py, js, 'check.py')

    @unittest.skipUnless(shutil.which('node') and shutil.which('npm'), 'Node/npm required')
    def test_npm_observation_collects_node_file_url_with_spaces(self):
        with tempfile.TemporaryDirectory(prefix='DEX observation ') as folder:
            root = Path(folder).resolve()
            (root / 'package.json').write_text(json.dumps({'scripts': {'probe': 'node "probe space.cjs"'}}))
            (root / 'probe space.cjs').write_text('console.log("probe")\n')
            code, _, js = eo.run(str(root), ['npm', 'run', '--silent', 'probe'])
            self.assertEqual(code, 0)
            self.assertIn('probe space.cjs', js)
            self.assertTrue(any(count for _, _, count in js['probe space.cjs']))

    def page_ranges(self, close):
        root = Path(self.repo())
        piano = root / 'tools/Piano-Auto-Player/web'
        piano.mkdir(parents=True)
        (piano / 'app.js').write_bytes(b'play();\r\n')
        (piano / 'api.js').write_text('fetchSongs();')
        (piano / 'frame.js').write_text('mount();')
        (root / 'frame-host.js').write_text('original();')
        (root / 'js').mkdir()
        (root / 'js/dashboard.js').write_text('boot();')
        (root / 'assets').mkdir()
        (root / 'assets/api.js').write_text('other();')
        for directory in ('tools/World-Book/app', 'tools/World-Book/tools/World-Portal'):
            folder = root / directory / 'assets/js'
            folder.mkdir(parents=True)
            (folder / 'viewer.js').write_text(directory.split('/')[-1] + '();')
            (folder / 'both.js').write_text('shared();')
        for folder in (piano, root / 'assets'):
            (folder / 'shared.js').write_text('same();')
        module = root / 'node_modules/playwright'
        wf = root / 'tools/WatchFusion'
        (wf / 'src/server').mkdir(parents=True)
        (wf / 'public/client').mkdir(parents=True)
        (wf / 'src/server/static-files.js').write_text("const clientFiles = ['client/a.js', 'playback-sync.js'];")
        (wf / 'public/client/a.js').write_bytes("a('\U0001f30d');".encode())
        (wf / 'public/playback-sync.js').write_bytes(b'b();')
        module.mkdir(parents=True)
        (module / 'index.js').write_text(r"""
const entry = (url, source, count) => ({ url, source,
  functions: [{ ranges: [{ startOffset: 0, endOffset: 6, count }] }] });
let closed = false;
const page = Object.assign(new (require('node:events').EventEmitter)(), {
  context: () => ctx,
  close: async () => { closed = true; },
  coverage: {
    startJSCoverage: async () => {},
    stopJSCoverage: async () => {
      if (closed) throw Error('page already closed');
      const body = "a('\u{1f30d}');\n\nb();\n";
      const id = require('crypto').createHash('sha256').update('\0' + body).digest('hex').slice(0, 40);
      const source = 'window.WatchFusionRoomBuild="wf-rc' + id + '";\n' + body;
      const bundle = entry('http://localhost:19485/app.js', source, 1);
      bundle.functions[0].ranges[0].endOffset = source.length;
      bundle.functions[0].ranges.push({ startOffset: source.indexOf('b();'), endOffset: source.length - 1, count: 0 });
      return [
        bundle, entry(bundle.url, source.replace('b();', 'c();'), 7), entry(bundle.url, source.replace(id, 'old'), 8),
        entry('http://127.0.0.1:41234/assets/app.js?v=3', 'play();\r\n', 1),
        entry('http://localhost:8771/assets/api.js', 'fetchSongs();', 2),
        entry('http://localhost:9000/assets/api.js', 'other();', 3),
        entry('http://localhost:9000/assets/app.js', 'different();', 4),
        entry('http://localhost:9000/assets/app.js', undefined, 5),
        entry('https://example.test/assets/app.js', 'play();\r\n', 6),
        entry('http://localhost:9000/assets/shared.js', 'same();', 8),
        entry('http://localhost:9000/assets/js/viewer.js?q=3', 'app();', 13),
        entry('http://127.0.0.1:9000/assets/js/viewer.js', 'World-Portal();', 14),
        entry('http://localhost:9000/assets/js/viewer.js', 'stale();', 15),
        entry('http://localhost:9000/assets/js/both.js', 'shared();', 16),
        entry(require('path').resolve('frame-host.js'), 'changed();', 17),
        entry('http://localhost:9000/js/dashboard.js', 'boot();', 7)
      ];
    }
  }
});
const ctx = { pages: () => closed ? [] : [page], on() {}, close: async () => page.close(),
  async newCDPSession(frame) {
    if (frame.local) throw Error('frame shares the main target');
    let active = false;
    const url = frame.url() + 'assets/frame.js';
    return {
      async detach() { active = false; },
      async send(method, params) {
        if (method === 'Profiler.startPreciseCoverage') active = params.detailed;
        if (method === 'Profiler.takePreciseCoverage' && active && !closed)
          return { result: [{ ...entry(url, null, 9), scriptId: 'one' },
                            { ...entry(url, null, 10), scriptId: 'other' },
                            { ...entry(frame.url() + 'frame-host.js', null, 11), scriptId: 'changed' },
                            { ...entry(url, null, 12), scriptId: 'gone' }] };
        if (method === 'Debugger.getScriptSource') {
          if (params.scriptId === 'gone') throw Error('script unloaded');
          return { scriptSource: params.scriptId === 'one' ? 'mount();' : 'different();' };
        }
      }
    };
  }
};
exports.chromium = { launch: async () => ({ contexts: () => [ctx], newPage: async () => page,
  newContext: async () => ctx, close: async () => ctx.close() }), launchPersistentContext: async () => ctx };
""")
        (root / 'probe.cjs').write_text("""
(async () => {
  const browser = await require('playwright').chromium.launch();
  const [context] = browser.contexts();
  const [page] = context.pages();
  const frame = { url: () => 'http://127.0.0.1:41234/', parentFrame: () => ({}) };
  page.emit('framenavigated', { ...frame, local: true });
  page.emit('framenavigated', frame);
  page.emit('framenavigated', frame);
  await %s.close();
  await browser.close();
})();
""" % close)
        code, _, js = eo.run(str(root), ['node', 'probe.cjs'])
        self.assertEqual(code, 0)
        return js

    @unittest.skipUnless(shutil.which('node'), 'Node required')
    def test_loopback_piano_coverage_requires_matching_source(self):
        js = self.page_ranges('context')
        self.assertEqual(js.get('tools/Piano-Auto-Player/web/app.js'), [(0, 6, 1)])
        self.assertEqual(js.get('tools/Piano-Auto-Player/web/api.js'), [(0, 6, 2)])
        self.assertEqual(js.get('assets/api.js'), [(0, 6, 3)])
        self.assertNotIn('assets/app.js', js)
        self.assertNotIn('assets/shared.js', js)
        self.assertNotIn('tools/Piano-Auto-Player/web/shared.js', js)
        self.assertEqual(js.get('tools/World-Book/app/assets/js/viewer.js'), [(0, 6, 13)])
        self.assertEqual(js.get('tools/World-Book/tools/World-Portal/assets/js/viewer.js'), [(0, 6, 14)])
        self.assertFalse(any(p.endswith(('both.js', 'frame-host.js')) for p in js))
        self.assertTrue(eo.executed(js.get('tools/WatchFusion/public/client/a.js', []), 0))
        self.assertEqual(js.get('tools/WatchFusion/public/playback-sync.js'), [])
        self.assertNotIn('app.js', js)

    @unittest.skipUnless(shutil.which('node'), 'Node required')
    def test_explicit_page_close_flushes_once_before_browser_close(self):
        self.assertEqual(self.page_ranges('page').get('js/dashboard.js'), [(0, 6, 7)])

    @unittest.skipUnless(shutil.which('node'), 'Node required')
    def test_separate_frame_keeps_only_matching_script_once(self):
        js = self.page_ranges('page')
        self.assertEqual(js.get('tools/Piano-Auto-Player/web/frame.js'), [(0, 6, 9)])
        self.assertNotIn('assets/frame.js', js)
        self.assertNotIn('frame-host.js', js)

    @unittest.skipUnless(shutil.which('node'), 'Node required')
    def test_chromium_isolated_frame_startup_and_removal(self):
        modules = Path(__file__).resolve().parents[2] / 'node_modules'
        check = subprocess.run(['node', '-e', "console.log(require('playwright').chromium.executablePath())"],
                               cwd=modules.parent, capture_output=True, text=True)
        if check.returncode or not Path(check.stdout.strip()).is_file():
            self.skipTest('Installed Playwright Chromium required')
        root = Path(self.repo())
        boot = ('function boot(){ return 5 }\nwindow.started = boot();\n'
                '//# sourceURL=http://127.0.0.1:32109/boot.js')
        (root / 'boot.js').write_bytes(boot.encode())
        source = ('function initialOnly(){ return 17 }\nfunction onClick(){ return 19 }\n'
                  'function unused(){ return -1 }\nwindow.first = initialOnly();\n')
        (root / 'first.js').write_bytes(source.encode())
        (root / 'local injected.js').write_bytes(b'function injected(){ return 23 }\nwindow.localTest = injected();')
        (root / 'probe.cjs').write_text(r"""
const { chromium } = require('node:module').createRequire(process.argv[2])('playwright');
const assert = require('node:assert/strict');
(async () => {
  const browser = await chromium.launch({ args: ['--site-per-process'] });
  try {
    const context = await browser.newContext();
    const page = await context.newPage();
    const boot = require('node:fs').readFileSync('boot.js', 'utf8');
    await page.route('**/*', route => {
      const u = new URL(route.request().url());
      if (u.hostname === 'localhost') return route.fulfill({ contentType: 'text/html',
        body: '<iframe src="http://127.0.0.1:32109/sub"></iframe>' });
      if (u.pathname === '/first.js') return route.fulfill({ contentType: 'text/javascript', path: 'first.js' });
      return route.fulfill({ contentType: 'text/html',
        body: '<script>' + boot + '</script><script src="/first.js"></script>' +
          '<button onclick="window.second=onClick()">Go</button>' });
    });
    await page.goto('http://localhost:32109/', { timeout: 8000 });
    await page.addScriptTag({ path: require('path').resolve('local injected.js') });
    assert.equal(await page.evaluate(() => window.localTest), 23);
    const frame = page.frames()[1];
    await (await context.newCDPSession(frame)).detach(); // Require a separate Chromium target.
    assert.equal(await frame.evaluate(() => window.started), 5);
    assert.equal(await frame.evaluate(() => window.first), 17);
    await frame.locator('button').click({ timeout: 4000 });
    assert.equal(await frame.evaluate(() => window.second), 19);
    const removed = page.waitForEvent('framedetached', { predicate: child => child === frame, timeout: 4000 });
    await page.evaluate(() => document.querySelector('iframe').remove());
    await removed;
    await page.close();
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
""")
        code, _, js = eo.run(str(root), ['node', 'probe.cjs', str(modules.parent / 'package.json')])
        self.assertEqual(code, 0)
        self.assertIn((0, boot.index('\n'), 1), js.get('boot.js', []))
        self.assertIn((0, len('function injected(){ return 23 }'), 1), js.get('local injected.js', []))
        counts = {a: count for a, _, count in js.get('first.js', [])}
        self.assertGreater(counts.get(source.index('function initialOnly'), 0), 0)
        self.assertGreater(counts.get(source.index('function onClick'), 0), 0)
        self.assertEqual(counts.get(source.index('function unused'), 0), 0)

    def test_crlf_checkout_keeps_python_observation_on_committed_blob(self):
        root = self.repo()
        git(root, 'config', 'core.autocrlf', 'false')
        path = Path(root) / 'lib.py'
        source = path.read_bytes().replace(b'\r\n', b'\n')
        path.write_bytes(source)
        git(root, 'add', 'lib.py')
        git(root, 'commit', '--allow-empty', '-qm', 'LF source')
        path.write_bytes(source.replace(b'\n', b'\r\n'))
        code, _ = self.observe(root)
        self.assertEqual(code, 3)
        oid = git(root, 'rev-parse', 'HEAD:lib.py').decode().strip()
        self.assertIn(oid, eo.load(root)['blobs'])

    def test_innermost_range_decides_execution(self):
        spans = [(0, 100, 1), (40, 60, 0)]
        self.assertTrue(eo.executed(spans, 10))
        self.assertFalse(eo.executed(spans, 45))
        self.assertFalse(eo.executed(spans, 200))

    def test_failing_check_keeps_its_exit_code_and_what_ran(self):
        root = self.repo()
        code, result = self.observe(root)
        self.assertEqual(code, 3)
        store = eo.load(root)['blobs']
        oid = git(root, 'rev-parse', 'HEAD:lib.py').decode().strip()
        self.assertIn(oid, store)
        # The body of unused() never ran; the definitions and the call did.
        self.assertEqual(store[oid]['path'], 'lib.py')
        self.assertTrue(store[oid]['hits'])
        from freshness import Snapshot
        hits = eo.hits_for(root, Snapshot(root, 'HEAD'))['lib.py']
        self.assertEqual(hits, set(store[oid]['hits']))

    def test_dex_cli_returns_the_checks_own_exit_code(self):
        root = self.repo()
        run = subprocess.run([sys.executable, '-B', str(Path(eo.__file__).with_name('dex.py')), 'observe', '--repo', root,
                              '--', sys.executable, 'check.py'], capture_output=True, text=True)
        self.assertEqual(run.returncode, 3, run.stderr)
        self.assertIn('DEX_OBSERVE exit=3', run.stdout)

    def test_same_command_can_observe_new_sites_in_an_unchanged_source(self):
        from freshness import Snapshot
        root = self.repo()
        code, _ = self.observe(root)
        self.assertEqual(code, 3)
        before = eo.hits_for(root, Snapshot(root, 'HEAD'))['lib.py']
        oid = git(root, 'rev-parse', 'HEAD:lib.py')
        (Path(root) / 'check.py').write_text('import lib\nassert lib.unused() == 2\nraise SystemExit(3)\n')
        git(root, 'commit', '-qam', 'exercise another route')
        self.assertEqual(git(root, 'rev-parse', 'HEAD:lib.py'), oid)
        code, result = self.observe(root)
        self.assertEqual(code, 3)
        after = eo.hits_for(root, Snapshot(root, 'HEAD'))['lib.py']
        self.assertTrue(before < after)
        self.assertGreater(result['newlyObserved'], 0)
        self.assertEqual(self.observe(root)[1]['newlyObserved'], 0)

    def test_duplicate_blob_observations_do_not_transfer_to_paths(self):
        from freshness import Snapshot
        root = self.repo()
        duplicate = Path(root) / 'duplicate.py'
        source = Path(root) / 'lib.py'
        duplicate.write_bytes(source.read_bytes())
        git(root, 'add', 'duplicate.py')
        git(root, 'commit', '-qm', 'same bytes at distinct path')
        snap = Snapshot(root, 'HEAD')
        oid = snap.by_path['lib.py'].oid
        self.assertEqual(snap.by_path['duplicate.py'].oid, oid)
        self.observe(root)
        self.assertNotIn('lib.py', eo.hits_for(root, snap))
        self.assertNotIn('duplicate.py', eo.hits_for(root, snap))
        row = eo.load(root)['blobs'][oid]
        self.assertTrue(row['hits'])
        self.assertTrue(row['ambiguous'])

        # Exercise the merge boundary with a separately supplied exact fixture observation.
        import argparse, contextlib, io
        from collections import defaultdict
        from unittest.mock import patch
        import freshness
        runtime = defaultdict(lambda: dict(hits=set(), receipts=[], effects={}, controls=[]))
        runtime['lib.py']['hits'].add(1)
        runtime['lib.py']['receipts'].append(dict(fixture='exact-test-fixture', sites=[1]))
        parser = argparse.ArgumentParser()
        freshness.arguments(parser.add_subparsers(dest='command'))
        args = parser.parse_args(['freshness', '--repo', root, '--file', 'lib.py', '--file', 'duplicate.py', '--json'])
        with patch.object(freshness, 'observations', return_value=(runtime, [])), contextlib.redirect_stdout(io.StringIO()) as output:
            freshness.cli(args)
        rows = {r['path']: r for r in json.loads(output.getvalue())['rows']}
        self.assertEqual((rows['lib.py']['observed'], rows['duplicate.py']['observed']), (1, 0))
        self.assertEqual(rows['lib.py']['evidence']['receipts'][0]['fixture'], 'exact-test-fixture')
        self.assertEqual(rows['duplicate.py']['evidence']['unattributedBlobObservation']['reason'], 'SHARED_TRACKED_BLOB')
        legacy = eo.load(root)
        legacy['blobs'][oid].pop('ambiguous')
        eo.save(root, legacy)
        self.assertNotIn('lib.py', eo.hits_for(root, snap))
        (Path(root) / 'check.py').write_text('import lib, duplicate\nassert duplicate.unused()==2\n')
        git(root, 'commit', '-qam', 'exercise both copies')
        self.observe(root)
        snap = Snapshot(root, 'HEAD')
        self.assertNotIn('duplicate.py', eo.hits_for(root, snap))
        self.assertTrue(set(row['hits']) <= set(eo.load(root)['blobs'][oid]['hits']))
        duplicate.write_text('def different(): return 9\n')
        git(root, 'commit', '-qam', 'duplicate changes')
        snap = Snapshot(root, 'HEAD')
        self.assertNotIn('lib.py', eo.hits_for(root, snap))
        self.assertTrue(eo.load(root)['blobs'][oid]['ambiguous'])
        git(root, 'rm', 'duplicate.py')
        git(root, 'commit', '-qm', 'remove disposable duplicate')
        self.assertNotIn('lib.py', eo.hits_for(root, Snapshot(root, 'HEAD')))

    def test_changed_file_drops_its_observations(self):
        root = self.repo()
        self.observe(root)
        (Path(root) / 'lib.py').write_text('def used():\n    return 5\n')
        git(root, 'commit', '-qam', 'edit')
        from freshness import Snapshot
        self.assertNotIn('lib.py', eo.hits_for(root, Snapshot(root, 'HEAD')))

    def test_uncommitted_edit_is_not_recorded_against_the_committed_blob(self):
        root = self.repo()
        (Path(root) / 'lib.py').write_text('def used():\n    return 1\n# local\n')
        self.observe(root)
        self.assertEqual({row['path'] for row in eo.load(root)['blobs'].values()}, {'check.py'})

    def test_run_cleans_up_its_temporary_observation_directory(self):
        root = self.repo()
        created = []
        orig = eo.observation_env
        def wrapped(r):
            work, extra = orig(r)
            created.append(work)
            return work, extra
        from unittest.mock import patch
        with patch.object(eo, 'observation_env', side_effect=wrapped):
            code, _, _ = eo.run(root, [sys.executable, 'check.py'])
        self.assertEqual(code, 3)
        self.assertEqual(len(created), 1)
        self.assertFalse(created[0].exists())

    def test_import_store_merges_exact_blobs_and_skips_stale_or_ambiguous(self):
        from freshness import Snapshot
        root = self.repo()
        oid = git(root, 'rev-parse', 'HEAD:lib.py').decode().strip()
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'external-store.json'
            src.write_text(json.dumps(dict(schema=eo.SCHEMA, blobs={
                oid: dict(path='lib.py', hits=[1, 2], commands=['remote-check']),
                '0' * 40: dict(path='stale.py', hits=[1], commands=['old']),
                '1' * 40: dict(path='lib.py', hits=[9], ambiguous=True, commands=['amb']),
            })), encoding='utf-8')
            run = subprocess.run([sys.executable, '-B', str(Path(eo.__file__).with_name('dex.py')),
                                  'observe', '--repo', root, '--import-store', str(src)],
                                 capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertIn('DEX_OBSERVE_IMPORT files=1 newlyObserved=2 skipped=2 retainedBlobs=1', run.stdout)
            self.assertEqual(eo.hits_for(root, Snapshot(root, 'HEAD'))['lib.py'], {1, 2})

    def test_external_temp_git_fixtures_do_not_poison_root_git_footprint(self):
        root = self.repo()
        script = Path(root) / 'ext_git.py'
        script.write_text(
            'import subprocess, tempfile\n'
            'with tempfile.TemporaryDirectory() as td:\n'
            '    subprocess.run(["git", "init", "-q"], cwd=td, check=True, capture_output=True)\n'
            '    subprocess.run(["git", "status", "--porcelain"], cwd=td, check=True, capture_output=True)\n'
        )
        code, _, _ = eo.run(root, [sys.executable, 'ext_git.py'])
        self.assertEqual(code, 0)
        self.assertNotIn('git:', eo.run.reads)

        # Targeting the repo root via -C from an external cwd must still record git: fail-closed.
        script2 = Path(root) / 'root_git.py'
        script2.write_text(
            'import subprocess, sys, tempfile\n'
            'with tempfile.TemporaryDirectory() as td:\n'
            '    subprocess.run(["git", "-C", sys.argv[1], "status", "--porcelain"], cwd=td, check=True, capture_output=True)\n'
        )
        code, _, _ = eo.run(root, [sys.executable, 'root_git.py', root])
        self.assertEqual(code, 0)
        self.assertIn('git:', eo.run.reads)

        if shutil.which('node'):
            js_ext = Path(root) / 'ext_git.cjs'
            js_ext.write_text(
                'const fs=require("fs"),os=require("os"),path=require("path"),{execFileSync}=require("child_process");\n'
                'const td=fs.mkdtempSync(path.join(os.tmpdir(),"dex-ext-git-"));\n'
                'try{execFileSync("git",["init","-q"],{cwd:td});}finally{fs.rmSync(td,{recursive:true,force:true});}\n'
            )
            code, _, _ = eo.run(root, ['node', 'ext_git.cjs'])
            self.assertEqual(code, 0)
            self.assertNotIn('git:', eo.run.reads)

            js_root = Path(root) / 'root_git.cjs'
            js_root.write_text(
                'const fs=require("fs"),os=require("os"),path=require("path"),{execFileSync}=require("child_process");\n'
                'const td=fs.mkdtempSync(path.join(os.tmpdir(),"dex-root-git-"));\n'
                'try{execFileSync("git",["-C",process.argv[2],"status","--porcelain"],{cwd:td});}'
                'finally{fs.rmSync(td,{recursive:true,force:true});}\n'
            )
            code, _, _ = eo.run(root, ['node', 'root_git.cjs', root])
            self.assertEqual(code, 0)
            self.assertIn('git:', eo.run.reads)


if __name__ == '__main__':
    unittest.main()
