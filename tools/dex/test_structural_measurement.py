"""Synthetic immutable Git fixture for the structural sensor."""
import copy
import pathlib
import subprocess
import tempfile
import unittest
from structural_measurement import definitions, measure, validate_rows, sha
from snapshot import snapshot
from ledger_genesis import canonical

FUNC='''def process(items):
    result = []
    for item in items:
        if item > 0:
            result.append(item * 2)
        else:
            result.append(0)
    return result
'''


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory();cls.root=pathlib.Path(cls.tmp.name)
        files={'a.py':FUNC,'b.py':'# comment\n'+FUNC,'c.py':FUNC.replace('item * 2','item * 3'),
               'test_a.py':FUNC,'tiny.py':'def f(): return 1\n','invalid.py':'def nope(:\n',
               'token_secret.py':FUNC,'x.js':'same\n','y.js':'same\n','empty.py':'',
               'doc.md':'doc','same.py':FUNC+'\n'+FUNC,'excluded.py':FUNC,
               'isolated.py':(FUNC.replace('process','isolated')+'\n')*2}
        def git(*args):subprocess.run(['git','-C',str(cls.root),*args],check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        git('init','-q');git('config','user.email','fixture@example.invalid');git('config','user.name','Fixture')
        for n,v in files.items():(cls.root/n).write_text(v,encoding='utf-8')
        git('add','.');git('commit','-qm','fixture')
        c,t,e=snapshot(cls.root);cls.entries=e
        cls.rows=[dict(id='id-'+x.path,path=x.path,revision=x.oid,mode=x.mode,
            category=('test-candidate' if x.path=='test_a.py' else 'documentation' if x.path=='doc.md' else 'excluded-scope' if x.path=='excluded.py' else 'source-candidate'),
            coverage='candidate-analysis',evidenceFingerprint='fixture',qualification='NOT_QUALIFIED',clauses={'dup-code':{'score':None}}) for x in e]
        cls.prior=dict(commit=c,tree=t,records=len(e),evidenceFingerprint='fixture')
        cls.records,cls.groups,cls.summary=measure(cls.root,cls.rows,cls.prior)
        cls.profiles={p['path']:p for p in cls.records}

    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()

    def test_coverage(self):self.assertEqual(len(self.records),len(self.entries))
    def test_comment_normalization(self):self.assertEqual(definitions(FUNC)[0]['fingerprint'],definitions('# comment\n'+FUNC)[0]['fingerprint'])
    def test_behavior_difference(self):self.assertNotEqual(definitions(FUNC)[0]['fingerprint'],definitions(FUNC.replace('item * 2','item * 3'))[0]['fingerprint'])
    def test_clone_measurement(self):
        self.assertEqual(self.profiles['a.py']['structuralOverlapPercent'],100)
        self.assertEqual(self.profiles['c.py']['structuralOverlapPercent'],0)
        self.assertEqual(self.summary['structuralPeerCells'],3)
    def test_partition(self):self.assertEqual(self.profiles['test_a.py']['structuralOverlapPercent'],0)
    def test_exact(self):
        self.assertTrue(self.profiles['x.js']['exactObjectPeer']);self.assertTrue(self.profiles['y.js']['exactObjectPeer'])
        self.assertFalse(self.profiles['a.py']['exactObjectPeer']);self.assertEqual(self.summary['exactObjectPeerCells'],2)
    def test_metadata_only(self):
        self.assertEqual(self.profiles['token_secret.py']['pythonState'],'NOT_MEASURED')
        self.assertIsNone(self.profiles['token_secret.py']['exactObjectPeer'])
        self.assertEqual(self.profiles['excluded.py']['pythonState'],'NOT_APPLICABLE')
    def test_tiny_empty_invalid(self):
        for name,state in [('tiny.py','NO_ELIGIBLE_DEFINITIONS'),('empty.py','EMPTY_NOT_MEASURED'),('invalid.py','PARSE_OR_BUDGET_UNAVAILABLE')]:
            self.assertEqual(self.profiles[name]['pythonState'],state);self.assertIsNone(self.profiles[name]['structuralOverlapPercent'])
    def test_never_health(self):
        self.assertTrue(all(p['redundancyScore'] is None and p['freshnessScore'] is None and p['outdatedScore'] is None and p['qualification']=='NOT_QUALIFIED' for p in self.records))
    def test_revision_mismatch(self):
        rows=copy.deepcopy(self.rows);rows[0]['revision']='bad'
        with self.assertRaises(ValueError):measure(self.root,rows,self.prior)
    def test_duplicate(self):
        with self.assertRaises(ValueError):measure(self.root,self.rows+[self.rows[0]],self.prior)
    def test_missing(self):
        with self.assertRaises(ValueError):measure(self.root,self.rows[1:],self.prior)
    def test_snapshot_mismatch(self):
        with self.assertRaises(ValueError):measure(self.root,self.rows,dict(self.prior,tree='bad'))
    def test_worktree_isolation(self):
        p=self.root/'a.py';before=p.read_bytes()
        try:
            p.write_text('uncommitted',encoding='utf-8')
            self.assertEqual(measure(self.root,self.rows,self.prior),(self.records,self.groups,self.summary))
        finally:p.write_bytes(before)
    def test_same_cell_no_cross_file(self):
        self.assertEqual(self.profiles['same.py']['matchedPythonDefinitions'],2)
        self.assertEqual(self.profiles['isolated.py']['structuralOverlapPercent'],0)
        self.assertEqual(len([g for g in self.groups if g['kind']=='python-exact-ast']),1)


if __name__=='__main__':unittest.main(verbosity=2)
