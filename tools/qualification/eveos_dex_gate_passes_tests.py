"""Verify gate carry-over from DEX footprints; collected by test_eveos_timed_qualification."""
import json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch

import eveos_dex_gate_passes as passes


def _git(root, *args):
    subprocess.run(['git', *args], cwd=root, check=True, capture_output=True)


class DexGatePassesTests(unittest.TestCase):
    def test_affected_deep_only_routes_the_exact_development_profile(self):
        spec = dict(label='deep', argv=['node', 'tools/smoke/eveos_profile_runner.mjs',
                                       '--profile', 'deep', '--scoped'], category='integration')
        def dispatch(**change):
            return passes.affected(lambda item, path, **options: dict(argv=item['argv']),
                                   {**spec, **change}, self.root)['argv']
        with patch.dict(os.environ, {k: '' for k in ('DEX_FULL', 'DEX_OBSERVE', 'NODE_OPTIONS',
                'NODE_PATH', 'EVEOS_REQUIRE_FRESH_SMOKES', 'EVEOS_SERIAL_PROFILE', 'EVEOS_DEX_CAPTURE_DIR',
                'DEX_OBSERVE_ROOT', 'EVEOS_PUSH_FULL_GUARDRAILS', 'NODE_V8_COVERAGE')}):
            routed = dispatch()
            self.assertIn('--affected-deep', routed)
            self.assertEqual(routed[routed.index('--scripts') + 1:], json.loads(subprocess.check_output(
                [*spec['argv'], '--list-scripts'], cwd=passes.ROOT)))
            for key, value in [('EVEOS_REQUIRE_FRESH_SMOKES', '1'), ('DEX_FULL', '1'),
                               ('DEX_OBSERVE', '0'), ('NODE_OPTIONS', 'custom'), ('EVEOS_SERIAL_PROFILE', '1'),
                               ('EVEOS_DEX_CAPTURE_DIR', 'owned')]:
                with patch.dict(os.environ, {key: value}):
                    self.assertEqual(dispatch(), spec['argv'])
            for argv in (spec['argv'] + ['--also-profile', 'ai-control'],
                         ['node', 'tools/smoke/eveos_profile_runner.mjs', '--profile', 'fast', '--scoped']):
                self.assertEqual(dispatch(argv=argv), argv)
            self.assertEqual(dispatch(label='fast'), spec['argv'])

    def test_deep_reuses_only_unchanged_vm_leaves_after_fresh_guardrails(self):
        import contextlib, io, observe_batch
        import eveos_publication_scope as pub
        from unittest.mock import Mock
        table = {'test:guardrails': 'node guard.js',
                 'smoke:fixture': 'node guard.js && node tools/smoke/api_cache_ttl_smoke.js && '
                                  'node tools/smoke/category_action_workspace_scope_smoke.js && node future.js'}
        (self.root / 'package.json').write_text(json.dumps(dict(scripts=table)))
        ordered = []
        def guard(scripts, *, fresh):
            self.assertTrue(fresh)
            self.assertEqual(scripts, ['test:guardrails'])
            ordered.append('guard')
            return 0
        def execute(root, argv, *, log_path, env_extra):
            self.assertEqual(env_extra['EVEOS_REQUIRE_FRESH_SMOKES'], '1')
            ordered.append(argv[-1])
            log_path.write_text('fixture')
            return {'code': fail if argv[-1].endswith('api_cache_ttl_smoke.js') else 0}
        fail = 0
        decide = Mock(return_value=(True, 1, []))
        with patch.object(pub, 'ROOT', self.root), patch.object(pub, 'run_publication', side_effect=guard) as first, \
             patch.object(passes.check_reuse, 'decide', decide), patch.object(observe_batch, 'run_isolated', execute), \
             patch.object(observe_batch, 'persist_batch'), patch.object(passes.check_reuse, 'load', return_value={'checks': {}}), \
             patch.dict(os.environ, DEX_FULL='', EVEOS_REQUIRE_FRESH_SMOKES='', DEX_OBSERVE='1', EVEOS_SMOKE_JOBS='1',
                        EVEOS_TIMED_CHILD_REPORT_DIR=str(self.root/'nested')), contextlib.redirect_stdout(io.StringIO()) as out:
            (self.root / 'tools/dex').mkdir(parents=True)
            (self.root / 'tools/dex/check_reuse.py').touch()
            self.assertEqual(pub.run_profile_leaves(list(table), affected=True), 0)
            self.assertEqual(ordered[0], 'guard')
            self.assertCountEqual(ordered[1:], ['tools/smoke/category_action_workspace_scope_smoke.js', 'future.js'])
            self.assertEqual(decide.call_count, 1)
            self.assertEqual(decide.call_args.args[1][-1], 'tools/smoke/api_cache_ttl_smoke.js')
            self.assertIn('reused=1 ran=2', out.getvalue())
            report = json.loads(next((self.root/'nested').glob('smoke-profile-deep-*.json')).read_text())
            self.assertEqual([r['id'] for r in report['results'] if r['execution'] == 'reused'], ['smoke:fixture'])
            self.assertEqual(len(report['results']), 4)
            ordered.clear()
            decide.return_value = (False, 0, ['changed'])
            self.assertEqual(pub.run_profile_leaves(list(table), affected=True), 0)
            self.assertIn('tools/smoke/api_cache_ttl_smoke.js', ordered)
            ordered.clear()
            decide.reset_mock()
            self.assertEqual(pub.run_profile_leaves(list(table), affected=True, fresh=True), 0)
            decide.assert_not_called()
            self.assertEqual(len(ordered), 4)
            ordered.clear()
            fail = 4
            with patch.object(passes.check_reuse, 'mark_unstable') as invalid, contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(pub.run_profile_leaves(list(table), affected=True), 4)
                invalid.assert_called_once_with(self.root, ['node', 'tools/smoke/api_cache_ttl_smoke.js'], 4)
            ordered.clear()
            first.side_effect = None
            first.return_value = 9
            self.assertEqual(pub.run_profile_leaves(list(table), affected=True), 9)
            self.assertEqual(ordered, [])

    def test_named_discovery_preserves_native_empty_git_values_between_tests(self):
        # A child owns the destructive mock. Never clear the qualification process environment.
        fixture = """
import os, subprocess, unittest
from unittest.mock import patch
class Native(unittest.TestCase):
    def test_a(self):
        with patch.dict(os.environ, NODE_PATH='fixture'):
            self.assertEqual(os.environ['NODE_PATH'], 'fixture')
    def test_b(self):
        p = subprocess.run(['git', 'config', '--get', 'dex.empty'], capture_output=True)
        self.assertEqual((p.returncode, p.stdout.strip()), (0, b''))
"""
        env = dict(os.environ)
        index = int(env.get('GIT_CONFIG_COUNT', 0))
        env.update({'GIT_CONFIG_COUNT': str(index+1), f'GIT_CONFIG_KEY_{index}': 'dex.empty',
                    f'GIT_CONFIG_VALUE_{index}': ''})
        self._named_probe({'test_native': fixture}, env, 2)

    def test_isolated_git_modules_run_once_and_fail_closed(self):
        fixture = """
import os, pathlib, time, unittest
class History(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with pathlib.Path(__name__).open('x') as f: f.write(str(os.getpid()))
    def test_a(self):
        if __name__ == 'test_serial':
            end = time.monotonic() + 10
            while not pathlib.Path('test_ledger').exists() and time.monotonic() < end:
                time.sleep(0.02)
            self.assertTrue(pathlib.Path('test_ledger').exists())
        self.assertFalse(os.getenv('FIXTURE_FAIL') and __name__ == 'test_ledger')
    @unittest.skip('fixture')
    def test_b(self): pass
    @unittest.expectedFailure
    def test_c(self): self.fail()
"""
        sources = dict.fromkeys(('test_ledger', 'test_dex', 'test_serial'), fixture)
        self._named_probe(sources, dict(os.environ), 9)
        self.assertNotEqual((self.root/'test_ledger').read_bytes(), (self.root/'test_serial').read_bytes())
        for name in sources:
            (self.root/name).unlink()
        self._named_probe(sources, dict(os.environ, FIXTURE_FAIL='1'), 9, failure=True)

    def _named_probe(self, sources, env, total, failure=False):
        here = Path(__file__).resolve().parent
        for name, source in sources.items():
            (self.root/f'{name}.py').write_text(source)
        runner = self.root/'probe.py'
        runner.write_text(f"""
import pathlib, sys, unittest
sys.path.extend([{str(here)!r}, {str(here.parent/'dex')!r}])
from eveos_named_unittest import _optional_runner
if __name__ == '__main__':
    suite = unittest.defaultTestLoader.discover('.')
    result = _optional_runner(pathlib.Path('.'), workers=2)(verbosity=0).run(suite)
    sys.exit(not result.wasSuccessful())
""")
        artifact = self.root/'dex-named-unittest-outcomes.json'
        artifact.unlink(missing_ok=True)
        p = subprocess.run([sys.executable, '-B', runner.name], cwd=self.root, env=env,
                           capture_output=True, text=True, timeout=45)
        self.assertEqual(p.returncode, int(failure), p.stderr[-1500:])
        self.assertEqual(p.stderr.count(f'Ran {total} tests in '), 1, p.stderr[-1500:])
        if failure:
            self.assertIn('test_ledger.History.test_a', p.stderr)
            self.assertFalse(artifact.exists())
        else:
            data = json.loads(artifact.read_bytes())
            self.assertEqual(data['testsRun'], total)
            if 'test_ledger' in sources:
                self.assertEqual(data['outcomes'], {f'{name}.History.test_{suffix}': status
                    for name in sources for suffix, status in
                    [('a','PASS'), ('b','SKIPPED'), ('c','EXPECTED_FAILURE')]})

    def test_native_git_scope_preserves_other_gates_and_explicit_environment(self):
        from eveos_qualification_session import dex_git_runner
        original = dict(label='dex-contracts', argv=[sys.executable, '-B', 'fixture'])
        def take(spec, evidence):
            return spec
        with patch('eveos_qualification_session.native_git_path', return_value='verified') as resolve:
            for change in (dict(label='fast'), dict(observeEnvironment={'PATH':'explicit'})):
                entry = {**original, **change}
                self.assertIs(dex_git_runner(take, entry, self.root), entry)
            resolve.assert_not_called()
            actual = dex_git_runner(take, original, self.root)
            self.assertEqual(actual, {**original, 'observeEnvironment': {'PATH':'verified'}})
            self.assertNotIn('observeEnvironment', original)
            resolve.return_value = None
            self.assertIs(dex_git_runner(take, original, self.root), original)

    @unittest.skipUnless(os.name=='nt', 'Windows Git launcher')
    def test_native_git_requires_matching_build_and_no_exec_override(self):
        from eveos_qualification_session import native_git_path
        with patch.dict(os.environ, GIT_EXEC_PATH='custom'):
            self.assertIsNone(native_git_path())
        with patch('eveos_qualification_session.subprocess.check_output', side_effect=OSError('unavailable')):
            self.assertIsNone(native_git_path())

    def setUp(self):
        # On Windows, clearing and repopulating the process environment drops empty Git config values.
        # Keep nested patch.dict scopes on a private mapping so later Git fixtures inherit the original.
        self.enterContext(patch.object(os, 'environ', os.environ.copy()))
        os.environ.pop('DEX_FULL', None)  # Explicit full-mode checks set it below.
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        _git(self.root, 'init', '-q')
        (self.root / 'fixture.txt').write_text('ok\n')
        (self.root / 'gate.py').write_text('assert open("fixture.txt").read() == "ok\\n"\n')
        (self.root / '.gitignore').write_text('/data/runtime/\n__pycache__/\n')
        _git(self.root, 'add', '.')
        _git(self.root, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
             '-c', 'commit.gpgsign=false', 'commit', '-qm', 'fixture')
        self.calls = 0
        self.spec = dict(label='sample', argv=[sys.executable, 'gate.py'], category='pure', resources=[], dependsOn=[])

    def runner(self, spec, evidence, **_):
        self.calls += 1
        code = subprocess.run(spec['argv'], cwd=self.root,
                              env={**os.environ, **spec.get('observeEnvironment', {})}).returncode
        return dict(gate=spec['label'], status='PASS' if code == 0 else 'FAIL', exitCode=code, seconds=1,
                    execution='executed', log='sample.log')

    def gate(self):
        with patch.object(passes, 'ROOT', self.root):
            return passes.run(self.runner, self.spec, self.root)

    def test_native_observations_merged_once_without_replaying_the_test(self):
        with patch.object(passes.observe, 'merge', return_value=dict(newlyObserved=3)) as merge:
            executed = self.gate()
            self.assertEqual(executed['newlyObserved'], 3)
            self.assertIn('gate.py', merge.call_args.args[3])
            self.assertEqual(self.gate()['execution'], 'reused')
            self.assertEqual((merge.call_count, self.calls), (1, 1))
            (self.root / 'fixture.txt').write_text('changed')
            self.assertEqual(self.gate()['status'], 'FAIL')
            self.assertEqual(merge.call_count, 1)

    def test_affected_native_capture_inherits_selection_and_never_claims_a_reuse(self):
        entry = 'fixture.js'
        (self.root/entry).write_text('if (1) process.exitCode=0;')
        _git(self.root, 'add', entry)
        _git(self.root, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
             '-c', 'commit.gpgsign=false', 'commit', '-qm', 'node fixture')
        spec = {**self.spec, 'argv':['node', entry]}
        fixture = [dict(label='sample', entry=entry)]
        self.enterContext(patch.dict(os.environ, DEX_TEST_PARSER='fixture-acorn'))
        self.enterContext(patch('js_measurement.verified_flow_parser', return_value='fixture-acorn'))
        with patch('eveos_qualification_manifest.DEVELOPMENT_ASSERTION_LEAVES', fixture), patch.object(
                passes, 'ROOT', self.root), patch.object(
                passes.observe, 'merge', return_value=dict(newlyObserved=2)) as merge:
            # Publication observes this suite itself. Exercise a clean fixture and
            # both inherited collector guards independently on the private mapping.
            with patch.dict(os.environ, NODE_OPTIONS='', NODE_V8_COVERAGE=''):
                actual = passes.affected(self.runner, spec, self.root)
                self.assertEqual((actual['status'], actual['newlyObserved']), ('PASS', 2))
                self.assertTrue(merge.call_args.args[4][entry])
                for changed in (dict(label='other'), dict(ownedBrowser=True), dict(argv=['node', entry, 'extra'])):
                    self.assertNotIn('newlyObserved', passes.affected(self.runner, {**spec, **changed}, self.root))
                for key in ('NODE_OPTIONS', 'NODE_V8_COVERAGE'):
                    with patch.dict(os.environ, {key:'outer-owner'}), patch.object(
                            passes.observe, 'observation_env', side_effect=AssertionError('nested capture')):
                        self.assertIs(passes.affected(lambda item, _: item, spec, self.root), spec)
            self.assertEqual((merge.call_count, self.calls), (1, 4))

    def test_unchanged_pass_carries_changed_read_reruns_and_failures_never_carry(self):
        self.assertEqual(self.gate()['execution'], 'executed')
        carried = self.gate()
        self.assertEqual((carried['execution'], carried['status'], self.calls), ('reused', 'PASS', 1))
        (self.root / 'fixture.txt').write_text('changed\n')
        self.assertEqual(self.gate()['status'], 'FAIL')
        self.assertEqual(self.gate()['execution'], 'executed', 'a failure never carries')
        self.assertEqual(self.calls, 3)

    def test_unavailable_source_witness_never_carries(self):
        with patch.object(passes.check_reuse, 'source_witness', return_value=None):
            self.assertEqual(self.gate()['status'], 'PASS')
            self.assertEqual(self.gate()['execution'], 'executed')
        self.assertEqual(self.calls, 2)

    def ignored_gate(self, body):
        with (self.root / '.gitignore').open('a') as patterns:
            patterns.write('/fixture.local\n')
        (self.root / 'fixture.local').write_text('ok')
        (self.root / 'gate.py').write_text(body)
        _git(self.root, 'add', '.')
        _git(self.root, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
             '-c', 'commit.gpgsign=false', 'commit', '-qm', 'ignored fixture')

    def test_verify_ignored_input_self_change_preserves_real_exit(self):
        self.ignored_gate('from pathlib import Path\np=Path("fixture.local")\n'
                          'assert p.read_text()=="ok"\np.write_text("bad")\n')
        first = self.gate()
        self.assertEqual((first['status'], first['execution']), ('PASS', 'executed'))
        self.assertIn('candidate footprint only', first['cacheDecision'])
        self.assertEqual(self.gate()['status'], 'FAIL')
        self.assertEqual(self.calls, 2)

    def test_verify_stable_ignored_input_carries_after_witnessed_run(self):
        self.ignored_gate('assert open("fixture.local").read()=="ok"\n')
        self.assertIn('candidate footprint only', self.gate()['cacheDecision'])
        self.assertEqual(self.gate()['execution'], 'executed')
        self.assertEqual(self.gate()['execution'], 'reused')
        self.assertEqual(self.calls, 2)

    def test_registered_port_override_invalidates_suite_and_case_carry(self):
        for rel in ('server_modules/eveos_ports.py', 'config/eveos-ports.json'):
            target = self.root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(passes.ROOT / rel, target)
        key = 'BOOKMARK_INTEL_PORT'
        default = json.loads((self.root / 'config/eveos-ports.json').read_bytes())['ports'][key]['port']
        override = str(19077 if default != 19077 else 19078)
        (self.root / 'gate.py').write_text('from server_modules.eveos_ports import service_port, registered_port\n'
                                            f'assert service_port({key!r}) == registered_port({key!r})\n')
        _git(self.root, 'add', '.')
        _git(self.root, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
             '-c', 'commit.gpgsign=false', 'commit', '-qm', 'canonical port contract')
        with patch.dict(os.environ):
            os.environ.pop(key, None)
            self.assertEqual(self.gate()['status'], 'PASS')
            self.assertEqual(self.gate()['execution'], 'reused')
            with patch.dict(os.environ, {'UNRELATED_PORT_FIXTURE_SETTING': 'changed'}):
                self.assertEqual(self.gate()['execution'], 'reused')
            argv = self.spec['argv']
            reuse = passes.check_reuse
            reuse.record_cases(self.root, argv, {'case': dict(files=['gate.py'], reads=[], outcome='pass')},
                               source_stable=True)
            self.assertEqual(reuse.case_carry(self.root, argv), ['case'])
            original = reuse.entry(self.root, argv)
            original['context'].pop('portOverrides')
            reuse.update_checks(self.root, {' '.join(argv): original})
            self.assertEqual(self.gate()['execution'], 'executed')
            with patch.dict(os.environ, {key: ''}):
                self.assertEqual(reuse.case_carry(self.root, argv), [])
                self.assertEqual(self.gate()['execution'], 'executed')
                self.assertEqual(self.gate()['execution'], 'reused')
            with patch.dict(os.environ, {key: override}):
                self.assertEqual(reuse.case_carry(self.root, argv), [])
                failed = self.gate()
                self.assertEqual((failed['status'], failed['execution']), ('FAIL', 'executed'))
            self.assertEqual(self.gate()['status'], 'PASS')
            self.assertEqual(self.gate()['execution'], 'reused')
            registry = self.root / 'config/eveos-ports.json'
            payload = json.loads(registry.read_bytes())
            payload['ports']['NEW_FIXTURE_PORT'] = {'port': 19079, 'service': 'test fixture'}
            registry.write_text(json.dumps(payload))
            self.assertIn('NEW_FIXTURE_PORT', reuse.context(self.root, argv)['portOverrides'])
            self.assertEqual(self.gate()['execution'], 'executed')
            with patch.dict(os.environ, {'NEW_FIXTURE_PORT': '19080'}):
                self.assertEqual(self.gate()['execution'], 'executed')
                self.assertEqual(self.gate()['execution'], 'reused')
            registry.unlink()
            self.assertIsNone(reuse.context(self.root, argv)['portOverrides'])
            self.assertFalse(reuse.decide(self.root, argv)[0])
            self.assertEqual(reuse.case_carry(self.root, argv), [])

    def test_full_recheck_and_fresh_disable_carrying(self):
        for profile in ('verify', 'fast', 'integration', 'nexus'):
            self.assertTrue(passes.enabled(profile, False))
            self.assertFalse(passes.enabled(profile, True))
        self.assertFalse(passes.enabled('release', False))
        self.assertFalse(passes.enabled('affected', False))
        with patch.dict(os.environ, DEX_FULL='1'):
            self.assertFalse(passes.enabled('verify', False))
            self.assertFalse(passes.enabled('nexus', False))


class GuardrailsExpansionContractTests(unittest.TestCase):
    """Isolated from DexGatePassesTests so dir:tests changes never re-run the 14 heavy subprocess pass tests."""
    setUp, tearDown = DexGatePassesTests.setUp, DexGatePassesTests.tearDown

    def test_guardrails_reuse_and_killed_fixture_isolation_stay_locked(self):
        import eveos_publication_scope as pub
        expanded = pub.expand_guardrail_commands(['test:guardrails'])
        labels = [label for label, _ in expanded]
        self.assertGreaterEqual(len(expanded), 30)
        self.assertNotIn('test:guardrails', labels)
        self.assertNotIn('test:guardrails:shared', labels)
        self.assertIn('smoke:timed-qualification-contract', labels)
        for cls in ('TimedQualificationTests', 'TimedExecutionEvidenceTests',
                    'DexGatePassesTests', 'GuardrailsExpansionContractTests'):
            self.assertIn(f'smoke:timed-qualification-contract:{cls}', labels)
        # Direct leaf unwrapping eliminates npm.cmd spawn overhead and splits && chains cleanly.
        self.assertTrue(all(argv[0] in ('node', 'python') for _, argv in expanded))
        self.assertIsNone(pub._direct_parts('node a.js | grep ok'))
        self.assertIsNone(pub._direct_parts('FOO=1 node a.js'))
        self.assertIsNone(pub._direct_parts('node tools/smoke/*.js'))
        self.assertEqual(pub._direct_parts('python3 -B a.py && node b.js'),
                         [('argv', ['python', '-B', 'a.py']), ('argv', ['node', 'b.js'])])
        self.assertEqual(pub._direct_parts('node --test "tests/*_contracts.test.cjs"'),
                         [('argv', ['node', '--test', 'tests/*_contracts.test.cjs'])])
        with patch.dict(os.environ, {}, clear=False):
            for key in ('DEX_FULL', 'EVEOS_PUSH_FULL_GUARDRAILS', 'DEX_OBSERVE'):
                os.environ.pop(key, None)
            self.assertTrue(pub._can_reuse(False))
            self.assertFalse(pub._can_reuse(True))
            for key, val in (('DEX_FULL', '1'), ('EVEOS_PUSH_FULL_GUARDRAILS', '1'), ('DEX_OBSERVE', '0')):
                with patch.dict(os.environ, {key: val}):
                    self.assertFalse(pub._can_reuse(False))
        runner_src = (passes.ROOT / 'tools/smoke/eveos_profile_runner.mjs').read_text(encoding='utf-8')
        self.assertIn("eveos_publication_scope.py', '--guardrails'", runner_src)
        ev_src = (passes.ROOT / 'tools/qualification/eveos_timed_qualification_evidence_tests.py').read_text(encoding='utf-8')
        self.assertIn("slow=runner.gate('slow-fixture',[sys.executable,'-I','-c'", ev_src)
        # Verify gate #1 (guardrails) routes through eveos_publication_scope.py --guardrails by default in verify/nexus.
        seen_argv = []
        def fake_runner(spec, _evidence, **_):
            seen_argv.append(spec['argv'])
            log = self.root / 'guardrails.log'
            log.write_text('DEX_REUSED guardrails (36/36 checks unchanged)\n', encoding='utf-8')
            return dict(gate='guardrails', status='PASS', exitCode=0, seconds=1, execution='executed', log='guardrails.log')
        (self.root / 'tools/qualification').mkdir(parents=True, exist_ok=True)
        (self.root / 'tools/qualification/eveos_publication_scope.py').write_text('# stub\n', encoding='utf-8')
        with patch.object(passes, 'ROOT', self.root):
            res = passes.run(fake_runner, dict(label='guardrails', argv=['npm.cmd', 'run', '--silent', 'test:guardrails'],
                                               category='build-dependent', resources=['build-output'], dependsOn=[]), self.root)
        self.assertEqual(res['execution'], 'reused')
        self.assertTrue(any('eveos_publication_scope.py' in str(a) for a in seen_argv[0]))
        self.assertIn('--guardrails', seen_argv[0])
        # LPT scheduling places known slowest guardrails ahead of sub-second checks on cold runs.
        self.assertGreater(pub._lpt_weight(('smoke:timed-qualification-contract#2', ['python']), {}),
                           pub._lpt_weight(('test:reporter-contract', ['python']), {}))
        # Deduplicated profile expansion avoids running duplicate nested scripts twice and isolates fixed-port leaves.
        dedup = pub.expand_guardrail_commands(['smoke:sidebar-structure-core', 'smoke:sidebar-structure-integrity'])
        self.assertEqual(len(dedup), len({tuple(a) for _, a in dedup}))
        self.assertFalse(pub.is_parallel_safe_leaf(['python', 'tools/smoke/eveos_service_reload_smoke.py']))
        self.assertTrue(pub.is_parallel_safe_leaf(['node', 'tools/smoke/duplicate_sensor_browser_smoke.js']))
        sys.path.insert(0, str(passes.ROOT / 'tools/dex'))
        import check_reuse
        self.assertIn('EVEOS_SMOKE_JOBS', check_reuse.PER_RUN_ENV)
        self.assertIn('DEX_SKIP_WHOLE_DECIDE', check_reuse.PER_RUN_ENV)


if __name__ == '__main__':
    unittest.main()
