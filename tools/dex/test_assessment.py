import copy
import unittest
from assessment import assess
from interconnectivity import build


def fixture():
    nodes=[dict(id=i,path=p,oid=o,mode='100644',category=c,coverage='candidate-analysis',subsystem='x',flags=[]) for i,p,o,c in [
        ('a','a/index.html','1','source-candidate'),('b','b/index.html','2','source-candidate'),('c','shared.js','3','source-candidate'),('d','copy.js','3','source-candidate'),('t','tests/test.js','4','test-candidate'),('r','recovery.py','5','source-candidate')]]
    g=dict(schema='eveos.dex.awareness.v1',commit='c',tree='t',nodes=nodes,edges=[dict(source=a,target=b,kind=k) for a,b,k in [('a','c','literal-reference-candidate'),('b','c','literal-reference-candidate'),('t','d','test-reference-candidate')]],groups=[dict(kind='exact-blob-candidate',key='3',ids=['c','d'])])
    a=dict(schema='eveos.dex.asset-evidence.v1',commit='c',tree='t',candidates=[dict(source='a',target='c',sensor='html-asset')])
    return g,build(g),a


class Tests(unittest.TestCase):
    def run_fixture(self):
        g,v,a=fixture(); return assess(g,v,a,analyzer='fixture')
    def test_total(self):self.assertEqual(len(self.run_fixture()[0]),6)
    def test_shared(self):
        r={r['id']:r for r in self.run_fixture()[0]}['c'];self.assertEqual(len(r['observations']['functionalContexts']),2);self.assertEqual(r['observations']['incomingFunctionalCandidates'],2)
    def test_test_not_runtime(self):
        r={r['id']:r for r in self.run_fixture()[0]}['d'];self.assertEqual(r['observations']['incomingFunctionalCandidates'],0);self.assertEqual(r['observations']['incomingTestCandidates'],1)
    def test_dormant_unknown(self):
        r={r['id']:r for r in self.run_fixture()[0]}['r'];self.assertIn('no-detected-functional-connection',r['reviewFlags']);self.assertIsNone(r['clauses']['dead-file']['score'])
    def test_exact_not_redundancy(self):
        r={r['id']:r for r in self.run_fixture()[0]}['c'];self.assertIn('exact-content-review',r['reviewFlags']);self.assertIsNone(r['clauses']['dup-code']['score'])
    def test_context_tamper(self):
        g,v,a=fixture();v['memberships'].pop();self.assertRaises(ValueError,assess,g,v,a,analyzer='fixture')
    def test_wrong_asset_snapshot(self):
        g,v,a=fixture();a['tree']='wrong';self.assertRaises(ValueError,assess,g,v,a,analyzer='fixture')
    def test_bad_sensor(self):
        g,v,a=fixture();a['candidates'][0]['target']='r';self.assertRaises(ValueError,assess,g,v,a,analyzer='fixture')
    def test_duplicate_edge(self):
        g,v,a=fixture();g['edges'].append(g['edges'][0]);self.assertRaises(ValueError,assess,g,build(g),a,analyzer='fixture')
    def test_exact_group_tamper(self):
        g,v,a=fixture();g['groups'][0]['ids'].append('r');self.assertRaises(ValueError,assess,g,v,a,analyzer='fixture')
    def test_version_invalidation(self):
        g,v,a=fixture();self.assertNotEqual(assess(g,v,a,analyzer='old')[2]['evidenceFingerprint'],assess(g,v,a,analyzer='new')[2]['evidenceFingerprint'])
    def test_reproducible(self):self.assertEqual(self.run_fixture(),self.run_fixture())
    def test_never_qualified(self):
        rows,_,report=self.run_fixture();self.assertEqual(report['scoresIssued'],0);self.assertTrue(all(r['qualification']=='NOT_QUALIFIED' for r in rows))


if __name__=='__main__':unittest.main(verbosity=2)
