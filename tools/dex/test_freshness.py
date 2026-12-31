"""Dead Code readings separate exact outcomes from one-sided evidence."""
import argparse
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest

import cli_extensions
from snapshot import git


class Freshness(unittest.TestCase):
    def setUp(self):
        parser = argparse.ArgumentParser()
        self.owner = cli_extensions.register(parser.add_subparsers(dest='command'))['freshness']
        self.parse = lambda *args: parser.parse_args(['freshness', *args])

    def test_statement_evidence_partition_distinguishes_unobserved_and_conflicting(self):
        measured = dict(sites=5, units=[dict(ordinal=i, observation=(
            'DIRECTLY_UNREACHABLE' if i in (2, 3) else 'UNRESOLVED')) for i in range(1, 6)])
        row = self.owner.combine(measured, dict(hits={1, 2, 4}, effects={1: {}}))
        self.assertEqual(row['siteEvidence'], dict(verifiedUseful=1, directlyUnreachable=1,
                                                 observedUnverified=1, unobservedUnknown=1, conflicting=1))
        self.assertEqual(row['unknown'], 3)

    def test_role_context_keeps_fallback_review_and_manual_lead_separate(self):
        row = dict(path='graph.js', estimate=dict(priorBasis='manual-tool'))
        review = dict(roles={'graph.js': 'contains-fallback'}, state='REVIEWED_DISTINCT_CONTRACT',
                      contract='Recover when projection is unavailable.', reviewedAt='commit',
                      tests=['smoke.js'], basis='historical fixture only')
        roles = self.owner.role_assessment(row, [review])
        self.assertEqual([(r['role'], r['state']) for r in roles],
                         [('contains-fallback', 'REVIEWED_DISTINCT_CONTRACT'),
                          ('potential-dormant-or-on-demand', 'CANDIDATE')])
        review['state'] = 'REASSESS_CHANGED_INPUTS'
        self.assertEqual(self.owner.role_assessment(row, [review])[0]['state'], 'REASSESS_CHANGED_INPUTS')
        self.assertEqual(self.owner.role_assessment(dict(path='other.js'), [review]), [])

    def test_standalone_and_written_invocation_are_roles_not_circular_freshness(self):
        from analyzer_evidence import references, token_index
        from freshness_estimate import documented_invocations, estimate
        from types import SimpleNamespace
        path = 'tools/legacy/migration/probe.py'
        code = 'if __name__ == "__main__":\n    print("migration")'
        texts = {path: code}
        row = dict(path=path, sites=2, useful=0, dead=0, observed=0, unknown=2, exact=None, evidence={})
        def evaluate():
            snap = SimpleNamespace(by_path={p: None for p in texts}, text=texts, referrers={})
            reference = references(snap, token_index(snap))[path]
            reference['entryPoint'] = True
            reference['documentedInvocationDocuments'] = documented_invocations(snap, [path], {}).get(path, [])
            return reference, estimate(row, reference), self.owner.role_assessment(row, [], reference)
        initial, baseline, roles = evaluate()
        self.assertEqual((initial['referencingFiles'], roles[0]['basis']), (0, 'standalone-entry-point'))
        texts['assessment.md'] = 'Assessment only: probe.py remains unknown.'
        reference, mentioned, roles = evaluate()
        self.assertEqual((reference['documentationFiles'], mentioned['priorBasis']), (1, 'documentation-mention-only'))
        self.assertEqual(mentioned['percent'], baseline['percent'])
        self.assertEqual(roles[0]['basis'], 'standalone-entry-point')
        texts['usage.md'] = 'Run ' + chr(96) + 'python -B ' + path + ' --help' + chr(96)
        reference, invoked, roles = evaluate()
        self.assertEqual(reference['documentedInvocationDocuments'], ['usage.md'])
        self.assertEqual(invoked['percent'], baseline['percent'])
        self.assertEqual(roles[0]['basis'], 'written-documentation-invocation')
        self.assertEqual((roles[0]['state'], row['exact'], row['unknown']), ('CANDIDATE', None, 2))

    def test_partial_knowledge_and_observation_only(self):
        counts = self.owner.reading(100, 65, 10)
        self.assertEqual(counts['bounds'], [65, 90])
        self.assertEqual((counts['exact'], counts['unknown'], counts['evidenceCoverage']), (None, 25, 75))
        self.assertEqual(counts['band'], 'UNKNOWN')
        self.assertEqual(self.owner.reading(3, 1, 1)['bounds'], [33.3333, 66.6667])
        self.assertEqual(self.owner.reading(8, 0, 0)['bounds'], [0, 100])
        self.assertIsNone(self.owner.reading(0, 0, 0)['bounds'])
        with self.assertRaises(ValueError):
            self.owner.reading(3, 2, 2)

    def test_overlapping_fixtures_keep_stronger_proof_and_export_no_conflicting_credit(self):
        from unittest.mock import patch
        from freshness_share import export

        units = [dict(ordinal=1, observation='UNRESOLVED'), dict(ordinal=2, observation='DIRECTLY_UNREACHABLE')]
        measured = dict(sites=2, units=units)

        def collect(kinds):
            receipts = []
            controls = []
            for index, kind in kinds:
                receipt = dict(fixture=str(index), sha256=str(index)*64, sites=[1, 2],
                               captureCommit='test', continuity='CURRENT_CAPTURE')
                receipts.append(receipt)
                controls.append((dict(kind=kind, fixture=str(index)), {}, {}, {1, 2}, receipt))
            runtime = dict(hits={1, 2}, receipts=receipts, effects={}, controls=controls)
            with patch.object(self.owner, 'verified_effects', side_effect=lambda _, capture, *args: {
                    n: dict(kind=capture['kind'], fixture=capture['fixture']) for n in (1, 2)}):
                witnesses = self.owner.collect_effects(None, measured, runtime)
            return runtime, witnesses

        kinds = [(1, 'NECESSARY_FOR_TESTED_BEHAVIOR'), (2, 'VERIFIED_BEHAVIORAL_CONTRIBUTION')]
        runtime, witnesses = collect(kinds)
        flipped, other_witnesses = collect(kinds[::-1])
        self.assertEqual(witnesses, other_witnesses)
        self.assertEqual(runtime['effects'], flipped['effects'])
        self.assertEqual(runtime['effects'][1]['kind'], kinds[0][1])
        self.assertEqual([row['fixture'] for row in witnesses[1]], ['1', '2'])
        self.assertEqual(len(witnesses[2]), 2)
        self.assertNotIn(2, runtime['effects'])
        assessment = self.owner.combine(measured, runtime)
        self.assertEqual((assessment['useful'], assessment['dead'], assessment['unknown']), (1, 0, 1))
        self.assertEqual(assessment['conflicts'], [2])
        self.assertEqual([r['verifiedEffects'] for r in runtime['receipts']], [[1], [1]])
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / 'observations.json'
            export(output, 'test', {'source.py': runtime}, {'source.py': 'rev'})
            cell = json.loads(output.read_bytes())['cells']['source.py']
            self.assertEqual(cell['hits'], [1, 2])
            self.assertEqual(cell['effects'], [1])

    def test_function_span_does_not_inherit_proof_from_other_functions(self):
        from flow_evidence import python_sites, written_function_span
        from review_pack_measurement import StatementUnits

        source = ('def outside():\n    return 1\n    print(0)\n'
                  'class Owner:\n    def work(self):\n        value = 1\n        return value\n        print(0)\n'
                  '    def other(self):\n        return 2\n')
        measured = StatementUnits._report('python', python_sites(source, include_units=True))
        runtime = dict(hits={1, 3, 5, 6}, effects={n: {} for n in (1, 3, 5, 6)})
        scope = self.owner.function_reading('Owner.work', written_function_span(source, 'Owner.work'),
                                            measured, runtime)
        self.assertEqual(scope['siteOrdinals'], [3, 4, 5])
        self.assertEqual((scope['sites'], scope['useful'], scope['dead'], scope['unknown'], scope['observed']),
                         (3, 1, 0, 2, 2))
        self.assertEqual(scope['conflicts'], [5])
        self.assertEqual(scope['siteEvidence']['unobservedUnknown'], 1)
        self.assertEqual(self.owner.combine(measured, runtime)['sites'], 6)

    def test_exact_thresholds_do_not_round_into_better_bands(self):
        cases = {100:'FULLY_FRESH', 99:'MAINTAINABLE', 55:'MAINTAINABLE', 54:'NEEDS_ACTION',
                 50:'NEEDS_ACTION', 49:'RISK', 21:'RISK', 20:'PRACTICALLY_DEAD', 0:'PRACTICALLY_DEAD'}
        for n, expected in cases.items():
            row = self.owner.reading(100, n, 100-n)
            self.assertEqual((row['exact'], row['band']), (n, expected))
        self.assertEqual(self.owner.reading(10000, 5499, 4501)['band'], 'NEEDS_ACTION')

    def test_query_matches_exact_folder_and_commit_and_preserves_unknown(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder)
            git(repo, 'init', '-q')
            git(repo, 'config', 'core.autocrlf', 'false')
            for name, raw in {'src/a.py':'def f():\n    return 1\n    print(2)\n',
                              'src/b.cjs':'function handler(){ throw Error(); log(); }',
                              'src/broken.js':'function (', 'src/empty.py':'# comment',
                              'src2/c.py':'print(1)', 'vendor/ext.js':'run()', 'README.md':'hi'}.items():
                path = repo/name
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(raw.encode())
            def commit():
                git(repo, 'add', '.')
                git(repo, '-c', 'user.name=Fixture', '-c', 'user.email=test@example.invalid',
                    '-c', 'commit.gpgsign=false', 'commit', '-qm', 'fixture')
            def report(*args):
                return self.owner.report(self.parse('--repo', str(repo), *args))
            commit()
            baseline = report('--folder', 'src')
            self.assertEqual((baseline['cellsWithBounds'], baseline['cellsWithVerdicts']), (2, 2))
            rows = baseline['rows']
            self.assertEqual(len(rows), 4)
            for row in rows[:2]:
                self.assertEqual((row['sites'], row['dead'], row['bounds']), (2, 1, [0, 50]))
                self.assertEqual(row['band'], 'UNKNOWN')
                self.assertTrue(row['evidence']['unreachable'])
            self.assertIn('f', rows[0]['evidence']['unusedCandidates'])
            self.assertTrue(all(r['bounds'] is None for r in rows[2:]))
            worst = report('--worst', '1')
            self.assertEqual((worst['rows'][0]['path'], worst['files']), ('src/a.py', 6))
            self.assertEqual(worst['distribution']['UNKNOWN'], 6)
            self.assertEqual(report('--file', 'src/a.py')['rows'], rows[:1])
            scoped = report('--file', 'src/a.py', '--function', 'f')
            function = scoped['functionReading']
            self.assertEqual(function['name'], 'f')
            self.assertEqual(function['siteOrdinals'], [1, 2])
            self.assertEqual((function['sites'], function['dead'], function['bounds']), (2, 1, [0, 50]))
            self.assertEqual(scoped['rows'], rows[:1])
            with self.assertRaisesRegex(ValueError, 'written function'):
                report('--file', 'src/a.py', '--function', 'missing')
            with self.assertRaisesRegex(ValueError, 'Python file'):
                report('--file', 'src/b.cjs', '--function', 'handler')
            cohort = report('--file', 'src/b.cjs', '--file', 'src/a.py')
            self.assertEqual(cohort['rows'], rows[:2])
            self.assertEqual({k:cohort['totals'][k] for k in ('sites','dead','unknown')},
                             {'sites':4,'dead':2,'unknown':2})
            with self.assertRaisesRegex(ValueError, 'distinct'):
                report('--file', 'src/a.py', '--file', 'src/a.py')
            with self.assertRaisesRegex(ValueError, 'outside first-party'):
                report('--file', 'src/a.py', '--file', 'vendor/ext.js')
            with self.assertRaises(ValueError):
                report('--folder', 'missing')
            (repo/'src/a.py').write_bytes(b'print(1)')
            self.assertEqual(report('src/a.py')['rows'][0]['revision'], rows[0]['revision'])
            commit()
            new = report('src/a.py')['rows'][0]
            self.assertNotEqual(new['revision'], rows[0]['revision'])
            self.assertEqual((new['dead'], new['useful'], new['unknown']), (0, 0, 1))
            out = StringIO()
            with redirect_stdout(out):
                self.owner.cli(self.parse('--repo', str(repo), '--file', 'src/a.py', '--summary'))
            self.assertIn('sites=1 useful=0 dead=0 unknown=1 observed=0', out.getvalue())
            self.assertIn('No statement usefulness or dead-code verdict established', out.getvalue())
            self.assertIn('Files with enumerated sites: 1/1; files with at least one verified useful or dead site: 0/1.', out.getvalue())
            self.assertIn('File inventory states (enumeration only):', out.getvalue())
            self.assertNotIn('Files measured:', out.getvalue())
            unknown = report('--file', 'src/a.py', '--file', 'src/empty.py', '--file', 'src/broken.js')
            self.assertEqual((unknown['files'], unknown['cellsWithBounds'], unknown['cellsWithVerdicts']), (3, 1, 0))
            self.assertEqual(unknown['distribution']['UNKNOWN'], 3)
            self.assertNotIn(new['revision'], out.getvalue())
            candidate = 'tests/fixture/test_lane.py'
            (repo / candidate).parent.mkdir(parents=True)
            (repo / candidate).write_text('import unittest\nclass TestLane(unittest.TestCase):\n'
                                          '    def test_contract(self): self.assertEqual(1, 1)\n', encoding='utf-8')
            (repo / 'notes.py').write_text("example = 'discover -s tests/fixture'\n", encoding='utf-8')
            commit()
            row = report('--file', candidate)['rows'][0]
            self.assertEqual(row['evidence']['testRunner']['state'], 'UNKNOWN')
            self.assertEqual(row['estimate']['priorBasis'], 'test-lane-unverified')
            (repo / 'package.json').write_text(json.dumps({'scripts': {
                'test': 'python -m unittest discover -s tests/fixture'}}), encoding='utf-8')
            commit()
            row = report('--file', candidate)['rows'][0]
            self.assertEqual(row['evidence']['testRunner']['state'], 'COVERED')
            self.assertEqual(row['estimate']['priorBasis'], 'written-test-route-candidate')
            self.assertIn('execution not established', row['evidence']['testRunner']['reason'])
            self.assertEqual((row['observed'], row['useful']), (0, 0))


    def test_assertion_controls_accept_only_the_named_failure(self):
        from freshness_effects import detected
        self.assertTrue(detected(1, 'Error: ASSERT FAILED: missing warning\n    at f (run.js:61:2)', 'run.js', 61, 'missing warning'))
        for code, text in [(0, 'Error: ASSERT FAILED: missing warning'), (1, 'other failure'),
                           (1, 'Error: ASSERT FAILED: wrong thing\n    at f (run.js:61:2)'),
                           (1, 'Error: ASSERT FAILED: missing warning\n    at f (run.js:62:2)')]:
            self.assertFalse(detected(code, text, 'run.js', 61, 'missing warning'))

    def test_python_contrast_proves_only_the_matching_statement_and_assertion(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from freshness_effects import CONTROLS, contrasts, detected_python, fingerprint, verified_effects
        from flow_evidence import python_sites
        from review_pack_measurement import StatementUnits
        from runtime_python_trace import Trace, match

        source = 'tools/dex/freshness_estimate.py'
        dependency = 'tools/dex/classification.py'
        entry = 'fixture/check.py'
        message = 'a compatibility alias must not be treated like an unreferenced file'
        raw = (Path(__file__).resolve().parent / 'freshness_estimate.py').read_bytes().replace(b'\r\n', b'\n')
        inputs = {source: raw, entry: (
            'import sys\n'
            'sys.path.insert(0, "tools/dex")\n'
            'from freshness_estimate import prior\n'
            'assert prior({"reexportOnly": True}, {}, "shim.py") == (0.6, "compatibility-alias"), ' + repr(message)
            + '\nprint("DEX_ALIAS_FIXTURE_OK")\n').encode()}
        inputs[dependency] = (Path(__file__).resolve().parents[2] / dependency).read_bytes().replace(b'\r\n', b'\n')
        policy = dict(entry=entry, sources=[source], dependencies=[dependency], collector='python',
                      marker='DEX_ALIAS_FIXTURE_OK', effectKind='NECESSARY_FOR_TESTED_BEHAVIOR')
        anchor = "return PRIORS['compat_alias'], 'compatibility-alias'"
        pin = fingerprint(policy, inputs)
        with patch.dict(CONTROLS, {'python-alias-fixture': (pin, ((None, anchor, 'pass', None, message),))}):
            effects = contrasts('python-alias-fixture', policy, inputs)
            self.assertEqual(len(effects), 1)
            scope = StatementUnits._report('python', python_sites(raw.decode(), include_units=True))
            data = dict(fixture='python-alias-fixture', contrasts=effects)
            snap = SimpleNamespace(text={path: body.decode() for path, body in inputs.items()})
            effects_by_site = verified_effects(snap, data, policy, {'path': source}, scope['units'])
            ordinal, = effects_by_site
            proof = effects_by_site[ordinal]
            self.assertEqual(self.owner.combine(scope, {'effects': effects_by_site})['useful'], 0)
            with tempfile.TemporaryDirectory() as folder:
                exact = Path(folder) / 'freshness_estimate.py'
                exact.write_bytes(raw)
                namespace = {}
                exec(compile(raw, str(exact), 'exec', dont_inherit=True), namespace)
                trace = Trace([(source, exact, raw)])
                result = trace.run(lambda: namespace['prior']({'reexportOnly': True}, {}, 'shim.py'))
                self.assertEqual(result, (0.6, 'compatibility-alias'))
            hits = set(match(scope['units'], [list(event) for event in trace.events[source]]))
            self.assertIn(ordinal, hits)
            self.assertEqual(self.owner.combine(scope, {'effects': effects_by_site, 'hits': hits})['useful'], 1)
            self.assertEqual(proof['kind'], 'NECESSARY_FOR_TESTED_BEHAVIOR')
            self.assertEqual(proof['expectedFailure'], message)
            plain = '  File "fixture/check.py", line 4, in <module>\nAssertionError: ' + message
            self.assertTrue(detected_python(1, plain, Path(entry), 4, message))
            self.assertFalse(detected_python(1, plain, Path('other/check.py'), 4, message))
            self.assertFalse(detected_python(1, plain, Path(entry), 5, message))
            self.assertFalse(detected_python(1, plain.replace('AssertionError:', 'ValueError:'), Path(entry), 4, message))
            self.assertFalse(detected_python(0, plain, Path(entry), 4, message))
            self.assertEqual(contrasts('python-alias-fixture', policy, dict(inputs, **{entry: inputs[entry] + b'# edit'})), [])
            self.assertEqual(contrasts('python-alias-fixture', policy, dict(inputs, **{dependency: inputs[dependency] + b'# edit'})), [])

    def test_reviewed_contrasts_fail_at_expected_assertions_and_invalidate_on_edit(self):
        from freshness_effects import CONTROLS, contrasts, reviewed
        from qualification_capture import CATALOG, ROOT
        policies = json.loads((ROOT/CATALOG).read_bytes())['fixtures']
        self.assertIn('audioflix-state-recovery', CONTROLS)
        for name, (_, controls) in CONTROLS.items():
            policy = policies[name]
            if policy['collector'] == 'browser':
                continue  # exercised by the explicit browser capture, not native unit tests
            files = {p:(ROOT/p).read_bytes() for p in [policy['entry'], *policy['sources'], *policy['dependencies']]}
            with self.subTest(name=name):
                _, _, resolved = reviewed(name, policy, files.__getitem__)
                self.assertEqual(len(resolved), len(controls))
                self.assertEqual([r['assertion'] for r in contrasts(name, policy, files)], [r[3] for r in resolved])
                files[policy['entry']] += b'// changed'
                self.assertEqual(contrasts(name, policy, files), [])

    def test_isolated_browser_control_resolves_checkout_dependencies_for_both_runs(self):
        import os
        from types import SimpleNamespace
        from unittest.mock import patch
        from freshness_effects import CONTROLS, contrasts, fingerprint
        from qualification_capture import ROOT

        files = {'fixture.js': b'require("playwright")', 'effect.js': b'draw();'}
        policy = dict(entry='fixture.js', sources=['effect.js'], dependencies=[], collector='browser',
                      effectSource='effect.js', marker='OK', browserArgs=['--canvas-only'])
        control = (fingerprint(policy, files), ((1, 'draw();', ';', 1, 'lost pixel'),))
        # Replacing the mapping avoids losing empty Git values in Windows' native environment.
        with patch.dict(CONTROLS, demo=control), patch.object(os, 'environ', {'NODE_PATH': 'unrelated'}), \
                patch('freshness_effects.subprocess.run', side_effect=[
                    SimpleNamespace(returncode=0, stdout='OK'),
                    SimpleNamespace(returncode=1, stderr='unexpected error')]) as run:
            self.assertEqual(contrasts('demo', policy, files), [])
            self.assertEqual(run.call_count, 2)
            for call in run.call_args_list:
                self.assertNotEqual(call.kwargs['cwd'], ROOT)
                self.assertEqual(call.kwargs['env']['NODE_PATH'], str(ROOT / 'node_modules'))
            self.assertEqual(os.environ['NODE_PATH'], 'unrelated')

    def test_matrix_control_targets_only_the_exact_observed_source(self):
        from types import SimpleNamespace
        from freshness_effects import CONTROLS, contrasts, detected, reviewed, unique_line, verified_effects
        from qualification_capture import CATALOG, ROOT

        name = 'matrix-workshop-canvas'
        policy = json.loads((ROOT/CATALOG).read_bytes())['fixtures'][name]
        source, fixture = policy['effectSource'], policy['entry']
        paths = [fixture, *policy['sources'], *policy['dependencies']]
        files = {p:(ROOT/p).read_text(encoding='utf-8') for p in paths}
        current_policy, current_files = policy, files
        review = reviewed(name, policy, lambda path: files[path].encode())
        if review is None:
            # Stale reviews must refuse current inputs, not be rewritten to pass.
            self.assertEqual(contrasts(name, policy, {p:v.encode() for p,v in files.items()}), [])
            pin = CONTROLS[name][0]
            revision = git(ROOT, 'log', '-1', '--format=%H', '-S', pin, '--',
                           'tools/dex/freshness_effects.py').decode().strip()
            self.assertTrue(revision, 'Reviewed control origin must be available in Git')
            policy = json.loads(git(ROOT, 'show', f'{revision}:{CATALOG}'))['fixtures'][name]
            source, fixture = policy['effectSource'], policy['entry']
            paths = [fixture, *policy['sources'], *policy['dependencies']]
            files = {p:git(ROOT, 'show', f'{revision}:{p}').decode() for p in paths}
            review = reviewed(name, policy, lambda path: files[path].encode())
            self.assertIsNotNone(review, 'Historical control must match its exact reviewed inputs')
        _, pin, ((line, before, _, assertion, message),) = review
        self.assertEqual(unique_line(b'// comment\n' + files[source].encode(), before), line + 1)
        self.assertIsNone(unique_line(files[source].encode() + b'\n' + before.encode(), before))
        result = dict(line=line, assertion=assertion, inputsSha256=pin)
        capture = dict(fixture=name, contrasts=[result], environment=dict(statementPoints=True))
        measured = [dict(ordinal=5, line=line)]
        snap = SimpleNamespace(text=files)
        if current_files is not files:
            self.assertEqual(verified_effects(SimpleNamespace(text=current_files), capture, current_policy,
                                              {'path':current_policy['effectSource']}, measured), {})
        self.assertEqual(verified_effects(snap, capture, policy, {'path':source}, measured)[5]['kind'],
                         'NECESSARY_FOR_TESTED_BEHAVIOR')
        self.assertEqual(verified_effects(snap, capture, policy, {'path':policy['sources'][0]}, measured), {})
        self.assertEqual(verified_effects(snap, dict(capture, environment={}), policy, {'path':source}, measured), {})
        self.assertEqual(verified_effects(snap, capture, policy, {'path':source}, measured + [dict(ordinal=6, line=line)]), {})
        files[fixture] += '\n// fixture changed'
        self.assertEqual(verified_effects(snap, capture, policy, {'path':source}, measured), {})
        self.assertTrue(detected(1, f'Error: {message}\n at observeCanvasFixture (C:/space/{fixture}:{assertion}:15)',
                                 Path(fixture).name, assertion, message, browser=True))
        self.assertFalse(detected(1, f'Error: {message}\n at wrong (C:/space/{fixture}:{assertion+1}:15)',
                                  Path(fixture).name, assertion, message, browser=True))

    def test_observed_statements_require_a_matched_effect(self):
        measured = dict(sites=3, units=[dict(ordinal=i, observation='UNRESOLVED') for i in range(1, 4)])
        observed = dict(hits={1, 2}, effects={2: 'assertion'}, receipts=['a'])
        row = self.owner.combine(measured, observed)
        self.assertEqual((row['observed'], row['useful'], row['unknown']), (2, 1, 2))
        self.assertEqual(row['band'], 'UNKNOWN')
        measured['units'][1]['observation'] = 'DIRECTLY_UNREACHABLE'
        row = self.owner.combine(measured, observed)
        self.assertEqual(row['conflicts'], [2])
        self.assertEqual((row['dead'], row['useful'], row['unknown']), (0, 0, 3))

    def test_measurement_cache_matches_cold_and_invalidates_on_blob_change(self):
        import freshness_share
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            git(repo, 'init')
            git(repo, 'config', 'user.email', 'test@example.com')
            git(repo, 'config', 'user.name', 'Test')
            (repo / 'app').mkdir()
            (repo / 'app/mod.py').write_text('def run():\n    return 1\n', encoding='utf-8')
            git(repo, 'add', 'app/mod.py')
            git(repo, 'commit', '-q', '-m', 'init')
            args = self.parse('--repo', str(repo), 'app/mod.py')
            cold = self.owner.report(args)
            cache_file = repo / freshness_share.CACHE_PATH
            self.assertTrue(cache_file.exists())
            warm = self.owner.report(args)
            self.assertEqual(cold, warm)
            (repo / 'app/mod.py').write_text('def run():\n    x = 1\n    return x + 1\n', encoding='utf-8')
            git(repo, 'add', 'app/mod.py')
            git(repo, 'commit', '-q', '-m', 'update')
            updated = self.owner.report(args)
            self.assertGreater(updated['rows'][0]['sites'], cold['rows'][0]['sites'])
            cache_file.write_text('{corrupt', encoding='utf-8')
            self.assertEqual(updated, self.owner.report(args))


if __name__ == '__main__':
    unittest.main()
