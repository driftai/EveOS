"""Tests for draft continuity and taxonomy; no real repository writes."""
import unittest
import uuid
from snapshot import Entry
from ledger import reconcile,seed,transition,validate
from taxonomy import refine
def entry(path,oid='a'*40,mode='100644'):
    return Entry(path,mode,'blob',oid,1)

class LedgerContract(unittest.TestCase):
    def setUp(self):
        self.a,self.b=entry('a.js'),entry('b.js','b'*40)
        self.ids={e.path:str(uuid.uuid4()) for e in (self.a,self.b)}
        self.seed=seed('1'*40,'2'*40,[self.a,self.b],self.ids)
    def step(self,entries,**kw): return transition(self.seed,'3'*40,'4'*40,entries,**kw)
    def active(self,ledger): return {r['path']:r['id'] for r in ledger['records'] if r['state']=='active'}
    def test_edit_preserves_identity(self):
        n,events=self.step([entry('a.js','c'*40),self.b]);self.assertEqual(self.active(n),self.ids)
        self.assertEqual(events[0]['kind'],'revise')
    def test_explicit_move(self):
        from cell_review_policy import verified_presence_events
        moved,leave=self.step([entry('new.js'),self.b],moves={'a.js':'new.js'});uid=self.ids['a.js'];self.assertEqual(self.active(moved)['new.js'],uid)
        retired,away=transition(moved,'5'*40,'6'*40,[self.b]);_,back=transition(retired,'7'*40,'8'*40,[self.a,self.b],restores={uid:'a.js'})
        self.assertEqual(verified_presence_events(self.ids,dict(bindings=self.ids,events={uid:leave+away+back})),[dict(event,dependency='a.js') for event in leave+back])
    def test_copy_birth(self):
        n,_=self.step([self.a,self.b,entry('copy.js')]);self.assertNotIn(self.active(n)['copy.js'],self.ids.values())
    def test_no_implicit_rename(self):
        n,events=self.step([entry('new.js'),self.b]);self.assertNotEqual(self.active(n)['new.js'],self.ids['a.js']);self.assertEqual({e['kind'] for e in events},{'retire','birth'})
    def test_modified_move_refused(self):
        with self.assertRaises(ValueError):self.step([entry('new.js','c'*40),self.b],moves={'a.js':'new.js'})
    def test_retire_restore(self):
        n,_=self.step([self.b]);uid=self.ids['a.js'];self.assertEqual(next(r for r in n['records'] if r['id']==uid)['state'],'retired')
        m,_=transition(n,'5'*40,'6'*40,[self.a,self.b],restores={uid:'a.js'});self.assertEqual(self.active(m),self.ids)
        m,_=transition(n,'5'*40,'6'*40,[self.a,self.b]);self.assertNotEqual(self.active(m)['a.js'],uid)
    def test_duplicate_refused(self):
        broken=dict(self.seed,records=self.seed['records']+[self.seed['records'][0]])
        with self.assertRaisesRegex(ValueError,'Duplicate identity'):validate(broken)
    def test_duplicate_destination(self):
        with self.assertRaises(ValueError):self.step([entry('new.js')],moves={'a.js':'new.js','b.js':'new.js'})
    def test_taxonomy(self):
        for path,category in [('LICENSE','legal-document'),('tools/hooks/pre-commit','git-hook'),('x.js.part','source-fragment'),('x.cmd','script-candidate'),('x.vbs','script-candidate'),('x.key','security-material-review'),('x.png','asset-candidate'),('x/.gitkeep','directory-marker'),('x.unknown','unclassified')]:
            self.assertEqual(refine(path,'unclassified','external-proposal','initial')[0],category)
        self.assertEqual(refine('x.py','source-candidate','inline-candidate','existing'),('source-candidate','inline-candidate','existing'))
    def test_mode_change_refused(self):
        with self.assertRaises(ValueError):self.step([entry('a.js',mode='100755'),self.b])
    def test_seed_coverage(self):
        with self.assertRaises(ValueError):seed('1','2',[self.a,self.b],{'a.js':self.ids['a.js']})
    def test_birth_retains_explicit_split_and_merge_ancestry(self):
        child = entry('child.js', 'c'*40)
        parents = [self.ids['b.js'], self.ids['a.js']]
        n, events = self.step([self.a, child], derived_from={child.path: parents})
        child_record = next(r for r in n['records'] if r['path'] == child.path)
        self.assertEqual(child_record['parents'], sorted(parents))
        self.assertEqual(next(e for e in events if e['kind']=='birth')['parents'], sorted(parents))
        self.assertEqual(self.active(n)['a.js'], self.ids['a.js'])
        revised, _ = transition(n,'5'*40,'6'*40,[self.a,entry(child.path, 'd'*40)])
        self.assertEqual(next(r for r in revised['records'] if r['path']==child.path)['parents'], sorted(parents))
    def test_lineage_must_be_explicit_and_acyclic(self):
        for path, parents in [('a.js', [self.ids['b.js']]), ('new.js', [str(uuid.uuid4())]),
                              ('new.js', [self.ids['a.js']]*2)]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.step([self.a,self.b,entry('new.js')], derived_from={path: parents})
        records = [dict(r,parents=[self.ids['b.js' if r['path']=='a.js' else 'a.js']]) for r in self.seed['records']]
        with self.assertRaisesRegex(ValueError,'Cyclic identity ancestry'):
            validate(dict(self.seed,records=records))
    def test_disjoint_branch_births_and_revisions_reconcile_without_new_ids(self):
        left_entries=[entry('a.js','c'*40),self.b,entry('left.js')]
        right_entries=[self.a,self.b,entry('right.js')]
        left,_=self.step(left_entries)
        right,_=transition(self.seed,'5'*40,'6'*40,right_entries)
        result,events=reconcile(self.seed,left,right,'7'*40,'8'*40,[*left_entries,right_entries[-1]])
        expected={**self.active(left),'right.js':self.active(right)['right.js']}
        self.assertEqual(self.active(result),expected)
        self.assertEqual({e['path'] for e in events},{'a.js','left.js','right.js'})

    def test_concurrent_different_content_or_colliding_birth_requires_review(self):
        for branches in (
            ([entry('a.js','c'*40),self.b],[entry('a.js','d'*40),self.b]),
            ([self.a,self.b,entry('same.js')],[self.a,self.b,entry('same.js')]),
        ):
            left,_=self.step(branches[0])
            right,_=transition(self.seed,'5'*40,'6'*40,branches[1])
            with self.assertRaises(ValueError):
                reconcile(self.seed,left,right,'7'*40,'8'*40,branches[0])

    def test_reconcile_preserves_retired_history_and_exact_restoration(self):
        ancestor,_=self.step([self.b])
        uid=self.ids['a.js']
        unchanged,_=transition(ancestor,'5'*40,'6'*40,[self.b])
        revived_entry=entry('revived.js')
        revived,_=transition(ancestor,'7'*40,'8'*40,[self.b,revived_entry],restores={uid:revived_entry.path})
        merged,_=reconcile(ancestor,unchanged,revived,'9'*40,'a'*40,[self.b,revived_entry])
        self.assertEqual(self.active(merged)[revived_entry.path],uid)
        for update in ({'retired':'f'*40},{'oid':'f'*40},{'path':'different.js'},{'mode':'100755'}):
            changed=dict(unchanged,records=[dict(r,**update) if r['id']==uid else r for r in unchanged['records']])
            with self.subTest(update=update),self.assertRaisesRegex(ValueError,'Retired identity'):
                reconcile(ancestor,changed,unchanged,'9'*40,'a'*40,[self.b])
        revised,_=transition(revived,'b'*40,'c'*40,[self.b,entry('revived.js','e'*40)])
        with self.assertRaisesRegex(ValueError,'Retired identity'):
            reconcile(ancestor,unchanged,revised,'9'*40,'a'*40,[self.b,entry('revived.js','e'*40)])
    def test_repeatable_transition(self):
        self.assertEqual(self.step([self.a,self.b,entry('new.js')]),self.step([self.a,self.b,entry('new.js')]))

class GitDraftBootstrapContract(unittest.TestCase):
    def test_draft_bootstrap_publishes_only_exact_external_evidence(self):
        import hashlib
        import json
        import shutil
        import sqlite3
        import subprocess
        import sys
        from pathlib import Path
        from test_dex import GenesisContract
        fx=GenesisContract();self.addCleanup(fx.doCleanups);fx.setUp()
        fx.scan()
        original=fx.base/'result'/'registry.sqlite3'
        original_hash=hashlib.sha256(original.read_bytes()).hexdigest()
        def bootstrap(registry,out):
            return subprocess.run([sys.executable,'-B',str(Path(__file__).with_name('ledger_genesis.py')),
                '--repo',str(fx.root),'--registry',str(registry),'--out',str(out)],capture_output=True,text=True)
        denied=fx.root/'must-not-write-draft'
        held=bootstrap(original,denied)
        self.assertNotEqual(held.returncode,0)
        self.assertIn('outside the checkout',held.stderr);self.assertFalse(denied.exists())
        out=fx.base/'fresh-draft'
        result=bootstrap(original,out)
        self.assertEqual(result.returncode,0,result.stderr)
        files={f.name:f.read_bytes() for f in out.iterdir()}
        self.assertEqual(set(files),{'identity-ledger-draft.json','profiles.jsonl','summary.json'})
        summary=json.loads(files['summary.json']);ledger=json.loads(files['identity-ledger-draft.json'])
        self.assertEqual(summary['ledgerSha256'],hashlib.sha256(files['identity-ledger-draft.json']).hexdigest())
        self.assertEqual((ledger['status'],summary['qualification'],summary['issuance']),
                         ('DRAFT_NOT_ISSUED','NOT_QUALIFIED','DRAFT_NOT_ISSUED'))
        self.assertEqual(len(ledger['records']),summary['inventoryCount'])
        self.assertEqual(bootstrap(original,out).returncode,0)
        self.assertEqual({f.name:f.read_bytes() for f in out.iterdir()},files)
        partial=fx.base/'partial';partial.mkdir();(partial/'summary.json').write_bytes(files['summary.json'])
        held=bootstrap(original,partial)
        self.assertNotEqual(held.returncode,0)
        self.assertEqual([f.name for f in partial.iterdir()],['summary.json'])
        for label,table,column,value,where,error in (
                ('wrong-snapshot','snapshot','tree_id','f'*40,'1=1','Registry snapshot mismatch'),
                ('wrong-blob','cells','oid','f'*40,"path='tools/demo/a.js'",'Registry object mismatch'),
                ('wrong-id','cells','id',str(uuid.uuid4()),"path='tools/demo/a.js'",'Genesis identity mismatch')):
            duplicate=fx.base/(label+'.sqlite3');shutil.copyfile(original,duplicate)
            with sqlite3.connect(duplicate) as conn:
                conn.execute(f'UPDATE {table} SET {column}=? WHERE {where}',(value,))
            target=fx.base/label;held=bootstrap(duplicate,target)
            with self.subTest(control=label):
                self.assertNotEqual(held.returncode,0)
                self.assertIn(error,held.stderr);self.assertFalse(target.exists())
        duplicate=fx.base/'duplicate-path.sqlite3';shutil.copyfile(original,duplicate)
        with sqlite3.connect(duplicate) as conn:
            conn.executescript("CREATE TABLE evidence AS SELECT * FROM cells; "
                "INSERT INTO evidence SELECT * FROM cells WHERE path='tools/demo/a.js'; "
                "DROP TABLE cells; ALTER TABLE evidence RENAME TO cells;")
            self.assertEqual(conn.execute('PRAGMA integrity_check').fetchone()[0],'ok')
        target=fx.base/'duplicate-path'
        held=bootstrap(duplicate,target)
        self.assertNotEqual(held.returncode,0)
        self.assertIn('Duplicate raw registry path',held.stderr);self.assertFalse(target.exists())
        self.assertEqual(hashlib.sha256(original.read_bytes()).hexdigest(),original_hash)

class GitRetirementContract(unittest.TestCase):
    def test_new_tombstones_bind_exact_retirement_edge(self):
        import json
        from ledger_genesis import branch_active_birth_proofs, canonical, reconcile_branches
        from snapshot import snapshot
        from test_dex import GenesisContract
        fx=GenesisContract();self.addCleanup(fx.doCleanups);fx.setUp()
        path='tools/demo/a.js'; transient='tools/demo/transient.js'
        genesis=snapshot(fx.root)
        base=seed(*genesis,{e.path:str(uuid.uuid4()) for e in genesis[2]})
        fx.write(path,b'export const evolved = 4;\n')
        fx.write(transient,b'export const temporary = 1;\n')
        fx.git('add','--',path,transient);fx.git('commit','-qm','Revise and create cells')
        revised,_=transition(base,*snapshot(fx.root))
        fx.git('rm','-q','--',path,transient);fx.git('commit','-qm','Retire both cells')
        left,_=transition(revised,*snapshot(fx.root))
        fx.git('switch','-q','--detach',base['commit'])
        fx.write('tools/demo/b.js',b'export const changed = 2;\n')
        native='tools/demo/new.js'; fx.write(native,b'export const child = 1;\n')
        fx.git('add','--','tools/demo/b.js',native);fx.git('commit','-qm','Birth on right')
        born,_=transition(base,*snapshot(fx.root))
        fx.write(native,b'export const child = 2;\n');fx.git('commit','-qam','Revise branch birth')
        right,_=transition(born,*snapshot(fx.root))
        fx.git('merge','--no-ff','-qm','Reconcile histories',left['commit'])
        merged=fx.head()
        paths=[fx.base/(label+'.json') for label in ('base','left','right')]
        for file,draft in zip(paths,(base,left,right)):
            file.write_bytes(canonical(draft))
        good=fx.base/'good'
        reconcile_branches(fx.root,*paths,merged,good)
        rows=json.loads((good/'identity-ledger-draft.json').read_bytes())['records']
        self.assertEqual({row['path'] for row in rows if row['state']=='retired'},{path,transient})
        summary=json.loads((good/'summary.json').read_bytes()); proof=summary['retirementWitnesses']
        newborn=next(row for row in right['records'] if row['path']==native)
        self.assertEqual([(r['id'],r['bornCommit'],r['tipCommit']) for r in summary['activeBirthWitnesses']],
                         [(newborn['id'],born['commit'],right['commit'])])
        for i,change in enumerate(({'id':str(uuid.uuid4())},{'born':right['commit']},
                                   {'parents':[base['records'][0]['id']]})):
            modified=dict(right,records=[dict(r,**change) if r['path']==native else r for r in right['records']])
            paths[2].write_bytes(canonical(modified)); output=fx.base/f'bad-birth-{i}'
            with self.subTest(active_birth=change), self.assertRaisesRegex(ValueError,'Active branch identity'):
                reconcile_branches(fx.root,*paths,merged,output)
            self.assertFalse(output.exists())
        paths[2].write_bytes(canonical(right))
        self.assertEqual({(item['side'],item['path'],item['retiredCommit'],item['lastPresentCommit']) for item in proof},
                         {('left',name,left['commit'],revised['commit']) for name in (path,transient)})
        ambiguous=canonical(left).replace(b'{',b'{"records":[],',1)
        paths[1].write_bytes(ambiguous)
        with self.assertRaisesRegex(ValueError,'Duplicate'):
            reconcile_branches(fx.root,*paths,merged,fx.base/'ambiguous')
        self.assertFalse((fx.base/'ambiguous').exists())
        invented=dict(left,records=[dict(row,id=str(uuid.uuid4())) if row['path']==transient else row for row in left['records']])
        paths[1].write_bytes(canonical(invented))
        with self.assertRaisesRegex(ValueError,'Retirement of a branch-born cell'):
            reconcile_branches(fx.root,*paths,merged,fx.base/'invented')
        self.assertFalse((fx.base/'invented').exists())
        uid=next(row['id'] for row in base['records'] if row['path']==path)
        for i,changes in enumerate(({'oid':'f'*40},{'retired':right['commit']},{'path':'tools/demo/untracked.js'},{'mode':'100755'})):
            bad=dict(left,records=[dict(r,**changes) if r['id']==uid else r for r in left['records']])
            paths[1].write_bytes(canonical(bad));output=fx.base/f'bad-{i}'
            with self.subTest(changes=changes):
                with self.assertRaisesRegex(ValueError,'Retirement'):
                    reconcile_branches(fx.root,*paths,merged,output)
                self.assertFalse(output.exists())
        fx.git('switch','-q','--detach',right['commit'])
        old_bytes=(fx.root/path).read_bytes()
        fx.git('rm','-q','--',native,path);fx.git('commit','-qm','Remove two active paths')
        fx.write(native,b'export const child = 2;\n');fx.write(path,old_bytes);fx.git('add','--',native,path)
        fx.git('commit','-qm','Independently recreate same bytes')
        tip,tree,_=snapshot(fx.root)
        with self.assertRaisesRegex(ValueError,'Active birth path history'):
            branch_active_birth_proofs(fx.root,base,(left,dict(right,commit=tip,tree=tree)))
        paths[1].write_bytes(canonical(left)); paths[2].write_bytes(canonical(dict(right,commit=tip,tree=tree)))
        fx.git('merge','--no-ff','-qm','Merge recreated paths',left['commit'])
        with self.assertRaisesRegex(ValueError,'Established active path history'):
            reconcile_branches(fx.root,*paths,fx.head(),fx.base/'broken-established')
        self.assertFalse((fx.base/'broken-established').exists())

class GitRestorationContract(unittest.TestCase):
    def test_reconcile_accepts_only_continuous_exact_restoration_before_revision(self):
        import hashlib
        import json
        import subprocess
        import sys
        from pathlib import Path
        from ledger_genesis import canonical
        from snapshot import snapshot
        from test_dex import GenesisContract
        fx = GenesisContract()
        self.addCleanup(fx.doCleanups)
        fx.setUp()
        old, new = 'tools/demo/a.js', 'tools/demo/revived.js'
        initial = snapshot(fx.root)
        ids = {e.path:str(uuid.uuid4()) for e in initial[2]}
        uid = ids[old]
        ledger = seed(*initial,ids)
        fx.git('rm','-q','--',old)
        fx.git('commit','-qm','Retire original cell')
        base,_ = transition(ledger,*snapshot(fx.root))
        fx.write(new,b'export const a = 1;\n')
        fx.git('add','--',new)
        fx.git('commit','-qm','Restore exact content at explicit path')
        restored_commit,*_ = restored_snapshot = snapshot(fx.root)
        restored,events = transition(base,*restored_snapshot,restores={uid:new})
        self.assertEqual([(e['kind'],e['id']) for e in events],[('restore',uid)])
        fx.write(new,b'export const a = 2;\n')
        fx.git('commit','-qam','Revise restored cell')
        left,events = transition(restored,*snapshot(fx.root))
        self.assertEqual([(e['kind'],e['id']) for e in events],[('revise',uid)])
        fx.git('switch','-q','--detach',base['commit'])
        fx.write('tools/demo/b.js',b'export const b = 3;\n')
        fx.git('commit','-qam','Revise sibling on independent side')
        right,_ = transition(base,*snapshot(fx.root))
        fx.git('merge','--no-ff','-qm','Merge exact branch tips',left['commit'])
        merged = fx.head()
        paths = [fx.base/(name+'.json') for name in ('base','left','right')]
        for target,data in zip(paths,(base,left,right)):
            target.write_bytes(canonical(data))
        def run(label, witness=(), ref=merged):
            output = fx.base/label
            result = subprocess.run([sys.executable,'-B',str(Path(__file__).with_name('dex.py')),
                'reconcile-ledgers','--repo',str(fx.root),'--base-ledger',str(paths[0]),
                '--left-ledger',str(paths[1]),'--right-ledger',str(paths[2]),
                '--ref',ref,'--out',str(output),*witness],capture_output=True,text=True)
            return result,output
        def binding(label, draft, side='left'):
            path = fx.base/(label+'.json')
            raw = canonical(draft)
            path.write_bytes(raw)
            return ('--restoration',side,uid,new,str(path),hashlib.sha256(raw).hexdigest())
        def advance(label, prior, ref, digest, opts=()):
            output = fx.base/label
            result = subprocess.run([sys.executable,'-B',str(Path(__file__).with_name('dex.py')),
                'advance-ledger-draft','--repo',str(fx.root),'--prior-ledger',str(prior),
                '--prior-sha256',digest,'--ref',ref,'--out',str(output),*opts],
                capture_output=True,text=True)
            return result,output
        prior_pin = hashlib.sha256(paths[0].read_bytes()).hexdigest()
        result,output = advance('draft-restore',paths[0],restored_commit,prior_pin,('--restore',uid,new))
        self.assertEqual(result.returncode,0,result.stderr)
        verified_restore=output/'identity-ledger-draft.json'
        self.assertEqual(json.loads(verified_restore.read_bytes()),restored)
        restored_pin=hashlib.sha256(verified_restore.read_bytes()).hexdigest()
        result,latest = advance('draft-evolved',verified_restore,left['commit'],restored_pin)
        self.assertEqual(result.returncode,0,result.stderr)
        evolved=(latest/'identity-ledger-draft.json').read_bytes()
        self.assertEqual(json.loads(evolved),left)
        summary=json.loads((latest/'summary.json').read_bytes())
        self.assertEqual((summary['parent'],summary['priorLedgerSha256'],summary['ledgerSha256']),
                         (restored_commit,restored_pin,hashlib.sha256(evolved).hexdigest()))
        self.assertEqual(summary['events'],{'revise':1})
        self.assertEqual((summary['identityIssuance'],summary['publicationQualification']),('DRAFT_NOT_ISSUED','HELD'))
        self.assertEqual([row['kind'] for row in json.loads((latest/'lineage-advance-events.json').read_bytes())],['revise'])
        # Test completeness of the supported method, not broader admission or Genesis scope.
        invalid=fx.base/'invalid-prior.json'
        for label,change,error in (
                ('wrong-object',{'oid':'f'*40},'Ledger object mismatch'),
                ('wrong-mode',{'mode':'100755'},'Ledger object mismatch'),
                ('missing-active',None,'Ledger path coverage mismatch')):
            candidate=dict(restored,records=[(dict(row,**change) if row['id']==uid else row)
                for row in restored['records'] if change is not None or row['id']!=uid])
            raw=canonical(candidate);invalid.write_bytes(raw)
            bad,artifact=advance(label,invalid,left['commit'],hashlib.sha256(raw).hexdigest())
            self.assertNotEqual(bad.returncode,0);self.assertIn(error,bad.stderr+bad.stdout)
            self.assertFalse(artifact.exists())
        duplicate=('--restore',uid,new,'--restore',uid,new)
        bad,artifact=advance('duplicate-lineage',paths[0],restored_commit,prior_pin,duplicate)
        self.assertNotEqual(bad.returncode,0)
        self.assertIn('Duplicate explicit transition source',bad.stderr+bad.stdout)
        self.assertFalse(artifact.exists())
        bad,artifact=advance(fx.root/'not-an-external-draft',verified_restore,left['commit'],restored_pin)
        self.assertNotEqual(bad.returncode,0)
        self.assertIn('evidence must be outside the checkout',bad.stderr+bad.stdout)
        self.assertFalse(artifact.exists())
        result,_ = advance('draft-evolved',verified_restore,left['commit'],restored_pin)
        self.assertEqual(result.returncode,0,result.stderr)
        result,_ = advance('draft-evolved',paths[0],restored_commit,prior_pin,('--restore',uid,new))
        self.assertNotEqual(result.returncode,0)
        self.assertIn('Existing cohort packet differs',result.stderr+result.stdout)
        self.assertEqual((latest/'identity-ledger-draft.json').read_bytes(),evolved)
        result,output = advance('merge-is-not-an-advance',latest/'identity-ledger-draft.json',merged,
                                hashlib.sha256(evolved).hexdigest())
        self.assertNotEqual(result.returncode,0)
        self.assertIn('exact single committed parent',result.stderr+result.stdout)
        self.assertFalse(output.exists())
        result,output = advance('skipped-edge',paths[0],left['commit'],prior_pin)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('exact single committed parent',result.stderr+result.stdout)
        self.assertFalse(output.exists())
        result,output = advance('bad-prior-pin',paths[0],restored_commit,'0'*64)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('Pinned artifact hash mismatch',result.stderr+result.stdout)
        self.assertFalse(output.exists())
        witness = binding('revival',restored)
        ambiguous = fx.base/'ambiguous-restoration.json'
        ambiguous.write_bytes(canonical(restored).replace(b'{',b'{"records":[],',1))
        result,rejected = run('ambiguous-restoration',(*witness[:-2],str(ambiguous),
                              hashlib.sha256(ambiguous.read_bytes()).hexdigest()))
        self.assertNotEqual(result.returncode,0)
        self.assertIn('Duplicate',result.stderr+result.stdout)
        self.assertFalse(rejected.exists())
        other_id = dict(restored,records=[dict(r,id=str(uuid.uuid4())) if r['id']==uid else r
                                          for r in restored['records']])
        result,output = run('verified',witness)
        self.assertEqual(result.returncode,0,result.stderr)
        actual = json.loads((output/'identity-ledger-draft.json').read_bytes())
        self.assertEqual(next(r for r in actual['records'] if r['id']==uid),
                         next(r for r in left['records'] if r['id']==uid))
        sibling=ids['tools/demo/b.js']
        self.assertEqual(next(r for r in actual['records'] if r['id']==sibling),
                         next(r for r in right['records'] if r['id']==sibling))
        self.assertEqual(actual['status'],'DRAFT_NOT_ISSUED')
        legacy_receipt = json.loads((output/'summary.json').read_bytes())
        self.assertEqual(legacy_receipt['restorationWitnesses'][0]['restoredCommit'],restored_commit)
        self.assertEqual(legacy_receipt['inputLedgerBinding'],'UNPINNED_DRAFT_INPUTS')
        pins = {side:hashlib.sha256(path.read_bytes()).hexdigest()
                for side,path in zip(('base','left','right'),paths)}
        self.assertEqual(legacy_receipt['inputLedgerSha256'],pins)
        pin_args = tuple(arg for side,digest in pins.items() for arg in ('--'+side+'-sha256',digest))
        result,pinned = run('exact-input-pins',(*pin_args,*witness))
        self.assertEqual(result.returncode,0,result.stderr)
        exact_receipt = json.loads((pinned/'summary.json').read_bytes())
        self.assertEqual(exact_receipt['inputLedgerSha256'],pins)
        self.assertEqual(exact_receipt['inputLedgerBinding'],'VERIFIED_EXACT_PINS')
        stable = {child.name:child.read_bytes() for child in pinned.iterdir()}
        retry,_ = run('exact-input-pins',(*pin_args,*witness))
        self.assertEqual(retry.returncode,0,retry.stderr)
        self.assertEqual({child.name:child.read_bytes() for child in pinned.iterdir()},stable)
        interrupted = pinned.parent/'partial-matching-output'
        interrupted.mkdir()
        partial = interrupted/'summary.json'
        partial.write_bytes(stable['summary.json'])
        held,_ = run(interrupted.name,(*pin_args,*witness))
        self.assertNotEqual(held.returncode,0)
        self.assertEqual({child.name:child.read_bytes() for child in interrupted.iterdir()},
                         {'summary.json':stable['summary.json']})
        self.assertEqual((pinned/'identity-ledger-draft.json').read_bytes(),
                         (output/'identity-ledger-draft.json').read_bytes())
        right_raw = paths[2].read_bytes()
        paths[2].write_bytes(right_raw+b' ')
        result,rejected = run('valid-json-different-bytes',(*pin_args,*witness))
        self.assertNotEqual(result.returncode,0)
        self.assertIn('Pinned artifact hash mismatch',result.stdout+result.stderr)
        self.assertFalse(rejected.exists())
        paths[2].write_bytes(right_raw)
        for label,args,error in (
                ('partial-pins',(*pin_args[:2],*witness),'Supply all three'),
                ('swapped-pins',(*pin_args[:3],pins['right'],*pin_args[4:],*witness),'Pinned artifact hash mismatch'),
                ('unproven',(), 'Retired identity'),
                ('unbound-history',binding('other-id',other_id),'bind the exact retired identity'),
                ('wrong-tree',binding('wrong-tree-draft',dict(restored,tree=base['tree'])),'tree mismatch'),
                ('wrong-branch',binding('other-branch',restored,'right'),'witnessed branch'),
                ('wrong-hash',(*witness[:-1],'0'*64),'Pinned artifact hash mismatch')):
            with self.subTest(label=label):
                result,output = run(label,args)
                self.assertNotEqual(result.returncode,0)
                self.assertIn(error,result.stdout+result.stderr)
                self.assertFalse(output.exists())
        for recreated in (False, True):
            fx.git('switch','-q','--detach',restored_commit)
            if recreated:
                fx.git('rm','-q','--',new); fx.git('commit','-qm','Remove restoration')
                fx.write(new,b'export const a = 1;\n'); fx.git('add','--',new); fx.git('commit','-qm','Recreate same bytes')
            tip,tree,_ = snapshot(fx.root); paths[1].write_bytes(canonical(dict(restored,commit=tip,tree=tree)))
            fx.git('switch','-q','--detach',right['commit']); fx.git('merge','--no-ff','-qm','Merge same-byte restoration',tip)
            ref = fx.head(); denied,artifact = run(f'no-same-byte-proof-{recreated}',ref=ref)
            self.assertNotEqual(denied.returncode,0); self.assertFalse(artifact.exists())
            checked,artifact = run(f'same-byte-proof-{recreated}',witness,ref)
            self.assertEqual(checked.returncode==0,not recreated,checked.stderr); self.assertEqual(artifact.exists(),not recreated)
        paths[1].write_bytes(canonical(left))
        bad = dict(base,records=[dict(r,path=new) if r['id']==uid else r for r in base['records']])
        paths[0].write_bytes(canonical(bad))
        result,output = run('altered-retired-path',witness)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('frozen object',result.stdout+result.stderr)
        self.assertFalse(output.exists())
if __name__=='__main__':unittest.main(verbosity=2)
