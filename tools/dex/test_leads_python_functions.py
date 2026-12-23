"""Exact written Python function hints are not behavioral equivalence."""
from types import SimpleNamespace
import unittest

from leads import python_overlap_hints


class PythonOverlapHints(unittest.TestCase):
    def test_distinguishes_matching_definitions_from_distinct_contracts(self):
        snap = SimpleNamespace(text={
            'a.py': 'VALUE = 1\ndef shared(): return VALUE\ndef normalize(v): return v\n'
                    'def ambiguous(): pass\ndef ambiguous(): return 1\n',
            'b.py': 'VALUE = 2\ndef shared():\n    return VALUE\ndef normalize(v): return str(v)\n'
                    'def ambiguous(): return 1\n',
        })
        hints = python_overlap_hints(snap, ['a.py', 'b.py'])
        self.assertEqual(hints['basis'], 'WRITTEN_FUNCTION_AST_ONLY')
        self.assertFalse(hints['behavioralEquivalenceEstablished'])
        self.assertEqual((hints['identicalCount'], hints['differentCount']), (1, 1))
        self.assertEqual([(row['name'], row['state']) for row in hints['functions']],
                         [('shared', 'IDENTICAL_WRITTEN_AST'), ('normalize', 'DIFFERENT_WRITTEN_AST')])
        self.assertEqual(hints['functions'][0]['lines'], {'a.py': 2, 'b.py': 2})
        self.assertIsNone(python_overlap_hints(snap, ['a.py', 'other.js']))


    def test_identical_locked_wrapper_reports_distinct_written_callee(self):
        wrapper = 'def get_status():\n    with LOCK:\n        return _status()\n'
        snap = SimpleNamespace(text={
            'a.py': 'def _status(): return 1\n' + wrapper,
            'b.py': 'def _status(): return 2\n' + wrapper,
        })
        def review():
            hints = python_overlap_hints(snap, ['a.py', 'b.py'])
            self.assertFalse(hints['behavioralEquivalenceEstablished'])
            return next(row for row in hints['functions'] if row['name'] == 'get_status')
        row = review()
        self.assertEqual(row['state'], 'IDENTICAL_WRITTEN_AST')
        self.assertEqual(row['differingWrittenCallees'], [
            dict(name='_status', lines={'a.py': 1, 'b.py': 1}, basis='WRITTEN_CALL_ONLY')])
        snap.text['b.py'] = 'def _status(): return 1\n' + wrapper
        self.assertNotIn('differingWrittenCallees', review())
        snap.text['b.py'] = 'def _status(): return 2\n_status = alternate\n' + wrapper
        self.assertNotIn('differingWrittenCallees', review())
