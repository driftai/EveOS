"""dex cells reads existing evidence only and rebuilds when that evidence changes."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import cell_report


class CellReport(unittest.TestCase):
    def write_probes(self, repo, rows):
        folder = repo / cell_report.PROBES
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'run.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')

    def test_catch_rate_shrinks_thin_areas_toward_the_overall_rate(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            rate, sample = cell_report.catch_rates(repo)
            self.assertIsNone(rate)
            self.assertEqual(sample['measured'], 0)
            self.assertIsNone(sample['sampleInterval'])
            rows = [dict(path=f'server/a{i}.py', ordinal=1, area='server', verdict='KILLED') for i in range(4)]
            rows += [dict(path=f'server/b{i}.py', ordinal=1, area='server', verdict='SURVIVED') for i in range(4)]
            rows += [dict(path='tools/audit/x.mjs', ordinal=1, area='tools/audit', verdict='KILLED'),
                     dict(path='tools/audit/x.mjs', ordinal=1, area='tools/audit', verdict='KILLED'),  # duplicate probe
                     dict(path='tools/audit/y.mjs', ordinal=2, area='tools/audit', verdict='PINNED_ONLY')]
            self.write_probes(repo, rows)
            rate, sample = cell_report.catch_rates(repo)
            from usefulness import wilson
            self.assertEqual((sample['measured'], sample['killed'], sample['survived']), (9, 5, 4))
            self.assertEqual(sample['sampleInterval'], wilson(5, 9))
            self.assertFalse(sample['independentCalibration'])
            overall = 5 / 9
            self.assertAlmostEqual(rate('server_modules/z.py'), (4 + 5 * overall) / (8 + 5))
            self.assertAlmostEqual(rate('tools/audit/q.mjs'), (1 + 5 * overall) / (1 + 5))
            self.assertLess(rate('tools/audit/q.mjs'), 1)  # One caught probe is not certainty.

    def test_overlap_summary_uses_existing_rows_and_separates_reviewed_contracts(self):
        paths = ('a.py', 'b.py', 'c.py')
        snap = SimpleNamespace(repo=None, commit='a'*40, text={}, by_path=dict.fromkeys(paths),
                               classes={p: (None, 'source-candidate') for p in paths})
        peers = {'a.py': {'peers': [{'path': 'b.py', 'sharedWindows': 8,
                                    'review': {'state': 'REVIEWED_DISTINCT_CONTRACT'}}]},
                 'b.py': {'peers': [{'path': 'c.py', 'sharedWindows': 12}]}}
        with patch('leads.duplicates', side_effect=AssertionError('already measured')):
            result = cell_report.overlap_reading(snap, peers)
        self.assertEqual(result['currentVisiblePairs'], 2)
        self.assertEqual(result['currentStates'], {'PREVIOUSLY_REVIEWED': 1, 'CANDIDATE': 1})
        self.assertIsNone(result['semanticRedundancyBurden'])
    def test_documentation_summary_exposes_the_measured_population(self):
        result = cell_report.documentation_reading({
            'one.md': {'refs': 4, 'stale': ['path:missing.py']},
            'two.md': {'refs': 3, 'stale': []},
        }, 10)
        self.assertEqual(result, dict(scope='CHECKABLE_WRITTEN_REFERENCES_ONLY',
                                      markdownFiles=10, measuredDocuments=2,
                                      checkableReferences=7, staleReferences=1))
    def test_fingerprint_changes_with_commit_or_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            first = cell_report.fingerprint(repo, 'a' * 40)
            self.assertEqual(first, cell_report.fingerprint(repo, 'a' * 40))
            self.assertNotEqual(first, cell_report.fingerprint(repo, 'b' * 40))
            store = repo / cell_report.EVIDENCE[0]
            store.parent.mkdir(parents=True)
            store.write_text('{}', encoding='utf-8')
            self.assertNotEqual(first, cell_report.fingerprint(repo, 'a' * 40))
            with_store = cell_report.fingerprint(repo, 'a' * 40)
            self.write_probes(repo, [dict(path='p.py', ordinal=1, area='server', verdict='KILLED')])
            self.assertNotEqual(with_store, cell_report.fingerprint(repo, 'a' * 40))

    def test_referenced_assets_score_and_unreferenced_data_stays_unknown(self):
        referenced = dict(path='css/modules/a.css', evidence=dict(referenceContext=dict(referencingFiles=2)))
        estimate = cell_report.asset_estimate(referenced)
        self.assertEqual((estimate['percent'], estimate['band'], estimate['priorBasis']), (75.0, 'MAINTAINABLE', 'referenced'))
        data = dict(path='tools/World-Book/assets/data/country-geography/EH.json',
                    evidence=dict(referenceContext=dict(referencingFiles=0)))
        self.assertEqual(cell_report.asset_estimate(data), {})  # Built-path data is unknown, never dead.

    def test_probabilistic_share_drops_with_duplicates_and_unused_definitions(self):
        text = '\n'.join(f'line {i}' for i in range(100))
        row = dict(path='tools/legacy/old.py', estimate=dict(priorBasis='referenced'),
                   evidence=dict(topLevelDefinitions=4, unusedCandidateCount=1))
        result = cell_report.probabilistic(row, text, dict(duplicatedLines=20, peerCount=2))
        self.assertEqual((result['lines'], result['probabilistic_pct']), (100, 60.0))  # 0.8 x 0.75
        self.assertEqual((result['outdated'], result['spread']), ('yes', 'yes'))
        clean = cell_report.probabilistic(dict(path='js/a.js', evidence={}), text, {})
        self.assertEqual((clean['probabilistic_pct'], clean['outdated'], clean['spread']), (100.0, '', ''))

    def test_observed_reads_exclude_failures_and_repository_walks(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self.assertEqual(cell_report.observed_reads(repo, 100), set())  # No footprints: no evidence.
            walk = {f'f{i}.json': 'x' for i in range(26)}
            checks = {'a': dict(exit=0, files={'lib/used.py': 'x'}), 'b': dict(exit=1, files={'lib/failed.py': 'x'}),
                      'walk': dict(exit=0, files=walk)}
            path = repo / cell_report.EVIDENCE[1]
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(dict(checks=checks)))
            self.assertEqual(cell_report.observed_reads(repo, 100), {'lib/used.py'})
            self.assertEqual(cell_report.observed_reads(repo, 104), {'lib/used.py', *walk})
        estimate = cell_report.observed_estimate()
        self.assertEqual((estimate['percent'], estimate['evidenceLevel'], estimate['priorBasis']),
                         (75.0, 'THIN', 'observed-read'))


if __name__ == '__main__':
    unittest.main()
