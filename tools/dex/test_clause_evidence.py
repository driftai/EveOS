"""Synthetic adversarial checks for the evidence merger."""
import copy
import unittest
from clause_evidence import group_reconstruction, exact_reconstruction, indexed, reconcile, canonical, sha


def fixture():
    a=[]; b=[]; c=[]
    for i in ('a','b','c'):
        common=dict(id=i,path=i+'.js',revision='rev'+i,mode='100644',category='source-candidate',qualification='NOT_QUALIFIED')
        a.append(dict(**common,evidenceFingerprint='a',clauses={'dup-code':{'score':None}},reviewFlags=[]))
        base=dict(**common,partition='source',freshnessScore=None,redundancyScore=None,outdatedScore=None)
        b.append(dict(**base,evidenceFingerprint='b',exactObjectState='MEASURED',exactObjectPeer=False,pythonState='NOT_APPLICABLE',eligiblePythonDefinitions=0,matchedPythonDefinitions=0,structuralOverlapPercent=None,units=[]))
        c.append(dict(**base,evidenceFingerprint='c',jsState='MEASURED',eligibleJSDefinitions=1,matchedJSDefinitions=int(i!='c'),jsStructuralOverlapPercent=100.0 if i!='c' else 0.0,units=[dict(ordinal=0,fingerprint='same' if i!='c' else 'different')]))
    group=dict(kind='javascript-exact-ast-candidate',partition='source',key='same',members=[dict(id=i,ordinal=0) for i in ('a','b')])
    s=[dict(commit='commit',tree='tree',records=3,evidenceFingerprint=i) for i in ('a','b','c')]
    ar=[{'observations.jsonl':canonical(a)},{'measurements.jsonl':canonical(b),'clone-groups.json':canonical([])},{'js-clone-groups.json':canonical([group])}]
    for j in (1,2):s[j].update(priorEvidenceFingerprint=s[j-1]['evidenceFingerprint'],inputHashes={k:sha(v) for k,v in ar[j-1].items()})
    return a,b,c,s,ar


class Tests(unittest.TestCase):
    def test_valid(self):
        r,g,q,s=reconcile(*fixture());self.assertEqual(len(r),3);self.assertEqual(len(g),1);self.assertEqual(len(q['structural-priority-review']),2);self.assertIsNone(s['healthScore'])
    def test_no_match_not_healthy(self):
        r,*_=reconcile(*fixture());self.assertEqual(r[2]['duplicationObservation']['priority'],'NO_MATCH_DETECTED');self.assertIsNone(r[2]['clauses']['dup-code']['score'])
    def test_deterministic(self):self.assertEqual(reconcile(*fixture()),reconcile(*fixture()))
    def test_stale(self):
        f=fixture();f[2][0]['evidenceFingerprint']='stale'
        with self.assertRaises(ValueError):reconcile(*f)
    def test_revision(self):
        f=fixture();f[2][0]['revision']='wrong'
        with self.assertRaises(ValueError):reconcile(*f)
    def test_duplicate_id(self):
        f=fixture();f[2][1]['id']='a'
        with self.assertRaises(ValueError):reconcile(*f)
    def test_partition(self):
        f=fixture();f[2][0]['partition']='test'
        with self.assertRaises(ValueError):reconcile(*f)
    def test_forged_score(self):
        f=fixture();f[2][0]['jsStructuralOverlapPercent']=99
        with self.assertRaises(ValueError):reconcile(*f)
    def test_forged_health(self):
        f=fixture();f[2][0]['redundancyScore']=100
        with self.assertRaises(ValueError):reconcile(*f)
    def test_duplicate_unit(self):
        f=fixture();f[2][0]['units']*=2
        with self.assertRaises(ValueError):reconcile(*f)
    def test_group_tamper(self):
        f=fixture();f[4][2]['js-clone-groups.json']=canonical([])
        with self.assertRaises(ValueError):reconcile(*f)
    def test_chain_tamper(self):
        f=fixture();f[4][0]['observations.jsonl']=b'wrong'
        with self.assertRaises(ValueError):reconcile(*f)
    def test_exact_tamper(self):
        f=fixture();f[1][0]['exactObjectPeer']=True
        with self.assertRaises(ValueError):reconcile(*f)
    def test_source_test_separate(self):
        f=fixture();rows={r['id']:r for r in f[2]};rows['b']['partition']='test'
        for r in rows.values():r['matchedJSDefinitions']=0;r['jsStructuralOverlapPercent']=0.0
        g,_=group_reconstruction(rows,'javascript-exact-ast-candidate','eligibleJSDefinitions','matchedJSDefinitions','jsStructuralOverlapPercent','jsState');self.assertEqual(g,[])
    def test_same_cell_not_clone(self):
        f=fixture();r=f[2][0];r['units']+=[dict(ordinal=1,fingerprint='same')];r['eligibleJSDefinitions']=2;r['matchedJSDefinitions']=0;r['jsStructuralOverlapPercent']=0.0
        g,_=group_reconstruction({'a':r},'javascript-exact-ast-candidate','eligibleJSDefinitions','matchedJSDefinitions','jsStructuralOverlapPercent','jsState');self.assertEqual(g,[])


if __name__=='__main__':unittest.main(verbosity=2)
