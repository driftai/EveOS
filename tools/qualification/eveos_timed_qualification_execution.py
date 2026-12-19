"""Execute one ordinary qualification gate and preserve its owned evidence."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import hashlib
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
import os
import re
import subprocess
import time
import threading

if __package__:
    from .eveos_named_unittest import optional_unittest_result_type, seal_named_unittest_artifact
    from .eveos_qualification_owned_reports import bind_named_result, child_environment, named_command_evidence, owned_reports
else:
    from eveos_named_unittest import optional_unittest_result_type, seal_named_unittest_artifact
    from eveos_qualification_owned_reports import bind_named_result, child_environment, named_command_evidence, owned_reports

RETRY = re.compile(r'\bretr(?:y|ies|ying)\b', re.I)
TIMEOUT = re.compile(r'\btime(?:d?\s*out|out)\b', re.I)


def nested_reports(directory):
    return owned_reports(ROOT,directory)


def run_gate(spec, evidence, *, registry, quiet=False, fresh_nested=False, heartbeat=15, slow_warning=3600):
    return execute_gate(ROOT, spec, evidence, registry=registry, say=print, clock=str, quiet=quiet,
                        fresh_nested=fresh_nested, heartbeat=heartbeat, slow_warning=slow_warning)


def execute_gate(root, spec, evidence, *, registry, say, clock, heartbeat=15, slow_warning=3600, quiet=False, fresh_nested=False):
    label, argv = spec['label'], spec['argv']
    started, cpu_before = time.monotonic(), os.times()
    env, directory = child_environment(root, evidence, label, fresh_nested)
    issue, named_witness = named_command_evidence(root, label, argv, env)
    if issue:
        return dict(gate=label, status='HELD', seconds=0, exitCode=None, reason=issue,
                    execution='not-executed', resources=spec.get('resources', []),
                    category=spec.get('category'), dependencies=spec.get('dependsOn', []))
    npm_script = None
    if Path(argv[0]).stem.casefold()=='npm' and 'run' in argv:
        npm_script = next((argument for argument in argv[argv.index('run')+1:] if not argument.startswith('-')),None)
    fast = None
    if (label=='fast' and list(argv)==['node','tools/smoke/eveos_profile_runner.mjs','--profile','fast','--scoped']
            and fresh_nested and env.get('EVEOS_REQUIRE_FRESH_SMOKES')=='1'
            and not any(v for k,v in env.items() if k.upper() in
                        ('NODE_OPTIONS','NODE_PATH','NPM_CONFIG_SCRIPT_SHELL','NPM_CONFIG_NODE_OPTIONS'))):
        run = evidence.name + ':' + str(uuid4())
        env['EVEOS_EVENT_BUS_OWNED_RUN'] = run
        for key in list(env):
            if key.upper() in ('GIT_PAGER','GIT_PYTHON_GIT_EXECUTABLE','GIT_PYTHON_REFRESH'):
                env.pop(key)
        fast = dict(logicalArgv=list(argv),freshSmokes=True,ownedRun=run)
    dest = evidence / f'{label}.log'; last_notice, warned = started, False
    if not quiet: say('RUNNING', label, 'resources', ','.join(spec.get('resources', ())) or 'none')
    with dest.open('wb') as log:
        try:
            process = subprocess.Popen(argv, cwd=root, stdout=log, stderr=subprocess.STDOUT,
                                       shell=False, stdin=subprocess.DEVNULL,
                                       env=env)
        except OSError as error:
            log.write((str(error)+'\n').encode('utf-8', 'replace'))
            return {'gate': label, 'status': 'FAIL', 'seconds': 0, 'exitCode': None,
                    'reason': str(error), 'log': str(dest.relative_to(root)), 'execution': 'executed'}
        registry.add(process)
        try:
            while process.poll() is None:
                if registry.stopped:
                    return dict(gate=label,status='INTERRUPTED',execution='interrupted',
                                exitCode=None,seconds=round(time.monotonic()-started,2))
                time.sleep(.4); now = time.monotonic()
                if not quiet and now-last_notice >= heartbeat:
                    estimate = float(spec.get('estimateSeconds') or 0)
                    say('IN_PROGRESS', label, 'elapsed', clock(now-started), 'remaining_estimate',
                        clock(max(0, estimate-(now-started))) if estimate else 'UNKNOWN')
                    last_notice = now
                if now-started > slow_warning and not warned:
                    say('LONG_RUNNING_GATE', label, clock(now-started)); warned = True
            exit_code = process.wait()
        finally: registry.discard(process)
    ended, cpu_after = time.monotonic(), os.times()
    raw = dest.read_bytes(); text = raw.decode('utf-8', errors='replace')
    status = 'PASS' if exit_code == 0 else 'FAIL'
    cases = []
    result = {'gate': label, 'status': status, 'seconds': round(ended-started, 2),
              'resources': spec.get('resources', []), 'category': spec.get('category'),
              'dependencies': spec.get('dependsOn', []), 'exitCode': exit_code, 'execution': 'executed',
              'log': str(dest.relative_to(root)), 'cpuSeconds': round(
                  (cpu_after.children_user+cpu_after.children_system)-
                  (cpu_before.children_user+cpu_before.children_system), 3),
              'retryMentions': len(RETRY.findall(text)), 'timeoutMentions': len(TIMEOUT.findall(text)),
              'nestedReports': owned_reports(root, directory, cases=cases if fast else None), 'logSha256': hashlib.sha256(raw).hexdigest()}
    result['qualificationNpmScript'] = npm_script
    if fast:
        result['commandEvidence'] = fast
        if cases:
            result['nestedCaseReports'] = cases
    bind_named_result(result, directory, named_witness)
    if not quiet or result['status'] != 'PASS': say(result['status'], label, 'time', clock(ended-started), 'log', result['log'])
    if status == 'FAIL': say('FAILURE_TAIL', label, '\n'.join(text.splitlines()[-24:]))
    return result


WALL_EXPIRED = 'wall budget expired'


class ResourceCoordinator:
    def __init__(self): self.active = {}
    def acquire(self, label, resources):
        if any(name in self.active for name in resources): return False
        for name in resources: self.active[name] = label
        return True
    def release(self, label, resources):
        for name in resources:
            if self.active.get(name) == label: self.active.pop(name, None)


class ProcessRegistry:
    def __init__(self):
        self.guard, self.processes, self.stopped = threading.Lock(), {}, False

    def add(self, process):
        with self.guard:
            self.processes[process.pid] = process
            stopped = self.stopped
        if stopped:
            self.terminate(process)

    def discard(self, process):
        with self.guard:
            self.processes.pop(process.pid, None)

    @staticmethod
    def terminate(process):
        if process.poll() is not None:
            return
        try:
            if os.name == 'nt':
                subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], capture_output=True, check=False, timeout=4)
            else:
                process.terminate()
            process.wait(timeout=1)
        except (OSError, subprocess.TimeoutExpired):
            pass
        if process.poll() is None:
            try:
                process.kill()
                process.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                pass
        return process.poll() is not None

    def terminate_all(self):
        with self.guard:
            self.stopped = True
            processes = list(self.processes.values())
        return [p.pid for p in processes if self.terminate(p) is False]


def validate_gate_graph(gates):
    by_id = {item['label']: item for item in gates}
    if len(by_id) != len(gates): raise ValueError('duplicate gate label')
    for item in gates:
        missing = set(item.get('dependsOn', ())) - set(by_id)
        if missing: raise ValueError(f"{item['label']} missing dependencies: {sorted(missing)}")
    indegree = {name: len(item.get('dependsOn', ())) for name, item in by_id.items()}
    ready = [name for name, count in indegree.items() if count == 0]; visited = 0
    while ready:
        current = ready.pop(); visited += 1
        for name, item in by_id.items():
            if current in item.get('dependsOn', ()):
                indegree[name] -= 1
                if indegree[name] == 0: ready.append(name)
    if visited != len(gates): raise ValueError('qualification dependency cycle detected')

def run_dag(gates, evidence, *, jobs, heartbeat, slow_warning, previous=None, runner,
            quiet=False, stop_on_failure=True, wall_deadline=None, say=print):
    validate_gate_graph(gates)
    previous_times = {item.get('gate'): item.get('seconds') for item in (previous or {}).get('gates', [])}
    for item in gates:
        if previous_times.get(item['label']): item['estimateSeconds'] = previous_times[item['label']]
    pending = {item['label']: item for item in gates}; completed, results, skipped = {}, [], []
    ready_since, resource_blocked_since, begun = {}, {}, time.monotonic()
    resources, registry, interruption = ResourceCoordinator(), ProcessRegistry(), None
    futures = {}
    def execute(item):
        result=runner(item,evidence,registry=registry,heartbeat=heartbeat,slow_warning=slow_warning,quiet=quiet)
        return result,time.monotonic()

    def retain(done):
        for future in done:
            result, finished_at = future.result()
            if wall_deadline is not None and finished_at>wall_deadline:
                continue
            item = futures.pop(future); resources.release(item['label'], item.get('resources', ()))
            for wait_key in ('queueWaitSeconds','resourceWaitSeconds','workerWaitSeconds','dependencyWaitSeconds'):
                result[wait_key]=item.get(wait_key,0)
            results.append(result); completed[item['label']] = result
            if not quiet: say('PROGRESS', len(results), '/', len(gates), 'active', len(futures), '/', jobs)
            if stop_on_failure and result['status'] != 'PASS':
                for label in list(pending):
                    reason = ('dependency failed' if item['label'] in pending[label].get('dependsOn', ())
                              else f"release stopped after {item['label']} failed")
                    skipped.append({'gate': label, 'reason': reason})
                    pending.pop(label)

    pool = ThreadPoolExecutor(max_workers=jobs)
    try:
        while pending or futures:
            now = time.monotonic()
            if wall_deadline is not None and now >= wall_deadline:
                retain([future for future in futures if future.done()])
                if pending or futures:
                    interruption = WALL_EXPIRED
                break
            pending_before = len(pending)
            for label, item in list(pending.items()):
                deps = item.get('dependsOn', ())
                if any(completed.get(dep, {}).get('status', 'PASS') != 'PASS' for dep in deps):
                    skipped.append({'gate': label, 'reason': 'dependency failed'})
                    completed[label] = {'status': 'HELD'}
                    pending.pop(label)
                    continue
                if all(completed.get(dep, {}).get('status') == 'PASS' for dep in deps): ready_since.setdefault(label, now)
            capacity = jobs-len(futures)
            if capacity > 0:
                for label, item in list(pending.items()):
                    if capacity <= 0: break
                    if label not in ready_since: continue
                    if not resources.acquire(label, item.get('resources', ())):
                        resource_blocked_since.setdefault(label, now)
                        continue
                    item['dependencyWaitSeconds'] = round(ready_since[label]-begun, 3)
                    item['queueWaitSeconds'] = round(now-ready_since[label], 3)
                    item['resourceWaitSeconds'] = round(
                        now-resource_blocked_since.get(label, now), 3)
                    item['workerWaitSeconds'] = round(max(
                        0, item['queueWaitSeconds']-item['resourceWaitSeconds']), 3)
                    future = pool.submit(execute,item)
                    futures[future] = item; pending.pop(label); capacity -= 1
            if not futures:
                if pending and len(pending) < pending_before:
                    continue
                if pending: raise RuntimeError('scheduler stalled without runnable gates')
                break
            poll = .5 if wall_deadline is None else max(0, min(.5, wall_deadline-time.monotonic()))
            done, _ = wait(futures, timeout=poll, return_when=FIRST_COMPLETED)
            retain(done)
    except KeyboardInterrupt:
        interruption = 'operator interruption'
    finally:
        if interruption:
            unresolved = registry.terminate_all()
            if unresolved:
                interruption += ' (unconfirmed child exit: '+','.join(map(str, unresolved))+')'
            skipped.extend(dict(gate=label,reason=interruption+' before scheduling') for label in pending)
            skipped.extend(dict(gate=item['label'],reason=interruption+' without a completed result')
                           for item in futures.values())
            say('INTERRUPTED', interruption, 'owned child cancellation requested')
        pool.shutdown(wait=True, cancel_futures=bool(interruption))
    return results, skipped, bool(interruption)
