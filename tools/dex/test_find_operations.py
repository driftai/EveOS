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

    def test_operation_anchor_and_semantic_query_follow_the_selected_commit(self):
        self.write(**{'old.js': 'const clampLevel = n => Math.min(1, Math.max(0,n));',
                      'peer.js': 'const adjustLevel = n => Math.min(1, Math.max(0,n));'})
        old = git(self.repo, 'rev-parse', 'HEAD').decode().strip()
        git(self.repo, 'rm', 'old.js')
        self.write(**{'replacement.js': 'const clampLevel = n => n;'})
        with self.assertRaisesRegex(ValueError, 'tracked repository-relative'):
            self.query('--like', 'old.js')
        past = self.query('--ref', old, '--like', 'old.js')
        self.assertEqual((past['commit'], past['anchor']['path']), (old, 'old.js'))
        self.assertEqual([row['path'] for row in past['rows']], ['peer.js'])
        semantic = self.query('--ref', old, '--semantic', 'clamp level')
        self.assertEqual(semantic['commit'], old)
        self.assertNotIn('replacement.js', [row['path'] for row in semantic['rows']])

    def test_missing_or_unsupported_anchor_does_not_suggest_creation(self):
        self.write(**{'nothing.js':'void 0'})
        self.assertEqual(self.query('--like','nothing.js')['verdict'], 'UNKNOWN')
        with self.assertRaises(ValueError):
            self.query('--like','missing.js')

    def test_like_reuses_written_overlap_when_no_operation_matches(self):
        body = 'def gather():\n' + ''.join(f'    value_{i} = {i}\n' for i in range(25))
        self.write(**{'base.py': body, 'peer.py': body,
                      'linked.py': 'from base import gather\n' + body,
                      'unrelated.py': 'def other():\n    return None\n'})
        doc = self.query('--like', 'base.py')
        self.assertEqual((doc['verdict'], doc['matches']), ('INVESTIGATE', 0))
        self.assertFalse(doc['semanticEquivalenceEstablished'])
        self.assertFalse(doc['measurementCredit'])
        self.assertEqual({p for row in doc['writtenOverlap']['leads'] for p in row['paths']},
                         {'base.py', 'peer.py', 'linked.py'})
        self.assertTrue(all(row['sharedWindows'] >= 8 for row in doc['writtenOverlap']['leads']))
        unlinked = self.query('--like', 'base.py', '--unlinked')
        self.assertEqual({p for row in unlinked['writtenOverlap']['leads'] for p in row['paths']},
                         {'base.py', 'peer.py'})
        negative = self.query('--like', 'unrelated.py')
        self.assertEqual(negative['verdict'], 'UNKNOWN')
        self.assertFalse(negative['writtenOverlap']['leads'])
    def test_written_overlap_keeps_retained_distinct_contract_out_of_active_leads(self):
        body = 'def gather():\n' + ''.join(f'    value_{i} = {i}\n' for i in range(25))
        self.write(**{'a.py': body, 'b.py': body, 'tests/test_contract.py': 'assert True'})
        reviewed = git(self.repo, 'rev-parse', 'HEAD').decode().strip()
        self.write(**{'tools/dex/duplicate_reviews.json': json.dumps({
            'schema': 'eveos.dex.duplicate-review-context.v1', 'reviews': [{
                'sources': ['a.py', 'b.py'], 'tests': ['tests/test_contract.py'],
                'reviewedAt': reviewed, 'disposition': 'intentional-redundancy',
                'contract': 'Separate recovery boundary requires an independent implementation.'
            }]
        })})
        doc = self.query('--like', 'a.py')
        self.assertEqual(doc['writtenOverlap']['leads'], [])
        row, = doc['writtenOverlap']['reviewed']
        self.assertEqual(row['status'], 'PREVIOUSLY_REVIEWED')
        self.assertEqual(doc['verdict'], 'UNKNOWN')
    def test_review_preserves_each_literal_key_and_separates_populations(self):
        self.write(**{'a.js':"localStorage.setItem('first', 1); localStorage.setItem('second', 2); localStorage.setItem(k, 3);",
                      'b.js':"localStorage.setItem('first', 2); localStorage.setItem('second', 1);",
                      'cleanup.js':"localStorage.removeItem('second')",
                      'read.js':"JSON.parse(localStorage.getItem('first'))",
                      'tab.js':"sessionStorage.setItem('first', 0)",
                      'tests/check.test.js':"localStorage.setItem('first', 4)"})
        doc = self.query('--like','a.js')
        self.assertEqual(doc['rows'][0]['sharedKeys'], 2)
        groups = doc['sharedWriters']
        self.assertEqual([g['writerCount'] for g in groups], [3, 2])
        self.assertFalse(any(g['ownershipEstablished'] for g in groups))
        self.assertEqual({r['path'] for r in groups[0]['writers']}, {'a.js','b.js','cleanup.js'})
        self.assertNotIn('second', json.dumps(groups))
        self.assertEqual(self.query('--like','cleanup.js')['verdict'], 'INVESTIGATE')

    def test_deprecation_requires_an_explicit_target_and_a_unique_guarded_route(self):
        legacy = """/**
 * @deprecated Use Modern.run instead
 */
Legacy.run = function (input) {
    if (window.Modern && typeof Modern.run === 'function') {
        return Modern.run(input);
    }
    return [];
};
"""
        self.write(**{'old.js':legacy,'current.js':'Modern.run = function(input){return [input]};',
                      'other.js':legacy.replace('Legacy.', 'Also.').replace('Use Modern.', 'Use Wrong.')})
        doc = self.query('--like','old.js')
        self.assertEqual(doc['verdict'], 'INVESTIGATE')
        lead, = doc['supersession']
        self.assertEqual((lead['successor']['path'], lead['fallback'], lead['annotationLine']),
                         ('current.js', 'empty-array', 2))
        self.assertFalse(lead['retirementEstablished'])
        self.assertEqual(self.query('--like','other.js')['supersession'], [])
        self.write(**{'competing.js':'Modern.run = function(input){return [input]};'})
        self.assertEqual(self.query('--like','old.js')['supersession'], [])

    def test_declared_data_move_is_separate_from_callable_supersession(self):
        self.write(**{
            'old.js': 'const Old = {};\nOld.values = []; // Deprecated: Moved to Current.values\nwindow.Old = Old;',
            'current.js': 'const Current = {}; Current.values = [1];\nwindow.Current = Current;\n'
                          'function read(){ return Current.values; }',
            'decoy.js': 'const note = "Old.values = []; // Deprecated: Moved to Current.values";',
            'ordinary.js': 'Ordinary.values = []; // @deprecated use something else',
        })
        doc = self.query('--like','old.js')
        self.assertEqual(doc['supersessionCount'], 0)
        move, = doc['declaredDataMoves']
        self.assertEqual((move['predecessor'],move['target'],move['annotationLine']),
                         ('Old.values','Current.values',2))
        self.assertEqual(move['targetNamespaceContexts'][0]['path'], 'current.js')
        self.assertEqual(move['targetContextState'], 'REFERENCE_CONTEXT_ONLY')
        self.assertEqual(move['predecessorUse']['exposure'], 'exported-namespace')
        self.assertFalse(move['retirementEstablished'] or move['targetOwnershipEstablished'])
        self.assertFalse(move['semanticEquivalenceEstablished'] or move['measurementCredit'])
        self.assertEqual(self.query('--like','decoy.js')['declaredDataMoves'], [])
        self.assertEqual(self.query('--like','ordinary.js')['declaredDataMoves'], [])
        self.write(**{'current2.js':'window.Current = Current; function read(){return Current.values;}'})
        move, = self.query('--like','old.js')['declaredDataMoves']
        self.assertEqual(move['targetNamespaceContextCount'], 2)
        self.assertEqual(move['targetContextState'], 'UNRESOLVED')
        self.write(**{'old.js':'Old.values = []; // Deprecated: Moved to Missing.values'})
        move, = self.query('--like','old.js')['declaredDataMoves']
        self.assertEqual(move['targetNamespaceContexts'], [])
        self.assertEqual(move['targetContextState'], 'UNRESOLVED')
        self.write(**{'old.js':'Old.values = [1]; // Deprecated: Moved to Current.values'})
        self.assertEqual(self.query('--like','old.js')['declaredDataMoves'], [])

    def test_unrecognized_supersession_is_not_evidence_of_absence(self):
        self.write(**{'old.js': """const Old = {};
Old.format = function (value) {
    console.warn('Old.format is deprecated. Use Current.format instead.');
    if (window.Current) { return Current.format(value); }
    return null;
};
window.Old = Old;""",
                      'current.js': 'const Current = {format(value) {return String(value);}}; window.Current = Current;'})
        doc = self.query('--like', 'old.js')
        self.assertEqual(doc['supersessionCount'], 0)
        self.assertEqual(doc['supersessionScope'], {
            'recognition': 'ANNOTATED_GUARDED_ROUTES_ONLY', 'absenceEstablished': False})
        self.assertFalse(doc['measurementCredit'])
        from find import render
        self.assertIn('0 recognized annotated guarded routes; absence not established', render('old.js', doc))
    def test_guarded_fallback_and_consumers_are_reviewed_separately(self):
        self.write(**{'old.js':"""const Legacy = {};
/**
 * @deprecated Use Current.format instead
 */
Legacy.format = function (value) {
 if (window.Current && typeof Current.format === 'function') return Current.format(value);
 return value || '';
};
window.Legacy = Legacy;""",
                      'current.js':'Current.format = function(value) {return value.trim()};',
                      'caller.js':"other.read();" * 1050 + "window.Legacy['format'](value); const alias = Legacy.format;",
                      'tests/example.test.js':'Legacy.format(v);',
                      'other.js':"// Legacy.format()\\nconst text = 'Legacy.format()';"})
        lead, = self.query('--like','old.js')['supersession']
        self.assertEqual(lead['fallbackBehavior'], 'argument-or-empty-string')
        self.assertEqual(lead['exposure'], 'exported-namespace')
        self.assertEqual(lead['consumerCount'], 2)
        self.assertEqual([x['kind'] for x in lead['consumers']], ['call','reference'])
        self.assertEqual(lead['testUseCount'], 1)
        self.assertEqual(lead['assessment'], 'ACTIVE_DELEGATION_CANDIDATE')
        self.assertFalse(lead['retirementEstablished'])
        self.write(**{'caller.js':'const alias = Legacy[dynamic];'})
        lead, = self.query('--like','old.js')['supersession']
        self.assertEqual(lead['consumerCount'], 0)
        self.assertEqual(lead['dynamicUseCount'], 1)
        self.assertEqual(lead['assessment'], 'COMPATIBILITY_REVIEW')

    def test_writer_context_needs_matching_delegate_and_storage_encoding(self):
        self.write(**{'boot.js':"""function bind() {}
window.Panel = {bind};
localStorage.setItem('wide', flag ? 'true' : 'false');
localStorage.setItem('details', flag ? '1' : '0');
localStorage.setItem('other', flag ? '1' : '0');""",
                      'ui.js':"""function install(el) {
 if (window.Panel?.bind) {window.Panel.bind(el); return;}
 el.onclick = e => { e.stopPropagation(); localStorage.setItem('wide','false'); };
}
button.addEventListener('click', event => {
 event.stopPropagation(); localStorage.setItem('details', flag ? '1' : '0');
});
localStorage.setItem('other', flag ? 'true' : 'false');"""})
        doc = self.query('--like','boot.js')
        self.assertEqual({g['coordination'] for g in doc['sharedWriters']},
                         {'GUARDED_DELEGATION_CANDIDATE','PROPAGATION_GUARD_OBSERVED','FLAG_ENCODING_DIVERGENCE'})
        self.write(**{'boot.js':"window.Other = {bind}; localStorage.setItem('wide','true')"})
        group, = self.query('--like','boot.js')['sharedWriters']
        self.assertEqual(group['coordination'], 'PROPAGATION_GUARD_OBSERVED')
        self.assertFalse(group['ownershipEstablished'])

    def test_cross_language_bounds_keep_parameter_slots_and_side_effects(self):
        self.write(**{'spotify.py':"""def volume(value, fallback):
    try:
        n = float(value)
    except ValueError:
        n = float(fallback)
    return max(0.0, min(1.0, n))
""",
                      'sink.js':'function apply(media,v){media.volume=Math.min(1,Math.max(0,Number(v)||0))}',
                      'different.py':'def cap(x): return max(0, min(100, x))',
                      'invalid.py':'def cap(x): return max(False, min(True, x))',
                      'one.html':'<script src="sink.js?v=123"></script>',
                      'two.html':'<script src="sink.js?v=123"></script>'})
        doc = self.query('--like', 'spotify.py','--unlinked')
        row, = doc['rows']
        self.assertEqual(row['path'],'sink.js')
        self.assertEqual(row['directEdges'],[])
        self.assertEqual(row['entryContexts'],['one.html','two.html'])
        pair = row['overlap'][0]
        self.assertEqual(pair['origin']['parameterSlots'],[0,1])
        self.assertEqual(pair['peer']['parameterSlots'],[1])
        self.assertEqual(pair['origin']['effect'],'return')
        self.assertEqual(pair['peer']['effect'],'member-write')
        self.assertFalse(doc['semanticEquivalenceEstablished'])

    def test_unlinked_filters_both_directions_before_limiting(self):
        self.write(**{'base.js':"require('./a.js'); const f=x=>Math.min(1,Math.max(0,x))",
                      'a.js':'const f=y=>Math.max(0,Math.min(1,y))',
                      'b.js':"require('./base.js'); const f=x=>Math.min(1,Math.max(0,x))",
                      'z.js':'const f=x=>Math.min(1,Math.max(0,x))'})
        self.assertEqual({r['path'] for r in self.query('--like','base.js')['rows'] if r['directEdges']}, {'a.js','b.js'})
        doc = self.query('--like','base.js','--limit','1','--unlinked')
        self.assertEqual([r['path'] for r in doc['rows']],['z.js'])
        self.assertEqual(doc['matches'],1)
