"""Missing Python modules are negative inputs, including ignored local files."""
import sys
import unittest

import check_reuse
import test_check_reuse as fixtures


class MissingImports(unittest.TestCase):
    setUp = fixtures.CheckReuse.setUp
    repo = fixtures.CheckReuse.repo
    script = fixtures.CheckReuse.script
    run_check = fixtures.CheckReuse.run_check

    def missing_fixture(self, body, *, ignored=()):
        root = self.repo()
        if ignored:
            with (root / '.gitignore').open('a') as stream:
                stream.write(''.join('/' + name + '\n' for name in ignored))
        self.script(root, body)
        return root

    def expect_fresh_failure(self, root, path):
        code, out = self.run_check(root)
        self.assertEqual(code, 0, out)
        self.assertIn('DEX_REUSED', self.run_check(root)[1])
        path.write_text('VALUE=1\n')
        code, out = self.run_check(root)
        self.assertEqual(code, 1, out)
        self.assertNotIn('DEX_REUSED', out)
        self.assertIn('changed: dir:', out)

    def test_new_local_module_invalidates_unittest_and_plain_whole_pass(self):
        bodies = (
            'import unittest\nclass Optional(unittest.TestCase):\n'
            '    def test_absent(self):\n        with self.assertRaises(ModuleNotFoundError):\n'
            '            import dex_optional_fixture_missing\n'
            'unittest.main()\n',
            'try:\n    import dex_optional_fixture_missing\n'
            'except ModuleNotFoundError:\n    pass\n'
            'else:\n    raise AssertionError("module became available")\n',
        )
        for body in bodies:
            with self.subTest(unittest='unittest' in body):
                root = self.missing_fixture(body)
                self.expect_fresh_failure(root, root / 'dex_optional_fixture_missing.py')

    def test_nested_failure_package_search_and_ignored_addition(self):
        root = self.missing_fixture(
            'try:\n    import pkg.entry\nexcept ModuleNotFoundError as error:\n'
            '    assert error.name == "pkg.absent"\n'
            'else:\n    raise AssertionError("nested module became available")\n',
            ignored=('pkg/absent.py',))
        (root / 'pkg').mkdir()
        (root / 'pkg/__init__.py').write_text('')
        (root / 'pkg/entry.py').write_text('import pkg.absent\n')
        (root / 'unrelated').mkdir()
        fixtures.git(root, 'add', '.')
        fixtures.git(root, 'commit', '-qm', 'package')
        self.assertEqual(self.run_check(root)[0], 0)
        self.assertIn('DEX_REUSED', self.run_check(root)[1])
        # A directory outside this existing package's search location changes.
        (root / 'unrelated/extra.py').write_text('OTHER=1\n')
        self.assertIn('DEX_REUSED', self.run_check(root)[1])
        # Git excludes this importable source, so the package listing is essential.
        (root / 'pkg/absent.py').write_text('VALUE=1\n')
        code, out = self.run_check(root)
        self.assertEqual(code, 1, out)
        self.assertIn('changed: dir:pkg', out)

    def test_namespace_package_and_importlib_missing_submodule(self):
        root = self.missing_fixture(
            'import importlib\ntry:\n    importlib.import_module("ns_fixture.absent")\n'
            'except ModuleNotFoundError:\n    pass\n'
            'else:\n    raise AssertionError("namespace module became available")\n',
            ignored=('ns_fixture/absent.py',))
        (root / 'ns_fixture').mkdir()
        (root / 'ns_fixture/README.md').write_text('namespace directory\n')
        fixtures.git(root, 'add', '.')
        fixtures.git(root, 'commit', '-qm', 'namespace')
        self.expect_fresh_failure(root, root / 'ns_fixture/absent.py')

    def test_from_package_missing_attribute_can_become_importable_submodule(self):
        root = self.missing_fixture(
            'try:\n    from pkg import absent\n'
            'except ImportError:\n    pass\n'
            'else:\n    raise AssertionError("from-import became available")\n')
        (root / 'pkg').mkdir()
        (root / 'pkg/__init__.py').write_text('')
        fixtures.git(root, 'add', '.')
        fixtures.git(root, 'commit', '-qm', 'package')
        self.expect_fresh_failure(root, root / 'pkg/absent.py')

    def test_legacy_plain_python_whole_receipt_refreshes_only_affected_scope(self):
        root = self.repo()
        py, node = [sys.executable, 'check.py'], ['node', 'check.js']
        weights = {'fixture.txt': 1}
        check_reuse.record(root, py, 0, weights, source_stable=True)
        check_reuse.record(root, node, 0, weights, source_stable=True)
        self.assertFalse(check_reuse.decide(root, py)[0])
        self.assertTrue(check_reuse.decide(root, node)[0])
        witness = check_reuse.ignored_witness(root, py)
        self.assertTrue(check_reuse.record_observed(root, py, 0, weights, witness))
        self.assertTrue(check_reuse.decide(root, py)[0])
        mixed = ['node', 'mixed.js']
        check_reuse.record(root, mixed, 0, {'lib.py': 1}, source_stable=True)
        self.assertFalse(check_reuse.decide(root, mixed)[0])


if __name__ == '__main__':
    unittest.main()
