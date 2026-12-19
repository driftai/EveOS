"""Observe a registered fixture during its normal npm gate invocation."""
import __future__
import json
import os
from pathlib import Path
import platform
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory

from cell_review import canonical, require, sha, unique_fields
from runtime_python_trace import Trace
from snapshot import git

ROOT=Path(__file__).resolve().parents[2]
CATALOG='tools/dex/qualification_observations.json'
SCRIPT='tools/dex/qualification_capture.py'
NODE_TOOL='tools/dex/runtime_js_runner.cjs'


def run_python(entry, sources, policy):
    sys.path.insert(0,str(entry.parent))
    sys.argv=[str(entry)]
    flags=__future__.annotations.compiler_flag if policy.get('compilerAnnotations') else 0
    trace=Trace(((path,ROOT/path,raw) for path,raw in sources.items()),flags)
    trace.run(lambda:runpy.run_path(str(entry),run_name='__main__'))
    return dict(python=platform.python_version()),{path:[list(row) for row in sorted(events)]
                                                  for path,events in trace.events.items()}


def run_node(entry,sources):
    with TemporaryDirectory(prefix='dex-qualification-inspector-') as temp:
        request=Path(temp)/'request.json'
        result=Path(temp)/'result.json'
        request.write_bytes(canonical(dict(fixture=str(entry),out=str(result),sources=[
            dict(path=name,absolute=str(ROOT/name),virtualName=name,sha256=sha(raw.decode('utf-8-sig').encode('utf-8')))
            for name,raw in sources.items()])))
        subprocess.run(['node',str(ROOT/NODE_TOOL),str(request)],cwd=ROOT,check=True)
        data=json.loads(result.read_bytes())
    events={name:set() for name in sources}
    for row in data['rows']:
        events[row['path']].update(tuple(event) for event in row['ranges'])
    return dict(node=data['node'],v8=data['v8']),{name:[list(event) for event in sorted(ranges)] for name,ranges in events.items()}


def main():
    name,relative,*flags=sys.argv[1:]
    policy=json.loads((ROOT/CATALOG).read_bytes(),object_pairs_hook=unique_fields)['fixtures'][name]
    require(policy['entry']==relative and policy['collector'] in {'python','node'},'Unexpected qualification fixture entry')
    entry=ROOT/relative
    directory=os.environ.get('EVEOS_DEX_CAPTURE_DIR')
    if not directory:
        if policy['collector']=='python':
            sys.path.insert(0,str(entry.parent))
            sys.argv=[str(entry)]
            runpy.run_path(str(entry),run_name='__main__')
            return
        raise SystemExit(subprocess.run(['node',str(entry)],cwd=ROOT,check=False).returncode)
    interpreter=os.environ.get('EVEOS_DEX_CAPTURE_PYTHON')
    if policy['collector']=='python' and not flags and interpreter:
        raise SystemExit(subprocess.run([interpreter,'-B',str(ROOT/SCRIPT),name,relative,'--instrumented'],
                                       cwd=ROOT,check=False).returncode)
    root=Path(directory).resolve(strict=True)
    require(root.is_dir() and root!=ROOT and ROOT not in root.parents,'Use an external qualification capture directory')
    sources={path:(ROOT/path).read_bytes() for path in policy['sources']}
    head=git(ROOT,'rev-parse','HEAD').decode().strip()
    for name_in_repo,raw in sources.items():
        committed=git(ROOT,'show',f'{head}:{name_in_repo}')
        require(raw.replace(b'\r\n',b'\n')==committed.replace(b'\r\n',b'\n'),'Qualification source differs from Git')
    environment,events=(run_python(entry,sources,policy) if policy['collector']=='python' else run_node(entry,sources))
    require(all((ROOT/path).read_bytes()==raw for path,raw in sources.items()),'Qualification source changed during capture')
    doc=canonical(dict(schema='eveos.dex.qualification-capture.v1',fixture=name,collector=policy['collector'],
                       environment=environment,cells=[dict(path=path,sha256=sha(raw),events=events.get(path,[]))
                                                      for path,raw in sources.items()]))
    with (root/f'{name}.json').open('xb') as stream:
        stream.write(doc)
    print('DEX_QUALIFICATION_CAPTURE',name,sha(doc),flush=True)


if __name__=='__main__':
    main()
