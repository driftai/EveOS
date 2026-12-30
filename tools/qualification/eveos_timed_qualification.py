#!/usr/bin/env python3
"""EveOS Qualification Engine v3: manifest-driven, resource-aware, fail closed."""
from __future__ import annotations

import argparse
import contextlib
import datetime
from functools import partial
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

from eveos_qualification_manifest import seal_source_report, gate_specs, parse_qualification_json, source_fingerprint, validate_manifest
from eveos_affected_selection import (
    build_affected_plan, changed_files, comparison_base, graph_impacts, synchronized_asset_references,
    validate_affected_selection, verified_development_leaves,
)
from eveos_affected_passes import AffectedPasses
from eveos_timed_qualification_execution import (
    WALL_EXPIRED, ProcessRegistry, ResourceCoordinator, clock, run_dag, run_gate, say, validate_gate_graph,
)

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / 'data/runtime/smoke-results/timed-qualification'


def npm(*arguments):
    return [('npm.cmd' if os.name == 'nt' else 'npm'), *arguments]


def gate(label, argv, resources=(), depends=(), category='integration'):
    return {'label': label, 'argv': argv, 'resources': sorted(set(resources)),
            'dependsOn': list(depends), 'category': category}


def affected_plan_for_files(files, base):
    return build_affected_plan(files, base, gate, npm)


def affected_plan(base, impact=None, *, root=ROOT):
    fork = comparison_base(base, root)
    direct = changed_files(base, root, fork=fork)
    impacts = graph_impacts(base,*impact,root,fork=fork) if impact else {}
    files = sorted(set(direct) | impacts.keys())
    synchronized = synchronized_asset_references(base,direct,root,fork=fork)
    leaves = verified_development_leaves(files, fork, root)
    plan, metadata = build_affected_plan(files, base, gate, npm, synchronized=synchronized, verified_leaves=leaves)
    metadata['comparisonBaseCommit'] = fork
    if impact:
        metadata.update(directChangedFiles=direct,dexImpactReceiptSha256=impact[1],
                        dexGraphCandidates=impacts,graphSubstitutesForFreshChecks=False)
    return plan,metadata


def gate_plan(profile, base='HEAD', validated=None, impact=None):
    validated = validated or validate_manifest()
    if profile in {'verify', 'release'}: return gate_specs(validated), {'coverage': validated}
    if profile == 'fast': return [gate('fast', npm('run', '--silent', 'test:smoke'), ('build-output',))], {}
    if profile == 'integration':
        return [gate('deep', npm('run', '--silent', 'test:deep'), ('services', 'ports', 'playwright'))], {}
    if profile == 'affected': return affected_plan(base, impact)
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


def prior_report(profile, current, *, gate_labels=None, jobs=None):
    """Read optional comparable-scope timing history; it does not grant qualification."""
    def duration(value):
        # The gate heartbeat converts retained estimates to float.
        return type(value) in (int, float) and 0 <= value <= sys.float_info.max

    newest = None
    for path in EVIDENCE.glob(f'{profile}-*/report.json'):
        if current in path.parents:
            continue
        try:
            data = parse_qualification_json(path.read_text(encoding='utf-8'))
            if not isinstance(data, dict) or data.get('profile') != profile or data.get('status') != 'PASS':
                continue
            started = datetime.datetime.fromisoformat(data.get('startedAt'))
            rows = data.get('gates')
            if started.tzinfo is None or not duration(data.get('elapsedSeconds')) or not isinstance(rows, list):
                continue
            if not all(isinstance(item, dict) and isinstance(item.get('gate'), str) and item['gate']
                       and duration(item.get('seconds')) for item in rows):
                continue
            if gate_labels is not None and sorted(item['gate'] for item in rows) != sorted(gate_labels):
                continue
            if jobs is not None and (type(data.get('workerLimit')) is not int or data['workerLimit'] != jobs):
                continue
            key = started, path.parent.name
            if newest is None or key > newest[0]:
                newest = key, data
        except (OSError, ValueError, TypeError, RecursionError, OverflowError):
            continue
    return newest[1] if newest else None


def _dependency_critical_path(gates, results):
    elapsed = {item['gate']: item.get('seconds', 0) for item in results}
    dependencies = {item['label']: item.get('dependsOn', ()) for item in gates}
    paths = {}

    def longest(label):
        if label not in paths:
            paths[label] = elapsed[label] + max(
                (longest(dep) for dep in dependencies[label] if dep in elapsed), default=0)
        return paths[label]

    return round(max((longest(label) for label in elapsed), default=0), 4)


def make_report(profile, gates, results, skipped, begun, started_at, jobs, metadata,
                fingerprint, fingerprint_material, interrupted=False, *, prior=None):
    passed = len(results) == len(gates) and all(item['status'] == 'PASS' for item in results) and not interrupted
    complete = passed
    elapsed, slow = round(time.monotonic()-begun, 2), []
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
            # Carried gates pass but never make a release: the fresh full recheck does.
            'status': 'PASS' if passed else ('INTERRUPTED' if interrupted else 'FAIL'),
            'qualificationScope': ('carried' if reused else 'full-release') if full else 'partial',
            'releaseEligible': bool(full and complete), 'elapsedSeconds': elapsed,
            'expectedGates': len(gates), 'observedGates': len(results), 'workerLimit': jobs,
            'executedChecks': sum(item.get('execution') not in ('reused','not-executed') for item in results),
            'reusedChecks': reused, 'skippedChecks': [*skipped, *profile_skips],
            'reusedSeconds': round(sum(item.get('previousSeconds', 0) for item in results), 2),
            'dependencyClosureComplete': complete, 'workerUtilization': round(
                sum(item.get('seconds', 0) for item in results)/max(.001, elapsed*max(1, jobs)), 3),
            'criticalPathSeconds': elapsed, 'dependencyCriticalPathSeconds': _dependency_critical_path(gates, results),
            'queueWaitSeconds': round(sum(item.get('queueWaitSeconds', 0) for item in results), 3),
            'workerWaitSeconds': round(sum(item.get('workerWaitSeconds', 0) for item in results), 3),
            'resourceContentionSeconds': round(sum(item.get('resourceWaitSeconds', 0) for item in results), 3),
            'dependencyWaitSeconds': round(sum(item.get('dependencyWaitSeconds', 0) for item in results), 3),
            'aggregateChildCpuSeconds': None, 'childCpuToWallRatio': None,
            'sumGateSeconds': round(sum(item.get('seconds', 0) for item in results), 4),
            'slowest': sorted(slow, key=lambda item: item['seconds'], reverse=True)[:16],
            'previousPassSeconds': prior.get('elapsedSeconds') if prior else None,
            'estimatedSeconds': prior.get('elapsedSeconds') if prior else None,
            'estimateBasis': 'last successful same-profile, same-gate-set and worker-limit run' if prior else 'unavailable',
            'coverageManifestIdentity': metadata.get('coverage', {}).get('manifestIdentity'),
            'coverageGraphIdentity': metadata.get('coverage', {}).get('coverageGraphIdentity'),
            'inputSourceFingerprint': fingerprint, 'inputSourceMaterial': fingerprint_material,
            'duplicateExecutions': metadata.get('coverage', {}).get('optimizedDuplicates', []),
            'deduplications': metadata.get('coverage', {}).get('deduplications', []),
            'metadata': {key: value for key, value in metadata.items() if key != 'coverage'},
            'gates': results, 'dynamicResultsCached': False, 'publicationPerformed': False}


def validate_dex_runtime(gates):
    dex=next((gate for gate in gates if gate['label']=='dex-contracts'),None)
    if dex is None:
        return
    from inspect import signature
    from tarfile import TarFile
    python=dex['argv'][0]
    missing=[]
    if Path(python).resolve()!=Path(sys.executable).resolve():
        missing.append('exact runner interpreter binding')
    if sys.implementation.name!='cpython' or sys.version_info[:2]<(3,11):
        missing.append('CPython 3.11+ opcode positions')
    if 'filter' not in signature(TarFile.extractall).parameters:
        missing.append('safe tar extraction filter')
    if missing:
        raise ValueError(f"DEX contracts cannot run with {python}: missing {', '.join(missing)}. Select the qualified CPython 3.12 runtime.")


def run(profile, evidence, *, jobs=3, heartbeat=15, timeout=3600, base='HEAD', fresh=False, verbose=False,
        impact=None, wall_limit=None, cli=False):
    begun = time.monotonic()
    started_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
    validated = validate_manifest()
    fingerprint, fingerprint_material = source_fingerprint(validated)
    gates, metadata = gate_plan(profile, base, validated, impact)
    validate_gate_graph(gates)
    validate_dex_runtime(gates)
    if profile == 'affected' and cli:
        from eveos_qualification_session import dex_git_runner, preflight, registration
        preflight(gates)
    if profile=='affected' and any(item['label']=='dex-contracts' for item in gates):
        pin=f"{fingerprint_material['head']}:tools/qualification/eveos_affected_selection.py"
        metadata['dexSelectorRevision']=subprocess.check_output(
            ['git','rev-parse','--verify','--end-of-options',pin],cwd=ROOT,text=True).strip()
    evidence.mkdir(parents=True, exist_ok=False)
    previous = prior_report(profile, evidence, gate_labels=[item['label'] for item in gates], jobs=jobs)
    selected_at = time.monotonic()
    estimate = previous.get('elapsedSeconds') if previous else None
    quiet = not verbose
    if not quiet:
        say('QUALIFICATION_V3_STARTED', 'profile', profile, 'gates', len(gates), 'workers', jobs,
            'estimate', clock(estimate) if estimate else 'UNKNOWN', 'evidence', evidence)
    fresh_nested = profile in {'affected', 'verify', 'release'} or (profile == 'fast' and fresh)
    runner = partial(run_gate, fresh_nested=fresh_nested)
    if profile == 'affected' and cli:
        runner = partial(dex_git_runner, runner)
    cache = None
    try:  # Carrying needs DEX; a checkout without it simply runs every gate.
        import eveos_dex_gate_passes
        if eveos_dex_gate_passes.enabled(profile, fresh):
            runner = partial(eveos_dex_gate_passes.run, runner)
        elif profile == 'affected' and cli and not fresh and os.environ.get('DEX_OBSERVE') != '0' and os.environ.get('DEX_FULL') != '1':
            runner = partial(eveos_dex_gate_passes.affected, runner)
    except ImportError:
        pass
    if profile == 'affected':
        cache = AffectedPasses(ROOT, evidence.parent/'affected-passes', reuse=not fresh)
        runner = partial(cache.run, runner)
    scope = registration(ROOT, evidence, fingerprint_material) if profile == 'affected' and cli else contextlib.nullcontext()
    with scope:
        results, skipped, interrupted = run_dag(gates, evidence, jobs=jobs, heartbeat=heartbeat,
                                                slow_warning=timeout, previous=previous, runner=runner,
                                                quiet=quiet, stop_on_failure=profile != 'affected',
                                                wall_deadline=None if wall_limit is None else begun+wall_limit)
        executed_at = time.monotonic()
        seal = seal_source_report({'gates': results, 'status': 'PASS'}, fingerprint, ROOT, cache, gates,
                                  validated=validated, evidence=evidence, fingerprint_fn=source_fingerprint)
        source_checked_at = time.monotonic()
        report = make_report(profile, gates, results, skipped, begun, started_at, jobs, metadata,
                             fingerprint, fingerprint_material, interrupted, prior=previous)
        if wall_limit is not None:
            report['wallLimitSeconds'] = wall_limit
        if interrupted:
            report['interruptionReason'] = ('WALL_LIMIT' if any(
                row['reason'].startswith(WALL_EXPIRED) for row in skipped) else 'OPERATOR_INTERRUPT')
        report['inputSourceStable'] = seal['inputSourceStable']
        if not report['inputSourceStable']:
            source_error = seal['sourceWitnessError']
            report.update(releaseEligible=False, dependencyClosureComplete=False, sourceWitnessError=source_error)
            if report['status'] == 'PASS':
                report['status'] = 'HELD'
        report['phaseSeconds'] = {'selectionAndSetup': round(selected_at-begun, 4),
                                  'execution': round(executed_at-selected_at, 4),
                                  'finalSourceWitness': round(source_checked_at-executed_at, 4),
                                  'reportConstruction': round(time.monotonic()-source_checked_at, 4)}
        (evidence/'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        say('QUALIFICATION_'+report['status'], 'elapsed', clock(report['elapsedSeconds']), 'gates',
            len(results), '/', len(gates), 'executed', report['executedChecks'], 'reused', report['reusedChecks'],
            'releaseEligible', report['releaseEligible'], 'report', evidence/'report.json')
        return report


def required_obligations():
    """The release obligation count, declared once in the safeguards registry."""
    registry = json.loads(Path(__file__).with_name('eveos_engineering_safeguards.v1.json').read_text(encoding='utf-8'))
    return next(i['requiredObligations'] for i in registry['invariants'] if i['id'] == 'qualification-engine-v3-release-authority')


def self_test():
    # Synthetic control logs need repo-relative paths during the check,
    # but are not durable qualification evidence.
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='self-test-scratch-', dir=EVIDENCE) as scratch:
        return _self_test(Path(scratch))


def _self_test(evidence):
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
    legacy_console = io.BytesIO()
    with io.TextIOWrapper(legacy_console, encoding='cp1252') as console, contextlib.redirect_stdout(console):
        unicode_failure = gate('unicode-failure', [sys.executable, '-c',
            "import sys; sys.stdout.buffer.write(chr(8505).encode('utf-8')); raise SystemExit(7)"])
        results, _, _ = run_dag([unicode_failure], evidence, jobs=1, heartbeat=120, slow_warning=60)
        assert results[0]['status'] == 'FAIL' and results[0]['exitCode'] == 7
        assert b'\\u2139' in legacy_console.getvalue()
    assert (evidence/'unicode-failure.log').read_text(encoding='utf-8') == chr(8505)
    # Two real quiet-child publishers in distinct concurrent gate environments.
    child = '''const fs=require('node:fs'), p=require('node:path'), assert=require('node:assert/strict');
const [name, fallback]=process.argv.slice(1), root=process.cwd();
const dir=process.env.EVEOS_TIMED_CHILD_REPORT_DIR;
const {createQuietChildSuite}=require(p.join(root,'tools/smoke/helpers/quiet_child_suite.js'));
const run=()=>createQuietChildSuite({root,name,artifactDirectory:fallback}).finish('OWNER_CONTROL');
run(); run();
fs.writeFileSync(p.join(dir,'malformed.json'), '{');
for (const destination of [fallback,'']) {
  process.env.EVEOS_TIMED_CHILD_REPORT_DIR=destination;
  run();
  assert.ok(!fs.existsSync(p.join(fallback,'latest.json')));
}
delete process.env.EVEOS_TIMED_CHILD_REPORT_DIR;
createQuietChildSuite({root,name:'standalone',artifactDirectory:fallback}).finish('STANDALONE_CONTROL');
'''
    owned = [gate(name, ['node','-e',child,name,str(evidence/name)]) for name in ('nested-a','nested-b')]
    with contextlib.redirect_stdout(io.StringIO()):
        results, _, _ = run_dag(owned, evidence, jobs=2, heartbeat=120, slow_warning=60)
    for row in results:
        assert row['status']=='PASS'
        assert [x['name'] for x in row['nestedReports']]==[row['gate']]*2
        assert (evidence/row['gate']/'latest.json').exists()

    for invalid in ([gate('a', [], depends=('missing',))],
                    [gate('a', [], depends=('b',)), gate('b', [], depends=('a',))]):
        try: validate_gate_graph(invalid)
        except ValueError: pass
        else: raise AssertionError('invalid dependency graph was accepted')
    validated = validate_manifest()
    assert validated['legacyObligations'] == validated['optimizedObligations'] == required_obligations()
    assert validated['optimizedDuplicates'] == [] and validated['deduplications']
    validate_affected_selection(gate, npm)
    from unittest.mock import patch
    with patch.object(sys,'version_info',(3,10,0)):
        validate_dex_runtime([gate('guardrails',[])])
        try: validate_dex_runtime([gate('dex-contracts',[sys.executable])])
        except ValueError as error: assert 'qualified CPython 3.12' in str(error)
        else: raise AssertionError('unsupported DEX runtime reached execution')
    partial = make_report('verify', [sleeper('bad', code=7), sleeper('blocked', depends=('bad',))],
                          failed, skipped, time.monotonic(),
                          datetime.datetime.now(datetime.timezone.utc).isoformat(), 2,
                          {'coverage': validated}, 'test', {}, False)
    interrupted = make_report('verify', [sleeper('unfinished')], [], [], time.monotonic(),
                              datetime.datetime.now(datetime.timezone.utc).isoformat(), 1,
                              {'coverage': validated}, 'test', {}, True)
    assert partial['status'] == 'FAIL' and not partial['releaseEligible']
    assert interrupted['status'] == 'INTERRUPTED' and not interrupted['releaseEligible']
    print('EVEOS_TIMED_QUALIFICATION_CONTRACT_OK manifestParity=true dag=true concurrency=true '
          'resourceLocks=true failClosed=true partialRejected=true affectedSelection=true')
    from test_eveos_qualification_source_witness import run_source_witness_tests
    run_source_witness_tests()
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', choices=['fast','affected','integration','verify','release','nexus'], default='verify')
    parser.add_argument('--base', default='HEAD', help='Git base for affected selection. Defaults to local changes.')
    parser.add_argument('--dex-impact',type=Path,help='Add candidates from exact DEX invalidation evidence.')
    parser.add_argument('--dex-impact-sha256',help='SHA-256 witness for the supplied DEX impact file.')
    parser.add_argument('--plan', action='store_true', help='Print the selected commands as JSON without executing them.')
    parser.add_argument('--fresh', action='store_true', help='Disable affected-pass reuse or force fresh children in timed fast.')
    parser.add_argument('--verbose', '-v', action='store_true', help='Show per-gate start/progress lines (quiet summary is the default).')
    parser.add_argument('--quiet', '-q', action='store_true', help='Accepted for compatibility (quiet summary is already the default).')
    parser.add_argument('--jobs', type=int, choices=[1,2,3,4], default=3)
    parser.add_argument('--heartbeat', type=int, default=15)
    parser.add_argument('--slow-warning', type=int, default=3600, dest='timeout')
    parser.add_argument('--wall-limit',type=int,help='Optional wall budget in seconds; cancel owned gates and retain partial evidence.')
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args()
    if args.self_test: return self_test()
    if not (5 <= args.heartbeat <= 120) or not (60 <= args.timeout <= 14400):
        parser.error('Heartbeat must be 5..120 seconds; slow-warning must be 60..14400 seconds.')
    if args.wall_limit is not None and not 1<=args.wall_limit<=14400:
        parser.error('Wall limit must be 1..14400 seconds.')
    if bool(args.dex_impact) != bool(args.dex_impact_sha256) or (args.dex_impact and args.profile!='affected'):
        parser.error('DEX impact requires both its file and SHA-256 and the affected profile.')
    impact = (args.dex_impact,args.dex_impact_sha256) if args.dex_impact else None
    if args.plan:
        try:
            gates, metadata = gate_plan(args.profile, args.base, impact=impact)
            validate_gate_graph(gates)
        except (ValueError, OSError, subprocess.CalledProcessError) as error:
            parser.error(str(error))
        print(json.dumps({'profile': args.profile, 'gates': gates, 'metadata': metadata}, indent=2))
        return 0
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    evidence = EVIDENCE/f'{args.profile}-{stamp}'
    try:
        report = run(args.profile, evidence, jobs=args.jobs, heartbeat=args.heartbeat,
                     timeout=args.timeout, base=args.base, fresh=args.fresh, verbose=args.verbose, impact=impact,
                     wall_limit=args.wall_limit, cli=True)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
    return 0 if report['status'] == 'PASS' else 1


if __name__ == '__main__': sys.exit(main())
