"""Regression controls for bounded Python assertion provenance."""
import unittest


class WrittenProvenanceBoundaries(unittest.TestCase):
    def test_finally_does_not_inherit_only_normal_path_provenance(self):
        import ast
        from python_assertion_bindings import written_bindings

        source = ('import unittest\nfrom owner import decode\nfrom builtins import KeyError as Missing\n'
                  'class Cases(unittest.TestCase):\n    def test_case(self):\n')
        def observe(*lines):
            text = source + ''.join('        ' + line + '\n' for line in lines)
            return written_bindings(ast.parse(text), {'Cases.test_case'}, 'owner')

        guard = '    self.assertRaises(problem, decode)'
        self.assertFalse(observe('problem = Exception', 'try:', '    may_raise()',
                                 '    problem = Missing', 'finally:', guard)[1])
        self.assertFalse(observe('try:', '    value = decode()', 'finally:', '    self.assertEqual(value, 1)')[0])
        self.assertEqual([n.lineno for n in observe('try:', '    return', 'finally:', '    problem = Missing', guard)[1]], [10])

    def test_tuple_binding_uses_the_same_dynamic_execution_fence(self):
        from flow_evidence import written_target_assertions

        head = ('import unittest\nfrom owner import decode\n'
                'class Cases(unittest.TestCase):\n    def test_case(self):\n'
                '        alias = decode\n')
        def observe(rhs, selected='left'):
            text = head + f'        left, right = {rhs}\n        self.assertEqual({selected}, 1)\n'
            return written_target_assertions(b'def decode(): ...\n', text.encode(), 'owner')

        row, = observe('alias(1), 2')
        self.assertEqual(row[1], 'decode')
        for dynamic in ("exec('pass')", "eval('1')"):
            with self.subTest(dynamic=dynamic):
                self.assertFalse(observe('alias(1), '+dynamic))
                self.assertFalse(observe(dynamic+', alias(1)', 'right'))


class StatementWindowProvenance(unittest.TestCase):
    BODY = ('first = select(row, values[index])\n'
            'second = choose(first, row, mode=True)\n'
            'store.update(second, kind="alpha")\n'
            'check(second, right[index], strict=True)\n')

    def observed(self, source):
        from advisory_source import SourceInventory
        from snapshot import Entry
        inventory=SourceInventory(None)
        inventory.observe('cell',Entry('unit.py','100644','blob','a'*40,len(source)),None,source,[])
        return inventory.cells['cell']

    def test_repeated_python_windows_preserve_lanes_membership_and_count_boundaries(self):
        from assessment import statement_window_index
        import textwrap
        cells={k:dict(id=k,path=k+'.py',revision=k*40,category='test-candidate' if k=='d' else 'source-candidate')
               for k in 'abcd'}
        source={k:self.observed('def fn_'+k+'():\n'+textwrap.indent(self.BODY,'    ')) for k in cells}
        index=statement_window_index(cells,source,limit=1)
        self.assertEqual(index,statement_window_index(cells,dict(reversed(list(source.items()))),limit=1))
        for k in cells:
            result=index[k+'.py',k*40]
            self.assertEqual(result['eligible'],2)
            self.assertEqual(result['semanticEquivalence'],'UNKNOWN')
            if k=='d':
                self.assertEqual(result['withPeer'],0)
                continue
            self.assertEqual((result['withPeer'],result['examplesOmitted']),(2,1))
            pair,=result['examples']
            self.assertEqual(pair['otherCells'],2)
            self.assertNotEqual(pair['peer']['id'],k)
            self.assertEqual(pair['site']['fingerprint'],pair['peer']['site']['fingerprint'])
            self.assertEqual(pair['peer']['revision'],cells[pair['peer']['id']]['revision'])

    def test_window_provenance_excludes_false_neighbors_and_ambiguous_inputs(self):
        first,second,third,fourth=self.BODY.splitlines()
        for source in (f'{first}\nif flag:\n {second}\n {third}\n{fourth}',
                       f'{first}\n{second}\npass\n{third}\n{fourth}',
                       'a=1\nb=2\nc=3'):
            self.assertEqual(self.observed(source)['pythonStatementWindows'],[])
        for invalid in ('broken =',self.BODY+'return bad'):
            self.assertNotIn('pythonStatementWindows',self.observed(invalid))
        def keys(code):
            return {r['fingerprint'] for r in self.observed(code)['pythonStatementWindows']}
        expected=keys(self.BODY)
        self.assertEqual(keys('# comment\n'+self.BODY),expected)
        for changed in (self.BODY.replace('alpha','beta'),self.BODY.replace('choose','select'),
                        self.BODY.replace('True','False',1)):
            self.assertFalse(keys(changed)&expected)
