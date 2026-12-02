"""Review pack closure, queue stamps, and no self-issued scores."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import uuid

from cell_review import CLAUSES, canonical, sha
from ledger import seed
from review_pack import run
from snapshot import git, snapshot


class ReviewPackTest(unittest.TestCase):
    def test_candidates_and_cursor_are_bound_to_exact_snapshot(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            repo = root/'repo'
            repo.mkdir()
            git(repo,'init','--quiet')
            for path,text in {'primary.js':'const x=1;\n','equivalent.js':'const x=1;\n',
                              'test_runner.py':'# primary.js\n','guide.md':'See primary.js.\n'}.items():
                (repo/path).write_text(text, encoding='utf-8')
            git(repo,'add','.')
            git(repo,'-c','user.name=Fixture','-c','user.email=fixture@example.invalid',
                'commit','--quiet','-m','Review pack fixture')
            commit,tree,entries = snapshot(repo)
            ledger = root/'ledger.json'
            ledger.write_bytes(canonical(seed(commit,tree,entries,{e.path:str(uuid.uuid4()) for e in entries})))
            selected = ['primary.js','equivalent.js']
            first = run(repo,commit,ledger,selected,None,1,root/'first')
            raw = (root/'first'/'observations.jsonl').read_bytes()
            row = json.loads(raw)
            self.assertEqual(first['artifactHashes']['observations.jsonl'],sha(raw))
            self.assertEqual(row['sameObjectPaths'],['equivalent.js'])
            self.assertEqual(row['literalReferenceCandidates']['documentation'],['guide.md'])
            self.assertEqual(row['literalReferenceCandidates']['tests'],['test_runner.py'])
            self.assertEqual(set(row['clauses']),CLAUSES)
            self.assertEqual(set(row['clauses'].values()),{'AWAITING_INDEPENDENT_SCOPE'})
            self.assertEqual(first['healthScoresIssued'],0)
            second = run(repo,commit,ledger,selected,first['nextCursor'],2,root/'second')
            self.assertEqual(second['index'],1)
            self.assertEqual(second['remaining'],0)
            with self.assertRaisesRegex(ValueError,'Stale or invalid'):
                run(repo,commit,ledger,selected[::-1],first['nextCursor'],1,root/'wrong')
            with self.assertRaisesRegex(ValueError,'unknown path'):
                run(repo,commit,ledger,['missing.js'],None,1,root/'missing')


if __name__=='__main__':
    unittest.main()
