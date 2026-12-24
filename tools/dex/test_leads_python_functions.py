"""Exact written Python function hints are not behavioral equivalence."""
from types import SimpleNamespace
import unittest

from leads import python_overlap_hints


class PythonOverlapHints(unittest.TestCase):
    def test_distinguishes_matching_definitions_from_distinct_contracts(self):
        snap = SimpleNamespace(text={
            'a.py': 'VALUE = 1\ndef shared(): return VALUE\ndef normalize(v): return v\n'
                    'def ambiguous(): pass\ndef ambiguous(): return 1\n',
            'b.py': 'VALUE = 2\ndef shared():\n    return VALUE\ndef normalize(v): return str(v)\n'
                    'def ambiguous(): return 1\n',
        })
        hints = python_overlap_hints(snap, ['a.py', 'b.py'])
        self.assertEqual(hints['basis'], 'WRITTEN_FUNCTION_AST_ONLY')
        self.assertFalse(hints['behavioralEquivalenceEstablished'])
        self.assertEqual((hints['identicalCount'], hints['differentCount']), (1, 1))
        self.assertEqual([(row['name'], row['state']) for row in hints['functions']],
                         [('shared', 'IDENTICAL_WRITTEN_AST'), ('normalize', 'DIFFERENT_WRITTEN_AST')])
        self.assertEqual(hints['functions'][0]['lines'], {'a.py': 2, 'b.py': 2})
        self.assertIsNone(python_overlap_hints(snap, ['a.py', 'other.js']))


    def test_identical_locked_wrapper_reports_distinct_written_callee(self):
        wrapper = 'def get_status():\n    with LOCK:\n        return _status()\n'
        snap = SimpleNamespace(text={
            'a.py': 'def _status(): return 1\n' + wrapper,
            'b.py': 'def _status(): return 2\n' + wrapper,
        })
        def review():
            hints = python_overlap_hints(snap, ['a.py', 'b.py'])
            self.assertFalse(hints['behavioralEquivalenceEstablished'])
            return next(row for row in hints['functions'] if row['name'] == 'get_status')
        row = review()
        self.assertEqual(row['state'], 'IDENTICAL_WRITTEN_AST')
        self.assertEqual(row['differingWrittenCallees'], [
            dict(name='_status', lines={'a.py': 1, 'b.py': 1}, basis='WRITTEN_CALL_ONLY')])
        snap.text['b.py'] = 'def _status(): return 1\n' + wrapper
        self.assertNotIn('differingWrittenCallees', review())
        snap.text['b.py'] = 'def _status(): return 2\n_status = alternate\n' + wrapper
        self.assertNotIn('differingWrittenCallees', review())


class LeadScope(unittest.TestCase):
    def test_missing_prefix_fails_before_running_analyzers(self):
        from unittest.mock import patch
        from leads import lead_evidence

        snap = SimpleNamespace(by_path={'tools/code.py': None}, text={})
        with patch('leads.Snapshot', return_value=snap), patch('leads.token_index') as index:
            with self.assertRaisesRegex(ValueError, 'tracked file or directory'):
                lead_evidence(None, 'HEAD', 'python-symbol', prefix='tools/dxe')
            index.assert_not_called()
            for prefix in ('tools', 'tools/code.py', None):
                actual, evidence = lead_evidence(None, 'HEAD', 'python-symbol', prefix=prefix)
                self.assertIs(actual, snap)
                self.assertEqual(evidence, {})
            self.assertEqual(index.call_count, 3)


class LeadOverlapSummary(unittest.TestCase):
    def test_review_paths_distinguish_history_unknown_from_changed_and_missing(self):
        import json
        from unittest.mock import patch
        from duplicate_reviews import review_contexts
        review = dict(sources=['a.js','b.js'], replacement='shared.js', tests=['smoke.js'],
                      dependencies=['input.js'], beforeCommit='a'*40, reviewedAt='b'*40,
                      disposition='avoidable-duplication', contract='Preserve shared behavior')
        raw = json.dumps(dict(schema='eveos.dex.duplicate-review-context.v1', reviews=[review]))
        tracked = {'a.js','b.js','shared.js','input.js'}
        def read(changes):
            with patch('historical_qualification_evidence.linear_changes', return_value=changes):
                return next(review_contexts(None, 'c'*40, tracked, raw))[0]
        changed = read({'smoke.js', 'unrelated.js'})
        self.assertEqual(changed['state'], 'REASSESS_CHANGED_INPUTS')
        self.assertEqual(changed['changedBoundPaths'], ['smoke.js'])
        self.assertEqual(changed['missingBoundPaths'], ['smoke.js'])
        unknown = read(None)
        self.assertEqual(unknown['state'], 'REVIEW_HISTORY_UNAVAILABLE')
        self.assertIsNone(unknown['changedBoundPaths'])
        self.assertEqual(unknown['missingBoundPaths'], ['smoke.js'])
        tracked.add('smoke.js')
        self.assertEqual(read(set())['state'], 'REVIEWED_CONSOLIDATION')
        self.assertEqual(read({'smoke.js'})['changedBoundPaths'], ['smoke.js'])
        dependency_change = read({'input.js'})
        self.assertEqual(dependency_change['state'], 'REASSESS_CHANGED_INPUTS')
        self.assertEqual(dependency_change['changedBoundPaths'], ['input.js'])
        self.assertEqual(read({'other.js'})['state'], 'REVIEWED_CONSOLIDATION')
        with patch('historical_qualification_evidence.linear_changes', return_value=set()):
            self.assertEqual(len(list(review_contexts(None, 'c'*40, tracked, raw, subjects={'input.js'}))), 1)
            self.assertEqual(list(review_contexts(None, 'c'*40, tracked, raw, subjects={'other.js'})), [])
        tracked.remove('input.js')
        self.assertEqual(read(set())['missingBoundPaths'], ['input.js'])
        self.assertEqual(read(set())['state'], 'REASSESS_CHANGED_INPUTS')

    def test_visible_candidates_and_historical_repairs_are_distinct_and_scoped(self):
        from leads import overlap_summary
        rows = [dict(kind='duplicate-overlap', status='CANDIDATE', paths=['x/a.js','x/b.js']),
                dict(kind='duplicate-overlap', status='PREVIOUSLY_REVIEWED', paths=['x/c.js','x/d.js']),
                dict(kind='python-symbol', status='UNRESOLVED', paths=['x/e.py'])]
        first = dict(sources=['x/legacy-a.js','x/legacy-b.js'], replacement='x/shared.js',
                     state='REVIEWED_CONSOLIDATION')
        stale = dict(sources=['y/legacy-a.js','y/legacy-b.js'], replacement='y/shared.js',
                     state='REASSESS_CHANGED_INPUTS')
        evidence = {p: {'duplicate-remediation': {'reviews': [r]}}
                    for r in (first,stale) for p in (*r['sources'],r['replacement'])}
        got = overlap_summary(rows,evidence,None)
        self.assertEqual(got['currentVisiblePairs'],2)
        self.assertEqual(got['currentStates'],{'CANDIDATE':1,'PREVIOUSLY_REVIEWED':1})
        self.assertEqual(got['historicalConsolidationContexts'],2)
        self.assertEqual(got['historicalStates'],{'REVIEWED_CONSOLIDATION':1,'REASSESS_CHANGED_INPUTS':1})
        self.assertIsNone(got['semanticRedundancyBurden'])
        self.assertEqual(overlap_summary(rows,evidence,'x')['historicalStates'],{'REVIEWED_CONSOLIDATION':1})
        self.assertEqual(overlap_summary([],evidence,'y/shared.js')['currentVisiblePairs'],0)
        self.assertEqual(overlap_summary([],evidence,'y/shared.js')['historicalStates'],{'REASSESS_CHANGED_INPUTS':1})

    def test_historical_pending_details_are_bounded_and_not_current_leads(self):
        from leads import overlap_summary, render
        def review(prefix, state):
            return dict(sources=[prefix+'/a.js',prefix+'/b.js'], replacement=prefix+'/shared.js',
                        state=state, tests=[prefix+'/smoke.js'], contract='Preserve original behavior',
                        reviewedAt='a'*40)
        retained = review('stable', 'REVIEWED_CONSOLIDATION')
        changed = review('changed', 'REASSESS_CHANGED_INPUTS')
        changed['changedBoundPaths'] = ['changed/smoke.js']
        unknown = review('unknown', 'REVIEW_HISTORY_UNAVAILABLE')
        evidence = {r['replacement']: {'duplicate-remediation': {'reviews': [r]}}
                    for r in (retained, changed, unknown)}
        got = overlap_summary([], evidence, None, limit=1)
        self.assertEqual(got['pendingHistoricalReviews'], [changed])
        self.assertEqual(got['pendingHistoricalReviewOmitted'], 1)
        self.assertEqual(got['currentVisiblePairs'], 0)
        self.assertEqual(got['historicalConsolidationContexts'], 3)
        report = dict(commit='a'*40, leads=[], omitted=0, reviewedCount=0, overlapSummary=got)
        text = render(report)
        self.assertIn('changed/smoke.js', text)
        self.assertIn('Changed since review: changed/smoke.js', text)
        self.assertIn('see pending historical reviews below', text)
        self.assertIn('1 more pending historical reviews', text)
        self.assertNotIn('stable/smoke.js', text)
        report['overlapSummary'] = overlap_summary([], evidence, 'unknown')
        text = render(report)
        self.assertIn('Verify continuity before deciding', text)
        self.assertNotIn('Recheck changed review inputs', text)
        self.assertEqual(report['overlapSummary']['pendingHistoricalReviewOmitted'], 0)



class LeadTestOrder(unittest.TestCase):
    def test_equal_reach_prefers_registered_route_not_larger_overlap(self):
        from leads import rank
        paths = ['direct.js','reference.js','unknown.js','changed.js','retained.js','wide.js']
        tests = {'direct.js': [dict(registeredScripts=['smoke:direct'])],
                 'reference.js': [dict(registeredTestReferences=[dict(path='runner.js')])]}
        view = SimpleNamespace(paths={p:p for p in paths},
                               rows={'consumer': dict(category='source-candidate', path='consumer.js')},
                               incoming={p: ([dict(source='consumer')] if p == 'wide.js' else []) for p in paths},
                               describe=lambda p, limit: dict(candidateTests=tests.get(p, [])))
        rows = [dict(paths=[p], status='CANDIDATE', sharedWindows=n)
                for p,n in zip(paths, (1, 2, 100, 1, 1, 1))]
        rows[3]['status'] = 'REASSESS'
        rows[4]['status'] = 'PREVIOUSLY_REVIEWED'
        self.assertEqual([r['paths'][0] for r in sorted(rows, key=lambda r: rank(r, view))],
                         ['changed.js','wide.js','direct.js','reference.js','unknown.js','retained.js'])
        self.assertEqual([r['priorityTestRoute'] for r in rows[:3]],
                         ['REGISTERED_TEST_CANDIDATE','REGISTERED_REFERENCE_ONLY','NO_REGISTERED_TEST_LEAD'])

    def test_pair_preserves_both_source_test_leads_and_prior_review(self):
        from leads import details

        tests = {'a.js': ['a-smoke.js', 'shared.js', 'broad.js'],
                 'b.js': ['z-smoke.js', 'shared.js', 'broad.js']}
        all_paths = set(tests) | {p for pool in tests.values() for p in pool} | {'review.js'}
        view = SimpleNamespace(
            paths={p: p for p in all_paths},
            rows={p: {'category': 'source-candidate'} for p in tests},
            describe=lambda p, limit: dict(
                consumers=[], registeredScripts=[], counts=dict(consumers=0, tests=3),
                candidateTests=[dict(path=t, registeredScripts=['smoke:' + t]) for t in tests[p]]),
            scripts=lambda p, limit: ['smoke:' + p])
        result = details(dict(kind='duplicate-overlap', paths=['a.js', 'b.js'],
                              review={'tests': ['review.js']}), view, SimpleNamespace(text={}))
        self.assertEqual(result['investigationTests'],
                         ['review.js', 'a-smoke.js', 'z-smoke.js', 'shared.js', 'broad.js'])
        self.assertEqual([t['path'] for t in result['testEvidence']], result['investigationTests'])
        self.assertEqual(result['testEvidence'][0]['basis'], ['retained-review-reference'])
