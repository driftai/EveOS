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
            rows = report('--folder', 'src')['rows']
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
            self.assertNotIn(new['revision'], out.getvalue())


    def test_assertion_controls_accept_only_the_named_failure(self):
        from freshness_effects import detected
        self.assertTrue(detected(1, 'Error: ASSERT FAILED: missing warning\n    at f (run.js:61:2)', 'run.js', 61, 'missing warning'))
        for code, text in [(0, 'Error: ASSERT FAILED: missing warning'), (1, 'other failure'),
                           (1, 'Error: ASSERT FAILED: wrong thing\n    at f (run.js:61:2)'),
                           (1, 'Error: ASSERT FAILED: missing warning\n    at f (run.js:62:2)')]:
            self.assertFalse(detected(code, text, 'run.js', 61, 'missing warning'))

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

    def test_matrix_control_targets_only_the_exact_observed_source(self):
        from types import SimpleNamespace
        from freshness_effects import detected, reviewed, unique_line, verified_effects
        from qualification_capture import CATALOG, ROOT

        name = 'matrix-workshop-canvas'
        policy = json.loads((ROOT/CATALOG).read_bytes())['fixtures'][name]
        source, fixture = policy['effectSource'], policy['entry']
        files = {p:(ROOT/p).read_text(encoding='utf-8') for p in [fixture, *policy['sources'], *policy['dependencies']]}
        _, pin, ((line, before, _, assertion, message),) = reviewed(
            name, policy, lambda path: files[path].encode())
        self.assertEqual(unique_line(b'// comment\n' + files[source].encode(), before), line + 1)
        self.assertIsNone(unique_line(files[source].encode() + b'\n' + before.encode(), before))
        result = dict(line=line, assertion=assertion, inputsSha256=pin)
        capture = dict(fixture=name, contrasts=[result], environment=dict(statementPoints=True))
        measured = [dict(ordinal=5, line=line)]
        snap = SimpleNamespace(text=files)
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


if __name__ == '__main__':
    unittest.main()
