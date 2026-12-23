"""Retain statement execution observed by ordinary test runs, keyed by file content.

`dex observe -- <command>` runs any existing test, smoke or suite with Node, browser page and
Python execution recording switched on, then maps what ran onto DEX statement sites and merges
it into data/runtime/dex-observations/store.json. The command's own exit code is returned
unchanged, so a failing check still fails; whatever ran before the failure is still kept.

Observed means executed, nothing more. It never counts as useful (that needs a verified effect)
and never as dead. Entries are keyed by Git blob id, so evidence survives unrelated commits and
drops out by itself when its file changes: only changed cells need observing again.
"""
import glob, hashlib, json, os, subprocess, sys, tempfile
from pathlib import Path

COMMAND = 'observe'
SCHEMA = 'eveos.dex.execution-observations.v1'
STORE = Path('data/runtime/dex-observations/store.json')
HERE = Path(__file__).resolve().parent
COMPOUND = {'If', 'For', 'AsyncFor', 'While', 'With', 'AsyncWith', 'Try', 'TryStar', 'FunctionDef',
            'AsyncFunctionDef', 'ClassDef', 'Match'}
SITECUSTOMIZE = '''import atexit, json, os, sys
_root = os.environ['DEX_OBSERVE_ROOT']; _seen = {}
if hasattr(sys, 'monitoring'):
    _m = sys.monitoring
    try:
        _m.use_tool_id(3, 'dex-observe')
        def _line(code, n):
            if code.co_filename.startswith(_root):
                _seen.setdefault(code.co_filename[len(_root) + 1:], set()).add(n)
            return _m.DISABLE
        _m.register_callback(3, _m.events.LINE, _line); _m.set_events(3, _m.events.LINE)
        @atexit.register
        def _dump():
            if _seen:
                path = os.path.join(os.environ['DEX_OBSERVE_PY'], f'py-{os.getpid()}.json')
                with open(path, 'w') as fh:
                    json.dump({k: sorted(v) for k, v in _seen.items()}, fh)
    except ValueError:
        pass
'''


def load(root):
    path = Path(root) / STORE
    if path.exists():
        data = json.loads(path.read_text(encoding='utf-8'))
        if data.get('schema') == SCHEMA:
            return data
    return dict(schema=SCHEMA, blobs={})


def save(root, data):
    path = Path(root) / STORE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, sort_keys=True) + '\n', encoding='utf-8')
    tmp.replace(path)


def hits_for(root, snap):
    """Observed statement ordinals per path for files whose current blob was observed."""
    blobs = load(root)['blobs']
    return {path: set(blobs[entry.oid]['hits']) for path, entry in snap.by_path.items() if entry.oid in blobs}


def python_lines(folder):
    lines = {}
    for name in glob.glob(os.path.join(folder, '*.json')):
        for path, numbers in json.loads(Path(name).read_text()).items():
            lines.setdefault(path, set()).update(numbers)
    return lines


def js_ranges(root, folders):
    ranges = {}
    for folder in folders:
        for name in glob.glob(os.path.join(folder, '*.json')):
            for script in json.loads(Path(name).read_text()).get('result', []):
                url = script.get('url') or ''
                url = url[7:] if url.startswith('file://') else url
                if not url.startswith(root + '/'):
                    continue
                spans = ranges.setdefault(url[len(root) + 1:], [])
                for fn in script['functions']:
                    spans.extend((r['startOffset'], r['endOffset'], r['count']) for r in fn['ranges'])
    return ranges


def executed(spans, offset):
    best = None
    for start, end, count in spans:
        if start <= offset < end and (best is None or end - start < best[1] - best[0]):
            best = (start, end, count)
    return bool(best and best[2] > 0)


def unit_hit(unit, lines, spans):
    if 'start' in unit:
        return executed(spans, unit['start'])
    last = unit['line'] if unit['kind'] in COMPOUND else unit['endLine']
    return any(n in lines for n in range(unit['line'], last + 1))


def merge(root, snap, parser, py, js, command):
    from freshness import measurements
    def current(path):
        try:
            raw = (Path(root) / path).read_bytes()
        except OSError:
            return False
        return hashlib.sha1(b'blob %d\0' % len(raw) + raw).hexdigest() == snap.by_path[path].oid
    # Only files whose working copy is the committed blob: ordinals must describe what actually ran.
    paths = sorted(p for p in set(py) | set(js) if p in snap.by_path and current(p))
    store = load(root)
    added = files = 0
    known = {oid for oid, row in store['blobs'].items() if command in row['commands']}
    # Rerunning a check on unchanged files adds nothing: only changed or new cells are mapped again.
    paths = [p for p in paths if snap.by_path[p].oid not in known]
    for path, data in measurements(snap, paths, parser):
        hits = [u['ordinal'] for u in data.get('units', []) if unit_hit(u, py.get(path, set()), js.get(path, []))]
        if not hits:
            continue
        entry = store['blobs'].setdefault(snap.by_path[path].oid, dict(path=path, hits=[], commands=[]))
        before = set(entry['hits'])
        entry['hits'] = sorted(before | set(hits))
        entry['commands'] = sorted(set(entry['commands']) | {command})[-20:]
        added += len(entry['hits']) - len(before)
        files += 1
    live = {entry.oid for entry in snap.by_path.values()}
    store['blobs'] = {oid: row for oid, row in store['blobs'].items() if oid in live}
    save(root, store)
    return dict(files=files, newlyObserved=added, retainedBlobs=len(store['blobs']))


def run(root, argv):
    work = Path(tempfile.mkdtemp(prefix='dex-observe-'))
    py, v8, page = work / 'py', work / 'v8', work / 'page'
    for folder in (py, v8, page):
        folder.mkdir()
    (work / 'sitecustomize.py').write_text(SITECUSTOMIZE)
    env = dict(os.environ, DEX_OBSERVE_ROOT=root, DEX_OBSERVE_PY=str(py), NODE_V8_COVERAGE=str(v8),
               DEX_PAGE_COVERAGE=str(page), DEX_PAGE_ROOT=root,
               PYTHONPATH=os.pathsep.join(filter(None, [str(work), os.environ.get('PYTHONPATH')])),
               NODE_OPTIONS=' '.join(filter(None, [os.environ.get('NODE_OPTIONS'),
                                                   f'--require {HERE / "page_coverage.cjs"}'])))
    code = subprocess.run(argv, cwd=root, env=env).returncode
    return code, python_lines(py), js_ranges(root, [v8, page])


def arguments(sub):
    cmd = sub.add_parser(COMMAND, help='Run an existing check and keep what it executed as DEX evidence')
    cmd.add_argument('--repo', default='.')
    cmd.add_argument('--flow-parser')
    cmd.add_argument('argv', nargs='+', help='the check to run, after --')


def cli(args):
    from freshness import Snapshot
    from js_measurement import verified_flow_parser
    root = os.path.realpath(args.repo)
    code, py, js = run(root, args.argv)
    try:  # Recording is advisory: it never changes the check's outcome.
        configured = args.flow_parser or os.environ.get('DEX_TEST_PARSER') or subprocess.run(
            ['git', 'config', '--local', '--default', '', '--get', 'eveos.dexFlowParser'],
            cwd=root, capture_output=True, text=True).stdout.strip()
        parser = verified_flow_parser(configured) if configured else None
        result = merge(root, Snapshot(root, 'HEAD'), parser, py, js, ' '.join(args.argv))
        print(f"DEX_OBSERVE exit={code} files={result['files']} newlyObserved={result['newlyObserved']} "
              f"retainedBlobs={result['retainedBlobs']}" + ('' if parser else ' (JavaScript skipped: no flow parser)'))
    except Exception as error:
        print(f'DEX_OBSERVE exit={code} not recorded: {type(error).__name__}: {error}', file=sys.stderr)
    sys.exit(code)  # dex.py ignores extension return values; the check's outcome must survive.
