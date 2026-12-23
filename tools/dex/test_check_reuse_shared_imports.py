"""Shared import dependencies cannot be assigned exclusively to one test case."""
import sys
import subprocess
import unittest

import check_reuse
import test_check_reuse as fixtures


class SharedImports(unittest.TestCase):
    setUp = fixtures.CheckReuse.setUp
    repo = fixtures.CheckReuse.repo
    script = fixtures.CheckReuse.script
    run_check = fixtures.CheckReuse.run_check

    def shared_fixture(self, variant):
        root = self.repo()
        (root / 'shared.py').write_text('FLAG = 1\ndef value():\n    return 5\n')
        extra, expression, class_body = {
            'attribute': ('', 'shared.FLAG', ''),
            'from-import': ('from shared import FLAG\n', 'FLAG', ''),
            'alias': ('ALIAS = shared.FLAG\n', 'ALIAS', ''),
            'class-attribute': ('', 'self.CACHED', '    CACHED = shared.FLAG\n'),
        }[variant]
        self.script(root, 'import unittest, shared\n' + extra +
                    'class Calls(unittest.TestCase):\n'
                    '    def test_value(self):\n        self.assertEqual(shared.value(), 5)\n'
                    'class Constants(unittest.TestCase):\n' + class_body +
                    f'    def test_flag(self):\n        self.assertEqual({expression}, 1)\n'
                    'unittest.main()\n')
        return root

    def test_exact_changed_constant_fails_with_reuse_and_fresh_execution(self):
        root = self.shared_fixture('attribute')
        code, out = self.run_check(root)
        self.assertEqual(code, 0, out)
        self.assertIn('DEX_CASES carried 0 | ran 2', out)
        self.assertIn('DEX_REUSED', self.run_check(root)[1])
        (root / 'shared.py').write_text('FLAG = 200\ndef value():\n    return 5\n')
        code, out = self.run_check(root)
        self.assertEqual(code, 1, out)
        self.assertIn('DEX_CASES carried 0 | ran 2', out)
        fresh = subprocess.run([sys.executable, '-B', fixtures.DEX, 'observe', '--repo', str(root),
                                '--', sys.executable, 'check.py'], capture_output=True, text=True)
        self.assertEqual(fresh.returncode, code)
        (root / 'shared.py').write_text('FLAG = 1\ndef value():\n    return 5\n')
        code, out = self.run_check(root)
        self.assertEqual(code, 0, out)
        self.assertIn('DEX_CASES carried 0 | ran 2', out)
        self.assertIn('DEX_REUSED', self.run_check(root)[1])

    def test_alias_and_class_attribute_variants_are_shared(self):
        for variant in ('from-import', 'alias', 'class-attribute'):
            with self.subTest(variant=variant):
                root = self.shared_fixture(variant)
                self.assertEqual(self.run_check(root)[0], 0)
                (root / 'shared.py').write_text('FLAG = 200\ndef value():\n    return 5\n')
                code, out = self.run_check(root)
                self.assertEqual(code, 1, out)
                self.assertIn('DEX_CASES carried 0 | ran 2', out)

    def test_legacy_python_case_and_parent_fail_closed_not_unrelated_node(self):
        root = self.repo()
        py, node = [sys.executable, 'check.py'], ['node', 'check.js']
        weights = {'fixture.txt': 1}
        for argv, case in ((py, '__main__.Constants.test_flag'), (node, 'node:check.test.js')):
            check_reuse.record(root, argv, 0, weights, source_stable=True)
            check_reuse.record_cases(root, argv, {case: dict(files=['fixture.txt'], reads=[], outcome='pass')},
                                     source_stable=True)
            key = ' '.join(argv) + ' :: ' + case
            row = check_reuse.load(root)['checks'][key].copy()
            row['caseImportPolicy'] = 1
            suite_key = ' '.join(argv)
            suite = check_reuse.load(root)['checks'][suite_key].copy()
            suite['caseImportPolicy'] = 1
            check_reuse.update_checks(root, {key: row, suite_key: suite})

        prior = check_reuse.entry(root, py)
        self.assertTrue(prior['legacyPythonImportEvidence'])
        self.assertFalse(check_reuse.decide(root, py, prior=prior)[0])
        self.assertFalse(check_reuse.decide(root, py)[0])
        self.assertEqual(check_reuse.case_carry(root, py), [])
        self.assertTrue(check_reuse.decide(root, node)[0])
        self.assertEqual(check_reuse.case_carry(root, node), ['node:check.test.js'])

        # After a new witnessed whole run, old case rows still cannot authorize carry.
        witness = check_reuse.ignored_witness(root, py)
        self.assertTrue(check_reuse.record_observed(root, py, 0, weights, witness))
        self.assertTrue(check_reuse.decide(root, py)[0])
        self.assertEqual(check_reuse.case_carry(root, py), [])


if __name__ == '__main__':
    unittest.main()
