"""Affected CLI preflight and optional local NovaWatch coordination. Never authorizes a send."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
import uuid

from eveos_qualification_owned_reports import named_command_evidence


def native_git_path():
    """Avoid Git for Windows' extra cmd/git.exe process for each native history lookup."""
    if os.name != 'nt' or os.environ.get('GIT_EXEC_PATH'):
        return None
    try:
        launcher = Path(shutil.which('git') or '').resolve(strict=True)
        if Path(os.environ.get('GIT_PYTHON_GIT_EXECUTABLE') or launcher) != launcher:
            return None
        if launcher.name.lower() != 'git.exe' or launcher.parent.name.lower() != 'cmd':
            return None
        install = launcher.parent.parent
        core = install/'mingw64/libexec/git-core'
        binary = core/'git.exe'
        target = install/'mingw64/bin/git.exe'
        if any(p.resolve(strict=True) != p for p in (target, binary)):
            return None
        parts = os.environ['PATH'].split(os.pathsep)
        index = next(i for i, item in enumerate(parts) if Path(item) == launcher.parent)
        parts.insert(index, str(core))
        path = os.pathsep.join(parts)
        if Path(shutil.which('git', path=path) or '') != binary:
            return None
        def probe(exe, *args):
            return subprocess.check_output([str(exe), *args], stderr=subprocess.DEVNULL, timeout=5)
        if Path(os.fsdecode(probe(launcher, '--exec-path')).strip()) != core:
            return None
        if not os.path.samefile(binary, target) and binary.read_bytes() != target.read_bytes():
            return None
        for args in [('version', '--build-options'), ('var', '-l'), ('--exec-path',)]:
            if probe(launcher, *args) != probe(binary, *args):
                return None
        return path
    except (KeyError, OSError, ValueError, StopIteration, RuntimeError, subprocess.SubprocessError):
        return None


def dex_git_runner(runner, spec, evidence, **options):
    if spec['label'] == 'dex-contracts' and 'observeEnvironment' not in spec:
        path = native_git_path()
        if path:
            spec = {**spec, 'observeEnvironment': {'PATH': path}}
    return runner(spec, evidence, **options)


def preflight(gates):
    root = Path(__file__).resolve().parents[2]
    # Only return the interpreter bindings. Environment values unrelated to the
    # child path may contain private data and must never land in a report.
    probe = """
const {environmentForPython}=require('./tools/setup/python_runtime.cjs');
const env=environmentForPython(process.argv[1]);
const key=Object.keys(env).find(k=>k.toLowerCase()==='path');
if(process.argv[2]==='browser'){
  const binary=require('playwright').chromium.executablePath();
  if(!require('node:fs').existsSync(binary))throw Error('Missing Playwright Chromium. Check PLAYWRIGHT_BROWSERS_PATH.');
}
process.stdout.write(JSON.stringify({[key]:env[key],PYTHON:env.PYTHON,EVEOS_PYTHON:env.EVEOS_PYTHON}));
"""
    try:
        browser = any(g['label'] in ('dex-contracts', 'deep') for g in gates)
        bindings = subprocess.check_output(['node', '-e', probe, sys.executable, 'browser' if browser else ''],
                                           cwd=root, timeout=10)
        os.environ.update(json.loads(bindings), PYTHONUTF8='1')
        # npm prepends node_modules/.bin. Verify the actual command through npm,
        # including shadowing which shutil.which in the parent cannot see.
        call = 'python -B -c "import sys,json;print(json.dumps([sys.executable,sys.flags.utf8_mode]))"'
        output = subprocess.check_output(['npm.cmd' if os.name == 'nt' else 'npm',
                                          'exec', '--offline', '--call', call], cwd=root, env=os.environ, timeout=15)
        path, utf8 = json.loads(output)
        if Path(path).absolute() != Path(sys.executable).absolute() or utf8 != 1:
            raise ValueError('npm resolved a different Python runtime or UTF-8 mode')
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        raise ValueError('Cannot verify Node/npm child Python runtime') from exc
    for gate in gates:
        if gate['label'] != 'dex-contracts':
            continue
        if not os.environ.get('DEX_TEST_PARSER'):
            configured = subprocess.check_output(
                ['git', 'config', '--local', '--default', '', '--get', 'eveos.dexFlowParser'],
                cwd=root, timeout=10, text=True).strip()
            if configured:
                os.environ['DEX_TEST_PARSER'] = configured
        issue, _ = named_command_evidence(root, gate['label'], gate['argv'], os.environ)
        if issue:
            raise ValueError(issue)
        # A historical review is never a current negative control. Give the
        # operator the mismatch before the first long gate without repinning.
        sys.path.insert(0, str(root/'tools/dex'))
        try:
            from freshness_effects import CONTROLS, reviewed
            from qualification_capture import CATALOG
            policies = json.loads((root/CATALOG).read_bytes())['fixtures']
            stale = [name for name in CONTROLS if name not in policies or
                     not reviewed(name, policies[name], lambda path: (root/path).read_bytes())]
            if stale:
                print('DEX review inputs differ, no current control credit for ' + ', '.join(stale),
                      file=sys.stderr, flush=True)
        finally:
            sys.path.pop(0)


def _write(target, record):
    temp = target.with_name(f'{target.name}.{uuid.uuid4()}.tmp')
    try:
        with temp.open('x', encoding='utf-8') as stream:
            json.dump(record, stream)
            stream.flush()
            os.fsync(stream.fileno())
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)


@contextmanager
def registration(root, evidence, material):
    """Only a terminal explicitly scoped to this worktree participates."""
    approved = os.environ.get('EVEOS_NOVAWATCH_WORKTREE')
    if not approved:
        yield
        return
    if not Path(approved).is_absolute() or Path(approved).resolve(strict=True) != root:
        raise ValueError('NovaWatch worktree does not match the approved checkout')
    directory = os.environ.get('NOVAWATCH_DATA_DIR')
    if directory:
        directory = Path(directory).absolute()
    else:
        common = subprocess.check_output(['git', 'rev-parse', '--path-format=absolute', '--git-common-dir'],
                                         cwd=root, text=True, timeout=10).strip()
        directory = Path(common).parent/'data/runtime/novawatch'
    directory.mkdir(parents=True, exist_ok=True)
    report = evidence/'report.json'
    expected = root/'data/runtime/smoke-results/timed-qualification'
    if (directory.resolve(strict=True) != directory or evidence.resolve(strict=True) != evidence
            or evidence.parent != expected or not evidence.name.startswith('affected-')):
        raise ValueError('Invalid NovaWatch qualification location')
    target = directory/'qualification-wait.json'
    receipt = directory/'qualification-wait.receipt.json'
    claim = directory/'qualification-wait.claim'
    now = time.time_ns()//1_000_000
    record = dict(version=2, id=str(uuid.uuid4()), pid=os.getpid(), registeredAt=now, deadline=now+7200000,
                  worktree=str(root), head=material['head'], tree=material['tree'],
                  report=report.relative_to(root).as_posix(), state='running',
                  next='Reconcile this run with Current-Mission.txt before continuing. Preserve all owner holds.')
    # Refuse concurrent backup launches, including the terminal-to-receipt interval.
    try:
        claim.touch(exist_ok=False)
    except FileExistsError:
        raise ValueError('NovaWatch registration already in progress. Reconcile the active owner.') from None
    try:
        if target.exists():
            if (target.is_symlink() or not target.is_file() or target.stat().st_size > 4096
                    or not receipt.is_file() or receipt.is_symlink() or receipt.stat().st_size > 1024
                    or json.loads(target.read_bytes()).get('id') != json.loads(receipt.read_bytes()).get('id')):
                raise ValueError('NovaWatch has an unsettled qualification. Reconcile its exact report before retrying.')
            prior = json.loads(target.read_bytes())
            if prior.get('state') == 'running':
                # Acknowledging a stall does not prove the old executor exited.
                alive = 'try{process.kill(Number(process.argv[1]),0)}catch(e){if(e.code==="ESRCH")process.exit(1)}'
                probe = subprocess.run(['node', '-e', alive, str(prior['pid'])], timeout=10)
                if probe.returncode != 1:
                    raise ValueError('Previous NovaWatch executor still present. Reconcile before retrying.')
        _write(target, record)
    finally:
        claim.unlink(missing_ok=True)
    stop = threading.Event()

    def pulse():
        while not stop.wait(15):
            try:
                if json.loads(target.read_bytes())['id'] != record['id']:
                    return
                target.touch(exist_ok=True)
            except (OSError, KeyError, ValueError):
                return
    thread = threading.Thread(target=pulse, daemon=True)
    thread.start()
    # Child tests may run their own isolated runner fixtures. Only this CLI
    # invocation owns the monitor registration.
    os.environ.pop('EVEOS_NOVAWATCH_WORKTREE', None)
    try:
        yield
    finally:
        os.environ['EVEOS_NOVAWATCH_WORKTREE'] = approved
        stop.set()
        thread.join()
        if json.loads(target.read_bytes())['id'] == record['id']:
            record['state'] = 'exited'
            if report.is_file() and not report.is_symlink() and report.stat().st_size <= 2*1024*1024:
                record['reportSha256'] = hashlib.sha256(report.read_bytes()).hexdigest()
            _write(target, record)
