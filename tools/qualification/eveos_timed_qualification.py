#!/usr/bin/env python3
"""EveOS Qualification Engine v3: manifest-driven, resource-aware, fail closed."""
from __future__ import annotations

import argparse
import contextlib
import datetime
from functools import partial
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

from eveos_qualification_manifest import gate_specs, seal_source_report, source_fingerprint, validate_manifest
from eveos_affected_selection import build_affected_plan, changed_files, comparison_base, validate_affected_selection
from eveos_affected_passes import AffectedPasses
from eveos_timed_qualification_execution import (WALL_EXPIRED, ProcessRegistry, ResourceCoordinator,
    execute_gate, run_dag as execute_dag, validate_gate_graph)

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / 'data/runtime/smoke-results/timed-qualification'
PRINT_LOCK = threading.Lock()

def clock(seconds):
    seconds = max(0, round(seconds))
    return f'{seconds // 3600:02d}:{(seconds // 60) % 60:02d}:{seconds % 60:02d}'

def say(*values):
    line = ' '.join(map(str, values))
    with PRINT_LOCK:
        try:
            print(line, flush=True)
        except UnicodeEncodeError as error:
            escaped = line.encode(error.encoding, 'backslashreplace').decode(error.encoding)
            print(escaped, flush=True)


def npm(*arguments):
    return [('npm.cmd' if os.name == 'nt' else 'npm'), *arguments]


def gate(label, argv, resources=(), depends=(), category='integration'):
    return {'label': label, 'argv': argv, 'resources': sorted(set(resources)),
            'dependsOn': list(depends), 'category': category}


def affected_plan_for_files(files, base):
    return build_affected_plan(files, base, gate, npm)


def affected_plan(base):
    fork = comparison_base(base)
    plan, metadata = affected_plan_for_files(changed_files(base, fork=fork), base)
    return plan, dict(metadata, comparisonBaseCommit=fork)


def gate_plan(profile, base='HEAD', validated=None):
    validated = validated or validate_manifest()
    if profile in {'verify', 'release'}: return gate_specs(validated), {'coverage': validated}
    if profile == 'fast': return [gate('fast', npm('run', '--silent', 'test:smoke'), ('build-output',))], {}
    if profile == 'integration':
        return [gate('deep', npm('run', '--silent', 'test:deep'), ('services', 'ports', 'playwright'))], {}
    if profile == 'affected': return affected_plan(base)
    if profile != 'nexus': raise ValueError('Supported profiles: fast, affected, integration, verify/release, nexus')
    nb = 'tools/Nexus-Browser'
    plan = [gate('guardrails', npm('run', '--silent', 'test:guardrails'), ('build-output',), category='build-dependent')]
    for label, argv in [
        ('tui-chat-unit', ['node', '--test', f'{nb}/tests/dex-room-tui-chat.test.js']),
        ('tui-launch-unit', ['node', '--test', f'{nb}/tests/dex-room-tui-launch.test.js']),
        ('dex-any-room-unit', ['node', '--test', f'{nb}/tests/dex-room-general-send.test.js']),
        ('terminal-regression', ['node', '--test', f'{nb}/tests/dex-terminal-operator.test.js',
          f'{nb}/tests/dex-room-terminal-client.test.js', f'{nb}/tests/dex-terminal-routing-safety.test.js']),
        ('server-syntax', ['node', '--check', f'{nb}/server.js'])]:
        plan.append(gate(label, argv, depends=('guardrails',), category='pure'))
    plan.extend([
        gate('playwright-open-button', ['node', f'{nb}/scripts/dex-tui-ui-playwright-qualify.js'],
             ('playwright',), ('guardrails',), 'browser-owned'),
        gate('nexus', npm('--prefix', nb, 'test'), ('nexus-runtime', 'ports'), ('guardrails',), 'integration'),
        gate('machine-spaces', ['node', '--test', f'{nb}/tests/machine-spaces-supervised-controller-safety.test.js',
             f'{nb}/tests/machine-spaces-supervised-ui.test.js', f'{nb}/tests/machine-spaces-terminal-qualify.test.js'],
             ('machine-spaces',), ('guardrails',), 'integration'),
        gate('ai-control', npm('run', 'test:ai-control'), ('nexus-runtime', 'playwright', 'ports'),
             ('guardrails',), 'integration'),
        gate('security', npm('run', 'test:security'), ('ports',), ('guardrails',), 'integration')])
    return plan, {}


def run_gate(spec, evidence, *, registry, heartbeat=15, slow_warning=3600, quiet=False, fresh_nested=False):
    return execute_gate(ROOT, spec, evidence, registry=registry, say=say, clock=clock,
                        heartbeat=heartbeat, slow_warning=slow_warning, quiet=quiet, fresh_nested=fresh_nested)


def run_dag(gates, evidence, *, jobs, heartbeat, slow_warning, previous=None, runner=run_gate, quiet=False,
            wall_deadline=None):
    return execute_dag(gates, evidence, jobs=jobs, heartbeat=heartbeat, slow_warning=slow_warning,
                       previous=previous, runner=runner, quiet=quiet, wall_deadline=wall_deadline, say=say)


def prior_report(profile, current):
    candidates = []
    for path in EVIDENCE.glob(f'{profile}-*/report.json') if EVIDENCE.exists() else []:
        if current in path.parents: continue
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if data.get('profile') == profile and data.get('status') == 'PASS': candidates.append(data)
        except (OSError, ValueError): pass
    return max(candidates, key=lambda item: item.get('startedAt', ''), default=None)


def _dependency_critical_path(gates, results):
    elapsed = {item['gate']: item.get('seconds', 0) for item in results}; paths = {}
    for item in gates:
        if item['label'] not in elapsed: continue
        paths[item['label']] = elapsed[item['label']] + max(
            (paths.get(dep, 0) for dep in item.get('dependsOn', ())), default=0)
    return round(max(paths.values(), default=0), 2)


def make_report(profile, evidence, gates, results, skipped, begun, started_at, jobs, metadata,
                fingerprint, fingerprint_material, interrupted=False):
    complete = len(results) == len(gates) and all(item['status'] == 'PASS' for item in results) and not interrupted
    prior, elapsed, slow = prior_report(profile, evidence), round(time.monotonic()-begun, 2), []
    for item in results:
        slow.append({'id': item['gate'], 'seconds': item['seconds']})
        for nested in item.get('nestedReports', []):
            slow.extend({'id': f"{nested['name']}::{child['id']}", 'seconds': child['seconds']}
                        for child in nested.get('results', []))
    full = profile in {'verify', 'release'}
    reused = sum(item.get('execution') == 'reused' for item in results)
    complete = complete and not (full and reused)
    manifest_gates = [item['label'] for item in gate_specs(validate_manifest())]
    selected = {item['label'] for item in gates}
    profile_skips = [] if full else [{'gate': name, 'reason': f'not selected by {profile} profile'}
                                      for name in manifest_gates if name not in selected]
    return {'schema': 'eveos.timed-qualification.v3', 'profile': profile, 'startedAt': started_at,
            'status': 'PASS' if complete else ('INTERRUPTED' if interrupted else 'FAIL'),
            'qualificationScope': 'full-release' if full else 'partial',
            'releaseEligible': bool(full and complete), 'elapsedSeconds': elapsed,
            'expectedGates': len(gates), 'observedGates': len(results), 'workerLimit': jobs,
            'executedChecks': sum(item.get('execution') == 'executed' for item in results),
            'reusedChecks': reused, 'skippedChecks': [*skipped, *profile_skips],
            'reusedSeconds': round(sum(item.get('previousSeconds', 0) for item in results), 2),
            'dependencyClosureComplete': complete, 'workerUtilization': round(
                sum(item.get('seconds', 0) for item in results)/max(.001, elapsed*max(1, jobs)), 3),
            'criticalPathSeconds': elapsed, 'dependencyCriticalPathSeconds': _dependency_critical_path(gates, results),
            'queueWaitSeconds': round(sum(item.get('queueWaitSeconds', 0) for item in results), 3),
            'workerWaitSeconds': round(sum(item.get('workerWaitSeconds', 0) for item in results), 3),
            'resourceContentionSeconds': round(sum(item.get('resourceWaitSeconds', 0) for item in results), 3),
            'dependencyWaitSeconds': round(sum(item.get('dependencyWaitSeconds', 0) for item in results), 3),
            'aggregateChildCpuSeconds': round(sum(item.get('cpuSeconds', 0) for item in results), 3),
            'childCpuToWallRatio': round(sum(item.get('cpuSeconds', 0) for item in results)/max(.001, elapsed), 3),
            'slowest': sorted(slow, key=lambda item: item['seconds'], reverse=True)[:16],
            'previousPassSeconds': prior.get('elapsedSeconds') if prior else None,
            'estimatedSeconds': prior.get('elapsedSeconds') if prior else None,
            'estimateBasis': 'last successful same-profile run' if prior else 'unavailable',
            'coverageManifestIdentity': metadata.get('coverage', {}).get('manifestIdentity'),
            'coverageGraphIdentity': metadata.get('coverage', {}).get('coverageGraphIdentity'),
            'inputSourceFingerprint': fingerprint, 'inputSourceMaterial': fingerprint_material,
            'duplicateExecutions': metadata.get('coverage', {}).get('optimizedDuplicates', []),
            'deduplications': metadata.get('coverage', {}).get('deduplications', []),
            'metadata': {key: value for key, value in metadata.items() if key != 'coverage'},
            'gates': results, 'dynamicResultsCached': False, 'publicationPerformed': False}


def run(profile, evidence, *, jobs=3, heartbeat=15, timeout=3600, base='HEAD', fresh=False, verbose=False, wall_limit=None):
    deadline = None if wall_limit is None else time.monotonic()+wall_limit
    validated = validate_manifest(); fingerprint, fingerprint_material = source_fingerprint(validated)
    gates, metadata = gate_plan(profile, base, validated); validate_gate_graph(gates)
    if any(g['label'] == 'dex-contracts' for g in gates):
        pin = fingerprint_material['head'] + ':tools/qualification/eveos_affected_selection.py'
        metadata['dexSelectorRevision'] = subprocess.check_output(['git', 'rev-parse', '--verify', '--end-of-options', pin], cwd=ROOT, text=True).strip()
    evidence.mkdir(parents=True, exist_ok=False)
    previous, begun = prior_report(profile, evidence), time.monotonic()
    started_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
    estimate = previous.get('elapsedSeconds') if previous else None
    quiet = profile == 'affected' and not verbose
    if not quiet:
        say('QUALIFICATION_V3_STARTED', 'profile', profile, 'gates', len(gates), 'workers', jobs,
            'estimate', clock(estimate) if estimate else 'UNKNOWN', 'evidence', evidence)
    runner = partial(run_gate, fresh_nested=profile in {'affected', 'verify', 'release'})
    cache = None
    if profile == 'affected':
        cache = AffectedPasses(ROOT, evidence.parent/'affected-passes', reuse=not fresh)
        runner = partial(cache.run, runner)
    results, skipped, interrupted = run_dag(gates, evidence, jobs=jobs, heartbeat=heartbeat,
                                            slow_warning=timeout, previous=previous, runner=runner, quiet=quiet, wall_deadline=deadline)
    report = make_report(profile, evidence, gates, results, skipped, begun, started_at, jobs, metadata,
                         fingerprint, fingerprint_material, interrupted)
    if wall_limit is not None: report['wallLimitSeconds'] = wall_limit
    if interrupted:
        report['interruptionReason'] = ('WALL_LIMIT' if any(
            row['reason'].startswith(WALL_EXPIRED) for row in skipped) else 'OPERATOR_INTERRUPT')
    seal_source_report(report, fingerprint, ROOT, cache, gates)
    (evidence/'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    say('QUALIFICATION_'+report['status'], 'elapsed', clock(report['elapsedSeconds']), 'gates',
        len(results), '/', len(gates), 'executed', report['executedChecks'], 'reused', report['reusedChecks'],
        'releaseEligible', report['releaseEligible'], 'report', evidence/'report.json')
    return report


def self_test():
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    evidence = EVIDENCE/f'self-test-{stamp}'; evidence.mkdir(parents=True)
    sleeper = lambda label, resource=(), code=0, depends=(): gate(label,
        [sys.executable, '-c', f'import time; time.sleep(.12); raise SystemExit({code})'],
        resource, depends, 'pure')
    # A 120ms child-process speed ratio is unreliable on busy Windows hosts:
    # process startup and the runner's polling interval dominate the signal.
    # Instead, prove that two independent gates ENTER their runners together.
    overlapping = threading.Event()
    overlap_guard = threading.Lock()
    overlap_count = 0

    def synchronized_gate(spec, _evidence, **_options):
        nonlocal overlap_count
        with overlap_guard:
            overlap_count += 1
            if overlap_count == 2: overlapping.set()
        met = overlapping.wait(timeout=5)
        return {'gate': spec['label'], 'status': 'PASS' if met else 'FAIL',
                'seconds': 0, 'execution': 'executed'}

    with contextlib.redirect_stdout(io.StringIO()):
        parallel, _, _ = run_dag([sleeper('parallel-a'), sleeper('parallel-b')], evidence,
                                 jobs=2, heartbeat=120, slow_warning=60, runner=synchronized_gate)
        begun = time.monotonic()
        serial, _, _ = run_dag([sleeper('lock-a', ('shared',)), sleeper('lock-b', ('shared',))], evidence,
                               jobs=2, heartbeat=120, slow_warning=60)
        serial_elapsed = time.monotonic()-begun
        failed, skipped, _ = run_dag([sleeper('bad', code=7), sleeper('blocked', depends=('bad',))], evidence,
                                     jobs=2, heartbeat=120, slow_warning=60)
    assert len(parallel) == 2 and overlapping.is_set() and all(
        item['status'] == 'PASS' for item in parallel)
    assert len(serial) == 2 and serial_elapsed >= .22 and sum(x['queueWaitSeconds'] for x in serial) >= .08
    assert failed[0]['status'] == 'FAIL' and skipped == [{'gate': 'blocked', 'reason': 'dependency failed'}]
    for invalid in ([gate('a', [], depends=('missing',))],
                    [gate('a', [], depends=('b',)), gate('b', [], depends=('a',))]):
        try: validate_gate_graph(invalid)
        except ValueError: pass
        else: raise AssertionError('invalid dependency graph was accepted')
    validated = validate_manifest()
    assert validated['legacyObligations'] == validated['optimizedObligations'] == 41
    assert validated['optimizedDuplicates'] == [] and validated['deduplications']
    validate_affected_selection(gate, npm)
    from test_eveos_qualification_source_witness import run_source_witness_tests
    run_source_witness_tests()
    partial = make_report('verify', evidence, [sleeper('bad', code=7), sleeper('blocked', depends=('bad',))],
                          failed, skipped, time.monotonic(),
                          datetime.datetime.now(datetime.timezone.utc).isoformat(), 2,
                          {'coverage': validated}, 'test', {}, False)
    interrupted = make_report('verify', evidence, [sleeper('unfinished')], [], [], time.monotonic(),
                              datetime.datetime.now(datetime.timezone.utc).isoformat(), 1,
                              {'coverage': validated}, 'test', {}, True)
    assert partial['status'] == 'FAIL' and not partial['releaseEligible']
    assert interrupted['status'] == 'INTERRUPTED' and not interrupted['releaseEligible']
    print('EVEOS_TIMED_QUALIFICATION_CONTRACT_OK manifestParity=true dag=true concurrency=true '
          'resourceLocks=true failClosed=true partialRejected=true affectedSelection=true')
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', choices=['fast','affected','integration','verify','release','nexus'], default='verify')
    parser.add_argument('--base', default='HEAD', help='Git base for affected selection. Defaults to local changes.')
    parser.add_argument('--plan', action='store_true', help='Print the selected commands as JSON without executing them.')
    parser.add_argument('--fresh', action='store_true', help='Run affected checks without reusing local passes.')
    parser.add_argument('--verbose', action='store_true', help='Show per-gate progress in the affected profile.')
    parser.add_argument('--jobs', type=int, choices=[1,2,3,4], default=3)
    parser.add_argument('--heartbeat', type=int, default=15)
    parser.add_argument('--slow-warning', type=int, default=3600, dest='timeout')
    parser.add_argument('--wall-limit', type=int, help='Optional wall budget in seconds for owned gates.')
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args()
    if args.self_test: return self_test()
    if args.wall_limit is not None and not 1 <= args.wall_limit <= 14400:
        parser.error('Wall limit must be 1..14400 seconds.')
    if not (5 <= args.heartbeat <= 120) or not (60 <= args.timeout <= 14400):
        parser.error('Heartbeat must be 5..120 seconds; slow-warning must be 60..14400 seconds.')
    if args.plan:
        try:
            gates, metadata = gate_plan(args.profile, args.base)
            validate_gate_graph(gates)
        except (ValueError, OSError, subprocess.CalledProcessError) as error:
            parser.error(str(error))
        print(json.dumps({'profile': args.profile, 'gates': gates, 'metadata': metadata}, indent=2))
        return 0
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    evidence = EVIDENCE/f'{args.profile}-{stamp}'
    try:
        report = run(args.profile, evidence, jobs=args.jobs, heartbeat=args.heartbeat,
                     timeout=args.timeout, base=args.base, fresh=args.fresh, verbose=args.verbose, wall_limit=args.wall_limit)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
    return 0 if report['status'] == 'PASS' else 1


if __name__ == '__main__': sys.exit(main())
