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

    def test_nested_unittest_receiver_is_not_outer_assertion_rebinding(self):
        from flow_evidence import written_target_assertions
        from relationships import explicit_unittest_methods

        base = ('import unittest\nfrom owner import decode\n'
                'class Cases(unittest.TestCase):\n    def test_case(self):\n')
        nested = ('        class Inner(unittest.TestCase):\n'
                  '            def test_case(self):\n                self.assertEqual(4, 4)\n')
        check = '        self.assertEqual(decode(), 1)\n'
        def observe(body):
            return written_target_assertions(b'def decode(): ...\n', (base+body).encode(), 'owner')

        result, = observe(nested+check)
        self.assertEqual(result[:4], ('Cases.test_case','decode',8,'assertEqual'))
        self.assertEqual(explicit_unittest_methods((base+nested+check).encode()), (('Cases','test_case',4),))
        for change in ('        self = other\n',
                       '        def replace():\n            nonlocal self\n            self = other\n',
                       '        def replace(value=(self := other)):\n            pass\n'):
            self.assertFalse(observe(nested+change+check))
        self.assertFalse(observe(nested.replace('self.assertEqual(4, 4)', 'self.assertEqual(decode(), 1)')))

    def test_written_dependency_slice_rejects_rebinding(self):
        import ast
        from cell_review import sha
        from flow_evidence import pinned_literal_function

        source = "PIN='owner'\ndef inputs():\n    return PIN\n"
        pin = sha(ast.dump(ast.parse(source).body[1], include_attributes=False).encode())

        def observe(suffix=''):
            return pinned_literal_function(source+suffix, 'inputs', ('PIN',), pin)

        self.assertEqual(observe(), (pin, {'PIN':'owner'}))
        self.assertEqual(observe("getattr(module,'unrelated',None)\n"), (pin, {'PIN':'owner'}))
        for changed in (
            "PIN='alias'\n", "module.PIN='alias'\n", "from builtins import setattr as replace\n",
            "def inputs():\n    return PIN\n", "module.__setattr__\n", "module.__delattr__\n",
            "module.__getattribute__\n", "getattr(module,'PIN')\n", "getattr(*items,'unrelated')\n",
            "getattr(module,'unrelated',*items)\n",
            "from helpers import inspect_owner as getattr\ngetattr(module,'unrelated')\n",
        ):
            with self.subTest(change=changed):
                self.assertIsNone(observe(changed))
