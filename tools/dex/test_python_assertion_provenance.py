"""Regression controls for bounded Python assertion provenance."""
import unittest


class WrittenProvenanceBoundaries(unittest.TestCase):
    def test_named_entry_recognizes_only_bounded_written_loop_assertions(self):
        from named_unittest_evidence import _unambiguous_written_assertions
        from relationships import explicit_unittest_methods

        prefix=('import unittest\nclass Cases(unittest.TestCase):\n'
                '    def test_case(self):\n')
        def check(*lines):
            return prefix+''.join('        '+line+'\n' for line in lines)
        assertion='    self.assertEqual(value, 1)'
        positive=(
            check('for value in (1, 2):', assertion),
            check('values=[1, 2]', 'for value in values:', '    with self.subTest(value=value):',
                  '        self.assertEqual(value, 1)'),
            check('for group in ((1,), (2,)):', '    for value in (group[0],):',
                  '        self.assertEqual(value, 1)'),
        )
        for text in positive:
            with self.subTest(text=text):
                self.assertEqual(_unambiguous_written_assertions(text),(('Cases','test_case',3),))
                self.assertEqual(explicit_unittest_methods(text),())
        negative=(
            check('for value in ():', assertion),
            check('for value in build_cases():', assertion),
            check('values=[1, 2]', 'values=[]', 'for value in values:', assertion),
            check('values=[1, 2]', 'values.clear()', 'for value in values:', assertion),
            check('for value in (*cases,):', assertion),
            check('for value in (1, 2):', '    if guard:', '        self.assertEqual(value, 1)'),
        )
        for text in negative:
            with self.subTest(text=text):
                self.assertEqual(_unambiguous_written_assertions(text),())

    def test_direct_unaliased_testcase_binding_preserves_written_grammar(self):
        from relationships import explicit_unittest_methods
        from named_unittest_evidence import _unambiguous_written_assertions

        binding='from unittest import TestCase\n'
        cls='class Cases(TestCase):\n    def test_good(self): self.assertTrue(True)\n'
        source=binding+cls
        expected=(('Cases','test_good',3),)
        for observe in (explicit_unittest_methods,_unambiguous_written_assertions):
            self.assertEqual(observe(source),expected)
            self.assertEqual(observe(source.replace(binding,'import unittest\n').replace('(TestCase)', '(unittest.TestCase)')),expected)
            mixed='import unittest\n'+source+'class Qualified(unittest.TestCase):\n    def test_good(self): self.assertTrue(True)\n'
            self.assertEqual(observe(mixed),(('Cases','test_good',4),('Qualified','test_good',6)))
            qualified=cls.replace('(TestCase)','(unittest.TestCase)')
            for edit in ('unittest.TestCase = object','del unittest.TestCase',
                         'setattr(unittest, "TestCase", object)','delattr(unittest, "TestCase")',
                         'import builtins; builtins.setattr(unittest, "TestCase", object)',
                         'unittest.__setattr__("TestCase", object)','unittest.__delattr__("TestCase")',
                         'import builtins; getattr(builtins,"setattr")(unittest,"TestCase",object)',
                         'getattr(unittest,"__delattr__")("TestCase")',
                         'setattr(*(unittest,"TestCase",object))',
                         'import unittest as u; u.TestCase = object'):
                with self.subTest(observer=observe.__name__,edit=edit):
                    prelude='import unittest\n'+edit+'\n'
                    self.assertEqual(observe(prelude+qualified),())
                    self.assertEqual(observe(prelude+source),())
            for bad in (
                cls+binding,
                cls.replace('(TestCase)','(unittest.TestCase)')+'import unittest\n',
                source.replace(binding,'from unittest import TestCase as TestCase\n'),
                source.replace(binding,'from unittest import TestCase as Base\n').replace('(TestCase)','(Base)'),
                source.replace(binding,'from .unittest import TestCase\n'),
                source.replace(binding,'from unittest import *\n'),
                source.replace(binding,'from unittest import TestCase, skip\n'),
                source.replace(binding,'if enabled:\n    '+binding),
                binding+source,
                source+'TestCase = other\n', source+'del TestCase\n',
                source+'from other import TestCase\n', source+'from other import *\n',
                source+'def shadow(TestCase): pass\n',
                source+'try: pass\nexcept Error as TestCase: pass\n',
                source+'match value:\n    case TestCase: pass\n',
                source+'TestCase.assertTrue = other\n', source+'setattr(TestCase, name, other)\n',
                'import unittest\nunittest.TestCase = other\n'+source,
                'import unittest\ndel unittest.TestCase\n'+source,
                'import unittest\nsetattr(unittest, "TestCase", other)\n'+source,
                'import unittest\ndelattr(unittest, "TestCase")\n'+source,
                'import unittest as u\nu.TestCase = other\n'+source,
                'import unittest as u\ndel u.TestCase\n'+source,
                'import unittest\n'+source+'unittest.TestCase = other\n',
                'import unittest\n'+source+'unittest = other\n',
                source.replace('class Cases(TestCase):','@decorate\nclass Cases(TestCase):'),
                source.replace('(TestCase)', '(TestCase, Other)'),
                source.replace('(TestCase)', '(TestCase, metaclass=Meta)'),
                binding+'class Intermediate(TestCase): pass\n'+cls.replace('(TestCase)', '(Intermediate)'),
                source.replace('def test_good(self):','def test_good(self): self = other;'),
                source.replace('def test_good(self):','def test_good(self): self.assertTrue = other; self = other;'),
                source.replace('def test_good(self): self.assertTrue(True)', 'def test_good(self):\n        if enabled: self.assertTrue(True)'),
                source.replace('def test_good(self): self.assertTrue(True)', 'def test_good(self):\n        def helper(): self.assertTrue(True)'),
                source.replace('def test_good','def helper'),
                source.replace('self.assertTrue(True)','other.assertTrue(True)'),
                source.replace('self.assertTrue(True)','self.custom_check(True)'),
                source.replace('    def test_good','    @decorate\n    def test_good'),
            ):
                with self.subTest(owner=observe.__name__,source=bad):
                    self.assertEqual(observe(bad),())
        for bad in (source+'Cases.test_good = None\n', source+'setattr(Cases, "test_good", None)\n',
                    source+'    def test_good(self): pass\n'):
            self.assertEqual(_unambiguous_written_assertions(bad),())

    def test_direct_testcase_governed_cases_join_exact_written_names_only(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from cell_review import canonical, sha
        from named_unittest_evidence import _written_name_correspondence
        from snapshot import git

        original=Path(__file__).with_name('test_governed_subjects.py').read_bytes()
        path='tools/dex/test_governed_subjects.py'
        names={
            'test_governed_subjects.GovernedSubjectTests.test_bound_original_case_remains_unknown_without_effect_proof':'PASS',
            'test_governed_subjects.GovernedControlIntakeTests.test_recorded_control_stays_unknown_and_matches_exact_named_case':'PASS',
        }
        named=dict(artifactSha256='a'*64,outcomes=names)
        # Synthetic reported outcomes, real tracked source and ordinary written join.
        # No outcome artifact verification or execution claim is made by this test.
        with TemporaryDirectory() as work:
            repo=Path(work)
            git(repo,'init','-q')
            git(repo,'config','user.name','Fixture')
            git(repo,'config','user.email','fixture@example.invalid')
            target=repo/path
            target.parent.mkdir(parents=True)
            target.write_bytes(original)
            git(repo,'add','--all')
            git(repo,'commit','-qm','exact governed source')
            head=git(repo,'rev-parse','HEAD').decode().strip()
            revision=git(repo,'rev-parse',f'HEAD:{path}').decode().strip()
            target.write_bytes(b'unrelated dirty bytes')
            joined=_written_name_correspondence(repo,head,named)
            self.assertEqual((joined['totalNames'],joined['matchedNames'],joined['unmatchedNames']),(2,2,0))
            self.assertEqual(joined['scope'],'SEALED_NAMES_MATCH_WRITTEN_ASSERTIONS')
            self.assertEqual(joined['artifactSha256'],named['artifactSha256'])
            # Derive exact method lines independently of the recognition owner.
            import ast
            expected=sorted((f'test_governed_subjects.{cls.name}.{method.name}',method.lineno,'PASS')
                for cls in ast.parse(original).body if isinstance(cls,ast.ClassDef)
                for method in cls.body if isinstance(method,ast.FunctionDef)
                and f'test_governed_subjects.{cls.name}.{method.name}' in names)
            self.assertEqual(len(expected),2)
            self.assertEqual(joined['files'],[dict(path=path,revision=revision,mode='100644',matchedCases=2,
                outcomes={'PASS':2},nameLineOutcomeSha256=sha(canonical(expected)))])
            for key in ('sourceExecutionAttested','assertionSensitivity','wholeClauseCarried'):
                self.assertIs(joined[key],False)
            # An actual changed tracked revision with a rebound base must abstain.
            target.write_bytes(original+b'\nTestCase = object\n')
            git(repo,'add','--all')
            git(repo,'commit','-qm','ambiguous binding control')
            rejected=_written_name_correspondence(repo,git(repo,'rev-parse','HEAD').decode().strip(),named)
            self.assertEqual((rejected['matchedNames'],rejected['unmatchedNames'],rejected['files']),(0,2,[]))
            for key in ('sourceExecutionAttested','assertionSensitivity','wholeClauseCarried'):
                self.assertIs(rejected[key],False)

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

    def test_method_builtin_exception_imports_require_a_unique_specific_binding(self):
        from flow_evidence import written_target_assertions
        def observe(binding, name='Missing', tail=''):
            source = ('import unittest\nfrom owner import decode\nclass Cases(unittest.TestCase):\n'
                      '    def test_case(self):\n        '+binding.replace('\n','\n        ')+
                      f'\n        self.assertRaises({name}, decode)\n'+tail)
            return written_target_assertions(b'def decode(): ...\n', source.encode(), 'owner')

        direct = 'from builtins import IndexError as Missing'
        module = 'import builtins as errors'
        self.assertTrue(observe(direct))
        self.assertTrue(observe(module, 'errors.OverflowError'))
        for binding in ('from builtins import Exception as Missing', 'from .builtins import IndexError as Missing',
                        'from custom import IndexError as Missing', direct+'\nMissing = Exception',
                        direct+'\n'+direct, 'if self.flag:\n    '+direct, 'global Missing\n'+direct,
                        'pass', 'print(Missing)\n'+direct):
            with self.subTest(binding=binding):
                self.assertFalse(observe(binding))
        self.assertFalse(observe(module, 'errors.BaseException'))
        self.assertFalse(observe('import custom as errors', 'errors.OverflowError'))
        self.assertFalse(observe(module+'\nerrors = other', 'errors.OverflowError'))
        self.assertFalse(observe(direct, tail='    def mutate(self): other.IndexError = Exception\n'))

        for writer in ('builtins.setattr(builtins, "IndexError", Exception)',
                       'builtins.__setattr__("IndexError", Exception)',
                       'getattr(builtins, "setattr")(builtins, "IndexError", Exception)',
                       'builtins.delattr(builtins, "IndexError")'):
            with self.subTest(writer=writer):
                tail = '    def mutate(self): import builtins; '+writer+'\n'
                self.assertFalse(observe(direct, tail=tail))
                self.assertFalse(observe(module, 'errors.IndexError', tail))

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



class NamedTestEntryEvidenceBoundaries(unittest.TestCase):
    def specimen(self):
        from types import SimpleNamespace
        from named_unittest_evidence import ARGV

        name='test_specimen'
        path=f'tools/dex/{name}.py'
        entry=SimpleNamespace(path=path,oid='1'*40,mode='100644',kind='blob',size=41)
        view=SimpleNamespace(repo='exact-repo',commit='2'*40,tree='3'*40,summary={})
        receipt=dict(commit=view.commit,tree=view.tree,scope='RECORDED_AFFECTED_ENGINEERING_GATE_ONLY',
            recordedOutcome='EXECUTED_PASS',releaseQualification=False,reportSha256='4'*64,
            commandEvidence=dict(selectionAttestation='VERIFIED_AFFECTED_SELECTION',logicalArgv=ARGV),
            namedDexOutcomes=dict(scope='SEALED_NAMED_DEX_OUTCOMES',artifactSha256='5'*64,testsRun=4,
                outcomes={name+'.Cases.test_one':'PASS',name+'.Cases.test_two':'SKIPPED',
                          name+'.Cases.test_three':'EXPECTED_FAILURE','test_else.Cases.test_four':'PASS'},
                assertionSensitivity=False,statementCoverage=False,wholeClauseCarried=False),
            writtenNamedCaseCorrespondence=dict(scope='SEALED_NAMES_MATCH_WRITTEN_ASSERTIONS',
                artifactSha256='5'*64,totalNames=4,sourceExecutionAttested=False,assertionSensitivity=False,
                wholeClauseCarried=False,files=[dict(path=path,revision=entry.oid,mode=entry.mode,
                    matchedCases=2,outcomes=dict(PASS=1,SKIPPED=1),nameLineOutcomeSha256='6'*64)]))
        return entry,view,receipt

    def test_exact_entry_result_remains_separate_from_written_target_proofs(self):
        from unittest.mock import patch
        from named_case_evidence import advisory_test_vitality

        entry,view,retained=self.specimen()
        row=dict(path=entry.path,revision=entry.oid,mode=entry.mode)
        with patch('named_case_evidence.test_vitality_inputs',return_value=({},(),[])), \
             patch('unittest_observations.named_fixture_engineering_gates',return_value=[retained]):
            current=advisory_test_vitality(view,row,{entry.path:entry},4,retained=retained)
            historical=advisory_test_vitality(view,row,{entry.path:entry},4)
        proof=current['namedEntryExecution']
        self.assertEqual(current['cases'],[])
        self.assertEqual(dict(PASS=1,SKIPPED=1),proof['namedOutcomes'])
        self.assertEqual(proof['unmatchedRecordedEntryNames'],1)
        self.assertEqual(proof['state'],'CONFIRMED_RETAINED_DEX_TEST_ENTRY')
        self.assertEqual(historical['namedEntryExecution']['state'],'REPORTED_DEX_TEST_ENTRY')
        self.assertEqual(historical['nextProof'],'CONFIRM_RETAINED_DEX_TEST_ENTRY_RECEIPT')
        for key in ('sourceExecutionAttested','targetCoverage','assertionSensitivity','wholeClauseCarried'):
            self.assertIs(proof[key],False)

    def test_wrong_selection_duplicate_or_mismatched_correspondence_receives_no_entry_credit(self):
        from copy import deepcopy
        from named_unittest_evidence import named_test_entry_execution

        entry,view,receipt=self.specimen()
        mutations=(
            lambda r:r.update(tree='7'*40),
            lambda r:r['commandEvidence'].update(selectionAttestation='UNVERIFIED'),
            lambda r:r['writtenNamedCaseCorrespondence'].update(artifactSha256='7'*64),
            lambda r:r['writtenNamedCaseCorrespondence']['files'].append(r['writtenNamedCaseCorrespondence']['files'][0]),
            lambda r:r['writtenNamedCaseCorrespondence']['files'][0].update(revision='7'*40),
            lambda r:r['writtenNamedCaseCorrespondence']['files'][0].update(outcomes=dict(PASS=2)),
            lambda r:r['writtenNamedCaseCorrespondence']['files'][0].update(outcomes=dict(PASS=True,SKIPPED=1)),
        )
        for change in mutations:
            candidate=deepcopy(receipt)
            change(candidate)
            self.assertIsNone(named_test_entry_execution(view,entry,retained=candidate))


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

    def test_windows_hash_only_qualified_members_once(self):
        import ast
        from unittest.mock import patch
        from structural_measurement import advisory_shapes, sha

        tree=ast.parse('a=1\nb=2\nc=3\npass\na=1\nb=2\npass\n'+self.BODY)
        tail=tree.body[-4:]
        cases=[tail[:3],tail[1:]]
        expected=[dict(line=ns[0].lineno,column=ns[0].col_offset,endLine=ns[-1].end_lineno,
                       endColumn=ns[-1].end_col_offset,astNodes=sum(sum(1 for _ in ast.walk(n)) for n in ns),
                       fingerprint=sha(''.join(sha(ast.dump(n).encode()) for n in ns).encode())) for ns in cases]
        count=sum(1 for _ in ast.walk(tree))
        with patch('structural_measurement.ast.dump',wraps=ast.dump) as observed:
            self.assertEqual(advisory_shapes(tree,count)['pythonStatementWindows'],expected)
        self.assertEqual([call.args[0] for call in observed.call_args_list],tail)
