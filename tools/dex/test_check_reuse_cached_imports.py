"""Actual Python import events, including cached imports, are dependency evidence."""
import unittest
import check_reuse
import test_check_reuse as fixtures


class CachedImports(unittest.TestCase):
    setUp = fixtures.CheckReuse.setUp
    repo = fixtures.CheckReuse.repo
    script = fixtures.CheckReuse.script
    run_check = fixtures.CheckReuse.run_check

    def cached_fixture(self, variant):
        root = self.repo()
        (root / 'shared.py').write_text('FLAG = 1\ndef value():\n    return 5\n')
        use = {
            'attribute': '        import shared\n        self.assertEqual(shared.FLAG, 1)\n',
            'from-import': '        from shared import FLAG\n        self.assertEqual(FLAG, 1)\n',
            'importlib': '        import importlib\n        module = importlib.import_module("shared")\n'
                         '        self.assertEqual(module.FLAG, 1)\n',
        }[variant]
        self.script(root, 'import unittest\n'
                    'class Calls(unittest.TestCase):\n'
                    '    def test_value(self):\n        import shared\n        self.assertEqual(shared.value(), 5)\n'
                    'class Constants(unittest.TestCase):\n'
                    '    def test_flag(self):\n' + use + 'unittest.main()\n')
        return root

    def assert_mutation_runs_both(self, root, source):
        code, out = self.run_check(root)
        self.assertEqual(code, 0, out)
        self.assertIn('DEX_CASES carried 0 | ran 2', out)
        source.write_text('FLAG = 200\ndef value():\n    return 5\n')
        code, out = self.run_check(root)
        self.assertEqual(code, 1, out)
        self.assertIn('DEX_CASES carried 0 | ran 2', out)

    def test_cached_direct_from_and_importlib_reads_are_attributed(self):
        for variant in ('attribute', 'from-import', 'importlib'):
            with self.subTest(variant=variant):
                root = self.cached_fixture(variant)
                self.assert_mutation_runs_both(root, root / 'shared.py')
                (root / 'shared.py').write_text('FLAG = 1\ndef value():\n    return 5\n')
                code, out = self.run_check(root)
                self.assertEqual(code, 0, out)
                self.assertIn('DEX_CASES carried 0 | ran 2', out)
                self.assertIn('DEX_REUSED', self.run_check(root)[1])

    def test_cached_dotted_and_relative_package_imports(self):
        for relative in (False, True):
            with self.subTest(relative=relative):
                root = self.repo()
                pkg = root / 'pkg'
                pkg.mkdir()
                (pkg / '__init__.py').write_text('')
                child = pkg / 'child.py'
                child.write_text('FLAG = 1\ndef value():\n    return 5\n')
                if relative:
                    (pkg / 'checks.py').write_text(
                        'import unittest\n'
                        'class Calls(unittest.TestCase):\n'
                        '    def test_value(self):\n        from . import child\n'
                        '        self.assertEqual(child.value(), 5)\n'
                        'class Constants(unittest.TestCase):\n'
                        '    def test_flag(self):\n        from .child import FLAG\n'
                        '        self.assertEqual(FLAG, 1)\n')
                    body = 'import unittest\nfrom pkg.checks import Calls, Constants\nunittest.main()\n'
                else:
                    body = ('import unittest\n'
                            'class Calls(unittest.TestCase):\n'
                            '    def test_value(self):\n        import pkg.child\n'
                            '        self.assertEqual(pkg.child.value(), 5)\n'
                            'class Constants(unittest.TestCase):\n'
                            '    def test_flag(self):\n        from pkg import child\n'
                            '        self.assertEqual(child.FLAG, 1)\nunittest.main()\n')
                self.script(root, body)
                self.assert_mutation_runs_both(root, child)

    def test_bookkeeping_error_does_not_change_import_or_check_exit(self):
        root = self.repo()
        (root / 'shared.py').write_text('FLAG = 1\n')
        self.script(root, 'import os, unittest, sitecustomize, shared\n'
                    'if os.environ.get("BREAK_CAPTURE"):\n'
                    '    before = sitecustomize._mod.module_origin\n'
                    '    def denied(module):\n'
                    '        if module is shared: raise RuntimeError("synthetic attribution failure")\n'
                    '        return before(module)\n'
                    '    sitecustomize._mod.module_origin = denied\n'
                    'class Check(unittest.TestCase):\n'
                    '    def test_import(self):\n        import shared\n'
                    '        self.assertEqual(shared.FLAG, 1)\n'
                    '    def test_optional(self):\n'
                    '        with self.assertRaises(ModuleNotFoundError):\n'
                    '            import dex_missing_optional_fixture\n'
                    'unittest.main()\n')
        code, out = self.run_check(root)
        self.assertEqual(code, 0, out)
        code, out = self.run_check(root, DEX_FULL='1', BREAK_CAPTURE='1')
        self.assertEqual(code, 0, out)
        self.assertIn('not recorded: Python import attribution incomplete', out)
        import sys
        argv = [sys.executable, 'check.py']
        self.assertFalse(check_reuse.entry(root, argv)['sourceStable'])
        self.assertEqual(check_reuse.case_carry(root, argv), [])
        self.assertEqual(self.run_check(root)[0], 0)
        self.assertIn('DEX_REUSED', self.run_check(root)[1])

    def test_abrupt_success_cannot_publish_incomplete_import_report(self):
        root = self.repo()
        (root / 'shared.py').write_text('FLAG = 1\n')
        self.script(root, 'import os, shared\nassert shared.FLAG == 1\n'
                    'if os.environ.get("ABRUPT_EXIT"): os._exit(0)\n')
        self.assertEqual(self.run_check(root)[0], 0)
        code, out = self.run_check(root, DEX_FULL='1', ABRUPT_EXIT='1')
        self.assertEqual(code, 0, out)
        self.assertIn('not recorded: Python import attribution incomplete', out)
        self.assertNotIn('DEX_REUSED', self.run_check(root)[1])
        self.assertIn('DEX_REUSED', self.run_check(root)[1])


if __name__ == '__main__':
    unittest.main()
