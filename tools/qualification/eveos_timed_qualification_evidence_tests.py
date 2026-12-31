"""Hermetic checks of the timed runner's owned execution evidence."""
import contextlib
import hashlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import eveos_timed_qualification as runner
from eveos_affected_selection import WORLD_BOOK_CLIENT
from eveos_timed_qualification_execution import nested_reports
from eveos_dex_gate_passes_tests import DexGatePassesTests  # noqa: F401  (collected through the timed suite)


class TimedExecutionEvidenceTests(unittest.TestCase):
    def test_console_selection_is_exact_additive_and_deduplicated(self):
        prefs, control = ('server_modules/eveos_console_' + name + '.py' for name in ('prefs', 'control'))
        consumers = ['search-monitor-runtime-harness', 'local-moe', 'nexus-browser', 'watchfusion']
        for files, expected in [
            ([control], ['guardrails', 'control-plane', 'capability-surfaces']),
            ([prefs], ['guardrails', 'control-plane', *consumers]),
            ([control, prefs, 'unknown.js'], ['fast', 'control-plane', consumers[0]]),
            ([prefs, 'server_modules/eveos_console_prefs.py.bak'], ['deep']),
        ]:
            gates, _ = runner.affected_plan_for_files(files, 'fixture')
            self.assertEqual([g['label'] for g in gates], expected, files)
            self.assertTrue(all(g['dependsOn'] == expected[:1] for g in gates[1:]))
    def test_asset_version_selection_follows_only_clean_checkout_conversion(self):
        with tempfile.TemporaryDirectory(prefix='eveos-crlf-') as folder:
            root = pathlib.Path(folder).resolve()
            def git(*args):
                return subprocess.check_output(['git', '-c', 'core.hooksPath=.no-hooks',
                    '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', *args],
                    cwd=root, stderr=subprocess.PIPE)
            git('init')
            git('config', 'core.autocrlf', 'false')
            files = {'EveOS.html': b'<script src="js/boot.js?v=deadbeef1234"></script>\n',
                     'js/config/manifest/scripts.parts/01-ui.js': b'  "js/boot.js?v=deadbeef1234",\n'}
            def commit(version):
                for name, row in files.items():
                    path = root/name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(row.replace(b'deadbeef1234', version) + b'\n')
                git('add', '.')
                git('commit', '-qm', version.decode())
            commit(b'deadbeef1234')
            commit(b'cafe12345678')
            def synced():
                return runner.synchronized_asset_references('HEAD^', list(files), root)
            self.assertEqual(synced(), set(files))
            git('config', 'core.autocrlf', 'true')
            for name in files:
                path = root/name
                path.write_bytes(path.read_bytes().replace(b'\n', b'\r\n'))
            git('diff', '--quiet')
            self.assertEqual(synced(), set(files))
            self.assertFalse(runner.synchronized_asset_references('HEAD', list(files), root))
            html = root/'EveOS.html'
            original = html.read_bytes()
            for change in (original.replace(b'boot.js', b'next.js'), original.replace(b'\r\n', b'\n', 1)):
                html.write_bytes(change)
                self.assertNotIn('EveOS.html', synced())
            html.write_bytes(original)
            git('config', 'core.autocrlf', 'false')
            self.assertFalse(synced())

    def test_profile_timing_publishes_only_attempted_commands(self):
        with tempfile.TemporaryDirectory(prefix='eveos-profile-evidence-') as folder:
            self._check_profile_child_timing(pathlib.Path(folder))

    def _check_profile_child_timing(self, evidence):
        fixture = evidence/'profile-fixture'
        script = 'tools/smoke/eveos_profile_runner.mjs'
        for relative in (script, 'tools/smoke/helpers/quiet_child_suite.js'):
            dest = fixture/relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(runner.ROOT/relative, dest)
        timed = fixture/runner.EVIDENCE.relative_to(runner.ROOT)/'synthetic'
        timed.mkdir(parents=True)
        argv = ['node', script, '--scoped', '--profile', 'fast']
        listed = subprocess.check_output([*argv, '--list-scripts'], cwd=fixture)
        names = json.loads(listed)
        assert len(names) == 8 and names[2] == 'smoke:capability-surfaces:release'
        scripts = dict.fromkeys(names, 'echo profile-capture-sentinel')
        with patch('eveos_timed_qualification_execution.ROOT', fixture):
            for failed in (False, True):
                if failed:
                    scripts[names[1]] = 'exit 7'
                (fixture/'package.json').write_text(json.dumps({'scripts': scripts}), encoding='utf-8')
                spec = runner.gate(f'profile-{str(failed).lower()}', argv)
                with contextlib.redirect_stdout(io.StringIO()):
                    row = runner.run_gate(spec, timed, registry=runner.ProcessRegistry(), heartbeat=120, quiet=True)
                assert row['status'] == ('FAIL' if failed else 'PASS')
                report, = row['nestedReports']
                assert report['name'] == 'smoke-profile-fast'
                assert [r['id'] for r in report['results']] == (names[:2] if failed else names)
                assert [r['exitCode'] for r in report['results']] == ([0, 7] if failed else [0]*8)
                assert all(set(r) == {'id', 'runtime', 'exitCode', 'seconds'} for r in report['results'])
                sidecar = fixture/report['path']
                raw = sidecar.read_bytes()
                self.assertEqual((report['bytes'], report['sha256']), (len(raw), hashlib.sha256(raw).hexdigest()))
                sidecar.write_bytes(raw + b'\n')
                reread, = nested_reports(sidecar.parent)
                self.assertEqual(reread['results'], report['results'])
                self.assertEqual(reread['bytes'], report['bytes'] + 1)
                self.assertNotEqual(reread['sha256'], report['sha256'])
                if not failed:
                    log = (fixture/row['log']).read_text(encoding='utf-8')
                    assert log.strip() == 'EVEOS SMOKE: PASS 8 | FAIL 0 | PROFILE fast'

    def test_timed_fresh_fast_runs_children_even_with_a_matching_cache(self):
        with tempfile.TemporaryDirectory(prefix='eveos-fresh-fast-') as folder:
            fixture = pathlib.Path(folder)
            script = 'tools/smoke/eveos_profile_runner.mjs'
            for relative in (script, 'tools/smoke/helpers/quiet_child_suite.js'):
                dest = fixture/relative
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(runner.ROOT/relative, dest)
            argv = ['node', script, '--profile', 'fast', '--reuse-pass']
            names = json.loads(subprocess.check_output([*argv, '--list-scripts'], cwd=fixture))
            self.assertEqual(names[2], 'smoke:capability-surfaces')
            self.assertEqual(len(names), 8)
            scripts = dict.fromkeys(names, 'echo profile-freshness-control')
            scripts['test:smoke'] = 'node tools/smoke/eveos_profile_runner.mjs --profile fast --reuse-pass'
            (fixture/'package.json').write_text(json.dumps({'scripts': scripts}), encoding='utf-8')
            evidence = fixture/runner.EVIDENCE.relative_to(runner.ROOT)
            # Clearing os.environ on Windows loses empty Git config values in later children.
            with patch.object(os, 'environ', {**os.environ, 'EVEOS_REQUIRE_FRESH_SMOKES': ''}):
                os.environ.pop('EVEOS_TIMED_CHILD_REPORT_DIR', None)
                first = subprocess.check_output(argv, cwd=fixture, text=True, env=os.environ)
                reused = subprocess.check_output(argv, cwd=fixture, text=True, env=os.environ)
                self.assertIn('EVEOS SMOKE: PASS 8', first)
                self.assertIn('EVEOS SMOKE: REUSED PASS 8', reused)
                with patch.object(runner, 'ROOT', fixture), patch.object(runner, 'EVIDENCE', evidence), patch(
                        'eveos_timed_qualification_execution.ROOT', fixture), patch.object(
                        runner, 'source_fingerprint', return_value=('fixture', {})):
                    with contextlib.redirect_stdout(io.StringIO()):
                        report = runner.run('fast', evidence/'synthetic', jobs=1, fresh=True)
            self.assertEqual((report['profile'], report['status'], report['releaseEligible']), ('fast', 'PASS', False))
            row, = report['gates']
            self.assertEqual((row['status'], row['execution']), ('PASS', 'executed'))
            log = (fixture/row['log']).read_text(encoding='utf-8')
            self.assertEqual(log.strip(), 'EVEOS SMOKE: PASS 8 | FAIL 0 | PROFILE fast')
            report, = row['nestedReports']
            self.assertEqual(report['name'], 'smoke-profile-fast')
            self.assertEqual([(r['id'], r['exitCode']) for r in report['results']], [(name, 0) for name in names])
            self.assertTrue(all(set(r) == {'id', 'runtime', 'exitCode', 'seconds'} for r in report['results']))

    def test_event_bus_case_receipts_are_owned_and_prospective(self):
        # Run the real smoke and timed collector against a synthetic Playwright API.
        # No browser, application assets, server or network are involved.
        from eveos_timed_qualification_execution import ProcessRegistry, run_gate
        with tempfile.TemporaryDirectory(prefix='eveos-event-bus-evidence-') as folder:
            fixture = pathlib.Path(folder)
            script = 'tools/smoke/scraper_event_bus_boot_browser_smoke.mjs'
            for relative in (script, 'tools/smoke/helpers/quiet_child_suite.js'):
                dest = fixture/relative
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(runner.ROOT/relative, dest)
            for relative in ('core/global-fix-components/core.js', 'core/emergency-fallbacks/components/ef-core.js',
                             'discovery/wikipedia-internal/wd-core.js', 'utils/event-bus.js'):
                dest = fixture/'js/modules/features/scraper'/relative
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text('// synthetic input', encoding='utf-8')
            fake = fixture/'node_modules/playwright'
            fake.mkdir(parents=True)
            (fake/'package.json').write_text('{"type":"module","exports":"./index.mjs"}', encoding='utf-8')
            (fake/'index.mjs').write_text('''
export const chromium = { async launch() {
    const mode = process.env.EVEOS_SYNTHETIC_EVENT_BUS;
    if (mode === 'abort') process.exit(9);
    if (mode === 'launch-failure') throw new Error('synthetic launch failure');
    let count = 0;
    return {
        async newContext() {
            const caseIndex = ++count;
            const page = { on() {}, async goto() {}, async addScriptTag() {}, isClosed() { return false; },
                async screenshot() {}, async content() { return 'synthetic'; },
                async evaluate(fn) {
                    if (!fn.toString().includes('return { received:')) return;
                    const bad = mode === 'partial' && caseIndex === 2;
                    return { received: bad ? ['before-load'] : ['before-load','after-load','canonical-alias'], methods: true };
                }
            };
            return { async route() {}, async newPage() { return page; }, async close() {} };
        },
        async close() { if (mode === 'close-failure') throw new Error('synthetic close failure'); }
    };
}};
''', encoding='utf-8')
            timed = fixture/'data/runtime/smoke-results/timed-qualification'
            legacy = fixture/'data/runtime/smoke-results/scraper-event-bus-boot/result.json'
            snapshots = []
            for mode, code, status, fallbacks, active in (
                    ('pass', 0, 'PASS', ['normal','emergency'], None),
                    ('partial', 1, 'FAIL', ['normal'], 'emergency'),
                    ('launch-failure', 1, 'FAIL', [], None),
                    ('close-failure', 1, 'FAIL', ['normal','emergency'], None),
                    ('abort', 9, None, [], None)):
                owned = timed/mode
                owned.mkdir(parents=True)
                with patch.object(os, 'environ', {**os.environ, 'EVEOS_SYNTHETIC_EVENT_BUS':mode}), patch(
                        'eveos_timed_qualification_execution.ROOT', fixture), contextlib.redirect_stdout(io.StringIO()):
                    gate = run_gate(dict(label='fast', argv=['node',script]), owned, registry=ProcessRegistry(), quiet=True)
                self.assertEqual(gate['exitCode'], code)
                self.assertEqual(gate['nestedReports'], [])
                if status is None:
                    self.assertNotIn('nestedCaseReports', gate)
                    self.assertTrue(legacy.is_file())  # A stale standalone result is never evidence.
                    continue
                report, = gate['nestedCaseReports']
                self.assertEqual((report['status'], report['ok'], report['activeFallback']), (status,status=='PASS',active))
                self.assertEqual([row['fallback'] for row in report['cases']], fallbacks)
                sidecar = fixture/report['path']
                self.assertEqual(sidecar.parent, owned/'fast.child-reports')
                raw = sidecar.read_bytes()
                self.assertEqual((report['bytes'], report['sha256']), (len(raw), hashlib.sha256(raw).hexdigest()))
                snapshots.append((sidecar, raw))
            for sidecar, raw in snapshots:
                self.assertEqual(sidecar.read_bytes(), raw)
            env = dict(os.environ, EVEOS_SYNTHETIC_EVENT_BUS='pass')
            env.pop('EVEOS_TIMED_CHILD_REPORT_DIR', None)
            original_files = set(timed.rglob('*.json'))
            standalone = subprocess.run(['node',script], cwd=fixture, env=env, capture_output=True)
            self.assertEqual(standalone.returncode, 0)
            self.assertEqual(set(timed.rglob('*.json')), original_files)
            self.assertEqual(set(json.loads(legacy.read_bytes())), {'ok','cases'})
            env['EVEOS_TIMED_CHILD_REPORT_DIR'] = str(fixture/'invalid-destination')
            denied = subprocess.run(['node',script], cwd=fixture, env=env, capture_output=True)
            self.assertEqual(denied.returncode, 0)
            self.assertIn(b'Timed child report unavailable', denied.stderr)
            self.assertFalse((fixture/'invalid-destination').exists())

    def test_event_bus_case_receipts_reject_invented_or_incomplete_passes(self):
        with tempfile.TemporaryDirectory(prefix='eveos-event-bus-invalid-') as folder:
            root = pathlib.Path(folder)
            owned = root/'data/runtime/smoke-results/timed-qualification/synthetic/fast.child-reports'
            owned.mkdir(parents=True)
            name = 'scraper-event-bus-boot'
            path = owned/(name+'-01234567-0123-4567-8123-0123456789ab.json')
            normal = dict(fallback='normal', preservedListeners=True, aliases=True, errors=0)
            emergency = dict(normal, fallback='emergency')
            good = dict(schema='eveos.scraper-event-bus-cases.v1', name=name, status='PASS', ok=True,
                        activeFallback=None, cases=[normal,emergency])
            partial = dict(good, status='INCOMPLETE', ok=False, cases=[normal], activeFallback='emergency')
            malformed = [dict(good,cases=[normal]), dict(good,cases=[emergency,normal]),
                         dict(good,cases=[normal,normal]), dict(good,cases=[dict(normal,errors=False),emergency]),
                         dict(good,cases=[dict(normal,aliases=False),emergency]), dict(good,activeFallback='emergency'),
                         dict(good,ok=False), dict(good,status='FAIL',ok=False), dict(good,name='other')]
            with patch('eveos_timed_qualification_execution.ROOT',root):
                for data in malformed:
                    path.write_text(json.dumps(data), encoding='utf-8')
                    cases = []
                    self.assertEqual(nested_reports(owned,case_reports=cases), [])
                    self.assertEqual(cases, [])
                path.write_text(json.dumps(partial), encoding='utf-8')
                cases = []
                self.assertEqual(nested_reports(owned,case_reports=cases), [])
                self.assertEqual([(r['status'],r['ok'],len(r['cases'])) for r in cases], [('INCOMPLETE',False,1)])
                path.rename(owned/'latest.json')
                cases = []
                self.assertEqual(nested_reports(owned,case_reports=cases), [])
                self.assertEqual(cases, [])
                path.write_text(json.dumps(good), encoding='utf-8')
                timing = dict(schema='eveos.quiet-child-suite.v1',name='profile',ok=True,totalSeconds=1,
                              results=[dict(id='smoke:regressions',seconds=1,exitCode=0)])
                (owned/'profile.json').write_text(json.dumps(timing),encoding='utf-8')
                reports = nested_reports(owned,case_reports=cases)
                self.assertEqual([r['results'] for r in reports], [timing['results']])
                self.assertEqual([r['cases'] for r in cases], [good['cases']])

    def test_retained_affected_pass_requires_execution_log_correspondence(self):
        with tempfile.TemporaryDirectory(prefix='eveos-pass-log-seal-') as folder:
            root=pathlib.Path(folder)
            entry=root/WORLD_BOOK_CLIENT
            entry.parent.mkdir(parents=True)
            entry.write_text('process.stdout.write("exact execution bytes\\n");', encoding='utf-8')
            sealed=b'exact execution bytes\n'
            digest=hashlib.sha256(sealed).hexdigest()
            execute=runner.run_gate
            label='world-book-client'
            cache=runner.AffectedPasses(root,root/'affected-passes')

            for state in ('stable','changed','missing'):
                with self.subTest(state=state):
                    evidence=root/f'affected-{state}'
                    gate=runner.gate(label,['node',WORLD_BOOK_CLIENT],category='pure')

                    def after_execution(*args,**kwargs):
                        result=execute(*args,**kwargs)
                        self.assertEqual(result['logSha256'],digest)
                        log=root/result['log']
                        if state=='changed':
                            log.write_bytes(b'other execution bytes\n')
                        elif state=='missing':
                            log.rename(evidence/'missing-from-original-path.log')
                        return result

                    with patch.object(runner,'ROOT',root), patch.object(runner,'EVIDENCE',root), patch(
                            'eveos_timed_qualification_execution.ROOT',root), patch.object(
                            runner,'gate_plan',return_value=([gate],{})), patch.object(
                            runner,'run_gate',side_effect=after_execution), patch.object(
                            runner,'source_fingerprint',return_value=('fixture',{})), patch.object(
                            runner.AffectedPasses,'witness',return_value=dict(key=state,paths=[])):
                        report=runner.run('affected',evidence,jobs=1,fresh=True)
                    result,=report['gates']
                    self.assertEqual(result['logSha256'],digest)
                    self.assertFalse(report['releaseEligible'])
                    receipt=evidence/f'{label}-evidence.json'
                    if state=='stable':
                        self.assertEqual((result['status'],report['status']),('PASS','PASS'))
                        self.assertTrue(receipt.is_file())
                        self.assertEqual(cache.lookup(gate,state)['logSha256'],digest)
                    else:
                        self.assertEqual((result['status'],report['status']),('HELD','FAIL'))
                        self.assertFalse(receipt.exists())
                        self.assertNotIn('sourceReceipt',result)
                        self.assertIsNone(cache.lookup(gate,state))

    def test_prior_timing_ignores_malformed_history(self):
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            good = dict(profile='affected', status='PASS', startedAt='2026-12-01T00:00:00+00:00',
                        elapsedSeconds=10, gates=[dict(gate='guardrails', seconds=7)])
            invalid = [[], None, dict(good, startedAt=123), dict(good, elapsedSeconds=float('inf')),
                       dict(good, gates=[None]), dict(good, gates=[dict(gate='guardrails', seconds=-1)]),
                       dict(good, startedAt='2026-12-02T00:00:00+00:00', elapsedSeconds=10**400),
                       dict(good, startedAt='2026-12-03T00:00:00+00:00',
                            gates=[dict(gate='guardrails', seconds=10**400)])]
            for i, value in enumerate([*invalid, good]):
                path = root/f'affected-{i}'/'report.json'
                path.parent.mkdir()
                path.write_text(json.dumps(value), encoding='utf-8')
            with patch.object(runner, 'EVIDENCE', root):
                self.assertEqual(runner.prior_report('affected', root/'new'), good)
                self.assertIsNone(runner.prior_report('affected', root/'new', gate_labels=['deep']))
                self.assertEqual(runner.prior_report('affected', root/'new', gate_labels=['guardrails']), good)
                self.assertIsNone(runner.prior_report('affected', root/'new', gate_labels=['guardrails'], jobs=1))

    def test_run_reports_the_same_prior_snapshot_used_for_estimation(self):
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            historical = root/'affected-past'/'report.json'
            historical.parent.mkdir()
            old = dict(profile='affected', status='PASS', startedAt='2026-12-01T00:00:00+00:00',
                       elapsedSeconds=10, workerLimit=1, gates=[dict(gate='fixture', seconds=7)])
            historical.write_text(json.dumps(old), encoding='utf-8')
            for name, changes in [
                ('deep', dict(gates=[dict(gate='deep', seconds=3500)], elapsedSeconds=3561)),
                ('workers', dict(workerLimit=2, elapsedSeconds=3)),
            ]:
                other = root/f'affected-{name}'/'report.json'
                other.parent.mkdir()
                other.write_text(json.dumps(dict(old, startedAt='2026-12-02T00:00:00+00:00',
                                                 **changes)), encoding='utf-8')
            gate = runner.gate('fixture', [sys.executable,'-c','print("qualified fixture")'])
            original_dag = runner.run_dag

            def change_history(*args, **kwargs):
                historical.write_text(json.dumps(dict(old, elapsedSeconds=99)), encoding='utf-8')
                self.assertEqual(kwargs['previous']['elapsedSeconds'], 10)
                return original_dag(*args, **kwargs)

            with patch.object(runner,'EVIDENCE',root), patch.object(runner,'ROOT',root), patch(
                    'eveos_timed_qualification_execution.ROOT',root), patch.object(
                    runner,'gate_plan',return_value=([gate],{})), patch.object(
                    runner,'run_dag',side_effect=change_history), patch.object(
                    runner,'prior_report',wraps=runner.prior_report) as history, patch.object(
                    runner,'source_fingerprint',return_value=('fixture',{})):
                out = root/'affected-new'
                report = runner.run('affected',out,jobs=1,fresh=True)
            history.assert_called_once_with('affected',out,gate_labels=['fixture'],jobs=1)
            self.assertEqual((report['estimatedSeconds'], report['previousPassSeconds']), (10,10))
            self.assertEqual((report['status'], report['releaseEligible']), ('PASS',False))
            self.assertEqual(json.loads((out/'report.json').read_bytes()),report)

    def test_wall_limit_retains_pass_and_reports_owned_gate_without_verdict(self):
        with tempfile.TemporaryDirectory() as folder:
            root=pathlib.Path(folder); out=root/'sample'
            fast=runner.gate('fast-fixture',[sys.executable,'-c','import sys; sys.stdout.buffer.write(b"line\\r\\nraw\\rmarker\\n")'])
            slow=runner.gate('slow-fixture',[sys.executable,'-I','-c','import time; time.sleep(20)'],
                             depends=('fast-fixture',))
            pending=runner.gate('pending-fixture',fast['argv'],depends=('slow-fixture',))
            with patch.object(runner,'EVIDENCE',root), patch.object(runner,'ROOT',root), patch(
                    'eveos_timed_qualification_execution.ROOT',root), patch.object(
                    runner,'gate_plan',side_effect=[([fast,slow,pending],{}),([fast],{})]), patch.object(
                    runner,'source_fingerprint',return_value=('fixture',{})):
                runner.run('affected',out,jobs=1,fresh=True,wall_limit=2)
                normal=runner.run('affected',root/'normal',jobs=1,fresh=True)
            self.assertEqual((normal['status'],normal.get('interruptionReason'),normal['gates'][0]['logSha256']),('PASS',None,hashlib.sha256(b'line\r\nraw\rmarker\n').hexdigest()))
            report=json.loads((out/'report.json').read_bytes())
            self.assertEqual((report['status'],report['interruptionReason'],report['releaseEligible']),('INTERRUPTED','WALL_LIMIT',False))
            self.assertEqual([(x['gate'],x['status']) for x in report['gates']],[('fast-fixture','PASS')])
            # A launched child need not produce stdout before its budget expires.
            self.assertEqual({x['gate']:x['reason'] for x in report['skippedChecks'] if x['reason'].startswith('wall budget expired')},
                             {'slow-fixture':'wall budget expired without a completed result',
                              'pending-fixture':'wall budget expired before scheduling'})

    def test_affected_preflight_binds_npm_python_and_refuses_bad_parser_before_any_gate(self):
        from eveos_qualification_session import preflight
        with patch.object(os, 'environ', dict(os.environ, PYTHONUTF8='0', PYTHON='wrong', EVEOS_PYTHON='wrong',
                                              DEX_TEST_PARSER=str(pathlib.Path(__file__).resolve()))):
            gates = runner.affected_plan_for_files(['tools/dex/ledger.py'], 'fixture')[0]
            with patch.object(runner, 'run_dag') as launch, self.assertRaisesRegex(ValueError, 'hash mismatch'):
                preflight(gates)
            launch.assert_not_called()
            self.assertEqual(os.environ['EVEOS_PYTHON'], sys.executable)
            self.assertEqual(os.environ['PYTHONUTF8'], '1')

    def test_scoped_qualification_cannot_replace_a_pending_owner_or_cross_checkout(self):
        from eveos_qualification_session import registration
        with tempfile.TemporaryDirectory() as folder, patch.object(os, 'environ', dict(os.environ)):
            root = pathlib.Path(folder).resolve()
            os.environ['NOVAWATCH_DATA_DIR'] = str(root/'watch')
            os.environ['EVEOS_NOVAWATCH_WORKTREE'] = str(root)
            material = dict(head='a'*40, tree='b'*40)
            evidence = root/'data/runtime/smoke-results/timed-qualification/affected-20261230T122000123456Z'
            evidence.mkdir(parents=True)
            with registration(root, evidence, material):
                request = root/'watch/qualification-wait.json'
                active = json.loads(request.read_bytes())
                self.assertEqual(active['pid'], os.getpid())
                self.assertNotIn('EVEOS_NOVAWATCH_WORKTREE', os.environ)
                with patch.dict(os.environ, EVEOS_NOVAWATCH_WORKTREE=str(root)):
                    with self.assertRaisesRegex(ValueError, 'unsettled'), registration(root, evidence, material):
                        self.fail('duplicate')
                self.assertEqual(json.loads(request.read_bytes()), active)
                (evidence/'report.json').write_bytes(b'{"status":"HELD"}')
            self.assertEqual(json.loads(request.read_bytes())['reportSha256'],
                             hashlib.sha256((evidence/'report.json').read_bytes()).hexdigest())
            os.environ['EVEOS_NOVAWATCH_WORKTREE'] = str(root.parent)
            with self.assertRaisesRegex(ValueError, 'worktree'), registration(root, evidence, material):
                self.fail('foreign root')

