"""Pinned Renderer Continue acquisition; typed transfer is not a position event."""
import ast
import dis
from hashlib import sha256
import marshal
from pathlib import Path
import sys
import threading
import unittest

from runtime_launcher import SOURCE, SOURCE_BLOB, SOURCE_SHA, CASE, MODULE, IMPORT_NAME, require

OWNER = 'tools/dex/runtime_continue.py'
PATTERN = '@renderer-continue-transfer-v1'
ROUTE = 'dex-renderer-continue-transfer'
SCHEMA = 'eveos.dex.renderer-continue-transfer.v1'
PYTHON = '3.12.3'
SPAN = [213, 20, 213, 28]
CODE_SHA = '327871838623d60680c2fefafce86f61647ce8a8361ef96703c42c9a5ad725ff'
OFFSETS = (314, 316, 318, 320, 322, 330, 332, 158)
OPS = ('NOP', 'LOAD_CONST', 'LOAD_CONST', 'LOAD_CONST', 'CALL', 'POP_TOP', 'JUMP_BACKWARD', 'FOR_ITER')
ARGUMENT = '"--" --draft'


def validate_inventory(exact):
    from runtime_launcher import validate_inventory as launcher_inventory
    launcher_inventory(exact)
    require(OWNER in exact and exact[OWNER].mode == '100644', 'Continue evaluator is absent')


def compiler_digest(code):
    return sha256(marshal.dumps((code.co_code, code.co_linetable, code.co_exceptiontable,
                                 code.co_firstlineno, code.co_qualname))).hexdigest()


def exact_compiler(raw, filename):
    from runtime_python_trace import code_objects
    require(sys.implementation.name == 'cpython' and sys.version_info[:3] == (3,12,3)
            and sys.flags.optimize == 0, 'Continue fixture requires stock CPython 3.12.3')
    require(sha256(raw.replace(b'\r\n', b'\n')).hexdigest() == SOURCE_SHA,
            'Continue fixture requires exact Renderer source')
    tree = ast.parse(raw)
    methods = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == CASE.split('.')[-1]]
    require(len(methods) == 1, 'Continue method is ambiguous')
    sites = [n for n in ast.walk(methods[0]) if isinstance(n, ast.Continue)]
    require(len(sites) == 1 and [sites[0].lineno, sites[0].col_offset, sites[0].end_lineno,
            sites[0].end_col_offset] == SPAN, 'Continue authored site differs')
    codes = [c for c in code_objects(compile(raw, filename, 'exec', dont_inherit=True)) if c.co_qualname == CASE]
    require(len(codes) == 1 and compiler_digest(codes[0]) == CODE_SHA, 'Continue compiler code differs')
    code = codes[0]
    instructions = list(dis.get_instructions(code))
    lookup = {i.offset:i for i in instructions}
    require(all(o in lookup for o in OFFSETS), 'Continue compiled offsets differ')
    require(tuple(lookup[o].opname for o in OFFSETS) == OPS, 'Continue compiled instructions differ')
    p = lookup[OFFSETS[0]].positions
    start = instructions.index(lookup[OFFSETS[0]])
    require([p.lineno,p.col_offset,p.end_lineno,p.end_col_offset] == SPAN
            and tuple(i.offset for i in instructions[start:start+7]) == OFFSETS[:-1]
            and lookup[332].argval == 158 and lookup[158].opname == 'FOR_ITER',
            'Continue compiled transfer is not the exact loop edge')
    return code, lookup


def transfer_matches(rows):
    """Pure narrow causal recognizer; never generates a generic NOP position."""
    require(isinstance(rows,list) and len(rows) <= 2000, 'Invalid ordered Continue trace')
    for r in rows:
        require(isinstance(r,dict) and r.keys() == {'frame','iteration','offset','instruction','args'}
                and all(type(r[k]) is int and r[k]>=0 for k in ('frame','iteration','offset'))
                and isinstance(r['instruction'],str) and (r['args'] is None or isinstance(r['args'],str)),
                'Malformed Continue event')
    found=[]
    for i in range(len(rows)-len(OFFSETS)+1):
        part=rows[i:i+len(OFFSETS)]
        if tuple(r['offset'] for r in part)!=OFFSETS or tuple(r['instruction'] for r in part)!=OPS:
            continue
        head,tail=part[0],part[-1]
        if head['frame']<1 or head['iteration']<1 or head['args']!=ARGUMENT:
            continue
        if all((r['frame'],r['iteration'],r['args'])==(head['frame'],head['iteration'],ARGUMENT) for r in part[:-1]) and (tail['frame'],tail['iteration'],tail['args'])==(head['frame'],head['iteration']+1,ARGUMENT):
            found.append(part)
    return found


def verify_ordered(raw, record):
    from runtime_python_trace import positions
    code,lookup=exact_compiler(raw,'<continue-receipt>')
    require(isinstance(record,dict) and record.keys()=={'schema','compilerCodeDigest','span','orderedEvents','witness'}
            and record['schema']==SCHEMA and record['compilerCodeDigest']==CODE_SHA and record['span']==SPAN,
            'Invalid typed Continue receipt')
    rows=record['orderedEvents']
    matches=transfer_matches(rows)
    require(len(matches)==1 and record['witness']==matches[0], 'No unique exact Continue transfer')
    require(rows and rows[0]['offset']==4 and rows[-1]['instruction']=='RETURN_CONST', 'Incomplete selected method trace')
    iteration=0
    for r in rows:
        offset=r['offset']
        iteration+=offset==158
        require(r['frame']==1 and r['iteration']==iteration and offset in lookup
                and lookup[offset].opname==r['instruction'], 'Continue trace frame, iteration or opcode differs')
    fallthrough=[r for r in rows if r['instruction']=='UNPACK_SEQUENCE' and lookup[r['offset']].positions.lineno==214]
    require(iteration==12 and len({r['iteration'] for r in fallthrough})==len(fallthrough)==10
            and all(r['iteration']!=matches[0][0]['iteration'] for r in fallthrough),
            'Continue trace lacks separate ordinary fallthrough controls')
    allowed=positions(code)
    return [list(e) for e in sorted({allowed[r['offset']] for r in rows if r['offset'] in allowed})]


def run_continue(request):
    from runtime_python_trace import ObservedResult, discovery_ids, completed_named_outcomes
    root=Path(__file__).resolve().parent
    local=root/Path(SOURCE).name
    require(request.get('pattern')==PATTERN and set(request)=={'start','pattern','sources'}
            and Path(request['start'])==root and local.resolve()==local and local.is_file(), 'Continue route differs')
    raw=local.read_bytes()
    require(request['sources']==[[SOURCE,str(local),sha256(raw).hexdigest()]], 'Continue source request differs')
    code,lookup=exact_compiler(raw,str(local))
    require(MODULE not in sys.modules and sys.gettrace() is None and threading.gettrace() is None,
            'Continue acquisition requires a fresh interpreter')
    rows=[]; frames=0; owner=threading.get_ident()
    def trace(frame,event,arg):
        nonlocal frames
        if event!='call' or frame.f_code.co_qualname!=CASE or Path(frame.f_code.co_filename).resolve()!=local:
            return None
        require(threading.get_ident()==owner and frame.f_code==code and compiler_digest(frame.f_code)==CODE_SHA,
                'Continue runtime code identity differs')
        frames+=1; key=frames; iteration=0
        frame.f_trace_lines=False; frame.f_trace_opcodes=True
        def observe(f,e,a):
            nonlocal iteration
            if e=='opcode':
                op=lookup[f.f_lasti]; iteration+=op.offset==158
                require(len(rows)<2000,'Continue trace exceeded bound')
                rows.append(dict(frame=key,iteration=iteration,offset=op.offset,instruction=op.opname,args=f.f_locals.get('args')))
            return observe
        return observe
    prev=sys.path[:]; frame=sys._getframe(); old=frame.f_trace_opcodes
    try:
        sys.path.insert(0,str(root)); sys.settrace(trace); frame.f_trace_opcodes=True; sys.settrace(trace)
        suite=unittest.defaultTestLoader.loadTestsFromName(IMPORT_NAME)
        require(list(discovery_ids(suite))==[IMPORT_NAME], 'Continue selected identity differs')
        result=unittest.TextTestRunner(verbosity=0,resultclass=ObservedResult).run(suite)
        require(completed_named_outcomes([IMPORT_NAME],result)=={IMPORT_NAME:'PASS'}, 'Continue selected test did not pass')
    finally:
        frame.f_trace_opcodes=False; sys.settrace(None); frame.f_trace_opcodes=old
        sys.path[:]=prev; sys.modules.pop(MODULE,None)
    require(frames==1 and local.read_bytes()==raw, 'Continue source or method frame changed')
    matches=transfer_matches(rows)
    require(len(matches)==1,'Continue transfer absent or ambiguous')
    typed=dict(schema=SCHEMA,compilerCodeDigest=CODE_SHA,span=SPAN,orderedEvents=rows,witness=matches[0])
    events=verify_ordered(raw,typed)
    return dict(events={SOURCE:events},tests=1,successfulTests=[IMPORT_NAME],pattern=PATTERN,typedContinue=typed)


def verify_environment(env):
    require(env.get('registeredTestPattern')==PATTERN and env.get('captureMode')=='fresh-interpreter-continue-transfer'
            and env.get('continueRoute')==ROUTE and type(env.get('tests')) is int and env['tests']==1
            and env.get('successfulTests')==[IMPORT_NAME] and isinstance(env.get('typedContinue'),dict)
            and not {'launcherRoute','importContrast'} & env.keys(), 'Continue route or named identity differs')


def capture_environment(data):
    require(data.get('pattern')==PATTERN,'Continue fixture executed a different route')
    env=dict(tests=data['tests'],successfulTests=data['successfulTests'],captureMode='fresh-interpreter-continue-transfer',
             continueRoute=ROUTE,registeredTestPattern=PATTERN,typedContinue=data['typedContinue'])
    verify_environment(env)
    return env


def verify_receipt_route(repo, exact, rows, environment):
    from cohort_populations import require_evaluator
    from snapshot import git
    validate_inventory(exact); verify_environment(environment)
    require(environment.get('python')==PYTHON and environment.get('platform'), 'Continue receipt compiler differs')
    require(len(rows)==1 and (rows[0].get('path'),rows[0].get('revision'))==(SOURCE,SOURCE_BLOB),
            'Continue receipt source population differs')
    for name in (OWNER,'tools/dex/runtime_launcher.py','tools/dex/runtime_python_trace.py','tools/dex/runtime_statement_evidence.py'):
        entry=exact.get(name)
        require(entry is not None,'Continue receipt evaluator is absent')
        require_evaluator(repo,{name:dict(mode=entry.mode,oid=entry.oid)},name)
    events=verify_ordered(git(repo,'cat-file','blob',SOURCE_BLOB),environment['typedContinue'])
    require(rows[0]['events']==events,'Continue typed trace differs from ordinary position events')
    return dict(kind='CONTINUE_CONTROL_TRANSFER',span=SPAN,compilerCodeDigest=CODE_SHA,
                sequence=environment['typedContinue']['witness'],ordinaryPositionCredit=False)


def verify_measurement(measurement, ordinary):
    require(measurement['language']=='python' and len(measurement['units'])==257,
            'Continue measurement population differs')
    units=[u for u in measurement['units'] if u['kind']=='Continue' and
           [u['line'],u['column'],u['endLine'],u['endColumn']]==SPAN]
    require(len(units)==1 and units[0]['ordinal']==156 and units[0]['observation']!='DIRECTLY_UNREACHABLE'
            and 'statement-156' not in ordinary, 'Continue typed measurement differs from exact abstention')
    return 'statement-156'
