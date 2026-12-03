"""Executable fixture contract; no real repository mutation."""
import contextlib
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import uuid

from dex import inventory
from registry import query


class GenesisContract(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base/'repo'
        self.root.mkdir()
        self.hooks=self.base/'empty-hooks'; self.hooks.mkdir()
        self.git('init','-q','--template=')
        self.git('config','user.name','DEX fixture')
        self.git('config','user.email','fixture@example.invalid')
        for name, content in {
            'tools/demo/a.js': b'export const a = 1;\n',
            'tools/demo/b.js': b'export const a = 1;\n',
            'tools/demo/tests/a.test.js': b'// test\n',
            'docs/README.md': b'# Docs\n',
            'package.json': b'{}\n',
            'vendor/lib.js': b'// external\n',
            'assets/data.bin': b'\0\xff',
            'space name.py': b'print(1)\n',
            'large.js': b'x'*(1024*1024+1),
            'ignored.txt': b'not ignored until configured\n',
        }.items(): self.write(name,content)
        self.git('add','.')
        self.git('commit','-qm','fixture')
        self.write('untracked.py',b'not part of snapshot')

    def git(self,*args):
        env={k:v for k,v in os.environ.items() if not k.upper().startswith('GIT_')}
        env.update(GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL=os.devnull)
        return subprocess.check_output(['git','-C',str(self.root),'-c','core.hooksPath='+str(self.hooks),'-c','commit.gpgsign=false','-c','core.autocrlf=false',*args],env=env)

    def write(self,name,content):
        p=self.root/name; p.parent.mkdir(parents=True,exist_ok=True); p.write_bytes(content)

    def scan(self, name='result'):
        with contextlib.redirect_stdout(io.StringIO()):
            return inventory(self.root,'HEAD',self.base/name)

    def test_complete_snapshot(self):
        r=self.scan(); self.assertEqual(r['inventoryCount'],10); self.assertTrue(r['inventoryComplete'])
        self.assertEqual(r['commit'],self.git('rev-parse','HEAD').decode().strip())
        self.assertEqual(r['qualification'],'NOT_QUALIFIED'); self.assertIsNone(r['healthScore'])

    def test_classification_and_query(self):
        self.scan(); db=self.base/'result/registry.sqlite3'
        self.assertEqual(query(db,'space name',10)[0]['category'],'source-candidate')
        self.assertEqual(query(db,'vendor',10)[0]['category'],'excluded-scope')
        self.assertEqual(query(db,'a.test.js',10)[0]['category'],'test-candidate')
        self.assertEqual(query(db,'large.js',10)[0]['placement'],'external-proposal')
        self.assertEqual(query(db,'%',10),[])
        self.assertEqual(query(db,'untracked',10),[])

    def test_duplicate_blobs_not_duplicate_ids(self):
        r=self.scan(); self.assertEqual(len(r['exactSourceBlobDuplicateCandidates']),1)
        self.assertEqual(r['exactSourceBlobDuplicateCandidates'][0]['members'],2)
        rows=query(self.base/'result/registry.sqlite3','tools/demo',10)
        self.assertEqual(len({x['id'] for x in rows}),len(rows))

    def test_reproducible_proposals_and_dirty_isolation(self):
        self.scan(); self.write('tools/demo/a.js',b'changed worktree\n'); self.scan('again')
        self.assertEqual(query(self.base/'result/registry.sqlite3','',100),query(self.base/'again/registry.sqlite3','',100))

    def test_inline_observed_and_duplicate_rejected(self):
        uid=str(uuid.uuid4()); marker=f'// @dex-id: {uid}\n'.encode()
        self.write('tools/demo/a.js',marker); self.git('add','tools/demo/a.js'); self.git('commit','-qm','one marker')
        self.scan(); row=query(self.base/'result/registry.sqlite3',uid,10)[0]
        self.assertEqual(row['identity_state'],'observed-unqualified')
        self.write('tools/demo/b.js',marker); self.git('add','tools/demo/b.js'); self.git('commit','-qm','duplicate marker')
        with self.assertRaisesRegex(ValueError,'Duplicate identity'): self.scan('duplicate')
        self.assertFalse((self.base/'duplicate').exists())

    def test_bad_marker_rejected(self):
        self.write('tools/demo/a.js',b'// @dex-id: garbage\n')
        self.git('add','tools/demo/a.js'); self.git('commit','-qm','bad marker')
        with self.assertRaisesRegex(ValueError,'Malformed identity'): self.scan()

    def test_no_overwrite(self):
        self.scan()
        before=(self.base/'result/summary.json').read_bytes()
        with self.assertRaises(FileExistsError): self.scan()
        self.assertEqual(before,(self.base/'result/summary.json').read_bytes())

    def test_gitlinks_and_symlinks(self):
        commit=self.git('rev-parse','HEAD').decode().strip()
        self.git('update-index','--add','--cacheinfo',f'160000,{commit},submodule')
        self.write('outside-target',b'outside/path')
        oid=self.git('hash-object','-w','outside-target').decode().strip()
        self.git('update-index','--add','--cacheinfo',f'120000,{oid},link')
        self.git('commit','-qm','gitlink and symlink')
        r=self.scan(); self.assertEqual(r['inventoryCount'],12)
        self.assertEqual(r['categories']['gitlink'],1); self.assertEqual(r['categories']['symlink'],1)

    def test_documentation_destination_scope_is_exact_and_skips_examples(self):
        from documentation_observations import observations
        from snapshot import snapshot
        self.write('docs/check.md', b'''[positive](../tools/demo/a.js)
[broken](missing.md)
~~~
[ignored](example.md)
~~~
    [indented](sample.md)
<!-- [comment](example.md) -->
[anchor](missing.md#heading)
''')
        self.git('add','docs/check.md')
        self.git('commit','-qm','Documentation destination controls')
        _,_,entries = snapshot(self.root)
        self.write('docs/missing.md',b'Untracked file must not satisfy the Git destination\n')
        per_document,counts = observations(self.root,entries)
        self.assertEqual((counts['eligibleLinks'],counts['passedLinks'],counts['failedLinks']),(2,1,1))
        links = per_document['docs/check.md']['links']
        self.assertEqual([(row['line'],row['destination'],row['result']) for row in links],
                         [(1,'tools/demo/a.js','PASS'),(2,'docs/missing.md','FAIL')])

    def test_scorecard_counts_exact_policy_evidence_but_leaves_admission_held(self):
        import json
        from cell_review import canonical
        from ledger import seed, transition
        from scorecard import SIZE_POLICY, run
        from snapshot import snapshot

        policy = Path(__file__).resolve().parents[2]/SIZE_POLICY
        self.write(SIZE_POLICY,policy.read_bytes())
        self.write('package.json',b'{"scripts":{"run-demo":"node tools/demo/a.js"}}\n')
        self.git('add',SIZE_POLICY,'package.json')
        self.git('commit','-qm','Fixture size policy and command role')
        commit,tree,entries = snapshot(self.root)
        prior = seed(commit,tree,entries,{entry.path:str(uuid.uuid4()) for entry in entries})
        prior_path = self.base/'prior.json'
        prior_path.write_bytes(canonical(prior))
        self.write('tools/demo/a.js',b'// line\r\n'*451)
        self.git('add','tools/demo/a.js')
        self.git('commit','-qm','Fixture line-limit finding')
        commit,tree,entries = snapshot(self.root)
        ledger,_ = transition(prior,commit,tree,entries)
        ledger_path, result = self.base/'ledger.json', self.base/'card'
        ledger_path.write_bytes(canonical(ledger))
        self.write('tools/demo/a.js',b'// dirty file must not influence the scorecard\n')
        report = run(self.root,'HEAD',ledger_path,result,prior_path=prior_path)
        self.assertEqual(report['clauses']['structural-hygiene']['policyFail'],1)
        self.assertEqual(report['registeredTargetCells'],1)
        self.assertEqual(report['clauses']['structural-hygiene']['independentlyReviewedScopes'],0)
        self.assertEqual((report['completeWholeClauses'],report['completeCells']),(0,0))
        rows = [json.loads(line) for line in (result/'cell-scorecard.jsonl').read_bytes().splitlines()]
        row = next(record for record in rows if record['path']=='tools/demo/a.js')
        self.assertEqual(row['historicalEvidence'],'STALE_SNAPSHOT_BOUND')
        self.assertTrue(row['revisionChanged'])
        self.assertEqual(row['clauses']['structural-hygiene']['reproducibleObservation']['lines'],451)
        self.assertEqual(row['clauses']['structural-hygiene']['wholeClause'],'UNKNOWN')
        roles = json.loads((result/'registered-roles.json').read_bytes())
        self.assertEqual(roles[0]['targetRevision'],row['revision'])
        self.assertEqual(row['clauses']['dead-file']['registeredCommandRoles'],[roles[0]['fingerprint']])
        self.assertEqual(row['clauses']['dead-file']['wholeClause'],'UNKNOWN')


if __name__=='__main__': unittest.main(verbosity=2)
