"""Behavioral contracts for zero-token DEX automation: brief, cycle, pruning, pre-filtering, noise filter."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import brief
import cycle
import usefulness
import usefulness_fast


class DexAutomationContracts(unittest.TestCase):
    def test_drop_equivalent_skips_console_log_and_python_main_guard_but_keeps_warn_and_logic(self):
        with tempfile.TemporaryDirectory() as tmp:
            js_file = Path(tmp) / 'mod.js'
            js_src = "console.log('boot');\nconsole.warn('bad');\nconst x = 1;\n"
            js_file.write_text(js_src, encoding='utf-8')
            oid = usefulness.blob_id(js_src.encode())

            def js_row(snippet):
                start = len(js_src[:js_src.index(snippet)].encode('utf-16-le')) // 2
                return dict(path='mod.js', oid=oid, unit=dict(start=start, end=start + len(snippet), kind='ExpressionStatement'))

            py_file = Path(tmp) / 'cli.py'
            py_file.write_text("def run():\n    return 1\n\nif __name__ == '__main__':\n    run()\n", encoding='utf-8')
            py_main = dict(path='cli.py', unit=dict(line=4, endLine=5, kind='If', ordinal=2))
            py_other = dict(path='cli.py', unit=dict(line=2, endLine=2, kind='Return', ordinal=1))

            rows = [js_row("console.log('boot');"), js_row("console.warn('bad');"), py_main, py_other]
            kept = usefulness_fast.drop_equivalent(rows, tmp)
            self.assertEqual(len(kept), 2)
            self.assertEqual(kept[0]['unit']['start'], js_row("console.warn('bad');")['unit']['start'])
            self.assertEqual(kept[1], py_other)

    def test_recheck_target_paths_and_candidates_paths_filter_skip_unrelated_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p1 = root / 'p1.jsonl'
            p1.write_text('\n'.join([
                json.dumps({'path': 'js/modules/a.js', 'area': 'js/modules', 'ordinal': 1, 'verdict': 'SURVIVED'}),
                json.dumps({'path': 'js/modules/b.js', 'area': 'js/modules', 'ordinal': 2, 'verdict': 'KILLED'}),
            ]), encoding='utf-8')
            targets = usefulness_fast.recheck_target_paths([p1])
            self.assertEqual(targets, {'js/modules/a.js'})

            store = root / usefulness.STORE
            store.mkdir(parents=True)
            (store / 'footprints.json').write_text(json.dumps({'checks': {
                'node --test tests/a.test.cjs': dict(
                    exit=0, seconds=0.2,
                    files={'js/modules/a.js': {'blob': 'oa'}, 'js/modules/b.js': {'blob': 'ob'}},
                ),
            }}), encoding='utf-8')
            snap = SimpleNamespace(by_path={
                'js/modules/a.js': SimpleNamespace(oid='oa'),
                'js/modules/b.js': SimpleNamespace(oid='ob'),
            })
            measured_paths = []

            def fake_measure(_snap, paths, _parser, full_paths=None):
                measured_paths.extend(paths)
                return [(p, {'units': [dict(ordinal=1, kind='ReturnStatement', line=1, start=0, end=8)]}) for p in paths]

            with patch('freshness.Snapshot', return_value=snap), \
                    patch('execution_observations.hits_for', return_value={'js/modules/a.js': {1}, 'js/modules/b.js': {1}}), \
                    patch('freshness.measurements', side_effect=fake_measure):
                rows = usefulness.candidates(root, None, 30, paths_filter=targets)
            self.assertEqual(measured_paths, ['js/modules/a.js'])
            self.assertEqual([r['path'] for r in rows], ['js/modules/a.js'])

    def test_prune_footprints_drops_missing_duplicates_and_superseded_bundles(self):
        import check_reuse_store
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'tests').mkdir()
            for name in ('a.test.cjs', 'b.test.cjs', 'c.test.cjs', 'd.test.cjs', 'e.test.cjs'):
                (root / 'tests' / name).write_text('// ok\n', encoding='utf-8')
            checks = {
                'node --test tests/a.test.cjs': {'exit': 0, 'at': '2026-12-28T01:00:00Z', 'files': {}},
                'node --test --test-reporter=dot tests/a.test.cjs': {'exit': 0, 'at': '2026-12-28T02:00:00Z', 'files': {}},
                'node --test tests/b.test.cjs': {'exit': 0, 'at': '2026-12-28T02:00:00Z', 'files': {}},
                'node --test tests/c.test.cjs': {'exit': 0, 'at': '2026-12-28T02:00:00Z', 'files': {}},
                'node --test tests/deleted.test.cjs': {'exit': 0, 'at': '2026-12-28T02:00:00Z', 'files': {}},
                'node --test tests/a.test.cjs tests/b.test.cjs tests/c.test.cjs tests/d.test.cjs tests/e.test.cjs': {
                    'exit': 0, 'at': '2026-12-28T01:00:00Z', 'files': {},
                },
                'npm run --silent smoke:file-size': {'exit': 0, 'at': '2026-12-28T02:00:00Z', 'files': {}},
            }
            target = root / check_reuse_store.STORE
            target.parent.mkdir(parents=True)
            check_reuse_store.write(target, {'schema': check_reuse_store.SCHEMA, 'checks': checks})
            summary = usefulness_fast.prune_footprints(root)
            self.assertEqual(summary['removed'], 3)
            kept = set(check_reuse_store.load(root)['checks'])
            self.assertIn('node --test --test-reporter=dot tests/a.test.cjs', kept)
            self.assertNotIn('node --test tests/a.test.cjs', kept)
            self.assertNotIn('node --test tests/deleted.test.cjs', kept)
            self.assertIn('npm run --silent smoke:file-size', kept)

    def test_brief_help_renders_unrun_options(self):
        commands = argparse.ArgumentParser(prog='dex').add_subparsers()
        brief.arguments(commands)
        help_text = commands.choices['brief'].format_help()
        self.assertIn('--unrun', help_text)
        self.assertIn('--max-ran', help_text)

    def test_brief_extract_exports_and_active_survivors_overlay_newer_kills(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            py_mod = root / 'sample.py'
            py_mod.write_text('CONST_VAL = 1\nclass Demo:\n    pass\ndef helper(a, b):\n    return a + b\n', encoding='utf-8')
            js_mod = root / 'sample.js'
            js_mod.write_text('window.EveDemo = {};\nfunction runDemo(x) { return x; }\nmodule.exports = { runDemo };\n', encoding='utf-8')
            self.assertIn('class Demo', brief.extract_exports(py_mod))
            self.assertIn('def helper(a, b)', brief.extract_exports(py_mod))
            self.assertIn('window.EveDemo', brief.extract_exports(js_mod))
            self.assertIn('runDemo', brief.extract_exports(js_mod))

            probes = root / 'data/runtime/dex-useful'
            probes.mkdir(parents=True)
            p1 = probes / '01-base.jsonl'
            rows1 = [json.dumps({'path': f'js/a/f{i}.js', 'area': 'js/a', 'ordinal': i, 'line': 5,
                                 'kind': 'IfStatement', 'verdict': 'SURVIVED' if i < 2 else 'KILLED'}) for i in range(15)]
            p1.write_text('\n'.join(rows1) + '\n', encoding='utf-8')
            p2 = probes / '02-recheck.jsonl'
            p2.write_text(json.dumps({'path': 'js/a/f0.js', 'area': 'js/a', 'ordinal': 0, 'line': 5,
                                      'kind': 'IfStatement', 'verdict': 'KILLED'}) + '\n', encoding='utf-8')
            surv, _src = brief.active_survivors(root, areas=['js/a'])
            self.assertEqual([s['path'] for s in surv], ['js/a/f1.js'])

    def test_cycle_command_for_test_and_is_runnable_test_rules(self):
        self.assertTrue(cycle.is_runnable_test('tests/demo_contracts.test.cjs'))
        self.assertTrue(cycle.is_runnable_test('tools/dex/test_demo_contracts.py'))
        self.assertFalse(cycle.is_runnable_test('tests/helpers/browser_vm_harness.cjs'))
        self.assertEqual(
            cycle.command_for_test('tests/demo_contracts.test.cjs'),
            ['node', '--test', '--test-reporter=dot', 'tests/demo_contracts.test.cjs'],
        )
        self.assertIn('pytest', cycle.command_for_test('tools/Piano-Auto-Player/tests/test_dex_gap_contracts.py'))
        self.assertIn('discover', cycle.command_for_test('tools/dex/test_demo_contracts.py'))

    def test_quiet_efficient_defaults_in_repo_configs_and_usefulness_report(self):
        import io
        from contextlib import redirect_stdout

        repo = HERE.parents[1]
        npmrc = (repo / '.npmrc').read_text(encoding='utf-8')
        self.assertIn('loglevel=silent', npmrc)
        pytest_ini = (repo / 'tools/Piano-Auto-Player/pytest.ini').read_text(encoding='utf-8')
        self.assertIn('-q', pytest_ini)
        self.assertIn('-p no:cacheprovider', pytest_ini)

        with tempfile.TemporaryDirectory() as tmp:
            probe_file = Path(tmp) / 'probes.jsonl'
            rows = [
                json.dumps({
                    'path': f'js/a/f{i}.js', 'area': 'js/a', 'ordinal': i, 'line': i + 1,
                    'verdict': 'SURVIVED', 'blob': 'b', 'origin': {'sourceWitness': 'w'},
                    'ran': ['node --test ' + ('x' * 110)],
                })
                for i in range(12)
            ]
            probe_file.write_text('\n'.join(rows) + '\n', encoding='utf-8')
            quiet_buf = io.StringIO()
            with redirect_stdout(quiet_buf):
                usefulness.report(probe_file)
            quiet_out = quiet_buf.getvalue()
            self.assertEqual(quiet_out.count('DEX_USEFUL survivor '), 8)
            self.assertIn('+4 more survivors omitted', quiet_out)

            verb_buf = io.StringIO()
            with redirect_stdout(verb_buf):
                usefulness.report(probe_file, verbose=True)
            self.assertEqual(verb_buf.getvalue().count('DEX_USEFUL survivor '), 12)


if __name__ == '__main__':
    unittest.main()
