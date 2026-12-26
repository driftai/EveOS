import os, subprocess, sys, tempfile, unittest
from pathlib import Path

DEX = str(Path(__file__).with_name('dex.py'))


def git(root, *args):
    subprocess.run(['git', *args], cwd=root, check=True, capture_output=True)


class CheckReuse(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch
        self.enterContext(patch.object(os, 'environ', os.environ.copy()))
        os.environ.pop('DEX_FULL', None)  # The fixture tests default and opt-in reuse independently.

    def repo(self, exit_code=0):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        git(root, 'init', '-q')
        git(root, 'config', 'user.name', 'Fixture')
        git(root, 'config', 'user.email', 'fixture@example.invalid')
        (root / 'lib.py').write_text('def double(x):\n    return 2 * x\n')
        (root / '.gitignore').write_text('/data/runtime/\n__pycache__/\n')
        (root / 'data/runtime').mkdir(parents=True)  # Stable existing runtime directory.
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

    def test_shared_case_dependencies_are_hashed_once_per_check(self):
        from unittest.mock import patch
        import check_reuse
        root = self.repo()
        argv = ['node', 'check.js']
        rows = {f'case{i}': dict(files=['fixture.txt'], reads=[], outcome='pass') for i in range(8)}
        original = check_reuse.blob
        with patch.object(check_reuse, 'blob', wraps=original) as hashes:
            check_reuse.record_cases(root, argv, rows, source_stable=True)
            self.assertEqual(sum(call.args[1] == 'fixture.txt' for call in hashes.call_args_list), 1)
        with patch.object(check_reuse, 'blob', wraps=original) as hashes:
            self.assertEqual(len(check_reuse.case_carry(root, argv)), 8)
            self.assertEqual(sum(call.args[1] == 'fixture.txt' for call in hashes.call_args_list), 1)

    def test_transient_windows_replace_denial_keeps_the_footprint(self):
        from unittest.mock import patch
        import check_reuse
        root = self.repo()
        replace = check_reuse.os.replace
        error = PermissionError('sharing violation')
        error.winerror = 5
        with patch.object(check_reuse.os, 'replace', side_effect=[error, None]) as retry:
            # Call the real replacement on the second attempt without losing the first update.
            def replace_after_denial(src, dst):
                if retry.call_count == 1:
                    raise error
                replace(src, dst)
            retry.side_effect = replace_after_denial
            check_reuse.record(root, ['node', 'gate'], 0, {'fixture.txt': 1})
            self.assertEqual(retry.call_count, 2)
        self.assertIn('node gate', check_reuse.load(root)['checks'])

    def test_parallel_verify_writes_keep_every_footprint(self):
        from concurrent.futures import ThreadPoolExecutor
        import check_reuse
        root = self.repo()
        def record(i):
            return check_reuse.record(root, ['node', f'gate{i}'], 0, {'fixture.txt': 1})
        with ThreadPoolExecutor(max_workers=3) as workers:
            self.assertEqual(list(workers.map(record, range(12))), [1] * 12)
        self.assertEqual(len(check_reuse.load(root)['checks']), 12)

    def test_empty_footprint_never_carries(self):
        import check_reuse
        root = self.repo()
        argv = ['node', 'check.js']
        check_reuse.record(root, argv, 0, {})
        check_reuse.record_cases(root, argv, {'node:check.js': {'files': [], 'reads': [], 'outcome': 'pass'}})
        self.assertFalse(check_reuse.decide(root, argv)[0])
        self.assertEqual(check_reuse.case_carry(root, argv), [])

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

    def test_pass_cannot_carry_if_check_changes_a_tracked_input_during_run(self):
        root = self.repo()
        self.script(root, 'from pathlib import Path\nimport lib\nassert lib.double(21) == 42\n'
                          'Path("lib.py").write_text("def double(x):\\n    return x\\n")\n')
        code, out = self.run_check(root)
        self.assertEqual(code, 0)
        self.assertNotIn('DEX_REUSED', out)
        code, out = self.run_check(root)
        self.assertNotEqual(code, 0, 'the next check must see the changed input and fail')
        self.assertNotIn('DEX_REUSED', out)

    def test_visible_source_creation_deletion_and_index_changes_do_not_carry(self):
        import check_reuse
        for name, body in (
                ('create', 'Path("generated.py").write_text("VALUE=1")'),
                ('delete', 'Path("other.py").unlink()'),
                ('index', 'subprocess.run(["git","add","other.py"], check=True)')):
            with self.subTest(name=name):
                root = self.repo()
                self.script(root, 'from pathlib import Path\nimport subprocess\n' + body + '\n')
                if name == 'index':
                    (root / 'other.py').write_text('UNRELATED = 2\n')
                code, out = self.run_check(root)
                self.assertEqual(code, 0, out)
                self.assertIn('not recorded: source changed or witness unavailable', out)
                self.assertFalse(check_reuse.entry(root, [sys.executable, 'check.py'])['sourceStable'])

    def test_unavailable_witness_preserves_exit_and_withholds_observations(self):
        import argparse, contextlib, io
        from unittest.mock import patch
        import check_reuse, execution_observations
        root = self.repo()
        args = argparse.Namespace(repo=str(root), argv=[sys.executable, 'check.py'], reuse=True, flow_parser=None)
        with patch.object(check_reuse, 'source_witness', return_value=None), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as error:
                execution_observations.cli(args)
        self.assertEqual(error.exception.code, 0)
        self.assertFalse(check_reuse.entry(root, args.argv)['sourceStable'])
        self.assertEqual(execution_observations.load(root)['blobs'], {})
        self.assertEqual(check_reuse.case_carry(root, args.argv), [])

    def ignored_repo(self):
        root = self.repo()
        with (root / '.gitignore').open('a') as patterns:
            patterns.write('/fixture.local\n/second.local\n/nested/.venv/\n')
        (root / 'fixture.local').write_text('1')
        (root / 'second.local').write_text('2')
        library = root / 'nested/.venv/lib input.txt'
        library.parent.mkdir(parents=True)
        library.write_text('3')
        return root

    def test_ignored_input_self_change_does_not_carry_false_pass(self):
        import check_reuse, execution_observations
        root = self.ignored_repo()
        self.script(root, 'from pathlib import Path\np=Path("fixture.local")\n'
                          'assert p.read_text() == "1"\np.write_text("2")\n')
        code, out = self.run_check(root)
        self.assertEqual(code, 0, out)
        self.assertIn('candidate footprint only', out)
        row = check_reuse.entry(root, [sys.executable, 'check.py'])
        self.assertFalse(row['sourceStable'])
        self.assertIn('fixture.local', row['files'])
        self.assertEqual(execution_observations.load(root)['blobs'], {})
        code, out = self.run_check(root)
        self.assertNotEqual(code, 0)
        self.assertNotIn('DEX_REUSED', out)

    def test_ignored_dependencies_warm_up_including_nested_venv_and_new_case_input(self):
        import check_reuse, execution_observations
        from unittest.mock import patch
        import argparse, contextlib, io
        root = self.ignored_repo()
        body = ('import unittest\nfrom pathlib import Path\nclass A(unittest.TestCase):\n'
                '    def test_config(self):\n        self.assertEqual(Path("fixture.local").read_text(), "1")\n'
                '        self.assertEqual(Path("nested/.venv/lib input.txt").read_text(), "3")\n')
        self.script(root, body + 'unittest.main()\n')
        argv = [sys.executable, 'check.py']
        self.assertIn('candidate footprint only', self.run_check(root)[1])
        self.assertEqual(check_reuse.case_carry(root, argv), [])
        self.assertEqual(execution_observations.load(root)['blobs'], {})
        self.assertIn('DEX_CASES carried 0 | ran 1', self.run_check(root)[1])
        self.assertIn('DEX_REUSED', self.run_check(root)[1])
        args = argparse.Namespace(repo=str(root), argv=argv, reuse=True, flow_parser=None)
        with (patch.object(check_reuse, 'ignored_witness', side_effect=AssertionError('carried run witnessed')),
              patch.object(check_reuse, 'source_witness', side_effect=AssertionError('carried run witnessed')),
              contextlib.redirect_stdout(io.StringIO())):
            with self.assertRaises(SystemExit) as result:
                execution_observations.cli(args)
        self.assertEqual(result.exception.code, 0)
        self.script(root, body + '        self.assertEqual(Path("second.local").read_text(), "2")\n'
                          'unittest.main()\n')
        self.assertIn('candidate footprint only', self.run_check(root)[1])
        self.assertEqual(check_reuse.case_carry(root, argv), [])
        self.assertIn('DEX_CASES carried 0 | ran 1', self.run_check(root)[1])
        self.assertIn('DEX_REUSED', self.run_check(root)[1])

    def test_known_ignored_input_changed_or_deleted_during_actual_run(self):
        import check_reuse
        for mutation in ('p.write_text("2")', 'p.unlink()'):
            with self.subTest(mutation=mutation):
                root = self.ignored_repo()
                self.script(root, 'import os\nfrom pathlib import Path\np=Path("fixture.local")\n'
                                  'assert p.read_text() == "1"\nif os.environ.get("MUTATE"):\n    ' + mutation + '\n')
                self.assertIn('candidate footprint only', self.run_check(root)[1])
                self.assertIn('DEX_OBSERVE exit=0', self.run_check(root)[1])
                self.assertIn('DEX_REUSED', self.run_check(root)[1])
                code, out = self.run_check(root, DEX_FULL='1', MUTATE='1')
                self.assertEqual(code, 0, out)
                self.assertIn('candidate footprint only', out)
                self.assertFalse(check_reuse.entry(root, [sys.executable, 'check.py'])['sourceStable'])
                code, out = self.run_check(root)
                self.assertNotEqual(code, 0)
                self.assertNotIn('DEX_REUSED', out)

    def test_confirmed_missing_ignored_case_input_then_appearance_or_permission_error(self):
        from unittest.mock import patch
        import check_reuse
        root = self.ignored_repo()
        target = root / 'fixture.local'
        target.unlink()
        self.script(root, 'import os, unittest\nfrom pathlib import Path\n'
                          'class A(unittest.TestCase):\n    def test_optional(self):\n'
                          '        p=Path("fixture.local")\n        with self.assertRaises(FileNotFoundError):\n'
                          '            p.read_text()\n        if os.environ.get("MUTATE"): p.write_text("new")\n'
                          'unittest.main()\n')
        argv = [sys.executable, 'check.py']
        self.assertIn('candidate footprint only', self.run_check(root)[1])
        self.assertEqual(check_reuse.entry(root, argv)['files']['fixture.local']['blob'], check_reuse.MISSING)
        self.assertIn('DEX_CASES carried 0 | ran 1', self.run_check(root)[1])
        self.assertIn('DEX_REUSED', self.run_check(root)[1])
        self.assertIn('fixture.local', check_reuse.case_paths(root, argv, check_reuse.case_carry(root, argv)))
        read = Path.read_bytes
        def denied(path):
            if path == target:
                raise PermissionError('unreadable')
            return read(path)
        with patch.object(Path, 'read_bytes', denied):
            self.assertIsNone(check_reuse.blob(root, 'fixture.local', allow_missing=True))
            self.assertFalse(check_reuse.decide(root, argv)[0])
            self.assertEqual(check_reuse.case_carry(root, argv), [])
        target.write_text('appeared')
        self.assertNotEqual(self.run_check(root)[0], 0)
        target.unlink()
        self.assertEqual(self.run_check(root)[0], 0)
        self.assertIn('DEX_REUSED', self.run_check(root)[1])
        code, out = self.run_check(root, DEX_FULL='1', MUTATE='1')
        self.assertEqual(code, 0, out)
        self.assertIn('candidate footprint only', out)
        self.assertNotEqual(self.run_check(root)[0], 0)

    def test_old_visible_only_witness_refreshes_once(self):
        import check_reuse
        root = self.repo()
        self.assertEqual(self.run_check(root)[0], 0)
        argv = [sys.executable, 'check.py']
        row = check_reuse.entry(root, argv)
        row.pop('witnessVersion')
        check_reuse.update_checks(root, {' '.join(argv): row})
        self.assertFalse(check_reuse.decide(root, argv)[0])
        self.assertIn('DEX_OBSERVE exit=0', self.run_check(root)[1])
        self.assertIn('DEX_REUSED', self.run_check(root)[1])

    def test_ignored_runtime_output_preserves_stable_reuse(self):
        root = self.repo()
        self.script(root, 'from pathlib import Path\np=Path("data/runtime/scratch")\np.parent.mkdir(parents=True, exist_ok=True)\np.write_text("scratch")\n')
        self.assertEqual(self.run_check(root)[0], 0)
        self.assertIn('DEX_REUSED', self.run_check(root)[1])

    def test_unstable_unittest_does_not_create_case_carry(self):
        import check_reuse, execution_observations
        root = self.repo()
        self.script(root, 'import unittest, lib\nfrom pathlib import Path\n'
                          'class C(unittest.TestCase):\n'
                          '    def test_input(self):\n        self.assertEqual(lib.double(21), 42)\n'
                          '        Path("lib.py").write_text("def double(x):\\n    return x\\n")\n'
                          'unittest.main()\n')
        self.assertEqual(self.run_check(root)[0], 0)
        self.assertEqual(check_reuse.case_carry(root, [sys.executable, 'check.py']), [])
        self.assertEqual(execution_observations.load(root)['blobs'], {})
        self.assertEqual(self.run_check(root)[0], 1)

    def test_verify_gate_wrapper_does_not_retain_unstable_pass(self):
        from unittest.mock import patch
        from tools.qualification import eveos_dex_gate_passes as passes
        root = self.repo()
        spec = {'label': 'fixture', 'argv': ['node', 'synthetic.js']}
        def runner(*args, **kwargs):
            path = root / 'fixture.txt'
            if path.read_text().strip() == '21':
                path.write_text('22\n')
                return dict(status='PASS', exitCode=0)
            return dict(status='FAIL', exitCode=1)
        with patch.object(passes, 'ROOT', root):
            result = passes.run(runner, spec, None)
            self.assertEqual(result['status'], 'PASS')
            self.assertIn('no reusable pass', result['cacheDecision'])
            self.assertEqual(passes.run(runner, spec, None)['status'], 'FAIL')

    def test_changed_code_reports_unchanged_share(self):
        root = self.repo()
        self.run_check(root)
        (root / 'lib.py').write_text('def double(x):\n    return x + x\n')
        code, out = self.run_check(root)
        self.assertEqual(code, 0)
        self.assertRegex(out, r'DEX_RERUN .*: \d+% unchanged; changed: lib.py')

    def script(self, root, body):
        (root / 'check.py').write_text(body)
        git(root, 'add', '.')
        git(root, 'commit', '-qm', 'check')

    def test_listed_folders_git_file_lists_and_settings_are_inputs(self):
        root = self.repo()
        self.script(root, 'import os, subprocess\nos.makedirs("cases", exist_ok=True)\nos.listdir("cases")\n'
                    'subprocess.run(["git", "ls-files"], capture_output=True)\n')
        self.run_check(root)
        self.assertIn('DEX_REUSED', self.run_check(root)[1])
        (root / 'cases' / 'new_case.txt').write_text('x')
        self.assertIn('changed: dir:cases', self.run_check(root)[1], 'a new file in a listed folder reruns')
        self.assertIn('DEX_REUSED', self.run_check(root)[1])
        (root / 'brand_new.py').write_text('')
        self.assertRegex(self.run_check(root)[1], r'changed: [^\n]*git:', 'a new repository file reruns a Git-listing check')
        self.assertIn('scripts or runtime', self.run_check(root, EVEOS_SAMPLE='1')[1])

    def test_outside_network_never_carries(self):
        root = self.repo()
        self.script(root, 'import socket\ns = socket.socket()\ns.settimeout(0.01)\n'
                          'try:\n    s.connect(("192.0.2.1", 9))\nexcept OSError:\n    pass\n')
        self.run_check(root)
        out = self.run_check(root)[1]
        self.assertNotIn('DEX_REUSED', out)
        self.assertIn('live service: 192.0.2.1', out)

    def test_only_cases_whose_footprint_changed_rerun(self):
        root = self.repo()
        (root / 'lib_a.py').write_text('def a():\n    return 1\n')
        (root / 'lib_b.py').write_text('def b():\n    return 2\n')
        self.script(root, 'import unittest\n'
                          'class A(unittest.TestCase):\n'
                          '    def test_a(self):\n        import lib_a\n        self.assertEqual(lib_a.a(), 1)\n'
                          'class B(unittest.TestCase):\n'
                          '    def test_b(self):\n        import lib_b\n        self.assertEqual(lib_b.b(), 2)\n'
                          'class F(unittest.TestCase):\n'
                          '    def test_fixture(self):\n        self.assertEqual(open("fixture.txt").read(), "21\\n")\n'
                          'unittest.main()\n')
        code, out = self.run_check(root)
        self.assertEqual(code, 0)
        self.assertIn('DEX_CASES carried 0 | ran 3', out)
        (root / 'lib_b.py').write_text('def b():\n    return 2 + 1\n')  # New size: no stale bytecode.
        code, out = self.run_check(root)
        self.assertEqual(code, 1, 'the changed case runs and its failure stands')
        self.assertIn('DEX_CASES carried 2 | ran 1', out)
        (root / 'lib_b.py').write_text('def b():\n    return (1 + 1)\n')
        code, out = self.run_check(root)
        self.assertEqual(code, 0)
        self.assertIn('DEX_CASES carried 2 | ran 1', out, 'the failed case reruns; the others still carry')
        (root / 'fixture.txt').write_text('22\n')
        code, out = self.run_check(root)
        self.assertEqual(code, 1, 'a fixture read by one case reruns that case')
        self.assertIn('DEX_CASES carried 2 | ran 1', out)

    def test_class_is_one_unit_and_fixture_code_belongs_to_every_case(self):
        root = self.repo()
        (root / 'helper.py').write_text('def build():\n    return [1]\n')
        (root / 'other.py').write_text('def one():\n    return 1\n')
        self.script(root, 'import unittest\n'
                          'class Shared(unittest.TestCase):\n'
                          '    @classmethod\n    def setUpClass(cls):\n        import helper\n        cls.items = helper.build()\n'
                          '    def test_uses_setup(self):\n        self.assertEqual(self.items, [1])\n'
                          '    def test_other(self):\n        import other\n        self.assertEqual(other.one(), 1)\n'
                          'class Alone(unittest.TestCase):\n'
                          '    def test_alone(self):\n        import other\n        self.assertEqual(other.one(), 1)\n'
                          'unittest.main()\n')
        self.assertIn('DEX_CASES carried 0 | ran 3', self.run_check(root)[1])
        (root / 'other.py').write_text('def one():\n    return 1  # edited\n')
        out = self.run_check(root)[1]
        self.assertIn('DEX_CASES carried 0 | ran 3', out, 'every case calling other.py reruns; Shared runs whole')
        (root / 'helper.py').write_text('def build():\n    return [2]\n')
        code, out = self.run_check(root)
        self.assertEqual(code, 1, 'setUpClass code is an input of every case in its class')
        self.assertIn('DEX_CASES carried 1 | ran 2', out)

    def test_node_test_files_carry_one_file_at_a_time(self):
        root = self.repo()
        for name, value in (('a', 1), ('b', 2)):
            (root / f'lib_{name}.js').write_text(f'exports.v = () => {value};\n')
            (root / f'{name}.test.js').write_text(f"const test = require('node:test'); const assert = require('assert');\n"
                                                 f"test('{name}', () => assert.equal(require('./lib_{name}.js').v(), {value}));\n")
        git(root, 'add', '.')
        git(root, 'commit', '-qm', 'node tests')
        def run_node():
            done = subprocess.run([sys.executable, '-B', DEX, 'observe', '--reuse', '--repo', str(root), '--',
                                   'node', '--test', 'a.test.js', 'b.test.js'], capture_output=True, text=True)
            return done.returncode, done.stdout
        code, out = run_node()
        self.assertEqual(code, 0, out)
        self.assertIn('DEX_CASES carried 0 | ran 2', out)
        (root / 'lib_b.js').write_text('exports.v = () => 3;  // changed\n')
        code, out = run_node()
        self.assertEqual(code, 1, 'the changed file runs and its failure stands')
        self.assertIn('DEX_CASES carried 1 | ran 1', out)
        (root / 'lib_b.js').write_text('exports.v = () => 2;  // fixed again\n')
        code, out = run_node()
        self.assertEqual(code, 0)
        self.assertIn('DEX_CASES carried 1 | ran 1', out)

    def test_observer_preload_and_outputs_are_not_inputs(self):
        import check_reuse
        self.assertFalse(check_reuse.relevant('tools/dex/page_coverage.cjs'))
        self.assertFalse(check_reuse.relevant('data/runtime/smoke-results/x.json'))
        self.assertFalse(check_reuse.relevant('dir:.pytest_cache/v'))
        self.assertFalse(check_reuse.relevant('tools/dex/case_reuse.py'))
        here = str(Path(__file__).resolve().parents[2])
        self.assertIn('observer', check_reuse.context(here, ['true'], dex=True), 'DEX checks depend on the observer')
        self.assertEqual('observer' in check_reuse.context(here, ['true']), os.name == 'nt')
        self.assertIn('observer', check_reuse.context(here, ['true'], case=True))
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
