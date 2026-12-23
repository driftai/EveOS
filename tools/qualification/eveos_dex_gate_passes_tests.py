"""Verify gate carry-over from DEX footprints; collected by test_eveos_timed_qualification."""
import os, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch

import eveos_dex_gate_passes as passes


def _git(root, *args):
    subprocess.run(['git', *args], cwd=root, check=True, capture_output=True)


class DexGatePassesTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ))
        os.environ.pop('DEX_FULL', None)  # Explicit full-mode checks set it below.
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        _git(self.root, 'init', '-q')
        (self.root / 'fixture.txt').write_text('ok\n')
        (self.root / 'gate.py').write_text('assert open("fixture.txt").read() == "ok\\n"\n')
        (self.root / '.gitignore').write_text('/data/runtime/\n__pycache__/\n')
        _git(self.root, 'add', '.')
        _git(self.root, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
             '-c', 'commit.gpgsign=false', 'commit', '-qm', 'fixture')
        self.calls = 0
        self.spec = dict(label='sample', argv=[sys.executable, 'gate.py'], category='pure', resources=[], dependsOn=[])

    def runner(self, spec, evidence, **_):
        self.calls += 1
        code = subprocess.run(spec['argv'], cwd=self.root,
                              env={**os.environ, **spec.get('observeEnvironment', {})}).returncode
        return dict(gate=spec['label'], status='PASS' if code == 0 else 'FAIL', exitCode=code, seconds=1,
                    execution='executed', log='sample.log')

    def gate(self):
        with patch.object(passes, 'ROOT', self.root):
            return passes.run(self.runner, self.spec, self.root)

    def test_unchanged_pass_carries_changed_read_reruns_and_failures_never_carry(self):
        self.assertEqual(self.gate()['execution'], 'executed')
        carried = self.gate()
        self.assertEqual((carried['execution'], carried['status'], self.calls), ('reused', 'PASS', 1))
        (self.root / 'fixture.txt').write_text('changed\n')
        self.assertEqual(self.gate()['status'], 'FAIL')
        self.assertEqual(self.gate()['execution'], 'executed', 'a failure never carries')
        self.assertEqual(self.calls, 3)

    def test_unavailable_source_witness_never_carries(self):
        with patch.object(passes.check_reuse, 'source_witness', return_value=None):
            self.assertEqual(self.gate()['status'], 'PASS')
            self.assertEqual(self.gate()['execution'], 'executed')
        self.assertEqual(self.calls, 2)

    def ignored_gate(self, body):
        with (self.root / '.gitignore').open('a') as patterns:
            patterns.write('/fixture.local\n')
        (self.root / 'fixture.local').write_text('ok')
        (self.root / 'gate.py').write_text(body)
        _git(self.root, 'add', '.')
        _git(self.root, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
             '-c', 'commit.gpgsign=false', 'commit', '-qm', 'ignored fixture')

    def test_verify_ignored_input_self_change_preserves_real_exit(self):
        self.ignored_gate('from pathlib import Path\np=Path("fixture.local")\n'
                          'assert p.read_text()=="ok"\np.write_text("bad")\n')
        first = self.gate()
        self.assertEqual((first['status'], first['execution']), ('PASS', 'executed'))
        self.assertIn('candidate footprint only', first['cacheDecision'])
        self.assertEqual(self.gate()['status'], 'FAIL')
        self.assertEqual(self.calls, 2)

    def test_verify_stable_ignored_input_carries_after_witnessed_run(self):
        self.ignored_gate('assert open("fixture.local").read()=="ok"\n')
        self.assertIn('candidate footprint only', self.gate()['cacheDecision'])
        self.assertEqual(self.gate()['execution'], 'executed')
        self.assertEqual(self.gate()['execution'], 'reused')
        self.assertEqual(self.calls, 2)

    def test_full_recheck_and_fresh_disable_carrying(self):
        self.assertTrue(passes.enabled('verify', False))
        self.assertFalse(passes.enabled('verify', True))
        self.assertFalse(passes.enabled('release', False))
        with patch.dict(os.environ, DEX_FULL='1'):
            self.assertFalse(passes.enabled('verify', False))


if __name__ == '__main__':
    unittest.main()
