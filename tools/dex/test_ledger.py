"""Tests for draft continuity and taxonomy; no real repository writes."""
import unittest
import uuid
from snapshot import Entry
from ledger import seed,transition,validate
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
        n,events=self.step([entry('new.js'),self.b],moves={'a.js':'new.js'});self.assertEqual(self.active(n)['new.js'],self.ids['a.js'])
        self.assertEqual(events[0]['kind'],'move')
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
    def test_repeatable_transition(self):
        self.assertEqual(self.step([self.a,self.b,entry('new.js')]),self.step([self.a,self.b,entry('new.js')]))

if __name__=='__main__':unittest.main(verbosity=2)
