"""Independent negative controls for admission scope and evidence aggregation."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
import uuid

from cell_review import SCHEMA, assess, sha, trusted_review, measure, write_assessment_readback
from ledger import seed
from snapshot import Entry


def sample(ident, path, oid, *, passed, failed=0, unknown=0, criticality='normal'):
    return dict(id=ident,path=path,mode='100644',revision=oid,criticality=criticality,
                clauses=[{'kind':'test-vitality','unit':'negative-control','pass':passed,
                          'fail':failed,'unknown':unknown,'witness':'test.log'}])


class ReviewContract(unittest.TestCase):
    def setUp(self):
        self.entries=[Entry('a.js','100644','blob','1'*40,1), Entry('b.js','100644','blob','2'*40,1)]
        self.ids={e.path:str(uuid.uuid4()) for e in self.entries}
        self.ledger=seed('a'*40,'b'*40,self.entries,self.ids)
        self.review=dict(schema=SCHEMA,commit='a'*40,tree='b'*40,witnesses={'test.log':sha(b'proof')},
                         cells=[sample(self.ids['a.js'],'a.js','1'*40,passed=3,unknown=1,criticality='critical'),
                                sample(self.ids['b.js'],'b.js','2'*40,passed=0,failed=1)])
    def test_bounds_are_distinct_from_observed_rate(self):
        rows, report=assess(self.entries,self.ledger,self.review,'fixture')
        measured=next(r for r in rows if r['path']=='a.js')['assessments']['test-vitality']
        self.assertEqual((measured['observedPercent'],measured['coveragePercent']), (100,75))
        self.assertEqual((measured['lowerPercent'],measured['upperPercent']), (75,100))
        self.assertEqual(report['heldCells'],2)
        self.assertEqual(report['unreviewedCriticalCells'],1)
        group=report['aggregates'][0]
        self.assertEqual(group['denominatorWeightedRange'],[60,80])
        self.assertEqual(group['equalCellWeightRange'],[37.5,50])

    def test_categorization_and_other_omissions_hold(self):
        rows,_=assess(self.entries,self.ledger,{**self.review,'cells':[]},'fixture')
        self.assertTrue(all(r['admission']=='HELD' and r['states']['categorization']=='UNREVIEWED' for r in rows))

    def test_changed_revision_and_unknown_witness_rejected(self):
        for field,new in [('revision','3'*40),('id',str(uuid.uuid4()))]:
            changed=copy.deepcopy(self.review)
            changed['cells'][0][field]=new
            with self.assertRaises(ValueError):
                assess(self.entries,self.ledger,changed,'fixture')
        altered=copy.deepcopy(self.review)
        altered['cells'][0]['clauses'][0]['witness']='missing.log'
        with self.assertRaisesRegex(ValueError,'missing independent witness'):
            assess(self.entries,self.ledger,altered,'fixture')

    def test_compact_readback_keeps_full_authority_summary_and_exact_rows(self):
        rows, report = assess(self.entries, self.ledger, self.review, 'fixture')
        ident = self.ids['a.js']
        with tempfile.TemporaryDirectory(prefix='dex-cell-readback-') as tmp:
            root = Path(tmp)
            write_assessment_readback(root, rows, report, declared_ids={ident})
            raw = (root/'reviewed-scoped-cells.jsonl').read_bytes()
            self.assertEqual(json.loads(raw), next(row for row in rows if row['id']==ident))
            self.assertEqual(report['heldCells'], 2)
            self.assertEqual(report['artifactScope']['omittedUnclaimedRows'], 1)
            self.assertEqual(report['artifactHashes'], {'reviewed-scoped-cells.jsonl':sha(raw)})
            self.assertFalse((root/'reviewed-cells.jsonl').exists())

    def test_no_empty_or_boolean_coverage(self):
        clause=self.review['cells'][0]['clauses'][0]
        for changes in [{'pass':True},{'pass':0,'unknown':0},{'fail':-1}]:
            with self.assertRaises(ValueError):
                measure({**clause,**changes})

    def test_exact_review_and_artifact_binding(self):
        with tempfile.TemporaryDirectory(prefix='dex-cell-review-') as directory:
            root=Path(directory).resolve()
            raw=json.dumps(self.review).encode()
            (root/'review.json').write_bytes(raw)
            (root/'test.log').write_bytes(b'proof')
            self.assertEqual(trusted_review(root,sha(raw)),self.review)
            with self.assertRaisesRegex(ValueError,'review digest mismatch'):
                trusted_review(root,'0'*64)
            (root/'test.log').write_bytes(b'tamper')
            with self.assertRaisesRegex(ValueError,'witness hash mismatch'):
                trusted_review(root,sha(raw))


if __name__=='__main__':
    unittest.main()
