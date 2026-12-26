import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_reuse_store as crs


class CheckReuseStoreTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix='dex-reuse-test-')
        self.root = Path(self._tmp.name).resolve()
        self._poison_before = set(crs._PROCESS_POISON)

    def tearDown(self):
        crs._PROCESS_POISON.clear()
        crs._PROCESS_POISON.update(self._poison_before)
        self._tmp.cleanup()

    def test_helpers_and_empty_or_invalid_load(self):
        self.assertEqual(len(crs.command_digest('node test.js')), 64)
        self.assertEqual(crs.row_generation(None), (False, None))
        self.assertEqual(crs.row_generation({'generation': 'g1'}), (True, 'g1'))
        self.assertIn('deferred', crs.invalidation_diagnostic(crs.DeferredInvalidation('deferred')))
        self.assertEqual(crs.invalidation_diagnostic(ValueError('bad')), 'ValueError')

        empty = crs.load(self.root)
        self.assertEqual(empty, {'schema': crs.SCHEMA, 'checks': {}})
        # Strict load on confirmed absence initializes empty store cleanly.
        self.assertEqual(crs.load(self.root, strict=True), {'schema': crs.SCHEMA, 'checks': {}})

        target = self.root / crs.STORE
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text('{"schema":"wrong","checks":{}}', encoding='utf-8')
        # Non-strict fails closed to empty; strict raises ValueError.
        self.assertEqual(crs.load(self.root)['checks'], {})
        with self.assertRaises(ValueError):
            crs.load(self.root, strict=True)

    def test_update_checks_shards_compaction_and_generation_cas(self):
        cmd = 'node --test tests/alpha.test.js'
        rows = {
            cmd: {'exit': 0, 'sourceStable': True, 'generation': 'gen-1', 'files': {'a.js': 'h1'}, 'context': {'argv': ['node', '--test', 'tests/alpha.test.js']}},
            f'{cmd} :: case1': {'exit': 0, 'sourceStable': True, 'files': {'shared.js': 's1', 'only1.js': 'o1'}},
            f'{cmd} :: case2': {'exit': 0, 'sourceStable': True, 'files': {'shared.js': 's1', 'only2.js': 'o2'}},
        }
        self.assertTrue(crs.update_checks(self.root, rows))

        # Shard compacts shared files while load_cases/load hydrate full per-case file maps.
        shard = crs.shard_path(self.root / crs.STORE, cmd)
        raw_shard = json.loads(shard.read_text(encoding='utf-8'))
        self.assertEqual(raw_shard['schema'], crs.CASE_SCHEMA)
        self.assertEqual(raw_shard['shared'], {'shared.js': 's1'})
        self.assertNotIn('shared.js', raw_shard['cases'][f'{cmd} :: case1']['files'])

        cases = crs.load_cases(self.root, cmd)
        self.assertEqual(cases[f'{cmd} :: case1']['files'], {'shared.js': 's1', 'only1.js': 'o1'})
        self.assertEqual(cases[f'{cmd} :: case2']['files'], {'shared.js': 's1', 'only2.js': 'o2'})
        full = crs.load(self.root, include_cases=True)
        self.assertIn(f'{cmd} :: case1', full['checks'])

        # Stale expected generation rejects update without overwriting.
        stale_ok = crs.update_checks(
            self.root,
            {cmd: {'exit': 0, 'sourceStable': True, 'generation': 'gen-2', 'files': {}}},
            expected=(cmd, (True, 'wrong-gen')),
        )
        self.assertFalse(stale_ok)
        self.assertEqual(crs.load(self.root, include_cases=False)['checks'][cmd]['generation'], 'gen-1')

        # Matching expected generation succeeds.
        match_ok = crs.update_checks(
            self.root,
            {cmd: {'exit': 0, 'sourceStable': True, 'generation': 'gen-2', 'files': {}}},
            expected=(cmd, (True, 'gen-1')),
        )
        self.assertTrue(match_ok)
        self.assertEqual(crs.load(self.root, include_cases=False)['checks'][cmd]['generation'], 'gen-2')

    def test_mark_unstable_and_resurrection_block(self):
        cmd = 'python -B tests/beta.py'
        crs.update_checks(self.root, {
            cmd: {'exit': 0, 'sourceStable': True, 'generation': 'g1', 'files': {}},
            f'{cmd} :: t1': {'exit': 0, 'sourceStable': True, 'files': {'x.py': 'h1'}},
        })
        self.assertTrue(crs.mark_unstable(self.root, ['python', '-B', 'tests/beta.py'], 1))
        after = crs.load(self.root, include_cases=True)['checks']
        self.assertFalse(after[cmd]['sourceStable'])
        self.assertEqual(after[cmd]['lastUnstableExit'], 1)
        self.assertFalse(after[f'{cmd} :: t1']['sourceStable'])

    def test_deferred_invalidation_markers_poison_drain_and_legacy_inline_cases(self):
        cmd = 'node tools/smoke/gamma.js'
        crs.update_checks(self.root, {
            cmd: {'exit': 0, 'sourceStable': True, 'generation': 'g1', 'files': {}},
            f'{cmd} :: c1': {'exit': 0, 'sourceStable': True, 'files': {'g.js': 'h1'}},
        })
        self.assertFalse(crs.poisoned(self.root, cmd))

        with self.assertRaises(crs.DeferredInvalidation):
            crs.defer_invalidation(self.root, cmd, OSError('lock busy'))
        self.assertTrue(crs.poisoned(self.root, cmd))

        # Attempting to publish a passing sourceStable row while marker is pending must not resurrect it.
        resurrected = crs.update_checks(self.root, {
            cmd: {'exit': 0, 'sourceStable': True, 'generation': 'g2', 'files': {}},
            f'{cmd} :: c1': {'exit': 0, 'sourceStable': True, 'files': {'g.js': 'h1'}},
        })
        self.assertFalse(resurrected)
        self.assertFalse(crs.poisoned(self.root, cmd))
        after = crs.load(self.root, include_cases=True)['checks']
        self.assertFalse(after[cmd]['sourceStable'])
        self.assertFalse(after[f'{cmd} :: c1']['sourceStable'])

        # Corrupted marker filename causes poisoned() to fail closed (True).
        mdir = crs.marker_directory(self.root / crs.STORE)
        mdir.mkdir(parents=True, exist_ok=True)
        bad_marker = mdir / 'not-a-valid-marker'
        bad_marker.write_text('x', encoding='utf-8')
        self.assertTrue(crs.poisoned(self.root, 'other cmd'))
        bad_marker.unlink()

        # Legacy inline cases in footprints.json are readable via load_cases when no shard exists.
        legacy_cmd = 'node tools/smoke/legacy.js'
        target = self.root / crs.STORE
        store = crs.load(self.root, include_cases=False)
        store['checks'][f'{legacy_cmd} :: one'] = {'exit': 0, 'files': {'l.js': 'h9'}}
        crs.write(target, store)
        self.assertIn(f'{legacy_cmd} :: one', crs.load_cases(self.root, legacy_cmd))

        # When marker directory cannot be created (blocked by a regular file), process poison activates.
        mdir.rmdir()
        mdir.write_text('blocker', encoding='utf-8')
        with self.assertRaises(crs.InvalidationPersistenceUnavailable):
            crs.defer_invalidation(self.root, 'blocked cmd', OSError('disk full'))
        self.assertTrue(crs.poisoned(self.root, 'blocked cmd'))


if __name__ == '__main__':
    unittest.main()
