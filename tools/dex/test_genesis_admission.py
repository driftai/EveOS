import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import admission as A
import genesis as G


class Fixture(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.git('init', '-q')
        self.git('config', 'user.name', 'Fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')

    def git(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        return subprocess.run(['git', *args], cwd=self.root, env=env, check=True, capture_output=True).stdout.decode()

    def write(self, files):
        for name, text in files.items():
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text(text)
        self.git('add', '-A')

    def commit(self, files=None):
        self.write(files or {})
        self.git('commit', '-qm', 'step')
        return self.git('rev-parse', 'HEAD').strip()

    def seal(self):
        data = G.seal(self.root, 'HEAD', 'Owner, fixture')
        return self.commit({G.GENESIS: json.dumps(data)})


class Genesis(Fixture):
    def test_sealed_cells_are_issued_and_later_births_are_counted(self):
        self.commit({'a.py': 'a = 1\n', 'b.py': 'b = 1\n'})
        self.seal()
        self.commit({'c.py': 'c = 1\n'})
        view = G.issued(self.root)
        self.assertEqual((view['generation0'], view['retiredSince']), (2, 0))
        self.assertEqual(view['bornSince'], 2)  # c.py and genesis.json itself
        self.assertEqual(G.verify(self.root), [])

    def test_rewritten_history_breaks_the_sealed_digest(self):
        self.commit({'a.py': 'a = 1\n'})
        sealed = G.seal(self.root, 'HEAD', 'Owner, fixture')
        sealed['digest'] = '0' * 64
        self.commit({G.GENESIS: json.dumps(sealed)})
        self.assertTrue(any('digest' in p for p in G.verify(self.root)))

    def test_no_genesis_reports_draft(self):
        self.commit({'a.py': 'a = 1\n'})
        self.assertIsNone(G.issued(self.root))
        self.assertEqual(G.verify(self.root), ['No genesis.json at HEAD'])


class Admission(Fixture):
    def test_check_deletion_needs_an_approved_retirement(self):
        self.commit({'tests/test_a.py': 'assert True\n'})
        self.git('rm', '-q', 'tests/test_a.py')
        problems, _ = A.review(self.root, lane_check=False)
        self.assertTrue(any('tests/test_a.py' in p for p in problems))
        self.write({A.RETIREMENTS: json.dumps({'schema': 'eveos.dex.retirements.v1', 'retired': [
            {'path': 'tests/test_a.py', 'approvedBy': 'Owner', 'approvedAt': '2026-12-24', 'reason': 'covered'}]})})
        self.assertEqual(A.review(self.root, lane_check=False)[0], [])

    def test_sealed_genesis_cannot_be_edited(self):
        self.commit({'a.py': 'a = 1\n'})
        self.seal()
        self.write({G.GENESIS: '{}'})
        self.assertTrue(any('Genesis is sealed' in p for p in A.review(self.root, lane_check=False)[0]))

    def test_unknown_lineage_commit_is_blocked(self):
        self.commit({'a.py': 'a = 1\n'})
        self.write({A.DECISIONS: json.dumps({'schema': 'eveos.dex.lineage-decisions.v1', 'continues': [
            {'commit': 'f' * 40, 'path': 'b.py', 'from': 'a.py', 'reason': 'rename'}]})})
        self.assertTrue(any('unknown commit' in p for p in A.review(self.root, lane_check=False)[0]))

    def test_lost_assertions_are_noted_not_blocked(self):
        self.commit({'tests/a.test.js': 'assert(1);\nassert(2);\n'})
        self.write({'tests/a.test.js': 'assert(1);\n'})
        problems, notes = A.review(self.root, lane_check=False)
        self.assertEqual(problems, [])
        self.assertTrue(any('1 fewer assertions' in n for n in notes))

    def test_helpers_are_not_checks(self):
        self.assertFalse(A.is_check('tests/helpers/codex.test.js'))
        self.assertTrue(A.is_check('tools/smoke/x_smoke.js'))
        self.assertTrue(A.is_check('tools/dex/test_genesis_admission.py'))

    def test_cross_system_source_deletion_blocks_until_consumer_updated_or_approved(self):
        self.commit({
            'server_modules/shared_ports.py': 'PORT = 8765\n',
            'tools/WatchFusion/consumer.py': 'from server_modules import shared_ports\nprint(shared_ports.PORT)\n',
        })
        # Deleting shared module without updating cross-system consumer is blocked.
        self.git('rm', '-q', 'server_modules/shared_ports.py')
        problems, notes = A.review(self.root, lane_check=False)
        self.assertTrue(any('consumed across subsystems' in p and 'tools/WatchFusion/consumer.py' in p for p in problems), problems)

        # Updating the cross-system consumer in the same commit unblocks deletion cleanly.
        self.write({'tools/WatchFusion/consumer.py': 'PORT = 8765\nprint(PORT)\n'})
        problems2, _ = A.review(self.root, lane_check=False)
        self.assertEqual(problems2, [])

        # Restoring consumer reference and recording owner approval turns block into a note.
        self.write({
            'tools/WatchFusion/consumer.py': 'from server_modules import shared_ports\nprint(shared_ports.PORT)\n',
            A.RETIREMENTS: json.dumps({'schema': 'eveos.dex.retirements.v1', 'retired': [{
                'path': 'server_modules/shared_ports.py', 'approvedBy': 'Owner', 'approvedAt': '2026-12-25', 'reason': 'migrated'
            }]})
        })
        problems3, notes3 = A.review(self.root, lane_check=False)
        self.assertEqual(problems3, [])
        self.assertTrue(any('retired with owner approval' in n for n in notes3), notes3)


if __name__ == '__main__':
    unittest.main()
