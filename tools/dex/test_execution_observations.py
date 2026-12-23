import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

import execution_observations as eo


def git(root, *args):
    return subprocess.run(['git', *args], cwd=root, check=True, capture_output=True).stdout


class ExecutionObservations(unittest.TestCase):
    def repo(self):
        root = Path(tempfile.mkdtemp())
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
