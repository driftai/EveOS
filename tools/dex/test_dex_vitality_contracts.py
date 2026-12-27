"""Behavioral contracts for DEX helpers whose statements survived `dex useful` sampling.

Each test pins one observable outcome: a registry record, a parser option, a lane route,
a budget boundary, a report shape or a returned transition, so deleting the statement fails here.
"""
import argparse
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
import admission_registry
import analyzer_lanes
import clause_bounds
import cohort_admission
import identity_readiness_preview
import index_admission
import ledger
import ledger_genesis
import registry
import review_pack
from cell_review import canonical, sha
from snapshot import Entry, git, snapshot

OID = 'a' * 40


class AdmissionRegistryRecord(unittest.TestCase):
    def test_anchor_binds_exact_signed_artifacts_and_unanchored_stays_plain(self):
        retained = {f'artifact-{n}': f'body-{n}'.encode() for n in range(7)}
        anchored = admission_registry.registry_record({'cells': 1}, {'ok': True}, b'anchor', retained)
        self.assertEqual(anchored, canonical(dict(admission={'cells': 1}, authorityVerification={'ok': True},
                         registryAnchorSha256=sha(b'anchor'),
                         artifactHashes={name: sha(data) for name, data in retained.items()})))
        plain = admission_registry.registry_record({'cells': 1}, {'ok': True}, None, None)
        self.assertEqual(plain, canonical(dict(admission={'cells': 1}, authorityVerification={'ok': True})))
        with self.assertRaisesRegex(ValueError, 'exact signed artifacts'):
            admission_registry.registry_record({}, {}, b'anchor', dict(list(retained.items())[:6]))


class PlaywrightLaneRoute(unittest.TestCase):
    def test_playwright_test_dir_covers_only_specs_under_that_directory(self):
        texts = {'package.json': '{"scripts": {}}',
                 'tools/app/playwright.config.js': "module.exports = { testDir: './specs' };",
                 'tools/app/specs/flow.spec.js': '', 'tools/app/specs/helper.js': '',
                 'tools/app/other/loose.spec.js': ''}
        classes = {p: ('fixture', 'test-candidate' if '.spec.' in p else 'source-candidate') for p in texts}
        covered = analyzer_lanes.lane_coverage(SimpleNamespace(by_path=texts, text=texts, classes=classes))[0]
        self.assertEqual(covered['tools/app/specs/flow.spec.js'],
                         {'playwright-testDir:tools/app/playwright.config.js'})
        self.assertNotIn('tools/app/specs/helper.js', covered)
        self.assertNotIn('tools/app/other/loose.spec.js', covered)


def staged_model():
    return SimpleNamespace(graph=dict(schema='eveos.dex.awareness.v1', tree='original', analyzerIdentity='same',
                                      nodes=[], edges=[], groups=[]))


def staged_add(path):
    return {path: dict(status='A', oldMode='000000', newMode='100644', oldOid='0' * 40, newOid='b' * 40)}


class IndexAdmissionBudget(unittest.TestCase):
    def test_staged_reads_stop_at_the_sixteen_mebibyte_budget(self):
        data = b'def staged():\n    return 1\n'
        small = index_admission.plan_delta(staged_model(), staged_add('staged.py'), lambda _: data, lambda _: len(data))
        self.assertEqual(small['bytesRead'], len(data))
        reads = []
        huge = index_admission.plan_delta(staged_model(), staged_add('huge.py'), reads.append,
                                          lambda _: 16 * 1024 * 1024 + 1)
        self.assertEqual((huge['bytesRead'], reads), (0, []))


class CommandLineOptions(unittest.TestCase):
    def test_compare_cohort_accepts_a_pinned_target_ledger(self):
        parser = argparse.ArgumentParser()
        cohort_admission.add_arguments(parser.add_subparsers(dest='command'))
        args = parser.parse_args(['compare-cohort', '--repo', 'r', '--ledger', 'l', '--out', 'o', '--packet', 'p',
                                  '--packet-sha256', 'h', '--target', 't', '--target-ledger', 'next.json', 'f' * 64])
        self.assertEqual(args.target_ledger, ['next.json', 'f' * 64])
        self.assertIsNone(parser.parse_args(['compare-cohort', '--repo', 'r', '--ledger', 'l', '--out', 'o',
                          '--packet', 'p', '--packet-sha256', 'h', '--target', 't']).target_ledger)

    def test_identity_preview_requires_ref_and_both_pins(self):
        parser = argparse.ArgumentParser()
        identity_readiness_preview.arguments(parser)
        base = ['--repo', 'r', '--ledger', 'l', '--sidecar', 's', '--summary']
        args = parser.parse_args(base + ['--ref', 'HEAD', '--ledger-sha256', 'a' * 64, '--sidecar-sha256', 'b' * 64])
        self.assertEqual((args.ref, args.ledger_sha256, args.sidecar_sha256), ('HEAD', 'a' * 64, 'b' * 64))
        with patch('sys.stderr'), self.assertRaises(SystemExit):
            parser.parse_args(base + ['--ledger-sha256', 'a' * 64, '--sidecar-sha256', 'b' * 64])


class ClauseBoundsManifest(unittest.TestCase):
    def build(self, mode):
        rows = {'manifest-id': dict(path='package.json', mode=mode)}
        with patch.object(clause_bounds, 'reconcile', return_value=(rows, {}, {})), \
                patch.object(clause_bounds, 'registrations', side_effect=RuntimeError('registrations reached')) as reg:
            try:
                clause_bounds.build(({},), ({},), ({},), raw_manifest=b'{}')
            finally:
                self.calls = reg.call_count

    def test_symlinked_manifest_is_refused_before_role_registration(self):
        with self.assertRaisesRegex(ValueError, 'Invalid manifest mode'):
            self.build('120000')
        self.assertEqual(self.calls, 0)
        with self.assertRaisesRegex(RuntimeError, 'registrations reached'):
            self.build('100644')


class RegistryReport(unittest.TestCase):
    def test_report_summarizes_snapshot_categories_and_duplicate_sources(self):
        def row(i, path, oid, category):
            return (f'id-{i}', path, oid, '100644', 10, 'root', category, 'root', 'draft', 'fixture', 1, 'not-assessed')
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / 'registry.sqlite'
            registry.build(db, 'c' * 40, 't' * 40, [row(1, 'a.js', OID, 'source-candidate'),
                           row(2, 'b.js', OID, 'source-candidate'), row(3, 'test_a.py', 'd' * 40, 'test-candidate')])
            result = registry.report(db)
        self.assertEqual(result['schema'], 'eveos.dex.genesis.v1')
        self.assertEqual((result['commit'], result['tree'], result['inventoryCount']), ('c' * 40, 't' * 40, 3))
        self.assertEqual(result['categories'], {'source-candidate': 2, 'test-candidate': 1})
        self.assertEqual(result['exactSourceBlobDuplicateCandidates'], [dict(oid=OID, members=2, paths=['a.js', 'b.js'])])
        self.assertEqual((result['qualification'], result['healthScore']), ('NOT_QUALIFIED', None))


class LedgerTransitionResult(unittest.TestCase):
    def test_transition_returns_ledger_and_events(self):
        first = [Entry('a.js', '100644', 'blob', OID, 1)]
        base = ledger.seed('1' * 40, '2' * 40, first, {'a.js': str(uuid.uuid4())})
        result = ledger.transition(base, '3' * 40, '4' * 40, [Entry('a.js', '100644', 'blob', 'e' * 40, 1),
                                                                Entry('b.js', '100644', 'blob', OID, 1)])
        self.assertIsInstance(result, tuple)
        draft, events = result
        self.assertEqual(draft['commit'], '3' * 40)
        self.assertEqual(sorted(e['kind'] for e in events), ['birth', 'revise'])


class EstablishedMove(unittest.TestCase):
    def test_move_proof_reads_the_edge_parent(self):
        objects = {('p' * 40, 'old.js'): ('100644', OID), ('m' * 40, 'new.js'): ('100644', OID)}
        before = dict(id='id-1', path='old.js', mode='100644', oid=OID, state='active')
        base = dict(commit='b' * 40, records=[before])
        side = dict(commit='m' * 40, records=[dict(before, path='new.js')])
        chain = {'p' * 40: ('b' * 40, True), 'm' * 40: ('p' * 40, True)}
        seen = []
        def lookup(_repo, rev, path):
            seen.append((rev, path))
            return objects.get((rev, path))
        with patch.object(ledger_genesis, 'branch_history', return_value=chain), \
                patch.object(ledger_genesis, 'path_object', side_effect=lookup), \
                patch.object(ledger_genesis, 'git', return_value=b''):
            verified, proofs = ledger_genesis.established_move_proofs('repo', base, [side, side],
                                                                       [('left', 'id-1', 'm' * 40)])
        self.assertEqual(verified, {(0, 'id-1')})
        self.assertEqual(proofs, [dict(side='left', id='id-1', fromPath='old.js', toPath='new.js', moveCommit='m' * 40,
                                       tipCommit='m' * 40, mode='100644', oid=OID)])
        self.assertIn(('p' * 40, 'old.js'), seen)


class FakeStatementUnits:
    identity = 'fixture-analyzer'
    def __init__(self, _parser): self.paths = []
    def add(self, entry, _raw): self.paths.append(entry.path)
    def finish(self): return {path: 1 for path in self.paths}


class ReviewPackLimits(unittest.TestCase):
    def test_statement_populations_add_the_narrower_scope_limit(self):
        import review_pack_measurement
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            repo = root / 'repo'
            repo.mkdir()
            git(repo, 'init', '--quiet')
            (repo / 'primary.js').write_text('const x=1;\n', encoding='utf-8')
            git(repo, 'add', '.')
            git(repo, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '--quiet', '-m', 'f')
            commit, tree, entries = snapshot(repo)
            path = root / 'ledger.json'
            path.write_bytes(canonical(ledger.seed(commit, tree, entries, {e.path: str(uuid.uuid4()) for e in entries})))
            plain = review_pack.run(repo, commit, path, ['primary.js'], None, 1, root / 'plain')
            with patch.object(review_pack_measurement, 'StatementUnits', FakeStatementUnits):
                measured = review_pack.run(repo, commit, path, ['primary.js'], None, 1, root / 'measured',
                                           flow_parser=root / 'parser.js')
        limit = 'Direct-suite statement populations are narrower than the Dead Code Clause'
        self.assertNotIn(limit, plain['limits'])
        self.assertEqual(measured['limits'][-1], limit)
        self.assertEqual(measured['statementAnalyzer'], 'fixture-analyzer')


if __name__ == '__main__':
    unittest.main()
