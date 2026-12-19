"""Deterministic planted omissions and continuity fault tests."""
import copy
import json
from pathlib import Path
import unittest
from context_inventory import inventory_from_tree
from context_awareness import awareness_from_inventory, reconcile, validate_report

A, B, C = 'a'*40, 'b'*40, 'c'*40
SOURCE = {'commit': A, 'tree': B}
CURSOR = {**SOURCE, 'receiptSha256': 'd'*64}
DOC, TEST, SMOKE = 'docs/owner.md', 'tests/owner.test.js', 'tools/smoke/owner_smoke.py'


def asset(path, blob=A):
    return {'path': path, 'gitBlob': blob}


def inventory(*rows):
    return inventory_from_tree(b''.join(('100644 blob '+b+'\t'+p+'\0').encode() for p,b in rows), A)


class AwarenessTests(unittest.TestCase):
    def setUp(self):
        self.inv = inventory((DOC,A),(TEST,B),(SMOKE,C))
        self.input = awareness_from_inventory(self.inv)

    def run_report(self):
        return reconcile(self.inv,SOURCE,self.input,basis='reviewed')

    def test_exact_review_has_no_findings(self):
        self.assertEqual(self.run_report()['findings'], [])

    def test_planted_omission(self):
        self.input['reviewed'] = [r for r in self.input['reviewed'] if r['path'] != SMOKE]
        self.assertEqual(self.run_report()['findings'], [{'code':'UNREVIEWED_ASSET','path':SMOKE,'previousBlob':None,'currentBlob':C}])

    def test_changed_fixture_detected(self):
        self.input['reviewed'].append(asset('tools/fixtures/old.py'))
        self.inv = inventory((DOC,A),(TEST,B),(SMOKE,C),('tools/fixtures/old.py',B))
        self.assertEqual(self.run_report()['findings'][0]['code'],'CHANGED_ASSET')

    def test_removed_asset_retained(self):
        self.inv = inventory((DOC,A),(TEST,B))
        self.assertEqual(self.run_report()['findings'][0]['code'],'MISSING_ASSET')
        self.assertIn(asset(SMOKE,C),self.input['reviewed'])

    def test_stale_route(self):
        self.input.update(authority=CURSOR,routing={**CURSOR,'commit':C})
        report=self.run_report()
        self.assertEqual(report['continuity'],'MISMATCH')
        self.assertEqual(report['status'],'BLOCKED')
        self.assertEqual(report['findings'][0]['code'],'STALE_OR_MISSING_CURSOR')

    def test_missing_route(self):
        self.input['authority']=CURSOR
        self.assertEqual(self.run_report()['continuity'],'MISMATCH')

    def test_matching_route(self):
        self.input.update(authority=CURSOR,routing=CURSOR)
        self.assertEqual(self.run_report()['continuity'],'MATCH')

    def test_no_private_cursor_not_claimed_verified(self):
        self.assertEqual(self.run_report()['continuity'],'NOT_SUPPLIED')

    def claim(self, status='deferred', owner=asset(DOC)):
        return {'id':'old-work','status':status,'owner':owner,'evidenceSha256':'e'*64}

    def test_all_historical_states_preserved(self):
        for status in ('active','completed','superseded','deferred','unverified'):
            with self.subTest(status=status):
                self.input['claims']=[self.claim(status)]
                result=self.run_report()['carriedClaims'][0]
                self.assertEqual(result['status'],status)
                self.assertEqual(result['action'],'REVIEW_ONLY')
                self.assertEqual(result['qualification'],'NOT_REASSESSED')

    def test_owner_presence_not_acceptance(self):
        self.input['claims']=[self.claim('unverified')]
        self.assertEqual(self.run_report()['carriedClaims'][0]['ownerWitness'],'MATCH')
        self.assertEqual(self.run_report()['carriedClaims'][0]['status'],'unverified')

    def test_missing_owner(self):
        self.input['claims']=[self.claim(owner=asset('docs/missing.md'))]
        self.assertEqual(self.run_report()['findings'][0]['code'],'OWNER_MISSING')

    def test_changed_owner(self):
        self.input['claims']=[self.claim(owner=asset(DOC,B))]
        self.assertEqual(self.run_report()['findings'][0]['code'],'OWNER_CHANGED')

    def test_duplicate_review_rejected(self):
        self.input['reviewed'].append(self.input['reviewed'][0])
        with self.assertRaisesRegex(ValueError,'DUPLICATE_ASSET'): self.run_report()

    def test_duplicate_claim_rejected(self):
        self.input['claims']=[self.claim(),self.claim()]
        with self.assertRaisesRegex(ValueError,'CLAIM_IDENTITY'): self.run_report()

    def test_private_paths_filtered(self):
        self.inv=inventory((DOC,A),('docs/private-receipt.md',A),('tools/X/data/secret.md',B))
        result=awareness_from_inventory(self.inv)
        self.assertEqual(result['reviewed'],[asset(DOC)])
        self.assertNotIn('private',str(reconcile(self.inv,SOURCE,result,basis='reviewed')))

    def test_untrusted_review_rejected(self):
        for path in ('/docs/x.md','docs/../x.md','docs/private-receipt.md','C:/docs/x.md'):
            with self.subTest(path=path):
                self.input['reviewed']=[asset(path)]
                with self.assertRaisesRegex(ValueError,'ASSET_IDENTITY'): self.run_report()

    def test_source_mismatch_rejected(self):
        with self.assertRaisesRegex(ValueError,'SOURCE_MISMATCH'):
            reconcile(self.inv,{'commit':B,'tree':C},self.input,basis='reviewed')

    def test_report_dropped_finding_rejected(self):
        self.input['reviewed']=[]; report=self.run_report();report['findings'].pop()
        with self.assertRaisesRegex(ValueError,'REPORT_INCOMPLETE'):
            validate_report(report,self.inv,SOURCE,self.input,basis='reviewed')

    def test_report_status_promotion_rejected(self):
        self.input['claims']=[self.claim()];report=self.run_report();report['carriedClaims'][0]['status']='completed'
        with self.assertRaisesRegex(ValueError,'REPORT_INCOMPLETE'):
            validate_report(report,self.inv,SOURCE,self.input,basis='reviewed')

    def test_npm_wiring(self):
        root=Path(__file__).resolve().parents[2]
        scripts=json.loads((root/'package.json').read_bytes())['scripts']
        self.assertEqual(scripts['test:context-awareness'],'python -B tools/fixtures/test_context_awareness.py')
        self.assertEqual(scripts['smoke:context-awareness'],'python -B tools/smoke/context_awareness_smoke.py')
        chain=scripts['test:guardrails:shared'].split(' && ')
        for name in ('test:fixture-catalog','test:context-awareness','smoke:context-awareness'):
            self.assertEqual(chain.count('npm run --silent '+name),1)
        self.assertTrue((root/'tools/smoke/context_awareness_smoke.py').is_file())

    def test_receipt_test_source_not_excluded(self):
        self.inv=inventory(('tests/receipt-validation.test.js',A))
        self.assertEqual(awareness_from_inventory(self.inv)['reviewed'],[asset('tests/receipt-validation.test.js')])

    def test_deterministic_and_input_immutable(self):
        self.input['claims']=[self.claim()];prior=copy.deepcopy(self.input)
        self.assertEqual(self.run_report(),self.run_report());self.assertEqual(prior,self.input)


if __name__=='__main__':unittest.main(verbosity=2)
