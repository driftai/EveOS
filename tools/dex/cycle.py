"""dex cycle: one-shot fail-fast test -> observe -> prune -> recheck -> scoreboard + guards.

Eliminates manual batch files, ad-hoc PowerShell plumbing, and redundant multi-turn verification
ceremony after writing or editing tests.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

COMMAND = 'cycle'


def is_runnable_test(rel_path):
    p = rel_path.replace('\\', '/')
    name = p.rsplit('/', 1)[-1]
    if '/helpers/' in '/' + p or '/fixtures/' in '/' + p:
        return False
    return (
        name.endswith(('.test.cjs', '.test.mjs', '.test.js'))
        or (name.startswith('test_') and name.endswith('.py'))
    )


def command_for_test(rel_path):
    p = rel_path.replace('\\', '/')
    if p.startswith('tools/Piano-Auto-Player/tests/') and p.endswith('.py'):
        return [sys.executable, '-B', '-m', 'pytest', '-q', '-p', 'no:cacheprovider', p]
    if p.endswith('.py'):
        folder = p.rsplit('/', 1)[0] if '/' in p else '.'
        name = p.rsplit('/', 1)[-1]
        return [sys.executable, '-B', '-m', 'unittest', 'discover', '-s', folder, '-p', name]
    return ['node', '--test', '--test-reporter=dot', p]


def _helper_consumers(base, helper_paths):
    """When a test helper under tests/helpers/ changes, find runnable tests referencing it."""
    names = {Path(h).name for h in helper_paths} | {Path(h).stem for h in helper_paths if len(Path(h).stem) >= 6}
    if not names:
        return []
    found = []
    tests_dir = base / 'tests'
    if not tests_dir.is_dir():
        return []
    for fp in tests_dir.rglob('*'):
        if not fp.is_file():
            continue
        rel = fp.relative_to(base).as_posix()
        if not is_runnable_test(rel):
            continue
        try:
            txt = fp.read_text(encoding='utf-8', errors='ignore')
        except OSError:
            continue
        if any(tok in txt for tok in names):
            found.append(rel)
    return found


def discover_changed_tests(root, *, explicit=(), since=''):
    """Find changed/untracked tests (and tests referencing changed helpers; HEAD~1..HEAD when tree is clean)."""
    base = Path(root).resolve()
    if explicit:
        return sorted({p.replace('\\', '/') for p in explicit if (base / p).is_file()})
    if since:
        out = subprocess.check_output(
            ['git', '-C', str(base), 'diff', '--name-only', f'{since}..HEAD'], text=True, stderr=subprocess.PIPE
        )
        candidates = [line.strip() for line in out.splitlines() if line.strip()]
    else:
        status = subprocess.check_output(
            ['git', '-C', str(base), 'status', '--porcelain=v1'], text=True, stderr=subprocess.PIPE
        )
        candidates = []
        for line in status.splitlines():
            if len(line) < 4:
                continue
            item = line[3:].strip()
            if ' -> ' in item:
                item = item.split(' -> ', 1)[1].strip()
            candidates.append(item.strip('"'))
        if not candidates:
            out = subprocess.check_output(
                ['git', '-C', str(base), 'diff', '--name-only', 'HEAD~1..HEAD'], text=True, stderr=subprocess.PIPE
            )
            candidates = [line.strip() for line in out.splitlines() if line.strip()]
    normed = [c.replace('\\', '/') for c in candidates]
    runnable = {c for c in normed if is_runnable_test(c) and (base / c).is_file()}
    helpers = [c for c in normed if ('/helpers/' in '/' + c or '/fixtures/' in '/' + c) and (base / c).is_file()]
    if helpers:
        runnable.update(_helper_consumers(base, helpers))
    return sorted(runnable)


def _tail(text, max_lines=18):
    lines = [ln for ln in (text or '').splitlines() if ln.strip()]
    return '\n'.join(lines[-max_lines:])


def _run_test_fast(root, rel_path, env):
    argv = command_for_test(rel_path)
    t0 = time.monotonic()
    proc = subprocess.run(argv, cwd=root, env=env, capture_output=True, text=True)
    return dict(path=rel_path, argv=argv, code=proc.returncode, seconds=round(time.monotonic() - t0, 2),
                output=(proc.stdout or '') + '\n' + (proc.stderr or ''))


def _resolve_flow_parser(root):
    flow = os.environ.get('DEX_TEST_PARSER') or subprocess.run(
        ['git', '-C', str(root), 'config', '--local', '--default', '', '--get', 'eveos.dexFlowParser'],
        capture_output=True, text=True,
    ).stdout.strip()
    if flow and not Path(flow).is_absolute():
        flow = str((Path(root) / flow).resolve())
    return flow


def arguments(sub):
    p = sub.add_parser(COMMAND, help='Run changed tests fail-fast, observe, prune, optional recheck, cells & guards')
    p.add_argument('--repo', default='.')
    p.add_argument('--tests', action='append', help='explicit test file path(s) (default: changed tests via git)')
    p.add_argument('--since', default='', help='discover tests changed since Git ref (e.g. HEAD~1)')
    p.add_argument('--recheck', action='store_true', help='run --recheck-survivors on affected areas after observing')
    p.add_argument('--area', action='append', help='explicit area(s) for --recheck (default: auto-detected from observed files)')
    p.add_argument('--jobs', type=int, default=4, help='parallel workers for test/observe/recheck (default 4)')
    p.add_argument('--no-prune', action='store_true', help='skip footprints.json pruning')
    p.add_argument('--no-cells', action='store_true', help='skip refreshing dex:cells scoreboard')
    p.add_argument('--no-guards', action='store_true', help='skip genesis/repin/file-growth/file-size checks')
    p.add_argument('--verbose', '-v', action='store_true', help='print per-test and per-guard details (default: compact summary)')


def cli(args):
    import brief
    import check_reuse
    import observe_batch
    from usefulness import area as area_of, is_test
    from usefulness_fast import prune_footprints

    t0 = time.monotonic()
    root = os.path.realpath(args.repo)
    tests = discover_changed_tests(root, explicit=args.tests or (), since=args.since)
    flow = _resolve_flow_parser(root)
    env = dict(os.environ)
    if flow and not env.get('DEX_TEST_PARSER'):
        env['DEX_TEST_PARSER'] = flow
    env_extra = {'DEX_TEST_PARSER': flow} if flow and not os.environ.get('DEX_TEST_PARSER') else None

    if tests:
        # Single-pass parallel run + observe (avoids executing every changed test twice).
        workers = max(1, min(args.jobs, len(tests)))
        witness = check_reuse.source_witness(root)
        argvs = [command_for_test(p) for p in tests]
        with ThreadPoolExecutor(max_workers=workers) as pool:
            runs = list(pool.map(lambda argv: observe_batch.run_isolated(root, argv, env_extra=env_extra), argvs))
        failed = [(p, r) for p, r in zip(tests, runs) if r['code'] != 0]
        print(f"DEX_CYCLE_TESTS ok={len(runs) - len(failed)}/{len(runs)} elapsed={time.monotonic() - t0:.2f}s")
        if getattr(args, 'verbose', False):
            for p, r in zip(tests, runs):
                print(f"  {'OK  ' if r['code'] == 0 else 'FAIL'} ({r['seconds']}s) {p}")
        if failed:
            for p, r in failed:
                print(f"FAIL ({r['code']}) {p} ({r['seconds']}s):\n{_tail(r.get('output', ''))}")
            sys.exit(failed[0][1]['code'])

        source_ok = witness is not None and check_reuse.source_witness(root) == witness
        obs = observe_batch.persist_batch(root, runs, source_ok=source_ok, flow_parser=flow)
        print(f"DEX_CYCLE_OBSERVE ok={len(runs)}/{len(runs)} "
              f"files={obs['files']} newlyObserved={obs['newlyObserved']} saved={obs['saved']}")
        touched_areas = sorted({
            area_of(p)
            for r in runs
            for p in (*r['py'].keys(), *r['js'].keys())
            if not is_test(p)
        })
    else:
        print('DEX_CYCLE_TESTS skipped (no changed runnable test files)')
        touched_areas = []

    if not args.no_prune:
        pruned = prune_footprints(root)
        if pruned['removed'] or getattr(args, 'verbose', False):
            print(f"DEX_CYCLE_PRUNE before={pruned['before']} removed={pruned['removed']} after={pruned['after']}")

    if args.recheck:
        recheck_areas = args.area or touched_areas
        survivors, sources = brief.active_survivors(root, areas=recheck_areas) if recheck_areas else ([], {})
        if not survivors:
            print(f"DEX_CYCLE_RECHECK skipped (0 active survivors for areas={recheck_areas})")
        else:
            probe_files = sorted({f for flist in sources.values() for f in flist})
            head = subprocess.check_output(['git', '-C', root, 'rev-parse', '--short', 'HEAD'], text=True).strip()
            out_path = Path(root) / f'data/runtime/dex-useful/probes-cycle-{head}-{int(time.time())}.jsonl'
            cmd = [sys.executable, '-B', str(HERE / 'dex.py'), 'useful', '--repo', root,
                   '--jobs', str(max(1, args.jobs)), '--budget', '30', '--max-checks', '6', '--out', str(out_path)]
            for pf in probe_files:
                cmd.extend(['--recheck-survivors', str(Path(root) / 'data/runtime/dex-useful' / pf)])
            for a in sorted({s['area'] for s in survivors}):
                cmd.extend(['--area', a])
            proc = subprocess.run(cmd, cwd=root, env=env, capture_output=True, text=True)
            for line in (proc.stdout or '').splitlines():
                if line.startswith('DEX_USEFUL '):
                    print(line)
            if proc.returncode != 0:
                print(_tail(proc.stderr))
                sys.exit(proc.returncode)

    if not args.no_cells:
        import cell_report
        buf = io.StringIO()
        c_args = argparse.Namespace(repo=Path(root), ref='HEAD', flow_parser=Path(flow) if flow else None,
                                    out=None, cell=None, area=None, worst=None, history=False, json=False)
        with redirect_stdout(buf):
            cell_report.cli(c_args)
        for line in buf.getvalue().splitlines():
            if line.startswith(('DEX_DEXTERITY', 'DEX_CELLS', 'DEX_TREND', 'DEX_PROBE_SAMPLE', 'DEX_CALIBRATION')):
                print(line)
            elif line.startswith('DEX_OVERLAP') and ('CANDIDATE' in line or 'HISTORY_UNKNOWN' in line or 'REASSESS' in line):
                print(line)

    if not args.no_guards:
        guards = [
            ('genesis', [sys.executable, '-B', str(HERE / 'dex.py'), 'genesis', '--repo', root, '--verify']),
            ('repin', [sys.executable, '-B', str(HERE / 'repin.py'), '--repo', root, '--worktree', '--check']),
            ('file-growth', ['node', 'tools/smoke/first_party_file_growth_guard.js']),
            ('file-size', ['node', 'tools/smoke/first_party_file_size_smoke.js']),
        ]
        def _run_guard(item):
            label, gcmd = item
            proc = subprocess.run(gcmd, cwd=root, env=env, capture_output=True, text=True)
            return label, proc.returncode, (proc.stdout or '') + '\n' + (proc.stderr or '')
        with ThreadPoolExecutor(max_workers=len(guards)) as pool:
            g_results = list(pool.map(_run_guard, guards))
        failed_g = [g for g in g_results if g[1] != 0]
        if failed_g:
            for label, _, out_txt in failed_g:
                print(f"DEX_CYCLE_GUARD_FAIL {label}:\n{_tail(out_txt)}")
            sys.exit(failed_g[0][1])
        print(f"DEX_CYCLE_GUARDS ok={len(guards)}/{len(guards)} elapsed={time.monotonic() - t0:.2f}s")
