"""One pinned direct-script acquisition and its named-import negative control.

The existing runtime receipt owner seals direct events. Contrast events remain
in environment metadata and are never merged into the measured row.
"""
import ast
from hashlib import sha256
import importlib
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import patch

SOURCE = 'tools/dex/test_documentation_renderer_scope.py'
SOURCE_BLOB = '07f7468f73947be82e1819862d098dfdbe8cf641'
SOURCE_SHA = '42f05f5d8cb186bc887c895f0ab020018b474df16ecbcd6dfc0599957fe40750'
PATTERN = '@renderer-direct-launcher-v1'
ROUTE = 'dex-renderer-direct-launcher'
CASE = 'MarkdownRendererScopeTest.test_cli_option_evidence_respects_literal_argv_boundaries'
MODULE = Path(SOURCE).stem
DIRECT_NAME = '__main__.' + CASE
IMPORT_NAME = MODULE + '.' + CASE
OWNER = 'tools/dex/runtime_launcher.py'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_inventory(exact):
    entry = exact.get(SOURCE)
    require(entry is not None and (entry.mode, entry.oid)==('100644', SOURCE_BLOB),
            'Launcher fixture requires its exact registered source revision')
    require(OWNER in exact, 'Launcher fixture owner is absent')


def launcher_span(raw):
    require(sha256(raw.replace(b'\r\n', b'\n')).hexdigest()==SOURCE_SHA,
            'Launcher fixture source differs from the authorized bytes')
    tree = ast.parse(raw)
    guards = [n for n in tree.body if isinstance(n, ast.If) and ast.unparse(n.test)=="__name__ == '__main__'"]
    require(len(guards)==1 and not guards[0].orelse and len(guards[0].body)==1,
            'Launcher guard differs from the registered source')
    node = guards[0].body[0]
    require(isinstance(node, ast.Expr) and ast.unparse(node.value)=='unittest.main()',
            'Launcher expression differs from the registered source')
    return [node.lineno, node.col_offset, node.end_lineno, node.end_col_offset]


def verify_events(raw, direct, contrast):
    from runtime_python_trace import code_objects, positions
    span = launcher_span(raw)
    allowed = {tuple(pos) for code in code_objects(compile(raw, '<launcher>', 'exec', dont_inherit=True))
               for pos in positions(code).values()}
    for events in (direct, contrast):
        require(isinstance(events,list) and 0<len(events)<=50000 and all(isinstance(event,list) and len(event)==5
                and all(type(n) is int for n in event[:4]) and isinstance(event[4],str) for event in events),
                'Invalid launcher route events')
        require(events==[list(event) for event in sorted(set(map(tuple,events)))]
                and all(tuple(event) in allowed for event in events), 'Launcher route events differ from exact code positions')
    calls = {'CALL', 'CALL_KW', 'CALL_FUNCTION_EX', 'CALL_FUNCTION', 'CALL_METHOD'}
    require(sum(event[:4]==span and event[4] in calls for event in direct)==1,
            'Direct route lacks the exact launcher CALL position')
    require(not any(event[:4]==span and event[4] in calls for event in contrast),
            'Named-import contrast entered the launcher CALL')


def run_launcher(request):
    from runtime_python_trace import Trace, ObservedResult, discovery_ids, completed_named_outcomes
    root = Path(__file__).resolve().parent
    local = root / Path(SOURCE).name
    require(request.get('pattern')==PATTERN and set(request)=={'start','pattern','sources'}
            and Path(request['start'])==root and Path(request['start']).resolve()==root and local.resolve()==local and local.is_file(),
            'Launcher route requires the exact owned fixture directory')
    raw = local.read_bytes()
    launcher_span(raw)
    require(request['sources']==[[SOURCE,str(local),sha256(raw).hexdigest()]],
            'Launcher capture requires its exact registered source and digest')
    require(MODULE not in sys.modules,
            'Launcher route requires a fresh isolated acquisition')
    previous_path, previous_argv = sys.path[:], sys.argv[:]
    sys.path.insert(0,str(root))
    trace_direct, trace_import = (Trace([(SOURCE,local,raw)], arm_on_line=sys.version_info[:2]>=(3,13)) for _ in range(2))
    base_runner = unittest.runner.TextTestRunner
    observed = []

    def runner_for(name):
        class ExactRunner(base_runner):
            def __init__(self,*args,**kwargs):
                kwargs['resultclass']=ObservedResult
                super().__init__(*args,**kwargs)

            def run(self,suite):
                require(list(discovery_ids(suite))==[name], 'Launcher selected a different test identity')
                result=super().run(suite)
                require(completed_named_outcomes([name],result)=={name:'PASS'},
                        'Launcher selected test did not pass completely')
                observed.append(name)
                return result
        return ExactRunner

    def direct():
        sys.argv=[str(local),CASE]
        with patch.object(unittest.runner,'TextTestRunner',runner_for(DIRECT_NAME)):
            try:
                runpy.run_path(str(local),run_name='__main__')
            except SystemExit as error:
                require(type(error.code) is int and error.code==0,'Direct launcher failed')
            else:
                raise ValueError('Direct launcher did not exit through unittest')

    def named_import():
        sys.argv=[str(local)]
        module=importlib.import_module(MODULE)
        require(Path(module.__file__).resolve()==local,'Named import resolved another source')
        suite=unittest.TestLoader().loadTestsFromName(CASE,module)
        runner_for(IMPORT_NAME)(verbosity=0).run(suite)

    try:
        trace_direct.run(direct)
        require(observed==[DIRECT_NAME] and MODULE not in sys.modules and local.read_bytes()==raw,
                'Direct route did not retain the selected identity and exact source')
        trace_import.run(named_import)
        require(observed==[DIRECT_NAME,IMPORT_NAME] and local.read_bytes()==raw,
                'Named-import route did not retain the selected identity and exact source')
        direct_events, import_events=([list(e) for e in sorted(t.events[SOURCE])] for t in (trace_direct,trace_import))
        verify_events(raw,direct_events,import_events)
        return dict(events={SOURCE:direct_events},tests=1,successfulTests=[DIRECT_NAME],pattern=PATTERN,
                    importContrast=dict(tests=1,successfulTests=[IMPORT_NAME],events=import_events))
    finally:
        sys.path[:]=previous_path
        sys.argv[:]=previous_argv
        sys.modules.pop(MODULE,None)


def verify_environment(env):
    require(env.get('registeredTestPattern')==PATTERN and env.get('captureMode')=='fresh-interpreter-direct-launcher'
            and env.get('launcherRoute')==ROUTE and type(env.get('tests')) is int and env['tests']==1
            and env.get('successfulTests')==[DIRECT_NAME], 'Launcher receipt route or selected identity differs')
    contrast=env.get('importContrast')
    require(isinstance(contrast,dict) and contrast.keys()=={'tests','successfulTests','events'}
            and type(contrast['tests']) is int and contrast['tests']==1 and contrast['successfulTests']==[IMPORT_NAME],
            'Launcher receipt named-import identity differs')


def capture_environment(data):
    require(data.get('pattern')==PATTERN, 'Launcher fixture executed a different route')
    env=dict(tests=data['tests'],successfulTests=data['successfulTests'],captureMode='fresh-interpreter-direct-launcher',
             launcherRoute=ROUTE,registeredTestPattern=PATTERN,importContrast=data['importContrast'])
    verify_environment(env)
    return env


def verify_receipt_route(repo, exact, rows, environment):
    import platform
    from cohort_populations import require_evaluator
    from snapshot import git
    validate_inventory(exact)
    verify_environment(environment)
    require(environment.get('python')==platform.python_version() and environment.get('platform'),
            'Launcher receipt requires its exact interpreter version')
    require(len(rows)==1 and (rows[0].get('path'),rows[0].get('revision'))==(SOURCE,SOURCE_BLOB),
            'Launcher receipt covers a different source population')
    for name in (OWNER,'tools/dex/runtime_python_trace.py','tools/dex/runtime_statement_evidence.py'):
        entry=exact.get(name)
        require(entry is not None, 'Launcher receipt evaluator is absent')
        require_evaluator(repo,{name:dict(mode=entry.mode,oid=entry.oid)},name)
    raw=git(repo,'cat-file','blob',SOURCE_BLOB)
    verify_events(raw,rows[0]['events'],environment['importContrast']['events'])
