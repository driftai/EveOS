"""Statement-removal probes keep killed, survived and text-pinned outcomes apart."""
import argparse
import contextlib, io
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
            with patch.object(usefulness, 'probe_context', return_value={'sourceWitness': 'fixture'}), \
                    patch.object(usefulness, 'restore'), \
                    patch.object(usefulness, 'candidates', return_value=rows), \
                    patch.object(usefulness, 'run_check', side_effect=fake_run_check), \
                    patch('js_measurement.verified_flow_parser', return_value=None), \
                    contextlib.redirect_stdout(io.StringIO()) as printed:
                usefulness.cli(args)
            written = {r['path']: r for r in map(json.loads, out.read_text(encoding='utf-8').splitlines())}
            self.assertIn(f"DEX_USEFUL survivor survive.py:{written['survive.py']['line']} extend: {written['survive.py']['ran'][0]}", printed.getvalue())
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
            with patch.object(usefulness, 'probe_context', return_value={'sourceWitness': 'fixture'}), \
                    patch.object(usefulness, 'restore'), \
                    patch.object(usefulness, 'candidates', return_value=rows), \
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
            with patch.object(usefulness, 'probe_context', return_value={'sourceWitness': 'fixture'}), \
                    patch.object(usefulness, 'restore'), \
                    patch.object(usefulness, 'candidates', return_value=rows), \
                    patch.object(usefulness, 'run_check', side_effect=shared_check), \
                    patch('js_measurement.verified_flow_parser', return_value=None):
                usefulness.cli(args)
            written = {r['path']: r['verdict'] for r in map(json.loads, out.read_text(encoding='utf-8').splitlines())}
            self.assertEqual(written, {f'{n}.py': 'KILLED' if n == 'kill' else 'SURVIVED' for n in names})
            self.assertLess(len(runs), len(names) + 2)  # One at a time: baseline + 8 probes + 1 control.
            for name in names:
                self.assertEqual((worktree / f'{name}.py').read_text(encoding='utf-8'), 'x = 1\n')

    def test_clean_worktree_and_exact_crlf_probe_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, worktree = Path(tmp)/'repo', Path(tmp)/'worktree'
            root.mkdir()
            def git(*a):
                return subprocess.check_output(['git','-C',str(root),*a],stderr=subprocess.PIPE).decode().strip()
            git('init','-q')
            (root/'.gitattributes').write_bytes(b'code.js text eol=crlf\n')
            source = b'let a = 1;\nlet b = 2;\n'
            (root/'code.js').write_bytes(source)
            git('add','--','.gitattributes','code.js')
            git('-c','user.name=t','-c','user.email=t@t','-c','core.hooksPath=.fixture-hooks','commit','-qm','base')
            git('worktree','add','--detach',str(worktree),'HEAD')
            target = worktree/'code.js'
            raw = source.replace(b'\n',b'\r\n')
            self.assertEqual(target.read_bytes(), raw)
            with patch('check_reuse.context', return_value={'node':'fixture'}), \
                    patch('check_reuse.source_witness', return_value='witness'):
                origin = usefulness.probe_context(root,worktree)
                self.assertEqual(origin['commit'],git('rev-parse','HEAD'))
                self.assertEqual(origin['tree'],git('rev-parse','HEAD^{tree}'))
                self.assertEqual(len(origin['environmentSha256']),64)
                with self.assertRaisesRegex(ValueError,'separate'):
                    usefulness.probe_context(root,root)
            oid = git('rev-parse','HEAD:code.js')
            self.assertNotEqual(usefulness.blob(target),oid)
            self.assertEqual(usefulness.probe_source(worktree,'code.js',oid),(raw,source))
            probe = dict(crlfCheckout=True)
            self.assertEqual(usefulness.probe_bytes(probe,';\nlet b = 2;\n'),b';\r\nlet b = 2;\r\n')
            target.write_bytes(raw.replace(b'1',b'9'))
            self.assertIsNone(usefulness.probe_source(worktree,'code.js',oid))
            with self.assertRaisesRegex(ValueError,'clean separate'):
                usefulness.probe_context(root,worktree)
            self.assertIn(b'9',target.read_bytes())  # Preflight did not reset somebody else's edits.

    def test_real_crlf_npm_probe_with_bound_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, worktree = Path(tmp)/'repo', Path(tmp)/'worktree'
            root.mkdir()
            def git(*a):
                return subprocess.check_output(['git','-C',str(root),*a],stderr=subprocess.PIPE).decode().strip()
            git('init','-q')
            (root/'.gitattributes').write_bytes(b'code.js text eol=crlf\n')
            statement=b'exports.answer = 42;'
            source=statement+b'\nexports.other = true;\n'
            (root/'code.js').write_bytes(source)
            (root/'verify.cjs').write_bytes(b"require('node:assert/strict').equal(require('./code.js').answer,42);\n")
            (root/'package.json').write_text(json.dumps(dict(scripts={'smoke:fixture':'node verify.cjs'})))
            git('add','--','.gitattributes','code.js','verify.cjs','package.json')
            git('-c','user.name=t','-c','user.email=t@t','-c','core.hooksPath=.fixture-hooks','commit','-qm','base')
            git('worktree','add','--detach',str(worktree),'HEAD')
            oid=git('rev-parse','HEAD:code.js')
            row=dict(path='code.js',oid=oid,area='fixture',unit=dict(start=0,end=len(statement),line=1,
                    kind='ExpressionStatement',ordinal=1),checks=['npm run --silent smoke:fixture'])
            out=Path(tmp)/'results.jsonl'
            args=argparse.Namespace(repo=str(root),worktree=str(worktree),out=str(out),per_area=2,
                                    budget=90,timeout=20,max_seconds=60,seed=1,flow_parser='',
                                    report_only=False,timings='',max_checks=6,group=1)
            with patch.object(usefulness,'candidates',return_value=[row]), \
                    patch('js_measurement.verified_flow_parser',return_value=None):
                usefulness.cli(args)
                saved=out.read_bytes()
                result=json.loads(saved)
                self.assertEqual(result['verdict'],'KILLED')
                self.assertEqual(result['blob'],oid)
                self.assertEqual(result['origin']['commit'],git('rev-parse','HEAD'))
                self.assertTrue(result['origin']['sourceWitness'])
                self.assertEqual((worktree/'code.js').read_bytes(),source.replace(b'\n',b'\r\n'))
                with patch.object(usefulness,'run_check',side_effect=AssertionError('settled probe rerun')):
                    usefulness.cli(args)
                self.assertEqual(out.read_bytes(),saved)
                out.write_text(json.dumps(dict(path='code.js',ordinal=1,verdict='KILLED'))+'\n')
                with patch.object(usefulness,'candidates',side_effect=AssertionError('unbound output scanned')):
                    with self.assertRaisesRegex(ValueError,'unknown provenance'):
                        usefulness.cli(args)

    def test_sampling_skips_unobservable_namespace_defaults_and_load_guards(self):
        from usefulness_fast import drop_equivalent; d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup); src = "\ufeffwindow.A = window.A || {};\nwindow.B = window.A || {};\nif (ns.X) return;\nns.ready = true;\nwindow.C = window.C || [];\n"; Path(d.name, 'a.js').write_text(src, encoding='utf-8')
        rows = [dict(path='a.js', unit=dict(start=src.index(s), end=src.index(s) + len(s))) for s in src.splitlines()] + [dict(path='p.py', unit=dict(line=1))]
        self.assertEqual([src[r['unit']['start']:r['unit']['end']] if 'start' in r['unit'] else 'py' for r in drop_equivalent(rows, d.name)], ['window.B = window.A || {};', 'ns.ready = true;', 'py']); self.assertTrue(usefulness.is_test('tools/extensions/tab-collector-regression.cjs'))
    def test_report_only_uses_saved_historical_rows_without_parser(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'legacy.jsonl'
            out.write_text(json.dumps(dict(area='fixture',verdict='KILLED'))+'\n')
            with patch('js_measurement.verified_flow_parser',side_effect=AssertionError('not needed')), \
                    patch.object(usefulness,'probe_context',side_effect=AssertionError('not needed')):
                parser=argparse.ArgumentParser()
                usefulness.arguments(parser.add_subparsers(dest='command'))
                args=parser.parse_args(['useful','--repo',tmp,'--out',str(out),'--report-only'])
                usefulness.cli(args)

    def test_probe_candidates_reuse_attributed_hits_and_deduplicate_logical_routes(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            store=root/usefulness.STORE
            store.mkdir(parents=True)
            files={'source.py':{'blob':'a'},'ambiguous.py':{'blob':'a'}}
            entry=dict(exit=0,seconds=1,files=files)
            (store/'footprints.json').write_text(json.dumps({'checks':{
                'npm run --silent smoke:fixture':entry,'npm.cmd run --silent smoke:fixture':entry}}))
            snap=SimpleNamespace(by_path={p:SimpleNamespace(oid='a') for p in files})
            unit=dict(ordinal=1,kind='Assign',line=1,endLine=1)
            def measurements(_snap, paths, _parser):
                self.assertEqual(paths,['source.py'])
                return [('source.py',{'units':[unit]})]
            with patch('freshness.Snapshot',return_value=snap), \
                    patch('execution_observations.hits_for',return_value={'source.py':{1}}), \
                    patch('freshness.measurements',side_effect=measurements):
                rows=usefulness.candidates(root,None,90)
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0]['checks'],['npm run --silent smoke:fixture'])

    def test_windows_npm_footprint_routes(self):
        self.assertEqual(usefulness.runner('npm.cmd run --silent smoke:fixture'),'npm run --silent smoke:fixture')
        self.assertEqual(usefulness.runner('node tools/smoke/x_smoke.js'), 'node tools/smoke/x_smoke.js')
        self.assertEqual(usefulness.runner('python -B tools/dex/test_x.py'), 'python -B tools/dex/test_x.py')
        with patch.object(usefulness.os,'name','nt'):
            self.assertEqual(usefulness.command_of('npm run --silent smoke:fixture',{})[0],
                             ['npm.cmd','run','--silent','smoke:fixture'])
        self.assertEqual(usefulness.command_of('python -B tools/dex/test_x.py', {})[0][1:],
                         ['-B', 'tools/dex/test_x.py'])
        self.assertEqual(usefulness.command_of('node --test path with space.js',{})[0],
                         ['node','--test','path with space.js'])

    def test_timeout_and_all_previously_pinned_checks_are_inconclusive(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)/'probe.py'; original=b'x = 1\n'; target.write_bytes(original)
            row = dict(path='probe.py', oid=usefulness.blob(target), area='fixture',
                       unit=dict(line=1,endLine=1,column=0,endColumn=5,kind='Assign',ordinal=1))
            probe = dict(row=row,target=target,original=original,source=original.decode(),
                         mutant=b'pass\n',crlfCheckout=False)
            out=Path(tmp)/'out.jsonl'
            ctx=dict(args=argparse.Namespace(worktree=tmp,timeout=5),env={},pins={},out=out,
                     origin={'sourceWitness':'fixture'})
            with patch.object(usefulness,'restore'), patch.object(usefulness,'run_check',return_value='timeout') as check:
                usefulness.probe_one(ctx,['fixture'],probe)
                self.assertEqual(check.call_count,1)
                ctx['pins']['probe.py']={'fixture'}
                usefulness.probe_one(ctx,['fixture'],probe)
                self.assertEqual(check.call_count,1)
            rows=[json.loads(line) for line in out.read_text().splitlines()]
            self.assertEqual([r['verdict'] for r in rows],['INCONCLUSIVE','PINNED_ONLY'])
            self.assertEqual(rows[0]['blob'],row['oid'])
            self.assertEqual(rows[0]['origin'],ctx['origin'])
            self.assertEqual(target.read_bytes(),original)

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

    def test_auto_worktree_creates_clean_checkout_and_removes_it_after_probes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'repo'
            root.mkdir()
            def git(*a):
                return subprocess.check_output(['git', '-C', str(root), *a], stderr=subprocess.PIPE).decode().strip()
            git('init', '-q')
            (root / 'a.py').write_text('x = 1\n', encoding='utf-8')
            git('add', 'a.py')
            git('-c', 'user.name=t', '-c', 'user.email=t@t', '-c', 'core.hooksPath=.fixture-hooks', 'commit', '-qm', 'base')
            created = []
            orig_open = usefulness.open_auto_worktree
            def track(r):
                wt = orig_open(r)
                created.append(Path(wt))
                return wt
            args = argparse.Namespace(repo=str(root), worktree='', auto_worktree=False, out='', per_area=1, budget=30,
                                      timeout=10, max_seconds=30, seed=1, flow_parser='', report_only=False,
                                      timings='', max_checks=2, group=1)
            with patch.object(usefulness, 'open_auto_worktree', side_effect=track), \
                    patch.object(usefulness, 'candidates', return_value=[]), \
                    patch('js_measurement.verified_flow_parser', return_value=None):
                usefulness.cli(args)
            self.assertEqual(len(created), 1)
            self.assertFalse(created[0].exists())

    def test_candidates_rank_domain_matching_smokes_before_unrelated_whole_page_smokes(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = root / usefulness.STORE
            store.mkdir(parents=True)
            target = 'js/modules/features/constellation-map/constellation-map.physics.js'
            many = {f'f{i}.js': {'blob': 'x'} for i in range(60)}
            many[target] = {'blob': 'a'}
            wider = dict(many, extra={'blob': 'x'})
            (store / 'footprints.json').write_text(json.dumps({'checks': {
                'npm run --silent smoke:watchfusion': dict(exit=0, seconds=10, files=many),
                'npm run --silent smoke:constellation-map': dict(exit=0, seconds=15, files=wider),
            }}))
            snap = SimpleNamespace(by_path={target: SimpleNamespace(oid='a')})
            unit = dict(ordinal=1, kind='ReturnStatement', line=5, start=0, end=12)
            with patch('freshness.Snapshot', return_value=snap), \
                    patch('execution_observations.hits_for', return_value={target: {1}}), \
                    patch('freshness.measurements', return_value=[(target, {'units': [unit]})]) as meas:
                rows = usefulness.candidates(root, None, 20, max_checks=1)
            self.assertEqual(rows[0]['checks'], ['npm run --silent smoke:constellation-map'])
            self.assertEqual(rows[0]['criticality'], 'STANDARD')
            self.assertEqual(meas.call_args.kwargs.get('full_paths'), [target])
            self.assertEqual(
                usefulness.runner('python -B -m unittest test_mod :: test_mod.Case.test_ok', {'tools/dex/test_mod.py': {}}),
                'unittest tools/dex test_mod.Case.test_ok')
            # Giant unrelated boot walks that only load the file are excluded; one that executed it (weight>1) stays a route.
            giant = {f'g{i}.js': {'blob': 'x'} for i in range(320)}
            giant[target] = {'blob': 'a'}
            (store / 'footprints.json').write_text(json.dumps({'checks': {
                'node tools/smoke/scraper_visual_shell_smoke.js': dict(exit=0, seconds=5, files=giant), 'node tools/smoke/app_shell_browser_smoke.js': dict(exit=0, seconds=9, files=dict(giant, **{target: {'blob': 'a', 'weight': 3}})),
            }}))
            with patch('freshness.Snapshot', return_value=snap), \
                    patch('execution_observations.hits_for', return_value={target: {1}}), \
                    patch('freshness.measurements', return_value=[(target, {'units': [unit]})]):
                self.assertEqual(usefulness.candidates(root, None, 20, max_checks=2)[0]['checks'], ['node tools/smoke/app_shell_browser_smoke.js'])

    def test_selected_checks_execute_fastest_first_and_batch_valid_matches_single_valid(self):
        from types import SimpleNamespace
        import usefulness_fast
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = root / usefulness.STORE
            store.mkdir(parents=True)
            target = 'js/data-state/scoped-capture.js'
            (store / 'footprints.json').write_text(json.dumps({'checks': {
                'node tools/smoke/scoped_capture_data_state_browser_smoke.js': dict(
                    exit=0, seconds=25.0, files={target: {'blob': 'a'}, 'b.js': {'blob': 'b'}}),
                'node --test tests/data_state_scoped_capture.test.cjs': dict(
                    exit=0, seconds=0.2, files={target: {'blob': 'a'}}),
            }}))
            snap = SimpleNamespace(by_path={target: SimpleNamespace(oid='a')})
            unit = dict(ordinal=1, kind='ReturnStatement', line=2, start=0, end=10)
            with patch('freshness.Snapshot', return_value=snap), \
                    patch('execution_observations.hits_for', return_value={target: {1}}), \
                    patch('freshness.measurements', return_value=[(target, {'units': [unit]})]):
                rows = usefulness.candidates(root, None, 40, max_checks=2)
            self.assertEqual(rows[0]['checks'][0], 'node --test tests/data_state_scoped_capture.test.cjs')
            self.assertEqual(rows[0]['checks'][1], 'node tools/smoke/scoped_capture_data_state_browser_smoke.js')

        items = [
            ('ok.py', 'x = 1\n'),
            ('bad.py', 'def (:\n'),
            ('ok.js', 'const a = 1; ; const b = 2;\n'),
            ('bad.js', 'const a = (\n'),
            ('ok.mjs', 'export const answer = 42;\n'),
        ]
        self.assertEqual(usefulness_fast.batch_valid(items, usefulness.valid), [True, False, True, False, True])

    def test_parallel_probe_groups_use_isolated_worktrees_and_clean_up(self):
        import usefulness_fast
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            wts = []
            def make_wt(name):
                d = base / name
                d.mkdir()
                for f in ('a.py', 'b.py'):
                    (d / f).write_text('x = 1\n', encoding='utf-8')
                return str(d)
            primary = make_wt('wt0')
            closed = []
            def open_wt(_root):
                wt = make_wt(f'wt{len(wts) + 1}')
                wts.append(wt)
                return wt
            def close_wt(_root, wt):
                closed.append(wt)
            oid = usefulness.blob(Path(primary) / 'a.py')
            unit = dict(line=1, endLine=1, column=0, endColumn=5, kind='Assign', ordinal=1)
            rows = [
                dict(path='a.py', oid=oid, area='fixture', unit=unit, checks=['check-a']),
                dict(path='b.py', oid=oid, area='fixture', unit=unit, checks=['check-b']),
            ]
            seen_wts = set()
            def fake_run(wt, key, _env, _timeout):
                seen_wts.add(wt)
                target = 'a.py' if key == 'check-a' else 'b.py'
                return 0 if (Path(wt) / target).read_text(encoding='utf-8').startswith('x = 1') else 1
            out = base / 'parallel.jsonl'
            args = argparse.Namespace(repo=tmp, worktree='', out=str(out), per_area=10, budget=90,
                                      timeout=10, max_seconds=60, seed=1, flow_parser='', report_only=False,
                                      timings='', max_checks=6, group=1, jobs=2)
            with patch.object(usefulness, 'open_auto_worktree', side_effect=[primary, open_wt(tmp)]), \
                    patch.object(usefulness, 'close_auto_worktree', side_effect=close_wt), \
                    patch.object(usefulness, 'probe_context', return_value={'sourceWitness': 'fixture'}), \
                    patch.object(usefulness, 'restore'), \
                    patch.object(usefulness, 'candidates', return_value=rows), \
                    patch.object(usefulness, 'run_check', side_effect=fake_run), \
                    patch('js_measurement.verified_flow_parser', return_value=None):
                usefulness.cli(args)
            written = {r['path']: r['verdict'] for r in map(json.loads, out.read_text(encoding='utf-8').splitlines())}
            self.assertEqual(written, {'a.py': 'KILLED', 'b.py': 'KILLED'})
            self.assertEqual(len(closed), 2)
            self.assertTrue(seen_wts <= {primary, *wts})


if __name__ == '__main__':
    unittest.main()
