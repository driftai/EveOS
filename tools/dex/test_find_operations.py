"""Behavioral leads from the same committed checkout used by dex find."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import dex
from snapshot import git


@unittest.skipUnless(os.environ.get('DEX_TEST_PARSER'), 'requires pinned Acorn')
class OperationSearch(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        git(self.repo, 'init', '-q')
        git(self.repo, 'config', 'core.autocrlf', 'false')

    def write(self, **files):
        for name, source in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source, encoding='utf8')
        git(self.repo, 'add', '.')
        git(self.repo, '-c', 'user.name=Test', '-c', 'user.email=test@example.org',
            '-c', 'commit.gpgsign=false', 'commit', '-qm', 'fixture')

    def query(self, *args):
        out = io.StringIO()
        argv = ['dex.py', 'find', '--repo', str(self.repo), '--no-log', '--json', *args]
        with patch.object(sys, 'argv', argv), redirect_stdout(out):
            dex.main()
        return json.loads(out.getvalue())

    def test_bounds_and_fallback_are_distinct_from_semantic_equivalence(self):
        self.write(**{'a.js':'const low = x => Math.min(1, Math.max(0, Number(x) || 0))',
                      'b.js':'function safe(volume) { return Math.max(Math.min(volume ?? 1, 1), 0); }',
                      'rate.js':'const cap=x=>Math.min(4,Math.max(0.25,x))',
                      'wrong.js':'function x(t){return Math.max(1, Math.min(0, t))}',
                      'tests/demo.test.js':'function t(v){return Math.max(0,Math.min(1,v))}',
                      'bad.js':'function bad( { Math.min(1,Math.max(0,x))'})
        (self.repo/'b.js').write_text('void 0;')
        doc = self.query('--like', 'a.js')
        self.assertEqual([r['path'] for r in doc['rows']], ['b.js'])
        pair = doc['rows'][0]['overlap'][0]
        self.assertEqual(pair['operation'], 'numeric-clamp')
        self.assertNotEqual(pair['origin']['input'], pair['peer']['input'])
        self.assertEqual(pair['peer']['bounds'], [0,1])
        self.assertFalse(doc['semanticEquivalenceEstablished'])
        self.assertEqual(doc['verdict'], 'INVESTIGATE')
        self.assertEqual(doc['operationCoverage']['unavailable'], 1)

    def test_same_parameter_flow_across_renames_retains_properties_and_parameter_order(self):
        self.write(**{'base.js':'function scale(row, m) {return Math.round(row.price * m + 1);}',
                      'renamed.js':'const convert = (item, factor) => Math.round(item.price * factor + 1);',
                      'other.js':'const convert = (item, factor) => Math.round(item.cost * factor + 1);',
                      'swapped.js':'const convert = (factor, item) => Math.round(item.price * factor + 1);',
                      'capture.js':'const convert = (a,b) => () => Math.round(a.price*b+1);'})
        doc = self.query('--like', 'base.js')
        self.assertEqual([r['path'] for r in doc['rows']], ['renamed.js'])
        self.assertEqual(doc['rows'][0]['overlap'][0]['operation'], 'parameterized-return')

    def test_storage_direction_receiver_and_query(self):
        self.write(**{'lib.js':"const loadMap = key => JSON.parse(window.localStorage.getItem(key) || '{}')",
                      'named.js':"const a=JSON.parse(localStorage.getItem('private-key'))",
                      'save.js':"localStorage.setItem('private-key', JSON.stringify(value))",
                      'tab.js':"JSON.parse(sessionStorage.getItem('private-key'))",
                      'text.js':"// JSON.parse(localStorage.getItem('private-key'))"})
        doc = self.query('--like', 'lib.js')
        self.assertEqual([r['path'] for r in doc['rows']], ['named.js'])
        self.assertNotIn('private-key', json.dumps(doc))
        search = self.query('read JSON localStorage', '--semantic')
        self.assertEqual({r['path'] for r in search['rows'][:2]}, {'named.js','lib.js'})
        self.assertEqual(search['rows'][0]['operations'][0]['operation'], 'read-json')
        self.assertEqual(search['rows'][0]['operations'][0]['line'], 1)
        self.assertNotIn('private-key', json.dumps(search))

    def test_missing_or_unsupported_anchor_does_not_suggest_creation(self):
        self.write(**{'nothing.js':'void 0'})
        self.assertEqual(self.query('--like','nothing.js')['verdict'], 'UNKNOWN')
        with self.assertRaises(ValueError):
            self.query('--like','missing.js')
