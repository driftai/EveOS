"""Focused controls for qualifying the exact source, not just a passing child."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from eveos_qualification_manifest import seal_source_report, source_fingerprint


class SourceWitness(unittest.TestCase):
    def test_legacy_console_cannot_hide_the_failure_report(self):
        from io import BytesIO, TextIOWrapper
        from eveos_timed_qualification import say
        data = BytesIO()
        with TextIOWrapper(data, encoding='cp1252') as stream:
            with patch('sys.stdout', stream):
                say('fixture diagnostic', chr(0x2714))
            self.assertIn(rb'\u2714', data.getvalue())

    def test_exact_tree_and_same_status_changed_bytes(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            def git(*args):
                return subprocess.check_output(['git', *args], cwd=root).decode().strip()
            git('init', '-q')
            p = root/'owner.py'
            p.write_text('value = 0\n', encoding='utf-8')
            git('add', 'owner.py')
            git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@invalid', 'commit', '-qm', 'fixture')
            config = {'manifestIdentity': 'manifest', 'coverageGraphIdentity': 'graph'}
            _, clean = source_fingerprint(config, root)
            self.assertEqual(clean['tree'], git('rev-parse', 'HEAD^{tree}'))
            self.assertEqual(clean['workingChanges'], {})
            p.write_text('value = 1\n', encoding='utf-8')
            first, before = source_fingerprint(config, root)
            p.write_text('value = 2\n', encoding='utf-8')
            second, after = source_fingerprint(config, root)
            self.assertEqual(before['status'], after['status'])
            self.assertNotEqual(first, second)

    def test_hold_and_do_not_retain_when_source_changed_or_unreadable(self):
        for final in [('different', {}), OSError('unavailable')]:
            with self.subTest(final=final):
                cache = Mock()
                child = {'gate': 'fixture', 'status': 'PASS', 'execution': 'executed'}
                report = {'status': 'PASS', 'releaseEligible': True,
                          'dependencyClosureComplete': True, 'gates': [child]}
                with patch('eveos_qualification_manifest.source_fingerprint', side_effect=[final]):
                    seal_source_report(report, 'start', Path('.'), cache, [{'label': 'fixture'}])
                self.assertEqual(report['status'], 'HELD')
                self.assertFalse(report['inputSourceStable'])
                self.assertFalse(report['releaseEligible'])
                self.assertFalse(report['dependencyClosureComplete'])
                cache.retain.assert_not_called()

    def test_affected_gate_does_not_publish_its_own_cache_receipt(self):
        from eveos_affected_passes import AffectedPasses
        cache = AffectedPasses(Path('.'), Path('unused'))
        cache.fingerprint = Mock(return_value='stable-key')
        cache.lookup = Mock(return_value=None)
        cache.record = Mock()
        spec = {'label': 'fixture'}
        result = cache.run(Mock(return_value={'status': 'PASS', 'execution': 'executed'}), spec, Path('.'))
        self.assertEqual(result['inputFingerprint'], 'stable-key')
        cache.record.assert_not_called()
        cache.retain(spec, result)
        cache.record.assert_called_once_with(spec, 'stable-key', result)

    def test_gate_input_change_cannot_be_erased_before_final_seal(self):
        from eveos_affected_passes import AffectedPasses
        cache = AffectedPasses(Path('.'), Path('unused'))
        cache.lookup = Mock(return_value=None)
        cache.record = Mock()
        cache.fingerprint = Mock(side_effect=['A', 'B', 'A'])
        spec = {'label': 'fixture'}
        child = cache.run(Mock(return_value={'gate': 'fixture', 'status': 'PASS',
                                            'execution': 'executed'}), spec, Path('.'))
        self.assertTrue(child['inputChangedDuringGate'])
        self.assertNotIn('inputFingerprint', child)
        report = {'status': 'PASS', 'releaseEligible': True, 'gates': [child]}
        with patch('eveos_qualification_manifest.source_fingerprint', return_value=('A', {})):
            seal_source_report(report, 'A', Path('.'), cache, [spec])
        self.assertEqual(report['status'], 'HELD')
        self.assertFalse(report['inputSourceStable'])
        self.assertFalse(report['releaseEligible'])
        cache.record.assert_not_called()

    def test_stable_report_retains_and_preserves_narrow_scope(self):
        cache, gate = Mock(), {'label': 'fixture'}
        child = {'gate': 'fixture', 'status': 'PASS', 'execution': 'executed'}
        report = {'status': 'PASS', 'releaseEligible': False, 'gates': [child]}
        with patch('eveos_qualification_manifest.source_fingerprint', return_value=('start', {})):
            seal_source_report(report, 'start', Path('.'), cache, [gate])
        self.assertTrue(report['inputSourceStable'])
        self.assertEqual(report['status'], 'PASS')
        self.assertFalse(report['releaseEligible'])
        cache.retain.assert_called_once_with(gate, child)


def run_source_witness_tests():
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(SourceWitness)
    if not unittest.TextTestRunner().run(suite).wasSuccessful():
        raise AssertionError('Source witness qualification contract failed')


if __name__ == '__main__':
    run_source_witness_tests()
