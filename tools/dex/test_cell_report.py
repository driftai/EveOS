"""dex cells reads existing evidence only and rebuilds when that evidence changes."""
import json
from pathlib import Path
import tempfile
import unittest

import cell_report


class CellReport(unittest.TestCase):
    def write_probes(self, repo, rows):
        folder = repo / cell_report.PROBES
        folder.mkdir(parents=True, exist_ok=True)
        (folder / 'run.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')

    def test_catch_rate_shrinks_thin_areas_toward_the_overall_rate(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            self.assertEqual(cell_report.catch_rates(repo), (None, 0))
            rows = [dict(path=f'server/a{i}.py', ordinal=1, area='server', verdict='KILLED') for i in range(4)]
            rows += [dict(path=f'server/b{i}.py', ordinal=1, area='server', verdict='SURVIVED') for i in range(4)]
            rows += [dict(path='tools/audit/x.mjs', ordinal=1, area='tools/audit', verdict='KILLED'),
                     dict(path='tools/audit/x.mjs', ordinal=1, area='tools/audit', verdict='KILLED'),  # duplicate probe
                     dict(path='tools/audit/y.mjs', ordinal=2, area='tools/audit', verdict='PINNED_ONLY')]
            self.write_probes(repo, rows)
            rate, probes = cell_report.catch_rates(repo)
            self.assertEqual(probes, 9)
            overall = 5 / 9
            self.assertAlmostEqual(rate('server_modules/z.py'), (4 + 5 * overall) / (8 + 5))
            self.assertAlmostEqual(rate('tools/audit/q.mjs'), (1 + 5 * overall) / (1 + 5))
            self.assertLess(rate('tools/audit/q.mjs'), 1)  # One caught probe is not certainty.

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


if __name__ == '__main__':
    unittest.main()
