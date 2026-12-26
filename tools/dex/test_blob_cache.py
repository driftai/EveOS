"""Verify per-blob OID cache parity, incremental invalidation, and graceful fallback."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import analyzer_evidence as ae
import dex_blob_cache as cache
import freshness


def _git(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    subprocess.run(['git', *args], cwd=repo, env=env, check=True, capture_output=True)


class BlobCacheTests(unittest.TestCase):
    def _make_repo(self, tmp):
        repo = Path(tmp)
        _git(repo, 'init', '-q')
        _git(repo, 'config', 'user.name', 'Fixture')
        _git(repo, 'config', 'user.email', 'fixture@example.invalid')
        shared = '\n'.join(f'value_{i} = compute_step_{i}({i}, "payload")' for i in range(16)) + '\n'
        (repo / 'a.py').write_text('def used_fn():\n    return 1\n\ndef orphan_fn():\n    return 2\n' + shared, encoding='utf-8')
        (repo / 'b.py').write_text('from a import used_fn\nresult = used_fn()\n' + shared, encoding='utf-8')
        (repo / 'shim.py').write_text('from a import used_fn\n__all__ = ["used_fn"]\n', encoding='utf-8')
        (repo / 'bad.py').write_text('def broken(:\n', encoding='utf-8')
        _git(repo, 'add', '.')
        _git(repo, 'commit', '-qm', 'init')
        return repo

    def test_pack_unpack_dup_blob_round_trip(self):
        self.assertEqual(cache.pack_dup_blob([], []), b'')
        self.assertEqual(list(cache.unpack_dup_blob(b'', 12)), [])
        nums = list(range(5, 19))  # 14 lines -> 3 windows of 12
        digests = [bytes([i] * 16) for i in range(3)]
        raw = cache.pack_dup_blob(nums, digests)
        rows = list(cache.unpack_dup_blob(raw, 12))
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0], (0, digests[0], tuple(nums[0:12])))
        self.assertEqual(rows[2], (2, digests[2], tuple(nums[2:14])))

    def test_cold_and_warm_match_and_single_edit_recomputes_only_changed_blob(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._make_repo(tmp)
            snap = ae.Snapshot(repo, 'HEAD')
            paths = sorted(snap.by_path)
            with patch.object(os, 'environ', {**os.environ, 'DEX_NO_BLOB_CACHE': '1'}):
                tok_cold = ae.token_index(snap)
                dup_cold = ae.duplicates(snap)
                sym_cold = ae.python_symbols(snap, tok_cold)
                ref_cold = freshness.lane_aware_references(snap, tok_cold, paths)

            with patch.object(os, 'environ', {**os.environ, 'DEX_NO_BLOB_CACHE': '0'}):
                # Seed cache
                ae.token_index(snap)
                ae.duplicates(snap)
                ae.python_symbols(snap, tok_cold)
                freshness.lane_aware_references(snap, tok_cold, paths)
                self.assertTrue((repo / cache.CACHE_PATH).is_file())

                # Warm read must match cold bit-for-bit without calling extractors
                with patch.object(ae, '_dup_blob', side_effect=AssertionError('should hit dup cache')), \
                     patch.object(ae, '_py_defs', side_effect=AssertionError('should hit pysym cache')), \
                     patch.object(ae, '_blob_tokens', side_effect=AssertionError('should hit tok cache')), \
                     patch.object(freshness, 'reexport_only', side_effect=AssertionError('should hit reexp cache')):
                    tok_warm = ae.token_index(snap)
                    dup_warm = ae.duplicates(snap)
                    sym_warm = ae.python_symbols(snap, tok_warm)
                    ref_warm = freshness.lane_aware_references(snap, tok_warm, paths)
                self.assertEqual(tok_cold, tok_warm)
                self.assertEqual(dup_cold, dup_warm)
                self.assertEqual(sym_cold, sym_warm)
                self.assertEqual(ref_cold, ref_warm)

                # Modify one file: only that blob's extractor should run; unchanged blobs stay cached.
                (repo / 'b.py').write_text('from a import used_fn, orphan_fn\nresult = used_fn() + orphan_fn()\n', encoding='utf-8')
                _git(repo, 'add', 'b.py')
                _git(repo, 'commit', '-qm', 'edit b')
                snap2 = ae.Snapshot(repo, 'HEAD')
                called = []
                orig = ae._py_defs
                def spy(text):
                    called.append(text)
                    return orig(text)
                with patch.object(ae, '_py_defs', side_effect=spy):
                    tok2 = ae.token_index(snap2)
                    sym2 = ae.python_symbols(snap2, tok2)
                    dup2 = ae.duplicates(snap2)
                self.assertEqual(len(called), 1)
                self.assertEqual(sym2['a.py']['unreferenced'], [])
                self.assertEqual(dup2, {})

    def test_synthetic_snapshot_without_repo_or_oids_falls_back_cleanly(self):
        from types import SimpleNamespace
        snap = SimpleNamespace(text={'a.py': 'def lonely():\n    return 1\n'}, by_path={'a.py': None},
                               classes={'a.py': (None, 'source-candidate')})
        tok = ae.token_index(snap)
        self.assertIn('lonely', tok)
        self.assertEqual(ae.python_symbols(snap, tok)['a.py']['unreferenced'], ['lonely'])
        self.assertEqual(ae.duplicates(snap), {})


if __name__ == '__main__':
    unittest.main()
