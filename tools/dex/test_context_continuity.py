"""Context notifications from native advisory comparison, separate from cell rechecks."""
import json
import unittest

from advisory_query import View, compare
from cell_review import canonical, sha
from interconnectivity import build


class ContextContinuityTests(unittest.TestCase):
    def setUp(self):
        from test_advisory import AdvisorySnapshotTests
        self.case = AdvisorySnapshotTests()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()

    def view(self, commit, *, rewritten=(), predecessor=None, scope=None, stale=False):
        case = self.case
        folder, _ = case.fixture(commit, ('scheduler', 'consumer', 'parent', 'unrelated'), rewritten=rewritten)
        summary = json.loads((folder/'summary.json').read_bytes())
        summary['ledgerSha256'] = sha(commit.encode())

        def seal(name, value):
            raw = canonical(value)
            (folder/name).write_bytes(raw)
            summary['artifactHashes'][name] = sha(raw)

        graph = json.loads((folder/'graph.json').read_bytes())
        contexts = build(graph, declarations=[
            ('declared:queue', ['consumer']), ('declared:shared', ['parent']),
            ('declared:other', ['unrelated'])],
            parent_links=[('declared:shared', 'declared:queue')])
        seal('contexts.json', contexts)
        if predecessor:
            summary['historicalCohortContinuity'] = dict(
                priorCommit=predecessor.commit,
                priorScorecardSha256='0'*64 if stale else predecessor.scorecard_sha256)
            seal('impact.json', dict(cells=dict(
                comparisonScope=scope, oldLedgerSha256=predecessor.summary['ledgerSha256'],
                newLedgerSha256=summary['ledgerSha256'],
                lifecycleEventKinds={'scheduler': ['retire', 'restore']})))
        raw = canonical(summary)
        (folder/'summary.json').write_bytes(raw)
        return View(case.repo, commit, folder, sha(raw))

    def test_revision_notifies_shared_contexts_without_expanding_reassessment(self):
        old = self.view(self.case.old)
        new = self.view(self.case.new, rewritten=('scheduler',))
        report = compare(self.case.repo, old, new)
        review = report['contextContinuity']
        self.assertEqual(review['reviewContexts'], ['declared:queue', 'declared:shared'])
        self.assertEqual(review['reviewCellCandidates'], ['consumer', 'parent', 'scheduler'])
        self.assertEqual(review['membershipRoleChanges'], [])
        self.assertEqual(report['candidateImpactCount'], 2)
        self.assertEqual(report['semanticReuseApproved'], 0)

    def test_restored_member_needs_the_matching_verified_predecessor(self):
        old = self.view(self.case.old)
        for scope, stale, expected in (
                ('ENDPOINTS_ONLY', False, []),
                ('VERIFIED_LINEAR_REPLAY', True, []),
                ('VERIFIED_LINEAR_REPLAY', False, ['declared:queue', 'declared:shared']),
                ('VERIFIED_BOUNDED_MERGE_REPLAY', False, ['declared:queue', 'declared:shared'])):
            with self.subTest(scope=scope, stale=stale):
                commit = self.case.commit(scope + str(stale))
                new = self.view(commit, predecessor=old, scope=scope, stale=stale)
                report = compare(self.case.repo, old, new)
                self.assertEqual(report['contextContinuity']['reviewContexts'], expected)
                self.assertEqual(report['candidateImpactCount'], 0)
                self.assertEqual(report['semanticReuseApproved'], 0)
