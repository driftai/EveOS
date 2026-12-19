"""Validate the named DEX command and seal its gate-owned results."""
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
    witness = {}
    issue = _dex_parser_issue(root, label, argv[0], env, witness=witness)
    if issue:
        return issue, {}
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
    return None, witness


def bind_named_result(result, directory, witness):
    if witness:
        result['commandEvidence'] = witness
        if result['status'] == 'PASS':
            if seal := seal_named_unittest_artifact(directory):
                result['namedUnittestOutcomes'] = seal
            else:
                result.update(status='HELD', reason='Named DEX outcome artifact missing or invalid.')
