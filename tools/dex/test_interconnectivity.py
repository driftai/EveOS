"""Context identity, shared participation and bounded invalidation tests."""
import unittest
from unittest.mock import patch
from interconnectivity import build,context_index,context_review,summarize
from test_awareness import graph,node


def fixture():
    a,b,c,s,t=[node(i,p) for i,p in [('a','ui/a.html'),('b','ui/b.html'),('c','tools/dashboard.js'),('s','shared/state.js'),('t','tools/test.js')]]
    t['category']='test-candidate'
    return graph([a,b,c,s,t],[('a','c','js-module-candidate'),('b','c','js-module-candidate'),('c','s','js-module-candidate'),('t','s','test-reference-candidate')])


class ContextTests(unittest.TestCase):
    def test_fixture_mounts_are_separate_from_functional_membership(self):
        from interconnectivity import attach_fixture_participation
        v=build(fixture())
        rows=[dict(path='tools/test.js'),dict(path='shared/state.js')]
        evidence=dict(state='EXACT_DECLARED_BROWSER_MOUNTS',contexts=[
            dict(id='fixture:storage.one',declaredLaneCapabilities=['indexeddb'],
                 mounts=[dict(path='tools/test.js',role='probe',route='/probe.js')]),
            dict(id='fixture:storage.two',declaredLaneCapabilities=['reload'],
                 mounts=[dict(path='tools/test.js',role='probe',route='/probe.js')])])
        attach_fixture_participation(v,rows,evidence)
        self.assertFalse(context_index(v)[1]['t'])
        self.assertEqual([r['context'] for r in rows[0]['registeredFixtureContexts']],
                         ['fixture:storage.one','fixture:storage.two'])
        self.assertTrue(all(set(r)=={'context','role','route'} for r in rows[0]['registeredFixtureContexts']))
        self.assertNotIn('registeredFixtureContexts',rows[1])

    def test_shared_cell(self):
        _,bycell,_,_=context_index(build(fixture()));self.assertEqual(bycell['s'],{'entry:a','entry:b','entry:c'})
    def test_global_call_membership_and_invalidation(self):
        g=fixture();g['edges'][2]['kind']='global-function-call-candidate'
        v=build(g);self.assertEqual(context_index(v)[1]['s'],{'entry:a','entry:b','entry:c'})
        self.assertEqual(set(context_review(v,v,{'s'})['reviewContexts']),{'entry:a','entry:b','entry:c'})
    def test_nested_dashboard(self):
        _,_,_,parents=context_index(build(fixture()));self.assertEqual(parents['entry:c'],{'entry:a','entry:b'})
    def test_no_duplicate_global_identity(self):
        v=build(fixture());self.assertEqual(summarize(v)['functionalMultiMembershipCells'],2)
    def test_physical_not_functional(self):
        _,bycell,_,_=context_index(build(fixture()));self.assertFalse(bycell['t']);self.assertNotIn('scope:shared',bycell['s'])
    def test_invalidation_all_contexts(self):
        v=build(fixture());r=context_review(v,v,{'s'});self.assertEqual(set(r['reviewContexts']),{'entry:a','entry:b','entry:c'})
    def test_no_change(self):
        v=build(fixture());self.assertEqual(context_review(v,v,set())['reviewContexts'],[])
    def test_detachment(self):
        g=fixture();old=build(g);g['edges']=[e for e in g['edges'] if e['source']!='a'];new=build(g)
        r=context_review(old,new,set());self.assertIn('entry:a',r['reviewContexts']);self.assertIn('entry:b',context_index(new)[1]['s'])
    def test_nested_declared(self):
        v=build(fixture(),declarations=[('declared:workspace',['a']),('declared:media',['b'])],parent_links=[('declared:workspace','entry:c'),('declared:media','entry:c')]);r=context_review(v,v,{'c'});self.assertTrue({'declared:workspace','declared:media'}<=set(r['reviewContexts']))
    def test_inherited_membership(self):
        v=build(fixture(),declarations=[('declared:outer',['t'])],parent_links=[('declared:outer','entry:c')]);self.assertIn('declared:outer',context_index(v)[1]['s']);self.assertNotIn('declared:outer',context_index(v,inherited=False)[1]['s'])
    def test_declared_cycle(self):
        v=build(fixture(),declarations=[('declared:x',['t']),('declared:y',['s'])],parent_links=[('declared:x','declared:y'),('declared:y','declared:x')]);self.assertTrue({'declared:x','declared:y'}<=context_index(v)[1]['s']);self.assertTrue({'declared:x','declared:y'}<=context_index(v)[1]['t'])
    def test_cycle(self):
        g=fixture();g['edges'].append(dict(source='c',target='a',kind='js-module-candidate'));v=build(g);r=context_review(v,v,{'s'});self.assertEqual(len(r['reviewContexts']),3)
    def test_no_dangling_declaration(self):
        with self.assertRaises(ValueError):build(fixture(),declarations=[('declared:x',['missing'])])
    def test_budget_fail_closed(self):
        with patch('interconnectivity.MAX_MEMBERSHIPS',1):
            with self.assertRaises(ValueError):build(fixture())
    def test_repeatable(self):
        self.assertEqual(build(fixture()),build(fixture()))
    def test_rename_keeps_entry_identity(self):
        g=fixture();old=build(g);g['nodes'][0]['path']='ui/renamed.html';new=build(g);self.assertIn('entry:a',context_index(new)[0]);self.assertIn('entry:a',context_review(old,new,{'a'})['reviewContexts'])
    def test_membership_change_not_retirement(self):
        g=fixture();old=build(g);g['edges']=[e for e in g['edges'] if e['source']!='b'];new=build(g);self.assertIn('s',context_review(old,new,set())['reviewCellCandidates']);self.assertIn('entry:a',context_index(new)[1]['s'])


if __name__=='__main__':unittest.main(verbosity=2)
