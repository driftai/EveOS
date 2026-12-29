"""Behavioral tests for `dex useful` fast routing/timeouts and `dex observe` batch mode."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import observe_batch
import usefulness
import usefulness_fast


class DexSpeedupsTests(unittest.TestCase):
    def test_equivalence_uses_committed_utf16_offsets_for_windows_checkouts(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'module.js'
            for newline in ('\n', '\r\n'):
                prefix = "// \U0001f4da" + newline
                guard = 'if (ns.ready) return;'
                effect = 'ns.ready = true;'
                source = prefix + guard + newline + effect
                target.write_bytes(source.replace('\r\n', '\n').replace('\n', '\r\n').encode())
                def row(body):
                    start = len(source[:source.index(body)].encode('utf-16-le')) // 2
                    return dict(path=target.name, oid=usefulness.blob_id(source.encode()),
                                unit=dict(start=start, end=start + len(body)))
                rows = [row(guard), row(effect)]
                with self.subTest(newline=newline):
                    self.assertEqual(usefulness_fast.drop_equivalent(rows, tmp), rows[1:])

    def test_replay_node_bundles_keeps_reporter_separate_and_preserves_spaced_case_paths(self):
        files = ['tests/first.test.cjs', 'tests/other.test.mjs']
        for options in ([], ['--test-reporter=dot']):
            argv = ['node', '--test', *options, *files]
            with self.subTest(options=options):
                self.assertEqual(usefulness.command_of(' '.join(argv), {})[0], argv)
        key = 'node --test tests/one.js :: node:tests/a case.test.js'
        self.assertEqual(usefulness.command_of(usefulness.runner(key), {})[0],
                         ['node', '--test', 'tests/a case.test.js'])

    def test_select_routes_drops_hash_pinners_and_superset_node_test_bundles(self):
        routes = {
            'pin': (0, -2, 1.8, 10, 'node tools/audit/sync-runtime-asset-versions.js'),
            'single': (0, -2, 0.2, 6, 'node --test tests/data_state_scoped_capture.test.cjs'),
            'bundle1': (0, -2, 0.7, 24, 'node --test tests/data_state_scoped_capture.test.cjs tests/other.test.cjs'),
            'bundle2': (0, -2, 0.8, 32, 'node --test tests/a.test.cjs tests/data_state_scoped_capture.test.cjs'),
            'smoke': (0, -1, 1.5, 12, 'node tools/smoke/data_state_smoke.js'),
            'slow': (0, -1, 46.4, 20, 'node tools/smoke/slow_browser_smoke.js'),
        }
        picked = usefulness_fast.select_routes(routes, budget=30, max_checks=3)
        self.assertEqual(picked, [
            'node --test tests/data_state_scoped_capture.test.cjs',
            'node tools/smoke/data_state_smoke.js',
        ])

    def test_compound_relevance_and_fast_unit_overflow_slots(self):
        self.assertGreaterEqual(
            usefulness.relevance('js/modules/features/data-state/data-state.capture.clone.js',
                                 'node --test tests/wave22_folders_datastate_survivors_contracts.test.cjs'), 2)
        routes = {
            f'u{i}': (0, 0, -10 + i, -2, 0.25, 10, f'node --test tests/fast_{i}.test.cjs') for i in range(6)
        }
        routes['slow'] = (0, 0, -2, -2, 4.0, 20, 'node tools/smoke/slow_4s.js')
        picked = usefulness_fast.select_routes(routes, budget=30, max_checks=4)
        self.assertEqual(len(picked), 6)
        self.assertNotIn('node tools/smoke/slow_4s.js', picked)

    def test_adaptive_timeout_bounds_fast_tests_and_preserves_slow_smokes(self):
        self.assertEqual(usefulness_fast.adaptive_timeout(240, None), 240)
        self.assertEqual(usefulness_fast.adaptive_timeout(240, 0.2), 12.0)
        self.assertEqual(usefulness_fast.adaptive_timeout(240, 5.0), 38.0)
        self.assertEqual(usefulness_fast.adaptive_timeout(240, 45.0), 240.0)
        self.assertEqual(usefulness_fast.adaptive_timeout(10, 0.2), 10.0)

    def test_stage_validated_probes_prevalidates_both_mutant_and_neutral_in_one_batch(self):
        probe_ok = dict(
            row=dict(path='a.js', unit=dict(start=0, end=12, line=1, kind='VariableDeclaration', ordinal=1)),
            source='const x = 1;\nconst y = 2;\n',
            crlfCheckout=False,
        )
        probe_bad = dict(
            row=dict(path='b.js', unit=dict(start=0, end=6, line=1, kind='VariableDeclaration', ordinal=2)),
            source='const x = 1;\n',
            crlfCheckout=False,
        )
        staged = [(probe_ok, ';\nconst y = 2;\n'), (probe_bad, 'const = (\n')]
        out = usefulness_fast.stage_validated_probes(staged, usefulness.neutral, usefulness.probe_bytes, usefulness.valid)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]['mutant'], b';\nconst y = 2;\n')
        self.assertEqual(out[0]['neutral'], b'/*dex*/const x = 1;\nconst y = 2;\n')

    def test_candidates_prefilters_by_area_before_measuring_asts(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = root / usefulness.STORE
            store.mkdir(parents=True)
            wf = 'js/modules/features/watchfusion/watchfusion.bootstrap.js'
            other = 'js/modules/features/audioflix/audioflix.audio.bridge.js'
            (store / 'footprints.json').write_text(json.dumps({'checks': {
                'node --test tests/watchfusion_runtime_contracts.test.cjs': dict(
                    exit=0, seconds=0.2, files={wf: {'blob': 'a'}}),
                'node --test tests/audioflix_bridge_soundlab_ports.test.cjs': dict(
                    exit=0, seconds=0.2, files={other: {'blob': 'b'}}),
            }}), encoding='utf-8')
            snap = SimpleNamespace(by_path={wf: SimpleNamespace(oid='a'), other: SimpleNamespace(oid='b')})
            unit = dict(ordinal=1, kind='ReturnStatement', line=2, start=0, end=10)
            measured_paths = []

            def fake_measure(_snap, paths, _parser, full_paths=None):
                measured_paths.extend(paths)
                return [(p, {'units': [unit]}) for p in paths]

            with patch('freshness.Snapshot', return_value=snap), \
                    patch('execution_observations.hits_for', return_value={wf: {1}, other: {1}}), \
                    patch('freshness.measurements', side_effect=fake_measure):
                rows = usefulness.candidates(root, None, 30, areas=['js/watchfusion'])
            self.assertEqual(measured_paths, [wf])
            self.assertEqual([r['path'] for r in rows], [wf])

    def test_parse_commands_and_batch_observe_merges_multiple_commands_in_one_save(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            bf = root / 'cmds.txt'
            bf.write_text('node --test b.js\n# comment\n\npython -B -c "print(1)"\n', encoding='utf-8-sig')
            parsed = observe_batch.parse_commands(['node --test a.js'], str(bf))
            self.assertEqual(len(parsed), 3)
            self.assertEqual(parsed[0], ['node', '--test', 'a.js'])
            self.assertEqual(parsed[1], ['node', '--test', 'b.js'])
            self.assertEqual(parsed[2][:3], ['python', '-B', '-c'])

            def git(*a):
                return subprocess.check_output(['git', '-C', str(root), *a], stderr=subprocess.PIPE).decode().strip()
            git('init', '-q')
            (root / 'mod_a.py').write_text('def a():\n    return 1\n', encoding='utf-8')
            (root / 'mod_b.py').write_text('def b():\n    return 2\n', encoding='utf-8')
            (root / 'run_a.py').write_text('import mod_a\nassert mod_a.a() == 1\n', encoding='utf-8')
            (root / 'run_b.py').write_text('import mod_b\nassert mod_b.b() == 2\n', encoding='utf-8')
            git('add', 'mod_a.py', 'mod_b.py', 'run_a.py', 'run_b.py')
            git('-c', 'user.name=t', '-c', 'user.email=t@t', '-c', 'core.hooksPath=.fixture-hooks', 'commit', '-qm', 'base')

            args = argparse.Namespace(
                repo=str(root), flow_parser='', jobs=2, batch_file='',
                cmd=[f'{sys.executable} -B run_a.py', f'{sys.executable} -B run_b.py'],
            )
            import io
            from contextlib import redirect_stdout
            buf_quiet = io.StringIO()
            with redirect_stdout(buf_quiet), self.assertRaises(SystemExit) as ctx:
                observe_batch.cli_batch(args)
            self.assertEqual(ctx.exception.code, 0)
            self.assertNotIn('DEX_OBSERVE_ITEM OK', buf_quiet.getvalue())
            self.assertIn('DEX_OBSERVE_BATCH ok=2/2', buf_quiet.getvalue())

            buf_verbose = io.StringIO()
            args.verbose = True
            with redirect_stdout(buf_verbose), self.assertRaises(SystemExit) as ctx2:
                observe_batch.cli_batch(args)
            self.assertEqual(ctx2.exception.code, 0)
            self.assertIn('DEX_OBSERVE_ITEM OK', buf_verbose.getvalue())

            store = json.loads((root / 'data/runtime/dex-observations/store.json').read_text(encoding='utf-8'))
            observed_paths = {row['path'] for row in store['blobs'].values()}
            self.assertIn('mod_a.py', observed_paths)
            self.assertIn('mod_b.py', observed_paths)

            # Second identical run with no new hits skips rewriting store.json (saved=False).
            runs = [observe_batch.run_isolated(str(root), [sys.executable, '-B', 'run_a.py'])]
            from execution_observations import _light_snapshot
            res = observe_batch.merge_batch(str(root), _light_snapshot(str(root), 'HEAD'), None, runs)
            self.assertEqual(res['newlyObserved'], 0)
            self.assertFalse(res['saved'])

    def test_parallel_unittest_helper_collects_and_runs_sharded_cases(self):
        qual_dir = str(Path(__file__).resolve().parents[1] / 'qualification')
        if qual_dir not in sys.path:
            sys.path.insert(0, qual_dir)
        import eveos_parallel_unittest as epu
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'sample_test.py'
            script.write_text(
                f"import sys, unittest\nsys.path.insert(0, {qual_dir!r})\n"
                "class Demo(unittest.TestCase):\n"
                "    def test_one(self): self.assertEqual(1 + 1, 2)\n"
                "    def test_two(self): self.assertEqual(2 + 2, 4)\n"
                "if __name__ == '__main__':\n"
                "    from eveos_parallel_unittest import run_parallel\n"
                "    run_parallel(__file__, sys.argv[1:], workers=2)\n",
                encoding='utf-8',
            )
            proc = subprocess.run([sys.executable, '-B', str(script), '-q'], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn('Ran 2 tests across 2 workers', proc.stderr)
            self.assertTrue(callable(epu.run_parallel))

    def test_accepted_blobs_matches_clean_crlf_and_rejects_dirty_files(self):
        import hashlib
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lf = b'const x = 1;\nconst y = 2;\n'
            crlf = lf.replace(b'\n', b'\r\n')
            oid = hashlib.sha1(b'blob %d\0' % len(lf) + lf).hexdigest()
            crlf_oid = hashlib.sha1(b'blob %d\0' % len(crlf) + crlf).hexdigest()
            (root / 'clean.js').write_bytes(crlf)
            (root / 'dirty.js').write_bytes(b'const x = 99;\r\nconst y = 2;\r\n')
            snap = SimpleNamespace(by_path={
                'clean.js': SimpleNamespace(oid=oid),
                'dirty.js': SimpleNamespace(oid=oid),
            })
            allowed = usefulness_fast.accepted_blobs(root, snap, ['clean.js', 'dirty.js'])
            self.assertEqual(allowed['clean.js'], {oid, crlf_oid})
            self.assertEqual(allowed['dirty.js'], {oid})

    def test_runner_prefers_top_level_dir_flag_over_start_dir(self):
        key = 'python -B -m unittest discover -s tools/Piano-Auto-Player/tests -t tools/Piano-Auto-Player -p test_*.py :: tests.test_core.Case.test_ok'
        self.assertEqual(
            usefulness.runner(key),
            'unittest tools/Piano-Auto-Player tests.test_core.Case.test_ok',
        )

    def test_spread_sample_round_robins_across_files_in_area(self):
        order = {'CRITICAL': 0, 'HIGH': 1, 'STANDARD': 2}
        pool = [
            dict(area='tools/dex', path='a.py', criticality='CRITICAL', unit={'ordinal': i}) for i in range(1, 10)
        ] + [
            dict(area='tools/dex', path='b.py', criticality='STANDARD', unit={'ordinal': i}) for i in range(1, 5)
        ] + [
            dict(area='tools/dex', path='c.py', criticality='HIGH', unit={'ordinal': i}) for i in range(1, 5)
        ]
        sample = usefulness_fast.spread_sample(pool, per_area=6, seed=42, criticality_order=order)
        self.assertEqual(len(sample), 6)
        self.assertEqual({r['path'] for r in sample}, {'a.py', 'b.py', 'c.py'})
        self.assertEqual([r['path'] for r in sample[:3]], ['a.py', 'c.py', 'b.py'])

    def test_is_test_excludes_nested_subproject_tests_and_smokes(self):
        self.assertTrue(usefulness.is_test('tools/WatchFusion/tests/smoke/node/run.js'))
        self.assertTrue(usefulness.is_test('tools/WatchFusion/voxelvision/scripts/depth-cache-smoke.mjs'))
        self.assertTrue(usefulness.is_test('tools/World-Book/tools/World-Portal/tests/orogen.test.mjs'))
        self.assertFalse(usefulness.is_test('tools/WatchFusion/src/room-sync.js'))
        self.assertFalse(usefulness.is_test('tools/dex/cell_report.py'))
        self.assertTrue(usefulness.is_test('tools/extensions/qualify-browser.cjs'))
        self.assertFalse(usefulness.is_test('js/modules/features/audioflix/audioflix.spotify.any-browser.js'))
        self.assertFalse(usefulness.is_test('tools/extensions/assemble.cjs'))

    def test_select_routes_prefers_whole_py_suite_over_same_module_cases_and_skips_static_audits(self):
        routes = {
            'audit': (1, 0, 0, -2, 0.5, 4000, 'node tools/audit/eveos_repo_hygiene_guard.mjs'),
            'suite': (0, 0, -166, -2, 1.0, 50, 'python -B -m unittest discover -s tools/dex -p test_cell_report.py'),
            'case1': (1, 0, 0, -2, 2.0, 10, 'unittest tools/dex test_cell_report.CellReportTests.test_a'),
            'case2': (1, 0, 0, -2, 2.0, 10, 'unittest tools/dex test_cell_report.CellReportTests.test_b'),
            'other': (0, 0, -40, -1, 1.2, 40, 'python -B -m unittest discover -s tools/dex -p test_dex.py'),
        }
        picked = usefulness_fast.select_routes(routes, budget=25, max_checks=3)
        self.assertEqual(picked, [
            'python -B -m unittest discover -s tools/dex -p test_cell_report.py',
            'python -B -m unittest discover -s tools/dex -p test_dex.py',
        ])

    def test_observe_batch_propagates_configured_dex_test_parser_env(self):
        import io
        import os
        from contextlib import redirect_stdout
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / 'fake_parser.js').write_text('module.exports = {};\n', encoding='utf-8')
            (root / 'check_env.py').write_text(
                "import os, pathlib, sys\n"
                "p = os.environ.get('DEX_TEST_PARSER', '')\n"
                "sys.exit(0 if p and pathlib.Path(p).is_absolute() and p.endswith('fake_parser.js') else 3)\n",
                encoding='utf-8',
            )
            def git(*a):
                return subprocess.check_output(['git', '-C', str(root), *a], stderr=subprocess.PIPE).decode().strip()
            git('init', '-q')
            git('config', '--local', 'eveos.dexFlowParser', 'fake_parser.js')
            git('add', 'fake_parser.js', 'check_env.py')
            git('-c', 'user.name=t', '-c', 'user.email=t@t', '-c', 'core.hooksPath=.fixture-hooks', 'commit', '-qm', 'base')
            args = argparse.Namespace(
                repo=str(root), flow_parser='', jobs=1, batch_file='', verbose=False,
                cmd=[f'{sys.executable} -B check_env.py'],
            )
            env_clean = {k: v for k, v in os.environ.items() if k != 'DEX_TEST_PARSER'}
            # Keep empty Git config values intact in Windows children while testing local parser discovery.
            with patch.object(os, 'environ', env_clean), \
                    patch('js_measurement.verified_flow_parser', return_value=None), \
                    redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as ctx:
                observe_batch.cli_batch(args)
            self.assertEqual(ctx.exception.code, 0)

    def test_select_routes_deduplicates_reporter_variants_and_prefers_single_file_over_bundles(self):
        routes = {
            'bundle_a': (0, 0, -5, -4, 1.2, 16, 'node --test tests/a.test.cjs tests/b.test.cjs tests/c.test.cjs'),
            'bundle_b': (0, 0, -5, -4, 1.3, 18, 'node --test --test-reporter=dot tests/a.test.cjs tests/b.test.cjs tests/c.test.cjs tests/d.test.cjs'),
            'single_dot': (0, 0, -2, -2, 0.2, 4, 'node --test --test-reporter=dot tests/a.test.cjs'),
            'single_plain': (0, 0, -2, -2, 0.25, 4, 'node --test tests/a.test.cjs'),
            'py_a': (0, 0, -2, -2, 0.3, 3, 'python -B -m pytest -q tests/test_p.py'),
            'py_b': (0, 0, -2, -2, 0.35, 3, 'python -B -m pytest -q -p no:cacheprovider tests/test_p.py'),
        }
        picked = usefulness_fast.select_routes(routes, budget=30, max_checks=3)
        self.assertEqual(picked, [
            'node --test --test-reporter=dot tests/a.test.cjs',
            'python -B -m pytest -q tests/test_p.py',
        ])

    def test_recheck_sample_selects_latest_surviving_or_inconclusive_targets(self):
        with tempfile.TemporaryDirectory() as tmp:
            p1 = Path(tmp) / 'w1.jsonl'
            p2 = Path(tmp) / 'w2.jsonl'
            p1.write_text('\n'.join([
                json.dumps({'path': 'a.js', 'area': 'js/a', 'ordinal': 1, 'verdict': 'SURVIVED'}),
                json.dumps({'path': 'a.js', 'area': 'js/a', 'ordinal': 2, 'verdict': 'KILLED'}),
                json.dumps({'path': 'b.js', 'area': 'js/b', 'ordinal': 3, 'verdict': 'INCONCLUSIVE'}),
            ]), encoding='utf-8')
            p2.write_text(json.dumps({'path': 'a.js', 'area': 'js/a', 'ordinal': 1, 'verdict': 'KILLED'}), encoding='utf-8')
            pool = [
                {'path': 'a.js', 'area': 'js/a', 'unit': {'ordinal': 1}},
                {'path': 'a.js', 'area': 'js/a', 'unit': {'ordinal': 2}},
                {'path': 'b.js', 'area': 'js/b', 'unit': {'ordinal': 3}},
            ]
            # Without p2: ordinal 1 (SURVIVED) and ordinal 3 (INCONCLUSIVE) are chosen.
            self.assertEqual([r['unit']['ordinal'] for r in usefulness_fast.recheck_sample(pool, [p1])], [1, 3])
            # With p2 overriding ordinal 1 -> KILLED: only ordinal 3 remains.
            self.assertEqual([r['unit']['ordinal'] for r in usefulness_fast.recheck_sample(pool, [p1, p2])], [3])
            # Area filter excludes js/b.
            self.assertEqual(usefulness_fast.recheck_sample(pool, [p1], areas=['js/a']), [pool[0]])


if __name__ == '__main__':
    unittest.main()
