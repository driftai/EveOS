"""Statement-removal probes keep killed, survived and text-pinned outcomes apart."""
import argparse
import json
import subprocess
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import usefulness


class Usefulness(unittest.TestCase):
    def test_wilson_interval_stays_inside_zero_and_one(self):
        self.assertEqual(usefulness.wilson(0, 0), None)
        low, high = usefulness.wilson(0, 10)
        self.assertEqual(low, 0)
        self.assertLess(high, 0.35)
        low, high = usefulness.wilson(10, 10)
        self.assertGreater(low, 0.65)
        self.assertEqual(high, 1)
        low, high = usefulness.wilson(3, 21)
        self.assertLess(low, 3 / 21)
        self.assertGreater(high, 3 / 21)

    def test_mutate_removes_one_statement_and_neutral_keeps_behavior(self):
        python = 'x = 1\ny = 2\n'
        unit = dict(line=1, endLine=1, column=0, endColumn=5, kind='Assign', ordinal=1)
        self.assertEqual(usefulness.mutate(python, unit), 'pass\ny = 2\n')
        self.assertEqual(usefulness.neutral(python, unit), 'x = 1  # dex\ny = 2\n')
        docstring = dict(line=1, endLine=1, column=0, endColumn=9, kind='Expr', ordinal=1)
        self.assertIsNone(usefulness.mutate('"""note"""\n', docstring))
        javascript = 'const a = 1;\nconst b = 2;\n'
        js_unit = dict(start=0, end=12, kind='VariableDeclaration', ordinal=1)
        self.assertEqual(usefulness.mutate(javascript, js_unit), ';\nconst b = 2;\n')
        self.assertEqual(usefulness.neutral(javascript, js_unit), '/*dex*/const a = 1;\nconst b = 2;\n')

    def test_cli_separates_killed_survived_and_pinned_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            worktree = Path(tmp) / 'worktree'
            worktree.mkdir()
            rows = []
            scripts = {'kill': [0, 1, 0], 'survive': [0, 0], 'pin': [0, 1, 1]}
            for name in scripts:
                path = f'{name}.py'
                (worktree / path).write_text('x = 1\n', encoding='utf-8')
                rows.append(dict(path=path, oid=usefulness.blob(worktree / path), area='fixture',
                                 unit=dict(line=1, endLine=1, column=0, endColumn=5, kind='Assign', ordinal=1),
                                 checks=[f'fixture-{name}']))
            calls = {f'fixture-{name}': list(script) for name, script in scripts.items()}

            def fake_run_check(_worktree, key, _env, _timeout):
                return calls[key].pop(0)

            out = Path(tmp) / 'out.jsonl'
            args = argparse.Namespace(repo=tmp, worktree=str(worktree), out=str(out), per_area=10, budget=90,
                                       timeout=10, max_seconds=60, seed=1, flow_parser='', report_only=False,
                                       timings='', max_checks=6, group=1)
            with patch.object(usefulness, 'candidates', return_value=rows), \
                    patch.object(usefulness, 'run_check', side_effect=fake_run_check), \
                    patch('js_measurement.verified_flow_parser', return_value=None):
                usefulness.cli(args)
            written = {r['path']: r for r in map(json.loads, out.read_text(encoding='utf-8').splitlines())}
            self.assertEqual({path: r['verdict'] for path, r in written.items()},
                             {'kill.py': 'KILLED', 'survive.py': 'SURVIVED', 'pin.py': 'PINNED_ONLY'})
            self.assertEqual(written['kill.py']['caught'], 'fixture-kill')
            self.assertEqual(written['pin.py']['pinned'], ['fixture-pin'])
            self.assertEqual((worktree / 'kill.py').read_text(encoding='utf-8'), 'x = 1\n')

    def test_probe_rebuilt_by_its_check_is_not_counted_as_survived(self):
        with tempfile.TemporaryDirectory() as tmp:
            worktree = Path(tmp) / 'worktree'
            worktree.mkdir()
            target = worktree / 'manifest.py'
            target.write_text('x = 1\n', encoding='utf-8')
            rows = [dict(path='manifest.py', oid=usefulness.blob(target), area='fixture',
                         unit=dict(line=1, endLine=1, column=0, endColumn=5, kind='Assign', ordinal=1),
                         checks=['fixture-build'])]

            def rebuilding_check(_worktree, _key, _env, _timeout):
                target.write_text('x = 1\n', encoding='utf-8')  # A generator rewrites the file from its parts.
                return 0

            out = Path(tmp) / 'out.jsonl'
            args = argparse.Namespace(repo=tmp, worktree=str(worktree), out=str(out), per_area=10, budget=90,
                                       timeout=10, max_seconds=60, seed=1, flow_parser='', report_only=False,
                                       timings='', max_checks=6, group=1)
            with patch.object(usefulness, 'candidates', return_value=rows), \
                    patch.object(usefulness, 'run_check', side_effect=rebuilding_check), \
                    patch('js_measurement.verified_flow_parser', return_value=None):
                usefulness.cli(args)
            self.assertEqual(json.loads(out.read_text(encoding='utf-8'))['verdict'], 'REGENERATED')

    def test_group_testing_answers_survivors_in_one_run_and_bisects_to_the_kill(self):
        with tempfile.TemporaryDirectory() as tmp:
            worktree = Path(tmp) / 'worktree'
            worktree.mkdir()
            rows = []
            names = ['a', 'b', 'c', 'kill', 'd', 'e', 'f', 'g']
            for name in names:
                path = worktree / f'{name}.py'
                path.write_text('x = 1\n', encoding='utf-8')
                rows.append(dict(path=f'{name}.py', oid=usefulness.blob(path), area='fixture',
                                 unit=dict(line=1, endLine=1, column=0, endColumn=5, kind='Assign', ordinal=1),
                                 checks=['fixture-shared']))
            runs = []

            def shared_check(_worktree, _key, _env, _timeout):
                runs.append(1)  # Fails only while kill.py has lost its statement.
                return 0 if (worktree / 'kill.py').read_text(encoding='utf-8').startswith('x = 1') else 1

            out = Path(tmp) / 'out.jsonl'
            args = argparse.Namespace(repo=tmp, worktree=str(worktree), out=str(out), per_area=10, budget=90,
                                       timeout=10, max_seconds=60, seed=1, flow_parser='', report_only=False,
                                       timings='', max_checks=6, group=8)
            with patch.object(usefulness, 'candidates', return_value=rows), \
                    patch.object(usefulness, 'run_check', side_effect=shared_check), \
                    patch('js_measurement.verified_flow_parser', return_value=None):
                usefulness.cli(args)
            written = {r['path']: r['verdict'] for r in map(json.loads, out.read_text(encoding='utf-8').splitlines())}
            self.assertEqual(written, {f'{n}.py': 'KILLED' if n == 'kill' else 'SURVIVED' for n in names})
            self.assertLess(len(runs), len(names) + 2)  # One at a time: baseline + 8 probes + 1 control.
            for name in names:
                self.assertEqual((worktree / f'{name}.py').read_text(encoding='utf-8'), 'x = 1\n')

    def test_restore_undoes_tracked_files_a_check_regenerated(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = lambda *a: subprocess.run(['git', '-C', tmp, *a], check=True, capture_output=True)
            run('init', '-q')
            (Path(tmp) / 'generated.js').write_text('one\n', encoding='utf-8')
            (Path(tmp) / 'scratch.log').write_text('kept\n', encoding='utf-8')
            run('add', 'generated.js')
            run('-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'base')
            (Path(tmp) / 'generated.js').write_text('rewritten by a check\n', encoding='utf-8')
            self.assertEqual(usefulness.restore(tmp), ['generated.js'])
            self.assertEqual((Path(tmp) / 'generated.js').read_text(encoding='utf-8'), 'one\n')
            self.assertEqual((Path(tmp) / 'scratch.log').read_text(encoding='utf-8'), 'kept\n')
            self.assertEqual(usefulness.restore(tmp), [])


if __name__ == '__main__':
    unittest.main()
