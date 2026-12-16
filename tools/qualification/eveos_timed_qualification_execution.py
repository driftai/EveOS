"""Resource-aware qualification execution shared by all timed profiles."""
from collections import deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import hashlib
from io import BufferedReader, RawIOBase, TextIOWrapper
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
from uuid import uuid4

if __package__:
    from .eveos_qualification_manifest import parse_qualification_json
    from .eveos_named_unittest import LOGICAL_ARGV, optional_unittest_result_type, seal_named_unittest_artifact
else:
    from eveos_qualification_manifest import parse_qualification_json
    from eveos_named_unittest import LOGICAL_ARGV, optional_unittest_result_type, seal_named_unittest_artifact

ROOT = Path(__file__).resolve().parents[2]
PRINT_LOCK = threading.Lock()
DEX_DISCOVERY_ARGS = LOGICAL_ARGV[1:]
LEGACY_DEX_DISCOVERY_ARGS = ('-B', '-m', 'unittest', 'discover', '-s', 'tools/dex', '-q')
WALL_EXPIRED = 'wall budget expired'
NESTED_REPORT_MAX_BYTES = 2 * 1024 * 1024
RETRY = re.compile(r'\bretr(?:y|ies|ying)\b', re.I)
TIMEOUT = re.compile(r'\btime(?:d?\s*out|out)\b', re.I)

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
                subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], capture_output=True, check=False)
            else:
                process.terminate()
        except OSError:
            pass

    def terminate_all(self):
        with self.guard:
            self.stopped = True
            processes = list(self.processes.values())
        for process in processes:
            self.terminate(process)


def _event_bus_case_report(data, filename):
    """Validate this smoke's actual assertion rows, not quiet-child timing or browser coverage."""
    if (not re.fullmatch(r'scraper-event-bus-boot-[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\.json', filename)
            or data.get('name') != 'scraper-event-bus-boot'):
        return False
    cases, status, ok = data.get('cases'), data.get('status'), data.get('ok')
    active = data.get('activeFallback')
    order = ('normal', 'emergency')
    if (not isinstance(cases, list) or len(cases) > 2 or type(ok) is not bool
            or 'activeFallback' not in data or active not in (None, *order[max(0,len(cases)-1):len(cases)+1])):
        return False
    for fallback, case in zip(order, cases):
        if (not isinstance(case, dict) or set(case) != {'fallback','preservedListeners','aliases','errors'}
                or case['fallback'] != fallback or case['preservedListeners'] is not True
                or case['aliases'] is not True or type(case['errors']) is not int or case['errors'] != 0):
            return False
    if status == 'PASS':
        return ok and len(cases) == 2 and active is None and 'error' not in data
    if status == 'FAIL':
        return not ok and isinstance(data.get('error'), str) and bool(data['error'])
    return status == 'INCOMPLETE' and not ok and 'error' not in data and len(cases) < 2


def nested_reports(directory, *, case_reports=None):
    # The gate owns this directory. Shared standalone latest.json is not evidence of membership.
    reports, directory = [], directory.absolute()
    try:
        paths = sorted(directory.glob('*.json')) if directory.resolve() == directory else []
    except (OSError, RuntimeError):
        return reports
    for path in paths[:64]:
        try:
            if path.is_symlink() or path.resolve().parent != directory or not path.is_file():
                continue
            # Derive the summary and digest from the same bounded bytes.
            with path.open('rb') as stream:
                raw = stream.read(NESTED_REPORT_MAX_BYTES + 1)
            if len(raw) > NESTED_REPORT_MAX_BYTES:
                continue
            data = parse_qualification_json(raw.decode('utf-8'))
            rows = data.get('results') if isinstance(data, dict) else None
            if (isinstance(rows, list) and data.get('schema') == 'eveos.quiet-child-suite.v1'
                    and all(isinstance(row, dict) and isinstance(row.get('id'), str)
                            and type(row.get('seconds')) in (int, float) for row in rows)):
                reports.append({'path': str(path.relative_to(ROOT)), 'name': data.get('name'),
                                'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest(),
                                'totalSeconds': data.get('totalSeconds'), 'results': rows})
            elif (case_reports is not None and isinstance(data, dict)
                  and data.get('schema') == 'eveos.scraper-event-bus-cases.v1'
                  and _event_bus_case_report(data, path.name)):
                case_reports.append({'path': str(path.relative_to(ROOT)), 'bytes': len(raw),
                                     'sha256': hashlib.sha256(raw).hexdigest(),
                                     **{key: data[key] for key in ('schema','name','status','ok','activeFallback','cases')}})
        except (OSError, RuntimeError, ValueError):
            continue
    return reports


def dex_parser_issue(label, python, environment, *, witness=None):
    """Resolve the pinned parser for this private child environment before gate launch."""
    if label!='dex-contracts':
        return None
    configured=environment.get('DEX_TEST_PARSER')
    if not configured:
        return 'Set DEX_TEST_PARSER to the existing pinned Acorn file before running DEX contracts.'
    try:
        result=subprocess.run([python,'-B',str(ROOT/'tools/dex/dex.py'),'verify-flow-parser','--flow-parser',configured],
                              cwd=ROOT,env=environment,capture_output=True,text=True,timeout=10)
    except (OSError,ValueError,subprocess.TimeoutExpired):
        return 'DEX parser validation could not run.'
    if result.returncode==0:
        try:
            verified=json.loads(result.stdout)
            path=verified.get('path') if isinstance(verified,dict) else None
            digest=verified.get('sha256') if isinstance(verified,dict) else None
            if (isinstance(path,str) and Path(path).is_absolute() and verified.get('status')=='DEX_FLOW_PARSER_OK'
                    and isinstance(digest,str) and re.fullmatch(r'[0-9a-f]{64}',digest)):
                environment['DEX_TEST_PARSER']=path
                if witness is not None:
                    witness['verifiedParserSha256']=digest
                return None
        except (ValueError,TypeError):
            pass
    detail=result.stderr.strip()
    if detail in {
            'DEX_ERROR: DEX parser file is unavailable','DEX_ERROR: DEX parser hash mismatch'}:
        return detail.removeprefix('DEX_ERROR: ')+'. Set DEX_TEST_PARSER to the pinned Acorn file.'
    return 'DEX parser validation failed. Set DEX_TEST_PARSER to the pinned Acorn file.'


class _GateLogBytes(RawIOBase):
    """Bind the same raw bytes consumed by the existing gate-log parser."""
    def __init__(self, stream):
        super().__init__()
        self.stream, self.digest = stream, hashlib.sha256()

    def readable(self):
        return True

    def readinto(self, data):
        size = self.stream.readinto(data)
        if size:
            self.digest.update(memoryview(data)[:size])
        return size


def run_gate(spec, evidence, *, registry, heartbeat=15, slow_warning=3600, quiet=False, fresh_nested=False):
    label, argv = spec['label'], list(spec['argv'])
    environment = os.environ.copy()
    owned_nested = (evidence / f'{label}.child-reports').absolute()
    environment['EVEOS_TIMED_CHILD_REPORT_DIR'] = str(owned_nested)
    named_command = label == 'dex-contracts' and argv == [sys.executable, *DEX_DISCOVERY_ARGS]
    owned_names = False
    if spec.get('ownedBrowser'):
        for key in list(environment):
            if key.upper() in ('NODE_OPTIONS','NODE_PATH'):
                environment.pop(key)
    parser_witness = {}
    if issue:=dex_parser_issue(label,argv[0],environment,witness=parser_witness):
        say('HELD',label,issue)
        return dict(gate=label,status='HELD',reason=issue,seconds=0,execution='not-executed',
                    exitCode=None,resources=spec.get('resources',[]),category=spec.get('category'),
                    dependencies=spec.get('dependsOn',[]))
    observation_policy = ROOT/'tools/dex/qualification_observations.json'
    fixtures = parse_qualification_json(observation_policy.read_bytes())['fixtures'] if observation_policy.is_file() else {}
    if named_command:
        try:
            owned_nested.mkdir(exist_ok=False)
            owned_names = True
        except OSError:
            environment.pop('EVEOS_TIMED_CHILD_REPORT_DIR', None)
    registered = {name:row for name,row in fixtures.items() if row['gate']==label}
    expected_markers = {row['marker'] for row in registered.values()}
    expected_captures = {name for name,row in registered.items() if row.get('collector')}
    npm_script = None
    if Path(argv[0]).stem.casefold()=='npm' and 'run' in argv:
        npm_script = next((argument for argument in argv[argv.index('run')+1:] if not argument.startswith('-')),None)
    if fresh_nested:
        environment['EVEOS_REQUIRE_FRESH_SMOKES']='1'
    environment.pop('EVEOS_EVENT_BUS_OWNED_RUN', None)
    fast_witness = None
    if (label == 'fast' and argv == ['node','tools/smoke/eveos_profile_runner.mjs','--profile','fast','--scoped']
            and fresh_nested and environment.get('EVEOS_REQUIRE_FRESH_SMOKES') == '1'
            and not any(value for key,value in environment.items() if key.upper() in
                        ('NODE_OPTIONS','NODE_PATH','NPM_CONFIG_SCRIPT_SHELL','NPM_CONFIG_NODE_OPTIONS'))):
        try:
            owned_nested.mkdir(exist_ok=False)
            if owned_nested.resolve() != owned_nested:
                raise OSError('redirected child report directory')
            run_id = evidence.name + ':' + str(uuid4())
            environment['EVEOS_EVENT_BUS_OWNED_RUN'] = run_id
            # Only inert inherited Git presentation/GitPython settings; retain all source overrides.
            for key in list(environment):
                if key.upper() in ('GIT_PAGER','GIT_PYTHON_GIT_EXECUTABLE','GIT_PYTHON_REFRESH'): environment.pop(key)
            fast_witness = dict(logicalArgv=argv, freshSmokes=True, ownedRun=run_id)
        except OSError:
            environment.pop('EVEOS_TIMED_CHILD_REPORT_DIR', None)
    root = environment.pop('EVEOS_DEX_CAPTURE_DIR',None)
    if root and expected_captures:
        capture_root=Path(root).resolve(strict=True)
        if not capture_root.is_dir() or ROOT==capture_root or ROOT in capture_root.parents:
            raise ValueError('Use an external qualification capture directory')
        if not re.fullmatch(r'[a-z0-9][a-z0-9-]*',label):
            raise ValueError('Invalid qualification capture gate name')
        capture_path=capture_root/label
        capture_path.mkdir(exist_ok=False)
        environment['EVEOS_DEX_CAPTURE_DIR']=str(capture_path)
    started = time.monotonic()
    dest = evidence / f'{label}.log'; last_notice, warned = started, False
    if not quiet: say('RUNNING', label, 'resources', ','.join(spec.get('resources', ())) or 'none')
    with dest.open('xb') as log:
        try:
            process = subprocess.Popen(argv, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                       shell=False, stdin=subprocess.DEVNULL,
                                       env=environment)
        except OSError as error:
            log.write((str(error)+'\n').encode('utf-8', 'replace'))
            return {'gate': label, 'status': 'FAIL', 'seconds': 0, 'exitCode': None,
                    'reason': str(error), 'log': str(dest.relative_to(ROOT)), 'execution': 'not-executed',
                    'resources': spec.get('resources', []), 'category': spec.get('category'),
                    'dependencies': spec.get('dependsOn', [])}
        registry.add(process)
        launched_at = time.monotonic()
        try:
            while True:
                try:
                    exit_code = process.wait(timeout=min(heartbeat, slow_warning))
                    break
                except subprocess.TimeoutExpired:
                    now = time.monotonic()
                    if not quiet and now-last_notice >= heartbeat:
                        estimate = float(spec.get('estimateSeconds') or 0)
                        say('IN_PROGRESS', label, 'elapsed', clock(now-started), 'remaining_estimate',
                            clock(max(0, estimate-(now-started))) if estimate else 'UNKNOWN')
                        last_notice = now
                    if now-started > slow_warning and not warned:
                        say('LONG_RUNNING_GATE', label, clock(now-started))
                        warned = True
        finally:
            registry.discard(process)
    ended = time.monotonic()
    if registry.stopped:
        return dict(gate=label,status='INTERRUPTED',seconds=round(ended-started,4),execution='interrupted',
                    exitCode=None,log=str(dest.relative_to(ROOT)))
    retries = timeouts = 0
    qualification_observations, captures = set(), set()
    tail = deque(maxlen=24)
    with dest.open('rb', buffering=0) as raw:
        witnessed = _GateLogBytes(raw)
        with TextIOWrapper(BufferedReader(witnessed), encoding='utf-8', errors='replace') as log:
            for line in log:
                retries += len(RETRY.findall(line))
                timeouts += len(TIMEOUT.findall(line))
                tail.append(line.rstrip())
                marker = re.match(r'^(?:[A-Z][A-Z0-9_]{5,100})(?=\s|$)',line)
                if marker and marker[0] in expected_markers:
                    qualification_observations.add(marker[0])
                captured = re.fullmatch(r'DEX_QUALIFICATION_CAPTURE ([a-z0-9-]{2,64}) ([0-9a-f]{64})',line.rstrip('\r\n'))
                if captured and captured[1] in expected_captures:
                    captures.add(captured.groups())
    status = 'PASS' if exit_code == 0 else 'FAIL'
    case_reports = []
    result = {'gate': label, 'status': status, 'seconds': round(ended-started, 4),
              'resources': spec.get('resources', []), 'category': spec.get('category'),
              'dependencies': spec.get('dependsOn', []), 'exitCode': exit_code, 'execution': 'executed',
              'log': str(dest.relative_to(ROOT)), 'logSha256': witnessed.digest.hexdigest(), 'cpuSeconds': None,
              'phaseSeconds': {'processLaunch': round(launched_at-started, 4),
                               'processExecution': round(ended-launched_at, 4)},
              'retryMentions': retries, 'timeoutMentions': timeouts,
              'nestedReports': nested_reports(owned_nested, case_reports=case_reports),
              'qualificationObservationMarkers': sorted(qualification_observations),
              'qualificationNpmScript': npm_script,
              'qualificationCaptures': [dict(fixture=fixture,sha256=digest) for fixture,digest in sorted(captures)],
              'evidenceCollectionSeconds': round(time.monotonic()-ended, 4)}
    if case_reports:
        result['nestedCaseReports'] = case_reports
    if fast_witness is not None:
        result['commandEvidence'] = fast_witness
    if label=='guardrails' and argv==['npm.cmd' if os.name=='nt' else 'npm','run','--silent','test:guardrails:shared']:
        result['commandEvidence']={'logicalArgv':argv}
    if label == 'dex-contracts' and parser_witness and (named_command or
            argv == [sys.executable, *LEGACY_DEX_DISCOVERY_ARGS]):
        result['commandEvidence']=dict(logicalArgv=['python',*argv[1:]],**parser_witness)
        if owned_names and status == 'PASS' and (seal := seal_named_unittest_artifact(owned_nested)):
            result['namedUnittestOutcomes'] = seal
    if not quiet or status == 'FAIL': say(status, label, 'time', clock(ended-started), 'log', result['log'])
    if status == 'FAIL': say('FAILURE_TAIL', label, '\n'.join(tail))
    return result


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

def run_dag(gates, evidence, *, jobs, heartbeat, slow_warning, previous=None, runner=run_gate,
            quiet=False, stop_on_failure=True, wall_deadline=None):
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
            registry.terminate_all()
            skipped.extend(dict(gate=label,reason=interruption+' before scheduling') for label in pending)
            skipped.extend(dict(gate=item['label'],reason=interruption+' without a completed result')
                           for item in futures.values())
            say('INTERRUPTED', interruption, 'owned child cancellation requested')
        pool.shutdown(wait=True, cancel_futures=bool(interruption))
    return results, skipped, bool(interruption)
