"""Check exact retained execution references through the native bulk owner."""
from contextlib import closing
import json
import unittest

from cell_review import canonical, sha
from registry import connect_readonly
import test_bulk_assessment as fixtures


class BulkRetainedExecutionTest(unittest.TestCase):
    prepare_bulk_fixture = fixtures.BulkAssessmentTest.prepare_bulk_fixture
    run_bulk = fixtures.BulkAssessmentTest.run_bulk

    def test_bulk_projects_exact_retained_execution_inputs(self):
        self.prepare_bulk_fixture()
        rowsfile = self.scorecard/'cell-scorecard.jsonl'
        rows = [json.loads(line) for line in rowsfile.read_bytes().splitlines()]
        item = rows[1]['advisory']
        item['populations']['native-qualification-contract'] = {'beneficial':1}
        binding = dict(sha256='1'*64, profile='affected',
                       fixtureLogEvidence=dict(state='MATCHED_SEALED_GATE_LOG'))
        contract = dict(fixture='smoke', revision=rows[1]['revision'],
                        dependenciesSha256='2'*64, evidenceKind='VALIDATED_FIXTURE_CONTRACT',
                        qualificationReports=[binding])
        item['nativeContracts']=[contract]
        summaryfile = self.scorecard/'summary.json'
        summary = json.loads(summaryfile.read_bytes())
        summary['advisory']['nativeQualification']=dict(reports=[dict(sha256='1'*64,profile='affected')])

        def repin():
            raw = b''.join(canonical(row) for row in rows)
            rowsfile.write_bytes(raw)
            summary['artifactHashes']['cell-scorecard.jsonl']=summary['cellRowsSha256']=sha(raw)
            raw = canonical(summary)
            summaryfile.write_bytes(raw)
            self.score_pin = sha(raw)

        for source,key,wrong in ((binding,'sha256','3'*64),(binding,'profile','release'),
                                 (contract,'revision','4'*40),(item,'executionReceipts',['5'*64])):
            old = source[key]
            source[key]=wrong
            repin()
            with self.assertRaisesRegex(ValueError,'differs from its scorecard evidence'):
                self.run_bulk(batch_size=3)
            self.assertFalse(self.output.exists())
            source[key]=old
        repin()
        report=self.run_bulk(batch_size=3)
        self.assertEqual(report['wholeClauseDecisionsAdded'],0)
        with closing(connect_readonly(self.output)) as db:
            retained = {kind:json.loads(body)['retainedExecutionReference'] for kind,body in db.execute(
                "SELECT clause,body FROM bulk_clause_evidence JOIN bulk_witnesses ON digest=witness_sha256 "
                "WHERE cell='b' AND clause IN ('dead-code','test-vitality')")}
        self.assertEqual(retained['dead-code']['runtimeReceiptSha256'],['f'*64])
        self.assertEqual(retained['test-vitality']['nativeFixtureContracts'][0]['qualificationReports'],[binding])
        self.assertTrue(all(ref['wholeClauseCarried'] is False for ref in retained.values()))
