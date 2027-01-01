"""Select structural checks for the exact range admitted by pre-push, reusing unchanged DEX footprints."""

import argparse
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import json
import os
import re
import shlex
import subprocess
import sys
import time

from eveos_qualification_manifest import ROOT
from eveos_timed_qualification import affected_plan


def publication_scripts(gates, *, full=False):
    if full or gates[0]['label'] != 'guardrails':
        return ['test:guardrails']
    selected = {gate.get('script') for gate in gates}
    feature_checks = ('smoke:spotify-mode-handoff-regression', 'smoke:audioflix-mode-requirements')
    return ['test:guardrails:shared', *(name for name in feature_checks if name in selected)]


SHELL_META = re.compile(r'[|;><$`()~%]|(?<!&)&(?!&)')
UNSAFE_GLOB = re.compile(r'[*?]')
DIRECT_RUNNERS = frozenset(('node', 'python', 'python3'))


def _direct_parts(command):
    """Split a simple && chain of direct node/python/npm-run commands; return None on shell syntax."""
    if not isinstance(command, str) or not command.strip() or SHELL_META.search(command):
        return None
    parts = []
    for chunk in command.split('&&'):
        chunk = chunk.strip()
        if not chunk:
            return None
        try:
            tokens = shlex.split(chunk, posix=True)
        except ValueError:
            return None
        if not tokens:
            return None
        head = tokens[0]
        if head in ('npm', 'npm.cmd') and len(tokens) >= 3 and tokens[1] == 'run':
            if UNSAFE_GLOB.search(chunk):
                return None
            sub = next((t for t in tokens[2:] if not t.startswith('-')), None)
            if not sub:
                return None
            parts.append(('npm-run', sub))
            continue
        if head not in DIRECT_RUNNERS:
            return None
        if head == 'python3':
            tokens[0] = 'python'
        # Only allow glob patterns when handled natively in-process by `node --test` or `unittest discover`.
        if UNSAFE_GLOB.search(chunk):
            is_node_test = tokens[0] == 'node' and '--test' in tokens[1:3]
            is_py_discover = tokens[0] == 'python' and 'unittest' in tokens and 'discover' in tokens
            if not (is_node_test or is_py_discover):
                return None
        parts.append(('argv', tokens))
    return parts or None


def expand_guardrail_commands(scripts):
    """Expand npm chains and safe leaf scripts into deduplicated direct per-check commands."""
    npm = 'npm.cmd' if os.name == 'nt' else 'npm'
    try:
        table = json.loads((ROOT / 'package.json').read_text(encoding='utf-8')).get('scripts') or {}
    except (OSError, ValueError):
        return [(s, [npm, 'run', '--silent', s]) for s in scripts]

    expanded, seen, seen_argv = [], set(), set()
    def visit(name):
        if name in seen:
            return
        seen.add(name)
        if name in table:
            parts = _direct_parts(table[name])
            if parts is not None:
                is_aggregate = name in ('test:guardrails', 'test:guardrails:shared')
                leaf_idx = 0
                for kind, payload in parts:
                    if kind == 'npm-run':
                        visit(payload)
                    else:
                        key = tuple(payload)
                        if key in seen_argv:
                            continue
                        seen_argv.add(key)
                        label = (payload[0] + ':' + str(len(expanded))) if is_aggregate else (
                            name if leaf_idx == 0 else f'{name}#{leaf_idx + 1}')
                        leaf_idx += 1
                        expanded.append((label, payload))
                return
        argv = [npm, 'run', '--silent', name]
        key = tuple(argv)
        if key not in seen_argv:
            seen_argv.add(key)
            expanded.append((name, argv))

    for script in scripts:
        visit(script)
    return expanded


SERIAL_RISK_RE = re.compile(
    r'\b(?:8765|8766|8775|8776|8787|8788|8790|8791|8795|8799|11434|'
    r'require-eveos-control-plane|start-server|eveos_service_reload|eveos_control_plane|'
    r'eveos_stop_and_console|eveos_console_panel|gemini_server_control|'
    r'nexus_browser_integration|watchfusion_integration|local_moe_integration|'
    r'agent_nexus_integration|search_monitor_runtime|audioflix_piano_integration|'
    r'audioflix_native|audioflix_spotify_live|qualification_capture\.py)\b'
)


def is_parallel_safe_leaf(argv):
    """Conservative isolation check: only direct leaves free of fixed-port/control-plane markers run in parallel."""
    if not argv or argv[0] not in ('node', 'python'):
        return False
    joined = ' '.join(argv)
    if SERIAL_RISK_RE.search(joined):
        return False
    for token in argv[1:]:
        if token.startswith('-'):
            continue
        candidate = ROOT / token
        if candidate.is_file():
            try:
                text = candidate.read_text(encoding='utf-8', errors='ignore')
            except OSError:
                return False
            if SERIAL_RISK_RE.search(text):
                return False
    return True


def _default_jobs():
    return min(8, max(4, (os.cpu_count() or 4) // 2))


def _smoke_jobs(pending_count):
    return _guardrail_jobs(pending_count, 'EVEOS_SMOKE_JOBS')


def _guardrail_jobs(pending_count, setting='EVEOS_GUARDRAIL_JOBS'):
    raw = os.environ.get(setting, os.environ.get('EVEOS_GUARDRAIL_JOBS', str(_default_jobs()))).strip()
    try:
        limit = max(1, min(12, int(raw)))
    except ValueError:
        limit = _default_jobs()
    return max(1, min(limit, pending_count))


def _can_reuse(fresh):
    return (not fresh and os.environ.get('DEX_FULL') != '1'
            and os.environ.get('EVEOS_PUSH_FULL_GUARDRAILS') != '1'
            and os.environ.get('DEX_OBSERVE') != '0'
            and (ROOT / 'tools/dex/check_reuse.py').is_file())


SLOW_HINTS = {
    'smoke:timed-qualification-contract#2': 30.0,
    'test:publication-hooks': 15.0,
    'smoke:timed-qualification-contract': 12.0,
    'smoke:qualification-guardrails-contract': 4.0,
    'test:fixture-catalog': 3.0,
    'audit:asset-versions': 2.5,
    'smoke:agent-governor-contract': 2.0,
}


def _lpt_weight(item, whole_checks):
    label, argv = item
    prior = whole_checks.get(' '.join(argv)) or {}
    return float(prior.get('seconds') or SLOW_HINTS.get(label, 0.5))


def run_publication(scripts, *, fresh=False):
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    evidence = ROOT/'data/runtime/smoke-results/publication'/stamp
    evidence.mkdir(parents=True)
    use_reuse = _can_reuse(fresh)
    # Always expand direct leaves so both incremental and --full/DEX_FULL slow paths avoid npm.cmd overhead and run in parallel.
    commands = expand_guardrail_commands(scripts)
    dex_reuse = observe_batch = None
    whole_checks = {}
    if use_reuse:
        dex_dir = str(ROOT / 'tools/dex')
        if dex_dir not in sys.path:
            sys.path.insert(0, dex_dir)
        try:
            import check_reuse as dex_reuse
            import observe_batch
            whole_checks = dex_reuse.load(ROOT, include_cases=False)['checks']
        except Exception:
            dex_reuse = observe_batch = None
    reused, pending, blob_cache = 0, [], {}
    for label, argv in commands:
        if dex_reuse is not None:
            key = ' '.join(argv)
            prior = whole_checks.get(key)
            if prior is not None and prior.get('caseImportPolicy') != dex_reuse.CASE_IMPORT_POLICY:
                prior = dex_reuse.entry(ROOT, argv)
            carry, _, _ = dex_reuse.decide(ROOT, argv, prior=prior, cache=blob_cache)
            if carry:
                reused += 1
                continue
        pending.append((label, argv))
    # Longest Processing Time first minimizes parallel makespan across workers.
    pending.sort(key=lambda item: (-_lpt_weight(item, whole_checks), item[0]))
    child_env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1', **({'DEX_SKIP_WHOLE_DECIDE': '1'} if dex_reuse is not None else {})}
    if fresh:
        child_env['EVEOS_REQUIRE_FRESH_SMOKES'] = '1'
    witness = dex_reuse.source_witness(ROOT) if (dex_reuse is not None and pending) else None

    def execute_one(item):
        label, argv = item
        safe = re.sub(r'[^A-Za-z0-9._-]+', '-', label).strip('-') or 'check'
        log = evidence / f'{safe}.log'
        run_record = None
        if observe_batch is not None and dex_reuse is not None:
            run_record = observe_batch.run_isolated(ROOT, argv, log_path=log, env_extra=child_env)
            rc = run_record['code']
        else:
            with log.open('wb') as stream:
                rc = subprocess.run(argv, cwd=ROOT, env=child_env, check=False, stdout=stream, stderr=subprocess.STDOUT).returncode
        warn = 0
        tail = deque(maxlen=24)
        with log.open(encoding='utf-8', errors='replace') as stream:
            for line in stream:
                if '_WARNING' in line:
                    warn += 1
                tail.append(line.rstrip()[:700])
        return label, log, rc, warn, list(tail), run_record

    warnings, ran, failure, completed_runs = 0, len(pending), None, []
    if pending:
        jobs = _guardrail_jobs(len(pending))
        if jobs == 1:
            for item in pending:
                label, log, rc, warn, tail, run_record = execute_one(item)
                warnings += warn
                if run_record is not None: completed_runs.append(run_record)
                if rc:
                    failure = (label, log, rc, tail)
                    break
        else:
            with ThreadPoolExecutor(max_workers=jobs) as pool:
                futures = [pool.submit(execute_one, item) for item in pending]
                for future in as_completed(futures):
                    if future.cancelled():
                        continue
                    label, log, rc, warn, tail, run_record = future.result()
                    warnings += warn
                    if run_record is not None: completed_runs.append(run_record)
                    if rc and failure is None:
                        failure = (label, log, rc, tail)
                        for pending_future in futures:
                            pending_future.cancel()
    if failure is not None:
        label, log, rc, tail = failure
        print('EVEOS_PUBLICATION_CHECKS FAIL', label, log.relative_to(ROOT), file=sys.stderr)
        for line in tail:
            print(line, file=sys.stderr)
        return rc
    if observe_batch is not None and dex_reuse is not None and completed_runs:
        source_ok = witness is not None and dex_reuse.source_witness(ROOT) == witness
        try:
            observe_batch.persist_batch(ROOT, completed_runs, source_ok=source_ok, blob_cache=blob_cache)
        except Exception as error:
            print(f'DEX_OBSERVE_BATCH_WARNING {type(error).__name__}: {error}', file=sys.stderr)
    reuse_note = f' reused {reused}/{reused + ran}' if dex_reuse is not None else ''
    print(f"EVEOS_PUBLICATION_CHECKS PASS {', '.join(scripts)} warnings {warnings}{reuse_note} logs {evidence.relative_to(ROOT)}")
    if dex_reuse is not None and ran == 0:
        print(f'DEX_REUSED guardrails ({reused}/{reused} checks unchanged)')
    return 0


def run_profile_leaves(scripts, *, fresh=False, affected=False):
    """Run any profile script list with deduplicated direct leaves, in-memory reuse, and safe parallel/serial phases."""
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    evidence = ROOT / 'data/runtime/smoke-results/profile-leaves' / stamp
    evidence.mkdir(parents=True)
    observe = os.environ.get('DEX_OBSERVE') != '0' and (ROOT / 'tools/dex/check_reuse.py').is_file()
    use_reuse = observe and not fresh and os.environ.get('DEX_FULL') != '1' and os.environ.get('EVEOS_REQUIRE_FRESH_SMOKES') != '1'
    commands = expand_guardrail_commands(scripts)
    rows = []
    if affected:
        from eveos_dex_gate_passes import DEEP_VM, start_deep, publish_deep_timing, record_deep_leaf
        rc, commands = start_deep(ROOT, scripts, commands, rows, expand_guardrail_commands, run_publication)
        if rc:
            return rc
    dex_reuse, observe_batch, whole_checks = None, None, {}
    if observe:
        dex_dir = str(ROOT / 'tools/dex')
        if dex_dir not in sys.path:
            sys.path.insert(0, dex_dir)
        try:
            import check_reuse as dex_reuse
            import observe_batch
            whole_checks = dex_reuse.load(ROOT, include_cases=False)['checks']
        except Exception:
            dex_reuse = observe_batch = None
    reused, pending, blob_cache = 0, [], {}
    for label, argv in commands:
        if use_reuse and dex_reuse is not None and (not affected or tuple(argv) in DEEP_VM):
            key = ' '.join(argv)
            prior = whole_checks.get(key)
            if prior is not None and prior.get('caseImportPolicy') != dex_reuse.CASE_IMPORT_POLICY:
                prior = dex_reuse.entry(ROOT, argv)
            carry, _, _ = dex_reuse.decide(ROOT, argv, prior=prior, cache=blob_cache)
            if carry:
                if affected:
                    rows.append(dict(id=label, seconds=0, exitCode=0, execution='reused'))
                reused += 1
                continue
        pending.append((label, argv))
    parallel_items, serial_items = [], []
    for item in pending:
        (parallel_items if is_parallel_safe_leaf(item[1]) else serial_items).append(item)
    parallel_items.sort(key=lambda item: (-_lpt_weight(item, whole_checks), item[0]))
    child_env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1', **({'DEX_SKIP_WHOLE_DECIDE': '1'} if use_reuse else {})}
    if affected:
        child_env['EVEOS_REQUIRE_FRESH_SMOKES'] = '1'
    witness = dex_reuse.source_witness(ROOT) if (observe and dex_reuse is not None and pending) else None

    def execute_one(item):
        label, argv = item
        safe = re.sub(r'[^A-Za-z0-9._-]+', '-', label).strip('-') or 'check'
        log = evidence / f'{safe}.log'
        started = time.monotonic()
        run_record = None
        if observe and observe_batch is not None and dex_reuse is not None:
            run_record = observe_batch.run_isolated(ROOT, argv, log_path=log, env_extra=child_env)
            rc = run_record['code']
        else:
            with log.open('wb') as stream:
                rc = subprocess.run(argv, cwd=ROOT, env=child_env, check=False, stdout=stream, stderr=subprocess.STDOUT).returncode
        if affected:
            record_deep_leaf(ROOT, rows, label, argv, started, rc)
        tail = deque(maxlen=24)
        with log.open(encoding='utf-8', errors='replace') as stream:
            for line in stream:
                tail.append(line.rstrip()[:700])
        return label, log, rc, list(tail), run_record

    failure, completed_runs = None, []
    if parallel_items:
        jobs = _smoke_jobs(len(parallel_items))
        if affected:
            jobs = min(4, jobs)  # Leave capacity for concurrent browser subprocesses.
        if jobs == 1:
            for item in parallel_items:
                label, log, rc, tail, run_record = execute_one(item)
                if run_record is not None: completed_runs.append(run_record)
                if rc:
                    failure = (label, log, rc, tail)
                    break
        else:
            with ThreadPoolExecutor(max_workers=jobs) as pool:
                futures = [pool.submit(execute_one, item) for item in parallel_items]
                for future in as_completed(futures):
                    if future.cancelled():
                        continue
                    label, log, rc, tail, run_record = future.result()
                    if run_record is not None: completed_runs.append(run_record)
                    if rc and failure is None:
                        failure = (label, log, rc, tail)
                        for pending_future in futures:
                            pending_future.cancel()
    if failure is None:
        for item in serial_items:
            label, log, rc, tail, run_record = execute_one(item)
            if run_record is not None: completed_runs.append(run_record)
            if rc:
                failure = (label, log, rc, tail)
                break
    if affected:
        publish_deep_timing(ROOT, rows)
    if failure is not None:
        label, log, rc, tail = failure
        print('EVEOS_PROFILE_LEAVES FAIL', label, log.relative_to(ROOT), file=sys.stderr)
        for line in tail:
            print(line, file=sys.stderr)
        return rc
    if observe and observe_batch is not None and dex_reuse is not None and completed_runs:
        source_ok = witness is not None and dex_reuse.source_witness(ROOT) == witness
        try:
            observe_batch.persist_batch(ROOT, completed_runs, source_ok=source_ok, blob_cache=blob_cache)
        except Exception as error:
            print(f'DEX_OBSERVE_BATCH_WARNING {type(error).__name__}: {error}', file=sys.stderr)
    print(f'EVEOS_PROFILE_LEAVES reused={reused} ran={len(pending)} parallel={len(parallel_items)} serial={len(serial_items)} total={len(commands)}')
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base')
    parser.add_argument('--affected-deep', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--guardrails', action='store_true', help='Run test:guardrails with per-check DEX reuse')
    parser.add_argument('--scripts', nargs='+', help='Run arbitrary npm profile scripts as deduplicated direct leaves')
    parser.add_argument('--plan', action='store_true')
    parser.add_argument('--full', action='store_true')
    args = parser.parse_args()
    full = args.full or os.environ.get('EVEOS_PUSH_FULL_GUARDRAILS') == '1' or os.environ.get('DEX_FULL') == '1'
    if args.scripts:
        if args.plan:
            expanded = expand_guardrail_commands(args.scripts)
            par = sum(1 for _, a in expanded if is_parallel_safe_leaf(a))
            print(json.dumps({'scripts': args.scripts, 'total': len(expanded), 'parallelSafe': par, 'serial': len(expanded) - par}, indent=2))
            return 0
        return run_profile_leaves(args.scripts, fresh=full, affected=args.affected_deep)
    if args.guardrails:
        if args.plan:
            print(json.dumps({'scripts': ['test:guardrails'], 'commands': [c for c, _ in expand_guardrail_commands(['test:guardrails'])]}, indent=2))
            return 0
        return run_publication(['test:guardrails'], fresh=full)
    if not args.base:
        parser.error('the following arguments are required: --base (or pass --guardrails)')
    try:
        gates, metadata = affected_plan(args.base)
        scripts = publication_scripts(gates, full=full)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
    if args.plan:
        print(json.dumps({'base': args.base, 'scripts': scripts, 'changedFiles': metadata['changedFiles']}, indent=2))
        return 0
    return run_publication(scripts, fresh=full)


if __name__ == '__main__':
    sys.exit(main())
