"""Focused controls for qualifying the exact source, not just a passing child."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import eveos_timed_qualification_execution as execution
from eveos_qualification_manifest import seal_source_report, source_fingerprint


class SourceWitness(unittest.TestCase):
    def test_qualification_selector_and_asset_reader_require_both_gates(self):
        import eveos_timed_qualification as timed
        for path in ('tools/qualification/eveos_affected_selection.py','tools/dex/current_asset_audit.py'):
            with self.subTest(path=path):
                gates,meta=timed.affected_plan_for_files([path],'fixture')
                self.assertEqual([g['label'] for g in gates],['fast','dex-contracts'])
                self.assertEqual(gates[1]['dependsOn'],['fast'])
                self.assertEqual(meta['freshGateRequired'],'fast')

    def test_reviewed_advisory_only_qualification(self):
        import eveos_timed_qualification as timed
        paths = ['tools/dex/'+name+'.py' for name in (
            'find', 'leads', 'cell_report', 'test_find', 'test_find_operations',
            'test_leads_python_functions', 'test_cell_report')]
        cases = [([path], ['guardrails', 'dex-contracts']) for path in paths]
        cases += [(paths+['tools/dex/DISCOVERY.md'], ['guardrails', 'dex-contracts'])]
        cases += [([paths[0], path], ['fast', 'dex-contracts']) for path in (
            'tools/dex/new_edge.py', 'tools/dex/runtime_python_trace.py',
            'tools/dex/admission.py', 'tools/dex/ledger.py',
            'tools/qualification/eveos_affected_selection.py',
            'tools/WatchFusion/src/server/room-routes.js')]
        cases += [([paths[0], 'server/modules.py'], ['deep', 'dex-contracts']),
                  ([paths[0], 'js/modules/features/world-book/world-book.client.js'],
                   ['fast', 'dex-contracts', 'world-book-client']),
                  (['tools/dex/Find.py'], ['fast', 'dex-contracts'])]
        for files, labels in cases:
            with self.subTest(files=files):
                gates, meta = timed.affected_plan_for_files(files, 'fixture')
                self.assertEqual([g['label'] for g in gates], labels)
                self.assertEqual(meta['freshGateRequired'], labels[0])
                self.assertEqual(gates[1]['dependsOn'], [labels[0]])
                if labels[0] == 'guardrails':
                    self.assertEqual(meta['unclassifiedFiles'], [])
                    self.assertEqual(gates[0]['argv'][-1], 'test:guardrails:shared')

    def test_unconfirmed_termination_is_bounded_and_retains_pid(self):
        import eveos_timed_qualification_execution as execution
        child = Mock(pid=1029)
        child.poll.return_value = None
        child.wait.side_effect = subprocess.TimeoutExpired('owned', 1)
        registry = execution.ProcessRegistry()
        registry.add(child)
        with patch.object(execution.subprocess, 'run', side_effect=OSError('task termination failed')):
            self.assertEqual(registry.terminate_all(), [child.pid])
        self.assertTrue(registry.stopped)
        child.kill.assert_called_once_with()
        self.assertTrue(all(call.kwargs.get('timeout') for call in child.wait.call_args_list))

    def test_interrupted_gate_does_not_wait_forever_on_uncertain_process(self):
        import eveos_timed_qualification_execution as execution
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            proof = root/'data/runtime/smoke-results/timed-qualification/interrupt'
            proof.mkdir(parents=True)
            registry = execution.ProcessRegistry()
            child = Mock(pid=1029)
            child.poll.return_value = None
            child.wait.side_effect = AssertionError('unbounded wait')
            def stop(p):
                registry.stopped=True
            with patch.object(registry,'add',side_effect=stop), patch.object(execution.subprocess,'Popen',return_value=child):
                with patch.object(execution, 'ROOT', root):
                    result = execution.run_gate(dict(label='owned',argv=['node','local.js']), proof,
                                                registry=registry,quiet=True)
            self.assertEqual(result['status'],'INTERRUPTED')
            self.assertIsNone(result['exitCode'])
            child.wait.assert_not_called()

    def test_legacy_console_cannot_hide_the_failure_report(self):
        from io import BytesIO, TextIOWrapper
        from eveos_timed_qualification import say
        data = BytesIO()
        with TextIOWrapper(data, encoding='cp1252') as stream:
            with patch('sys.stdout', stream):
                say('fixture diagnostic', chr(0x2714))
            self.assertIn(rb'\u2714', data.getvalue())

    def test_native_gate_seals_only_its_child_and_log(self):
        from hashlib import sha256
        from shutil import copyfile
        import json
        import os
        import eveos_timed_qualification as timed

        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            smoke = root/'data/runtime/smoke-results'
            owned_run = smoke/'timed-qualification/affected-fixture'
            foreign = owned_run/'sibling.child-reports'
            foreign.mkdir(parents=True)
            (foreign/'foreign-00000000-0000-0000-0000-000000000000.json').write_text(
                json.dumps(dict(schema='eveos.quiet-child-suite.v1', name='foreign',
                                totalSeconds=0, results=[])), encoding='utf-8')
            legacy = smoke/'unrelated/latest.json'
            legacy.parent.mkdir()
            legacy.write_text(json.dumps(dict(schema='eveos.quiet-child-suite.v1',
                                              name='unrelated', totalSeconds=0, results=[])), encoding='utf-8')
            source = Path(__file__).resolve().parents[1]/'smoke/helpers/quiet_child_suite.js'
            helper = root/'publisher.js'
            copyfile(source, helper)
            script = (
                "require('./publisher.js').publishOwnedReport(process.cwd(),"
                "process.env.EVEOS_TIMED_CHILD_REPORT_DIR,'owned',"
                "{schema:'eveos.quiet-child-suite.v1',name:'owned',totalSeconds:0,results:[]});"
                "console.log('owned log');"
            )
            gate = timed.gate('focused', ['node', '-e', script], category='pure')
            with patch.object(execution, 'ROOT', root), patch.dict(
                    os.environ, {'EVEOS_TIMED_CHILD_REPORT_DIR': str(foreign),
                                 'EVEOS_EVENT_BUS_OWNED_RUN': 'foreign'}):
                result = timed.run_gate(gate, owned_run, registry=timed.ProcessRegistry(), quiet=True)
            self.assertEqual(result['status'], 'PASS')
            report, = result['nestedReports']
            self.assertEqual(report['name'], 'owned')
            receipt = root/report['path']
            self.assertEqual(receipt.parent, owned_run/'focused.child-reports')
            self.assertEqual(report['sha256'], sha256(receipt.read_bytes()).hexdigest())
            self.assertEqual(result['logSha256'], sha256((root/result['log']).read_bytes()).hexdigest())
            self.assertNotIn('ownedRun', json.loads(receipt.read_bytes()))
            self.assertEqual(len(list(foreign.iterdir())), 1)

    def test_ordinary_fast_profile_publishes_all_its_timed_rows(self):
        from shutil import copyfile
        import json
        import eveos_timed_qualification as timed

        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            source = Path(__file__).resolve().parents[1]/'smoke'
            smoke = root/'tools/smoke'
            (smoke/'helpers').mkdir(parents=True)
            for name in ('eveos_profile_runner.mjs', 'helpers/quiet_child_suite.js'):
                copyfile(source/name, smoke/name)
            argv = ['node', 'tools/smoke/eveos_profile_runner.mjs', '--profile', 'fast', '--scoped']
            scripts = json.loads(subprocess.check_output([*argv,'--list-scripts'], cwd=root))
            (root/'package.json').write_text(json.dumps({'scripts':{name:'node fixture.cjs' for name in scripts}}))
            (root/'fixture.cjs').write_text("console.log('timed-control');\n")
            start = root/'data/runtime/smoke-results/timed-qualification/affected-test'
            start.mkdir(parents=True)
            spec = timed.gate('fast', argv, category='pure')
            with patch.object(execution,'ROOT',root):
                result = timed.run_gate(spec,start,registry=timed.ProcessRegistry(),quiet=True,fresh_nested=True)
            self.assertEqual(result['status'],'PASS')
            receipt, = result['nestedReports']
            self.assertEqual(receipt['name'],'smoke-profile-fast')
            self.assertEqual([row['id'] for row in receipt['results']], scripts)
            self.assertTrue(all(row['seconds'] > 0 and row['exitCode']==0 for row in receipt['results']))
            self.assertAlmostEqual(receipt['totalSeconds'], sum(row['seconds'] for row in receipt['results']))

    def test_exact_tree_and_same_status_changed_bytes(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            def git(*args):
                return subprocess.check_output(['git', *args], cwd=root).decode().strip()
            git('init', '-q')
            p = root/'owner.py'
            p.write_text('value = 0\n', encoding='utf-8')
            git('add', 'owner.py')
            git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@invalid', 'commit', '-qm', 'fixture')
            config = {'manifestIdentity': 'manifest', 'coverageGraphIdentity': 'graph'}
            _, clean = source_fingerprint(config, root)
            self.assertEqual(clean['tree'], git('rev-parse', 'HEAD^{tree}'))
            self.assertEqual(clean['workingChanges'], {})
            p.write_text('value = 1\n', encoding='utf-8')
            first, before = source_fingerprint(config, root)
            p.write_text('value = 2\n', encoding='utf-8')
            second, after = source_fingerprint(config, root)
            self.assertEqual(before['status'], after['status'])
            self.assertNotEqual(first, second)

    def test_hold_and_do_not_retain_when_source_changed_or_unreadable(self):
        for final in [('different', {}), OSError('unavailable')]:
            with self.subTest(final=final):
                cache = Mock()
                child = {'gate': 'fixture', 'status': 'PASS', 'execution': 'executed'}
                report = {'status': 'PASS', 'releaseEligible': True,
                          'dependencyClosureComplete': True, 'gates': [child]}
                with patch('eveos_qualification_manifest.source_fingerprint', side_effect=[final]):
                    seal_source_report(report, 'start', Path('.'), cache, [{'label': 'fixture'}])
                self.assertEqual(report['status'], 'HELD')
                self.assertFalse(report['inputSourceStable'])
                self.assertFalse(report['releaseEligible'])
                self.assertFalse(report['dependencyClosureComplete'])
                cache.retain.assert_not_called()

    def test_affected_gate_does_not_publish_its_own_cache_receipt(self):
        from eveos_affected_passes import AffectedPasses
        cache = AffectedPasses(Path('.'), Path('unused'))
        cache.witness = Mock(return_value={'key':'stable-key','paths':[]})
        cache.lookup_evidence = Mock(return_value=(None, 'fixture miss'))
        cache.record = Mock()
        spec = {'label': 'fixture'}
        result = cache.run(Mock(return_value={'status': 'PASS', 'execution': 'executed'}), spec, Path('.'))
        self.assertEqual(result['inputFingerprint'], 'stable-key')
        cache.record.assert_not_called()
        cache.retain(spec, result, Path('.'))
        cache.record.assert_called_once_with(spec, 'stable-key', result, Path('.'))

    def test_gate_input_change_cannot_be_erased_before_final_seal(self):
        from eveos_affected_passes import AffectedPasses
        cache = AffectedPasses(Path('.'), Path('unused'))
        cache.lookup_evidence = Mock(return_value=(None, 'fixture miss'))
        cache.record = Mock()
        cache.witness = Mock(side_effect=[{'key':key,'paths':[]} for key in ('A', 'B', 'A')])
        spec = {'label': 'fixture'}
        child = cache.run(Mock(return_value={'gate': 'fixture', 'status': 'PASS',
                                            'execution': 'executed'}), spec, Path('.'))
        self.assertTrue(child['inputChangedDuringGate'])
        self.assertNotIn('inputFingerprint', child)
        report = {'status': 'PASS', 'releaseEligible': True, 'gates': [child]}
        with patch('eveos_qualification_manifest.source_fingerprint', return_value=('A', {})):
            seal_source_report(report, 'A', Path('.'), cache, [spec])
        self.assertEqual(report['status'], 'HELD')
        self.assertFalse(report['inputSourceStable'])
        self.assertFalse(report['releaseEligible'])
        cache.record.assert_not_called()

    def test_stable_report_retains_and_preserves_narrow_scope(self):
        cache, gate = Mock(), {'label': 'fixture'}
        child = {'gate': 'fixture', 'status': 'PASS', 'execution': 'executed'}
        report = {'status': 'PASS', 'releaseEligible': False, 'gates': [child]}
        with patch('eveos_qualification_manifest.source_fingerprint', return_value=('start', {})):
            seal_source_report(report, 'start', Path('.'), cache, [gate])
        self.assertTrue(report['inputSourceStable'])
        self.assertEqual(report['status'], 'PASS')
        self.assertFalse(report['releaseEligible'])
        cache.retain.assert_called_once_with(gate, child, None)



    def test_named_gate_never_replays_cached_pass(self):
        from eveos_affected_passes import AffectedPasses
        cache = AffectedPasses(Path('.'), Path('unused'))
        cache.witness = Mock(return_value={'key':'stable-key','paths':[]})
        cache.lookup_evidence = Mock(return_value={'status': 'PASS', 'execution': 'reused'})
        runner = Mock(return_value={'gate': 'dex-contracts', 'status': 'PASS', 'execution': 'executed'})
        self.assertEqual(cache.run(runner, {'label': 'dex-contracts'}, Path('.'))['execution'], 'executed')
        cache.lookup_evidence.assert_not_called()

    def test_named_gate_binds_only_successful_owned_child(self):
        from hashlib import sha256
        from shutil import copyfile
        import json
        import os
        import eveos_timed_qualification as timed
        from eveos_qualification_owned_reports import bind_named_result

        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            dex, qualification = root/'tools/dex', root/'tools/qualification'
            dex.mkdir(parents=True)
            qualification.mkdir(parents=True)
            copyfile(Path(__file__).with_name('eveos_named_unittest.py'),
                     qualification/'eveos_named_unittest.py')
            (dex/'dex.py').write_text('# controlled parser-owner fixture\n', encoding='utf-8')
            (dex/'runtime_python_trace.py').write_text(
                'def completed_named_outcomes(names, result):\n'
                '    return dict.fromkeys(names, "PASS") if result.wasSuccessful() else None\n',
                encoding='utf-8')
            test = dex/'test_dex.py'
            test.write_text('import unittest\nclass Fixture(unittest.TestCase):\n'
                            '    def test_exact_name(self): self.assertEqual(2, 2)\n',
                            encoding='utf-8')
            repo = lambda *args: subprocess.run(['git', *args], cwd=root, check=True, capture_output=True)
            repo('init', '--quiet')
            repo('add', '--', 'tools')
            current = root/'data/runtime/smoke-results/timed-qualification'
            attempts = [current/f'affected-20261219T07500000000{i}Z' for i in range(4)]
            for path in attempts:
                path.mkdir(parents=True)
            spec = timed.affected_plan_for_files(['tools/dex/test_dex.py'], 'HEAD')[0][-1]
            with patch.object(execution, 'ROOT', root), patch.object(os, 'environ', {**os.environ, 'DEX_TEST_PARSER': ''}):
                missing = timed.run_gate(spec, attempts[0], registry=timed.ProcessRegistry(), quiet=True)
                self.assertEqual((missing['status'], missing['execution']), ('HELD', 'not-executed'))
                self.assertNotIn('commandEvidence', missing)
                with patch('eveos_qualification_owned_reports._dex_parser_issue',
                           side_effect=lambda *args, witness: witness.update(verifiedParserSha256='a'*64)):
                    good = timed.run_gate(spec, attempts[1], registry=timed.ProcessRegistry(), quiet=True)
                    self.assertEqual(good['status'], 'PASS')
                    seal = good['namedUnittestOutcomes']
                    artifact = attempts[1]/'dex-contracts.child-reports'/seal['name']
                    self.assertEqual(seal['sha256'], sha256(artifact.read_bytes()).hexdigest())
                    self.assertEqual(json.loads(artifact.read_bytes())['outcomes'],
                                     {'test_dex.Fixture.test_exact_name': 'PASS'})
                    self.assertEqual(good['commandEvidence']['verifiedParserSha256'], 'a'*64)
                    test.write_text('import unittest\nclass Fixture(unittest.TestCase):\n'
                                    '    def test_exact_name(self): self.fail("negative control")\n',
                                    encoding='utf-8')
                    failed = timed.run_gate(spec, attempts[2], registry=timed.ProcessRegistry(), quiet=True)
                    self.assertEqual(failed['status'], 'FAIL')
                    self.assertNotIn('namedUnittestOutcomes', failed)
                    test.unlink()
                    absent = timed.run_gate(spec, attempts[3], registry=timed.ProcessRegistry(), quiet=True)
                    self.assertEqual((absent['status'], absent['execution']), ('HELD', 'not-executed'))
                    self.assertNotIn('commandEvidence', absent)
            no_receipt = {'status': 'PASS'}
            bind_named_result(no_receipt, attempts[0], good['commandEvidence'])
            self.assertEqual(no_receipt['status'], 'HELD')
            self.assertNotIn('namedUnittestOutcomes', no_receipt)


def run_source_witness_tests():
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(SourceWitness)
    if not unittest.TextTestRunner().run(suite).wasSuccessful():
        raise AssertionError('Source witness qualification contract failed')


if __name__ == '__main__':
    run_source_witness_tests()
