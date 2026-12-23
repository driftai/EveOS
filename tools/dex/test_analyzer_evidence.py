"""Fixture contracts for advisory analyzer observations keyed by draft cell identity."""
from contextlib import redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import analyzer_evidence as analyzers
import dex
import qualification_capture as capture
from identity import identity
from runtime_statement_evidence import SCHEMA as RECEIPT_SCHEMA
from snapshot import git

SHARED = ''.join('const value%d = compute(%d, "shared");\n' % (i, i) for i in range(24))
MARKED = '// @dex-id: 8d7f6b1e-2c4a-4f0e-9b7d-1a2b3c4d5e6f\nmodule.exports = 1;\n'


class AnalyzerEvidence(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repo = self.root/'repo'
        self.repo.mkdir()
        git(self.repo, 'init', '-q')
        git(self.repo, 'config', 'core.autocrlf', 'false')
        files = {
            'package.json': json.dumps({'scripts': {
                'test': 'node --test tests/*.test.js',
                'test:py': "python -B -m unittest discover -s pytests -p 'test_*.py'",
                'smoke': 'node tools/smoke/run.js'}}),
            'tests/a.test.js': "require('assert');\n",
            'pytests/test_x.py': 'import unittest\n',
            'tools/smoke/run.js': "const list = ['one_smoke.js'];\n",
            'tools/smoke/one_smoke.js': "require('./one_smoke.helpers.js');\n// See one_smoke_support for a separate diagnostic.\n",
            'tools/smoke/one_smoke_support.js': 'module.exports = {};\n',
            'tools/smoke/one_smoke.helpers.js': 'module.exports = {};\n',
            'orphan/test_lost.py': 'import unittest\n',
            'manual/test_doc.py': 'import unittest\n',
            'README.md': 'Run `python manual/test_doc.py` by hand.\n',
            'lib/loader.js': "load('x.test.js');\n",
            'other/x.test.js': 'module.exports = 2;\n',
            'dup_a.js': SHARED, 'dup_b.js': SHARED + 'const extra = 1;\n',
            'lib/mod.py': 'def used_fn():\n    pass\n\n\ndef orphan_fn():\n    pass\n',
            'lib/caller.py': 'from mod import used_fn\nused_fn()\n',
            'marked.js': MARKED,
        }
        for name, text in files.items():
            path = self.repo/name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode())
        git(self.repo, 'add', '.')
        git(self.repo, '-c', 'user.email=fixture@example.invalid', '-c', 'user.name=Fixture',
            '-c', 'commit.gpgsign=false', 'commit', '-qm', 'fixture')
        self.commit = git(self.repo, 'rev-parse', 'HEAD').decode().strip()

    def run_dex(self, *argv):
        output = io.StringIO()
        with patch.object(sys, 'argv', ['dex.py', *argv]), redirect_stdout(output):
            dex.main()
        return output.getvalue()

    def test_runner_states_are_advisory_and_unknown_stays_legitimate(self):
        snap, results = analyzers.measure(self.repo)
        state = {p: r['test-runner']['state'] for p, r in results.items() if 'test-runner' in r}
        self.assertEqual(state['tests/a.test.js'], 'COVERED')
        self.assertEqual(state['pytests/test_x.py'], 'COVERED')
        self.assertEqual(state['tools/smoke/one_smoke.js'], 'COVERED')
        self.assertEqual(results['tools/smoke/one_smoke.helpers.js']['test-runner']['lanes'],
                         ['runner-list:tools/smoke/one_smoke.js'])
        self.assertEqual(state['tools/smoke/one_smoke_support.js'], 'UNKNOWN')
        self.assertEqual(results['tools/smoke/one_smoke_support.js']['test-runner']['lanes'], [])
        self.assertEqual(results['tools/smoke/one_smoke_support.js']['references']['sample'],
                         ['tools/smoke/one_smoke.js'])
        self.assertEqual(state['orphan/test_lost.py'], 'NO_RUNNER')
        self.assertEqual(state['manual/test_doc.py'], 'MANUAL_ONLY')
        self.assertEqual(state['other/x.test.js'], 'UNKNOWN')
        self.assertNotIn('test-runner', results['lib/mod.py'])
        self.assertEqual(snap.commit, self.commit)

    def test_references_duplicates_and_symbols(self):
        _, results = analyzers.measure(self.repo)
        self.assertEqual(results['orphan/test_lost.py']['references']['referencingFiles'], 0)
        self.assertEqual(results['lib/mod.py']['references']['sample'], ['lib/caller.py'])
        self.assertEqual(results['manual/test_doc.py']['references']['documentationFiles'], 1)
        dup = results['dup_a.js']['duplicates']
        self.assertEqual(dup['peers'][0]['path'], 'dup_b.js')
        self.assertEqual(dup['duplicatedLines'], 24)
        self.assertNotIn('duplicates', results['lib/caller.py'])
        self.assertEqual(results['lib/mod.py']['python-symbols']['unreferenced'], ['orphan_fn'])

    def commit_review_fixture(self):
        git(self.repo, 'add', '.')
        git(self.repo, '-c', 'user.email=fixture@example.invalid', '-c', 'user.name=Fixture',
            '-c', 'commit.gpgsign=false', 'commit', '-qm', 'change')
        return git(self.repo, 'rev-parse', 'HEAD').decode().strip()

    def record_duplicate_review(self, review):
        path = self.repo/analyzers.DUPLICATE_REVIEW_DATA
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(
            dict(schema='eveos.dex.duplicate-review-context.v1', reviews=[review])))
        self.commit_review_fixture()

    def test_duplicate_review_is_symmetric_advisory_and_reopens_after_changes(self):
        review = dict(sources=['dup_a.js', 'dup_b.js'], tests=['tests/a.test.js'],
                      disposition='intentional-redundancy', reviewedAt=self.commit,
                      contract='Keep the scoped result when the primary is unavailable.',
                      roles={'dup_b.js': 'contains-fallback'})

        def read(path='dup_a.js', ref='HEAD'):
            _, rows = analyzers.measure(self.repo, ref, paths={path})
            return rows[path]['duplicates']

        baseline = read()
        self.assertNotIn('review', baseline['peers'][0])
        self.record_duplicate_review(review)
        for path in ('dup_a.js', 'dup_b.js'):
            data = read(path)
            self.assertEqual(data['duplicatedLines'], baseline['duplicatedLines'])
            self.assertEqual(data['peers'][0]['review']['disposition'], 'intentional-redundancy')
            self.assertEqual(data['peers'][0]['review']['roles'], {'dup_b.js': 'contains-fallback'})

        (self.repo/'README.md').write_text('Unrelated documentation.')
        self.commit_review_fixture()
        self.assertEqual(read()['peers'][0]['review']['state'], 'REVIEWED_DISTINCT_CONTRACT')

        fixture = self.repo/review['tests'][0]
        original = fixture.read_bytes()
        fixture.write_text('throw new Error("changed contract");')
        self.commit_review_fixture()
        self.assertEqual(read()['peers'][0]['review']['state'], 'REASSESS_CHANGED_INPUTS')
        fixture.write_bytes(original)
        self.commit_review_fixture()
        self.assertEqual(read()['peers'][0]['review']['disposition'], 'unresolved')

        self.assertNotIn('review', read(ref=self.commit)['peers'][0])
        self.record_duplicate_review(dict(review, reviewedAt='f'*40))
        self.assertEqual(read('dup_b.js')['peers'][0]['review']['state'], 'REVIEW_HISTORY_UNAVAILABLE')

    def test_completed_consolidation_remains_visible_but_is_not_a_duplicate(self):
        (self.repo/'dup_b.js').write_text("require('./dup_a.js');")
        after = self.commit_review_fixture()
        review = dict(sources=['dup_a.js', 'dup_b.js'], tests=['tests/a.test.js'],
                      replacement='dup_a.js', beforeCommit=self.commit, reviewedAt=after,
                      disposition='avoidable-duplication', contract='One shared renderer keeps both calling paths.')
        self.record_duplicate_review(review)
        snap, results = analyzers.measure(self.repo)
        for path in review['sources']:
            self.assertNotIn('duplicates', results[path])
            self.assertEqual(results[path]['duplicate-remediation']['reviews'][0]['state'], 'REVIEWED_CONSOLIDATION')
        self.assertEqual(analyzers.summarize(snap, results)['duplicateCells'], 0)
        (self.repo/'dup_a.js').write_text('const replacement = true;')
        self.commit_review_fixture()
        _, results = analyzers.measure(self.repo)
        self.assertEqual(results['dup_b.js']['duplicate-remediation']['reviews'][0]['disposition'], 'unresolved')

    def test_leads_rank_candidates_without_turning_them_into_verdicts(self):
        def read(*args):
            return json.loads(self.run_dex('leads', '--repo', str(self.repo), '--json', *args))

        # Working changes are not evidence for a committed snapshot.
        (self.repo/'dup_b.js').write_text('uncommitted')
        report = read('--limit', '1')
        self.assertEqual(report['commit'], self.commit)
        self.assertEqual(report['qualification'], 'NOT_ASSESSED')
        self.assertEqual(report['leadCounts']['duplicate-overlap'], 1)
        self.assertEqual(len(report['leads']), 1)
        self.assertGreater(report['omitted'], 0)
        by_path = read('--prefix', 'dup_b.js')['leads']
        self.assertEqual([(row['paths'], row['status']) for row in by_path],
                         [(['dup_a.js', 'dup_b.js'], 'CANDIDATE')])
        self.assertEqual(len(by_path[0]['sources']), 2)
        missing_lane = read('--kind', 'test-lane-gap')['leads']
        self.assertEqual([row['paths'] for row in missing_lane], [['orphan/test_lost.py']])
        self.assertEqual(missing_lane[0]['investigationTests'], ['orphan/test_lost.py'])
        with self.assertRaisesRegex(ValueError, 'tracked file or directory'):
            read('--prefix', 'orph')
        self.assertEqual(read('--prefix', 'README.md')['leads'], [])

    def test_historical_lead_points_impact_at_the_analyzed_commit(self):
        (self.repo/'dup_b.js').write_text('const replacement = true;\n')
        newer = self.commit_review_fixture()
        output = self.run_dex('leads', '--repo', str(self.repo), '--ref', self.commit,
                              '--kind', 'duplicate-overlap', '--prefix', 'dup_b.js')
        self.assertIn('dup_a.js + dup_b.js', output)
        self.assertIn(f'dex.py impact --ref {self.commit} --paths', output)
        self.assertNotIn(newer, output)

    def test_filtered_leads_use_only_their_own_analyzer_with_identical_results(self):
        import leads
        from checkout_discovery import CheckoutView

        snapshot, evidence = analyzers.measure(self.repo)
        view = CheckoutView(self.repo, snapshot.commit)
        calls_by_kind = {
            None: ('duplicates', 'token_index', 'references', 'lane_coverage', 'test_runner', 'python_symbols'),
            'duplicate-overlap': ('duplicates',),
            'python-symbol': ('token_index', 'python_symbols'),
            'test-lane-gap': ('token_index', 'references', 'lane_coverage', 'test_runner'),
        }
        analyzers_used = {name for calls in calls_by_kind.values() for name in calls}
        for kind, expected_calls in calls_by_kind.items():
            with self.subTest(kind=kind):
                from contextlib import ExitStack
                with ExitStack() as stack:
                    spies = {name: stack.enter_context(patch.object(leads, name, wraps=getattr(leads, name)))
                             for name in analyzers_used}
                    actual, selected = leads.lead_evidence(self.repo, 'HEAD', kind)
                    self.assertEqual({name for name, spy in spies.items() if spy.called}, set(expected_calls))
                old = leads.shortlist(snapshot, evidence, view, kind=kind)
                new = leads.shortlist(actual, selected, view, kind=kind)
                self.assertEqual(new, old)

    def test_symbol_lead_names_declared_owner_but_keeps_retirement_unresolved(self):
        (self.repo/'lib/route_owner.py').write_text(
            'def construct(*args, **kwargs):\n    return args, kwargs\n')
        (self.repo/'lib/wrappers.py').write_text(
            'def compat_route(*args, **kwargs):\n'
            '    from route_owner import construct\n'
            '    return construct(*args, **kwargs)\n\n'
            'def transformed_route(value):\n'
            '    from route_owner import construct\n'
            '    return construct(value) + value\n\n'
            'def missing_owner_route(value):\n'
            '    from external_module import construct\n'
            '    return construct(value)\n\n'
            'def documented_compat_hook():\n'
            '    """Compatibility hook for callers outside the checkout."""\n'
            '    return None\n\n'
            'def ordinary_helper():\n'
            '    """Return data for the compatibility matrix."""\n'
            '    return None\n')
        self.commit_review_fixture()
        report = json.loads(self.run_dex('leads', '--repo', str(self.repo), '--json',
                                         '--prefix', 'lib/wrappers.py', '--kind', 'python-symbol'))
        lead, = report['leads']
        self.assertEqual(lead['status'], 'UNRESOLVED')
        self.assertIn('transformed_route', lead['symbols'])
        self.assertIn('missing_owner_route', lead['symbols'])
        self.assertEqual(lead['documentedCompatibility'], [
            dict(symbol='documented_compat_hook', line=13, basis='DOCSTRING_DECLARATION_ONLY')])
        binding, = lead['writtenDelegations']
        self.assertEqual(binding, dict(wrapper='compat_route', ownerPath='lib/route_owner.py',
                                       ownerSymbol='construct', line=3, basis='WRITTEN_DELEGATION_ONLY'))

    def test_symbol_lead_points_to_same_file_call_without_claiming_equivalence(self):
        (self.repo/'lib/projection.py').write_text(
            'def owner(value):\n    return [value]\n\n'
            'def replaced(value):\n    return [value]\n\n'
            'replaced = dict\n\n'
            'def projected(value):\n    rows = owner(value)\n    return len(rows)\n\n'
            'def compares(value):\n    return owner(value) == [value]\n\n'
            'def shadowed(owner, value):\n    return owner(value)\n\n'
            'def rebound(value):\n    return replaced(value)\n')
        self.commit_review_fixture()
        report = json.loads(self.run_dex('leads', '--repo', str(self.repo), '--json',
                                         '--prefix', 'lib/projection.py', '--kind', 'python-symbol'))
        lead, = report['leads']
        self.assertEqual(lead['status'], 'UNRESOLVED')
        self.assertEqual([(h['symbol'], h['target'], h['basis']) for h in lead['sameFileCalls']], [
            ('projected', 'owner', 'WRITTEN_CALL_ONLY'),
            ('compares', 'owner', 'WRITTEN_CALL_ONLY'),
        ])

    def test_leads_preserve_retained_fallback_and_reopen_changed_review(self):
        review = dict(sources=['dup_a.js', 'dup_b.js'], tests=['tests/a.test.js'],
                      disposition='intentional-redundancy', reviewedAt=self.commit,
                      contract='Keep the scoped result when the primary is unavailable.')
        self.record_duplicate_review(review)

        def read():
            return json.loads(self.run_dex('leads', '--repo', str(self.repo), '--json',
                                           '--kind', 'duplicate-overlap'))

        report = read()
        self.assertEqual(report['leads'], [])
        self.assertEqual(report['reviewedCount'], 1)
        self.assertEqual(report['reviewed'][0]['review']['disposition'], 'intentional-redundancy')
        (self.repo/'tests/a.test.js').write_text('throw new Error("changed contract");')
        self.commit_review_fixture()
        report = read()
        self.assertEqual(report['reviewedCount'], 0)
        self.assertEqual(report['leads'][0]['status'], 'REASSESS')
        self.assertIn('tests/a.test.js', report['leads'][0]['investigationTests'])
        fixture = report['leads'][0]['testEvidence'][0]
        self.assertEqual(fixture['path'], 'tests/a.test.js')
        self.assertIn('retained-review-reference', fixture['basis'])
        self.assertTrue(fixture['tracked'])

        self.record_duplicate_review(dict(review, reviewedAt='f'*40))
        unknown = read()['leads'][0]
        self.assertEqual(unknown['status'], 'HISTORY_UNKNOWN')
        self.assertIn('not known changed', unknown['nextStep'])

    def test_leads_keep_review_through_long_linear_history_without_changing_native_bound(self):
        from historical_qualification_evidence import linear_changes

        review = dict(sources=['dup_a.js', 'dup_b.js'], tests=['tests/a.test.js'],
                      disposition='intentional-redundancy', reviewedAt=self.commit,
                      contract='Keep the scoped result when the primary is unavailable.')
        self.record_duplicate_review(review)
        current = git(self.repo, 'rev-parse', 'HEAD').decode().strip()
        tree = git(self.repo, 'rev-parse', 'HEAD^{tree}').decode().strip()

        def empty_with_parents(*parents):
            args = [arg for parent in parents for arg in ('-p', parent)]
            return git(self.repo, '-c', 'user.email=fixture@example.invalid', '-c', 'user.name=Fixture',
                       '-c', 'commit.gpgsign=false', 'commit-tree', tree, *args, '-m', 'unchanged').decode().strip()

        for _ in range(65):
            current = empty_with_parents(current)

        def report(ref):
            return json.loads(self.run_dex('leads', '--repo', str(self.repo), '--ref', ref,
                                           '--kind', 'duplicate-overlap', '--json'))

        self.assertIsNone(linear_changes(self.repo, self.commit, current))
        self.assertEqual(report(current)['reviewed'][0]['status'], 'PREVIOUSLY_REVIEWED')
        merged = empty_with_parents(current, self.commit)
        self.assertIsNone(linear_changes(self.repo, self.commit, merged, limit=512))
        self.assertEqual(report(merged)['leads'][0]['status'], 'HISTORY_UNKNOWN')

    def test_cli_writes_observations_keyed_by_draft_identity_outside_checkout(self):
        with self.assertRaises(ValueError):
            self.run_dex('analyzer-evidence', '--repo', str(self.repo), '--out', str(self.repo/'out'))
        out = self.root/'evidence'
        self.run_dex('analyzer-evidence', '--repo', str(self.repo), '--out', str(out))
        rows = [json.loads(line) for line in (out/'observations.jsonl').read_text().splitlines()]
        self.assertTrue(rows and all(r['commit'] == self.commit and r['advisory'] == 'ADVISORY_ONLY'
                                     and r['analyzer'] in analyzers.ANALYZERS for r in rows))
        marked = next(r for r in rows if r['path'] == 'marked.js')
        self.assertEqual((marked['draftIdentity'], marked['identityState']),
                         ('8d7f6b1e-2c4a-4f0e-9b7d-1a2b3c4d5e6f', 'observed-unqualified'))
        lost = next(r for r in rows if r['path'] == 'orphan/test_lost.py')
        self.assertEqual(lost['identityState'], 'genesis-proposed')
        self.assertEqual(lost['draftIdentity'], identity(type('E', (), {'path': lost['path']}), self.commit,
                                                         None, 'external-proposal')[0])
        summary = json.loads((out/'summary.json').read_text())
        self.assertEqual(summary['cells'], 17)
        self.assertEqual(summary['clauseScoresIssued'], 0)
        self.assertEqual(summary['testRunnerStates']['NO_RUNNER'], 1)

    def test_statement_execution_receipts_join_on_exact_revision(self):
        oid = git(self.repo, 'rev-parse', 'HEAD:lib/mod.py').decode().strip()
        receipt = dict(schema=RECEIPT_SCHEMA, status='PASS', commit='0'*40, fixture='fixture-a',
                       cells=[dict(path='lib/mod.py', revision=oid, observed=[1, 2]),
                              dict(path='lib/caller.py', revision='f'*40, observed=[1])])
        path = self.root/'execution.json'
        path.write_text(json.dumps(receipt))
        pin = hashlib.sha256(path.read_bytes()).hexdigest()
        _, results = analyzers.measure(self.repo, receipts=[(str(path), pin)])
        self.assertEqual(results['lib/mod.py']['statement-execution']['observedStatements'], 2)
        self.assertNotIn('statement-execution', results['lib/caller.py'])
        with self.assertRaises(ValueError):
            analyzers.measure(self.repo, receipts=[(str(path), '0'*64)])

    def smoke_fixture(self, script="require('../../marked.js').run();\n"):
        policy = dict(collector='node', entry='tools/smoke/run.js', sources=['marked.js'], dependencies=[])
        files = {path: b'' for path in capture.observation_paths(policy, {}) if not (self.repo/path).exists()}
        files[capture.CATALOG] = json.dumps(dict(fixtures={'example': policy})).encode()
        files[capture.NODE_TOOL] = (capture.ROOT/capture.NODE_TOOL).read_bytes()
        files[policy['entry']] = script.encode()
        files['marked.js'] = (MARKED.splitlines()[0] + '\nfunction run() { return 1; }\n'
                              'function unused() { return 2; }\nmodule.exports = {run};\n').encode()
        for name, content in files.items():
            path = self.repo/name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        git(self.repo, 'add', '.')
        git(self.repo, '-c', 'user.email=fixture@example.invalid', '-c', 'user.name=Fixture',
            '-c', 'commit.gpgsign=false', 'commit', '-qm', 'smoke')
        return policy, self.repo/capture.LOCAL/'example.json'

    def test_ordinary_node_smoke_reaches_profile_and_export_without_granting_health(self):
        policy, path = self.smoke_fixture()
        with patch.object(capture, 'ROOT', self.repo), patch.object(
                sys, 'argv', [capture.SCRIPT, 'example', policy['entry']]), patch.object(
                os, 'environ', {**os.environ, 'EVEOS_DEX_CAPTURE_DIR': ''}):
            capture.main()
        pin = hashlib.sha256(path.read_bytes()).hexdigest()
        profile = ['advisory-cell', '--repo', str(self.repo), '--key', 'marked.js', '--analyzer-evidence']
        evidence = json.loads(self.run_dex(*profile))['analyzerEvidence']
        result = evidence['statement-execution']
        self.assertEqual(result['observedStatements'], 1)
        self.assertGreater(result['statementSites'], 1)
        self.assertEqual(result['receiptSha256'], [pin])
        out = self.root/'out'
        self.run_dex('analyzer-evidence', '--repo', str(self.repo), '--out', str(out),
                     '--execution-receipt', str(path), pin, '--execution-receipt', str(path), pin)
        row, = [r for r in map(json.loads, (out/'observations.jsonl').read_text().splitlines())
                if r['analyzer'] == 'statement-execution']
        self.assertEqual(row['result'], result)
        self.assertEqual(row['revision'], evidence['revision'])
        self.assertEqual(row['draftIdentity'], evidence['draftIdentity'])
        self.assertEqual(json.loads((out/'summary.json').read_text())['clauseScoresIssued'], 0)
        original = path.read_bytes()
        altered = json.loads(original)
        altered['cells'][0]['revision'] = '0'*40
        altered.pop('captureSha256')
        altered['captureSha256'] = capture.sha(capture.canonical(altered))
        path.write_bytes(capture.canonical(altered))
        with self.assertRaisesRegex(ValueError, 'pinned smoke capture'):
            analyzers.measure(self.repo, receipts=[(path, capture.sha(path.read_bytes()))])
        path.write_bytes(original)
        git(self.repo, '-c', 'user.email=fixture@example.invalid', '-c', 'user.name=Fixture',
            '-c', 'commit.gpgsign=false', 'commit', '--allow-empty', '-qm', 'advance')
        self.assertEqual(json.loads(self.run_dex(*profile))['analyzerEvidence']['statement-execution'], 'UNKNOWN')
        with self.assertRaises(ValueError):
            self.run_dex(*profile, '--execution-receipt', str(path), pin)

    def test_changed_inputs_and_failure_cannot_create_observations(self):
        policy, path = self.smoke_fixture("process.exit(7);\n")
        with self.assertRaises(SystemExit) as caught:
            capture.observe_local(self.repo, 'example', policy)
        self.assertEqual(caught.exception.code, 7)
        (self.repo/'marked.js').write_text('changed')
        self.assertFalse(capture.observe_local(self.repo, 'example', policy))
        self.assertFalse(path.exists())

    def test_advisory_cell_surfaces_evidence_only_when_asked(self):
        plain = json.loads(self.run_dex('advisory-cell', '--repo', str(self.repo), '--key', 'lib/mod.py'))
        self.assertNotIn('analyzerEvidence', plain)
        cell = json.loads(self.run_dex('advisory-cell', '--repo', str(self.repo), '--key', 'lib/mod.py',
                                       '--analyzer-evidence'))
        evidence = cell['analyzerEvidence']
        self.assertEqual(evidence['commit'], self.commit)
        self.assertEqual(evidence['python-symbols']['unreferenced'], ['orphan_fn'])
        self.assertEqual(evidence['test-runner'], 'NOT_APPLICABLE')
        self.assertEqual(evidence['statement-execution'], 'UNKNOWN')


if __name__ == '__main__':
    unittest.main()
