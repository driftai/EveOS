"""dex useful: which observed statements contribute to verified behavior.

Observed only means a check ran a statement. A statement is useful when a check notices it is gone:
this samples observed statements (from the observation store), removes one at a time in a separate
Git worktree (Python: the statement becomes `pass`; JavaScript: an empty statement), and reruns the
passing checks whose footprints include that file. KILLED = some check failed; SURVIVED = every check
still passed (observed but unverified, or an equivalent mutant: deleting it changed nothing). Rates are
reported per area with Wilson 95% intervals. Evidence, not a verdict: a survivor is a lead to read.
"""
import argparse, hashlib, json, math, os, platform, random, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path
from repin import blob_id, revision_bytes

HERE = Path(__file__).resolve().parent
STORE = Path('data/runtime/dex-observations')
KINDS = {'Expr', 'Assign', 'AugAssign', 'AnnAssign', 'Return', 'If', 'For', 'While', 'Raise', 'Try', 'With',
         'Delete', 'ExpressionStatement', 'IfStatement', 'ReturnStatement', 'ForStatement', 'ForOfStatement',
         'ForInStatement', 'WhileStatement', 'ThrowStatement', 'TryStatement', 'SwitchStatement'}
NOT_PRODUCT = ('tests/', 'tools/smoke/', 'tools/fixtures/', 'tools/qualification/', 'tools/hooks/')
NOT_PRODUCT_SEGMENTS = ('/tests/', '/smoke/', '/fixtures/')


def is_test(path):
    name = path.rsplit('/', 1)[-1]
    return (path.startswith(NOT_PRODUCT)
            or any(seg in path for seg in NOT_PRODUCT_SEGMENTS)
            or name.startswith('test_')
            or any(tag in name for tag in ('.test.', '.spec.', '.smoke.', '-smoke.', '_smoke.', '-regression.'))
            or name.endswith('_test.py') or (path.startswith('tools/extensions/') and name.endswith('-browser.cjs')))

def area(path):
    parts = path.split('/')
    if parts[0] == 'js':
        return 'js/' + (parts[3] if len(parts) > 4 and parts[2] == 'features' else parts[1])
    if parts[0] in ('server', 'server_modules'):
        return 'server'
    return '/'.join(parts[:2]) if parts[0] == 'tools' else parts[0]

def wilson(k, n, z=1.96):
    if not n:
        return None
    p = k / n
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    return round(max(0, centre - half), 3), round(min(1, centre + half), 3)

def blob(path):
    return blob_id(Path(path).read_bytes())
def probe_source(worktree, path, oid):
    # Use the same exact clean-filter witness as repin; never mutate a different blob.
    target = Path(worktree).resolve()/path
    try:
        if not target.is_file() or target.resolve(strict=True) != target:
            return None
        raw = target.read_bytes()
    except OSError:
        return None
    if blob_id(raw) == oid:
        return raw, raw
    source = revision_bytes(worktree, None, path)
    if (source is not None and blob_id(source) == oid and b'\r' not in source
            and raw == source.replace(b'\n', b'\r\n')):
        return raw, source
    return None


def probe_bytes(probe, text):
    data = text.encode('utf-8')
    return data.replace(b'\n', b'\r\n') if probe['crlfCheckout'] else data
def probe_context(root, worktree):
    from snapshot import git, commit_coordinates
    from check_reuse import context, source_witness
    root, worktree = Path(root).resolve(), Path(worktree).resolve()
    if root == worktree or any(Path(git(p, 'rev-parse', '--show-toplevel').decode().strip()).resolve() != p
                               for p in (root, worktree)):
        raise ValueError('Use a separate Git worktree root for usefulness probes')
    commit, tree = commit_coordinates(root)
    if commit_coordinates(worktree) != (commit, tree) or git(worktree, 'status', '--porcelain=v1', '-z', '--untracked-files=all'):
        raise ValueError('Use a clean separate worktree at the same commit and tree')
    # Record only a digest, never the raw settings or paths. This is local historical evidence,
    # not proof that outside inputs or another machine are equivalent.
    material = dict(settings=context(worktree, [], dex=True), system=platform.system(),
                    machine=platform.machine(), host=platform.node(), worktree=str(worktree))
    digest = hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest()
    return dict(commit=commit, tree=tree, sourceWitness=source_witness(worktree),
                environmentSha256=digest, scope='LOCAL_HISTORICAL_PROBE')


def runner(key, files=()):
    """How to rerun one footprinted check alone: npm script, direct node/python, unittest or node test."""
    if ' :: ' not in key:
        if key.startswith('npm.cmd run --silent '):
            key = 'npm ' + key[len('npm.cmd '):]
        return key if key.startswith(('npm run --silent ', 'node ', 'python ')) else None
    command, case = key.split(' :: ', 1)
    if case.startswith('node:'):
        return 'node --test ' + case[len('node:'):]
    words = command.split()
    if 'unittest' in words and not case.startswith('__main__.'):
        if '-t' in words or '-s' in words:
            flag = '-t' if '-t' in words else '-s'
            return f"unittest {words[words.index(flag) + 1]} {case}"
        mod = case.split('.', 1)[0] + '.py'
        hit = next((p for p in files if p == mod or p.endswith('/' + mod)), '')
        if hit:
            return f"unittest {hit.rsplit('/', 1)[0] if '/' in hit else '.'} {case}"
    return None


def command_of(probe, env):
    if probe.startswith('unittest '):
        _, folder, case = probe.split(' ', 2)
        return [sys.executable, '-B', '-m', 'unittest', case], dict(env, PYTHONPATH=folder)
    argv = probe.split()
    if probe.startswith('node --test '):
        from role_obligations import NODE_TEST_REPORTERS, explicit_targets
        first = 3 if len(argv) > 3 and argv[2] in NODE_TEST_REPORTERS else 2
        if len(explicit_targets(probe) or ()) == len(argv) - first > 0:
            return argv, env
        return ['node', '--test', probe[len('node --test '):]], env  # Preserve a single path with spaces.
    if argv[0] == 'python':
        argv[0] = sys.executable
    elif os.name == 'nt' and argv[0] == 'npm':
        argv[0] = 'npm.cmd'
    return argv, env

STOP = frozenset('js py cjs mjs modules features ui core tools smoke test npm run silent node unittest app web dex server helpers utils shared'.split())
def relevance(path, probe):
    tok = lambda s: {t for t in re.split(r'[^a-z0-9]+', s.lower()) if len(t) >= 3 and t not in STOP}
    return len(tok(path) & tok(probe))
def candidates(root, parser, budget, timings=None, max_checks=6, *, areas=None, criticality_filter=None, paths_filter=None):
    """Observed statements of product files whose covering passing checks fit the time budget."""
    sys.path.insert(0, str(HERE))
    from check_reuse_store import load as load_footprints
    from cell_clauses import criticality
    from freshness import Snapshot, measurements
    from execution_observations import hits_for
    from usefulness_fast import accepted_blobs, select_routes
    checks = load_footprints(root)['checks']
    if not checks and (Path(root) / STORE / 'footprints.json').is_file():
        checks = json.loads((Path(root) / STORE / 'footprints.json').read_text()).get('checks', {})
    snap = Snapshot(root, 'HEAD')
    observed = hits_for(root, snap)
    area_set, path_set = (set(areas) if areas else None), (set(paths_filter) if paths_filter is not None else None)
    paths = sorted(p for p in observed if not is_test(p)
                   and (path_set is None or p in path_set)
                   and (area_set is None or area(p) in area_set)
                   and (criticality_filter is None or criticality(p) == criticality_filter))
    path_blobs, covering = accepted_blobs(root, snap, paths), {}
    for key, entry in checks.items():
        probe = runner(key, entry.get('files', ()))
        if probe is None or entry['exit'] != 0:
            continue
        name = key.removeprefix('npm run --silent ').removeprefix('npm.cmd run --silent ')
        seconds = entry.get('seconds') or (timings or {}).get(name) or (2 if ' :: ' in key else 60)
        nfiles = len(entry['files'])
        for path, row in entry['files'].items():
            allowed = path_blobs.get(path)
            if not allowed or row.get('blob') not in allowed: continue
            weight = int(row.get('weight') or 1)
            rel = relevance(path, probe)
            if not rel and nfiles > 100 and weight <= 1: continue
            tier = 0 if (rel and nfiles <= 150) else (1 if nfiles <= 50 else (2 if rel else 3))
            exec_rank = 0 if weight > 1 else 1
            candidate = (exec_rank, tier, -weight if weight > 1 else 0, -rel, round(float(seconds), 2), nfiles, probe)
            routes = covering.setdefault(path, {})
            routes[probe] = min(routes.get(probe, candidate), candidate)
    selected = {p: select_routes(covering.get(p, {}), budget, max_checks) for p in paths}
    paths = [p for p in paths if selected[p]]
    if not paths: return []
    try: measured = list(measurements(snap, paths, parser, full_paths=paths))
    except TypeError: measured = list(measurements(snap, paths, parser))
    rows = []
    for path, data in measured:
        oid, runs, hits, crit = snap.by_path[path].oid, selected[path], observed[path], criticality(path)
        for unit in data.get('units', []):
            size = unit.get('end', 0) - unit.get('start', 0) if 'start' in unit else unit['endLine'] - unit['line']
            if unit['ordinal'] in hits and unit['kind'] in KINDS and size < (1500 if 'start' in unit else 25):
                rows.append(dict(path=path, oid=oid, area=area(path), criticality=crit, unit=unit, checks=runs))
    return rows


def mutate(text, unit):
    """The source with one statement removed, or None when that is not a real probe."""
    if 'start' in unit:  # Parser offsets are UTF-16 code units.
        raw = text.encode('utf-16-le')
        body = raw[2 * unit['start']:2 * unit['end']].decode('utf-16-le')
        if body.lstrip().startswith(('"', "'", '(function', '(()', '(!function')):
            return None  # A directive or outer module IIFE wrapper.
        return (raw[:2 * unit['start']] + ';'.encode('utf-16-le') + raw[2 * unit['end']:]).decode('utf-16-le')
    lines = text.encode('utf-8').splitlines(keepends=True)  # Python columns are UTF-8 byte offsets.
    first, last = unit['line'] - 1, unit['endLine'] - 1
    head, tail = lines[first][:unit['column']], lines[last][unit['endColumn']:]
    if unit['kind'] == 'Expr' and lines[first][unit['column']:].lstrip()[:1] in (b'"', b"'"):
        return None  # A docstring.
    if lines[first][unit['column']:].startswith(b'elif'):
        return None
    return (b''.join(lines[:first]) + head + b'pass' + tail + b''.join(lines[last + 1:])).decode('utf-8')

def neutral(text, unit):
    """The same behavior with different bytes at that statement: a check failing on this pins text."""
    if 'start' in unit:
        raw = text.encode('utf-16-le')
        return (raw[:2 * unit['start']] + '/*dex*/'.encode('utf-16-le') + raw[2 * unit['start']:]).decode('utf-16-le')
    lines = text.splitlines(keepends=True)
    line = lines[unit['endLine'] - 1]
    body = line.rstrip('\r\n')
    if '#' in body or body.endswith(('\\', '"' * 3, "'" * 3)):
        return None
    lines[unit['endLine'] - 1] = body + '  # dex' + line[len(body):]
    return ''.join(lines)

def valid(path, text):
    if path.endswith('.py'):
        try:
            compile(text, path, 'exec')
            return True
        except SyntaxError:
            return False
    module = path.endswith('.mjs') or 'import ' in text[:2000] or 'export ' in text
    check = subprocess.run(['node', '--input-type=' + ('module' if module else 'commonjs'), '--check'],
                           input=text, text=True, capture_output=True)
    return check.returncode == 0

def run_check(worktree, key, env, timeout):
    argv, env = command_of(key, env)
    try:
        done = subprocess.run(argv, cwd=worktree, env=env, capture_output=True, timeout=timeout)
        return done.returncode
    except subprocess.TimeoutExpired:
        return 'timeout'

def restore(worktree):
    """Checks may regenerate tracked files; put every tracked file back before the next probe."""
    changed = subprocess.run(['git', '-C', worktree, 'diff', '--name-only', '-z'], capture_output=True, check=True).stdout
    names = [n for n in changed.decode().split('\0') if n]
    if names:
        subprocess.run(['git', '-C', worktree, 'checkout', '--', *names], check=True)
    return names


def open_auto_worktree(root):
    from usefulness_fast import open_auto_worktree as _open; return _open(root)
def close_auto_worktree(root, wt):
    from usefulness_fast import close_auto_worktree as _close; return _close(root, wt)

def cli(args):
    root = os.path.realpath(args.repo)
    sys.path.insert(0, str(HERE))
    if args.report_only:
        return report(args.out, verbose=bool(getattr(args, 'verbose', False)))
    auto_wt = None if args.worktree else open_auto_worktree(root)
    worktree = args.worktree or auto_wt
    try:
        return _run_probes(args, root, worktree, auto_managed=bool(auto_wt))
    finally:
        if auto_wt:
            close_auto_worktree(root, auto_wt)


def _run_probes(args, root, worktree, *, auto_managed=False):
    from js_measurement import verified_flow_parser
    configured = (args.flow_parser or os.environ.get('DEX_TEST_PARSER') or subprocess.run(
        ['git', '-C', root, 'config', '--local', '--default', '', '--get', 'eveos.dexFlowParser'],
        capture_output=True, text=True).stdout.strip())
    parser, origin = verified_flow_parser(configured), probe_context(root, worktree)
    out = Path(args.out) if args.out else Path(root) / 'data/runtime/dex-useful' / f"probes-{origin['commit'][:8]}.jsonl"
    prior = [json.loads(line) for line in out.read_text(encoding='utf-8').splitlines()] if out.exists() else []
    if prior and (not origin['sourceWitness'] or any(r.get('origin') != origin for r in prior)):
        raise ValueError('Existing probe results have different or unknown provenance; use a new output file')
    done, timings = {(r['path'], r['ordinal'], r.get('blob')) for r in prior}, {}
    if args.timings:
        for line in Path(args.timings).read_text().splitlines():
            name, _, seconds = line.split('\t')[:3]
            timings[name] = float(seconds)
    from cell_clauses import CRITICALITY_ORDER
    crit_filter, area_filter = getattr(args, 'criticality', None), getattr(args, 'area', None)
    from usefulness_fast import drop_equivalent, recheck_sample, recheck_target_paths, run_probe_groups, spread_sample, stage_validated_probes
    recheck, probe_dir = getattr(args, 'recheck_survivors', None), Path(root) / 'data/runtime/dex-useful'
    target_paths = recheck_target_paths(recheck, areas=area_filter, probe_dir=probe_dir) if recheck else None
    try:
        pool = candidates(root, parser, args.budget, timings, args.max_checks,
                          areas=area_filter, criticality_filter=crit_filter, paths_filter=target_paths)
    except TypeError:
        pool = candidates(root, parser, args.budget, timings, args.max_checks)
    if crit_filter: pool = [r for r in pool if r.get('criticality') == crit_filter]
    if area_filter: pool = [r for r in pool if r.get('area') in set(area_filter)]
    sample = recheck_sample(pool, recheck, areas=area_filter, probe_dir=probe_dir) if recheck else spread_sample(drop_equivalent(pool, worktree), args.per_area, args.seed, CRITICALITY_ORDER)
    env = dict(os.environ, DEX_OBSERVE='0', EVEOS_REQUIRE_FRESH_SMOKES='1')
    if configured and not env.get('DEX_TEST_PARSER'):
        p = Path(parser)
        env['DEX_TEST_PARSER'] = str((Path(root) / p).resolve() if not p.is_absolute() else p.resolve())
    out.parent.mkdir(parents=True, exist_ok=True)
    started, ready, staged = time.time(), {}, []
    for row in sample:
        if (row['path'], row['unit']['ordinal'], row['oid']) in done:
            continue
        target, source = Path(worktree) / row['path'], probe_source(worktree, row['path'], row['oid'])
        if source is None:
            continue
        raw, committed = source
        probe = dict(row=row, target=target, original=raw, source=committed.decode('utf-8'), crlfCheckout=raw != committed)
        mutant = mutate(probe['source'], row['unit'])
        if mutant is not None:
            staged.append((probe, mutant))
    for probe in stage_validated_probes(staged, neutral, probe_bytes, valid):
        ready.setdefault(tuple(probe['row']['checks']), []).append(probe)
    req_jobs = getattr(args, 'jobs', 1)
    jobs = (min(4, max(1, len(ready))) if req_jobs == 0 else max(1, req_jobs)) if auto_managed else 1
    run_probe_groups(root, worktree, args, env, origin, out, ready, started,
                     open_auto_worktree, close_auto_worktree, run_check, restore, probe_group, jobs=jobs)
    report(out, verbose=bool(getattr(args, 'verbose', False))) if out.exists() else print('DEX_USEFUL no eligible probes completed; no rate established')


def record(ctx, probe, checks, verdict, caught=None, pinned=()):
    row = probe['row']
    line = json.dumps(dict(path=row['path'], area=row['area'], ordinal=row['unit']['ordinal'],
                           line=row['unit']['line'], kind=row['unit']['kind'], verdict=verdict,
                           caught=caught, pinned=list(pinned), checks=len(checks), ran=list(checks)[:3],
                           blob=row['oid'], origin=ctx['origin'],
                           checkSetSha256=hashlib.sha256(json.dumps(sorted(checks)).encode()).hexdigest())) + '\n'
    lock = ctx.get('write_lock')
    def append():
        with ctx['out'].open('a', encoding='utf-8') as fh: fh.write(line)
    if lock is not None:
        with lock: append()
    else: append()


def probe_group(ctx, checks, batch):
    """Group testing: remove every statement in the batch at once. All checks pass: every one survived.
    A failure splits the batch in halves until single statements get the full verdict with controls."""
    if len(batch) == 1:
        return probe_one(ctx, checks, batch[0])
    from usefulness_fast import adaptive_timeout
    args, env, durs = ctx['args'], ctx['env'], ctx.get('durations', {})
    failed = rebuilt = None
    try:
        for probe in batch:
            probe['target'].write_bytes(probe['mutant'])
        for key in checks:
            status = run_check(args.worktree, key, env, adaptive_timeout(args.timeout, durs.get(key)))
            if any(p['target'].read_bytes() != p['mutant'] for p in batch):
                rebuilt = key
                break
            if status != 0:
                failed = key
                break
    finally:
        for probe in batch:
            probe['target'].write_bytes(probe['original'])
        restore(args.worktree)
    if rebuilt or failed:
        suspect = rebuilt or failed  # Try the check that failed first: halves fail fast.
        order = [suspect] + [k for k in checks if k != suspect]
        half = len(batch) // 2
        probe_group(ctx, order, batch[:half])
        return probe_group(ctx, order, batch[half:])
    for probe in batch:
        record(ctx, probe, checks, 'SURVIVED')


def probe_one(ctx, checks, probe):
    from usefulness_fast import adaptive_timeout
    args, env, pins, durs = ctx['args'], ctx['env'], ctx['pins'], ctx.get('durations', {})
    row, target, original, mutant = probe['row'], probe['target'], probe['original'], probe['mutant']
    verdict, caught, pinned, passed, inconclusive = 'SURVIVED', None, [], False, False
    try:
        target.write_bytes(mutant)
        for key in checks:
            if key in pins.get(row['path'], ()): continue
            limit = adaptive_timeout(args.timeout, durs.get(key))
            status = run_check(args.worktree, key, env, limit)
            if target.read_bytes() != mutant:  # The check rebuilt the file: not measured.
                verdict = 'REGENERATED'; break
            if status == 0: passed = True; continue
            if status == 'timeout': inconclusive = True; continue
            if 'neutral' in probe: ctrl_bytes = probe['neutral']
            else:
                control = neutral(probe['source'], row['unit'])
                ctrl_bytes = probe_bytes(probe, control) if (control is not None and valid(row['path'], control)) else None
            if ctrl_bytes is None: inconclusive = True; continue
            target.write_bytes(ctrl_bytes)
            still = run_check(args.worktree, key, env, limit)
            control_unchanged = target.read_bytes() == ctrl_bytes
            target.write_bytes(mutant)
            if still == 'timeout' or not control_unchanged: inconclusive = True; continue
            if still != 0:  # Fails on any byte change: a text pin, not behavior.
                pins.setdefault(row['path'], set()).add(key); pinned.append(key); continue
            verdict, caught = 'KILLED', key; break
        if verdict == 'SURVIVED':
            verdict = 'INCONCLUSIVE' if inconclusive else 'SURVIVED' if passed else 'PINNED_ONLY'
    finally:
        target.write_bytes(original)
        restore(args.worktree)
    record(ctx, probe, checks, verdict, caught, pinned)


def report(out, *, verbose=False):
    with Path(out).open(encoding='utf-8') as handle:
        rows = [json.loads(line) for line in handle]
    areas = {}
    stamped = sum(bool(r.get('blob') and isinstance(r.get('origin'), dict) and r['origin'].get('sourceWitness')) for r in rows)
    print(f'DEX_USEFUL origin-stamped {stamped}/{len(rows)} (historical sample, no qualification credit)')
    for r in rows:  # A text pin or a rebuilt file: behavior unmeasured, not survived.
        if r['verdict'] in ('KILLED', 'SURVIVED'):
            areas.setdefault(r['area'], []).append(r['verdict'] == 'KILLED')
    for label, v in (('pinned-only', 'PINNED_ONLY'), ('regenerated by a check', 'REGENERATED'), ('inconclusive', 'INCONCLUSIVE')):
        print(f"DEX_USEFUL {label} (excluded): {sum(r['verdict'] == v for r in rows)}")
    total = [k for v in areas.values() for k in v]
    for name, kills in sorted(areas.items()) + [('ALL', total)]:
        print(f"DEX_USEFUL {name}: killed {sum(kills)}/{len(kills)} interval {wilson(sum(kills), len(kills))}")
    surv = [r for r in rows if r['verdict'] == 'SURVIVED' and r.get('ran')]
    limit = 20 if verbose else 8
    for r in surv[:limit]:  # Extend a check that already runs it.
        hints = [c if verbose else (c if len(c) <= 90 else c[:87] + '...') for c in r['ran'][:(3 if verbose else 2)]]
        print(f"DEX_USEFUL survivor {r['path']}:{r.get('line')} extend: {', '.join(hints)}")
    if len(surv) > limit:
        print(f"DEX_USEFUL +{len(surv) - limit} more survivors omitted (pass --verbose or run `dex.py brief`)")

def arguments(sub):
    p = sub.add_parser('useful', help='sampled statement-removal probes: observed vs verified')
    p.add_argument('--repo', default='.'); p.add_argument('--worktree', help='explicit clean Git worktree (default: auto-managed detached worktree)')
    p.add_argument('--auto-worktree', action='store_true', help='accepted for compatibility (now the default when --worktree is omitted)')
    p.add_argument('--out', default='', help='JSONL output (default data/runtime/dex-useful/probes-<commit>.jsonl)')
    p.add_argument('--per-area', type=int, default=8); p.add_argument('--budget', type=float, default=30, help='max seconds of covering checks per statement')
    p.add_argument('--timeout', type=float, default=240); p.add_argument('--max-seconds', type=float, default=3000)
    p.add_argument('--seed', type=int, default=20261223); p.add_argument('--flow-parser', default='')
    p.add_argument('--report-only', action='store_true'); p.add_argument('--timings', default='')
    p.add_argument('--max-checks', type=int, default=6)
    p.add_argument('--group', type=int, default=4, help='statements removed together per run (1 = one at a time)')
    p.add_argument('--jobs', type=int, default=0, help='parallel auto-worktree workers (0 = auto up to 4 when auto-worktree is used)')
    p.add_argument('--criticality', choices=('CRITICAL', 'HIGH', 'STANDARD', 'LOW'), help='focus probes on one criticality tier')
    p.add_argument('--area', action='append', help='focus probes on one or more subsystem areas (repeatable)')
    p.add_argument('--recheck-survivors', action='append', help='recheck exact surviving/inconclusive (path, ordinal) probes from prior JSONL(s)')
    p.add_argument('--verbose', '-v', action='store_true', help='show up to 20 full survivor commands (default: compact 8)')

COMMAND = 'useful'
