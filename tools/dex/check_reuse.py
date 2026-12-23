"""Carry a check's last pass forward while nothing it touched has changed.

Every `dex observe` run records the check's footprint: each repository file it executed or read
(Node and Python code, page scripts, fixtures, HTML, config), keyed by content hash, plus the npm
script bodies it ran through and the runtime versions. With `--reuse`, a check whose last result
was a source-stable pass and whose footprint is byte-for-byte unchanged is not run again; its pass carries.
Anything changed reruns the whole check, and the report says how much of its footprint was the
same. Failures never carry. Carried passes never expire; DEX_FULL=1 runs everything for a full
recheck and refreshes every footprint. Observed outside network access and external browser
attachment are never reusable. Unobserved outside-repository dependencies still require
DEX_FULL=1; the footprint cannot establish their stability.
"""
import hashlib, json, os, platform, subprocess, sys, threading, time
from pathlib import Path

STORE = Path('data/runtime/dex-observations/footprints.json')
SCHEMA = 'eveos.dex.check-footprints.v1'
WITNESS_VERSION = 2  # Visible source plus previously witnessed relevant ignored inputs.
MISSING = 'confirmed-missing-file'  # Distinct from a content hash or unavailable evidence.
_WRITE_LOCK = threading.RLock()
SKIP = ('data/runtime/', '.git/', 'node_modules/', '.venv/')  # Dependencies count through the lockfile.
# Settings that name this run's own scratch space or how carrying works, not what the check does.
PER_RUN_ENV = {'EVEOS_TIMED_CHILD_REPORT_DIR', 'EVEOS_EVENT_BUS_OWNED_RUN', 'EVEOS_DEX_CAPTURE_DIR',
               'EVEOS_REQUIRE_FRESH_SMOKES', 'DEX_FULL', 'DEX_OBSERVE', 'DEX_OBSERVE_ROOT', 'DEX_OBSERVE_PY',
               'DEX_OBSERVE_READS', 'DEX_PAGE_COVERAGE', 'DEX_PAGE_ROOT', 'DEX_TEST_PARSER'}
TOOL_CACHES = {'.pytest_cache', '.mypy_cache', '.ruff_cache', '.git', 'node_modules', '.venv'}
CODE = ('.js', '.mjs', '.cjs', '.py')
# package.json is replaced by the bodies of the scripts the check runs. The observer's own loaded parts
# are instrumentation, an input only of checks that exercise DEX itself (see context).
OBSERVER = ('tools/dex/page_coverage.cjs', 'tools/dex/case_reuse.py')
SELF = {'package.json', *OBSERVER}


def blob(root, path, *, allow_missing=False):
    """Content hash of a footprint entry: a file, a folder listing (dir:), the repository file list (git:)."""
    if path.startswith('dir:'):
        try:
            names = sorted(os.listdir(Path(root) / path[4:]))
        except OSError:
            names = ['<missing>']
        return hashlib.sha1('\n'.join(names).encode()).hexdigest()
    if path == 'git:':
        listing = subprocess.run(['git', 'ls-files', '-co', '--exclude-standard'], cwd=root,
                                 capture_output=True, text=True).stdout
        return hashlib.sha1('\n'.join(p for p in listing.splitlines() if relevant(p)).encode()).hexdigest()
    if path.startswith('net:'):
        return 'network'
    target = Path(root) / path
    try:
        raw = target.read_bytes()
    except FileNotFoundError:
        if allow_missing:
            try:
                parent = target.parent.resolve(strict=True)
                if not parent.is_dir() or not parent.is_relative_to(Path(root).resolve()):
                    return None
            except (OSError, RuntimeError):
                return None
            try:
                target.lstat()  # A dangling symlink or inaccessible target is not confirmed absent.
            except FileNotFoundError:
                return MISSING
            except OSError:
                pass
        return None
    except OSError:
        return None
    return hashlib.sha1(b'blob %d\0' % len(raw) + raw).hexdigest()


def relevant(path):
    if path in ('git:',) or path.startswith('net:'):
        return True
    path = path[4:] if path.startswith('dir:') else path
    parts = Path(path).parts
    return (path not in SELF and not path.startswith(SKIP) and '..' not in parts
            and not (parts and parts[0] in TOOL_CACHES)
            and '__pycache__' not in parts and not path.endswith('.pyc'))


def scripts(root, argv):
    """Bodies of the npm scripts the command reaches, so editing another script reruns nothing."""
    if len(argv) < 3 or argv[0] not in ('npm', 'npm.cmd') or argv[1] != 'run':
        return None
    names = [a for a in argv[2:] if not a.startswith('-')][:1]
    try:
        table = json.loads((Path(root) / 'package.json').read_text(encoding='utf-8'))['scripts']
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'qualification'))
        from eveos_qualification_manifest import transitive_inventory
        records, _ = transitive_inventory(names, table)
    except Exception:
        return 'unresolved'
    bodies = sorted({f"{r['id']}={table[r['id']]}" for r in records if r['kind'] == 'script'})
    return hashlib.sha256('\n'.join(bodies).encode()).hexdigest()


def touches_dex(paths):
    return any(p.startswith('tools/dex/') for p in paths)


def port_overrides(root):
    """Use the canonical service-port registry rather than duplicating setting names."""
    try:
        ports = json.loads((Path(root) / 'config/eveos-ports.json').read_bytes())['ports']
        if not isinstance(ports, dict) or not ports:
            return None
    except FileNotFoundError:
        # A disposable non-EveOS fixture has no canonical registry; a real checkout must.
        if ((Path(root) / 'server_modules/eveos_ports.py').exists() or
                (Path(root) / 'tools/qualification/eveos_qualification_manifest.v3.json').exists()):
            return None
        return {}
    except (OSError, ValueError, KeyError, TypeError):
        return None
    # The ordinary environment context already includes EVEOS_/DEX_ settings.
    return {name: os.environ.get(name) for name in sorted(ports)
            if not name.startswith(('EVEOS_', 'DEX_'))}


def browser_context():
    """Bind browser settings without retaining endpoint credentials or raw paths."""
    settings = {name: value for name, value in os.environ.items()
                if name.startswith(('PW_', 'PLAYWRIGHT_'))}
    # The shared browser launcher accepts CDP or browser WebSocket endpoints;
    # even an unchanged localhost endpoint can refer to different browser state.
    attached = any(value and name.endswith(('_CDP_ENDPOINT', '_BROWSER_WS_ENDPOINT'))
                   for name, value in settings.items())
    return dict(settings={name: hashlib.sha256(value.encode('utf-8', 'surrogatepass')).hexdigest()
                          for name, value in sorted(settings.items())}, attachment=attached)


def context(root, argv, dex=False, case=False):
    node = subprocess.run(['node', '--version'], capture_output=True, text=True).stdout.strip()
    env = {k: v for k, v in os.environ.items() if k.startswith(('EVEOS_', 'DEX_')) and k not in PER_RUN_ENV}
    found = dict(scripts=scripts(root, argv), node=node, python=platform.python_version(),
                 lock=blob(root, 'package-lock.json'), argv=argv, env=env, portOverrides=port_overrides(root),
                 browser=browser_context())
    if dex or case or os.name == 'nt':
        found['observer'] = {p: blob(root, p) for p in (*OBSERVER, 'tools/dex/execution_observations.py',
                                                        'tools/dex/check_reuse.py')}
    return found


def source_witness(root):
    """Reuse the native Git/worktree witness for observation stability, not qualification."""
    root = Path(root).resolve()
    folder = str(Path(__file__).resolve().parents[1] / 'qualification')
    sys.path.insert(0, folder)
    try:
        from eveos_qualification_manifest import source_fingerprint, validate_manifest
        manifest = root / 'tools/qualification/eveos_qualification_manifest.v3.json'
        if manifest.is_file():
            validated = validate_manifest(json.loads(manifest.read_bytes()),
                                          json.loads((root / 'package.json').read_bytes()))
        else:
            # A disposable repo has no qualification identity. Nulls are not evidence.
            validated = dict(manifestIdentity=None, coverageGraphIdentity=None)
        return source_fingerprint(validated, root=root)[0]
    except Exception:
        return None  # An unavailable witness is never a reusable pass.
    finally:
        sys.path.pop(0)


def ignored_inputs(root, paths):
    """Select relevant Git-ignored footprint paths, without scanning the ignored tree."""
    names = {p: p[4:] if p.startswith('dir:') else p for p in paths
             if relevant(p) and p != 'git:' and not p.startswith('net:')}
    names = {p: n for p, n in names.items() if n not in ('', '.')}
    if not names:
        return set()
    try:
        raw = b''.join(os.fsencode(n) + b'\0' for n in sorted(set(names.values())))
        result = subprocess.run(['git', 'check-ignore', '-z', '--stdin'], cwd=root,
                                input=raw, capture_output=True)
        if result.returncode not in (0, 1):
            return None
        ignored = set(map(os.fsdecode, filter(None, result.stdout.split(b'\0'))))
        if not ignored <= set(names.values()):
            return None
        return {p for p, n in names.items() if n in ignored}
    except (OSError, UnicodeError):
        return None


def ignored_witness(root, argv):
    """Before an actual run, hash only known ignored dependencies (even candidate rows)."""
    prior = entry(root, argv) or {}
    paths = ignored_inputs(root, prior.get('files', {}))
    return None if paths is None else {p: blob(root, p, allow_missing=True) for p in paths}


def stable(row):
    return row.get('sourceStable') is True and row.get('witnessVersion') == WITNESS_VERSION


def load(root):
    # A concurrent Windows reader can deny the atomic replacement of this file.
    with _WRITE_LOCK:
        try:
            data = json.loads((Path(root) / STORE).read_text(encoding='utf-8'))
            if data.get('schema') == SCHEMA:
                return data
        except (OSError, ValueError):
            pass
        return dict(schema=SCHEMA, checks={})


def external_execution_reason(argv, ctx, paths=()):
    """One nonreuse policy for both whole checks and individual cases."""
    if ctx['browser']['attachment']:
        return 'external browser attachment: not reusable'
    network = sorted(p[4:] for p in paths if p.startswith('net:'))
    if network or 'live' in ' '.join(argv):
        return 'live service: ' + (', '.join(network[:3]) or 'by name')
    return None


def decide(root, argv):
    """(carry, unchanged share, changed paths) for this command's last footprint."""
    entry = load(root)['checks'].get(' '.join(argv))
    if not entry:
        return False, 0.0, ['no earlier run']
    if not stable(entry):
        return False, 0.0, ['source stability not established']
    weights = entry['files']
    if not weights:
        return False, 0.0, ['no observed inputs']
    changed = sorted(p for p, row in weights.items()
                     if blob(root, p, allow_missing=row['blob'] == MISSING) != row['blob'])
    total = sum(row['weight'] for row in weights.values()) or 1
    same = 1 - sum(weights[p]['weight'] for p in changed) / total
    now = context(root, argv, touches_dex(weights))
    if now['portOverrides'] is None:
        return False, 0.0, ['registered port settings unavailable']
    if 'env' not in entry['context']:
        now.pop('env')  # Footprints recorded before settings were tracked.
    if entry['context'] != now:
        changed.insert(0, 'scripts or runtime')
        same = min(same, 0.0)
    if reason := external_execution_reason(argv, now, weights):
        return False, same, [reason]
    if entry.get('seededFrom') and not changed:
        changed = [p for p in data_changes(root, entry['seededFrom']) if p not in entry.get('seedReviewed', [])]
    return entry['exit'] == 0 and not changed, same, changed


def data_changes(root, commit):
    """A footprint seeded from a run without read tracking holds only while no non-code file changed
    and no file was added, removed or renamed (folder scans could not be seen)."""
    def git(*args):
        out = subprocess.run(['git', *args], cwd=root, capture_output=True, text=True)
        return None if out.returncode else out.stdout.split()
    modified, moved = git('diff', '--name-only', commit, '--'), git('diff', '--name-only', '--diff-filter=ADR', commit, '--')
    if modified is None or moved is None:
        return ['seed commit unavailable']
    new = git('ls-files', '--others', '--exclude-standard') or []
    found = {p for p in modified if not p.endswith(CODE)} | set(moved) | set(new)
    return sorted(p for p in found if relevant(p))[:20]


def entry(root, argv):
    return load(root)['checks'].get(' '.join(argv))


def footprint_files(root, weights, *, ignored=()):
    return {p: dict(blob=b, weight=max(1, w)) for p, w in sorted(weights.items())
            if relevant(p) and (b := blob(root, p, allow_missing=p in ignored))}


def store_footprint(root, argv, code, files, *, source_stable=False, **extra):
    row = dict(exit=code, at=int(time.time()), files=files, sourceStable=source_stable,
               witnessVersion=WITNESS_VERSION if source_stable else None,
               context=context(root, argv, touches_dex(files)), **extra)
    update_checks(root, {' '.join(argv): row})
    return len(files)


def record(root, argv, code, weights, *, source_stable=False, **extra):
    """Store the footprint from what this run executed and read; weights = {path: hit count}."""
    return store_footprint(root, argv, code, footprint_files(root, weights),
                           source_stable=source_stable, **extra)


def record_observed(root, argv, code, weights, before, **extra):
    """After a stable visible-source run, retain only witnessed ignored inputs as reusable."""
    ignored = ignored_inputs(root, weights)
    files = footprint_files(root, weights, ignored=ignored or ())
    witnessed = (before is not None and ignored is not None and
                 all(p in files and before.get(p) == files[p]['blob'] for p in ignored))
    if not witnessed:
        mark_unstable(root, argv, code)  # Also retire old per-case reuse.
    store_footprint(root, argv, code, files, source_stable=witnessed, **extra)
    return witnessed


def mark_unstable(root, argv, code):
    """Retain historical footprints but disable reuse after an unsealed actual execution."""
    key = ' '.join(argv)
    with _WRITE_LOCK:
        existing = load(root)['checks']
        rows = {name: dict(row, sourceStable=False) for name, row in existing.items()
                if name == key or name.startswith(key + ' :: ')}
        rows.setdefault(key, dict(exit=code, files={}, context={}, at=int(time.time())))
        rows[key].update(sourceStable=False, lastUnstableExit=code)
        update_checks(root, rows)


def update_checks(root, rows):
    # Verify gates finish on worker threads; merge and replace as one transaction.
    with _WRITE_LOCK:
        store = load(root)
        store['checks'].update(rows)
        target = Path(root) / STORE
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix('.tmp')
        tmp.write_text(json.dumps(store, sort_keys=True), encoding='utf-8')
        for attempt in range(6):
            try:
                os.replace(tmp, target)
                break
            except PermissionError as error:
                # Windows can briefly deny replace while another reader or scanner has it open.
                if getattr(error, 'winerror', None) not in (5, 32) or attempt == 5:
                    raise
                time.sleep(0.05 * (attempt + 1))


def cached_blob(root, path, cache):
    # dict.setdefault(path, blob(...)) eagerly rehashes even a cached path.
    if path not in cache:
        cache[path] = blob(root, path, allow_missing=True)
    return cache[path]


def case_carry(root, argv):
    """Case ids under this command whose own last pass footprint is unchanged (one context, cached hashes)."""
    prefix, cache, carried = ' '.join(argv) + ' :: ', {}, []
    plain, dex = context(root, argv, case=True), context(root, argv, True, case=True)
    if plain['portOverrides'] is None or dex['portOverrides'] is None or external_execution_reason(argv, plain):
        return []
    for key, entry in load(root)['checks'].items():
        if not key.startswith(prefix) or entry['exit'] != 0 or not stable(entry):
            continue
        if entry['context'] != (dex if touches_dex(entry['files']) else plain):
            continue
        files = entry['files']
        if not files or external_execution_reason(argv, plain, files):
            continue
        if all(cached_blob(root, p, cache) == row['blob'] for p, row in files.items()):
            carried.append(key[len(prefix):])
    return carried


def record_cases(root, argv, rows, *, source_stable=False):
    """Store one footprint per case that ran: what it entered and read, plus suite-level inputs no case owns."""
    session = rows.pop('', {})
    fixtures = {}  # setUpClass/tearDownClass inputs, by class.
    for key in [k for k in rows if k.startswith('class:')]:
        row = rows.pop(key)
        fixtures[key[len('class:'):]] = set(row['files']) | set(row['reads'])
    entered = set().union(*(row['files'] for row in rows.values()), *fixtures.values()) if rows else set()
    # Code run outside a case (fixtures, setUpClass) and files read then matter to every case; an
    # imported module belongs to the cases that call into it, or to all when none does (constants).
    shared = (set(session.get('files', [])) | set(session.get('reads', []))
              | (set(session.get('imports', [])) - entered))
    updates, cache = {}, {}
    # Only keep missing paths witnessed by the suite's actual ignored-input footprint.
    missing = {p for p, row in (entry(root, argv) or {}).get('files', {}).items() if row['blob'] == MISSING}
    plain, dex = context(root, argv, case=True), context(root, argv, True, case=True)
    for case, row in rows.items():
        paths = shared | set(row['files']) | set(row['reads']) | fixtures.get(case.rsplit('.', 1)[0], set())
        files = {p: dict(blob=b, weight=1) for p in sorted(paths)
                 if relevant(p) and (b := cached_blob(root, p, cache)) and (b != MISSING or p in missing)}
        updates[' '.join(argv) + ' :: ' + case] = dict(
            exit=0 if row.get('outcome') == 'pass' else 1, at=int(time.time()), sourceStable=source_stable,
            witnessVersion=WITNESS_VERSION if source_stable else None,
            context=dex if touches_dex(files) else plain, files=files)
    update_checks(root, updates)
    return len(rows)


def case_paths(root, argv, cases):
    """Every path the carried cases' footprints hold, so the whole command keeps depending on them."""
    checks, prefix = load(root)['checks'], ' '.join(argv) + ' :: '
    return sorted({p for case in cases for p in checks.get(prefix + case, {}).get('files', {})})
