"""Run against the exact bundled parser; synthetic Git corpus only."""
import copy
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from advisory_source import SourceInventory
from js_measurement import measure, sha, PARSER_SHA
from snapshot import snapshot

FUNC='''function calculate(items) {
 const result = [];
 for (const item of items) {
  if (item > 0) result.push(item * 2);
  else result.push(0);
 }
 return result;
}
'''


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory();cls.root=Path(cls.temp.name)
        cls.parser=Path(os.environ['DEX_TEST_PARSER'])
        files={'a.js':FUNC,'b.mjs':'// comment\n'+FUNC,'c.js':FUNC.replace('* 2','* 3'),
               'wrapped.js':'(function(){\n'+FUNC+'})();\n','test_a.js':FUNC,'invalid.js':'const =','empty.js':'',
               'tiny.js':'const n=1;', 'token_secret.js':FUNC,'vendor.js':FUNC,'doc.md':'x',
               'method.js':'const obj = { calculate(items) {\n'+FUNC.split('{',1)[1].rsplit('}',1)[0]+'} };',
               'assigned.js':'const calculate = '+FUNC.replace('function calculate','function').rstrip()+';',
               'nested.js':FUNC.replace('return result;', 'function inner() { '+FUNC.split('{',1)[1].rsplit('}',1)[0]+' } return result;'),
               'renamed.js':FUNC.replace('calculate','different'), 'script.cjs':FUNC}
        def git(*args):subprocess.run(['git','-C',str(cls.root),*args],check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        git('init','-q');git('config','user.email','fixture@example.invalid');git('config','user.name','Fixture')
        for n,v in files.items():(cls.root/n).write_text(v,encoding='utf-8')
        git('add','.');git('commit','-qm','fixture')
        c,t,e=snapshot(cls.root);cls.entries=e;cls.rows=[]
        for x in e:
            category='test-candidate' if x.path=='test_a.js' else 'documentation' if x.path=='doc.md' else 'excluded-scope' if x.path=='vendor.js' else 'source-candidate'
            lane='test' if category=='test-candidate' else 'source' if category=='source-candidate' else None
            cls.rows.append(dict(id='id-'+x.path,path=x.path,revision=x.oid,mode=x.mode,category=category,partition=lane,
                exactObjectState='NOT_APPLICABLE' if not lane else 'EMPTY_NOT_MEASURED' if not x.size else 'MEASURED',
                evidenceFingerprint='fixture',qualification='NOT_QUALIFIED',redundancyScore=None,freshnessScore=None,outdatedScore=None))
        cls.prior=dict(commit=c,tree=t,records=len(e),evidenceFingerprint='fixture')
        cls.records,cls.groups,cls.summary=measure(cls.root,cls.rows,cls.prior,cls.parser)
        cls.by={p['path']:p for p in cls.records}

    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()

    def test_parser_pin(self):self.assertEqual(sha(self.parser.read_bytes()),PARSER_SHA)
    def test_coverage(self):self.assertEqual(len(self.records),len(self.rows))
    def test_comment(self):self.assertEqual(self.by['a.js']['units'][0]['fingerprint'],self.by['b.mjs']['units'][0]['fingerprint'])
    def test_wrapper(self):self.assertEqual(self.by['wrapped.js']['units'][0]['fingerprint'],self.by['a.js']['units'][0]['fingerprint'])
    def test_behavior_change(self):self.assertNotEqual(self.by['a.js']['units'][0]['fingerprint'],self.by['c.js']['units'][0]['fingerprint'])
    def test_rename_distinct(self):self.assertNotEqual(self.by['a.js']['units'][0]['fingerprint'],self.by['renamed.js']['units'][0]['fingerprint'])
    def test_partition(self):self.assertEqual(self.by['test_a.js']['jsStructuralOverlapPercent'],0)
    def test_match(self):self.assertEqual(self.by['a.js']['jsStructuralOverlapPercent'],100)
    def test_method(self):self.assertEqual(self.by['method.js']['jsState'],'MEASURED')
    def test_assignment(self):self.assertEqual(self.by['assigned.js']['jsState'],'MEASURED')
    def test_nested(self):self.assertEqual(len(self.by['nested.js']['units']),1)
    def test_states(self):
        for n,s in [('invalid.js','PARSE_OR_BUDGET_UNAVAILABLE'),('tiny.js','NO_ELIGIBLE_DEFINITIONS'),('empty.js','EMPTY_NOT_MEASURED'),('token_secret.js','NOT_MEASURED'),('vendor.js','NOT_APPLICABLE')]:
            self.assertEqual(self.by[n]['jsState'],s);self.assertIsNone(self.by[n]['jsStructuralOverlapPercent'])
    def test_no_scores(self):self.assertTrue(all(p['redundancyScore'] is None and p['freshnessScore'] is None for p in self.records))
    def test_identity_mismatch(self):
        rows=copy.deepcopy(self.rows);rows[0]['revision']='bad'
        with self.assertRaises(ValueError):measure(self.root,rows,self.prior,self.parser)
    def test_duplicate(self):
        with self.assertRaises(ValueError):measure(self.root,self.rows+[self.rows[0]],self.prior,self.parser)
    def test_dirty_isolation(self):
        p=self.root/'a.js';original=p.read_bytes()
        try:
            p.write_text('dirty',encoding='utf-8');self.assertEqual(measure(self.root,self.rows,self.prior,self.parser),(self.records,self.groups,self.summary))
        finally:p.write_bytes(original)
    def test_tampered_parser(self):
        p=self.root/'fake-parser.js';p.write_text('throw 1;')
        with self.assertRaises(ValueError):measure(self.root,self.rows,self.prior,p)

    def test_storage_inventory_reports_mutation_sites_without_keys(self):
        with SourceInventory(self.parser) as intake:
            result = intake.javascript('''
// localStorage.setItem('commented', 'secret')
localStorage.getItem('read-only');
window.localStorage['setItem']('literal-key', '');
globalThis.sessionStorage[operation]('computed-operation');
const store = transaction.objectStore('bookmarks');
store.put(next, key);
IDBStore.setIf(key, payload, witness);
window.EveCoreStorage.saveText(storageKey, '');
indexedDB.deleteDatabase('test-db');
delete localStorage[otherKey];
list.push('unrelated mutation');
''','.js')
        observed = [(site['family'],site['operation'],site['dynamic']) for site in result['storageWrites']]
        self.assertEqual(observed,[('localStorage','setItem',False),('sessionStorage','computed-call',True),
                                   ('object-store-candidate','put',True),('IDBStore','setIf',True),
                                   ('EveCoreStorage','saveText',True),('indexedDB','deleteDatabase',False),
                                   ('localStorage','property-write',True)])
        self.assertNotIn('literal-key',str(result['storageWrites']))
        self.assertEqual(result['storageWrites'][0]['keySha256'],sha(b'literal-key'))


if __name__=='__main__':unittest.main(verbosity=2)
