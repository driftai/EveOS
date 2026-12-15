"""Maintained test bodies; discovery remains in the original registered test classes."""
from producer_methods import POLICY, ProducerMethods

def test_executed_clause_evidence_pins_self_once(self):
    self.assertEqual([ProducerMethods.clause(None,dict(path=p),k,executed=True)['evidence'] for k in ('dead-code','dead-file') for p in (POLICY,'tools/dex/bulk_methods.py')],[[POLICY],['tools/dex/bulk_methods.py',POLICY]]*2)


def test_reference_renderer_preserves_unknown_documentation_accuracy(self):
    methods=ProducerMethods.__new__(ProducerMethods)
    methods.declarations={}
    methods.incoming_documents={}
    path='docs/guide.md'
    methods.documents={path:{'links':[dict(result='PASS',fragmentStatus='UNASSESSED',
                                         referenceFragmentStatus='PASS')]}}
    scope=methods.documentation(dict(path=path))
    self.assertEqual({key:row['result'] for key,row in scope['observations'].items()},
                     {'documentation-accuracy':'UNKNOWN','result':'PASS',
                      'fragmentstatus':'UNKNOWN','referencefragmentstatus':'PASS'})
    self.assertIn('tools/dex/markdown_renderer.ps1',scope['evidence'])


def test_discovery_links_do_not_decide_documentation_role(self):
    from types import SimpleNamespace
    methods=ProducerMethods.__new__(ProducerMethods)
    methods.catalogs,methods.declarations={},{}
    methods.view=SimpleNamespace(group_membership={'one':[]})
    path,guide='docs/rules.md','docs/review.md'
    row=dict(path=path,id='one',advisory={},category='document',functionalMemberships=[])
    for parents in ({guide},set()):
        methods.incoming_documents={path:parents}
        for kind in ('dead-file','categorization'):
            result=methods.clause(row,kind)
            units=result['observations']
            if parents:
                self.assertEqual(units['documentation-entry-1']['result'],'PASS')
                self.assertEqual(result['subjects']['documentation-entry-1']['path'],guide)
            else:
                self.assertNotIn('documentation-entry-1',units)
            self.assertNotIn('FAIL',[item['result'] for item in units.values()])
            role='documented-role' if kind=='dead-file' else 'functional-ownership'
            self.assertEqual(units[role]['result'],'UNKNOWN')
            if kind=='dead-file':
                self.assertEqual(result['applicability'],'undetermined')
                self.assertEqual(units['whole-clause-closure']['result'],'UNKNOWN')
