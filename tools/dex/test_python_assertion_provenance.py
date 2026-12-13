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
