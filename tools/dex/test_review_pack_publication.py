"""Review cursor publication must be atomic, repeatable and conflict-preserving."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import uuid

from cell_review import canonical, sha
from ledger import seed
from review_pack import run
from snapshot import git, snapshot


class ReviewBatchPublicationTests(unittest.TestCase):
    def test_interruption_can_retry_the_same_pinned_review_cursor(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            repo = root/'repo'
            repo.mkdir()
            git(repo, 'init', '--quiet')
            paths = ['guide.md', 'owner.js']
            (repo/paths[0]).write_text('See owner.js.\n', encoding='utf-8')
            (repo/paths[1]).write_text('const value = 1;\n', encoding='utf-8')
            git(repo, 'add', '.')
            git(repo, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                'commit', '--quiet', '-m', 'Pinned review cursor fixture')
            commit, tree, entries = snapshot(repo)
            ledger = root/'ledger.json'
            ledger.write_bytes(canonical(seed(commit, tree, entries, {e.path:str(uuid.uuid4()) for e in entries})))
            initial = run(repo, commit, ledger, paths, None, 1, root/'first')
            self.assertEqual(initial['remaining'], 1)
            cursor = initial['nextCursor']
            self.assertTrue(cursor)
            destination = root/'next-batch'
            write = Path.write_bytes
            def fail_final_write(path, data):
                if path.name == 'summary.json':
                    self.assertTrue((path.parent/'observations.jsonl').is_file())
                    raise OSError('controlled review pack interruption')
                return write(path, data)
            def resumed():
                return run(repo, commit, ledger, paths, cursor, 1, destination)
            with patch.object(Path, 'write_bytes', fail_final_write):
                with self.assertRaisesRegex(OSError, 'controlled review pack interruption'):
                    resumed()
            self.assertFalse(destination.exists(), 'Incomplete batch must not occupy its destination')
            self.assertFalse(list(root.glob('.dex-cohort-packet-*')), 'Interrupted staging must be cleaned')
            result = resumed()
            payload = (destination/'observations.jsonl').read_bytes()
            summary = (destination/'summary.json').read_bytes()
            self.assertEqual(result['artifactHashes'], {'observations.jsonl':sha(payload)})
            self.assertEqual(json.loads(payload)['path'], paths[1])
            self.assertEqual((result['index'], result['remaining'], result['nextCursor']), (1, 0, None))
            self.assertEqual(result['queueSha256'], initial['queueSha256'])
            self.assertEqual(result['healthScoresIssued'], 0)
            self.assertEqual(resumed(), result)
            self.assertEqual((destination/'observations.jsonl').read_bytes(), payload)
            self.assertEqual((destination/'summary.json').read_bytes(), summary)
            with self.assertRaisesRegex(ValueError, 'Stale or invalid'):
                run(repo, commit, ledger, paths[::-1], cursor, 1, root/'stale')
            self.assertFalse((root/'stale').exists())
            (destination/'summary.json').write_bytes(b'unrelated packet')
            with self.assertRaisesRegex(ValueError, 'differs or is incomplete'):
                resumed()
            self.assertEqual((destination/'summary.json').read_bytes(), b'unrelated packet')
            self.assertEqual((destination/'observations.jsonl').read_bytes(), payload)


if __name__ == '__main__':
    unittest.main()
