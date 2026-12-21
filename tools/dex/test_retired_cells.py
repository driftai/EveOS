"""Retired cells keep their identity and exact last content, so they can be traced or restored."""
import hashlib
import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RECORD = ROOT / 'tools/dex/retired_cells.json'
FIELDS = {'path', 'draftIdentity', 'identityState', 'revision', 'mode', 'sha256', 'lastChangedIn',
          'retiredFrom', 'evidence', 'reason', 'replacedBy'}


def git(*args, check=True):
    return subprocess.run(['git', '-C', str(ROOT), *args], capture_output=True, check=check)


class RetiredCells(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(RECORD.read_text(encoding='utf-8'))

    def test_records_are_complete_and_unique(self):
        self.assertEqual(self.data['schema'], 'eveos.dex.retired-cells.v1')
        cells = self.data['cells']
        self.assertTrue(cells)
        for cell in cells:
            self.assertEqual(set(cell), FIELDS, cell['path'])
            self.assertRegex(cell['revision'], r'^[0-9a-f]{40}$')
            self.assertRegex(cell['sha256'], r'^[0-9a-f]{64}$')
        self.assertEqual(len({c['path'] for c in cells}), len(cells))
        self.assertEqual(len({c['draftIdentity'] for c in cells}), len(cells))

    def test_retired_paths_are_gone_and_restorable_from_history(self):
        tracked = set(git('ls-files', '-z').stdout.decode().split('\0'))
        for cell in self.data['cells']:
            self.assertNotIn(cell['path'], tracked, 'retired cell is still tracked')
            found = git('rev-parse', '--verify', '-q', f"{cell['retiredFrom']}:{cell['path']}", check=False)
            if found.returncode:
                self.skipTest('retiredFrom commit not in this clone (shallow history)')
            self.assertEqual(found.stdout.decode().strip(), cell['revision'])
            raw = git('cat-file', 'blob', cell['revision']).stdout
            self.assertEqual(hashlib.sha256(raw).hexdigest(), cell['sha256'])


if __name__ == '__main__':
    unittest.main()
