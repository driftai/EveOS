import copy
import unittest
from calibration import calibrate, canonical, continuity, fingerprint


def fixture():
    rows=[]; ledger={'tree':'tree','records':[]}; graph={'tree':'tree','nodes':[]}
    for i in ('a','b'):
        r=dict(id=i,path=i+'.py',revision='rev'+i,mode='100644',partition='source',qualification='NOT_QUALIFIED',healthScore=None,evidenceFingerprint='e'+i,
            clauses={'dead-code':dict(score=None,sites=10,unreachable=2,unknown=8,state='DIRECT_UNREACHABLE_REVIEW',scope='direct-suite-statement-sites',removableCodeConfirmed=False),
            'dead-file':dict(score=None,registeredRoles=['role'],state='REGISTERED_ROLE_RETAIN_PENDING_REVIEW'),
            'dup-code':dict(score=None,eligibleDefinitions=2,matchingDefinitions=2,state='REVIEW',exactObjectPeer=False,candidateGroups=1,redundancyConfirmed=False),
            'outdated-code':dict(score=None,state='UNASSESSED',supersessionConfirmed=False)})
        rows.append(r); ledger['records'].append(dict(id=i,path=r['path'],oid=r['revision'],mode=r['mode'],state='active'));graph['nodes'].append(dict(ledger['records'][-1]))
    p=dict(groupId='g',kind='exact',partition='source',packetFingerprint='packet',members=[dict(id=r['id'],path=r['path'],revision=r['revision'],ordinal=0,startLine=1,endLine=2) for r in rows])
    return rows,[p],'tree',ledger,graph


class Contracts(unittest.TestCase):
    def test_historical_fingerprint_keeps_ascii_escape_boundary(self):
        from workbench import canonical as workspace_canonical
        value = {'label': 'Z\u00fcrich \u00b7 \u0394 \U0001f6b2',
                 'map': {'\u00f6': None, 'a': [True, False, -2]}}
        self.assertEqual(fingerprint(value), '6d6d3aabddf0667a35696f3026644360f2a3480fba9718c743b20f8140b7f6e4')
        self.assertNotEqual(canonical(value), workspace_canonical(value))

    def test_bounds_not_health(self):
        r,q,s=calibrate(*fixture());self.assertEqual(r[0]['metrics']['directUnreachable']['reachableRange'],[0,8]);self.assertIsNone(r[0]['healthScore']);self.assertEqual(s['healthScoresIssued'],0)
    def test_overlap_not_obsolescence(self):
        r,q,s=calibrate(*fixture());self.assertEqual(len(q),1);self.assertIsNone(q[0]['direction']);self.assertFalse(q[0]['supersessionConfirmed'])
    def test_role_not_execution(self):
        self.assertFalse(calibrate(*fixture())[0][0]['metrics']['declaredRoles']['executionProven'])
    def test_duplicate(self):
        f=fixture();f[0].append(f[0][0]);self.assertRaises(ValueError,calibrate,*f)
    def test_stale_packet(self):
        f=fixture();f[1][0]['members'][0]['revision']='wrong';self.assertRaises(ValueError,calibrate,*f)
    def test_wrong_tree(self):
        f=fixture();f[3]['tree']='wrong';self.assertRaises(ValueError,calibrate,*f)
    def test_bad_counts(self):
        f=fixture();f[0][0]['clauses']['dead-code']['unknown']=9;self.assertRaises(ValueError,calibrate,*f)
    def test_injected_score(self):
        f=fixture();f[0][0]['clauses']['dup-code']['score']=100;self.assertRaises(ValueError,calibrate,*f)
    def test_unknown_not_zero(self):
        f=fixture();f[0][0]['clauses']['dead-code'].update(sites=0,unknown=0,unreachable=0,state='NOT_MEASURED');r=calibrate(*f)[0][0];self.assertIsNone(r['metrics']['directUnreachable']['reachableRange'])
    def test_claim_not_promoted(self):
        p=fixture()[1];c=[dict(groupId='g',packetFingerprint='packet',claimFingerprint='claim',disposition='RETAIN')];now=copy.deepcopy(p);now[0]['packetFingerprint']='new';r=continuity(p,c,now,{'a'})[0];self.assertTrue(r['memberRevisionAndSpanUnchanged']);self.assertFalse(r['currentClaimIssued']);self.assertTrue(r['directImpact'])
    def test_changed_span(self):
        p=fixture()[1];c=[dict(groupId='g',packetFingerprint='packet',claimFingerprint='claim',disposition='RETAIN')];now=copy.deepcopy(p);now[0]['members'][0]['endLine']=5;self.assertEqual(continuity(p,c,now)[0]['state'],'STALE_OR_MISSING')
    def test_bad_historical_packet(self):
        p=fixture()[1];c=[dict(groupId='g',packetFingerprint='wrong',claimFingerprint='claim',disposition='RETAIN')];self.assertRaises(ValueError,continuity,p,c,p)

if __name__=='__main__':unittest.main(verbosity=2)
