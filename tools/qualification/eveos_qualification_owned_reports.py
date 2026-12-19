"""Timing evidence owned by one native qualification gate."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
if __package__:
    from .eveos_named_unittest import LOGICAL_ARGV, seal_named_unittest_artifact
else:
    from eveos_named_unittest import LOGICAL_ARGV, seal_named_unittest_artifact

_RELATIVE = Path('data/runtime/smoke-results/timed-qualification')
_NAME = re.compile(r'[a-z0-9-]{1,80}-[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\.json')

def child_environment(root, evidence, label, fresh):
    root, evidence = root.resolve(), evidence.absolute()
    if (evidence.parent != root/_RELATIVE or evidence.resolve() != evidence
            or re.fullmatch(r'[a-z0-9-]+', label) is None):
        raise ValueError('Invalid timed child evidence owner')
    directory = evidence/f'{label}.child-reports'
    directory.mkdir(exist_ok=False)
    env = {k: v for k, v in os.environ.items()
           if k.upper() not in ('EVEOS_TIMED_CHILD_REPORT_DIR','EVEOS_EVENT_BUS_OWNED_RUN')}
    env['EVEOS_TIMED_CHILD_REPORT_DIR'] = str(directory)
    if fresh:
        env['EVEOS_REQUIRE_FRESH_SMOKES'] = '1'
    return env, directory

def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('Duplicate owned report field')
    return result

def _event_bus_case_report(data, filename):
    """Validate this smoke's actual assertion rows, not quiet-child timing or browser coverage."""
    if (not re.fullmatch(r'scraper-event-bus-boot-[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\.json', filename)
            or data.get('name') != 'scraper-event-bus-boot'):
        return False
    cases, status, ok = data.get('cases'), data.get('status'), data.get('ok')
    active = data.get('activeFallback')
    order = ('normal', 'emergency')
    if (not isinstance(cases, list) or len(cases) > 2 or type(ok) is not bool
            or 'activeFallback' not in data or active not in (None, *order[max(0,len(cases)-1):len(cases)+1])):
        return False
    for fallback, case in zip(order, cases):
        if (not isinstance(case, dict) or set(case) != {'fallback','preservedListeners','aliases','errors'}
                or case['fallback'] != fallback or case['preservedListeners'] is not True
                or case['aliases'] is not True or type(case['errors']) is not int or case['errors'] != 0):
            return False
    if status == 'PASS':
        return ok and len(cases) == 2 and active is None and 'error' not in data
    if status == 'FAIL':
        return not ok and isinstance(data.get('error'), str) and bool(data['error'])
    return status == 'INCOMPLETE' and not ok and 'error' not in data and len(cases) < 2


def owned_reports(root, directory, *, cases=None):
    """No shared latest.json or timestamp attribution, even when none exist."""
    root, directory = root.resolve(), directory.absolute()
    if directory.resolve() != directory or directory.parent.parent != root/_RELATIVE:
        return []
    output = []
    for path in sorted(directory.glob('*.json'))[:64]:
        try:
            if not _NAME.fullmatch(path.name) or path.is_symlink() or path.resolve().parent != directory:
                continue
            with path.open('rb') as stream:
                raw = stream.read(2 * 1024 * 1024 + 1)
            if len(raw) > 2 * 1024 * 1024: continue
            doc = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique)
            if (cases is not None and isinstance(doc,dict) and doc.get('schema')=='eveos.scraper-event-bus-cases.v1'
                    and _event_bus_case_report(doc,path.name)):
                cases.append({'path':str(path.relative_to(root)), 'bytes':len(raw),
                              'sha256':hashlib.sha256(raw).hexdigest(),
                              **{k:doc[k] for k in ('schema','name','status','ok','activeFallback','cases')}})
                continue
            if (not isinstance(doc, dict) or doc.get('schema') != 'eveos.quiet-child-suite.v1'
                    or not isinstance(doc.get('name'), str) or not path.name.startswith(doc['name']+'-')
                    or type(doc.get('totalSeconds')) not in (int, float) or not isinstance(doc.get('results'), list)
                    or any(not isinstance(row,dict) or not isinstance(row.get('id'),str)
                           or type(row.get('seconds')) not in (int,float) for row in doc['results'])):
                continue
            output.append({'path':str(path.relative_to(root)),'name':doc['name'],'bytes':len(raw),
                           'sha256':hashlib.sha256(raw).hexdigest(),
                           'totalSeconds':doc['totalSeconds'],'results':doc['results']})
        except (OSError, ValueError, RuntimeError):
            continue
    return output


def _dex_parser_issue(root, label, python, environment, *, witness=None):
    """Resolve the pinned parser for this private child environment before gate launch."""
    if label!='dex-contracts':
        return None
    configured=environment.get('DEX_TEST_PARSER')
    if not configured:
        return 'Set DEX_TEST_PARSER to the existing pinned Acorn file before running DEX contracts.'
    try:
        result=subprocess.run([python,'-B',str(root/'tools/dex/dex.py'),'verify-flow-parser','--flow-parser',configured],
                              cwd=root,env=environment,capture_output=True,text=True,timeout=10)
    except (OSError,ValueError,subprocess.TimeoutExpired):
        return 'DEX parser validation could not run.'
    if result.returncode==0:
        try:
            verified=json.loads(result.stdout)
            path=verified.get('path') if isinstance(verified,dict) else None
            digest=verified.get('sha256') if isinstance(verified,dict) else None
            if (isinstance(path,str) and Path(path).is_absolute() and verified.get('status')=='DEX_FLOW_PARSER_OK'
                    and isinstance(digest,str) and re.fullmatch(r'[0-9a-f]{64}',digest)):
                environment['DEX_TEST_PARSER']=path
                if witness is not None:
                    witness['verifiedParserSha256']=digest
                return None
        except (ValueError,TypeError):
            pass
    detail=result.stderr.strip()
    if detail in {
            'DEX_ERROR: DEX parser file is unavailable','DEX_ERROR: DEX parser hash mismatch'}:
        return detail.removeprefix('DEX_ERROR: ')+'. Set DEX_TEST_PARSER to the pinned Acorn file.'
    return 'DEX parser validation failed. Set DEX_TEST_PARSER to the pinned Acorn file.'


def named_command_evidence(root, label, argv, env):
    if label != 'dex-contracts':
        return None, {}
    if tuple(argv) != (sys.executable, *LOGICAL_ARGV[1:]):
        return 'Named DEX gate requires the stock discovery command.', {}
    if sys.implementation.name != 'cpython' or sys.version_info[:2] < (3, 12):
        return 'Named DEX gate requires the qualified CPython 3.12 or later runtime.', {}
    inputs = ('tools/qualification/eveos_named_unittest.py', 'tools/dex/dex.py',
              'tools/dex/runtime_python_trace.py', 'tools/dex/test_dex.py')
    try:
        subprocess.run(['git', 'ls-files', '--error-unmatch', '--', *inputs], cwd=root,
                       capture_output=True, check=True, timeout=10)
        for name in inputs:
            path = root / name
            if not path.is_file() or path.resolve(strict=True) != path:
                return 'Named DEX source or maintained suite is not installed.', {}
    except (OSError, ValueError, subprocess.SubprocessError):
        return 'Named DEX source or maintained suite is not installed.', {}
    witness = {}
    issue = _dex_parser_issue(root, label, argv[0], env, witness=witness)
    return (issue, {}) if issue else (None, dict(logicalArgv=list(LOGICAL_ARGV), **witness))


def bind_named_result(result, directory, witness):
    if witness:
        result['commandEvidence'] = witness
        if result['status'] == 'PASS':
            if seal := seal_named_unittest_artifact(directory):
                result['namedUnittestOutcomes'] = seal
            else:
                result.update(status='HELD', reason='Named DEX outcome artifact missing or invalid.')
