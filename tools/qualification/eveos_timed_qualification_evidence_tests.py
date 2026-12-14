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


class TimedExecutionEvidenceTests(unittest.TestCase):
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
            with patch.dict(os.environ, {'EVEOS_REQUIRE_FRESH_SMOKES': ''}):
                os.environ.pop('EVEOS_TIMED_CHILD_REPORT_DIR', None)
                first = subprocess.check_output(argv, cwd=fixture, text=True)
                reused = subprocess.check_output(argv, cwd=fixture, text=True)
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

    def test_run_reports_the_same_prior_snapshot_used_for_estimation(self):
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            historical = root/'affected-past'/'report.json'
            historical.parent.mkdir()
            old = dict(profile='affected', status='PASS', startedAt='2026-12-01T00:00:00+00:00',
                       elapsedSeconds=10, gates=[dict(gate='fixture', seconds=7)])
            historical.write_text(json.dumps(old), encoding='utf-8')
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
            history.assert_called_once_with('affected',out)
            self.assertEqual((report['estimatedSeconds'], report['previousPassSeconds']), (10,10))
            self.assertEqual((report['status'], report['releaseEligible']), ('PASS',False))
            self.assertEqual(json.loads((out/'report.json').read_bytes()),report)

    def test_wall_limit_retains_pass_and_reports_owned_gate_without_verdict(self):
        with tempfile.TemporaryDirectory() as folder:
            root=pathlib.Path(folder); out=root/'sample'
            fast=runner.gate('fast-fixture',[sys.executable,'-c','import sys; sys.stdout.buffer.write(b"line\\r\\nraw\\rmarker\\n")'])
            slow=runner.gate('slow-fixture',[sys.executable,'-c','import time; time.sleep(20)'],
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

