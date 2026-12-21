"""Retired cells leave a short, expiring tombstone; Git keeps their history."""
import json
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RECORD = ROOT / 'tools/dex/retired_cells.json'
FIELDS = {'id', 'path', 'retiredIn', 'retiredOn', 'expires'}
DATE = re.compile(r'^\d{4}-\d{2}-\d{2}$')


def git(*args):
    return subprocess.run(['git', '-C', str(ROOT), *args], capture_output=True)


class RetiredCells(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(RECORD.read_text(encoding='utf-8'))

    def test_tombstones_are_minimal_unique_and_expire(self):
        self.assertEqual(self.data['schema'], 'eveos.dex.retired-cells.v2')
        cells = self.data['cells']
        for cell in cells:
            self.assertEqual(set(cell), FIELDS, cell.get('path'))
            self.assertRegex(cell['retiredIn'], r'^[0-9a-f]{40}$')
            self.assertTrue(DATE.match(cell['retiredOn']) and DATE.match(cell['expires']))
            self.assertLess(cell['retiredOn'], cell['expires'])
        self.assertEqual(len({c['path'] for c in cells}), len(cells))
        self.assertEqual(len({c['id'] for c in cells}), len(cells))

    def test_retired_paths_are_gone_and_git_still_has_them(self):
        tracked = set(git('ls-files', '-z').stdout.decode().split('\0'))
        for cell in self.data['cells']:
            self.assertNotIn(cell['path'], tracked, 'retired cell is still tracked')
            if git('cat-file', '-e', cell['retiredIn']).returncode:
                self.skipTest('retiring commit not in this clone (shallow history)')
            self.assertEqual(git('cat-file', '-e', f"{cell['retiredIn']}^:{cell['path']}").returncode, 0)
            self.assertNotEqual(git('cat-file', '-e', f"{cell['retiredIn']}:{cell['path']}").returncode, 0)


if __name__ == '__main__':
    unittest.main()
