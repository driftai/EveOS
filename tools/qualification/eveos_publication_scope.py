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

from eveos_qualification_manifest import ROOT
from eveos_timed_qualification import affected_plan


def publication_scripts(gates, *, full=False):
    if full or gates[0]['label'] != 'guardrails':
        return ['test:guardrails']
    selected = {gate.get('script') for gate in gates}
    feature_checks = ('smoke:spotify-mode-handoff-regression', 'smoke:audioflix-mode-requirements')
    return ['test:guardrails:shared', *(name for name in feature_checks if name in selected)]


SHELL_META = re.compile(r'[|;><$`*?()~%]|(?<!&)&(?!&)')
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
            sub = next((t for t in tokens[2:] if not t.startswith('-')), None)
            if not sub:
                return None
            parts.append(('npm-run', sub))
            continue
        if head not in DIRECT_RUNNERS:
            return None
        if head == 'python3':
            tokens[0] = 'python'
        parts.append(('argv', tokens))
    return parts or None


def expand_guardrail_commands(scripts):
    """Expand guardrail npm chains and safe leaf scripts into direct per-check commands."""
    npm = 'npm.cmd' if os.name == 'nt' else 'npm'
    try:
        table = json.loads((ROOT / 'package.json').read_text(encoding='utf-8')).get('scripts') or {}
    except (OSError, ValueError):
        return [(s, [npm, 'run', '--silent', s]) for s in scripts]

    expanded, seen = [], set()
    def visit(name):
        if name in table and name not in seen:
            parts = _direct_parts(table[name])
            if parts is not None:
                seen.add(name)
                is_aggregate = name in ('test:guardrails', 'test:guardrails:shared')
                leaf_idx = 0
                for kind, payload in parts:
                    if kind == 'npm-run':
                        visit(payload)
                    else:
                        label = (payload[0] + ':' + str(len(expanded))) if is_aggregate else (
                            name if leaf_idx == 0 else f'{name}#{leaf_idx + 1}')
                        leaf_idx += 1
                        expanded.append((label, payload))
                return
        expanded.append((name, [npm, 'run', '--silent', name]))

    for script in scripts:
        visit(script)
    return expanded


def _can_reuse(fresh):
    return (not fresh and os.environ.get('DEX_FULL') != '1'
            and os.environ.get('EVEOS_PUSH_FULL_GUARDRAILS') != '1'
            and os.environ.get('DEX_OBSERVE') != '0'
            and (ROOT / 'tools/dex/check_reuse.py').is_file())


def _guardrail_jobs(pending_count):
    raw = os.environ.get('EVEOS_GUARDRAIL_JOBS', '4').strip()
    try:
        limit = max(1, min(8, int(raw)))
    except ValueError:
        limit = 4
    return max(1, min(limit, pending_count))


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
    dex_reuse = None
    whole_checks = {}
    if use_reuse:
        dex_dir = str(ROOT / 'tools/dex')
        if dex_dir not in sys.path:
            sys.path.insert(0, dex_dir)
        try:
            import check_reuse as dex_reuse
            whole_checks = dex_reuse.load(ROOT, include_cases=False)['checks']
        except Exception:
            dex_reuse = None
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
    child_env = {**os.environ, 'DEX_SKIP_WHOLE_DECIDE': '1'} if dex_reuse is not None else None

    def execute_one(item):
        label, argv = item
        safe = re.sub(r'[^A-Za-z0-9._-]+', '-', label).strip('-') or 'check'
        log = evidence / f'{safe}.log'
        run_argv = ([sys.executable, '-B', str(ROOT / 'tools/dex/dex.py'), 'observe', '--reuse', '--', *argv]
                    if dex_reuse is not None else argv)
        with log.open('wb') as stream:
            result = subprocess.run(run_argv, cwd=ROOT, env=child_env, check=False, stdout=stream, stderr=subprocess.STDOUT)
        warn = 0
        tail = deque(maxlen=24)
        with log.open(encoding='utf-8', errors='replace') as stream:
            for line in stream:
                if '_WARNING' in line:
                    warn += 1
                tail.append(line.rstrip()[:700])
        return label, log, result.returncode, warn, list(tail)

    warnings, ran, failure = 0, len(pending), None
    if pending:
        jobs = _guardrail_jobs(len(pending))
        if jobs == 1:
            for item in pending:
                label, log, rc, warn, tail = execute_one(item)
                warnings += warn
                if rc:
                    failure = (label, log, rc, tail)
                    break
        else:
            with ThreadPoolExecutor(max_workers=jobs) as pool:
                futures = [pool.submit(execute_one, item) for item in pending]
                for future in as_completed(futures):
                    if future.cancelled():
                        continue
                    label, log, rc, warn, tail = future.result()
                    warnings += warn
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
    reuse_note = f' reused {reused}/{reused + ran}' if dex_reuse is not None else ''
    print(f"EVEOS_PUBLICATION_CHECKS PASS {', '.join(scripts)} warnings {warnings}{reuse_note} logs {evidence.relative_to(ROOT)}")
    if dex_reuse is not None and ran == 0:
        print(f'DEX_REUSED guardrails ({reused}/{reused} checks unchanged)')
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base')
    parser.add_argument('--guardrails', action='store_true', help='Run test:guardrails with per-check DEX reuse')
    parser.add_argument('--plan', action='store_true')
    parser.add_argument('--full', action='store_true')
    args = parser.parse_args()
    full = args.full or os.environ.get('EVEOS_PUSH_FULL_GUARDRAILS') == '1' or os.environ.get('DEX_FULL') == '1'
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
