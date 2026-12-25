"""Cross-process cache publication, run-generation and lock failure controls."""
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

import check_reuse
import check_reuse_store as store
import test_check_reuse as fixture


def wait_for(path):
    deadline = time.monotonic() + 10
    while not path.exists():
        if time.monotonic() >= deadline:
            raise TimeoutError('worker barrier timed out')
        time.sleep(.02)


def worker(root, role):
    root = Path(root)
    argv = ['node', 'old.js']
    if role == 'hold':
        with store.shared_root_lock()(root / store.STORE):
            (root / 'held').touch()
            time.sleep(30)
        return
    if role in ('crash-before', 'crash-after'):
        original_write = store.write
        def interrupted(target, data):
            if role == 'crash-after':
                original_write(target, data)
            os._exit(18 if role == 'crash-after' else 17)
        store.write = interrupted
        check_reuse.update_checks(root, {'unrelated': dict(exit=0)})
        return
    original = store.load
    if role == 'b':
        wait_for(root / 'a-ready')
        (root / 'b-attempt').touch()

    def delayed(path, **kwargs):
        data = original(path, **kwargs)
        if role == 'a':
            (root / 'a-ready').touch()
            wait_for(root / 'b-attempt')
            time.sleep(.7)
        else:
            wait_for(root / 'a-done')
        return data

    store.load = delayed
    if role == 'a':
        check_reuse.mark_unstable(root, argv, 1)
        (root / 'a-done').touch()
    else:
        check_reuse.update_checks(root, {'unrelated': dict(exit=0, sourceStable=True)})


class FootprintTransactions(unittest.TestCase):
    repo = fixture.CheckReuse.repo

    def setUp(self):
        fixture.CheckReuse.setUp(self)
        for name in list(os.environ):
            if name.startswith(('PW_', 'PLAYWRIGHT_')):
                os.environ.pop(name)

    def launch(self, root, role):
        child = subprocess.Popen([sys.executable, '-B', __file__, str(root), role],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        def clean():
            if child.poll() is None:
                child.terminate()
            child.communicate(timeout=10)
        self.addCleanup(clean)
        return child

    def complete(self, child):
        out, err = child.communicate(timeout=15)
        self.assertEqual(child.returncode, 0, out + err)

    def test_cross_process_invalidation_survives_unrelated_writer(self):
        root = self.repo()
        argv = ['node', 'old.js']
        check_reuse.record(root, argv, 0, {'fixture.txt': 1}, source_stable=True)
        original = check_reuse.entry(root, argv)['generation']
        b = self.launch(root, 'b')
        a = self.launch(root, 'a')
        self.complete(a)
        self.complete(b)
        row = check_reuse.entry(root, argv)
        self.assertFalse(row['sourceStable'])
        self.assertEqual(row['lastUnstableExit'], 1)
        self.assertNotEqual(row['generation'], original)
        self.assertIn('unrelated', check_reuse.load(root)['checks'])
        self.assertFalse(check_reuse.decide(root, argv)[0])

    def test_lock_import_timeout_and_process_termination(self):
        root = self.repo()
        before = dict(os.environ)
        store.shared_root_lock.cache_clear()
        store.shared_root_lock()
        self.assertEqual(dict(os.environ), before)
        check_reuse.update_checks(root, {'old': dict(exit=0)})
        child = self.launch(root, 'hold')
        wait_for(root / 'held')
        with patch.object(store, 'LOCK_TIMEOUT', .1):
            with self.assertRaises(TimeoutError):
                check_reuse.update_checks(root, {'uncommitted': dict(exit=1)})
        self.assertNotIn('uncommitted', check_reuse.load(root)['checks'])
        child.terminate()
        child.communicate(timeout=10)
        check_reuse.update_checks(root, {'new': dict(exit=0)})
        self.assertEqual(set(check_reuse.load(root)['checks']), {'old', 'new'})

    def poison(self, root, argv):
        target = root / store.STORE
        original = Path.read_text
        def unavailable(path, *args, **kwargs):
            if path == target:
                raise PermissionError('injected read failure')
            return original(path, *args, **kwargs)
        with patch.object(Path, 'read_text', unavailable):
            with self.assertRaises(store.DeferredInvalidation):
                check_reuse.mark_unstable(root, argv, 1)
        return target

    def test_deferred_marker_suppresses_suite_cases_and_stale_publication(self):
        root = self.repo()
        argv, unrelated = ['node', 'old.js'], ['node', 'other.js']
        weights = {'fixture.txt': 1}
        a = check_reuse.ignored_witness(root, argv)
        self.assertTrue(check_reuse.record_observed(root, argv, 0, weights, a))
        self.assertEqual(check_reuse.record_cases(root, argv,
            {'case': dict(files=['fixture.txt'], reads=[], outcome='pass')}, source_stable=True, witness=a), 1)
        check_reuse.record(root, unrelated, 0, weights, source_stable=True)
        late = check_reuse.ignored_witness(root, argv)
        self.assertEqual(check_reuse.case_carry(root, argv, witness=late), ['case'])
        target = self.poison(root, argv)
        digest, path = store.pending_markers(target)[0]
        self.assertEqual(digest, store.command_digest(' '.join(argv)))
        self.assertEqual(path.read_bytes(), b'')
        self.assertFalse(check_reuse.decide(root, argv)[0])
        self.assertEqual(check_reuse.case_carry(root, argv, witness=late), [])
        self.assertTrue(check_reuse.decide(root, unrelated)[0])
        self.assertFalse(check_reuse.record_observed(root, argv, 0, weights, late))
        self.assertEqual(store.pending_markers(target), [])
        self.assertFalse(check_reuse.entry(root, argv)['sourceStable'])
        self.assertEqual(check_reuse.case_carry(root, argv), [])
        self.assertTrue(check_reuse.record_observed(root, argv, 0, weights, check_reuse.ignored_witness(root, argv)))
        self.assertTrue(check_reuse.decide(root, argv)[0])

    def test_marker_survives_writer_process_crash_before_and_after_write(self):
        root = self.repo()
        argv = ['node', 'old.js']
        check_reuse.record(root, argv, 0, {'fixture.txt': 1}, source_stable=True)
        target = self.poison(root, argv)
        marker = store.pending_markers(target)[0][1]
        for role, exit_code in [('crash-before',17), ('crash-after',18)]:
            child = self.launch(root, role)
            child.communicate(timeout=10)
            self.assertEqual(child.returncode, exit_code)
            self.assertTrue(marker.exists())
            self.assertFalse(check_reuse.decide(root, argv)[0])
        check_reuse.update_checks(root, {'unrelated': dict(exit=0)})
        self.assertFalse(marker.exists())
        self.assertFalse(check_reuse.entry(root, argv)['sourceStable'])

    def test_concurrent_marker_survives_cleanup_and_unreadable_directory_fails_closed(self):
        root = self.repo()
        argv, unrelated = ['node', 'old.js'], ['node', 'unrelated.js']
        for cmd in (argv, unrelated):
            check_reuse.record(root, cmd, 0, {'fixture.txt': 1}, source_stable=True)
        target = self.poison(root, argv)
        first = store.pending_markers(target)[0][1]
        original = store.write
        def concurrent_marker(target, data):
            with self.assertRaises(store.DeferredInvalidation):
                store.defer_invalidation(root, ' '.join(argv), PermissionError('injected'))
            original(target, data)
        with patch.object(store, 'write', concurrent_marker):
            check_reuse.update_checks(root, {'unrelated': dict(exit=0)})
        self.assertFalse(first.exists())
        markers = store.pending_markers(target)
        self.assertEqual(len(markers), 1)
        self.assertFalse(check_reuse.decide(root, argv)[0])
        self.assertTrue(check_reuse.decide(root, unrelated)[0])
        with patch.object(store, 'pending_markers', side_effect=PermissionError('unavailable')):
            self.assertFalse(check_reuse.decide(root, unrelated)[0])
            self.assertEqual(check_reuse.case_carry(root, unrelated), [])
        original_unlink = Path.unlink
        def denied_cleanup(path, *args, **kwargs):
            if path == markers[0][1]:
                raise PermissionError('cleanup delayed')
            return original_unlink(path, *args, **kwargs)
        with patch.object(Path, 'unlink', denied_cleanup):
            check_reuse.update_checks(root, {'unrelated': dict(exit=0)})
        self.assertFalse(check_reuse.decide(root, argv)[0])
        self.assertTrue(markers[0][1].exists())
        check_reuse.update_checks(root, {'unrelated': dict(exit=0)})
        self.assertEqual(store.pending_markers(target), [])

    def test_missing_suite_marker_is_not_consumed_by_unrelated_writer(self):
        root = self.repo()
        argv = ['node', 'absent.js']
        other = ['node', 'other.js']
        weights = {'fixture.txt': 1}
        check_reuse.record(root, other, 0, weights, source_stable=True)
        target = self.poison(root, argv)
        check_reuse.update_checks(root, {'unrelated': dict(exit=0)})
        self.assertEqual(len(store.pending_markers(target)), 1)
        self.assertFalse(check_reuse.record_observed(root, argv, 0, weights, check_reuse.ignored_witness(root, argv)))
        self.assertEqual(store.pending_markers(target), [])
        self.assertFalse(check_reuse.entry(root, argv)['sourceStable'])
        self.assertTrue(check_reuse.record_observed(root, argv, 0, weights, check_reuse.ignored_witness(root, argv)))

    def test_complete_persistence_failure_blocks_current_process_explicitly(self):
        root = self.repo()
        argv, unrelated = ['node', 'old.js'], ['node', 'other.js']
        for cmd in (argv, unrelated):
            check_reuse.record(root, cmd, 0, {'fixture.txt': 1}, source_stable=True)
        target = root / store.STORE
        original_open = os.open
        def deny_marker(path, *args, **kwargs):
            if Path(path).parent == store.marker_directory(target):
                raise PermissionError('marker write unavailable')
            return original_open(path, *args, **kwargs)
        with patch.object(store, 'write', side_effect=PermissionError('cache write unavailable')), patch.object(os, 'open', deny_marker):
            with self.assertRaisesRegex(store.InvalidationPersistenceUnavailable, 'fresh qualification required'):
                check_reuse.mark_unstable(root, argv, 1)
        self.assertFalse(check_reuse.decide(root, argv)[0])
        self.assertTrue(check_reuse.decide(root, unrelated)[0])
        self.assertEqual(store.pending_markers(target), [])
        check_reuse.update_checks(root, {'unrelated': dict(exit=0)})
        self.assertFalse(check_reuse.entry(root, argv)['sourceStable'])

    def test_unavailable_authoritative_cache_cannot_be_clobbered(self):
        root = self.repo()
        argv = ['node', 'old']
        check_reuse.mark_unstable(root, argv, 1)
        target = root / store.STORE
        before = target.read_bytes()
        original = Path.read_text
        for error in (PermissionError('unavailable'), FileNotFoundError('unavailable existing file')):
            def unavailable(path, *args, **kwargs):
                if path == target:
                    raise error
                return original(path, *args, **kwargs)
            with patch.object(Path, 'read_text', unavailable):
                self.assertEqual(check_reuse.load(root)['checks'], {})
                with self.assertRaises(type(error)):
                    check_reuse.update_checks(root, {'unrelated': dict(exit=0)})
            self.assertEqual(target.read_bytes(), before)
        for contents in ('not json', '[]', '{"schema":"wrong","checks":{}}',
                         '{"schema":"eveos.dex.check-footprints.v1","checks":[]}'):
            target.write_text(contents, encoding='utf-8')
            self.assertEqual(check_reuse.load(root)['checks'], {})
            with self.assertRaises(ValueError):
                check_reuse.update_checks(root, {'unrelated': dict(exit=0)})
            self.assertEqual(target.read_text(encoding='utf-8'), contents)

    def test_generation_guards_passes_cases_and_invalidations(self):
        root = self.repo()
        argv = ['node', 'check.js']
        weights = {'fixture.txt': 1}
        witness = check_reuse.ignored_witness(root, argv)
        self.assertTrue(check_reuse.record_observed(root, argv, 0, weights, witness))
        cases = lambda: {'case': dict(files=['fixture.txt'], reads=[], outcome='pass')}
        self.assertEqual(check_reuse.record_cases(root, argv, cases(), source_stable=True, witness=witness), 1)
        self.assertEqual(check_reuse.case_carry(root, argv), ['case'])

        late = check_reuse.ignored_witness(root, argv)
        check_reuse.mark_unstable(root, argv, 1)
        invalid = check_reuse.entry(root, argv)['generation']
        self.assertFalse(check_reuse.record_observed(root, argv, 0, weights, late))
        self.assertEqual(check_reuse.entry(root, argv)['generation'], invalid)
        self.assertFalse(check_reuse.decide(root, argv)[0])
        self.assertEqual(check_reuse.record_cases(root, argv, cases(), source_stable=True, witness=witness), 0)
        self.assertEqual(check_reuse.case_carry(root, argv), [])

        # An invalidation with no prior reusable row is still a distinct generation.
        absent = ['node', 'absent.js']
        late = check_reuse.ignored_witness(root, absent)
        check_reuse.mark_unstable(root, absent, 1)
        tombstone = check_reuse.entry(root, absent)['generation']
        self.assertFalse(check_reuse.record_observed(root, absent, 0, weights, late))
        self.assertEqual(check_reuse.entry(root, absent)['generation'], tombstone)

        # Competing successful executions cannot replace newer evidence; a late failure invalidates.
        old = check_reuse.ignored_witness(root, argv)
        new = check_reuse.ignored_witness(root, argv)
        self.assertTrue(check_reuse.record_observed(root, argv, 0, weights, new))
        self.assertFalse(check_reuse.record_observed(root, argv, 0, weights, old))
        self.assertEqual(check_reuse.entry(root, argv)['generation'], new.execution)
        self.assertFalse(check_reuse.record_observed(root, argv, 1, weights, old))
        row = check_reuse.entry(root, argv)
        self.assertNotEqual(row['generation'], new.execution)
        self.assertEqual(row['lastUnstableExit'], 1)
        self.assertFalse(row['sourceStable'])

    def test_carried_cases_retain_the_starting_receipt_paths(self):
        root = self.repo()
        argv = ['node', 'check.js']
        weights = {'fixture.txt': 1}
        a = check_reuse.ignored_witness(root, argv)
        self.assertTrue(check_reuse.record_observed(root, argv, 0, weights, a))
        self.assertEqual(check_reuse.record_cases(root, argv,
            {'case': dict(files=['fixture.txt'], reads=[], outcome='pass')}, source_stable=True, witness=a), 1)
        b = check_reuse.ignored_witness(root, argv)
        self.assertTrue(check_reuse.record_observed(root, argv, 0, weights, b))
        check_reuse.update_checks(root, {'unrelated :: case': dict(exit=1)})
        start = check_reuse.ignored_witness(root, argv)
        self.assertEqual(set(start.cases), {'node check.js :: case'})
        self.assertFalse(hasattr(start, 'checks'))
        with patch.object(check_reuse, 'load', side_effect=AssertionError('reloaded case snapshot')):
            carried = check_reuse.case_carry(root, argv, witness=start)
        self.assertEqual(carried, ['case'])

        # Late publication from B changes current case dependencies but not B's suite generation.
        self.assertEqual(check_reuse.record_cases(root, argv,
            {'case': dict(files=['other.py'], reads=[], outcome='pass')}, source_stable=True, witness=b), 1)
        self.assertEqual(check_reuse.entry(root, argv)['generation'], b.execution)
        self.assertEqual(check_reuse.case_paths(root, argv, carried), ['other.py'])
        with patch.object(check_reuse, 'load', side_effect=AssertionError('reloaded carried dependencies')):
            self.assertEqual(check_reuse.case_paths(root, argv, carried, witness=start), ['fixture.txt'])
        self.assertEqual(check_reuse.case_carry(root, ['node', 'other.js'], witness=start), [])
        with self.assertRaises(ValueError):
            check_reuse.case_paths(root, ['node', 'other.js'], carried, witness=start)
        # The display/cache key can collide for argv containing spaces.
        collision = ['node check.js']
        self.assertEqual(' '.join(collision), ' '.join(argv))
        self.assertEqual(check_reuse.case_carry(root, collision, witness=start), [])
        with self.assertRaises(ValueError):
            check_reuse.case_paths(root, collision, carried, witness=start)
        fresh = check_reuse.ignored_witness(root, argv)
        self.assertEqual(check_reuse.case_paths(root, argv, check_reuse.case_carry(root, argv, witness=fresh),
                                              witness=fresh), ['other.py'])
        check_reuse.mark_unstable(root, argv, 1)
        self.assertFalse(check_reuse.record_observed(root, argv, 0, weights, start))

    def test_reuse_decision_and_reporting_can_share_single_prior(self):
        root = self.repo()
        argv = ['node', 'check.js']
        check_reuse.record(root, argv, 0, {'fixture.txt': 1}, source_stable=True, seconds=3)
        prior = check_reuse.entry(root, argv)
        with patch.object(check_reuse, 'load', side_effect=AssertionError('decision reread cache')):
            self.assertTrue(check_reuse.decide(root, argv, prior=prior)[0])
            self.assertFalse(check_reuse.decide(root, argv, prior=None)[0])
        self.assertEqual(prior['seconds'], 3)

    def test_legacy_generation_refresh_and_empty_case_paths(self):
        root = self.repo()
        argv = ['node', 'check.js']
        weights = {'fixture.txt': 1}
        check_reuse.record(root, argv, 0, weights, source_stable=True)
        row = check_reuse.entry(root, argv)
        del row['generation']
        check_reuse.update_checks(root, {' '.join(argv): row})
        self.assertFalse(check_reuse.decide(root, argv)[0])
        before = check_reuse.ignored_witness(root, argv)
        self.assertTrue(check_reuse.record_observed(root, argv, 0, weights, before))
        self.assertEqual(check_reuse.entry(root, argv)['generation'], before.execution)
        self.assertTrue(check_reuse.decide(root, argv)[0])
        with patch.object(check_reuse, 'load', side_effect=AssertionError('empty cases loaded cache')):
            self.assertEqual(check_reuse.case_paths(root, argv, []), [])
        with (patch.object(check_reuse, 'entry', side_effect=AssertionError('empty cases read cache')),
              patch.object(check_reuse, 'update_checks', side_effect=AssertionError('empty cases wrote cache'))):
            self.assertEqual(check_reuse.record_cases(root, argv, {'': dict(files=[], reads=[])},
                                                      source_stable=True), 0)

    def test_case_shards_deduplicate_shared_files_migrate_inline_and_invalidate(self):
        import json
        root = self.repo()
        argv = ['node', 'suite.js']
        cmd = ' '.join(argv)
        check_reuse.record(root, argv, 0, {'fixture.txt': 1}, source_stable=True)
        rows = {'': dict(files=['fixture.txt'], reads=[]),
                'node:a.js': dict(files=['other.py'], reads=[], outcome='pass'),
                'node:b.js': dict(files=['lib.py'], reads=[], outcome='pass')}
        self.assertEqual(check_reuse.record_cases(root, argv, rows, source_stable=True), 2)
        raw_main = json.loads((root / store.STORE).read_text(encoding='utf-8'))
        self.assertFalse(any(' :: ' in k for k in raw_main['checks']), 'cases must stay out of footprints.json')
        shard = store.shard_path(root / store.STORE, cmd)
        raw_shard = json.loads(shard.read_text(encoding='utf-8'))
        self.assertIn('fixture.txt', raw_shard['shared'])
        self.assertTrue(all('fixture.txt' not in c['files'] for c in raw_shard['cases'].values()))
        self.assertEqual(sorted(check_reuse.case_carry(root, argv)), ['node:a.js', 'node:b.js'])
        # Legacy inline case rows in footprints.json must auto-migrate into shards.
        raw_main['checks']['legacy cmd :: c1'] = dict(exit=0, sourceStable=True, files={'fixture.txt': {'blob': 'x', 'weight': 1}})
        (root / store.STORE).write_text(json.dumps(raw_main), encoding='utf-8')
        check_reuse.update_checks(root, {})
        self.assertNotIn('legacy cmd :: c1', json.loads((root / store.STORE).read_text(encoding='utf-8'))['checks'])
        self.assertIn('legacy cmd :: c1', store.load_cases(root, 'legacy cmd'))
        # Invalidating a suite must also invalidate its sharded cases.
        check_reuse.mark_unstable(root, argv, 1)
        self.assertEqual(check_reuse.case_carry(root, argv), [])
        self.assertTrue(all(not r['sourceStable'] for r in store.load_cases(root, cmd).values()))


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[2] in ('a', 'b', 'hold', 'crash-before', 'crash-after'):
        worker(sys.argv[1], sys.argv[2])
    else:
        unittest.main()
