"""Case-level evidence remains separate from assertion entry and sensitivity."""
import io
import os
from pathlib import Path
import platform
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cell_review import canonical, sha
from runtime_python_trace import verified_test_links
from runtime_statement_evidence import python_fixture
from snapshot import Entry


class PythonExecutionLinks(unittest.TestCase):
    def test_optional_observer_preserves_case_lifetime_and_avoids_custom_attribute_access(self):
        import gc
        import sys
        from weakref import ref
        from runtime_python_trace import completed_named_outcomes
        qualification = Path(__file__).resolve().parents[1]/'qualification'
        with patch.object(sys,'path',[str(qualification),*sys.path]):
            from eveos_timed_qualification_execution import optional_unittest_result_type

        class Plain(unittest.TestCase):
            def test_case(self):
                self.assertTrue(True)

        case = Plain('test_case')
        names = [unittest.TestCase.id(case)]
        reference = ref(case)
        suite = unittest.TestSuite([case])
        del case
        runner = unittest.TextTestRunner(stream=io.StringIO(),resultclass=optional_unittest_result_type(32))
        observed = runner.run(suite)
        self.assertEqual(completed_named_outcomes(names, observed),dict.fromkeys(names,'PASS'))
        gc.collect()
        self.assertIsNone(reference())

        class CustomAccess(unittest.TestCase):
            reads = 0

            def __getattribute__(self, name):
                if name == '_testMethodName':
                    type(self).reads += 1
                return super().__getattribute__(name)

            def test_case(self):
                self.assertTrue(True)

        baseline = unittest.TextTestRunner(stream=io.StringIO()).run(CustomAccess('test_case'))
        baseline_reads = CustomAccess.reads
        CustomAccess.reads = 0
        optional = runner.run(CustomAccess('test_case'))
        self.assertTrue(baseline.wasSuccessful() and optional.wasSuccessful())
        self.assertTrue(optional.evidence_invalid)
        self.assertEqual(CustomAccess.reads,baseline_reads)

    def test_named_artifact_seal_is_optional_and_bounded(self):
        import sys
        qualification = Path(__file__).resolve().parents[1]/'qualification'
        with patch.object(sys, 'path', [str(qualification), *sys.path]):
            from eveos_timed_qualification_execution import seal_named_unittest_artifact

        with TemporaryDirectory() as folder:
            directory = Path(folder)
            path = directory/'dex-named-unittest-outcomes.json'
            self.assertIsNone(seal_named_unittest_artifact(directory))
            raw = b'{"schema":"sample-not-validated-here"}'
            path.write_bytes(raw)
            self.assertEqual(seal_named_unittest_artifact(directory),
                             dict(name=path.name, bytes=len(raw), sha256=sha(raw)))
            path.write_bytes(b'x'*(1024*1024+1))
            self.assertIsNone(seal_named_unittest_artifact(directory))

    def test_optional_gate_observer_never_calls_untrusted_identity_overrides(self):
        import sys
        from runtime_python_trace import completed_named_outcomes
        qualification = Path(__file__).resolve().parents[1]/'qualification'
        with patch.object(sys, 'path', [str(qualification), *sys.path]):
            from eveos_timed_qualification_execution import optional_unittest_result_type

        class CustomIdentity(unittest.TestCase):
            calls = 0

            def id(self):
                type(self).calls += 1
                raise RuntimeError('synthetic custom method must not be called')

            def test_legitimate(self):
                self.assertTrue(True)

        class ChangedIdentity(unittest.TestCase):
            def test_legitimate(self):
                self._testMethodName = 'test_changed_during_execution'

        class Ordinary(unittest.TestCase):
            def test_legitimate(self):
                self.assertTrue(True)

        for test, valid in ((Ordinary, True), (CustomIdentity, False), (ChangedIdentity, False)):
            case = test('test_legitimate')
            expected = [unittest.TestCase.id(case)]
            result = unittest.TextTestRunner(stream=io.StringIO(),
                resultclass=optional_unittest_result_type(32)).run(unittest.TestSuite([case]))
            self.assertTrue(result.wasSuccessful())
            self.assertEqual(result.testsRun, 1)
            self.assertEqual(completed_named_outcomes(expected, result), dict.fromkeys(expected,'PASS') if valid else None)
        self.assertEqual(CustomIdentity.calls, 0)

        class NonstandardComponent(str):
            calls = 0

            def __str__(self):
                NonstandardComponent.calls += 1
                return super().__str__()

        class ComponentProbe(unittest.TestCase):
            def test_legitimate(self):
                self.assertTrue(True)

        def run(case, **options):
            NonstandardComponent.calls = 0
            result = unittest.TextTestRunner(stream=io.StringIO(), **options).run(case)
            return result, NonstandardComponent.calls

        for attribute in ('__module__', '__qualname__'):
            with self.subTest(attribute=attribute):
                Unusual = type('Unusual', (ComponentProbe,), {attribute: NonstandardComponent('unusual')})
                stock, stock_calls = run(Unusual('test_legitimate'))
                result, observed_calls = run(Unusual('test_legitimate'), resultclass=optional_unittest_result_type(32))
                self.assertEqual((result.wasSuccessful(), result.testsRun, observed_calls),
                                 (stock.wasSuccessful(), stock.testsRun, stock_calls))
                self.assertTrue(result.evidence_invalid)
                self.assertFalse(result.passed)

        class FormerSkip(unittest.TestCase):
            @unittest.skip('synthetic')
            def test_skipped(self):
                self.fail('not entered')

        class Later(unittest.TestCase):
            def test_other_case(self):
                FormerSkip.id = CustomIdentity.id

        suite = unittest.TestSuite([FormerSkip('test_skipped'), Later('test_other_case')])
        names = [unittest.TestCase.id(case) for case in suite]
        result = unittest.TextTestRunner(stream=io.StringIO(),
            resultclass=optional_unittest_result_type(32)).run(suite)
        self.assertTrue(result.wasSuccessful())
        self.assertEqual(completed_named_outcomes(names, result), {names[0]: 'SKIPPED', names[1]: 'PASS'})
        self.assertEqual(CustomIdentity.calls, 0)

    def test_named_completion_excludes_skipped_and_expected_failure(self):
        from runtime_python_trace import ObservedResult, completed_named_outcomes, discovery_ids

        class Cases(unittest.TestCase):
            def test_pass(self):
                self.assertTrue(True)

            @unittest.skip('synthetic skip')
            def test_skip(self):
                self.fail('not entered')

            @unittest.expectedFailure
            def test_expected(self):
                self.fail('expected')

        suite = unittest.TestLoader().loadTestsFromTestCase(Cases)
        names = list(discovery_ids(suite))
        result = unittest.TextTestRunner(stream=io.StringIO(), resultclass=ObservedResult).run(suite)
        states = completed_named_outcomes(names, result)
        self.assertEqual(list(states.values()), ['EXPECTED_FAILURE', 'PASS', 'SKIPPED'])
        result.passed.append(result.passed[0])
        self.assertIsNone(completed_named_outcomes(names, result))

    def test_named_completion_abstains_after_setup_or_cleanup_failure(self):
        from runtime_python_trace import ObservedResult, completed_named_outcomes, discovery_ids

        class BrokenSetup(unittest.TestCase):
            @classmethod
            def setUpClass(cls):
                raise RuntimeError('synthetic fixture setup failure')

            def test_never_started(self):
                self.fail('not entered')

        class BrokenCleanup(unittest.TestCase):
            def test_body_passes(self):
                self.addCleanup(self.fail,'synthetic cleanup failure')

        load = unittest.TestLoader().loadTestsFromTestCase
        suite = unittest.TestSuite([load(BrokenSetup), load(BrokenCleanup)])
        names = list(discovery_ids(suite))
        result = unittest.TextTestRunner(stream=io.StringIO(), resultclass=ObservedResult).run(suite)
        self.assertFalse(result.wasSuccessful())
        self.assertEqual(result.passed, [])
        self.assertIsNone(completed_named_outcomes(names, result))

    def test_discovery_refuses_an_alias_even_if_it_would_be_unique(self):
        from runtime_python_trace import discovery_ids

        calls=[]
        class Disguised(unittest.TestCase):
            def id(self):
                calls.append('alias')
                return 'test_subject.Contract.test_optional'

        with self.assertRaisesRegex(ValueError, 'overrides'):
            list(discovery_ids(Disguised()))
        self.assertEqual(calls,[])

    def test_discovery_does_not_execute_case_identity_or_suite_iteration_overrides(self):
        from runtime_python_trace import discovery_ids

        seen=[]
        class SameName(unittest.TestCase):
            def id(self):
                seen.append('case')
                return unittest.TestCase.id(self)
        class IteratingSuite(unittest.TestSuite):
            def __iter__(self):
                seen.append('suite')
                return super().__iter__()
        for case in (SameName(),IteratingSuite([unittest.FunctionTestCase(lambda:None)])):
            with self.assertRaises(ValueError):list(discovery_ids(case))
        self.assertEqual(seen,[])

    def test_successful_case_can_leave_an_assertion_unreached(self):
        files = {
            'subject.py': b'def answer():\n    return 42\ndef refuse():\n    raise ValueError("held")\n',
            'test_subject.py': b"""import unittest
from subject import answer, refuse

class Contract(unittest.TestCase):
    def test_optional(self):
        self.assertEqual(answer(), 42)
        if answer() == 0:
            self.assertEqual(answer(), -1)
        with self.assertRaises(ValueError):
            refuse()
        self.assertRaises(ValueError, refuse)
"""
        }
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            sources = {}
            for name, data in files.items():
                file = root/name
                file.write_bytes(data)
                sources['tools/dex/'+name] = file,data,data
            events, env = python_fixture(Path(__file__).resolve().parents[2], root, sources,
                                         Path(os.environ['DEX_TEST_PARSER']), io.StringIO())
        rows = [dict(path=p,revision=sha(raw)[:40],events=events[p]) for p,(_,raw,_) in sources.items()]
        blobs = {sha(raw)[:40]:raw for raw in files.values()}
        entries = [Entry(r['path'],'100644','blob',r['revision'],len(blobs[r['revision']])) for r in rows]
        env.update(python=platform.python_version(), platform=platform.platform())

        def project(selected=rows, **override):
            raw = canonical(dict(fixture='dex-native',cells=selected,environment=dict(env,**override)))
            with patch('snapshot.git', side_effect=lambda repo,action,kind,oid:blobs[oid]):
                return verified_test_links(None,entries,[(sha(raw),raw)])

        target = rows[0]['path'],rows[0]['revision']
        group = project()[target]
        self.assertEqual(group['sensitivity'],'UNKNOWN')
        seen, missed, guard, indirect = sorted(group['observations'],key=lambda x:x['assertionLine'])
        self.assertEqual(guard['targetCallSpan'][0],guard['assertionLine']+1)
        self.assertEqual(guard['assertionCallSpan'][0],guard['assertionLine'])
        self.assertEqual(indirect['assertionCall'],'OBSERVED_IN_SUITE')
        self.assertEqual(indirect['targetCall'],'UNKNOWN')
        self.assertEqual(seen['targetCall'],'OBSERVED_IN_SUITE')
        self.assertIsNone(missed['targetCallSpan'])
        self.assertEqual(seen['assertionCall'],'OBSERVED_IN_SUITE')
        self.assertEqual(seen['successfulTest'],'test_subject.Contract.test_optional')
        self.assertEqual(missed['assertionCall'],'UNKNOWN')
        self.assertIsNone(missed['assertionCallSpan'])
        self.assertFalse(project(successfulTests=['other.Contract.test_optional']))
        self.assertFalse(project(rows[:1]))
        self.assertFalse(project(rows[1:]))
        self.assertFalse(project(python='other'))
        self.assertFalse(project(captureMode='aggregate'))
        empty = project([rows[0],dict(rows[1],events=[])])[target]
        self.assertTrue(all(x['assertionCall']=='UNKNOWN' for x in empty['observations']))


class WrittenReturnProjection(unittest.TestCase):
    def test_literal_actual_projection_does_not_credit_a_computed_or_expected_operand(self):
        from flow_evidence import written_target_assertions

        owner = b'def read(): return {"group":[{"state":"held"}]}'
        source = ('import unittest\nfrom owner import read\n'
                  'class Cases(unittest.TestCase):\n'
                  '    def test_result(self):\n'
                  '        self.assertEqual(read()["group"][0]["state"], "held")\n')
        def observe(text):
            return written_target_assertions(owner, text.encode(), 'owner')

        fact, = observe(source)
        self.assertEqual(fact[1:4], ('read',5,"assertEqual via literal return path['group'][0]['state']"))
        self.assertEqual(fact[5:], (5,25))
        for old,new in (
                ('[0]', '[key]'), ('[0]', '[False]'), ('[0]', '[1:2]'),
                ('[0]', '["x"]["y"]["z"][0]'),
                ('read()["group"][0]["state"], "held"', '"held", read()["group"][0]["state"]'),
                ('read()["group"][0]["state"]', 'other()[read()]'),
                ('read()["group"][0]["state"]', 'self.read()["group"][0]["state"]'),
                ('        self.assertEqual', '        read = other\n        self.assertEqual')):
            with self.subTest(new=new):
                self.assertEqual(observe(source.replace(old,new)), ())
        direct = source.replace('["group"][0]["state"]','')
        self.assertEqual(observe(direct)[0][3], 'assertEqual')


class WrittenExceptionIdentity(unittest.TestCase):
    def test_assignment_snapshots_are_method_local_and_stop_at_unknown_effects(self):
        from flow_evidence import written_target_assertions

        source = ('import unittest\nfrom owner import decode\nimport builtins as errors\n'
                  'from builtins import KeyError as Missing\nclass Cases(unittest.TestCase):\n')
        def observe(*methods):
            body = ''.join(f'    def test_{i}(self):\n        '+case.replace('\n','\n        ')+'\n'
                           for i,case in enumerate(methods))
            return written_target_assertions(b'def decode(): ...\n',(source+body).encode(),'owner')

        guard = 'self.assertRaises(problem, decode)'
        retained = 'value=decode()\ncopy=value\nvalue=None\n'
        check = 'self.assertEqual(copy["item"], 2)'
        facts = observe('problem=Exception\n'+guard, 'kind=Missing\nproblem=kind\nkind=Exception\n'+guard,
                        'with self.assertRaises(errors.IndexError):\n    decode()', retained+check)
        self.assertEqual({(row[0],row[3]) for row in facts}, {
            ('Cases.test_1','assertRaises(problem) callable'), ('Cases.test_2','assertRaises(errors.IndexError)'),
            ('Cases.test_3',"assertEqual via local retained literal field 'item'")})
        for barrier in ('copy=3','copy=convert(copy)','copy["item"]=2','del copy',
                        'if flag: copy=3','change(copy)','other=(copy:=3)','copy,=values'):
            with self.subTest(barrier=barrier):
                self.assertFalse(observe(retained+barrier+'\n'+check))
        for prefix in ('problem=Missing\nproblem=Exception','problem=Missing\nif flag: problem=Exception',
                       'problem=(Missing, TypeError)','problem=other.Missing','errors.IndexError=Exception\nproblem=errors.IndexError',
                       'errors=other\nproblem=errors.IndexError','global problem\nproblem=Missing'):
            with self.subTest(prefix=prefix):
                self.assertFalse(observe(prefix+'\n'+guard))

    def test_reaching_operands_preserve_exact_sites_and_isolate_sibling_bindings(self):
        from flow_evidence import written_target_assertions

        source = ('import unittest\nfrom owner import read\nfrom builtins import TypeError as Error\n'
                  'class Sample(unittest.TestCase):\n'
                  '    def test_shadow(self):\n        Error=Exception\n        self.assertRaises(Error, read)\n'
                  '    def test_probe(self):\n')
        def observe(case):
            raw = source+'        '+case.replace('\n','\n        ')+'\n'
            return written_target_assertions(b'def read(): ...\n',raw.encode(),'owner')

        check = '\nself.assertIsNotNone(copy)'
        setup = 'first=read(1)\nsecond=read(2)\n'
        probe = setup+'if self.flag:\n    copy=first\nelse:\n    copy=first'
        row, = observe(probe+check)
        self.assertEqual(row[-2:], (9,14))
        self.assertEqual(observe(probe.replace('else:\n    copy=first','else:\n    copy=second')+check), ())
        self.assertFalse(observe(setup+'copy=first'+check.replace('copy','copy["state"]')))
        self.assertFalse(observe('copy=read()\ndef edit():\n    nonlocal copy\n    copy=1\nx=edit()'+check))
        guard = 'error=Error\nif self.flag:\n    error=Exception'
        assertion = '\nself.assertRaises(error, read)'
        self.assertFalse(observe(guard+assertion))
        fact, = observe(guard+'\n    raise RuntimeError'+assertion)
        self.assertEqual(fact[0], 'Sample.test_probe')
        self.assertFalse(observe('error=Error\nwhile flag:\n    error=Exception'+assertion))

    def test_shadowed_import_guard_entry_and_parallel_result_identity(self):
        from flow_evidence import written_target_assertions

        header = ('import unittest\nfrom owner import first, second\nclass Cases(unittest.TestCase):\n'
                  '    def test_other(self):\n        first = None\n'
                  '    def test_read(self):\n')
        def observe(body):
            raw = header+'        '+body.replace('\n','\n        ')+'\n'
            return written_target_assertions(b'def first(x): ...\ndef second(x): ...\n',raw.encode(),'owner')

        guard = 'with self.assertRaises(KeyError):\n    first(1)'
        self.assertEqual(observe(guard)[0][1], 'first')
        self.assertEqual(observe('first=second\n'+guard)[0][1], 'second')
        self.assertFalse(observe('first=unknown\n'+guard))
        self.assertFalse(observe('if cond: first=second\n'+guard))
        self.assertFalse(observe('global first\nfirst=other\n'+guard))
        setup = 'problem=KeyError\nwith self.assertRaises(problem):\n    '
        self.assertEqual(observe(setup+'problem=Exception\n    first(1)')[0][1], 'first')
        for action in ('first=second','first=unknown','change()','problem=pick()'):
            self.assertFalse(observe(setup+action+'\n    first(1)'))
        self.assertFalse(observe(setup+'later=lambda: first(1)\nlater()'))
        pair = 'x,y=first(0),first(1)\ny,x=x,y\nself.assertTrue(y)'
        self.assertEqual(observe(pair)[0][-2:], (7,12))
        self.assertEqual(observe(pair.replace('True(y)','True(x)'))[0][-2:], (7,21))
        self.assertFalse(observe(pair.replace('y,x=x,y','y,x=swap(x,y)')))
        protected = 'try:\n    x=first(0)\nexcept KeyError:\n    return\nself.assertTrue(x)'
        self.assertEqual(observe(protected)[0][1], 'first')
        self.assertFalse(observe(protected.replace('return','x=3')))
        self.assertFalse(observe(protected.replace('except KeyError:\n    return','finally:\n    x=0')))

    def test_only_specific_written_exception_bindings_receive_guard_credit(self):
        import ast
        from flow_evidence import written_target_assertions
        from unittest_observations import exception_identity

        owner = b'def guard():\n    raise TypeError("unrelated")\n'
        source = ('import unittest\nfrom owner import guard\n'
                  'class Cases(unittest.TestCase):\n'
                  '    def test_guard(self):\n'
                  '        with self.assertRaises(ValueError):\n'
                  '            guard()\n')
        def observe(text):
            return written_target_assertions(owner, text.encode(), 'owner')

        self.assertEqual(observe(source)[0][3], 'assertRaises(ValueError)')
        imported = 'from subprocess import CalledProcessError\n'+source.replace('ValueError','CalledProcessError')
        self.assertEqual(observe(imported)[0][3], 'assertRaises(CalledProcessError)')
        alias = 'from builtins import Exception as Failure\n'+source.replace('ValueError','Failure')
        self.assertEqual(exception_identity(ast.parse(alias),'Failure',6),'BROAD')
        self.assertEqual(exception_identity(ast.parse(source),'Missing',5),'UNKNOWN')
        for altered in (
                alias,
                'ValueError = Exception\n'+source,
                'from unknown import ValueError\n'+source,
                source+'ValueError = Exception\n',
                source.replace('        with','        ValueError = Exception\n        with'),
                source+'        ValueError = Exception\n',
                source.replace('ValueError','(ValueError, Exception)'),
                imported.replace('import unittest','CalledProcessError = Exception\nimport unittest'),
                imported.replace('from subprocess import CalledProcessError','import subprocess\nsubprocess = other')
                        .replace('Raises(CalledProcessError)','Raises(subprocess.CalledProcessError)'),
                source.replace('        with self.assertRaises(ValueError):\n            guard()',
                               '        self.assertRaises(ValueError, guard)\n        ValueError = Exception'),
                'def enclosing(ValueError):\n'+'\n'.join('    '+line for line in source.splitlines())):
            with self.subTest(source=altered):
                self.assertFalse(observe(altered))
