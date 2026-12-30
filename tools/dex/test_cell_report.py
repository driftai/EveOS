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

    def test_catch_rates_prefers_newer_probe_verdict_for_reprobed_statement(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            folder = repo / cell_report.PROBES
            folder.mkdir(parents=True, exist_ok=True)
            older = folder / 'a-old.jsonl'
            newer = folder / 'z-new.jsonl'
            older.write_text(json.dumps(dict(path='js/a.js', ordinal=7, area='js/watchfusion', verdict='SURVIVED')) + '\n', encoding='utf-8')
            newer.write_text(json.dumps(dict(path='js/a.js', ordinal=7, area='js/watchfusion', verdict='KILLED')) + '\n', encoding='utf-8')
            os.utime(older, (1_700_000_000, 1_700_000_000))
            os.utime(newer, (1_700_000_100, 1_700_000_100))
            _, sample = cell_report.catch_rates(repo)
            self.assertEqual((sample['measured'], sample['killed'], sample['survived']), (1, 1, 0))

    def test_catch_rates_supersedes_older_wave_once_newer_wave_hits_area_target(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            folder = repo / cell_report.PROBES
            folder.mkdir(parents=True, exist_ok=True)
            older = folder / 'wave1.jsonl'
            newer = folder / 'wave2.jsonl'
            old_rows = [dict(path=f'js/old{i}.js', ordinal=1, area='js/audioflix', verdict='SURVIVED') for i in range(16)]
            old_rows += [dict(path=f'js/thin{i}.js', ordinal=1, area='js/scraper', verdict='SURVIVED') for i in range(10)]
            new_rows = [dict(path=f'js/new{i}.js', ordinal=2, area='js/audioflix', verdict='KILLED') for i in range(16)]
            new_rows += [dict(path=f'js/thin_new{i}.js', ordinal=2, area='js/scraper', verdict='KILLED') for i in range(5)]
            older.write_text(''.join(json.dumps(r) + '\n' for r in old_rows), encoding='utf-8')
            newer.write_text(''.join(json.dumps(r) + '\n' for r in new_rows), encoding='utf-8')
            os.utime(older, (1_700_000_000, 1_700_000_000))
            os.utime(newer, (1_700_000_100, 1_700_000_100))
            _, sample = cell_report.catch_rates(repo)
            by_area = sample['calibrationReadiness']['byArea']
            self.assertEqual((by_area['js/audioflix']['killed'], by_area['js/audioflix']['measured']), (16, 16))
            self.assertEqual((by_area['js/scraper']['killed'], by_area['js/scraper']['measured']), (5, 15))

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

    def test_area_rollup_and_worst_cells_surface_risks(self):
        rows = [
            dict(cell='js/modules/features/audioflix/a.js', fresh_pct=90.0, band='MAINTAINABLE',
                 sites=20, lines=30, ran_pct=80.0, guarded_pct=40.0, probabilistic_pct=100.0, dup_lines='', outdated='', spread=''),
            dict(cell='js/modules/features/audioflix/b.js', fresh_pct=45.0, band='RISK',
                 sites=10, lines=15, ran_pct=0.0, guarded_pct=0.0, probabilistic_pct=70.0, dup_lines=5, outdated='yes', spread='yes'),
            dict(cell='server/x.py', fresh_pct='', band='UNSCORED',
                 sites=0, lines='', ran_pct='', guarded_pct='', probabilistic_pct='', dup_lines='', outdated='', spread=''),
        ]
        rollup = cell_report.area_rollup(rows)
        af = rollup['js/audioflix']
        self.assertEqual((af['cells'], af['scored'], af['unscored'], af['needsAttention']), (2, 2, 0, 1))
        self.assertEqual((af['dupCells'], af['outdatedCells'], af['spreadCells']), (1, 1, 1))
        self.assertEqual(rollup['server']['unscored'], 1)
        worst = cell_report.worst_cells(rows, 5, area_name='js/audioflix')
        self.assertEqual([r['cell'] for r in worst],
                         ['js/modules/features/audioflix/b.js', 'js/modules/features/audioflix/a.js'])

    def test_cache_rebuilds_if_csv_is_changed_or_unsealed(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from snapshot import git
        from contextlib import redirect_stdout
        import io
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            git(repo, 'init', '-q')
            git(repo, 'config', 'user.email', 'fixture@example.invalid')
            git(repo, 'config', 'user.name', 'Fixture')
            (repo/'source.js').write_text('const x = 1;', encoding='utf-8')
            git(repo, 'add', 'source.js'); git(repo, 'commit', '-qm', 'source')
            head = git(repo,'rev-parse','HEAD').decode().strip()
            out = repo/'report'/'cells.csv'
            args = SimpleNamespace(repo=repo,ref='HEAD',out=out,flow_parser=None,json=True)
            rows = [{'cell':'source.js','sites':5}]
            summary = {'commit':head}
            with patch.object(cell_report,'build',return_value=(rows,summary)) as build, \
                 patch.object(cell_report,'record_history',return_value=[]), \
                 patch('capability_continuity.refresh_live'), redirect_stdout(io.StringIO()):
                cell_report.cli(args)
                meta, raw = cell_report.cached_report(out,cell_report.fingerprint(repo,head))
                self.assertEqual(meta['summary'],summary)
                self.assertIn(b'source.js',raw)
                cell_report.cli(args); self.assertEqual(build.call_count,1)
                out.write_bytes(raw.replace(b'source.js',b'other.js'))
                cell_report.cli(args); self.assertEqual(build.call_count,2)
                self.assertEqual(out.read_bytes(),raw)
                meta.pop('csvSha256')
                out.with_suffix('.json').write_text(json.dumps(meta),encoding='utf-8')
                cell_report.cli(args); self.assertEqual(build.call_count,3)
                self.assertEqual(out.read_bytes(),raw)

    def test_history_records_once_per_fingerprint_and_computes_trend(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'cells.csv'
            base = dict(commit='a' * 40, cells=10, scored=9, ran=40.0, dexterity=60.0, docVitality=99.0,
                        dupCells=2, outdatedCells=1, spreadCells=0, probes=10, bands={'UNSCORED': 1},
                        parts=dict(life=75.0, meanLife=74.0, probabilistic=99.0, meanProbabilistic=98.0, testVitality=10.0))
            entries = cell_report.record_history(out, 'fp1', base)
            self.assertEqual(len(entries), 1)
            self.assertIsNone(cell_report.trend_delta(entries))
            entries = cell_report.record_history(out, 'fp1', base)  # Deduplicated on same commit+fingerprint.
            self.assertEqual(len(entries), 1)
            newer = dict(base, commit='b' * 40, ran=50.0, dexterity=65.0,
                         parts=dict(base['parts'], life=80.0, testVitality=15.0))
            entries = cell_report.record_history(out, 'fp2', newer)
            self.assertEqual(len(entries), 2)
            delta = cell_report.trend_delta(entries)
            self.assertEqual((delta['dexterity'], delta['life'], delta['ran'], delta['testVitality']),
                             (5.0, 5.0, 10.0, 5.0))

    def test_cellular_criticality_fragmentation_and_supersession_clauses(self):
        import cell_clauses
        self.assertEqual(cell_clauses.criticality('tools/hooks/pre-push'), 'CRITICAL')
        self.assertEqual(cell_clauses.criticality('server_modules/eve_state_store_recovery.py'), 'CRITICAL')
        self.assertEqual(cell_clauses.criticality('server_modules/watchfusion_control.py'), 'HIGH')
        self.assertEqual(cell_clauses.criticality('docs/README.md'), 'LOW')
        self.assertEqual(cell_clauses.criticality('js/modules/features/audioflix/audioflix.fx.particles.js'), 'LOW')
        rows = [
            dict(cell='js/modules/features/ui/theme.css', criticality='LOW', fresh_pct=75.0, band='MAINTAINABLE',
                 sites=0, lines=10, ran_pct='', guarded_pct='', probabilistic_pct=100.0, dup_lines='', outdated='', spread=''),
            dict(cell='server_modules/eve_state_store_recovery.py', criticality='CRITICAL', fresh_pct=75.0, band='MAINTAINABLE',
                 sites=10, lines=20, ran_pct=0.0, guarded_pct=0.0, probabilistic_pct=100.0, dup_lines='', outdated='', spread=''),
        ]
        self.assertEqual(cell_report.worst_cells(rows, 2)[0]['cell'], 'server_modules/eve_state_store_recovery.py')
        tiers = cell_clauses.criticality_summary(rows)
        self.assertEqual((tiers['CRITICAL']['cells'], tiers['LOW']['cells']), (1, 1))
        # Fragmentation: 3 unlinked sync files in one area flag; linked wrapper chain does not.
        paths = ['js/modules/features/demo/a_sync.js', 'js/modules/features/demo/b_sync.js',
                 'js/modules/features/demo/c_sync.js', 'js/modules/features/demo/old_v1.js',
                 'js/modules/features/demo/old_v2.js', 'js/modules/features/demo/legacy_bridge.js']
        snap = SimpleNamespace(by_path=dict.fromkeys(paths), classes={p: (None, 'source-candidate') for p in paths})
        view = SimpleNamespace(paths={p: i for i, p in enumerate(paths)},
                               rows=[dict(path=p, category='source-candidate') for p in paths],
                               incoming={i: [] for i in range(len(paths))})
        frag = cell_clauses.fragmentation_leads(snap, view)
        self.assertEqual(len(frag), 1)
        self.assertEqual(frag[0]['authorityRole'], 'sync')
        sup = cell_clauses.supersession_leads(snap, {}, view)
        hints = {r['lifecycleHint'] for r in sup}
        self.assertIn('SUPERSEDED_VERSION_CANDIDATE', hints)
        self.assertIn('TRANSITIONAL_CANDIDATE', hints)

    def test_functional_participation_interconnectivity_and_calibration_readiness(self):
        import cell_clauses
        paths = ['server_modules/shared_ports.py', 'tools/WatchFusion/launcher.py', 'js/modules/core/sync.js']
        view = SimpleNamespace(
            paths={p: i for i, p in enumerate(paths)},
            rows=[dict(path=p, category='source-candidate') for p in paths],
            incoming={0: [dict(source=1, target=0)], 1: [], 2: []},
            outgoing={0: [], 1: [dict(source=1, target=0)], 2: []},
            memberships={0: {'entry:EveOS.html'}},
            contexts={'entry:EveOS.html': dict(kind='entry-candidate', label='EveOS.html')},
        )
        part = cell_clauses.functional_participation(view, 'server_modules/shared_ports.py')
        self.assertEqual(part['physicalArea'], 'server')
        self.assertEqual(part['participatesIn'], ['server', 'tools/WatchFusion'])
        self.assertEqual(part['crossSystemConsumers'], ['tools/WatchFusion'])
        self.assertTrue(part['multiSystem'])
        self.assertEqual(part['entryContexts'], ['EveOS.html'])

        snap = SimpleNamespace(
            by_path=dict.fromkeys(paths),
            classes={p: (None, 'source-candidate') for p in paths},
            referrers={'server_modules/shared_ports.py': {'tools/WatchFusion/launcher.py'}},
            text={'tools/WatchFusion/launcher.py': 'from server_modules.shared_ports import PORT\n'},
        )
        inter = cell_clauses.interconnectivity_summary(snap)
        self.assertEqual((inter['multiSystemCells'], inter['crossAreaLinks']), (1, 1))
        self.assertEqual(inter['topSharedCells'][0]['path'], 'server_modules/shared_ports.py')

        cal = cell_clauses.calibration_readiness({'server': 12, 'js/audioflix': 3}, {'server': 16, 'js/audioflix': 5}, target_per_area=15)
        self.assertEqual((cal['probedAreas'], cal['calibratedAreas']), (2, 1))
        self.assertEqual(cal['areasAtTarget'], ['server'])
        self.assertEqual(cal['underCalibrated'][0]['area'], 'js/audioflix')
        self.assertEqual(cal['underCalibrated'][0]['needed'], 10)


if __name__ == '__main__':
    unittest.main()
