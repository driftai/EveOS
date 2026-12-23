import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import freshness_estimate as estimate
import freshness_share as share


def row(path, sites, useful=0, dead=0, observed=0, exact=None, unused=0, defs=0):
    return dict(path=path, sites=sites, useful=useful, dead=dead, observed=observed, exact=exact,
                evidence=dict(unusedCandidateCount=unused if defs else None, topLevelDefinitions=defs))


class Estimate(unittest.TestCase):
    def test_prior_follows_references_and_is_labelled_thin_evidence(self):
        refs = {'used.js': dict(referencingFiles=3, documentationFiles=0),
                'docs-only.js': dict(referencingFiles=1, documentationFiles=1),
                'orphan.js': dict(referencingFiles=0, documentationFiles=0)}
        rows = [row('used.js', 100), row('docs-only.js', 100), row('orphan.js', 100)]
        estimate.annotate(rows, refs)
        got = {r['path']: r['estimate'] for r in rows}
        self.assertEqual(got['used.js']['percent'], 75.0)
        self.assertEqual(got['used.js']['band'], 'MAINTAINABLE')
        self.assertEqual((got['docs-only.js']['percent'], got['docs-only.js']['priorBasis']), (20.0, 'documentation-mention-only'))
        self.assertEqual(got['orphan.js']['band'], 'PRACTICALLY_DEAD')
        self.assertTrue(all(e['evidenceLevel'] == 'THIN' and e['kind'] == 'ESTIMATE' for e in got.values()))

    def test_written_test_route_counts_as_reference_not_execution(self):
        rows = [row('tests/x.test.js', 10)]
        estimate.annotate(rows, {'tests/x.test.js': dict(referencingFiles=0, documentationFiles=0, laneCovered=True)})
        self.assertEqual((rows[0]['estimate']['percent'], rows[0]['estimate']['priorBasis']), (75.0, 'written-test-route-candidate'))
        self.assertEqual(rows[0]['estimate']['directShare'], 0)
        self.assertEqual(rows[0]['estimate']['evidenceLevel'], 'THIN')

    def test_uncertain_and_manual_test_lanes_are_not_reported_as_unwired(self):
        rows = [dict(row('tools/dex/test_unknown.py', 10), category='test-candidate'),
                dict(row('tests/manual.test.js', 10), category='test-candidate'),
                dict(row('tests/referenced.test.js', 10), category='test-candidate')]
        refs = {rows[0]['path']: dict(referencingFiles=0, documentationFiles=0, testRunner=dict(state='UNKNOWN')),
                rows[1]['path']: dict(referencingFiles=1, documentationFiles=1, testRunner=dict(state='MANUAL_ONLY'),
                                     documentedInvocationDocuments=['usage.md']),
                rows[2]['path']: dict(referencingFiles=1, documentationFiles=0, testRunner=dict(state='UNKNOWN'))}
        estimate.annotate(rows, refs)
        self.assertEqual([(r['estimate']['percent'], r['estimate']['priorBasis']) for r in rows],
                         [(50, 'test-lane-unverified'), (50, 'documented-manual-test'),
                          (75, 'referenced-test-lane-unverified')])

    def test_unwired_tests_and_templates_are_not_scored_dead(self):
        none = dict(referencingFiles=0, documentationFiles=0)
        rows = [dict(row('tests/orphan.test.mjs', 10), category='test-candidate'),
                row('server/x.example.py', 10), row('src/orphan.js', 10)]
        estimate.annotate(rows, {r['path']: none for r in rows})
        got = [(r['estimate']['priorBasis'], r['estimate']['band']) for r in rows]
        self.assertEqual(got, [('test-without-registered-lane', 'NEEDS_ACTION'), ('template', 'MAINTAINABLE'),
                               ('unreferenced', 'PRACTICALLY_DEAD')])

    def test_written_tool_roles_do_not_infer_legacy_necessity(self):
        refs = {'tools/a/verify_backup.py': dict(referencingFiles=1, documentationFiles=1),
                'tools/a/build.py': dict(referencingFiles=0, documentationFiles=0, entryPoint=True),
                'tools/legacy/fix.py': dict(referencingFiles=0, documentationFiles=0, entryPoint=True),
                'server/launcher.py': dict(referencingFiles=0, documentationFiles=0, entryPoint=True)}
        rows = [row(path, 10) for path in refs]
        estimate.annotate(rows, refs)
        got = [(r['estimate']['priorBasis'], r['estimate']['band']) for r in rows]
        self.assertEqual(got, [('documentation-mention-only', 'PRACTICALLY_DEAD'), ('manual-tool', 'MAINTAINABLE'),
                               ('unreferenced', 'PRACTICALLY_DEAD'), ('unreferenced', 'PRACTICALLY_DEAD')])

    def test_nested_documented_command_is_a_manual_role_not_a_basename_guess(self):
        from analyzer_evidence import references, token_index
        path = 'tools/portal/tools/fixture-relative-cli.py'
        doc = 'tools/portal/README.txt'
        texts = {path: 'print("line cap")', doc: '  python tools/fixture-relative-cli.py'}
        def invocation():
            snap = SimpleNamespace(by_path={p: None for p in texts}, text=texts, referrers={})
            refs = references(snap, token_index(snap))[path]
            refs['documentedInvocationDocuments'] = estimate.documented_invocations(snap, [path], {}).get(path, [])
            return refs
        ref = invocation()
        self.assertEqual(ref['documentedInvocationDocuments'], [doc])
        self.assertEqual(estimate.prior(ref, {}, path), (0.55, 'manual-tool'))
        texts['tools/fixture-relative-cli.py'] = 'print("another owner")'
        ref = invocation()
        self.assertEqual(ref['documentedInvocationDocuments'], [])
        self.assertEqual(estimate.prior(ref, {}, path), (0.2, 'documentation-mention-only'))

    def test_helpers_runners_and_script_folders_are_classified_by_role(self):
        none = dict(referencingFiles=0, documentationFiles=0)
        rows = [dict(row('tools/w/tests/smoke/helpers/git-scope.js', 10), category='test-candidate'),
                dict(row('tools/w/tests/helpers/fixture_smoke.js', 10), category='test-candidate'),
                dict(row('tools/w/tests/sync-lab/run-all.mjs', 10), category='test-candidate'),
                row('tools/w/scripts/diagnose-thing.cjs', 10)]
        estimate.annotate(rows, {r['path']: none for r in rows})
        got = [r['estimate']['priorBasis'] for r in rows]
        self.assertEqual(got, ['unreferenced', 'test-without-registered-lane', 'manual-runner', 'manual-tool'])

    def test_pure_reexport_shims_are_compatibility_aliases(self):
        from freshness import reexport_only
        shim = "from .core.stream import receive\n# Deprecated alias\n__all__ = ['receive']\n"
        self.assertTrue(reexport_only('pkg/handler.py', shim))
        self.assertTrue(reexport_only('a/b.js', "export { x } from './x.js';\n"))
        self.assertFalse(reexport_only('pkg/real.py', shim + 'def run():\n    return 1\n'))
        rows = [row('pkg/handler.py', 10)]
        estimate.annotate(rows, {'pkg/handler.py': dict(referencingFiles=0, documentationFiles=0, reexportOnly=True)})
        self.assertEqual((rows[0]['estimate']['priorBasis'], rows[0]['estimate']['band']),
                         ('compatibility-alias', 'MAINTAINABLE'))

    def test_python_shims_allow_multiline_exports_but_not_initialization(self):
        from freshness import reexport_only

        shim = ('"""Backward compatibility for readers.\nKeep the old import path."""\n'
                'from .session import (\n    start as begin,\n    stop,\n)\n'
                '__all__ = [\n    "begin",\n    "stop",\n]\n')
        self.assertTrue(reexport_only('pkg/old.py', shim))
        for source in (
            shim + 'begin()\n',
            'from .session import start; start()\n',
            'from .session import start\n__all__ = build_exports()\n',
            'from __future__ import annotations\n',
            'from .session import (\n',
        ):
            with self.subTest(source=source):
                self.assertFalse(reexport_only('pkg/active.py', source))

    def test_direct_evidence_moves_the_estimate_and_raises_evidence_level(self):
        refs = {'a.js': dict(referencingFiles=0, documentationFiles=0)}
        rows = [row('a.js', 10, useful=2, dead=1, observed=6)]
        estimate.annotate(rows, refs)
        e = rows[0]['estimate']
        # 2 useful at 1.0, 4 other observed at 0.9, 1 dead at 0, 3 unknown at the orphan prior 0.2.
        self.assertEqual(e['percent'], round((2 + 4 * 0.9 + 3 * 0.2) * 10, 2))
        self.assertEqual(e['evidenceLevel'], 'STRONG')
        self.assertEqual(e['directShare'], 70.0)

    def test_unused_python_definitions_lower_the_prior(self):
        refs = {'m.py': dict(referencingFiles=2, documentationFiles=0)}
        rows = [row('m.py', 40, unused=2, defs=4)]
        estimate.annotate(rows, refs)
        self.assertEqual(rows[0]['estimate']['percent'], 56.25)

    def test_conflicting_observations_stay_unknown_in_estimates(self):
        item = dict(row('a.js', 2, observed=2), conflicts=[1])
        summary = estimate.annotate([item], {'a.js':dict(referencingFiles=1)})
        self.assertEqual(item['estimate']['directShare'], 50)
        self.assertEqual(item['estimate']['percent'], 82.5)
        self.assertIsNone(summary['priorCalibration']['meanAbsoluteError'])

    def test_calibrate_the_prior_against_proven_labels_without_feeding_it_the_answer(self):
        items = [row('owner.js', 4, useful=2, dead=1, observed=3), row('other.js', 1, dead=1, exact=0)]
        summary = estimate.annotate(items, {'owner.js':dict(referencingFiles=1)})
        # Prior-only error is 25 + 25 + 75 + 20 points over four resolved sites.
        self.assertEqual(summary['priorCalibration'], dict(resolvedSites=4, meanAbsoluteError=36.25))
        self.assertEqual(items[1]['estimate']['errorVsExact'], 0)

    def test_proven_readings_calibrate_the_estimate(self):
        refs = {'p.js': dict(referencingFiles=1, documentationFiles=0)}
        rows = [row('p.js', 4, useful=4, observed=4, exact=100.0), row('n.js', 0)]
        summary = estimate.annotate(rows, refs)
        self.assertEqual(rows[0]['estimate']['errorVsExact'], 0.0)
        self.assertNotIn('estimate', rows[1])
        self.assertEqual(summary['calibration'], dict(provenReadings=1, meanAbsoluteError=0.0))
        self.assertEqual(sum(summary['distribution'].values()), 1)


class Share(unittest.TestCase):
    def test_shared_effects_cannot_borrow_local_hits_or_coerce_ordinals(self):
        snap = SimpleNamespace(commit='c' * 40, by_path={'x.js': SimpleNamespace(oid='r')})
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / 'bundle.json'
            for hits, effects in (([2],[1]), ([1.5],[1]), ([True],[1]), ([1],['1']), ([1,1],[])):
                with self.subTest(hits=hits, effects=effects):
                    cell = dict(revision='r', hits=hits, effects=effects)
                    out.write_text(json.dumps(dict(schema=share.SCHEMA,commit=snap.commit,cells={'x.js':cell})))
                    local = {'x.js':dict(hits={1},effects={},receipts=[])}
                    with self.assertRaises(ValueError):
                        share.merge(local, snap, out)
                    self.assertEqual(local['x.js']['effects'], {})
                    self.assertEqual(local['x.js']['hits'], {1})

    def test_export_then_merge_keeps_only_matching_revisions(self):
        runtime = {'a.js': dict(hits={1, 2}, effects={2: {'proof': 'x'}}, receipts=[dict(fixture='f', captureCommit='c' * 40, continuity='CURRENT_CAPTURE', sites=[1, 2], verifiedEffects=[2])]),
                   'b.js': dict(hits={5}, effects={}, receipts=[dict(fixture='g', captureCommit='c' * 40,
                         continuity='CURRENT_CAPTURE', sites=[5])]),
                     'old.js': dict(hits={1}, effects={1:{}}, receipts=[dict(fixture='g', captureCommit='b' * 40,
                         continuity='EXACT_INPUTS_UNCHANGED', sites=[1], verifiedEffects=[1])])}
        revisions = {'a.js': 'r1', 'b.js': 'r2', 'old.js': 'r3'}
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / 'bundle.json'
            share.export(out, 'c' * 40, runtime, revisions)
            data = json.loads(out.read_text())
            self.assertEqual(data['schema'], share.SCHEMA)
            self.assertNotIn('old.js', data['cells'])
            fresh = {}
            snap = SimpleNamespace(commit='c' * 40, by_path={'a.js': SimpleNamespace(oid='r1'), 'b.js': SimpleNamespace(oid='changed')})
            merged = share.merge(fresh, snap, out)
            snap.commit = 'd' * 40
            self.assertEqual(share.merge({}, snap, out), dict(accepted=0, stale=2))
        self.assertEqual(merged, dict(accepted=1, stale=1))
        self.assertEqual(fresh['a.js']['hits'], set())
        self.assertEqual(fresh['a.js']['effects'], {})
        self.assertEqual(fresh['a.js']['receipts'][0]['reportedEffects'], [2])
        self.assertNotIn('b.js', fresh)


if __name__ == '__main__':
    unittest.main()
