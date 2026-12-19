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



class RegisteredToolContextTests(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch
        self.manifest = canonical(dict(scripts={'smoke:owned':'node tools/smoke/r.js'}))
        self.enterContext(patch('snapshot.snapshot', side_effect=self.snapshot))
        self.enterContext(patch('role_obligations.git', return_value=self.manifest))

    def snapshot(self, repo, commit):
        from snapshot import Entry
        return commit,repo.tree,[Entry(r['path'],r['mode'],'blob',r['revision'],
                                       len(self.manifest) if r['path']=='package.json' else 1)
                                 for r in repo.rows.values()]

    def view(self, *, kind='js-module-candidate', stale=False, missing=False, incompatible=False, unsupported=False):
        from types import SimpleNamespace
        nodes = [('manifest','package.json','manifest-oid'), ('runner','tools/smoke/r.js','runner-oid'),
                 ('helper','tools/smoke/h.js','helper-oid'), ('unrelated','tools/smoke/u.js','unrelated-oid')]
        rows = {i:dict(id=i,path=p,revision=rev,mode='120000' if unsupported and i=='helper' else '100644')
                for i,p,rev in nodes}
        role = dict(kind='EXPLICIT_NPM_REGISTRATION',script='smoke:fabricated' if stale else 'smoke:owned',
                    runtime='node',ordinal=0,manifestId='manifest',manifestRevision='manifest-oid',
                    targetId='runner',targetRevision='runner-oid')
        role['fingerprint'] = sha(canonical(role))
        name='registered-roles.json'
        view = SimpleNamespace(rows=rows,paths={p:i for i,p,_ in nodes},commit='c',tree='t',
            graph=dict(analyzerIdentity='new' if incompatible else 'same',
                       nodes=[dict(r,oid=r['revision']) for r in rows.values()],
                       edges=[dict(source='runner',target='helper',kind=kind)]),
            summary=dict(artifactHashes={} if missing else {name:sha(canonical([role]))}),
            artifact=lambda artifact:canonical([role]))
        view.repo=view
        return view

    def test_direct_tool_module_notifies_but_never_asserts_membership(self):
        from context_assessment import registered_tool_context_review
        old,new=self.view(),self.view()
        result=registered_tool_context_review(old,new,{'helper'})
        self.assertEqual(result['reviewContexts'], [dict(script='smoke:owned',root='tools/smoke/r.js',
                         dependency='tools/smoke/h.js',prior=True,current=True)])
        self.assertEqual(result['reviewCount'],1)
        self.assertFalse(result['reviewContextsTruncated'])
        self.assertFalse(result['workspaceMembershipInferred'])
        self.assertFalse(result['executionInferred'])
        self.assertFalse(result['wholeAssessmentCarried'])
        self.assertEqual(registered_tool_context_review(old,new,{'unrelated'})['reviewCount'],0)

    def test_literal_only_and_unsupported_target_do_not_notify(self):
        from context_assessment import registered_tool_context_review
        for view in [self.view(kind='literal-reference-candidate'),self.view(unsupported=True)]:
            result=registered_tool_context_review(view,view,{'helper'})
            self.assertEqual(result['state'],'NO_DETECTED_REGISTERED_TOOL_CHANGE')
            self.assertEqual(result['reviewCount'],0)

    def test_forged_registration_missing_census_or_analyzer_drift_is_unavailable(self):
        from context_assessment import registered_tool_context_review
        valid=self.view()
        for other in [self.view(stale=True),self.view(missing=True),self.view(incompatible=True)]:
            result=registered_tool_context_review(valid,other,{'helper'})
            self.assertEqual(result['state'],'REGISTERED_TOOL_CONTEXT_UNAVAILABLE')
            self.assertEqual(result['reviewCount'],0)

    def test_truncation_preserves_total_count(self):
        from context_assessment import registered_tool_context_review
        from role_obligations import registrations
        view=self.view()
        self.manifest=canonical(dict(scripts={f'smoke:owned-{i:03}':'node tools/smoke/r.js' for i in range(101)}))
        with self.start_manifest():
            roles,_=registrations(self.manifest,view.rows['manifest'],{r['path']:r for r in view.rows.values()})
            view.artifact=lambda _:canonical(roles)
            result=registered_tool_context_review(view,view,{'helper'})
        self.assertEqual((result['reviewCount'],len(result['reviewContexts']),result['reviewContextsTruncated']),
                         (101,100,True))

    def start_manifest(self):
        from unittest.mock import patch
        return patch('role_obligations.git',return_value=self.manifest)
