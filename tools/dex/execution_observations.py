"""Retain statement execution observed by ordinary test runs, keyed by file content.

`dex observe -- <command>` runs any existing test, smoke or suite with Node, browser page and
Python execution recording switched on, then maps what ran onto DEX statement sites and merges
it into data/runtime/dex-observations/store.json. The command's own exit code is returned
unchanged, so a failing check still fails; whatever ran before the failure is still kept.

Observed means executed, nothing more. It never counts as useful (that needs a verified effect)
and never as dead. Entries are keyed by Git blob id, so evidence survives unrelated commits and
drops out by itself when its file changes. Actual reruns can add newly reached sites to existing blobs.
"""
import glob, hashlib, json, os, shutil, subprocess, sys, tempfile, time
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname

COMMAND = 'observe'
SCHEMA = 'eveos.dex.execution-observations.v1'
STORE = Path('data/runtime/dex-observations/store.json')
HERE = Path(__file__).resolve().parent
COMPOUND = {'If', 'For', 'AsyncFor', 'While', 'With', 'AsyncWith', 'Try', 'TryStar', 'FunctionDef',
            'AsyncFunctionDef', 'ClassDef', 'Match'}
SITECUSTOMIZE = '''import atexit, json, os, shlex, sys
_root = os.environ['DEX_OBSERVE_ROOT']; _rn = os.path.normcase(_root); _seen = {}; _reads = set()
def _in_root(p):
    if not p: return False
    full = os.path.normcase(os.path.abspath(str(p)))
    return full == _rn or full.startswith(_rn + os.sep)
def _git_hits_root(argv, cwd, env):
    try:
        toks = [str(t) for t in argv[1:]]
        if toks in (['--version'], ['var', 'GIT_SHELL_PATH'], ['rev-parse', '--local-env-vars']): return False
        cur, i = os.getcwd() if cwd is None else str(cwd), 0
        while i < len(toks) and toks[i] == '-C' and i + 1 < len(toks): cur = os.path.join(cur, toks[i + 1]); i += 2
        if _in_root(cur) or (env is not None and not isinstance(env, dict)): return True
        e = os.environ if env is None else env
        if any(e.get(k) and _in_root(e[k]) for k in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR', 'GIT_INDEX_FILE')): return True
        return any(val and not val.startswith('-') and (_rn in os.path.normcase(val.replace('/', os.sep)) or _in_root(os.path.join(cur, val)))
                   for val in (t.split('=', 1)[1] if t.startswith(('--git-dir=', '--work-tree=')) else t for t in toks[i:]))
    except Exception: return True
def _note(path, kind=''):
    full = os.path.abspath(path)
    if full == _root or full.startswith(_root + os.sep): _reads.add(kind + full[len(_root) + 1:].replace(os.sep, '/'))
def _audit(event, args):
    try:
        if event == 'open' and isinstance(args[0], str): _note(args[0])
        elif event in ('os.listdir', 'os.scandir') and isinstance(args[0], str):
            if 'importlib' not in sys._getframe(1).f_code.co_filename: _note(args[0], 'dir:')
        elif event == 'glob.glob' and isinstance(args[0], str): _note(os.path.dirname(args[0].split('*')[0]) or '.', 'dir:')
        elif event == 'subprocess.Popen':
            argv = args[1] if isinstance(args[1], (list, tuple)) else shlex.split(str(args[1]), posix=os.name != 'nt')
            words = [str(args[0]), *map(str, argv[:1])]
            if any(os.path.basename(w.strip(chr(34))).lower().split('.')[0] == 'git' for w in words):
                if _git_hits_root(argv, args[2] if len(args) > 2 else None, args[3] if len(args) > 3 else None): _reads.add('git:')
        elif event == 'socket.connect' and isinstance(args[1], tuple) and isinstance(args[1][0], str):
            if not (args[1][0] in ('localhost', '::1', '0.0.0.0') or args[1][0].startswith('127.')): _reads.add('net:' + args[1][0])
    except Exception: pass
sys.addaudithook(_audit)
if os.environ.get('DEX_CASE_STATE'):
    try:  # Loaded by path so tools/dex never shadows the check's own modules.
        # The final case report replaces this marker only after successful install/exit.
        with open(os.path.join(os.environ['DEX_CASE_STATE'], f'cases-{os.getpid()}.json'), 'w') as _f:
            json.dump(dict(cases={}, carried=0, ran=0, importCaptureIncomplete=True), _f)
        import importlib.util as _u
        _spec = _u.spec_from_file_location('_dex_case_reuse', os.environ['DEX_CASE_MODULE'])
        _mod = _u.module_from_spec(_spec); _spec.loader.exec_module(_mod); _mod.install()
    except Exception:
        pass
@atexit.register
def _dump_reads():
    if _reads:
        with open(os.path.join(os.environ['DEX_OBSERVE_PY'], f'reads-py-{os.getpid()}.json'), 'w') as fh:
            json.dump(sorted(_reads), fh)
if hasattr(sys, 'monitoring'):
    _m = sys.monitoring
    try:
        _m.use_tool_id(3, 'dex-observe')
        def _line(code, n):
            if code.co_filename.startswith(_root):
                _seen.setdefault(code.co_filename[len(_root) + 1:].replace(os.sep, '/'), set()).add(n)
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
        if data.get('schema') == SCHEMA: return data
    return dict(schema=SCHEMA, blobs={})


def save(root, data):
    path = Path(root) / STORE; path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f'store.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(data, sort_keys=True) + '\n', encoding='utf-8')
    for attempt in range(6):
        try: os.replace(tmp, path); return
        except PermissionError as error:
            if getattr(error, 'winerror', None) not in (5, 32) or attempt == 5: raise
            time.sleep(0.05 * (attempt + 1))


def _light_snapshot(root, ref='HEAD'):
    """Git tree coordinates and lazy classification without decoding every repository blob."""
    from types import SimpleNamespace
    from classification import classify
    from snapshot import snapshot
    commit, tree, entries = snapshot(Path(root), ref)
    by_path = {e.path: e for e in entries}
    class _Lazy(dict):
        def __getitem__(self, k):
            return super().__getitem__(k) if k in self else self.setdefault(k, classify(by_path[k]))
    return SimpleNamespace(repo=Path(root), commit=commit, tree=tree, entries=entries, by_path=by_path, classes=_Lazy())


def blob_counts(snap):
    return Counter(entry.oid for entry in snap.by_path.values())


def hits_for(root, snap, *, ambiguous=None):
    """Legacy blob observations are attributable only without known path ambiguity."""
    blobs = load(root)['blobs']
    counts = blob_counts(snap)
    hits = {}
    for path, entry in snap.by_path.items():
        if entry.oid not in blobs:
            continue
        row = blobs[entry.oid]
        reason = ('SHARED_TRACKED_BLOB' if counts[entry.oid] > 1 else
                  'HISTORICAL_SHARED_BLOB' if row.get('ambiguous') else
                  'RECORDED_PATH_MISMATCH' if row.get('path') != path else None)
        if reason:
            if ambiguous is not None:
                ambiguous[path] = dict(reason=reason, aggregateSites=len(row['hits']),
                                       recordedPath=row.get('path'), sameBlobPaths=counts[entry.oid])
        else:
            hits[path] = set(row['hits'])
    return hits


def python_lines(folder):
    lines = {}
    for name in glob.glob(os.path.join(folder, 'py-*.json')):
        for path, numbers in json.loads(Path(name).read_text()).items(): lines.setdefault(path, set()).update(numbers)
    return lines

def js_ranges(root, folders):
    ranges, root = {}, Path(root).resolve()
    for folder in folders:
        for name in [folder] if str(folder).endswith('.json') else glob.glob(os.path.join(folder, '*.json')):
            for script in json.loads(Path(name).read_text()).get('result', []):
                url = script.get('url') or ''
                if url.startswith('file://'):
                    parts = urlsplit(url)
                    if parts.netloc not in ('', 'localhost'): continue
                    url = url2pathname(parts.path)
                if not url or url.startswith('node:'): continue
                try: path = (Path(url) if Path(url).is_absolute() else root / url).resolve().relative_to(root).as_posix()
                except (OSError, ValueError): continue
                if path == '.': continue
                spans = ranges.setdefault(path, [])
                for fn in script['functions']: spans.extend((r['startOffset'], r['endOffset'], r['count']) for r in fn['ranges'])
    return ranges


def executed(spans, offset):
    """Smallest enclosing range decides; with several dumps (processes) any that ran it counts."""
    size, hit = None, False
    for start, end, count in spans:
        if start <= offset < end:
            if size is None or end - start < size:
                size, hit = end - start, count > 0
            elif end - start == size:
                hit = hit or count > 0
    return hit


def unit_hit(unit, lines, spans):
    if 'start' in unit:
        return executed(spans, unit['start'])
    last = unit['line'] if unit['kind'] in COMPOUND else unit['endLine']
    return any(n in lines for n in range(unit['line'], last + 1))


def merge(root, snap, parser, py, js, command):
    from freshness import measurements
    def current(path):
        try: raw = (Path(root) / path).read_bytes()
        except OSError: return False
        matches = lambda data: hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest() == snap.by_path[path].oid
        if matches(raw): return True
        normalized = raw.replace(b'\r\n', b'\n')
        if not matches(normalized): return False
        if path in js:
            from runtime_statement_evidence import convert_ranges
            translated = convert_ranges([(c, s, e) for s, e, c in js[path]], raw.decode('utf-8-sig'), normalized.decode('utf-8-sig'))
            js[path] = [(s, e, c) for c, s, e in translated]
        return True
    # Only files whose working copy is the committed blob: ordinals must describe what actually ran.
    paths = sorted(p for p in set(py) | set(js) if p in snap.by_path and current(p))
    from check_reuse_store import shared_root_lock
    target = Path(root).resolve() / STORE
    target.parent.mkdir(parents=True, exist_ok=True)
    with shared_root_lock()(target, timeout=60):
        store = load(root)
        counts, dirty = blob_counts(snap), False
        for oid, row in store['blobs'].items():
            if counts[oid] > 1 and not row.get('ambiguous'): row['ambiguous'] = dirty = True
        added = files = 0
        # The same command can exercise new routes through an unchanged blob after its
        # fixture or another dependency changes. Only carried runs can skip collection.
        for path, data in measurements(snap, paths, parser):
            hits = [u['ordinal'] for u in data.get('units', []) if unit_hit(u, py.get(path, set()), js.get(path, []))]
            if not hits: continue
            oid = snap.by_path[path].oid
            existed = oid in store['blobs']
            entry = store['blobs'].setdefault(oid, dict(path=path, hits=[], commands=[]))
            if (counts[oid] > 1 or entry['path'] != path) and not entry.get('ambiguous'): entry['ambiguous'] = dirty = True
            before = set(entry['hits'])
            new_hits, new_cmds = sorted(before | set(hits)), sorted(set(entry['commands']) | {command})[-20:]
            if not existed or len(new_hits) != len(before) or new_cmds != entry['commands']:
                entry['hits'], entry['commands'], dirty = new_hits, new_cmds, True
            added += len(new_hits) - len(before)
            files += 1
        live = {entry.oid for entry in snap.by_path.values()}
        pruned = {oid: row for oid, row in store['blobs'].items() if oid in live}
        if len(pruned) != len(store['blobs']): store['blobs'], dirty = pruned, True
        if dirty: save(root, store)
    return dict(files=files, newlyObserved=added, retainedBlobs=len(store['blobs']))


def observation_env(root):
    """A scratch folder and the variables that make any child process record what it runs and reads."""
    work = Path(tempfile.mkdtemp(prefix='dex-observe-'))
    for folder in ('py', 'v8', 'page', 'reads'):
        (work / folder).mkdir()
    (work / 'sitecustomize.py').write_text(SITECUSTOMIZE)
    # npm's own optional update check is not a dependency of the test it launches.
    return work, dict(npm_config_update_notifier='false', DEX_OBSERVE_ROOT=root, DEX_OBSERVE_PY=str(work / 'py'), NODE_V8_COVERAGE=str(work / 'v8'),
                      DEX_PAGE_COVERAGE=str(work / 'page'), DEX_PAGE_ROOT=root, DEX_OBSERVE_READS=str(work / 'reads'),
                      PYTHONPATH=os.pathsep.join(filter(None, [str(work), os.environ.get('PYTHONPATH')])),
                      NODE_OPTIONS=' '.join(filter(None, [os.environ.get('NODE_OPTIONS'),
                                                          '--require "' + (HERE / 'page_coverage.cjs').as_posix() + '"'])))


def collect(root, work):
    """(python lines, JavaScript ranges, files read) recorded under an observation folder."""
    read = set()
    for name in glob.glob(str(work / 'reads' / '*.json')) + glob.glob(str(work / 'py' / 'reads-*.json')):
        read.update(json.loads(Path(name).read_text()))
    return python_lines(work / 'py'), js_ranges(root, [work / 'v8', work / 'page']), read


def footprint_weights(py, js, read):
    weights = {p: len(v) for p, v in py.items()}
    for p, spans in js.items():
        weights[p] = weights.get(p, 0) + sum(1 for s in spans if s[2])
    for p in read:
        weights.setdefault(p, 1)
    return weights


def import_store(root, source_path, snap):
    """Merge verified exact-blob observations from another checkout's store.json."""
    incoming = json.loads(Path(source_path).read_text(encoding='utf-8'))
    if incoming.get('schema') != SCHEMA or not isinstance(incoming.get('blobs'), dict):
        raise ValueError(f'Unsupported observation store schema: {incoming.get("schema")!r}')
    store = load(root)
    counts = blob_counts(snap)
    by_oid = {entry.oid: path for path, entry in snap.by_path.items() if counts[entry.oid] == 1}
    added = files = skipped = 0
    for oid, row in incoming['blobs'].items():
        path = by_oid.get(oid)
        hits = row.get('hits') if isinstance(row, dict) else None
        if not path or row.get('ambiguous') or row.get('path') != path or not isinstance(hits, list):
            skipped += 1
            continue
        valid_hits = sorted({int(n) for n in hits if isinstance(n, int) and not isinstance(n, bool) and n > 0})
        if not valid_hits:
            skipped += 1
            continue
        entry = store['blobs'].setdefault(oid, dict(path=path, hits=[], commands=[]))
        if entry.get('ambiguous') or entry.get('path') != path:
            skipped += 1
            continue
        before = set(entry['hits'])
        entry['hits'] = sorted(before | set(valid_hits))
        cmds = [c for c in row.get('commands', []) if isinstance(c, str)]
        entry['commands'] = sorted(set(entry['commands']) | set(cmds))[-20:]
        added += len(entry['hits']) - len(before)
        files += 1
    live = {entry.oid for entry in snap.by_path.values()}
    store['blobs'] = {oid: row for oid, row in store['blobs'].items() if oid in live}
    save(root, store)
    return dict(files=files, newlyObserved=added, skipped=skipped, retainedBlobs=len(store['blobs']))


def run(root, argv, carry_cases=()):
    work, extra = observation_env(root)
    try:
        (work / 'cases').mkdir()
        (work / 'cases' / 'carry.json').write_text(json.dumps(sorted(carry_cases)))
        extra.update(DEX_CASE_STATE=str(work / 'cases'), DEX_CASE_MODULE=str(HERE / 'case_reuse.py'))
        command = ['npm.cmd', *argv[1:]] if os.name == 'nt' and argv[0] == 'npm' else argv
        code = subprocess.run(command, cwd=root, env=dict(os.environ, **extra)).returncode
        py, js, run.reads = collect(root, work)
        run.cases, run.case_counts = {}, dict(carried=0, ran=0)
        run.import_capture_complete = True
        for name in glob.glob(str(work / 'cases' / 'cases-*.json')):
            try:
                data = json.loads(Path(name).read_text())
                if not isinstance(data, dict) or not isinstance(data.get('cases'), dict):
                    raise ValueError('invalid case report')
            except (OSError, ValueError):
                run.import_capture_complete = False
                continue
            run.import_capture_complete &= not data.get('importCaptureIncomplete', False)
            for case, row in data['cases'].items():
                merged = run.cases.setdefault(case, dict(files=[], reads=[], imports=[], outcome=row['outcome'],
                                                         pid=row.get('pid')))
                for key in ('files', 'reads', 'imports'):
                    merged[key] += row.get(key, [])
                if row['outcome'] == 'fail':
                    merged['outcome'] = 'fail'
            for key in run.case_counts:
                run.case_counts[key] += data[key]
        for row in run.cases.values():  # A node --test file's footprint is its own child process's.
            pid = row.pop('pid', None)
            if pid:
                dumps = glob.glob(str(work / 'v8' / f'coverage-{pid}-*.json'))
                row['files'] = sorted(p for p, spans in js_ranges(root, dumps).items() if any(s[2] for s in spans))
                reads = work / 'reads' / f'reads-node-{pid}.json'
                row['reads'] = json.loads(reads.read_text()) if reads.exists() else []
        return code, py, js
    finally:
        shutil.rmtree(work, ignore_errors=True)


def arguments(sub):
    cmd = sub.add_parser(COMMAND, help='Run an existing check and keep what it executed as DEX evidence')
    cmd.add_argument('--repo', default='.')
    cmd.add_argument('--flow-parser')
    cmd.add_argument('--import-store', metavar='PATH', help='merge exact-blob observations from another store.json without running a check')
    cmd.add_argument('--reuse', action='store_true', help='skip the check when its last pass footprint is unchanged (DEX_FULL=1 runs it anyway)')
    cmd.add_argument('--cmd', action='append', help='repeatable command string for parallel batch observation (one store/footprint save)')
    cmd.add_argument('--batch-file', default='', help='file of check commands (one per line) for parallel batch observation')
    cmd.add_argument('--jobs', type=int, default=0, help='parallel workers for --cmd/--batch-file (0 = auto up to 4)')
    cmd.add_argument('argv', nargs='*', help='the check to run, after --')


def cli(args):
    if getattr(args, 'cmd', None) or getattr(args, 'batch_file', ''):
        from observe_batch import cli_batch
        return cli_batch(args)
    from js_measurement import verified_flow_parser
    import check_reuse
    root = os.path.realpath(args.repo)
    if getattr(args, 'import_store', None):
        if args.argv: raise ValueError('Use either --import-store PATH or a check command after --, not both')
        result = import_store(root, args.import_store, _light_snapshot(root, 'HEAD'))
        print(f"DEX_OBSERVE_IMPORT files={result['files']} newlyObserved={result['newlyObserved']} skipped={result['skipped']} retainedBlobs={result['retainedBlobs']}")
        return
    if not args.argv: raise ValueError('Provide a check command after -- or use --import-store PATH')
    label = ' '.join(args.argv)
    if args.reuse and os.environ.get('DEX_FULL') != '1' and os.environ.get('DEX_SKIP_WHOLE_DECIDE') != '1':
        carry, same, changed = check_reuse.decide(root, args.argv)
        if carry: print(f'DEX_REUSED {label}: last pass carried, footprint 100% unchanged'); sys.exit(0)
        print(f"DEX_RERUN {label}: {int(same * 100)}% unchanged; changed: {', '.join(changed[:5])}"
              + (f' (+{len(changed) - 5} more)' if len(changed) > 5 else ''))
    reuse = args.reuse and os.environ.get('DEX_FULL') != '1'
    witness = check_reuse.source_witness(root)
    ignored_before = check_reuse.ignored_witness(root, args.argv) if witness is not None else None
    carried = check_reuse.case_carry(root, args.argv, witness=ignored_before) if reuse and ignored_before is not None else []
    began = time.monotonic()
    code, py, js = run(root, args.argv, carried)
    seconds = round(time.monotonic() - began, 1)
    import_incomplete = not getattr(run, 'import_capture_complete', True)
    source_ok = witness is not None and check_reuse.source_witness(root) == witness
    if not source_ok or import_incomplete:
        try:
            check_reuse.mark_unstable(root, args.argv, code)
        except Exception as error:
            print(f'DEX_OBSERVE could not invalidate prior footprint: {check_reuse.invalidation_diagnostic(error)}', file=sys.stderr)
        reason = 'source changed or witness unavailable' if not source_ok else 'Python import attribution incomplete'
        print(f'DEX_OBSERVE exit={code} not recorded: {reason}')
        if not source_ok:
            sys.exit(code)
    else:
        try:
            weights = footprint_weights(py, js, run.reads)
            for path in check_reuse.case_paths(root, args.argv, carried, witness=ignored_before):  # A carried case still depends on these.
                weights.setdefault(path, 1)
            for row in run.cases.values():
                for key in ('files', 'reads', 'imports'):
                    for path in row.get(key, ()):
                        weights.setdefault(path, 1)
            if not check_reuse.record_observed(root, args.argv, code, weights, ignored_before, seconds=seconds):
                print(f'DEX_OBSERVE exit={code} candidate footprint only or superseded: input witness or cache generation changed or unavailable')
                sys.exit(code)
            if run.cases:
                # Directory scans, Git listings and network activity may occur outside a case hook.
                shared = run.cases.setdefault('', dict(files=[], reads=[], imports=[]))
                shared['reads'] += [p for p in run.reads if p == 'git:' or p.startswith(('dir:', 'net:'))]
                stored = check_reuse.record_cases(root, args.argv, dict(run.cases), source_stable=True, witness=ignored_before)
                if not stored and run.case_counts['ran']:
                    print('DEX_CASES evidence not retained: suite generation changed')
                print(f"DEX_CASES carried {run.case_counts['carried']} | ran {run.case_counts['ran']}")
        except Exception as error:
            print(f'DEX_OBSERVE footprint not recorded: {check_reuse.invalidation_diagnostic(error)}', file=sys.stderr)
            try:
                check_reuse.mark_unstable(root, args.argv, code)
            except Exception as invalidation_error:
                print(f'DEX_OBSERVE could not invalidate prior footprint: {check_reuse.invalidation_diagnostic(invalidation_error)}', file=sys.stderr)
            sys.exit(code)
    try:  # Recording is advisory: it never changes the check's outcome.
        if not py and not js:
            print(f'DEX_OBSERVE exit={code} files=0 newlyObserved=0')
        else:
            configured = args.flow_parser or os.environ.get('DEX_TEST_PARSER') or subprocess.run(
                ['git', 'config', '--local', '--default', '', '--get', 'eveos.dexFlowParser'],
                cwd=root, capture_output=True, text=True).stdout.strip()
            parser = verified_flow_parser(configured) if configured else None
            result = merge(root, _light_snapshot(root, 'HEAD'), parser, py, js, ' '.join(args.argv))
            print(f"DEX_OBSERVE exit={code} files={result['files']} newlyObserved={result['newlyObserved']} "
                  f"retainedBlobs={result['retainedBlobs']}" + ('' if parser else ' (JavaScript skipped: no flow parser)'))
    except Exception as error:
        print(f'DEX_OBSERVE exit={code} not recorded: {type(error).__name__}: {error}', file=sys.stderr)
    sys.exit(code)  # dex.py ignores extension return values; the check's outcome must survive.
