"""Distinguish literal unittest discovery strings from actual lane registration."""
import json
import unittest
from collections import defaultdict
from types import SimpleNamespace

from analyzer_lanes import lane_coverage, native_unittest_discovery, test_runner


class LaneDiscovery(unittest.TestCase):
    def test_shared_test_imports_supply_support_role_without_reclassifying_test(self):
        from advisory_search import role, shared_test_support
        helper = dict(path='tools/smoke/browser-helper.js', category='test-candidate', advisory={})
        view = SimpleNamespace(rows={'helper': helper, 'a': dict(category='test-candidate'),
                                     'b': dict(category='test-candidate')},
                               incoming={'helper': [dict(source='a', kind='js-module-candidate'),
                                                    dict(source='b', kind='js-module-candidate')]})
        self.assertTrue(shared_test_support(view,'helper'))
        label, evidence = role(helper, {}, [dict(name='launch')], {'symbol'}, incoming=True,
                               shared_support=shared_test_support(view,'helper'))
        self.assertEqual(label, 'owner-candidate')
        self.assertIn('multiple-written-test-imports-no-direct-registration', evidence)
        self.assertEqual(helper['category'], 'test-candidate')
        for path, commands in [('tools/smoke/browser_smoke.js', []),
                               ('tools/smoke/browser-helper.js', ['smoke:browser'])]:
            helper.update(path=path, advisory=dict(commands=commands))
            self.assertFalse(shared_test_support(view,'helper'))
        helper.update(path='tools/smoke/browser-helper.js', advisory={})
        view.incoming['helper'][1]['kind'] = 'literal-reference-candidate'
        self.assertFalse(shared_test_support(view,'helper'))
        view.incoming['helper'][1] = dict(source='a', kind='js-module-candidate')
        self.assertFalse(shared_test_support(view,'helper'))

    def test_committed_named_gate_discovery_is_candidate_not_affected_selection(self):
        prefix = 'tools/qualification/'
        runner = prefix + 'eveos_named_unittest.py'
        execution = prefix + 'eveos_timed_qualification_execution.py'
        selector = prefix + 'eveos_affected_selection.py'
        texts = {
            runner: "DISCOVERY = ('discover', '-s', 'tools/dex', '-q')\n"
                    "LOGICAL_ARGV = ('python', '-B', '-m', 'tools.qualification.eveos_named_unittest', *DISCOVERY)\n"
                    "def main(): unittest.main(module=None)\n",
            execution: "from eveos_named_unittest import LOGICAL_ARGV\n"
                       "ROOT = Path(__file__).resolve().parents[2]\n"
                       "DEX_DISCOVERY_ARGS = LOGICAL_ARGV[1:]\n"
                       "def run_gate(argv): subprocess.Popen(argv, cwd=ROOT)\n",
            selector: "from eveos_timed_qualification_execution import DEX_DISCOVERY_ARGS\n"
                      "def build_affected_plan(): gate('dex-contracts', [sys.executable, *DEX_DISCOVERY_ARGS])\n",
            'tools/dex/test_live.py': '',
            'tools/dex/test_extra.py': '',
            'tools/dex/test-invalid.py': '',
            'tools/dex/ordinary.py': '',
            'tools/dex/sub/test_missing_package.py': '',
            'tools/dex/pkg/__init__.py': '',
            'tools/dex/pkg/test_nested.py': '',
            'other/test_outside.py': '',
        }
        classes = {p: ('fixture', 'test-candidate' if '/test_' in p else 'source-candidate') for p in texts}
        snap = SimpleNamespace(by_path=texts, text=texts, classes=classes)
        expected = {'tools/dex/test_live.py', 'tools/dex/test_extra.py', 'tools/dex/pkg/test_nested.py'}
        self.assertEqual(set(native_unittest_discovery(snap)), expected)
        from impact_test_evidence import native_test_candidates
        from unittest.mock import patch
        by_path = {p: dict(path=p, category=classes[p][1]) for p in texts}
        with patch('impact_test_evidence.committed_text',
                   side_effect=lambda _, node: texts[node['path']].encode() if node else None):
            result = native_test_candidates(None, by_path, set(by_path))
        self.assertEqual(set(result), expected)
        rows = test_runner(snap, defaultdict(lambda: dict(referencingFiles=0, documentationFiles=0)), lane_coverage(snap))
        row = rows['tools/dex/test_live.py']
        self.assertEqual(row['state'], 'UNKNOWN')
        self.assertIn('native-discover:dex-contracts:tools/dex:test*.py', row['writtenDiscoveryCandidates'])
        self.assertEqual(row['lanes'], [])
        self.assertIn('affected trigger and execution not established', row['reason'])
        original = texts[runner]
        texts[runner] = original.replace("'-q'", "'-p', 'test_live.py', '-q'")
        self.assertEqual(set(native_unittest_discovery(snap)), {'tools/dex/test_live.py'})
        for invalid in ("dynamic_directory", "'../outside'", "'/outside'"):
            texts[runner] = original.replace("'tools/dex'", invalid)
            self.assertEqual(native_unittest_discovery(snap), {})
        texts[runner] = original + "\nif flag: DISCOVERY = dynamic_argv\n"
        self.assertEqual(native_unittest_discovery(snap), {})
        texts[runner] = original.replace('module=None', 'module=None, argv=dynamic_argv')
        self.assertEqual(native_unittest_discovery(snap), {})
        texts[runner] = original
        original_selector = texts[selector]
        texts[selector] = original_selector.replace("def build_affected_plan():", "def unrelated_example():")
        self.assertEqual(native_unittest_discovery(snap), {})
        texts[selector] = original_selector.replace("gate('dex-contracts', [sys.executable, *DEX_DISCOVERY_ARGS])",
                                                    "'gate dex-contracts [sys.executable, *DEX_DISCOVERY_ARGS]'")
        self.assertEqual(native_unittest_discovery(snap), {})
        # A selector that triggers the gate for every DEX source makes discovery a lane.
        derived = ("DEX_ROOT = 'tools/dex/'\n"
                   "def dex_path(path): return path.startswith(DEX_ROOT)\n")
        texts[selector] = derived + original_selector.replace(
            "def build_affected_plan(): ", "def build_affected_plan(files):\n    dex = [p for p in files if dex_path(p)]\n    ")
        self.assertEqual(set(native_unittest_discovery(snap).values()),
                         {'native-discover-triggered:dex-contracts:tools/dex:test*.py'})
        row = test_runner(snap, defaultdict(lambda: dict(referencingFiles=0, documentationFiles=0)),
                          lane_coverage(snap))['tools/dex/test_live.py']
        self.assertEqual((row['state'], row['lanes']), ('COVERED', ['native-discover-triggered:dex-contracts:tools/dex:test*.py']))
        texts[selector] = derived.replace("'tools/dex/'", "'tools/other/'") + texts[selector][len(derived):]
        self.assertEqual(set(native_unittest_discovery(snap).values()),
                         {'native-discover:dex-contracts:tools/dex:test*.py'})  # Wrong root: still a candidate.

    def test_code_examples_and_child_working_directories_are_not_root_lanes(self):
        texts = {
            'package.json': json.dumps({'scripts': {
                'test': 'python -m unittest discover -s registered',
                'child': 'python tools/child_runner.py'}}),
            'registered/test_live.py': '',
            'tests/test_root.py': '',
            'orphan/test_lost.py': '',
            'unregistered/child/test_case.py': '',
            'tests/test_illustration.py': "example = 'discover -s unregistered/child'",
            'tools/child_runner.py': "subprocess.run(['unittest','discover','-s','tests'], cwd=CHILD)",
            'lib/discovery_note.py': "example = 'discover -s orphan'",
            'lib/qualified_note.py': "example = 'discover -s unregistered/child'",
        }
        classes = {p: ('fixture', 'test-candidate' if '/test_' in p else 'source-candidate')
                   for p in texts}
        snap = SimpleNamespace(by_path=texts, text=texts, classes=classes)
        refs = defaultdict(lambda: dict(referencingFiles=0, documentationFiles=0))
        rows = test_runner(snap, refs, lane_coverage(snap))
        self.assertEqual(rows['registered/test_live.py']['lanes'], ['unittest-discover:package.json#test'])
        self.assertEqual(rows['registered/test_live.py']['state'], 'COVERED')
        for path in ('tests/test_root.py', 'orphan/test_lost.py'):
            self.assertEqual(rows[path]['state'], 'NO_RUNNER')
            self.assertEqual(rows[path]['lanes'], [])
        row = rows['unregistered/child/test_case.py']
        self.assertEqual(row['state'], 'UNKNOWN')
        self.assertEqual(row['lanes'], [])
        self.assertEqual(row['writtenDiscoveryCandidates'], ['written-discover:lib/qualified_note.py'])
