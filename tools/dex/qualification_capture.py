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


def run_node(entry, sources, *, repo=ROOT, points=None):
    # V8 sees the leading BOM in a vm script. DEX indexes decoded text without it.
    prefix = {name: int(raw.startswith(b'\xef\xbb\xbf')) for name, raw in sources.items()}
    with TemporaryDirectory(prefix='dex-qualification-inspector-') as temp:
        request=Path(temp)/'request.json'
        result=Path(temp)/'result.json'
        request.write_bytes(canonical(dict(fixture=str(entry),out=str(result),statementPoints=bool(points),sources=[
            dict(path=name,absolute=str(repo/name),virtualName=name,
                 pointLocations=[(line, col + (prefix[name] if line == 0 else 0))
                                 for line, col in (points or {}).get(name, [])],
                 sha256=sha(raw))
            for name,raw in sources.items()])))
        subprocess.run(['node',str(repo/NODE_TOOL),str(request)],cwd=repo,check=True)
        data=json.loads(result.read_bytes())
    events={name:set() for name in sources}
    for row in data['rows']:
        shift = prefix[row['path']]
        events[row['path']].update((kind, start-shift, end-shift)
                                   for kind, start, end in row['ranges'] if start >= shift)
    return dict(node=data['node'],v8=data['v8']),{name:[list(event) for event in sorted(ranges)] for name,ranges in events.items()}


def observation_paths(policy, exact, *, points=False):
    from analyzer_evidence import SOURCE
    from qualification_evidence import registered_dependencies

    paths = registered_dependencies(policy, exact) | set(SOURCE) | {'tools/dex/freshness_effects.py'}
    paths |= {'package-lock.json', 'npm-shrinkwrap.json'} & exact.keys()
    if points or policy.get('statementPoints'):
        paths.add('tools/fixtures/storage/statement_points.cjs')
    return paths


def local_inputs(repo, policy, *, points=False):
    """Allow unrelated edits. Never attribute modified fixture inputs to HEAD."""
    from classification import classify
    from identity import identity, MARKER_PREFIX_LINES
    commit, tree, entries = snapshot(repo)
    exact = {entry.path: entry for entry in entries}
    paths = observation_paths(policy, exact, points=points)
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
    coordinates = {path: [exact[path].mode, exact[path].oid] for path in paths}
    return commit, tree, inputs, bindings, coordinates


def capture_document(name, policy, sources, environment, events):
    return dict(schema=SCHEMA, fixture=name, collector=policy['collector'], environment=environment,
                cells=[dict(path=path, sha256=sha(raw), events=events.get(path, []))
                       for path, raw in sources.items()])


def point_sources(sources, target):
    if target is None:
        return sources
    require(target in sources, 'Unknown statement point source')
    return {target: sources[target]}


def point_locations(repo, sources):
    from review_pack_measurement import StatementUnits
    from runtime_statement_evidence import statement_locations
    from js_measurement import verified_flow_parser
    parser = os.environ.get('DEX_TEST_PARSER') or git(
        repo, 'config', '--local', '--default', '', '--get', 'eveos.dexFlowParser').decode().strip()
    require(parser, 'Statement point capture requires the pinned Acorn file')
    sensor = StatementUnits(verified_flow_parser(parser))
    for entry in snapshot(repo)[2]:
        if entry.path in sources:
            sensor.add(entry, sources[entry.path])
    return {path: statement_locations(row['units']) for path, row in sensor.finish().items()}


def run_browser(repo, name, policy, sources):
    """Use the browser fixture's existing isolated capture, without starting a server."""
    from qualification_evidence import capture_rows
    from cell_review import read_bounded
    with TemporaryDirectory(prefix='dex-browser-capture-') as temp:
        run = subprocess.run(['node', str(repo/policy['entry']), *policy.get('browserArgs', ())], cwd=repo,
                             env=dict(os.environ, EVEOS_DEX_CAPTURE_DIR=temp),
                             stdout=subprocess.PIPE, encoding='utf-8', errors='replace')
        if run.returncode:
            print(run.stdout[-2000:], file=sys.stderr)
            raise SystemExit(run.returncode)
        raw = read_bounded(Path(temp)/f'{name}.json')
        lines = run.stdout.splitlines()
        pin = sha(raw)
        require(f'DEX_QUALIFICATION_CAPTURE {name} {pin}' in lines and
                any(line.split()[:1] == [policy['marker']] for line in lines), 'Missing browser capture marker')
        environment, cells = capture_rows(raw, name, policy, pin)
        require(all(sha(sources[path]) == row['sha256'] for path, row in cells.items()),
                'Browser source bytes changed')
        print(policy['marker'])
        return environment, {path: cell['events'] for path, cell in cells.items()}


def observe_local(repo, name, policy, *, points=False, required=False, target_source=None):
    """One ordinary run. Never retry a fixture or turn missing observations into a pass."""
    from qualification_evidence import CAPTURE_LIMIT
    target = repo/LOCAL/(name+'.json')
    try:
        require(target.resolve() == target and target.parent == repo/LOCAL, 'Invalid capture path')
        commit, tree, inputs, bindings, coordinates = local_inputs(repo, policy, points=points)
    except (OSError, ValueError, subprocess.SubprocessError):
        if required:
            raise
        return False
    sources = {path: inputs[path] for path in policy['sources']}
    try:
        if policy['collector'] == 'browser':
            environment, events = run_browser(repo, name, policy, sources)
        elif policy['collector'] == 'python':
            environment, events = run_python(repo/policy['entry'], sources, policy)
        else:
            locations = point_locations(repo, point_sources(sources, target_source)) if points else None
            environment, events = run_node(repo/policy['entry'], sources, repo=repo, points=locations)
            environment['statementPoints'] = points
    except subprocess.CalledProcessError as exc:
        raise SystemExit(exc.returncode) from None
    try:
        from freshness_effects import contrasts
        effects = contrasts(name, policy, inputs)
        require(commit_coordinates(repo) == (commit, tree) and
                all((repo/path).read_bytes() == raw for path, raw in inputs.items()), 'Capture inputs changed')
        data = capture_document(name, policy, sources, environment, events)
        data.update(commit=commit, tree=tree, advisory='ADVISORY_ONLY', contrasts=effects, inputObjects=coordinates)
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
        if required:
            raise
        print('DEX_CAPTURE_WARNING', name, 'local observation unavailable', file=sys.stderr)
    return True


def main():
    name,relative,*flags=sys.argv[1:]
    policy=json.loads((ROOT/CATALOG).read_bytes(),object_pairs_hook=unique_fields)['fixtures'][name]
    require(policy['entry']==relative and policy.get('collector') in {'python','node','browser'},'Unexpected qualification fixture entry')
    entry=ROOT/relative
    directory=os.environ.get('EVEOS_DEX_CAPTURE_DIR')
    points = flags[:1] == ['--statement-points'] and len(flags) <= 2
    if flags == ['--observe'] or points:
        require(not directory and (not points or policy['collector'] == 'node'), 'Unexpected capture mode')
        observe_local(ROOT, name, policy, points=points, required=True,
                      target_source=flags[1] if len(flags) == 2 else None)
        return
    require(policy['collector'] != 'browser', 'Use --observe for registered browser fixtures')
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
