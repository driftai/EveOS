"""Deterministic catalog admission tests, independent of app or browser."""
import importlib.util,json,tempfile,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('fixture_runner',HERE/'run.py')
r=importlib.util.module_from_spec(spec);spec.loader.exec_module(r)
class CatalogTests(unittest.TestCase):
    def setUp(self):self.data,self.ids=r.catalog()
    def test_unique(self):self.assertEqual(len(self.ids),11)
    def test_browser(self):self.assertEqual(sum(x['expected'] for x in r.plan(self.data,self.ids,'browser')),117)
    def test_all(self):self.assertEqual(len(r.plan(self.data,self.ids,'all')),10)
    def test_strict_selection(self):self.assertIn('storage.selection.conditional',self.data['profiles']['all']);self.assertNotIn('storage.selection.characterize',self.data['profiles']['all'])
    def test_quick_selection(self):self.assertIn('storage.selection.conditional',self.data['profiles']['quick']);self.assertNotIn('storage.selection.characterize',self.data['profiles']['quick'])
    def test_capability(self):self.assertEqual({x['id'] for x in r.plan(self.data,self.ids,capabilities=['reload'])},{'storage.browser.store'})
    def test_dedup(self):self.assertEqual(len(r.plan(self.data,self.ids,'browser',['storage.browser.store'])),5)
    def test_unknown(self):
        with self.assertRaisesRegex(ValueError,'UNKNOWN_FIXTURE'):r.plan(self.data,self.ids,names=['unknown'])
    def test_heavy(self):
        with self.assertRaisesRegex(ValueError,'HEAVY_OPT_IN_REQUIRED'):r.execute(r.plan(self.data,self.ids,'performance'),Path('unused'),None,False)
    def test_internal_output(self):
        with self.assertRaisesRegex(ValueError,'OUTPUT_MUST_BE_EXTERNAL'):r.external_output(r.ROOT,r.ROOT/'output')
    def test_duplicate_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'catalog.json';self.data['fixtures'].append(self.data['fixtures'][0]);p.write_text(json.dumps(self.data))
            with self.assertRaisesRegex(ValueError,'DUPLICATE_FIXTURE_ID'):r.catalog(p)
    def test_existing_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError,'OUTPUT_ALREADY_EXISTS'):r.external_output(r.ROOT,Path(tmp))
if __name__=='__main__':unittest.main(verbosity=2)
