"""dex useful: which observed statements contribute to verified behavior.

Observed only means a check ran a statement. A statement is useful when a check notices it is gone:
this samples observed statements (from the observation store), removes one at a time in a separate
Git worktree (Python: the statement becomes `pass`; JavaScript: an empty statement), and reruns the
passing checks whose footprints include that file. KILLED = some check failed; SURVIVED = every check
still passed (observed but unverified, or an equivalent mutant: deleting it changed nothing). Rates are
reported per area with Wilson 95% intervals. Evidence, not a verdict: a survivor is a lead to read.
"""
import argparse, hashlib, json, math, os, random, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
STORE = Path('data/runtime/dex-observations')
KINDS = {'Expr', 'Assign', 'AugAssign', 'AnnAssign', 'Return', 'If', 'For', 'While', 'Raise', 'Try', 'With',
         'Delete', 'ExpressionStatement', 'IfStatement', 'ReturnStatement', 'ForStatement', 'ForOfStatement',
         'ForInStatement', 'WhileStatement', 'ThrowStatement', 'TryStatement', 'SwitchStatement'}
NOT_PRODUCT = ('tests/', 'tools/smoke/', 'tools/fixtures/', 'tools/qualification/', 'tools/hooks/')


def is_test(path):
    name = path.rsplit('/', 1)[-1]
    return path.startswith(NOT_PRODUCT) or name.startswith('test_') or '.test.' in name or name.endswith('_test.py')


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
    raw = Path(path).read_bytes()
    return hashlib.sha1(b'blob %d\0' % len(raw) + raw).hexdigest()


def runner(key):
    """How to rerun one footprinted check alone: an npm script, one unittest case, one node test file."""
    if ' :: ' not in key:
        return key if key.startswith('npm run --silent ') else None
    command, case = key.split(' :: ', 1)
    if case.startswith('node:'):
        return 'node --test ' + case[len('node:'):]
    words = command.split()
    if 'unittest' in words and '-s' in words and not case.startswith('__main__.'):
        return f"unittest {words[words.index('-s') + 1]} {case}"
    return None


def command_of(probe, env):
    if probe.startswith('unittest '):
        _, folder, case = probe.split(' ', 2)
        return [sys.executable, '-B', '-m', 'unittest', case], dict(env, PYTHONPATH=folder)
    return probe.split(), env


def candidates(root, parser, budget, timings=None, max_checks=6):
    """Observed statements of product files whose covering passing checks fit the time budget."""
    sys.path.insert(0, str(HERE))
    from freshness import Snapshot, measurements
    store = json.loads((Path(root) / STORE / 'store.json').read_text())['blobs']
    checks = json.loads((Path(root) / STORE / 'footprints.json').read_text())['checks']
    snap = Snapshot(root, 'HEAD')
    covering = {}
    for key, entry in checks.items():
        probe = runner(key)
        if probe is None or entry['exit'] != 0:
            continue
        name = key[len('npm run --silent '):]
        seconds = entry.get('seconds') or (timings or {}).get(name) or (2 if ' :: ' in key else 60)
        for path, row in entry['files'].items():  # Narrow checks first: a whole-page smoke rarely targets one statement.
            covering.setdefault((path, row['blob']), []).append((len(entry['files']), seconds, probe))
    rows = []
    paths = sorted(r['path'] for oid, r in store.items() if r['path'] in snap.by_path
                   and snap.by_path[r['path']].oid == oid and not is_test(r['path']))
    for path, data in measurements(snap, paths, parser):
        oid = snap.by_path[path].oid
        runs, spent = [], 0  # Narrowest, then fastest, as many as fit the budget: kills are a lower bound.
        for _, seconds, probe in sorted(covering.get((path, oid), []))[:max_checks]:
            if spent + seconds > budget:
                break
            runs.append((seconds, probe))
            spent += seconds
        if not runs:
            continue
        hits = set(store[oid]['hits'])
        for unit in data.get('units', []):
            size = unit.get('end', 0) - unit.get('start', 0) if 'start' in unit else unit['endLine'] - unit['line']
            if unit['ordinal'] in hits and unit['kind'] in KINDS and size < (1500 if 'start' in unit else 25):
                rows.append(dict(path=path, oid=oid, area=area(path), unit=unit, checks=[k for _, k in runs]))
    return rows


def mutate(text, unit):
    """The source with one statement removed, or None when that is not a real probe."""
    if 'start' in unit:  # Parser offsets are UTF-16 code units.
        raw = text.encode('utf-16-le')
        body = raw[2 * unit['start']:2 * unit['end']].decode('utf-16-le')
        if body.lstrip().startswith(('"', "'")):
            return None  # A directive such as 'use strict'.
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
    changed = subprocess.run(['git', '-C', worktree, 'diff', '--name-only', '-z'], capture_output=True).stdout
    names = [n for n in changed.decode().split('\0') if n]
    if names:
        subprocess.run(['git', '-C', worktree, 'checkout', '--', *names], check=True)
    return names


def cli(args):
    root = os.path.realpath(args.repo)
    sys.path.insert(0, str(HERE))
    from js_measurement import verified_flow_parser
    parser = verified_flow_parser(args.flow_parser or os.environ.get('DEX_TEST_PARSER', ''))
    if args.report_only:
        return report(args.out)
    timings = {}
    if args.timings:  # script<TAB>exit<TAB>seconds, from an earlier per-check run
        for line in Path(args.timings).read_text().splitlines():
            name, _, seconds = line.split('\t')[:3]
            timings[name] = float(seconds)
    pool = candidates(root, parser, args.budget, timings, args.max_checks)
    random.Random(args.seed).shuffle(pool)
    by_area = {}
    for row in pool:  # Stratified: the same number of statements from every area, taken in turns.
        by_area.setdefault(row['area'], []).append(row)
    sample = [rows[i] for i in range(args.per_area) for rows in by_area.values() if i < len(rows)]
    env = dict(os.environ, DEX_OBSERVE='0', EVEOS_REQUIRE_FRESH_SMOKES='1')
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    done = {json.dumps([r['path'], r['ordinal']]) for r in map(json.loads, out.open())} if out.exists() else set()
    cache = out.with_suffix('.baseline.json')  # Unmutated check results at this worktree commit, kept across chunks.
    baseline, pins = (json.loads(cache.read_text()) if cache.exists() else {}), {}
    started = time.time()
    restore(args.worktree)
    ready = {}  # Probes that share the same passing checks, so one run can answer many of them.
    for row in sample:
        if json.dumps([row['path'], row['unit']['ordinal']]) in done:
            continue
        target = Path(args.worktree) / row['path']
        if blob(target) != row['oid']:
            continue  # The worktree must hold exactly the observed blob.
        original = target.read_text(encoding='utf-8')
        mutant = mutate(original, row['unit'])
        if mutant is None or not valid(row['path'], mutant):
            continue
        for key in row['checks']:
            if key not in baseline:
                baseline[key] = run_check(args.worktree, key, env, args.timeout) == 0
                cache.write_text(json.dumps(baseline))
                restore(args.worktree)
        checks = tuple(k for k in row['checks'] if baseline[k])
        if checks:
            ready.setdefault(checks, []).append(dict(row=row, target=target, original=original, mutant=mutant))
        if time.time() - started > args.max_seconds:
            break
    ctx = dict(args=args, env=env, pins=pins, out=out)
    for checks, probes in ready.items():
        while probes and time.time() - started <= args.max_seconds:
            batch, seen = [], set()
            for probe in list(probes):  # One statement per file per batch, so mutations never overlap.
                if probe['row']['path'] not in seen and len(batch) < args.group:
                    batch.append(probe)
                    seen.add(probe['row']['path'])
                    probes.remove(probe)
            probe_group(ctx, list(checks), batch)
    report(out)


def record(ctx, probe, checks, verdict, caught=None, pinned=()):
    row = probe['row']
    with ctx['out'].open('a') as fh:
        fh.write(json.dumps(dict(path=row['path'], area=row['area'], ordinal=row['unit']['ordinal'],
                                 line=row['unit']['line'], kind=row['unit']['kind'], verdict=verdict,
                                 caught=caught, pinned=list(pinned), checks=len(checks))) + '\n')


def probe_group(ctx, checks, batch):
    """Group testing: remove every statement in the batch at once. All checks pass: every one survived.
    A failure splits the batch in halves until single statements get the full verdict with controls."""
    if len(batch) == 1:
        return probe_one(ctx, checks, batch[0])
    args, env = ctx['args'], ctx['env']
    failed = rebuilt = None
    try:
        for probe in batch:
            probe['target'].write_text(probe['mutant'], encoding='utf-8')
        for key in checks:
            status = run_check(args.worktree, key, env, args.timeout)
            if any(p['target'].read_text(encoding='utf-8') != p['mutant'] for p in batch):
                rebuilt = key
                break
            if status != 0:
                failed = key
                break
    finally:
        for probe in batch:
            probe['target'].write_text(probe['original'], encoding='utf-8')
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
    args, env, pins = ctx['args'], ctx['env'], ctx['pins']
    row, target, original, mutant = probe['row'], probe['target'], probe['original'], probe['mutant']
    verdict, caught, pinned = 'SURVIVED', None, []
    try:
        target.write_text(mutant, encoding='utf-8')
        for key in checks:
            if key in pins.get(row['path'], ()):
                continue
            status = run_check(args.worktree, key, env, args.timeout)
            if target.read_text(encoding='utf-8') != mutant:  # The check rebuilt the file: not measured.
                verdict = 'REGENERATED'
                break
            if status == 0:
                continue
            control = neutral(original, row['unit'])
            if control is not None and valid(row['path'], control):
                target.write_text(control, encoding='utf-8')
                still = run_check(args.worktree, key, env, args.timeout)
                target.write_text(mutant, encoding='utf-8')
                if still != 0:  # Fails on any byte change: a text pin, not behavior.
                    pins.setdefault(row['path'], set()).add(key)
                    pinned.append(key)
                    continue
            verdict, caught = 'KILLED', key
            break
        if verdict == 'SURVIVED' and pinned and len(pinned) + len(pins.get(row['path'], ())) >= len(checks):
            verdict = 'PINNED_ONLY'
    finally:
        target.write_text(original, encoding='utf-8')
        restore(args.worktree)
    record(ctx, probe, checks, verdict, caught, pinned)


def report(out):
    rows = [json.loads(line) for line in Path(out).open()]
    areas = {}
    pinned_only = sum(r['verdict'] == 'PINNED_ONLY' for r in rows)
    regenerated = sum(r['verdict'] == 'REGENERATED' for r in rows)
    for r in rows:  # A text pin or a rebuilt file: behavior unmeasured, not survived.
        if r['verdict'] not in ('PINNED_ONLY', 'REGENERATED'):
            areas.setdefault(r['area'], []).append(r['verdict'] == 'KILLED')
    print(f'DEX_USEFUL pinned-only (excluded): {pinned_only}')
    print(f'DEX_USEFUL regenerated by a check (excluded): {regenerated}')
    total = [k for v in areas.values() for k in v]
    for name, kills in sorted(areas.items()) + [('ALL', total)]:
        print(f"DEX_USEFUL {name}: killed {sum(kills)}/{len(kills)} interval {wilson(sum(kills), len(kills))}")


def arguments(sub):
    p = sub.add_parser('useful', help='sampled statement-removal probes: observed vs verified')
    p.add_argument('--repo', default='.')
    p.add_argument('--worktree', required=True, help='a separate Git worktree at the same commit')
    p.add_argument('--out', required=True)
    p.add_argument('--per-area', type=int, default=8)
    p.add_argument('--budget', type=float, default=90, help='max seconds of covering checks per statement')
    p.add_argument('--timeout', type=float, default=240)
    p.add_argument('--max-seconds', type=float, default=3000)
    p.add_argument('--seed', type=int, default=20261223)
    p.add_argument('--flow-parser', default='')
    p.add_argument('--report-only', action='store_true')
    p.add_argument('--timings', default='')
    p.add_argument('--max-checks', type=int, default=6)
    p.add_argument('--group', type=int, default=4, help='statements removed together per run (1 = one at a time)')


COMMAND = 'useful'
