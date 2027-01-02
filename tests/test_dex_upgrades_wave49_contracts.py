"""Wave 49A contracts for DEX gap_inspector, unittest-discover leaf expansion, JSON batch commands, and footprint hygiene."""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
DEX_DIR = ROOT / 'tools' / 'dex'
QUAL_DIR = ROOT / 'tools' / 'qualification'
for p in (str(DEX_DIR), str(QUAL_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

import check_reuse_store  # noqa: E402
import cli_extensions  # noqa: E402
import eveos_publication_scope as pub_scope  # noqa: E402
import eveos_scope_expand as scope_exp  # noqa: E402
import execution_observations as obs  # noqa: E402
import gap_inspector  # noqa: E402
import observe_batch  # noqa: E402
import usefulness_fast  # noqa: E402


class ScopeExpansionAndCarryTests(unittest.TestCase):
    def test_expand_unittest_discover_splits_flat_dir_and_preserves_edge_cases(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'tests').mkdir()
            (root / 'tests' / 'test_b_contracts.py').write_text('pass\n', encoding='utf-8')
            (root / 'tests' / 'test_a_contracts.py').write_text('pass\n', encoding='utf-8')
            argv = ['python', '-B', '-m', 'unittest', 'discover', '-s', 'tests', '-p', 'test_*_contracts.py', '-q']
            leaves = scope_exp.expand_unittest_discover(argv, root)
            self.assertEqual(leaves, [
                ('test_a_contracts', ['python', '-B', '-m', 'unittest', '-q', 'tests/test_a_contracts.py']),
                ('test_b_contracts', ['python', '-B', '-m', 'unittest', '-q', 'tests/test_b_contracts.py']),
            ])
            # Nested matching file forces conservative fallback to original unittest discover.
            (root / 'tests' / 'sub').mkdir()
            (root / 'tests' / 'sub' / 'test_nested_contracts.py').write_text('pass\n', encoding='utf-8')
            self.assertIsNone(scope_exp.expand_unittest_discover(argv, root))

        # Custom flags (-t) or unsafe directories do not expand.
        self.assertIsNone(scope_exp.parse_unittest_discover(
            ['python', '-B', '-m', 'unittest', 'discover', '-s', 'tests', '-t', '.', '-p', 'test_*.py']))
        self.assertIsNone(scope_exp.parse_unittest_discover(
            ['python', '-B', '-m', 'unittest', 'discover', '-s', '../escape', '-p', 'test_*.py']))

        # Real EveOS test:domain-contracts expands both Python unittest-discover and Node --test globs into per-file leaves.
        expanded = pub_scope.expand_guardrail_commands(['test:domain-contracts'])
        py_leaves = [argv for _, argv in expanded if argv[:5] == ['python', '-B', '-m', 'unittest', '-q']]
        node_leaves = [argv for _, argv in expanded if argv[:2] == ['node', '--test']]
        self.assertGreaterEqual(len(py_leaves), 40)
        self.assertGreaterEqual(len(node_leaves), 40)
        self.assertFalse(any('discover' in argv for _, argv in expanded))
        self.assertFalse(any('*' in tok for _, argv in expanded for tok in argv))

    def test_expand_node_test_splits_globs_and_explicit_lists_preserving_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'tests').mkdir()
            (root / 'tests' / 'a_contracts.test.cjs').write_text('// a\n', encoding='utf-8')
            (root / 'tests' / 'b_contracts.test.cjs').write_text('// b\n', encoding='utf-8')
            (root / 'tests' / 'extra.test.mjs').write_text('// c\n', encoding='utf-8')
            argv = ['node', '--test', '--test-reporter=dot', 'tests/*_contracts.test.cjs', 'tests/extra.test.mjs']
            leaves = scope_exp.expand_node_test(argv, root)
            self.assertEqual(leaves, [
                ('a_contracts.cjs', ['node', '--test', '--test-reporter=dot', 'tests/a_contracts.test.cjs']),
                ('b_contracts.cjs', ['node', '--test', '--test-reporter=dot', 'tests/b_contracts.test.cjs']),
                ('extra.mjs', ['node', '--test', '--test-reporter=dot', 'tests/extra.test.mjs']),
            ])
            self.assertIsNone(scope_exp.expand_node_test(['node', '--test', 'tests/a_contracts.test.cjs'], root))
            self.assertIsNone(scope_exp.expand_node_test(['node', '--test', '../escape.test.cjs', 'tests/extra.test.mjs'], root))

    def test_carried_cases_for_handles_valid_and_failing_reuse_providers(self):
        good = mock.Mock()
        good.case_carry.return_value = ['mod.Cls.test_one', 'mod.Cls.test_two']
        self.assertEqual(scope_exp.carried_cases_for(ROOT, ['python', '-B', 'x.py'], good),
                         ('mod.Cls.test_one', 'mod.Cls.test_two'))
        broken = mock.Mock()
        broken.case_carry.side_effect = RuntimeError('boom')
        self.assertEqual(scope_exp.carried_cases_for(ROOT, ['python', '-B', 'x.py'], broken), ())
        self.assertEqual(scope_exp.carried_cases_for(ROOT, ['python', '-B', 'x.py'], None), ())


class GapInspectorTests(unittest.TestCase):
    def test_rank_gaps_filters_tests_weights_criticality_and_tracks_zero_ran(self):
        rows = [
            {'cell': 'tests/test_dummy_contracts.py', 'criticality': 'CRITICAL', 'sites': '200', 'ran_pct': '0.0', 'band': 'RISK'},
            {'cell': 'tools/smoke/demo_smoke.js', 'criticality': 'HIGH', 'sites': '150', 'ran_pct': '0.0', 'band': 'RISK'},
            {'cell': 'tools/WatchFusion/scripts/smoke-video-stream.cjs', 'criticality': 'STANDARD', 'sites': '90', 'ran_pct': '0.0', 'band': 'RISK'},
            {'cell': 'tools/Nexus-Browser/scripts/dex-qualify.js', 'criticality': 'STANDARD', 'sites': '80', 'ran_pct': '0.0', 'band': 'RISK'},
            {'cell': 'tools/qualification/agent_governor.py', 'criticality': 'CRITICAL', 'sites': '100', 'ran_pct': '50.0', 'band': 'MAINTAINABLE'},
            {'cell': 'js/modules/ui_big.js', 'criticality': 'STANDARD', 'sites': '120', 'ran_pct': '0.0', 'band': 'RISK'},
            {'cell': 'server_modules/already_full.py', 'criticality': 'CRITICAL', 'sites': '80', 'ran_pct': '100.0', 'band': 'FULLY_FRESH'},
        ]
        summary = gap_inspector.rank_gaps(rows, limit=10)
        self.assertEqual(summary['totalMatched'], 2)
        self.assertEqual(summary['top'][0]['cell'], 'tools/qualification/agent_governor.py')
        self.assertEqual(summary['top'][0]['impact'], 150)  # 50 unrun * 3
        self.assertEqual(summary['zeroRanCount'], 1)
        self.assertEqual(summary['zeroRan'][0]['cell'], 'js/modules/ui_big.js')

        with_tests = gap_inspector.rank_gaps(rows, include_tests=True, limit=10)
        self.assertEqual(with_tests['totalMatched'], 6)
        crit_only = gap_inspector.rank_gaps(rows, criticality=['CRITICAL'])
        self.assertEqual([r['cell'] for r in crit_only['top']], ['tools/qualification/agent_governor.py'])
        zero_only = gap_inspector.rank_gaps(rows, zero_only=True)
        self.assertEqual([r['cell'] for r in zero_only['top']], ['js/modules/ui_big.js'])

    def test_inspect_file_gaps_pinpoints_exact_unrun_python_functions_and_js_scopes(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp).resolve()
            def git(*args):
                return subprocess.check_output(['git', '-C', str(repo), *args], stderr=subprocess.PIPE).decode().strip()
            git('init', '-q')
            src = (
                'def covered(x):\n'
                '    y = x + 1\n'
                '    return y\n\n'
                'class Worker:\n'
                '    def unrun_method(self, items):\n'
                '        out = []\n'
                '        for it in items:\n'
                '            out.append(it * 2)\n'
                '        return out\n'
            )
            (repo / 'app.py').write_text(src, encoding='utf-8')
            git('add', 'app.py')
            git('-c', 'user.name=t', '-c', 'user.email=t@t', '-c', 'core.hooksPath=.hooks', 'commit', '-qm', 'init')
            oid = git('rev-parse', 'HEAD:app.py')
            # Record only statements inside covered() (ordinals 1..2) as hit in store.json.
            obs.save(repo, {'schema': obs.SCHEMA, 'blobs': {oid: {'path': 'app.py', 'hits': [1, 2], 'commands': ['pytest']}}})

            reports = gap_inspector.inspect_file_gaps(repo, ['app.py'])
            self.assertEqual(len(reports), 1)
            rep = reports[0]
            self.assertEqual(rep['state'], 'MEASURED')
            self.assertEqual(rep['ran'], 2)
            self.assertGreaterEqual(rep['unrun'], 3)
            self.assertEqual(rep['functions'][0]['name'], 'Worker.unrun_method')
            self.assertTrue(rep['functions'][0]['lines'])

            # CLI dispatch and text/JSON formatting via cli_extensions.
            self.assertEqual(cli_extensions.FAST_MAP.get('gaps'), 'gap_inspector')
            buf = io.StringIO()
            with redirect_stdout(buf):
                gap_inspector.cli(argparse.Namespace(
                    paths=['app.py'], files=None, repo=repo, ref='HEAD', limit=10,
                    criticality=None, area=None, zero_only=False, min_unrun=1,
                    include_tests=False, refresh=False, json=False,
                ))
            self.assertIn('Worker.unrun_method', buf.getvalue())

        # JS scope extraction and compact line range helper.
        js_src = "function alpha(a) {\n  return a + 1;\n}\nconst beta = (x) => {\n  return x * 2;\n};\n"
        js_scopes = gap_inspector._js_scopes(js_src)
        self.assertEqual([name for _, _, name in js_scopes], ['alpha', 'beta'])
        self.assertEqual(gap_inspector._compact_lines([2, 3, 4, 7, 9, 10]), ['2-4', '7', '9-10'])


class ObserveBatchAndFootprintHygieneTests(unittest.TestCase):
    def test_parse_commands_supports_json_argv_lists_and_command_strings(self):
        with tempfile.TemporaryDirectory() as tmp:
            bf_argv = Path(tmp) / 'argv.json'
            bf_argv.write_text(json.dumps([['python', '-B', 'a.py'], ['node', '--test', 'b.cjs']]), encoding='utf-8')
            self.assertEqual(observe_batch.parse_commands(batch_file=str(bf_argv)),
                             [['python', '-B', 'a.py'], ['node', '--test', 'b.cjs']])
            bf_str = Path(tmp) / 'str.json'
            bf_str.write_text(json.dumps(['python -B a.py', 'node --test b.cjs']), encoding='utf-8')
            self.assertEqual(observe_batch.parse_commands(batch_file=str(bf_str)),
                             [['python', '-B', 'a.py'], ['node', '--test', 'b.cjs']])

    def test_prune_footprints_drops_failed_unstable_abs_exe_and_missing_scripts_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / 'tests').mkdir()
            (root / 'tests' / 'live.py').write_text('pass\n', encoding='utf-8')
            checks = {
                'python -B -m unittest -q tests/live.py': {'exit': 0, 'sourceStable': True, 'files': {}},
                'python -B -m unittest -q tests/gone.py': {'exit': 0, 'sourceStable': True, 'files': {}},
                'python -B -m unittest -q tests/failed.py': {'exit': 1, 'sourceStable': True, 'files': {}},
                'node tools/smoke/unstable.js': {'exit': 0, 'sourceStable': False, 'files': {}},
                'C:\\Python312\\python.exe -B tests/live.py': {'exit': 0, 'sourceStable': True, 'files': {}},
                'npm run --silent test:guardrails': {'exit': 0, 'files': {}},
            }
            target = root / check_reuse_store.STORE
            target.parent.mkdir(parents=True)
            check_reuse_store.write(target, {'schema': check_reuse_store.SCHEMA, 'checks': checks})
            res = usefulness_fast.prune_footprints(root)
            self.assertEqual(res['removed'], 4)
            kept = set(check_reuse_store.load(root)['checks'])
            self.assertEqual(kept, {
                'python -B -m unittest -q tests/live.py',
                'npm run --silent test:guardrails',
            })


if __name__ == '__main__':
    unittest.main()
