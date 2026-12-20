"""Fixture contracts for advisory analyzer observations keyed by draft cell identity."""
from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import analyzer_evidence as analyzers
import dex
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
            'tools/smoke/one_smoke.js': "require('./one_smoke.helpers.js');\nuse(one_smoke_support);\n",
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
        self.assertEqual(results['tools/smoke/one_smoke_support.js']['test-runner']['lanes'],
                         ['referenced-by-covered:tools/smoke/one_smoke.js'])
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

    def test_advisory_cell_surfaces_evidence_only_when_asked(self):
        plain = json.loads(self.run_dex('advisory-cell', '--repo', str(self.repo), '--key', 'lib/mod.py'))
        self.assertNotIn('analyzerEvidence', plain)
        cell = json.loads(self.run_dex('advisory-cell', '--repo', str(self.repo), '--key', 'lib/mod.py',
                                       '--analyzer-evidence'))
        evidence = cell['analyzerEvidence']
        self.assertEqual(evidence['commit'], self.commit)
        self.assertEqual(evidence['python-symbols']['unreferenced'], ['orphan_fn'])
        self.assertEqual(evidence['test-runner'], 'NOT_APPLICABLE')


if __name__ == '__main__':
    unittest.main()
