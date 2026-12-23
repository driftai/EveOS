"""Distinguish literal unittest discovery strings from actual lane registration."""
import json
import unittest
from collections import defaultdict
from types import SimpleNamespace

from analyzer_lanes import lane_coverage, test_runner


class LaneDiscovery(unittest.TestCase):
    def test_code_examples_and_child_working_directories_are_not_root_lanes(self):
        texts = {
            'package.json': json.dumps({'scripts': {
                'test': 'python -m unittest discover -s registered',
                'child': 'python tools/child_runner.py'}}),
            'registered/test_live.py': '',
            'tests/test_root.py': '',
            'orphan/test_lost.py': '',
            'unregistered/child/test_case.py': '',
            'tests/test_illustration.py': "example = 'discover -s unregistered/child'",
            'tools/child_runner.py': "subprocess.run(['unittest','discover','-s','tests'], cwd=CHILD)",
            'lib/discovery_note.py': "example = 'discover -s orphan'",
            'lib/qualified_note.py': "example = 'discover -s unregistered/child'",
        }
        classes = {p: ('fixture', 'test-candidate' if '/test_' in p else 'source-candidate')
                   for p in texts}
        snap = SimpleNamespace(by_path=texts, text=texts, classes=classes)
        refs = defaultdict(lambda: dict(referencingFiles=0, documentationFiles=0))
        rows = test_runner(snap, refs, lane_coverage(snap))
        self.assertEqual(rows['registered/test_live.py']['lanes'], ['unittest-discover:package.json#test'])
        self.assertEqual(rows['registered/test_live.py']['state'], 'COVERED')
        for path in ('tests/test_root.py', 'orphan/test_lost.py'):
            self.assertEqual(rows[path]['state'], 'NO_RUNNER')
            self.assertEqual(rows[path]['lanes'], [])
        row = rows['unregistered/child/test_case.py']
        self.assertEqual(row['state'], 'UNKNOWN')
        self.assertEqual(row['lanes'], [])
        self.assertEqual(row['writtenDiscoveryCandidates'], ['written-discover:lib/qualified_note.py'])
