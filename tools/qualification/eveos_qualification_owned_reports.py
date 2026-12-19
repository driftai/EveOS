"""Timing evidence owned by one native qualification gate."""
import hashlib
import json
import os
from pathlib import Path
import re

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

def owned_reports(root, directory):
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
