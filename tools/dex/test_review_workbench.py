import copy
import unittest
from review_workbench import adjudicate, summarize_cells
from clause_evidence import canonical, sha


class Tests(unittest.TestCase):
    def setUp(self):
        self.p=dict(groupId='g',kind='exact-object',partition='source',priority=True,members=[dict(id='a',path='a.js',revision='r1'),dict(id='b',path='b.js',revision='r2')]);self.p['packetFingerprint']=sha(canonical(self.p))
        self.c=dict(groupId='g',packetFingerprint=self.p['packetFingerprint'],disposition='EXTRACTION_CANDIDATE',reviewer='fixture',rationale='Review needed for all consumers before extraction.',sources=[dict(path='a.js',revision='r1'),dict(path='b.js',revision='r2')])
        self.cells={i:dict(id=i,path=i+'.js',revision='r'+str(j),mode='100644',category='source-candidate',evidenceFingerprint='ev'+i,evidence={'groups':['g'] if i!='c' else []}) for j,i in enumerate('abc',1)}
    def test_valid(self):
        self.assertEqual(adjudicate([self.p],[self.c])[0]['reviewState'],'TRIAGED_NOT_PROVEN')
    def test_stale(self):
        self.c['packetFingerprint']='old';self.assertRaises(ValueError,adjudicate,[self.p],[self.c])
    def test_unknown(self):
        self.c['groupId']='other';self.assertRaises(ValueError,adjudicate,[self.p],[self.c])
    def test_repeat(self):
        self.assertRaises(ValueError,adjudicate,[self.p],[self.c,self.c])
    def test_wrong_revision(self):
        self.c['sources'][0]['revision']='wrong';self.assertRaises(ValueError,adjudicate,[self.p],[self.c])
    def test_missing_peer(self):
        self.c['sources'].pop();self.assertRaises(ValueError,adjudicate,[self.p],[self.c])
    def test_duplicate_source(self):
        self.c['sources'].append(copy.deepcopy(self.c['sources'][0]));self.assertRaises(ValueError,adjudicate,[self.p],[self.c])
    def test_no_score_injection(self):
        self.c['score']=100;self.assertRaises(ValueError,adjudicate,[self.p],[self.c])
    def test_no_proven_retirement(self):
        self.c['disposition']='SAFE_TO_DELETE';self.assertRaises(ValueError,adjudicate,[self.p],[self.c])
    def test_reason(self):
        self.c['rationale']='';self.assertRaises(ValueError,adjudicate,[self.p],[self.c])
    def test_no_claims(self):
        r=summarize_cells(self.cells,[self.p],[]);self.assertEqual(r[0]['reviewCoveragePercent'],0);self.assertIsNone(r[2]['reviewCoveragePercent']);self.assertTrue(all(x['healthScore'] is None for x in r))
    def test_progress(self):
        r=summarize_cells(self.cells,[self.p],adjudicate([self.p],[self.c]));self.assertEqual(r[0]['reviewCoveragePercent'],100);self.assertIsNone(r[0]['redundancyScore']);self.assertEqual(r[0]['qualification'],'NOT_QUALIFIED')
    def test_group_mismatch(self):
        self.cells['a']['evidence']['groups']=[];self.assertRaises(ValueError,summarize_cells,self.cells,[self.p],[])
    def test_determinism(self):
        self.assertEqual(adjudicate([self.p],[self.c]),adjudicate([self.p],[copy.deepcopy(self.c)]))

if __name__=='__main__':unittest.main(verbosity=2)
