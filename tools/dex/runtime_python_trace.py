"""Collect CPython opcode positions from code objects compiled from exact source bytes."""
from collections import defaultdict
import dis
from hashlib import sha256
from inspect import getattr_static
import json
import os
from pathlib import Path
import sys
import threading
from types import CodeType, FunctionType
import unittest
OPTIMIZATION = {'CACHE','COPY_FREE_VARS','EXTENDED_ARG','NOP','RESUME','RETURN_GENERATOR'}
def code_objects(root):
    yield root
    for child in root.co_consts:
        if isinstance(child,CodeType):
            yield from code_objects(child)
def code_key(code):
    return code,code.co_linetable,code.co_exceptiontable
def positions(code):
    result = {}
    for instruction in dis.get_instructions(code):
        if instruction.opname in OPTIMIZATION:
            continue
        position = instruction.positions
        if None not in (position.lineno,position.col_offset,position.end_lineno,position.end_col_offset):
            start = (position.lineno,position.col_offset)
            end = (position.end_lineno,position.end_col_offset)
            if start < end:
                result[instruction.offset] = (*start,*end,instruction.opname)
    return result
class _OwnedTraceChain:
    """Dispatch a frame to each active owned collector that independently binds its exact code."""
    def __init__(self, collectors):
        self.collectors = collectors
    @classmethod
    def attach(cls, collector, previous):
        owner, method = getattr(previous,'__self__',None), getattr(previous,'__func__',None)
        if previous is None:
            return collector.tracer
        if isinstance(owner,_TraceSession) and method is _TraceSession.tracer:
            prior=(owner,)
        elif isinstance(owner,cls) and method is cls.tracer:
            prior=owner.collectors
        else:
            raise ValueError('An existing trace session would interfere with the acquisition')
        collectors=tuple(dict.fromkeys((collector,*prior)))
        return collector.tracer if len(collectors)==1 else cls(collectors).tracer
    def tracer(self, frame, event, arg):
        callbacks=[callback for collector in self.collectors
                   if (callback:=collector.tracer(frame,event,arg)) is not None]
        if len(callbacks)<2:
            return callbacks[0] if callbacks else None
        def both(inner, kind, value):
            for callback in callbacks:
                callback(inner,kind,value)
            return both
        return both
class _TraceSession:
    """Expire inherited worker callbacks independently for each acquisition."""
    def __init__(self, collector):
        self.collector = collector
        self.owner = threading.get_ident()
        self.lock = threading.Lock()
    def close(self):
        with self.lock:
            self.collector = None
    def tracer(self, frame, event, _):
        collector = self.collector
        if collector is None or event!='call':
            return None
        key = os.path.normcase(frame.f_code.co_filename)
        if key not in collector.allowed:
            return None
        path,exact = collector.allowed[key]
        candidates = exact.get(code_key(frame.f_code))
        if candidates is None:
            return None
        frame.f_trace_lines = collector.arm_on_line
        frame.f_trace_opcodes = True
        local_owner = threading.get_ident() == self.owner
        observed = collector.events[path] if local_owner else None

        def local(inner, kind, _):
            if kind=='line' and collector.arm_on_line and self.collector is not None:
                inner.f_trace_opcodes = True
            if kind=='opcode':
                position = candidates.get(inner.f_lasti)
                if position is not None:
                    if local_owner:
                        if self.collector is not None:
                            observed.add(position)
                    else:
                        with self.lock:
                            if self.collector is not None:
                                self.collector.events[path].add(position)
            return local

        return local

class Trace:
    def __init__(self, sources, flags=0, *, arm_on_line=False):
        if sys.implementation.name!='cpython' or sys.version_info[:2]<(3,11):
            raise ValueError('Exact Python opcode positions require CPython 3.11 or later')
        self.arm_on_line = arm_on_line
        self.allowed = {}
        self.events = defaultdict(set)
        for path,absolute,source in sources:
            filename = str(absolute)
            normal = os.path.normcase(filename)
            codes = code_objects(compile(source,filename,'exec',flags=flags,dont_inherit=True))
            self.allowed[normal] = path,{code_key(code):positions(code) for code in codes}

    # threading.settrace is process-wide. Only same-thread nesting has a
    # well-defined restore order. Waiting here could deadlock a joining fixture.
    _ownership = threading.RLock()

    def run(self, fixture):
        if not self._ownership.acquire(blocking=False):
            raise ValueError('Concurrent Python trace owners cannot share the thread hook')
        try:
            return self._acquire(fixture)
        finally:
            self._ownership.release()

    def _acquire(self, fixture):
        previous, previous_thread = sys.gettrace(),threading.gettrace()
        session = _TraceSession(self)
        active=_OwnedTraceChain.attach(session,previous)
        future_threads=_OwnedTraceChain.attach(session,previous_thread)
        frame = sys._getframe()
        old_opcodes = frame.f_trace_opcodes
        try:
            threading.settrace(future_threads)
            # Install the callback before arming opcodes. CPython 3.12.3 can
            # otherwise crash when a previous worker still has tracing active.
            sys.settrace(active)
            frame.f_trace_opcodes = True
            sys.settrace(active)
            return fixture()
        finally:
            session.close()
            # CPython 3.12.3 can crash removing a trace with an opcode request
            # still armed on this frame while another traced worker survives.
            frame.f_trace_opcodes = False
            try:
                sys.settrace(previous)
            finally:
                threading.settrace(previous_thread)
                frame.f_trace_opcodes = old_opcodes

def match(units, events):
    at_start = defaultdict(list)
    returns = []
    for event in events:
        if not (isinstance(event,list) and len(event)==5 and all(type(value) is int and value>=0 for value in event[:4])
                and isinstance(event[4],str) and event[4] not in OPTIMIZATION
                and tuple(event[:2])<tuple(event[2:4])):
            raise ValueError('Invalid Python opcode position')
        at_start[tuple(event[:2])].append(event)
        if event[4] in ('RETURN_VALUE','RETURN_CONST'):
            returns.append(event)
    statement_spans = {(u['line'],u['column'],u['endLine'],u['endColumn']):u
                       for u in units if u.get('entryExpression')}
    result = {}
    for unit in units:
        start = (unit['line'],unit['column'])
        end = (unit['endLine'],unit['endColumn'])
        candidates = [event for event in at_start[start] if tuple(event[2:4])<=end
                      and (event[4] not in ('RETURN_VALUE','RETURN_CONST') or unit['kind']=='Return')]
        if unit['kind']=='Return':
            candidates.extend(event for event in returns if start<=tuple(event[:2]) and tuple(event[2:4])<=end)
        if entry := unit.get('entryExpression'):
            # CPython can omit every Try keyword along a chain of first protected children.
            # Follow only AST entry links; containment alone is never an execution witness.
            owner, span = unit, entry
            while True:
                candidates.extend(event for event in at_start[tuple(span[:2])]
                                  if tuple(event[2:4])<=tuple(span[2:4])
                                  and (event[4] not in ('RETURN_VALUE','RETURN_CONST') or unit['kind']=='Return'))
                if owner['kind']!='Try':
                    break
                owner = statement_spans.get(tuple(span))
                if not owner:
                    break
                child = owner['entryExpression']
                if child==span or not (tuple(span[:2])<=tuple(child[:2])<tuple(child[2:4])<=tuple(span[2:4])):
                    break
                span = child
        if candidates:
            result[unit['ordinal']] = min(candidates)
    return result

REVIEW_TEST_PATTERN = 'test_cell_review_policy.py'
DEX_TEST_PATTERNS = {
    'dex-cohort-review': 'test_cell_review.py',
    'dex-independent-review': REVIEW_TEST_PATTERN,
    'dex-bulk-review': 'test_bulk_assessment.py',
    'dex-clause-review': 'test_clause_evidence.py',
    'dex-documentation-renderer-review': 'test_documentation_renderer_scope.py',
    'dex-flow-review': 'test_flow_evidence.py',
}
MAX_PYTHON_TESTS = 4096

def _test_identity(test):
    # Static checks must not execute testcase identity machinery during discovery.
    cls=type(test)
    bases=type.__dict__['__mro__'].__get__(cls)
    owner=unittest.FunctionTestCase if any(c is unittest.FunctionTestCase for c in bases) else unittest.TestCase
    if (type(cls) is not type or not any(c is unittest.TestCase for c in bases)
            or getattr_static(test,'id',None) is not owner.id
            or getattr_static(test,'__getattribute__',None) is not object.__getattribute__
            or getattr_static(test,'__getattr__',None) is not None
            or getattr_static(test,'__class__',None) is not object.__dict__['__class__']):
        raise ValueError('Python fixture overrides its discovered test identity')
    if owner is unittest.FunctionTestCase:
        function=getattr_static(test,'_testFunc',None)
        if type(function) is FunctionType:
            return function.__name__
    else:
        parts=(getattr_static(cls,'__module__',None),cls.__qualname__,getattr_static(test,'_testMethodName',None))
        if all(type(part) is str for part in parts):
            return '.'.join(parts)
    raise ValueError('Unsupported Python fixture test identity components')

def discovery_ids(suite, depth=0):
    if any(c is unittest.TestCase for c in type.__dict__['__mro__'].__get__(type(suite))):
        yield _test_identity(suite)
    elif depth<16 and type(suite) is unittest.TestSuite and type(children:=getattr_static(suite,'_tests',None)) is list:
        for child in children:
            yield from discovery_ids(child,depth+1)
    else:
        raise ValueError('Unexpected Python unittest discovery shape')

def test_population(names, count):
    if (not isinstance(names,list) or type(count) is not int or not 0<count<=MAX_PYTHON_TESTS
            or len(names)!=count or not all(isinstance(name,str) and 0<len(name)<=512 and name.isprintable()
                                           for name in names) or len(set(names))!=count):
        raise ValueError('Invalid Python fixture test population')
    return names
class ObservedResult(unittest.TextTestResult):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.started, self.passed = [], []

    def startTest(self,test):
        if len(self.started)>=MAX_PYTHON_TESTS:
            raise ValueError('Python runtime test population exceeds its bound')
        self.started.append(_test_identity(test))
        super().startTest(test)

    def addSuccess(self,test):
        if len(self.passed)>=MAX_PYTHON_TESTS:
            raise ValueError('Python passing test population exceeds its bound')
        self.passed.append(_test_identity(test))
        super().addSuccess(test)
def completed_named_outcomes(names, result):
    """Classify an observed passing execution; missing or ambiguous outcomes abstain."""
    if getattr(result,'evidence_invalid',False) or not result.wasSuccessful() or result.started != names or result.testsRun != len(names):
        return None
    try:
        identity = getattr(result, 'evidence_case_id', _test_identity)
        terminal = [(name, 'PASS') for name in result.passed]
        for cases, state in ((result.skipped, 'SKIPPED'), (result.expectedFailures, 'EXPECTED_FAILURE')):
            terminal.extend((identity(test), state) for test, _ in cases)
        seen = test_population([name for name, _ in terminal], result.testsRun)
    except (TypeError, ValueError, AttributeError, KeyError):
        return None
    if set(seen) != set(names):
        return None
    return dict(sorted(terminal))
def verify_capture_environment(environment, pattern):
    if pattern=='@renderer-continue-transfer-v1':
        from runtime_continue import verify_environment
        return verify_environment(environment)
    if any(key in environment for key in ('continueRoute','typedContinue')) or environment.get('captureMode')=='fresh-interpreter-continue-transfer':
        raise ValueError('Continue evidence requires its registered route')
    if pattern=='@renderer-direct-launcher-v1':
        from runtime_launcher import verify_environment
        return verify_environment(environment)
    if environment.get('captureMode')=='fresh-interpreter-direct-launcher' or any(key in environment for key in ('launcherRoute','importContrast')) or environment.get('registeredTestPattern')!=pattern:
        raise ValueError('Python receipt discovery scope differs')
    test_population(environment.get('successfulTests'),environment.get('tests'))
def capture_environment(data, pattern):
    if pattern=='@renderer-continue-transfer-v1':
        from runtime_continue import capture_environment as continue_environment
        return continue_environment(data)
    if pattern=='@renderer-direct-launcher-v1':
        from runtime_launcher import capture_environment as launcher_environment
        return launcher_environment(data)
    if data['pattern']!=(pattern or 'test*.py'):
        raise ValueError('Python fixture executed a different discovery pattern')
    names = test_population(data.get('successfulTests'),data.get('tests'))
    return dict(tests=len(names),successfulTests=names,captureMode='fresh-interpreter',
                **({'registeredTestPattern':pattern} if pattern else {}))
def run_fixture(request):
    pattern=request.get('pattern','test*.py')
    if pattern=='@renderer-continue-transfer-v1':
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        from runtime_continue import run_continue
        return run_continue(request)
    if pattern=='@renderer-direct-launcher-v1':
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        from runtime_launcher import run_launcher
        return run_launcher(request)
    if pattern!='test*.py' and (pattern not in DEX_TEST_PATTERNS.values() or Path(request['start']).resolve()!=Path(__file__).resolve().parent):
        raise ValueError('Unregistered Python fixture discovery pattern')
    sources = []
    for path, file, digest in request['sources']:
        local = Path(file)
        raw = local.read_bytes()
        if sha256(raw).hexdigest()!=digest:
            raise ValueError('Python source changed before fixture startup: '+path)
        sources.append((path,local,raw))
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    trace = Trace(sources)

    def discover():
        from itertools import islice
        suite = unittest.TestLoader().discover(request['start'],pattern=pattern)
        names = list(islice(discovery_ids(suite),MAX_PYTHON_TESTS+1))
        test_population(names,len(names))
        result = unittest.TextTestRunner(verbosity=0,resultclass=ObservedResult).run(suite)
        return names,result

    names,result = trace.run(discover)
    if not result.wasSuccessful() or result.skipped or result.expectedFailures or not result.testsRun:
        raise ValueError('Instrumented Python fixture did not pass completely')
    if result.passed!=names or completed_named_outcomes(names,result)!=dict.fromkeys(names,'PASS'):
        raise ValueError('Python fixture execution differs from discovered test population')
    return dict(events={path:sorted(events) for path,events in trace.events.items()},tests=result.testsRun,
                pattern=pattern,successfulTests=names)
def _case_sites(raw, events):
    """Intersect the suite's events with exact assertion CALL spans in this interpreter."""
    import ast
    try:
        tree = ast.parse(raw)
        codes = code_objects(compile(raw, '<receipt>', 'exec', dont_inherit=True))
    except (ValueError, SyntaxError, RecursionError):
        return {}, set()
    observed = {tuple(event) for event in events if event[-1] in ('CALL', 'CALL_KW', 'CALL_FUNCTION_EX')}
    owners = defaultdict(set)
    for code in codes:
        for position in positions(code).values():
            if position in observed:
                owners[position].add(code.co_qualname)
    calls = defaultdict(list)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            calls[node.lineno, node.col_offset].append((node.lineno, node.col_offset, node.end_lineno, node.end_col_offset))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            func = node.func
            if isinstance(func.value, ast.Name) and func.value.id == 'self' and func.attr.startswith('assert'):
                calls[node.lineno, func.attr].append((node.lineno, node.col_offset, node.end_lineno, node.end_col_offset))
    return calls, {(next(iter(names)), pos[:4]) for pos, names in owners.items() if len(names) == 1}
def verified_test_links(repo, entries, receipts):
    """Advisory only. Caller has verified these exact receipts and measured every row."""
    from pathlib import PurePosixPath
    import platform
    from relationships import resolve
    from flow_evidence import written_target_assertions
    from runtime_statement_evidence import PYTHON_FIXTURES, PYTHON_SUBSETS
    from snapshot import git

    if not receipts:
        return {}
    objects = {e.path:e for e in entries if e.mode in ('100644','100755')}
    links = {}
    cache, pairs = {}, {}

    def read(path):
        if path not in cache:
            cache[path] = git(repo, 'cat-file', 'blob', objects[path].oid)
        return cache[path]

    for digest, raw in receipts:
        doc = json.loads(raw)
        fixture = doc['fixture']
        if fixture not in PYTHON_FIXTURES:
            continue
        env = doc['environment']
        if (env.get('captureMode') != 'fresh-interpreter' or env.get('python') != platform.python_version()
                or sys.implementation.name != 'cpython' or not env.get('platform')):
            continue
        root = PurePosixPath(PYTHON_FIXTURES[fixture])
        pattern = PYTHON_SUBSETS.get(fixture)
        successful = set(env['successfulTests'])
        rows = {r['path']:r for r in doc['cells'] if r['path'].endswith('.py')
                and PurePosixPath(r['path']).parent == root and (objects[r['path']].size or 0) <= 262144}
        for test, test_row in sorted(rows.items()):
            filename = PurePosixPath(test)
            if not filename.match(pattern or 'test*.py') or not filename.stem.isidentifier():
                continue
            source = read(test)
            calls, reached = _case_sites(source, test_row['events'])
            for path, target in sorted(rows.items()):
                module = PurePosixPath(path).stem
                if (not module.isidentifier() or module.encode() not in source
                        or resolve(objects, test, module) != [path]):
                    continue
                if (path,test) not in pairs:
                    pairs[path,test] = written_target_assertions(read(path), source, module)
                for case, symbol, line, assertion, imported, invoked, column in pairs[path,test]:
                    name = f'{filename.stem}.{case}'
                    if name not in successful:
                        continue
                    method = assertion.split(' via ')[0].split('(')[0]
                    def observed_span(coordinates):
                        spans = calls.get(coordinates, ())
                        if len(spans) == 1 and (case, spans[0]) in reached:
                            return list(spans[0])
                        return None

                    site = observed_span((line, method))
                    # Callable-form guards pass a name into unittest, with no direct
                    # invocation at that operand. Never substitute the outer CALL.
                    target_call = None if assertion.endswith(' callable') else observed_span((invoked, column))
                    key = path, target['revision']
                    group = links.setdefault(key,dict(scope='SAME_CAPTURE_TEST_NAME_AND_WRITTEN_TARGET',
                        observations=[],omitted=0, sensitivity='UNKNOWN', completeProtection='UNKNOWN',
                        limits='Suite-level CALL entry only. No per-invocation causality, result or exception origin.'))
                    if len(group['observations']) >= 64:
                        group['omitted'] += 1
                        continue
                    group['observations'].append(dict(receiptSha256=digest,fixture=fixture,
                        test=test,testRevision=test_row['revision'],successfulTest=name,
                        symbol=symbol,importLine=imported,targetSite=[invoked,column],assertion=assertion,
                        targetCallSpan=target_call,targetCall='OBSERVED_IN_SUITE' if target_call else 'UNKNOWN',
                        assertionLine=line,assertionCallSpan=site,
                        assertionCall='OBSERVED_IN_SUITE' if site else 'UNKNOWN'))
    return links

if __name__=='__main__':
    # Test modules import the same class so nested collectors can restore this trace.
    sys.modules['runtime_python_trace'] = sys.modules[__name__]
    request_path, result_path = (Path(arg) for arg in sys.argv[1:])
    data = run_fixture(json.loads(request_path.read_bytes()))
    with result_path.open('x',encoding='utf-8') as output:
        json.dump(data,output,sort_keys=True)
