"""Native unittest-result parity for the optional named DEX artifact."""
from hashlib import sha256
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.qualification.eveos_named_unittest import (ARTIFACT, DISCOVERY, LOGICAL_ARGV,
                                                       _optional_runner, optional_unittest_result_type)


class OptionalNamedOutcomeTests(unittest.TestCase):
    def test_single_discovery_preserves_stock_exit_and_distinguishes_terminals(self):
        class Cases(unittest.TestCase):
            def test_green(self):
                pass

            @unittest.skip('synthetic control')
            def test_skipped(self):
                pass

            @unittest.expectedFailure
            def test_expected_failure(self):
                self.fail()

            def test_failure(self):
                self.fail()

            @unittest.expectedFailure
            def test_unexpected_success(self):
                pass

        class Loader(unittest.TestLoader):
            calls = 0

            def discover(self, *args, **kwargs):
                self.calls += 1
                return unittest.TestSuite(Cases(name) for name in names)

        def run(runner_type, *, timed=False):
            stream=io.StringIO()
            class Runner(runner_type):
                def __init__(self, **options):
                    super().__init__(stream=stream, **options)
            loader = Loader()
            with self.assertRaises(SystemExit) as exited:
                unittest.TestProgram(module=None, argv=['unittest', *DISCOVERY],
                                     testLoader=loader, testRunner=Runner)
            self.assertEqual(stream.getvalue().count('Slowest test durations'),int(timed and bool(names)))
            return exited.exception.code, loader.calls

        cases = [
            (('test_green', 'test_skipped', 'test_expected_failure'),
             dict(test_green='PASS', test_skipped='SKIPPED', test_expected_failure='EXPECTED_FAILURE')),
            (('test_failure',), None),
            (('test_unexpected_success',), None),
            ((), None),
        ]
        for names, states in cases:
            with self.subTest(names=names), TemporaryDirectory() as path:
                directory = Path(path)
                plain = run(unittest.TextTestRunner)
                self.assertEqual(run(_optional_runner(directory),timed=True), plain)
                self.assertEqual(plain[1], 1)
                artifact = directory / ARTIFACT
                if states is None:
                    self.assertFalse(artifact.exists())
                    continue
                report = json.loads(artifact.read_bytes())
                self.assertEqual(report['logicalArgv'], list(LOGICAL_ARGV))
                self.assertEqual(report['testsRun'], len(names))
                self.assertEqual(report['outcomes'], {
                    Cases.__module__ + '.' + Cases.__qualname__ + '.' + key: value
                    for key, value in states.items()
                })
                original = artifact.read_bytes()
                self.assertEqual(run(_optional_runner(directory),timed=True), plain)
                self.assertEqual(artifact.read_bytes(), original)

    def test_custom_suite_runs_once_without_optional_discovery(self):
        class Suite(unittest.TestSuite):
            calls = 0

            def run(self, result, debug=False):
                self.calls += 1
                return super().run(result, debug)

        class Case(unittest.TestCase):
            def runTest(self):
                pass

        with TemporaryDirectory() as path:
            suite = Suite([Case()])
            result = _optional_runner(Path(path))(stream=io.StringIO()).run(suite)
            self.assertTrue(result.wasSuccessful())
            self.assertEqual(suite.calls, 1)
            self.assertFalse((Path(path) / ARTIFACT).exists())

    def test_nonstandard_class_descriptor_abstains_without_calling_it(self):
        class Disguised(unittest.TestCase):
            @property
            def __class__(self):
                self.fail('identity collection must not invoke the custom class descriptor')

        identify = optional_unittest_result_type(32).evidence_identity
        with self.assertRaisesRegex(ValueError, 'Nonstandard'):
            identify(Disguised())

    def test_written_assertions_refuse_bindings_before_filtering_the_grammar(self):
        from named_unittest_evidence import _unambiguous_written_assertions

        base='import unittest\nclass Cases(unittest.TestCase):\n    def test_good(self): self.assertTrue(True)\n'
        self.assertEqual(_unambiguous_written_assertions(base),(('Cases','test_good',3),))
        for suffix in (
            '    def test_good(self): pass\n',
            '    async def test_good(self): pass\n',
            'class Cases: pass\n',
            'Cases = object()\n',
            '    test_good = None\n',
            'Cases.test_good = None\n',
            'setattr(Cases, "test_good", None)\n',
            'delattr(Cases, name)\n',
            'type.__setattr__(Cases, "test_good", None)\n',
            'builtins.setattr(Cases, "test_good", None)\n',
            'object.__delattr__(Cases, name)\n',
            'setattr(*(Cases, "test_good", None))\n',
            'type.__setattr__(**kwargs)\n',
            'getattr(type, "__setattr__")(Cases, "test_good", None)\n',
            'getattr(type, unknown)(Cases, "test_good", None)\n',
        ):
            with self.subTest(suffix=suffix):
                self.assertEqual(_unambiguous_written_assertions(base+suffix),())
        for suffix in ('Cases.test_other = None\n','type.__setattr__(Cases, "test_other", None)\n'):
            self.assertEqual(_unambiguous_written_assertions(base+suffix),(('Cases','test_good',3),))

    def test_exact_written_join_abstains_on_wrong_paths_and_ambiguous_methods(self):
        from named_unittest_evidence import _written_name_correspondence
        from snapshot import git

        with TemporaryDirectory() as work:
            repo = Path(work)
            git(repo,'init','-q')
            git(repo,'config','user.name','Fixture')
            git(repo,'config','user.email','fixture@example.invalid')
            dex=repo/'tools/dex'; dex.mkdir(parents=True)
            source='import unittest\nclass Cases(unittest.TestCase):\n'
            (dex/'test_fixture.py').write_text(source +
                '    def test_good(self): self.assertTrue(True)\n'
                '    def test_later(self): self.assertEqual(1,1)\n'
                '    def test_no_written_check(self): pass\n'
                '    def test_duplicate(self): self.assertTrue(True)\n'
                '    def test_duplicate(self): pass\n',encoding='utf8')
            (dex/'helper.py').write_text(source+'    def test_good(self): self.assertTrue(True)\n',encoding='utf8')
            git(repo,'add','--all')
            git(repo,'commit','-qm','bounded fixture')
            head=git(repo,'rev-parse','HEAD').decode().strip()
            named=dict(artifactSha256='a'*64,outcomes={
                'test_fixture.Cases.test_good':'PASS', 'test_fixture.Cases.test_later':'SKIPPED',
                'test_fixture.Cases.test_no_written_check':'PASS', 'test_fixture.Cases.test_duplicate':'PASS',
                'helper.Cases.test_good':'PASS', 'nested.test_fixture.Cases.test_good':'PASS'})
            (dex/'test_fixture.py').write_text('unrelated dirty bytes',encoding='ascii')
            joined=_written_name_correspondence(repo,head,named)
            self.assertEqual((joined['totalNames'],joined['matchedNames'],joined['unmatchedNames']),(6,2,4))
            self.assertEqual(joined['files'][0]['path'],'tools/dex/test_fixture.py')
            self.assertEqual(joined['files'][0]['outcomes'],{'PASS':1,'SKIPPED':1})
            self.assertFalse(joined['sourceExecutionAttested'])
            self.assertFalse(joined['assertionSensitivity'])

    def test_reader_binds_profile_namespace_digest_and_terminal_population(self):
        from named_unittest_evidence import _named_outcomes

        with TemporaryDirectory() as work:
            repo = Path(work).resolve()
            run = repo / 'data/runtime/smoke-results/timed-qualification/affected-20261213T072112924987Z'
            log = run / 'dex-contracts.log'
            artifact = run / 'dex-contracts.child-reports' / ARTIFACT
            artifact.parent.mkdir(parents=True)
            witness = dict(logicalArgv=list(LOGICAL_ARGV), selectionAttestation='VERIFIED_AFFECTED_SELECTION')
            evidence = dict(schema='eveos.dex.named-unittest-outcomes.v2', logicalArgv=list(LOGICAL_ARGV),
                            testsRun=2, outcomes={'fixture.Cases.test_good': 'PASS',
                                                 'fixture.Cases.test_later': 'SKIPPED'})

            footer = b'-' * 70 + b'\r\nRan 2 tests in 1.000s\r\n\r\nOK (skipped=1)\r\n'
            log.write_bytes(footer)

            def write(raw):
                artifact.write_bytes(raw)
                return dict(gate='dex-contracts', status='PASS', execution='executed', exitCode=0,
                            log=log.relative_to(repo).as_posix(), logSha256=sha256(log.read_bytes()).hexdigest(),
                            namedUnittestOutcomes=dict(
                    name=ARTIFACT, bytes=len(raw), sha256=sha256(raw).hexdigest()))

            raw = json.dumps(evidence).encode()
            gate = write(raw)
            report = run / 'report.json'
            found = _named_outcomes(repo, report, gate, witness)
            self.assertEqual(found['outcomes'], evidence['outcomes'])
            self.assertFalse(found['wholeClauseCarried'])
            mismatching = (
                footer.replace(b'Ran 2', b'Ran 3'), footer.replace(b'skipped=1', b'expected failures=1'),
                footer + footer, footer.replace(b'OK', b'FAILED'),
            )
            for contradictory in mismatching:
                log.write_bytes(contradictory)
                self.assertIsNone(_named_outcomes(repo, report, write(raw), witness))
            log.write_bytes(footer.replace(b'Ran 2', b'Ran 3').replace(b'skipped=1', b'skipped=1, expected failures=1'))
            expanded = dict(evidence, testsRun=3, outcomes={**evidence['outcomes'], 'fixture.Cases.test_expected': 'EXPECTED_FAILURE'})
            self.assertEqual(_named_outcomes(repo, report, write(json.dumps(expanded).encode()), witness)['outcomes'],
                             expanded['outcomes'])
            log.write_bytes(footer)
            self.assertIsNone(_named_outcomes(repo, report, {**gate, 'logSha256': '0'*64}, witness))
            self.assertIsNone(_named_outcomes(repo, report, {**gate, 'execution': 'reused'}, witness))
            legacy = {**witness, 'logicalArgv': ['python', '-B', '-m', 'unittest', *DISCOVERY]}
            self.assertIsNone(_named_outcomes(repo, report, gate, legacy))
            self.assertIsNone(_named_outcomes(repo, report, {**gate, 'log': 'elsewhere'}, witness))
            for broken in (
                dict(evidence, testsRun=True), dict(evidence, testsRun=3), dict(evidence, logicalArgv=legacy['logicalArgv']),
                dict(evidence, outcomes={'fixture.Cases.test_good': 'FAIL', 'fixture.Cases.test_later': 'SKIPPED'}),
            ):
                self.assertIsNone(_named_outcomes(repo, report, write(json.dumps(broken).encode()), witness))
            duplicate = raw.replace(b'"testsRun": 2', b'"testsRun": 1, "testsRun": 2')
            self.assertIsNone(_named_outcomes(repo, report, write(duplicate), witness))
            write(raw.replace(b'PASS', b'SKIP'))
            self.assertIsNone(_named_outcomes(repo, report, gate, witness))


    def test_advisory_matches_reported_names_without_authenticating_receipts(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from named_case_evidence import advisory_test_vitality
        from named_unittest_evidence import ARGV

        target, path = 'tools/dex/target.py', 'tools/dex/test_target.py'
        source = b'''import unittest

class Cases(unittest.TestCase):
    def test_good(self):
        self.assertEqual(1, 1)
    def test_skipped(self):
        self.assertEqual(2, 2)
    def test_no_assertion(self):
        pass
'''
        outcomes = {'test_target.Cases.test_good': 'PASS', 'test_target.Cases.test_skipped': 'SKIPPED',
                    'test_target.Cases.test_no_assertion': 'PASS'}
        evidence = dict(scope='SEALED_NAMED_DEX_OUTCOMES', artifactSha256='b'*64, testsRun=3,
                        outcomes=outcomes, assertionSensitivity=False, statementCoverage=False,
                        wholeClauseCarried=False)
        gate = dict(commit='head', tree='tree', scope='RECORDED_AFFECTED_ENGINEERING_GATE_ONLY',
                    recordedOutcome='EXECUTED_PASS', releaseQualification=False, reportSha256='a'*64,
                    commandEvidence=dict(logicalArgv=ARGV, selectionAttestation='VERIFIED_AFFECTED_SELECTION'),
                    namedDexOutcomes=evidence)
        summary = dict(advisory=dict(nativeQualification=dict(affectedEngineeringGates=[gate])))
        view = SimpleNamespace(repo='repo', commit='head', tree='tree', summary=summary)
        row = dict(path=target, revision='source', mode='100644')
        entries = {target:SimpleNamespace(oid='source', mode='100644', size=20, kind='blob'),
                   path:SimpleNamespace(oid='test-source', mode='100644', size=len(source), kind='blob')}

        def advisory(retained=None):
            cases = [dict(entry=path, case=f'Cases.test_{name}', namedExecution='NAMED_ROUTE_UNESTABLISHED',
                          nextProof='CHECK_EXISTING_ENTRY_AND_RESULT_CAPTURE',
                          sensitivity='NOT_ESTABLISHED_BY_THIS_PROJECTION')
                     for name in ('good', 'skipped', 'no_assertion')]
            import snapshot
            original_git=snapshot.git
            with patch('named_case_evidence.test_vitality_inputs', return_value=({}, (), cases)), \
                    patch('named_unittest_evidence.git', return_value=source) as read:
                self.assertIs(snapshot.git,original_git)
                return advisory_test_vitality(view, row, entries, 5, retained=retained), read

        result, read = advisory()
        read.assert_called_once_with('repo', 'cat-file', 'blob', 'test-source')
        good, skipped, no_assertion = result['cases']
        self.assertEqual(good['namedExecution'], 'REPORTED_DEX_NAMED_PASS_MATCH')
        self.assertEqual(good['reportedReceipt'], dict(reportSha256='a'*64, artifactSha256='b'*64))
        self.assertNotIn('namedReceipt', good)
        self.assertEqual(good['nextProof'], 'CONFIRM_RETAINED_DEX_NAMED_RECEIPT')
        self.assertEqual(good['sensitivity'], 'NOT_ESTABLISHED_BY_THIS_PROJECTION')
        self.assertFalse(result['wholeClauseCarried'] or result['authorityGranted'])
        self.assertEqual(skipped['namedExecution'], 'NAMED_ROUTE_UNESTABLISHED')
        self.assertEqual(no_assertion['namedExecution'], 'NAMED_ROUTE_UNESTABLISHED')
        confirmed, _ = advisory(gate)
        good, skip, no_assertion = confirmed['cases']
        self.assertEqual(good['namedExecution'], 'CONFIRMED_RETAINED_DEX_NAMED_PASS')
        self.assertEqual(good['namedReceipt'], dict(reportSha256='a'*64, artifactSha256='b'*64))
        self.assertEqual(good['nextProof'], 'REVIEW_INDEPENDENT_EFFECT_TO_EXACT_CASE')
        self.assertFalse(confirmed['wholeClauseCarried'] or confirmed['authorityGranted'])
        self.assertNotIn('namedReceipt', skip)
        self.assertNotIn('namedReceipt', no_assertion)
        foreign, _ = advisory(dict(gate, commit='foreign'))
        self.assertTrue(all('namedReceipt' not in case and 'reportedReceipt' not in case for case in foreign['cases']))
        for envelope in (dict(gate, reportSha256='c'*64,
                              namedDexOutcomes=dict(evidence, artifactSha256='d'*64)),
                         dict(gate, namedDexOutcomes=dict(evidence, outcomes={
                             **outcomes, 'test_target.Cases.test_skipped': 'PASS'}))):
            summary['advisory']['nativeQualification']['affectedEngineeringGates'] = [envelope]
            unconfirmed, _ = advisory()
            for case in unconfirmed['cases']:
                self.assertNotIn('namedReceipt', case)
                if case['namedExecution'] == 'REPORTED_DEX_NAMED_PASS_MATCH':
                    self.assertEqual(case['nextProof'], 'CONFIRM_RETAINED_DEX_NAMED_RECEIPT')
        for invalid in (dict(gate, commit='other'), dict(gate, tree='other'),
                        dict(gate, releaseQualification=True),
                        dict(gate, namedDexOutcomes=dict(evidence, assertionSensitivity=True)),
                        dict(gate, commandEvidence=dict(gate['commandEvidence'], logicalArgv=['wrong']))):
            summary['advisory']['nativeQualification']['affectedEngineeringGates'] = [invalid]
            rejected, read = advisory()
            read.assert_not_called()
            self.assertEqual(rejected['countsByNamedExecution'], {'NAMED_ROUTE_UNESTABLISHED':3})


    def test_explicit_advisory_run_must_come_from_native_digest_binding(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from named_unittest_evidence import verify_retained_named_run

        view=SimpleNamespace(repo=Path('repo'),commit='exact-commit',tree='exact-tree',
                             summary={'nativeQualification':'ignore scorecard-only claims here'})
        raw=b'{}'
        binding=(Path('retained/report.json'),sha256(raw).hexdigest())
        def accepted(repo, ledger, supplied, *, engineering, report_path, fixture_logs=None):
            self.assertEqual((repo,ledger,supplied,report_path),(view.repo,dict(commit=view.commit,tree=view.tree),raw,binding[0]))
            engineering[binding[1]]=dict(namedDexOutcomes=dict(scope='SEALED_NAMED_DEX_OUTCOMES'))
        with patch('qualification_evidence.read_bounded',return_value=raw), patch('qualification_evidence.parse_report',side_effect=accepted):
            self.assertEqual(verify_retained_named_run(view,binding)['reportSha256'],binding[1])
            with self.assertRaisesRegex(ValueError,'digest differs'):
                verify_retained_named_run(view,(binding[0],'f'*64))
        with (patch('qualification_evidence.read_bounded',return_value=raw),
              patch('qualification_evidence.parse_report')):
            with self.assertRaisesRegex(ValueError,'no verified exact named DEX outcomes'):
                verify_retained_named_run(view,binding)


    def test_selection_replay_accepts_exact_guardrail_only_without_a_dex_argv(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from cell_review import sha
        from role_obligations import affected_dex_selection

        repo=Path(__file__).resolve().parents[2]
        head,base='a'*40,'b'*40
        argv=['npm.cmd','run','--silent','test:guardrails:shared']
        metadata=dict(comparisonBaseCommit=base,changedFiles=['docs/pinned.md'],affectedClasses=[],
                      dexContractInputs=[],unclassifiedFiles=[])
        gate=dict(label='guardrails',argv=argv,dependsOn=[],category='build-dependent',resources=['build-output'])
        observed=dict(gate='guardrails',dependencies=[],category='build-dependent',resources=['build-output'],
                      commandEvidence=dict(logicalArgv=argv))
        report=dict(inputSourceMaterial=dict(indexSha256=sha(b'index')),metadata=metadata,gates=[observed])
        command=dict(comparisonBaseCommit=base,logicalArgv=argv)
        def source(_root, command, *args):
            if command=='rev-parse':
                return head.encode()
            if command=='status':
                return b''
            if command=='ls-files':
                return b'index'
            if command=='show':
                return (repo/args[0].split(':',1)[1]).read_bytes()
            self.fail(f'Unexpected Git lookup {command}')
        planned=dict(profile='affected',metadata=metadata,gates=[gate])
        with patch('role_obligations.git',side_effect=source), patch('subprocess.run') as execute:
            execute.return_value=SimpleNamespace(stdout=json.dumps(planned).encode())
            self.assertEqual(affected_dex_selection(repo,head,report,command),'VERIFIED_AFFECTED_SELECTION')
            observed['commandEvidence']=dict(logicalArgv=['different'])
            self.assertEqual(affected_dex_selection(repo,head,report,command),'CONTRADICTED_AFFECTED_SELECTION')


class WrittenCliOutputRoutesTests(unittest.TestCase):
    def test_direct_scorecard_route_and_output_assertions_stay_written_only(self):
        from python_assertion_bindings import dex_cli_dispatches, written_dex_cli_outputs

        root=Path(__file__).resolve().parent
        source=(root/'dex.py').read_text(encoding='utf-8-sig')
        text=(root/'test_ledger_derived_lineage.py').read_text(encoding='utf-8-sig')
        routes=dex_cli_dispatches(source,'scorecard')
        self.assertEqual(set(routes),{'scorecard'})
        guard = '    import cli_extensions\n    if cli_extensions.fast_dispatch(): return\n'
        self.assertIn(guard, source)
        self.assertEqual(set(dex_cli_dispatches(source.replace(guard, ''), 'scorecard')), {'scorecard'})
        self.assertFalse(dex_cli_dispatches(source.replace('cli_extensions.fast_dispatch()', 'other_dispatch()'), 'scorecard'))
        proofs=written_dex_cli_outputs(text,routes)
        self.assertEqual({p['field'] for p in proofs},{'lifecycleSteps','historicalCoverage','comparisonScope'})
        self.assertEqual({p['artifact'] for p in proofs},{'impact.json'})
        self.assertEqual({p['case'] for p in proofs},{
            'DerivedLineage.test_native_ancestry_survives_lifecycle_and_bounded_nested_merge'})
        self.assertFalse(dex_cli_dispatches(source.replace('from scorecard import run','from scorecard import build'),'scorecard'))
        self.assertFalse(dex_cli_dispatches(source.replace("if __name__=='__main__':","if __name__=='other':"),'scorecard'))
        self.assertFalse(dex_cli_dispatches(source.replace('args=p.parse_args()',"args=p.parse_args()\n    args.command='scorecard'"),'scorecard'))
        self.assertFalse(dex_cli_dispatches(source.replace("elif args.command=='scorecard':",
                     "elif args.command=='scorecard':\n        run=None"),'scorecard'))

    def test_no_proof_from_mutated_cli_or_unattributed_artifact(self):
        from python_assertion_bindings import written_dex_cli_outputs

        support={'scorecard':dict(importLine=10,dispatchLine=11)}
        authored="""
import json
import sys
import subprocess
import unittest
from pathlib import Path

class Fixture(unittest.TestCase):
    def test_ordinary(self):
        cli=Path(__file__).with_name('dex.py')
        dest=given/'scorecard'
        argv=[sys.executable,'-B',str(cli),'scorecard','--repo',str(repo),'--ledger',str(ledger),'--out',str(dest)]
        run=subprocess.run(argv,capture_output=True,text=True)
        self.assertEqual(run.returncode,0,run.stderr)
        measured=json.loads((dest/'impact.json').read_bytes())
        self.assertEqual(measured['scope'],'held')
"""
        (a,)=written_dex_cli_outputs(authored,support)
        self.assertEqual((a['field'],a['case']),('scope','Fixture.test_ordinary'))
        for bad in (
            authored.replace("with_name('dex.py')","with_name('other.py')"),
            authored.replace("subprocess.run(argv,","subprocess.run(argv,shell=True,"),
            authored.replace("'--out',str(dest)","'--out',str(dest),'--out=other'"),
            authored.replace("'--out',str(dest)","'--out',str(dest),'--ou=other'"),
            authored.replace("'--out',str(dest)","'--','--out',str(dest)"),
            authored.replace("'--out',str(dest)","'--out',str(dest),'--out'"),
            authored.replace('        run=subprocess.run','        subprocess.run = replacement\n        run=subprocess.run'),
            authored.replace('import json\n','import json\njson.loads = replacement\n'),
            authored.replace('import subprocess\n', 'import subprocess\nsetattr(subprocess, \"run\", replacement)\n'),
            authored.replace('import json\n','import json\nstr = replacement\n'),
            authored.replace('        run=subprocess.run','        argv[3]="elsewhere"\n        run=subprocess.run'),
            authored.replace('dest/\'impact.json\'','other/\'impact.json\''),
            authored.replace('        measured=json.loads',"        (dest/'impact.json').write_text('{}')\n        measured=json.loads"),
            authored.replace("measured['scope'],'held'","measured['scope'],measured['scope']"),
            authored.replace("self.assertEqual(run.returncode,0,run.stderr)","self.assertEqual(run.returncode,1,run.stderr)"),
        ):
            if bad!=authored:
                self.assertFalse(written_dex_cli_outputs(bad,support),bad)
