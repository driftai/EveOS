import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import unittest.mock

import living_identity as L
from ledger import validate

DAY = 86400


class LivingIdentity(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.clock = 1_700_000_000
        self.git('init', '-q')
        self.git('config', 'user.name', 'Fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')

    def git(self, *args):
        env = dict(os.environ, GIT_AUTHOR_DATE=f'@{self.clock} +0000', GIT_COMMITTER_DATE=f'@{self.clock} +0000')
        env = {k: v for k, v in env.items() if k in ('GIT_AUTHOR_DATE', 'GIT_COMMITTER_DATE') or not k.startswith('GIT_')}
        return subprocess.run(['git', *args], cwd=self.root, env=env, check=True, capture_output=True).stdout.decode()

    def commit(self, files=(), removed=(), moves=(), days=1):
        self.clock += days * DAY
        for old, new in moves:
            (self.root / new).parent.mkdir(parents=True, exist_ok=True)
            self.git('mv', old, new)
        for name, text in dict(files).items():
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text(text)
        for name in removed:
            self.git('rm', '-q', name)
        self.git('add', '-A')
        self.git('commit', '-qm', 'step')
        return self.git('rev-parse', 'HEAD').strip()

    def ids(self):
        ledger, suggestions = L.derive(self.root)
        validate(ledger)
        return {r['path']: r for r in ledger['records'] if r['state'] == 'active'}, \
               {r['path']: r for r in ledger['records'] if r['state'] == 'retired'}, suggestions

    def test_edits_and_exact_moves_keep_identity(self):
        born = self.commit({'a.py': 'x = 1\n' * 20})
        first = self.ids()[0]['a.py']['id']
        self.assertEqual(first, L.cell_id(born, 'a.py'))
        self.commit({'a.py': 'x = 2\n' * 20})
        self.commit(moves=[('a.py', 'pkg/a.py')])
        active, _, suggestions = self.ids()
        self.assertEqual(active['pkg/a.py']['id'], first)
        self.assertEqual(suggestions, [])

    def test_edited_rename_is_a_suggestion_until_a_decision_confirms_it(self):
        self.commit({'old.js': ''.join(f'line {i}\n' for i in range(40))})
        original = self.ids()[0]['old.js']['id']
        moved = self.commit(moves=[('old.js', 'new.js')], files={'new.js': ''.join(f'line {i}\n' for i in range(36)) + 'edit\n'})
        active, retired, suggestions = self.ids()
        self.assertNotEqual(active['new.js']['id'], original)
        self.assertEqual(retired['old.js']['id'], original)
        self.assertEqual([(s['priorPath'], s['path']) for s in suggestions], [('old.js', 'new.js')])
        decision = dict(schema='eveos.dex.lineage-decisions.v1', derivedFrom=[],
                        continues=[{'commit': moved, 'path': 'new.js', 'from': 'old.js'}])
        self.commit({L.DECISIONS: json.dumps(decision)})
        active, retired, suggestions = self.ids()
        self.assertEqual(active['new.js']['id'], original)
        self.assertNotIn('old.js', retired)
        self.assertEqual(suggestions, [])

    def test_deleted_cells_leave_expiring_tombstones_and_reappearance_is_a_new_cell(self):
        self.commit({'keep.txt': 'k\n', 'gone.txt': 'g\n'})
        original = self.ids()[0]['gone.txt']['id']
        self.commit(removed=['gone.txt'])
        self.assertEqual(self.ids()[1]['gone.txt']['id'], original)
        self.commit({'keep.txt': 'k2\n'}, days=L.TOMBSTONE_DAYS + 1)
        self.assertNotIn('gone.txt', self.ids()[1])
        self.commit({'gone.txt': 'g\n'})
        self.assertNotEqual(self.ids()[0]['gone.txt']['id'], original)

    def test_derived_cells_record_their_parents(self):
        self.commit({'a.py': 'a\n', 'b.py': 'b\n'})
        before = self.ids()[0]
        decisions = dict(schema='eveos.dex.lineage-decisions.v1', continues=[], derivedFrom=[])
        self.commit({L.DECISIONS: json.dumps(decisions)})
        child = self.commit({'c.py': 'c\n'})
        decisions['derivedFrom'] = [{'commit': child, 'path': 'c.py', 'parents': ['a.py', 'b.py']}]
        self.commit({L.DECISIONS: json.dumps(decisions)})
        parents = self.ids()[0]['c.py']['parents']
        self.assertEqual(parents, sorted([before['a.py']['id'], before['b.py']['id']]))

    def test_relationships_keep_their_cell_ids_across_a_move(self):
        from awareness import build_graph
        from interconnectivity import build
        self.commit({'js/app.js': "import { helper } from './helper.js';\nhelper();\n",
                     'js/helper.js': 'export function helper(){ return 1; }\n'})
        def edges():
            ledger, _ = L.derive(self.root)
            graph = build_graph(self.root, 'HEAD', ledger, None)
            names = {n['id']: n['path'] for n in graph['nodes']}
            build(graph)  # interconnectivity accepts the living ledger as-is
            return {(e['source'], e['target']) for e in graph['edges']}, names
        before, _ = edges()
        self.commit({'js/app.js': "import { helper } from './lib/helper.js';\nhelper();\n"},
                    moves=[('js/helper.js', 'js/lib/helper.js')])
        after, names = edges()
        self.assertEqual(after, before)
        self.assertIn('js/lib/helper.js', names.values())

    def test_branch_merges_keep_moved_ids_and_give_branch_births_the_merge_commit(self):
        self.commit({'core.py': 'value = 1\n' * 20, 'main.txt': 'm\n'})
        original = self.ids()[0]['core.py']['id']
        self.git('checkout', '-qb', 'side')
        self.commit({'feature.py': 'f = 1\n'}, moves=[('core.py', 'lib/core.py')])
        self.git('checkout', '-q', '-')
        self.commit({'main.txt': 'm2\n'})
        self.clock += DAY
        self.git('merge', '-q', '--no-ff', '-m', 'merge side', 'side')
        merge = self.git('rev-parse', 'HEAD').strip()
        active, _, suggestions = self.ids()
        self.assertEqual(active['lib/core.py']['id'], original)
        self.assertEqual(active['feature.py']['id'], L.cell_id(merge, 'feature.py'))
        self.assertEqual(suggestions, [])
        self.assertEqual(L.derive(self.root)[0], L.derive(self.root)[0])  # deterministic

    def test_shallow_or_incomplete_history_is_refused(self):
        self.commit({'a.txt': 'a\n'})
        with unittest.mock.patch.object(L, 'history', return_value=[]):
            with self.assertRaisesRegex(ValueError, 'does not cover'):
                L.derive(self.root)


if __name__ == '__main__':
    unittest.main()
