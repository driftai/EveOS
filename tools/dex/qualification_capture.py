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
from snapshot import batch_blobs, commit_coordinates, git, snapshot

ROOT=Path(__file__).resolve().parents[2]
CATALOG='tools/dex/qualification_observations.json'
SCRIPT='tools/dex/qualification_capture.py'
NODE_TOOL='tools/dex/runtime_js_runner.cjs'
LOCAL='data/runtime/smoke-results/dex-statements'
SCHEMA='eveos.dex.qualification-capture.v1'


def run_python(entry, sources, policy):
    sys.path.insert(0,str(entry.parent))
    sys.argv=[str(entry)]
    flags=__future__.annotations.compiler_flag if policy.get('compilerAnnotations') else 0
    trace=Trace(((path,ROOT/path,raw) for path,raw in sources.items()),flags)
    trace.run(lambda:runpy.run_path(str(entry),run_name='__main__'))
    return dict(python=platform.python_version()),{path:[list(row) for row in sorted(events)]
                                                  for path,events in trace.events.items()}


def run_node(entry, sources, *, repo=ROOT):
    with TemporaryDirectory(prefix='dex-qualification-inspector-') as temp:
        request=Path(temp)/'request.json'
        result=Path(temp)/'result.json'
        request.write_bytes(canonical(dict(fixture=str(entry),out=str(result),sources=[
            dict(path=name,absolute=str(repo/name),virtualName=name,sha256=sha(raw.decode('utf-8-sig').encode('utf-8')))
            for name,raw in sources.items()])))
        subprocess.run(['node',str(repo/NODE_TOOL),str(request)],cwd=repo,check=True)
        data=json.loads(result.read_bytes())
    events={name:set() for name in sources}
    for row in data['rows']:
        events[row['path']].update(tuple(event) for event in row['ranges'])
    return dict(node=data['node'],v8=data['v8']),{name:[list(event) for event in sorted(ranges)] for name,ranges in events.items()}


def local_inputs(repo, policy):
    """Allow unrelated edits. Never attribute modified fixture inputs to HEAD."""
    from classification import classify
    from identity import identity, MARKER_PREFIX_LINES
    from qualification_evidence import registered_dependencies

    commit, tree, entries = snapshot(repo)
    exact = {entry.path: entry for entry in entries}
    paths = registered_dependencies(policy, exact)
    require(paths <= exact.keys(), 'Untracked capture inputs')
    blobs = batch_blobs(repo, (exact[p] for p in paths), 3_000_000, lambda _, raw: raw)
    inputs, bindings = {}, {}
    for path in paths:
        entry = exact[path]
        file = repo/path
        require(file.resolve() == file and entry.oid in blobs, 'Unsupported capture input')
        source = blobs[entry.oid]
        require(file.stat().st_size <= 2 * len(source), 'Oversized capture input')
        raw = file.read_bytes()
        require(raw.replace(b'\r\n', b'\n') == source.replace(b'\r\n', b'\n'), 'Modified capture input')
        inputs[path] = raw
        if path in policy['sources']:
            prefix = source.decode('utf-8-sig').splitlines()[:MARKER_PREFIX_LINES]
            cid, state = identity(entry, commit, prefix, classify(entry)[2])
            bindings[path] = dict(revision=entry.oid, draftIdentity=cid, identityState=state)
    return commit, tree, inputs, bindings


def capture_document(name, policy, sources, environment, events):
    return dict(schema=SCHEMA, fixture=name, collector=policy['collector'], environment=environment,
                cells=[dict(path=path, sha256=sha(raw), events=events.get(path, []))
                       for path, raw in sources.items()])


def observe_local(repo, name, policy):
    """One ordinary run. Never retry a fixture or turn missing observations into a pass."""
    from qualification_evidence import CAPTURE_LIMIT
    target = repo/LOCAL/(name+'.json')
    try:
        require(target.resolve() == target and target.parent == repo/LOCAL, 'Invalid capture path')
        commit, tree, inputs, bindings = local_inputs(repo, policy)
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    sources = {path: inputs[path] for path in policy['sources']}
    try:
        environment, events = run_node(repo/policy['entry'], sources, repo=repo)
    except subprocess.CalledProcessError as exc:
        raise SystemExit(exc.returncode) from None
    try:
        from freshness_effects import contrasts
        effects = contrasts(name, policy, inputs)
        require(commit_coordinates(repo) == (commit, tree) and
                all((repo/path).read_bytes() == raw for path, raw in inputs.items()), 'Capture inputs changed')
        data = capture_document(name, policy, sources, environment, events)
        data.update(commit=commit, tree=tree, advisory='ADVISORY_ONLY', contrasts=effects)
        for row in data['cells']:
            row.update(bindings[row['path']])
        data['captureSha256'] = sha(canonical(data))
        raw = canonical(data)
        require(len(raw) <= CAPTURE_LIMIT, 'Capture too large')
        target.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=target.parent) as temp:
            staging = Path(temp)/target.name
            staging.write_bytes(raw)
            os.replace(staging, target)
    except (OSError, ValueError, subprocess.SubprocessError):
        print('DEX_CAPTURE_WARNING', name, 'local observation unavailable', file=sys.stderr)
    return True


def main():
    name,relative,*flags=sys.argv[1:]
    policy=json.loads((ROOT/CATALOG).read_bytes(),object_pairs_hook=unique_fields)['fixtures'][name]
    require(policy['entry']==relative and policy['collector'] in {'python','node'},'Unexpected qualification fixture entry')
    entry=ROOT/relative
    directory=os.environ.get('EVEOS_DEX_CAPTURE_DIR')
    if flags and policy['collector'] == 'node':
        # Extra arguments select a different invocation, outside the registered observation.
        raise SystemExit(subprocess.run(['node', str(entry), *flags], cwd=ROOT, check=False).returncode)
    if not directory:
        if policy['collector']=='python':
            sys.path.insert(0,str(entry.parent))
            sys.argv=[str(entry)]
            runpy.run_path(str(entry),run_name='__main__')
            return
        if observe_local(ROOT, name, policy):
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
    doc=canonical(capture_document(name,policy,sources,environment,events))
    with (root/f'{name}.json').open('xb') as stream:
        stream.write(doc)
    print('DEX_QUALIFICATION_CAPTURE',name,sha(doc),flush=True)


if __name__=='__main__':
    main()
