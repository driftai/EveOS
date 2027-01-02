"""Hermetic Qualification Engine v3 invariants; never starts EveOS services."""
import hashlib
import importlib.util
import json
import os
import pathlib
import subprocess
from threading import Barrier
import sys
import tempfile
import unittest
from unittest.mock import patch
DIRECTORY = pathlib.Path(__file__).parent
sys.path.insert(0, str(DIRECTORY))
spec = importlib.util.spec_from_file_location('timed_qualification', DIRECTORY / 'eveos_timed_qualification.py')
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)
from eveos_affected_passes import AffectedPasses, RULE_INPUTS
from eveos_affected_selection import WORLD_BOOK_CLIENT, WORLD_BOOK_CLIENT_INPUTS
from eveos_publication_scope import publication_scripts
from eveos_timed_qualification_evidence_tests import TimedExecutionEvidenceTests, DexGatePassesTests, GuardrailsExpansionContractTests

class TimedQualificationTests(unittest.TestCase):
    def test_time_display(self):
        self.assertEqual(runner.clock(0), '00:00:00')
        self.assertEqual(runner.clock(3661), '01:01:01')

    def test_full_release_is_manifest_driven(self):
        gates, metadata = runner.gate_plan('verify')
        self.assertEqual(len(gates), required := runner.required_obligations())
        self.assertEqual(gates[0]['label'], 'guardrails')
        self.assertEqual(metadata['coverage']['optimizedDuplicates'], [])
        self.assertEqual(metadata['coverage']['legacyObligations'], required)

    def test_nexus_is_partial_and_does_not_reinvoke_full_release(self):
        gates, _ = runner.gate_plan('nexus')
        self.assertEqual(gates[0]['label'], 'guardrails')
        self.assertFalse(any(item['argv'][1:] == ['run', 'verify'] for item in gates))
        self.assertTrue(any('playwright' in item['resources'] for item in gates))

    def test_invalid_graphs_fail_closed(self):
        cases = ([runner.gate('a', [], depends=('missing',))],
                 [runner.gate('a', [], depends=('b',)), runner.gate('b', [], depends=('a',))])
        for case in cases:
            with self.assertRaises(ValueError): runner.validate_gate_graph(case)

    def test_resource_coordinator_is_atomic(self):
        coordinator = runner.ResourceCoordinator()
        self.assertTrue(coordinator.acquire('first', ('a', 'b')))
        self.assertFalse(coordinator.acquire('second', ('b', 'c')))
        coordinator.release('first', ('a', 'b'))
        self.assertTrue(coordinator.acquire('second', ('b', 'c')))

    def test_changed_paths_include_moves_deletions_and_untracked_files(self):
        with tempfile.TemporaryDirectory(prefix='eveos-affected-') as folder:
            root = pathlib.Path(folder)

            def git(*args):
                subprocess.run(['git', *args], cwd=root, capture_output=True, check=True)
            git('init')
            original = 'World Book before.js'
            (root/original).write_text('before')
            git('add', '--', original)
            git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                '-c', 'core.hooksPath=.fixture-hooks', 'commit', '-m', 'fixture')
            git('mv', original, 'WatchFusion after.js')
            (root/'untracked file.js').write_text('new')
            self.assertEqual(runner.changed_files('HEAD', root), [
                'WatchFusion after.js', original, 'untracked file.js'])
            with self.assertRaisesRegex(ValueError, 'Cannot determine affected paths'):
                runner.changed_files('invalid-git-base', root)

    def test_affected_plan_keeps_one_comparison_base_across_selector_consumers(self):
        with tempfile.TemporaryDirectory() as folder:
            root=pathlib.Path(folder)

            def git(*args):
                return subprocess.check_output(
                    ['git','-c','user.name=Fixture','-c','user.email=fixture@example.invalid',
                     '-c','core.hooksPath=.fixture-hooks',*args],cwd=root,stderr=subprocess.PIPE).decode().strip()
            git('init','-q')
            git('commit','--allow-empty','-qm','before')
            base=git('rev-parse','HEAD')
            git('branch','scope-base')
            path='tools/dex/ledger.py'
            (root/path).parent.mkdir(parents=True)
            (root/path).write_text('# fixture')
            git('add',path)
            git('commit','-qm','changed DEX source')
            actual_changed=runner.changed_files
            actual_sync=runner.synchronized_asset_references

            def paths_then_move(selected, *args, **options):
                paths=actual_changed(selected,*args,**options)
                git('branch','-f','scope-base','HEAD')
                return paths
            with patch.object(runner,'changed_files',side_effect=paths_then_move), patch.object(
                    runner,'synchronized_asset_references',wraps=actual_sync) as sync:
                gates,meta=runner.affected_plan('scope-base',root=root)
            self.assertEqual(meta['base'],'scope-base')
            self.assertEqual(meta['comparisonBaseCommit'],base)
            self.assertEqual(meta['dexContractInputs'],[path])
            self.assertEqual([gate['label'] for gate in gates],['guardrails','dex-contracts'])
            self.assertEqual(sync.call_args.kwargs['fork'],base)
            self.assertNotEqual(git('rev-parse','scope-base'),base)

    def test_source_witness_distinguishes_dirty_bytes_with_same_status(self):
        manifest = {'manifestIdentity': 'fixture', 'coverageGraphIdentity': 'fixture'}
        with tempfile.TemporaryDirectory(prefix='eveos-source-witness-') as folder:
            root = pathlib.Path(folder)

            def git(*args):
                result = subprocess.run(['git', *args], cwd=root, capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)

            git('init')
            source = root/'tracked.txt'
            source.write_text('original')
            git('add', '--', source.name)
            git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                '-c', 'core.hooksPath=.fixture-hooks', 'commit', '-m', 'fixture')
            source.write_text('changed')
            first, one = runner.source_fingerprint(manifest, root)
            source.write_text('another')
            second, two = runner.source_fingerprint(manifest, root)
            self.assertEqual(one['status'], two['status'])
            self.assertEqual(one['tree'], two['tree'])
            self.assertNotEqual(first, second)
            git('add', '--', source.name)
            self.assertNotEqual(two['indexSha256'], runner.source_fingerprint(manifest, root)[1]['indexSha256'])

    def test_only_literal_generated_asset_tokens_can_avoid_runtime_fallback(self):
        names = ('EveOS.html', 'js/config/manifest/scripts.parts/11-scraper.search.js')
        for name in names:
            with self.subTest(name=name), tempfile.TemporaryDirectory(prefix='eveos-asset-selection-') as folder:
                root = pathlib.Path(folder); file = root/name; file.parent.mkdir(parents=True, exist_ok=True)
                def git(*args):
                    subprocess.run(['git', *args], cwd=root, capture_output=True, check=True)
                git('init')
                fmt = b'<script src="js/%s.js?v=deadbeef1234"></script>\n' if name.endswith('.html') else b'    "js/%s.js?v=deadbeef1234",\n'
                original = b''.join(fmt % item for item in (b'boot', b'feature'))
                file.write_bytes(original)
                git('add', '--', name)
                git('-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                    '-c', 'core.hooksPath=.fixture-hooks', 'commit', '-m', 'fixture')
                version_only = original.replace(b'deadbeef1234', b'cafe12345678')
                file.write_bytes(version_only)
                self.assertEqual(runner.synchronized_asset_references('HEAD',[name],root),{name})
                for structural in (original.replace(b'boot.js', b'other.js'), b''.join(reversed(original.splitlines(True)))):
                    file.write_bytes(structural); git('add','--',name); file.write_bytes(version_only)
                    self.assertFalse(runner.synchronized_asset_references('HEAD',[name],root))

    def test_known_dex_changes_schedule_fresh_contracts(self):
        gates,metadata = runner.affected_plan_for_files(['tools/dex/ledger.py','tools/dex/LEDGER.md'],'fixture')
        self.assertEqual([g['label'] for g in gates],['guardrails','dex-contracts'])
        self.assertEqual(metadata['dexContractInputs'],['tools/dex/ledger.py'])
        self.assertEqual((gates[1]['category'],gates[1]['resources']),('browser-owned',['playwright']))
        for path in ('tools/dex/advisory_test_vitality.py','tools/dex/test_qualification_event_bus.py','tools/dex/test_advisory_controls.py','tools/dex/test_loader_route_controls.py','tools/dex/test_boot_guide_controls.py','tools/dex/test_producer_scope_controls.py',
                     'tools/dex/advisory_reviews.py','tools/dex/test_advisory.py','tools/dex/browser_execution_evidence.py',
                     'tools/dex/cohort_populations.py','tools/dex/markdown_reference_evidence.py',
                     'tools/dex/markdown_npm_evidence.py','tools/dex/qualification_capture.py','tools/dex/qualification_evidence.py','tools/dex/test_qualification_evidence.py','tools/dex/manifest_observations.py',
                     'tools/dex/asset_discovery.py','tools/dex/advisory.py','tools/dex/advisory_health.py','tools/dex/advisory_query.py','tools/dex/bulk_assessment.py','tools/dex/bulk_methods.py','tools/dex/test_bulk_assessment.py',
                     'tools/dex/ledger_branch_replay.py','tools/dex/test_invalidation_boundaries.py','tools/dex/runtime_python_trace.py','tools/dex/runtime_statement_evidence.py','tools/dex/runtime_js_runner.cjs','tools/smoke/quick_pins_live_first_context_smoke.js','tools/dex/test_runtime_statement_evidence.py','tools/dex/test_python_execution.py','tools/dex/test_review_pack_measurement.py',
                     'tools/dex/advisory_source.py','tools/dex/markdown_fragments.py','tools/dex/advisory_search.py','tools/dex/producer_methods.py','tools/dex/test_producer_batches.py','tools/dex/cell_registry.py','tools/dex/producer_batches.py','tools/dex/test_admission_registry.py','tools/dex/test_ledger_derived_lineage.py','tools/dex/test_ledger_depth_three.py','tools/dex/test_documentation_renderer_scope.py','tools/dex/test_ledger_merge_lineage.py','tools/dex/test_fixture_written_assertions.py','tools/dex/named_case_evidence.py','tools/dex/governed_subjects.py','tools/dex/test_governed_subjects.py'):
            with self.subTest(path=path):
                gates,metadata = runner.affected_plan_for_files([path],'fixture')
                self.assertEqual([g['label'] for g in gates],['guardrails','dex-contracts'])
                self.assertEqual(metadata['dexContractInputs'],[path])
                self.assertEqual(metadata['unclassifiedFiles'],[])
        # The native scorecard already declares its exact executable evaluator set.
        import ast
        source=ast.parse((runner.ROOT/'tools/dex/advisory.py').read_bytes())
        assignment=next(node for node in source.body if isinstance(node,ast.Assign)
                        and any(isinstance(target,ast.Name) and target.id=='METHODS' for target in node.targets))
        paths=sorted('tools/dex/'+name for name in ast.literal_eval(assignment.value) if name.endswith(('.py','.cjs')))
        gates,metadata=runner.affected_plan_for_files(paths,'native-evaluator')
        self.assertEqual((metadata['dexContractInputs'],metadata['unclassifiedFiles']),(paths,[]))
        self.assertEqual([g['label'] for g in gates],['guardrails','dex-contracts'])
        gates,metadata = runner.affected_plan_for_files(['tools/dex/new_edge.py'],'fixture')
        self.assertEqual([g['label'] for g in gates],['fast','dex-contracts'])  # Discovery runs every DEX test.
        self.assertEqual(metadata['unclassifiedFiles'],['tools/dex/new_edge.py'])
    def test_written_effect_binding_test_routes_to_dex_contracts(self):
        leaf='tools/dex/test_written_effect_binding.py'
        owners=['tools/dex/cohort_populations.py','tools/dex/named_case_evidence.py','tools/dex/producer_methods.py']
        for paths,labels,unclassified in (([leaf],['guardrails','dex-contracts'],[]),
                ([leaf,*owners],['guardrails','dex-contracts'],[]),
                ([leaf,'tools/dex/unknown_written_effect.py'],['fast','dex-contracts'],['tools/dex/unknown_written_effect.py'])):
            with self.subTest(paths=paths):
                gates,meta=runner.affected_plan_for_files(paths,'fixture')
                self.assertEqual([g['label'] for g in gates],labels)
                self.assertEqual(meta['dexContractInputs'],sorted(set(paths)-set(unclassified)))
                self.assertEqual(meta['unclassifiedFiles'],unclassified)
                self.assertEqual((gates[1]['category'],gates[1]['resources'],gates[1]['dependsOn']),
                                 ('browser-owned',['playwright'],[labels[0]]))

    def test_development_leaf_plans_require_a_bound_owner_proof(self):
        from eveos_affected_selection import DEVELOPMENT_ASSERTION_LEAVES, build_affected_plan
        w=DEVELOPMENT_ASSERTION_LEAVES[0]
        gates,meta=build_affected_plan([w['entry']],'fixture',runner.gate,runner.npm,verified_leaves=(w,))
        self.assertEqual([g['label'] for g in gates],['guardrails',w['label']])
        self.assertEqual(meta['verifiedDevelopmentLeaves'][0]['observedReads'],w['observedReads'])
        self.assertEqual(runner.affected_plan_for_files([w['entry']],'fixture')[0][0]['label'],'fast')
        with self.assertRaisesRegex(ValueError,'Unbound development leaf'):
            build_affected_plan(['unknown.js'],'fixture',runner.gate,runner.npm,verified_leaves=(w,))
    def test_dex_gate_checks_parser_before_starting_native_discovery(self):
        from eveos_timed_qualification_execution import dex_parser_issue
        spec=runner.affected_plan_for_files(['tools/dex/ledger.py'],'fixture')[0][1]
        with patch.object(os, 'environ', {**os.environ, 'DEX_TEST_PARSER':''}), patch('subprocess.run') as validator, patch('subprocess.Popen') as launch:
            result=runner.run_gate(spec,runner.ROOT,registry=runner.ProcessRegistry(),quiet=True)
            self.assertEqual((result['status'],result['execution']),('HELD','not-executed'))
            self.assertIn('Set DEX_TEST_PARSER',result['reason'])
            validator.assert_not_called();launch.assert_not_called()
            validator.return_value=subprocess.CompletedProcess([],1,stdout='',stderr='DEX_ERROR: DEX parser hash mismatch')
            with patch.object(os, 'environ', {**os.environ, 'DEX_TEST_PARSER':'some/other/location/acorn.js'}):
                result=runner.run_gate(spec,runner.ROOT,registry=runner.ProcessRegistry(),quiet=True)
            self.assertIn('hash mismatch',result['reason']);launch.assert_not_called()
            actual=pathlib.Path.cwd()/'fixture space'/'acorn.js'
            payload=json.dumps({'status':'DEX_FLOW_PARSER_OK','path':str(actual),'sha256':'a'*64})
            validator.return_value=subprocess.CompletedProcess([],0,stdout=payload,stderr='')
            child={'DEX_TEST_PARSER':'~/valid/alternate/acorn.js'}
            self.assertIsNone(dex_parser_issue('dex-contracts',sys.executable,child))
            self.assertEqual(validator.call_args.args[0][-2:],['--flow-parser','~/valid/alternate/acorn.js'])
            self.assertEqual(child['DEX_TEST_PARSER'],str(actual))
            # A positive status without an exact absolute path must not reach the gate.
            validator.return_value=subprocess.CompletedProcess([],0,stdout='{"status":"DEX_FLOW_PARSER_OK","path":"relative.js"}',stderr='')
            self.assertIsNotNone(dex_parser_issue('dex-contracts',sys.executable,{'DEX_TEST_PARSER':'configured'}))
            validator.reset_mock()
            self.assertIsNone(dex_parser_issue('other-gate',sys.executable,{}))
            validator.assert_not_called()

    def test_dex_command_witness_is_taken_only_from_supported_launched_argv(self):
        import eveos_timed_qualification_execution as execution
        from unittest.mock import Mock
        digest='a'*64
        with tempfile.TemporaryDirectory() as folder, patch.object(execution,'ROOT',pathlib.Path(folder)):
            root=pathlib.Path(folder)
            for rel in ('tools/qualification/eveos_named_unittest.py', 'tools/dex/dex.py',
                        'tools/dex/runtime_python_trace.py', 'tools/dex/test_dex.py'):
                (root/rel).parent.mkdir(exist_ok=True, parents=True)
                (root/rel).touch()
            payload=json.dumps({'status':'DEX_FLOW_PARSER_OK','path':str(root/'private.js'),'sha256':digest})
            spec=runner.affected_plan_for_files(['tools/dex/ledger.py'],'fixture')[0][1]
            with patch.object(os, 'environ', {**os.environ, 'DEX_TEST_PARSER':'~/private.js'}), patch(
                    'subprocess.run',return_value=subprocess.CompletedProcess([],0,stdout=payload)), patch(
                    'subprocess.Popen',return_value=Mock(pid=100,**{'wait.return_value':0})) as launch:
                result=execution.run_gate(spec,root,registry=runner.ProcessRegistry(),quiet=True)
                self.assertEqual(result['commandEvidence'],{'logicalArgv':[
                    'python','-B','-m','tools.qualification.eveos_named_unittest','discover','-s','tools/dex','-q'],'verifiedParserSha256':digest})
                self.assertEqual(launch.call_args.args[0],spec['argv'])
                self.assertEqual(launch.call_args.kwargs['env']['DEX_TEST_PARSER'],str(root/'private.js'))
                (root/'dex-contracts.log').unlink()
                unsupported=dict(spec,argv=[*spec['argv'],'private-arg'])
                result=execution.run_gate(unsupported,root,registry=runner.ProcessRegistry(),quiet=True)
                self.assertNotIn('commandEvidence',result)
                (root/'dex-contracts.log').unlink()
                launch.side_effect=OSError('fixture refusal')
                held=execution.run_gate(spec,root,registry=runner.ProcessRegistry(),quiet=True)
                self.assertEqual(held['execution'],'not-executed')
                self.assertNotIn('commandEvidence',held)

    def test_store_script_inventory_adds_exact_fixture_scope_and_preserves_deep(self):
        paths = ['js/modules/core/indexeddb-store.js',
                 'js/modules/features/modular-state-sync/modular-state-sync.api.context.sync.js',
                 'js/modules/features/data-state/data-state.native-reservation.js',
                 'js/modules/features/data-state/data-state.core.js',
                 'tools/fixtures/storage/store-scripts.json',
                 'js/config/manifest/scripts.parts/01-ui.js']
        gates, metadata = runner.affected_plan_for_files(paths,'fixture')
        self.assertEqual(gates[0]['label'],'deep')
        self.assertEqual(metadata['unclassifiedFiles'],[])
        self.assertEqual(metadata['structuralRuntimeEntrypoints'],paths[-1:])
        by_id = {row['id']:row for row in metadata['additionalFixtureEvidenceRequired']}
        fixture = by_id['storage.browser.selection-store']
        self.assertEqual(fixture['id'],'storage.browser.selection-store')
        self.assertEqual(fixture['inputs'],sorted(paths[:-1]))
        self.assertEqual(fixture['closure'],'DIRECT_INPUTS_ONLY')
        self.assertEqual(fixture['inventorySha256'],hashlib.sha256((runner.ROOT/paths[-2]).read_bytes()).hexdigest())

    def test_storage_fixture_tracks_script_routes_and_probe_ownership(self):
        audio = 'js/modules/features/audioflix/audioflix.state.mirror.js'
        loader = 'js/modules/core/storage.load.js'
        settings = 'tools/fixtures/storage/settings-probe.js'
        _, metadata = runner.affected_plan_for_files([audio, loader, settings], 'fixture')
        scope = {row['id']:row['inputs'] for row in metadata['additionalFixtureEvidenceRequired']}
        self.assertEqual(scope, {'storage.browser.selection-store':sorted([audio,loader]),
                                 'storage.browser.selection-native':sorted([audio,loader]),
                                 'storage.browser.core-persist':[loader], 'storage.browser.settings':[settings]})

    def test_graph_augmentation_requires_bound_clean_trees(self):
        with tempfile.TemporaryDirectory(prefix='eveos-dex-guided-') as folder:
            parent = pathlib.Path(folder)
            root = parent/'repo'
            root.mkdir()
            evidence = parent/'impact.json'

            def git(*args):
                return subprocess.check_output(['git', *args], cwd=root, stderr=subprocess.DEVNULL).decode().strip()

            git('init')
            (root/'a.js').write_text('fixture dependency')
            git('add','--','a.js')
            git('-c','user.name=Fixture','-c','user.email=fixture@example.invalid',
                '-c','core.hooksPath=.fixture-hooks','commit','-m','fixture')
            head_tree = git('rev-parse','HEAD^{tree}')
            receipt = dict(schema='eveos.dex.invalidation-plan.v1',oldTree=head_tree,newTree=head_tree,
                           candidates=[dict(path='a.js',state='reassessment-candidate',reasons=['dependent:script-event-candidate'])])
            def write_artifact():
                evidence.write_text(json.dumps(receipt),encoding='utf-8')
                return hashlib.sha256(evidence.read_bytes()).hexdigest()
            digest=write_artifact()
            self.assertEqual(runner.graph_impacts('HEAD',evidence,digest,root),
                             {'a.js':['dependent:script-event-candidate']})
            with self.assertRaisesRegex(ValueError,'supplied digest'):
                runner.graph_impacts('HEAD',evidence,'0'*64,root)
            receipt['candidates'][0]['path']='outside.js'
            with self.assertRaisesRegex(ValueError,'foreign or invalid'):
                runner.graph_impacts('HEAD',evidence,write_artifact(),root)
            (root/'a.js').write_text('dirty')
            with self.assertRaisesRegex(ValueError,'clean candidate'):
                runner.graph_impacts('HEAD',evidence,digest=write_artifact(),root=root)

    def test_scoped_pass_reuse_observes_inputs_environment_and_failure(self):
        with tempfile.TemporaryDirectory(prefix='eveos-pass-reuse-') as folder, \
             patch.object(os, 'environ', {**os.environ, 'NODE_OPTIONS': ''}):
            root = pathlib.Path(folder)
            for name in (*WORLD_BOOK_CLIENT_INPUTS, *RULE_INPUTS):
                path = root/name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('first')
            cache = AffectedPasses(root, root/'passes')
            check = runner.gate('world-book-client', ['node', WORLD_BOOK_CLIENT], category='pure')
            def execute(_spec, evidence, *, status='PASS'):
                log = evidence/'executed.log'
                log.write_text('test evidence')
                return {'status': status, 'execution': 'executed', 'exitCode': 0 if status == 'PASS' else 1,
                        'log': log.relative_to(root).as_posix(), 'seconds': 0.5,
                        'logSha256': hashlib.sha256(log.read_bytes()).hexdigest()}
            def invoke(owner=cache, execution=execute, *, retain=True):
                with tempfile.NamedTemporaryFile(dir=root, delete=True) as token:
                    evidence = root/(pathlib.Path(token.name).name+'-run')
                    evidence.mkdir()
                result = owner.run(execution, check, evidence)
                if retain: owner.retain(check, result, evidence)
                return result
            self.assertEqual(invoke(retain=False)['execution'], 'executed')
            self.assertEqual(invoke()['execution'], 'executed')
            reused = invoke()
            self.assertEqual(reused['evidenceDisposition'], 'REUSED_PASS')
            self.assertEqual(invoke()['sourceReceiptSha256'], reused['sourceReceiptSha256'])
            self.assertIsNone(cache.lookup(check, cache.fingerprint({**check, 'dependsOn': ['different']})))
            (root/'unrelated-spotify.js').write_text('unrelated')
            self.assertEqual(invoke()['execution'], 'reused')
            (root/reused['log']).write_text('corrupted')
            self.assertEqual(invoke()['cacheDecision'], 'log integrity mismatch')
            pointer = json.loads((root/'passes/world-book-client.json').read_bytes())
            (root/pointer['receipt']).write_text('{}')
            self.assertEqual(invoke()['cacheDecision'], 'receipt integrity mismatch')
            (root/WORLD_BOOK_CLIENT_INPUTS[-1]).write_text('transitive input changed')
            self.assertEqual(invoke()['cacheDecision'], 'previous input key invalidated')
            with patch.object(os, 'environ', {**os.environ, 'EVEOS_QUALIFICATION_FIXTURE': 'environment changed'}):
                self.assertIsNone(cache.lookup(check, cache.fingerprint(check)))
            with patch.object(os, 'environ', {**os.environ, 'NODE_OPTIONS': '--require some-preload.cjs'}):
                self.assertIsNone(cache.fingerprint(check))
            self.assertIsNone(cache.fingerprint({**check, 'resources': ['playwright']}))
            fresh = AffectedPasses(root, root/'passes', reuse=False)
            self.assertEqual(invoke(fresh, lambda *args: execute(*args, status='FAIL'))['status'], 'FAIL')
            self.assertEqual(invoke()['cacheDecision'], 'previous outcome was ineligible')
            def mutate(*args):
                (root/WORLD_BOOK_CLIENT).write_text('changed mid-run')
                return execute(*args)

            self.assertEqual(invoke(fresh, mutate)['status'], 'HELD')
            self.assertEqual(invoke()['execution'], 'executed')
            (root/'tools/hooks/pre-commit').unlink()
            self.assertIsNone(cache.fingerprint(check))

    def test_affected_failed_prerequisite_holds_dependents_and_allows_independent_work(self):
        gates = [runner.gate('grandchild', [], depends=('child',)),
                 runner.gate('child', [], depends=('bad',)),
                 runner.gate('bad', []), runner.gate('independent', [])]
        overlap = Barrier(2, timeout=3)

        def execute(spec, _evidence, **_options):
            overlap.wait()
            return {'gate': spec['label'], 'status': 'FAIL' if spec['label'] == 'bad' else 'PASS',
                    'seconds': 0.25}

        results, skipped, interrupted = runner.run_dag(
            gates, None, jobs=2, heartbeat=5, slow_warning=60, runner=execute,
            quiet=True, stop_on_failure=False)
        self.assertEqual({x['gate']:x['status'] for x in results}, {'bad':'FAIL', 'independent':'PASS'})
        self.assertEqual({x['gate'] for x in skipped}, {'child', 'grandchild'})
        self.assertFalse(interrupted)
        self.assertEqual(runner._dependency_critical_path(gates, [
            {'gate':g['label'], 'seconds':0.25} for g in gates]), 0.75)

    def test_gate_launch_refusal_is_not_an_executed_check(self):
        with tempfile.TemporaryDirectory() as folder, patch(
                'eveos_timed_qualification_execution.ROOT', pathlib.Path(folder)):
            root=pathlib.Path(folder)
            refused=runner.gate('bad', [str(root/'not-a-runtime.exe')])
            child=runner.gate('child', [sys.executable, '-c', 'pass'], depends=('bad',))
            results,skipped,interrupted=runner.run_dag(
                [refused,child], root, jobs=1, heartbeat=5, slow_warning=60,
                quiet=True, stop_on_failure=False)
            self.assertFalse(interrupted)
            self.assertEqual(skipped,[{'gate':'child','reason':'dependency failed'}])
            self.assertEqual([(row['status'],row['execution'],row['exitCode']) for row in results],
                             [('FAIL','not-executed',None)])
            self.assertTrue((root/'bad.log').read_text(encoding='utf-8').strip() and 'logSha256' not in results[0])
            report=runner.make_report('affected',[refused,child],results,skipped,0,'fixture',1,{},'fixture',{})
            self.assertEqual((report['status'],report['executedChecks'],report['releaseEligible']),
                             ('FAIL',0,False))

    def test_release_rejects_any_reused_checks(self):
        gates = [runner.gate('sample', ['node'], category='pure')]
        report = runner.make_report('verify', gates,
                                    [{'gate': 'sample', 'status': 'PASS', 'seconds': 0, 'execution': 'reused'}],
                                    [], 0, 'fixture', 1, {}, 'fixture', {})
        self.assertEqual(report['reusedChecks'], 1)
        self.assertEqual((report['status'], report['qualificationScope'], report['releaseEligible'],
                          report['dependencyClosureComplete']), ('PASS', 'carried', False, False))
    def test_publication_runs_fresh_structural_checks_for_affected_areas(self):
        shared = ['test:guardrails:shared']
        cases = [
            ([], shared),
            (['tools/WatchFusion/public/playback-sync.js'], shared),
            (['tools/World-Book/app/server.py'], shared),
            (['tools/Piano-Auto-Player/web/piano_pcm_capture.js'], shared + ['smoke:audioflix-mode-requirements']),
            (['server_modules/audioflix_spotify_edge_session.py'],
             shared + ['smoke:spotify-mode-handoff-regression', 'smoke:audioflix-mode-requirements']),
            (['js/modules/core/storage.js'], ['test:guardrails']),
            (['unclassified.js'], ['test:guardrails']),
        ]
        for files, expected in cases:
            with self.subTest(files=files):
                gates, _ = runner.affected_plan_for_files(files, 'fixture')
                self.assertEqual(publication_scripts(gates), expected)
                self.assertEqual(publication_scripts(gates, full=True), ['test:guardrails'])
if __name__ == '__main__': from eveos_parallel_unittest import run_parallel; run_parallel(__file__, sys.argv[1:])
