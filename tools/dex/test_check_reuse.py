import os, subprocess, sys, tempfile, unittest
from pathlib import Path

DEX = str(Path(__file__).with_name('dex.py'))


def git(root, *args):
    subprocess.run(['git', *args], cwd=root, check=True, capture_output=True)


class CheckReuse(unittest.TestCase):
    def repo(self, exit_code=0):
        root = Path(tempfile.mkdtemp()).resolve()
        git(root, 'init', '-q')
        git(root, 'config', 'user.name', 'Fixture')
        git(root, 'config', 'user.email', 'fixture@example.invalid')
        (root / 'lib.py').write_text('def double(x):\n    return 2 * x\n')
        (root / 'fixture.txt').write_text('21\n')
        (root / 'other.py').write_text('UNRELATED = 1\n')
        (root / 'check.py').write_text('import lib\nvalue = int(open("fixture.txt").read())\n'
                                       f'assert lib.double(value) == 42\nraise SystemExit({exit_code})\n')
        git(root, 'add', '.')
        git(root, 'commit', '-qm', 'base')
        return root

    def run_check(self, root, **env):
        run = subprocess.run([sys.executable, '-B', DEX, 'observe', '--reuse', '--repo', str(root), '--',
                              sys.executable, 'check.py'], capture_output=True, text=True,
                             env=dict(os.environ, **env))
        return run.returncode, run.stdout

    def test_unchanged_pass_carries_and_changed_input_reruns(self):
        root = self.repo()
        code, out = self.run_check(root)
        self.assertEqual(code, 0)
        self.assertIn('DEX_RERUN', out)
        self.assertIn('DEX_OBSERVE exit=0', out)
        code, out = self.run_check(root)
        self.assertEqual(code, 0)
        self.assertIn('DEX_REUSED', out)
        (root / 'other.py').write_text('UNRELATED = 2\n')
        self.assertIn('DEX_REUSED', self.run_check(root)[1], 'an untouched file never forces a rerun')
        (root / 'fixture.txt').write_text('22\n')  # read, never executed
        code, out = self.run_check(root)
        self.assertNotEqual(code, 0, 'a changed fixture must rerun the check and expose the failure')
        self.assertIn('changed: fixture.txt', out)

    def test_changed_code_reports_unchanged_share(self):
        root = self.repo()
        self.run_check(root)
        (root / 'lib.py').write_text('def double(x):\n    return x + x\n')
        code, out = self.run_check(root)
        self.assertEqual(code, 0)
        self.assertRegex(out, r'DEX_RERUN .*: \d+% unchanged; changed: lib.py')

    def test_observer_preload_and_outputs_are_not_inputs(self):
        import check_reuse
        self.assertFalse(check_reuse.relevant('tools/dex/page_coverage.cjs'))
        self.assertFalse(check_reuse.relevant('data/runtime/smoke-results/x.json'))
        self.assertTrue(check_reuse.relevant('tests/fixtures/songs.json'))

    def test_failures_never_carry_and_full_reruns(self):
        root = self.repo(exit_code=1)
        self.run_check(root)
        code, out = self.run_check(root)
        self.assertEqual(code, 1)
        self.assertNotIn('DEX_REUSED', out)
        passing = self.repo()
        self.run_check(passing)
        code, out = self.run_check(passing, DEX_FULL='1')
        self.assertNotIn('DEX_REUSED', out)
        self.assertIn('DEX_OBSERVE exit=0', out)


if __name__ == '__main__':
    unittest.main()
