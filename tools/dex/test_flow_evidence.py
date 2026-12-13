"""Contract tests, including adversarial false-positive controls and immutable inputs."""
import copy
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from flow_evidence import bounded, empty, measure, python_sites, validate
from clause_evidence import canonical, sha
from snapshot import snapshot
from js_measurement import PARSER_SHA

PARSER = Path(os.environ['DEX_TEST_PARSER']).resolve()
SENSOR = Path(__file__).with_name('flow_sensor.cjs')


def js(source, extension='.js'):
    env={k:v for k,v in os.environ.items() if k.upper() not in ('NODE_OPTIONS','NODE_PATH')}
    p=subprocess.run(['node',str(SENSOR),str(PARSER),PARSER_SHA],input=canonical(dict(source=source,extension=extension)),capture_output=True,check=True,env=env)
    return json.loads(p.stdout)

def fixture(root):
    def git(*args):return subprocess.check_output(['git','-C',str(root),*args],stderr=subprocess.DEVNULL)
    git('init','-q');git('config','user.name','DEX fixture');git('config','user.email','dex@example.invalid')
    (root/'a.py').write_text('def f():\n    return 1\n    print(2)\n',encoding='utf-8')
    (root/'b.js').write_text('function f(){return 1; console.log(2);}\n',encoding='utf-8')
    (root/'secret.js').write_text('function f(){return 1; console.log(2);}\n',encoding='utf-8')
    (root/'README.md').write_text('fixture',encoding='utf-8')
    git('add','.');git('commit','-qm','fixture')
    commit,tree,entries=snapshot(root)
    clause=dict(commit=commit,tree=tree,records=len(entries),evidenceFingerprint='fixture-clause')
    prior=dict(commit=commit,tree=tree,records=len(entries),priorEvidenceFingerprint='fixture-clause',evidenceFingerprint='fixture-review')
    rows=[]; progress=[]
    for i,e in enumerate(entries):
        evidence=dict(snapshot=tree,revision=e.oid)
        r=dict(id=str(i),path=e.path,revision=e.oid,mode=e.mode,category='documentation' if e.path.endswith('.md') else 'source-candidate',
            partition=None if e.path.endswith('.md') else 'source',evidence=evidence,evidenceFingerprint=sha(canonical(evidence)),
            qualification='NOT_QUALIFIED',clauses={'dead-code':{'score':None}})
        rows.append(r);progress.append(dict(**{k:r[k] for k in ('id','path','revision','mode','category')},cellEvidence=r['evidenceFingerprint'],qualification='NOT_QUALIFIED',healthScore=None,redundancyScore=None))
    return prior,progress,clause,rows,entries

class Tests(unittest.TestCase):
    def test_producer_marks_known_omission_separately_from_unexamined_consumers(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from clause_evidence import written_test_vitality_subjects

        owner='tools/dex/owner.py'
        tests=[f'tools/dex/test_consumer_{i:02}.py' for i in range(14)]
        policies=[f'tools/dex/{name}.py' for name in ('flow_evidence','clause_evidence','relationships','advisory_source','unittest_observations','python_assertion_bindings')]
        exact={name:dict(mode='100644',oid=name) for name in (owner,*tests,*policies)}
        source=SimpleNamespace(exact=exact,arguments=[None],verify_policy=Mock())
        view=SimpleNamespace(relationship_rows=lambda *_:[
            dict(path=name,revision=name,relationship='python-import-candidate') for name in tests])
        case=(b'import unittest\nfrom owner import f\nclass Suite(unittest.TestCase):\n'
              b'    def test_check(self): self.assertRaisesRegex(ValueError, "blocked", f, 1)\n')
        with patch('snapshot.git',side_effect=lambda *args:b'def f(x): return x\n' if args[-1]==owner else case) as read:
            facts,_=written_test_vitality_subjects(dict(path=owner,id='cell',revision=owner),
                source,view,dict.fromkeys(exact,100),lambda result,reason:(result,reason))
        result,reason=facts.pop('written-target-projection-bounds')[2]
        self.assertEqual((result,len(facts),read.call_count),('UNKNOWN',8,13))
        self.assertIn('omitted by projection bounds: 4',reason)
        self.assertIn('not examined: 2',reason)
        with patch('snapshot.git',return_value=case), patch('flow_evidence.written_reexports',return_value=lambda _:('deep/'+('x'*121),1,1)):
            projected,_=written_test_vitality_subjects(dict(path=owner,id='cell',revision=owner),source,view,dict.fromkeys(exact,100),lambda a,b:(a,b))
        self.assertIn('omitted by projection bounds: 12',projected['written-target-projection-bounds'][2][1])

    def test_written_unittest_callable_rejection_requires_exact_import_and_position(self):
        from flow_evidence import written_target_assertions
        owner=b'def check(value): return value+1\n'
        header=(b'import unittest\nfrom owner import check as guard\n'
                b'class Suite(unittest.TestCase):\n    def test_case(self):\n')
        def analyze(line):
            return written_target_assertions(owner,header+b'        '+line+b'\n','owner')
        fact,=analyze(b'self.assertRaises(ValueError, guard, *case, value=1)')
        self.assertEqual(fact[:5],('Suite.test_case','check',5,'assertRaises(ValueError) callable',2))
        fact,=analyze(b'self.assertRaisesRegex(ValueError, "wrong scope", guard, 1)')
        self.assertEqual(fact[3],"assertRaisesRegex(ValueError, 'wrong scope') callable")
        for line in [
            b'self.assertRaises(ValueError, guard(1), 1)',
            b'self.assertRaises(ValueError, lambda: guard(1))',
            b'self.assertRaises(ValueError, getattr(other, "guard"), guard)',
            b'self.assertRaises(ValueError, other, guard)',
            b'self.assertRaises(Exception, guard, 1)',
            b'self.assertRaises(ValueError, guard, **unknown)',
            b'self.assertRaises(ValueError, guard, expected_exception=ValueError)',
            b'self.assertRaisesRegex(ValueError, pattern, guard, 1)',
            b'self.assertRaisesRegex(ValueError, "[", guard, 1)',
            b'self.assertRaisesRegex(ValueError, "wrong", guard, expected_regex="wrong")',
            b'guard=other; self.assertRaises(ValueError, guard, 1)',
        ]:
            with self.subTest(line=line):
                self.assertFalse(analyze(line))

    def test_written_sibling_reexport_requires_one_intact_binding_at_both_ends(self):
        from flow_evidence import written_reexports, written_target_assertions
        path=Path('tools/owner.py')
        peer='tools/impl.py'
        test=(b'import unittest\nfrom owner import check\nclass Suite(unittest.TestCase):\n'
              b'    def test_case(self):\n        self.assertEqual(list(check()), [])\n')
        owner=b'from impl import check\n'
        impl=b'def check(): return []\n'
        graph={peer:dict(mode='100644',oid='peer')}
        def probe(source=owner,body=impl,paths=graph,size=len(impl)):
            lookup=written_reexports(source,path,paths,{peer:size},lambda oid:body)
            return written_target_assertions(source,test,'owner',reexport=lookup)
        self.assertEqual(written_target_assertions(owner,test,'owner'),())
        self.assertEqual(len(probe()),1)
        for change in (b'check=other\n',b'del check\n',b'from another import check\n',b'from x import *\n'):
            self.assertFalse(probe(owner+change))
            self.assertFalse(probe(body=impl+change))
        for source in (b'from impl import other as check',b'if cond: from impl import check',b'from .impl import check'):
            self.assertFalse(probe(source))
        self.assertFalse(probe(body=b'from deeper import check'))
        self.assertFalse(probe(paths={**graph,'impl.py':graph[peer]}))
        self.assertFalse(probe(size=262145))

    def test_on_real_policy_input_abort_simple_assignment_enters_but_successor_is_unobserved(self):
        import ast
        from cell_review_policy import read_json
        from runtime_python_trace import Trace, match

        owner=Path(__file__).with_name('cell_review_policy.py').resolve()
        raw=owner.read_bytes()
        read,=[n for n in ast.parse(raw).body if isinstance(n,ast.FunctionDef) and n.name=='read_json']
        assignment,=[s for s in read.body if isinstance(s,ast.Assign) and isinstance(s.value,ast.Call)
                     and isinstance(s.value.func,ast.Name) and s.value.func.id=='read_bounded']
        following=read.body[read.body.index(assignment)+1]
        flow=python_sites(raw,include_units=True)
        pair=[dict(unit,ordinal=i) for i,unit in enumerate(flow['units'],1)
              if (unit['line'],unit['column']) in ((assignment.lineno,assignment.col_offset),(following.lineno,following.col_offset))]
        first,second=pair
        self.assertFalse({first['line'],second['line']} & {w['line'] for w in flow['witnesses']})
        def collect(path,digest,aborts=False):
            trace=Trace([(owner.name,owner,raw)])
            if aborts:
                with self.assertRaises(ValueError):
                    trace.run(lambda:read_json(path,digest))
            else:
                self.assertEqual(trace.run(lambda:read_json(path,digest)),{})
            return match(pair,[list(e) for e in sorted(trace.events[owner.name])])
        with tempfile.TemporaryDirectory() as root:
            file=Path(root)/'fixture.json'
            self.assertEqual(set(collect(file,'a'*64,aborts=True)),{first['ordinal']})
            file.write_bytes(b'{}')
            self.assertEqual(set(collect(file,sha(b'{}'))),{first['ordinal'],second['ordinal']})
        complex_units=python_sites('obj.attr = call()\na, b = call()\na += call()',include_units=True)['units']
        self.assertTrue(complex_units and all('entryExpression' not in unit for unit in complex_units))

    def test_owned_nested_opcode_collectors_keep_independent_exact_source_scopes(self):
        from concurrent.futures import ThreadPoolExecutor
        import sys
        import threading
        from cell_review_policy import read_json
        from runtime_python_trace import Trace

        owner=Path(__file__).with_name('cell_review_policy.py').resolve()
        source=(owner.name,owner,owner.read_bytes())
        changed=source[2].replace(b'Exact independent digest required',b'Different fixture-only message',1)
        self.assertNotEqual(changed,source[2])
        previous=(sys.gettrace(),threading.gettrace())
        with tempfile.TemporaryDirectory() as root:
            missing=Path(root)/'missing.json'
            def attempt():
                read_json(missing,'a'*64)
            reference=Trace([source])
            with self.assertRaises(ValueError):
                reference.run(attempt)
            expected=reference.events[owner.name]
            self.assertTrue(any(event[-1]=='CALL' for event in expected))
            for shared,threaded in ((True,False),(False,False),(True,True)):
                with self.subTest(shared=shared,threaded=threaded):
                    outer=Trace([source])
                    inner=Trace([source if shared else (owner.name,owner,changed)])
                    def nested():
                        installed=(sys.gettrace(),threading.gettrace())
                        def invoke():
                            if threaded:
                                with ThreadPoolExecutor(max_workers=1) as worker:
                                    worker.submit(attempt).result(timeout=5)
                            else:
                                attempt()
                        with self.assertRaises(ValueError):
                            inner.run(invoke)
                        self.assertEqual((sys.gettrace(),threading.gettrace()),installed)
                    outer.run(nested)
                    seen=outer.events[owner.name]
                    self.assertEqual(seen,expected)
                    self.assertEqual(dict(inner.events),dict(outer.events) if shared else {})
                    self.assertEqual((sys.gettrace(),threading.gettrace()),previous)

    def test_worker_outliving_trace_cannot_mutate_closed_or_reused_collector(self):
        # Bound the CPython trace teardown regression to a child interpreter.
        import subprocess
        import sys
        probe = """
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys, threading
from cell_review_policy import read_json
from runtime_python_trace import Trace

owner = Path('cell_review_policy.py').resolve()
source = (owner.name, owner, owner.read_bytes())
def observe():
    try:
        read_json(owner,'0'*64)
    except ValueError:
        return
    raise AssertionError('expected digest rejection')

with ThreadPoolExecutor(max_workers=1) as pool:
    trace = Trace([source])
    def spawn():
        pool.submit(lambda: None).result(timeout=5)
        raise RuntimeError('fixture stopped')
    try:
        trace.run(spawn)
    except RuntimeError as exc:
        assert str(exc)=='fixture stopped'
    assert sys.gettrace() is None and threading.gettrace() is None
    pool.submit(observe).result(timeout=5)
    trace.run(lambda:pool.submit(observe).result(timeout=5))
    assert not trace.events
    trace.run(observe)
    assert trace.events[owner.name]

with ThreadPoolExecutor(max_workers=1) as pool:
    outer,inner = Trace([source]),Trace([source])
    def nested():
        inner.run(lambda:pool.submit(lambda: None).result(timeout=5))
        pool.submit(observe).result(timeout=5)
    outer.run(nested)
    assert not inner.events and outer.events==trace.events

# A concurrent second owner could leave the first hook installed after
# out-of-order teardown, or leak its evidence into unrelated new threads.
with ThreadPoolExecutor(max_workers=1) as pool:
    outer, competing = Trace([source]), Trace([source])
    def contend():
        installed = threading.gettrace()
        try:
            pool.submit(competing.run,observe).result(timeout=5)
        except ValueError as exc:
            assert 'Concurrent Python trace owners' in str(exc)
        else:
            raise AssertionError('worker replaced active trace owner')
        assert threading.gettrace()==installed and not outer.events and not competing.events
        pool.submit(observe).result(timeout=5)
    outer.run(contend)
    assert outer.events==trace.events and threading.gettrace() is None
    pool.submit(competing.run,observe).result(timeout=5)
    assert competing.events==trace.events and threading.gettrace() is None

# A frame already accepted by a collector may still be between opcodes.
from unittest.mock import patch
from hashlib import sha256
entered, release = threading.Event(), threading.Event()
def delayed(path):
    entered.set()
    if not release.wait(5):
        raise TimeoutError('reader not released')
    return b'{}'

with ThreadPoolExecutor(max_workers=1) as pool, patch('cell_review_policy.read_bounded',delayed):
    pending = Trace([source])
    def start():
        result = pool.submit(read_json,owner,sha256(b'{}').hexdigest())
        assert entered.wait(5)
        return result
    try:
        result = pending.run(start)
        before = set(pending.events[owner.name])
        assert before
    finally:
        release.set()
    assert result.result(timeout=5)=={}
    assert pending.events[owner.name]==before
"""
        result=subprocess.run([sys.executable,'-I','-B','-c',
            "import sys;sys.path.insert(0,'.')"+chr(10)+probe],
            cwd=Path(__file__).resolve().parent,capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stderr[-1200:])

    def test_python_return(self):self.assertEqual(python_sites('def f():\n return 1\n x=2\n')['witnesses'][0]['kind'],'Assign')
    def test_python_raise(self):self.assertEqual(len(python_sites('raise ValueError()\nprint(1)')['witnesses']),1)
    def test_python_branch(self):self.assertEqual(python_sites('def f(x):\n if x: return 1\n print(2)'),dict(state='MEASURED',sites=3,witnesses=[]))
    def test_python_finally(self):self.assertEqual(python_sites('def f():\n try: return 1\n finally: print(2)'),dict(state='MEASURED',sites=3,witnesses=[]))
    def test_python_loop(self):self.assertEqual(len(python_sites('for x in []:\n continue\n print(x)\nprint(0)')['witnesses']),1)
    def test_python_illegal(self):self.assertEqual(python_sites('return 1\nprint(2)')['state'],'PARSE_OR_BUDGET_UNAVAILABLE')
    def test_python_empty(self):self.assertEqual(python_sites('# hi')['state'],'NO_ELIGIBLE_SITES')
    def test_python_no_execution(self):self.assertEqual(python_sites('raise RuntimeError("never execute")')['sites'],1)
    def test_js_return(self):self.assertEqual(len(js('function f(){return 1; console.log(2);}')['witnesses']),1)
    def test_js_hoisting(self):self.assertEqual(js('function f(){return g(); function g(){return 1;}}'),dict(state='MEASURED',sites=2,witnesses=[]))
    def test_js_var_hoisting(self):self.assertEqual(js('function f(){return x; var x=1;}'),dict(state='MEASURED',sites=1,witnesses=[]))
    def test_js_branch(self):self.assertEqual(js('function f(x){if(x)return 1; console.log(2);}'),dict(state='MEASURED',sites=2,witnesses=[]))
    def test_js_switch(self):self.assertEqual(len(js('switch(x){case 0:break; f(); case 1:g();}')['witnesses']),1)
    def test_js_try(self):self.assertEqual(js('function f(){try{return 1;}finally{g();}}'),dict(state='MEASURED',sites=3,witnesses=[]))
    def test_js_parse(self):self.assertEqual(js('function {')['state'],'PARSE_OR_BUDGET_UNAVAILABLE')
    def test_bound(self):
        p=bounded(python_sites('def f():\n return 1\n x=2\n'))
        self.assertEqual((p['minimumUnreachablePercent'],p['possibleReachabilityPercent'],p['unknownSites']),(50.0,[0,50.0],1));self.assertFalse(p['removableCodeConfirmed'])
    def test_no_witness_not_healthy(self):self.assertEqual(bounded(python_sites('print(1)'))['possibleReachabilityPercent'],[0,100.0])
    def test_no_sites(self):self.assertIsNone(bounded(empty('NOT_MEASURED'))['possibleReachabilityPercent'])
    def test_duplicate_witness(self):
        for p,kind in ((python_sites('def f(x):\n x=1\n return 0\n print(x)\n'),'Raise'),
                       (js('function f(x){x=1;return 0;console.log(x); }'),'ThrowStatement')):
            first,=p['witnesses']
            for duplicate in (first,dict(first,terminatorKind=kind)):
                with self.assertRaisesRegex(ValueError,'Duplicate witness statement coordinate'):bounded(dict(p,witnesses=[first,duplicate]))
    def test_immutable_snapshot_and_sensitive(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);prior,progress,clause,rows,_=fixture(root)
            (root/'a.py').write_text('print(1)',encoding='utf-8')
            measured,s=measure(root,prior,progress,clause,rows,PARSER)
            bypath={r['path']:r for r in measured}
            self.assertEqual(s['witnessCells'],2);self.assertEqual(bypath['secret.js']['flow']['state'],'NOT_MEASURED')
            self.assertEqual(bypath['a.py']['flow']['provenUnreachableSites'],1)
            self.assertTrue(all(r['healthScore'] is None for r in measured))
            self.assertEqual(measured,measure(root,prior,progress,clause,rows,PARSER)[0])
    def test_stale_review(self):
        with tempfile.TemporaryDirectory() as d:
            prior,progress,clause,rows,entries=fixture(Path(d));progress[0]['revision']='wrong'
            with self.assertRaises(ValueError):validate(prior,progress,clause,rows,entries)
    def test_score_injection(self):
        with tempfile.TemporaryDirectory() as d:
            prior,progress,clause,rows,entries=fixture(Path(d));progress[0]['healthScore']=100
            with self.assertRaises(ValueError):validate(prior,progress,clause,rows,entries)

class FixedCohortTraceDiscovery(unittest.TestCase):
    def test_registered_narrow_focus_does_not_accept_arbitrary_discovery(self):
        from io import StringIO
        from unittest.mock import patch
        from runtime_python_trace import DEX_TEST_PATTERNS, run_fixture

        folder=str(Path(__file__).resolve().parent)
        self.assertEqual(len(set(DEX_TEST_PATTERNS.values())),len(DEX_TEST_PATTERNS))
        for pattern in DEX_TEST_PATTERNS.values():
            request=dict(start=folder,sources=[],pattern=pattern)
            case=unittest.FunctionTestCase(lambda:None)
            with patch.object(unittest.TestLoader,'discover',return_value=unittest.TestSuite([case])) as discover, \
                 patch('sys.stderr',StringIO()):
                observed=run_fixture(request)
            self.assertEqual((observed['pattern'],observed['successfulTests']),(pattern,[case.id()]))
            discover.assert_called_once_with(folder,pattern=pattern)
        for altered in (dict(request,pattern='test*.py;extra'),dict(request,pattern='test_unregistered.py'),
                        dict(request,start=str(Path(folder).parent))):
            with self.assertRaisesRegex(ValueError,'Unregistered Python fixture'):
                run_fixture(altered)

    def test_registered_fixture_refuses_incomplete_test_outcomes(self):
        from io import StringIO
        from unittest.mock import patch
        from runtime_python_trace import REVIEW_TEST_PATTERN, run_fixture

        class Outcome(unittest.TestCase):
            def test_complete(self):
                self.assertEqual(1, 1)

            @unittest.expectedFailure
            def test_expected_failure(self):
                self.fail('The fixture still has an unresolved expected behavior')

            @unittest.skip('The fixture did not exercise this obligation')
            def test_skipped(self):
                self.fail('Unexpected execution')

        request=dict(start=str(Path(__file__).resolve().parent),sources=[],pattern=REVIEW_TEST_PATTERN)
        for name in ('test_complete','test_expected_failure','test_skipped'):
            stream=StringIO()
            with self.subTest(name=name), patch.object(unittest.TestLoader,'discover',
                    return_value=unittest.TestSuite([Outcome(name)])), patch('sys.stderr',stream):
                if name=='test_complete':
                    self.assertEqual(run_fixture(request)['tests'],1)
                else:
                    with self.assertRaisesRegex(ValueError,'fixture did not pass completely'):
                        run_fixture(request)
                    self.assertIn('expected failures=1' if name=='test_expected_failure' else 'skipped=1',
                                  stream.getvalue())

    def test_registered_fixture_binds_names_not_only_the_count(self):
        from io import StringIO
        from unittest.mock import patch
        from runtime_python_trace import REVIEW_TEST_PATTERN, capture_environment, run_fixture, verify_capture_environment

        class NamedCase(unittest.TestCase):
            def test_first(self): pass
            def test_second(self): pass
            def test_replacement(self): pass

        expected=('test_first','test_second')
        request=dict(start=str(Path(__file__).resolve().parent),sources=[],pattern=REVIEW_TEST_PATTERN)
        def exercise(executed,*,without_pass=False,discovered=expected):
            actual=unittest.TextTestRunner.run
            def run(runner,suite):
                children=[NamedCase(name) for name in executed]
                if without_pass:
                    def missing(result):
                        result.startTest(children[1])
                        result.stopTest(children[1])
                    children[1].run=missing
                return actual(runner,unittest.TestSuite(children))
            with patch.object(unittest.TestLoader,'discover',
                    return_value=unittest.TestSuite([NamedCase(name) for name in discovered])), \
                    patch.object(unittest.TextTestRunner,'run',run), patch('sys.stderr',StringIO()):
                return run_fixture(request)

        healthy=exercise(expected)
        env=capture_environment(healthy,REVIEW_TEST_PATTERN)
        self.assertEqual(env['successfulTests'],[NamedCase(name).id() for name in expected])
        verify_capture_environment(env,REVIEW_TEST_PATTERN)
        for changed in (dict(env,successfulTests=[]),dict(env,successfulTests=env['successfulTests'][:1]*2)):
            with self.assertRaisesRegex(ValueError,'fixture test population'):
                verify_capture_environment(changed,REVIEW_TEST_PATTERN)
        for executed in (('test_first','test_replacement'),('test_first','test_first'),expected[::-1]):
            with self.assertRaisesRegex(ValueError,'differs from discovered test population'):
                exercise(executed)
        with self.assertRaisesRegex(ValueError,'differs from discovered test population'):
            exercise(expected,without_pass=True)
        with self.assertRaisesRegex(ValueError,'fixture test population'):
            exercise(expected,discovered=('test_first','test_first'))

class QualificationCaptureInput(unittest.TestCase):
    def test_duplicate_catalog_fields_stop_before_the_registered_entry(self):
        from unittest.mock import patch
        import json
        import qualification_capture as owner

        raw=(owner.ROOT/owner.CATALOG).read_bytes()
        marker=b'"schema": "eveos.dex.qualification-observations.v1",'
        self.assertEqual(raw.count(marker),1)
        name,row=next((name,row) for name,row in json.loads(raw)['fixtures'].items()
                      if row['collector']=='python')
        argv=[owner.SCRIPT,name,row['entry']]
        for value in (raw,raw.replace(marker,marker+marker,1)):
            with patch.object(owner.sys,'argv',argv), patch.object(owner.sys,'path',list(owner.sys.path)), \
                 patch.dict(owner.os.environ,{},clear=True), patch.object(Path,'read_bytes',return_value=value), \
                 patch.object(owner.runpy,'run_path') as entry:
                if value==raw:
                    owner.main()
                    entry.assert_called_once_with(str(owner.ROOT/row['entry']),run_name='__main__')
                else:
                    with self.assertRaisesRegex(ValueError,'Duplicate review field'):
                        owner.main()
                    entry.assert_not_called()

if __name__=='__main__':unittest.main(verbosity=2)
