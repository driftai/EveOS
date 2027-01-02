"""Select structural checks for the exact range admitted by pre-push, reusing unchanged DEX footprints."""

import argparse
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import json
import ntpath
import os
import re
import subprocess
import sys
import time

from eveos_qualification_manifest import ROOT
from eveos_scope_expand import (
    _direct_parts, carried_cases_for, expand_test_leaf, is_parallel_safe_leaf as _is_parallel_safe_leaf
)
from eveos_timed_qualification import affected_plan


def _windows_defaults(env):
    """Give the check and its footprint the same effective settings across launchers."""
    if 'EVEOS_VISIBLE_TEST_CONSOLE' not in env:
        try:
            os.close(os.open('CONOUT$', os.O_WRONLY))
        except OSError:
            pass  # Detached clients cannot use the live fixture console.
        else:
            env['EVEOS_VISIBLE_TEST_CONSOLE'] = '1'
    key = 'PLAYWRIGHT_BROWSERS_PATH'
    if key not in env:
        # Playwright checks both npm overrides before its Windows cache directory.
        for prefix in ('NPM_CONFIG_', 'NPM_PACKAGE_CONFIG_'):
            if prefix + key in env:
                env[key] = env[prefix + key]
                return
        if env.get('LOCALAPPDATA'):
            env[key] = ntpath.join(env['LOCALAPPDATA'], 'ms-playwright')


def is_parallel_safe_leaf(argv):
    return _is_parallel_safe_leaf(argv, ROOT)


def publication_scripts(gates, *, full=False):
    if full or gates[0]['label'] != 'guardrails':
        return ['test:guardrails']
    selected = {gate.get('script') for gate in gates}
    feature_checks = ('smoke:spotify-mode-handoff-regression', 'smoke:audioflix-mode-requirements')
    return ['test:guardrails:shared', *(name for name in feature_checks if name in selected)]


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
                        sub_leaves = expand_test_leaf(payload, ROOT)
                        if sub_leaves:
                            for stem, leaf_argv in sub_leaves:
                                key = tuple(leaf_argv)
                                if key in seen_argv:
                                    continue
                                seen_argv.add(key)
                                expanded.append((f'{name}:{stem}', leaf_argv))
                            leaf_idx += 1
                            continue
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
    'smoke:timed-qualification-contract:TimedExecutionEvidenceTests': 22.0,
    'smoke:timed-qualification-contract:DexGatePassesTests': 17.0,
    'smoke:timed-qualification-contract:TimedQualificationTests': 14.0,
    'smoke:timed-qualification-contract#2': 30.0,
    'test:domain-contracts:test_fixtures_storage_py_wave33_contracts': 22.0,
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
    reused, pending, blob_cache, misses = 0, [], {}, Counter()
    for label, argv in commands:
        reason = 'fresh' if fresh else 'reuse unavailable'
        if dex_reuse is not None:
            key = ' '.join(argv)
            prior = whole_checks.get(key)
            if prior is not None and prior.get('caseImportPolicy') != dex_reuse.CASE_IMPORT_POLICY:
                prior = dex_reuse.entry(ROOT, argv)
            carry, _, changes = dex_reuse.decide(ROOT, argv, prior=prior, cache=blob_cache)
            if carry:
                reused += 1
                continue
            reason = 'no receipt' if not prior else 'input or policy'
            if prior and 'scripts or runtime' in changes:
                now = dex_reuse.context(ROOT, argv, dex_reuse.touches_dex(prior['files']), cache=blob_cache)
                reason = 'context: ' + ', '.join(sorted(k for k in now if now[k] != prior['context'].get(k)))
        misses[reason] += 1
        pending.append((label, argv))
    # Keep only counts and known context field names. Values and input paths stay private.
    (evidence / 'reuse.json').write_text(json.dumps(dict(
        total=len(commands), reused=reused, pending=len(pending), reasons=misses)), encoding='utf-8')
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
            carry_cases = carried_cases_for(ROOT, argv, dex_reuse) if use_reuse else ()
            kw = dict(log_path=log, env_extra=child_env, **({'carry_cases': carry_cases} if carry_cases else {}))
            run_record = observe_batch.run_isolated(ROOT, argv, **kw)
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
            allow_cases = use_reuse and (not affected or tuple(argv) in DEEP_VM)
            carry_cases = carried_cases_for(ROOT, argv, dex_reuse) if allow_cases else ()
            kw = dict(log_path=log, env_extra=child_env, **({'carry_cases': carry_cases} if carry_cases else {}))
            run_record = observe_batch.run_isolated(ROOT, argv, **kw)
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
    if sys.platform == 'win32' and not args.plan:
        _windows_defaults(os.environ)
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
