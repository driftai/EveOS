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


if __name__ == '__main__':
    unittest.main()
