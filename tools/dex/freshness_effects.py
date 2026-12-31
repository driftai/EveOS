"""Reviewed negative controls for pure, self-contained DEX smoke fixtures."""
from pathlib import Path
import os
import re
import subprocess
import sys
import tempfile

from cell_review import canonical, sha
from qualification_evidence import sensitivity_observation

# A pin covers paths and LF bytes of the fixture, module and all its dependencies.
# Re-review the effect and exact assertion together if any input changes.
CONTROLS = {
    'matrix-workshop-canvas': (
        '0c637847e6ceea8caaa463d9d676d8e61f8cd13f70e9d1576f9e2c56d754f6d9', (
            (None, 'ctx.drawImage(previousRain,', 'void (previousRain,', None,
             'Matrix resize lost overlapping rain pixels'),)),

    'audioflix-persistence': (
        '5aa0471abecfc6af510b23d85688f30aa68faf0e00b2b6ee3d742075bb03ae98', (
            (None, 'window.clearTimeout(coreTimer);', 'void coreTimer;', None,
             'activity must postpone core persistence until the next idle deadline'),)),
    'audioflix-state-recovery': (
        '60be95eb57ae79ea038297f38cfcf7913ab1bc73d197d85ab5aa6fc3e74a279d', (
            (45, 'localStorage.setItem(slot, raw);', ';', 63,
             'a quarantine copy actually exists, rather than merely being reported'),
            (47, 'return slot;', 'return null;', 62, 'the raw text is copied aside'),
            (63, 'damaged: true', 'damaged: false', 60,
             'unreadable data reports as damaged rather than as an empty library'),
            (407, 'localStorage.setItem(key, JSON.stringify(state));', ';', 85, 'and empties the library'),
            (412, 'written: true', 'written: false', 84, 'an explicit clear is honoured'),
            (415, 'written: false', 'written: true', 180, 'a failed write reports failure rather than claiming success'))),
    'storage-context-logging': (
        '9506080929e8da89189fb56a12c642b922e9cf78f34d0ec626a89ff1adccc2ed', (
            (31, '.toLowerCase()', '', 248, '400 scoped push/pops that change no storage prefix log nothing (got 400)'),
            (43, 'if (changed)', 'if (false)', 239, 'a genuine context change is logged (got 0)'))),
    'emergency-storage-fallback': (
        'b7bfe5fa5bb4d891bf1e041081609174adac98d4bbb3ead8eb65c65c2cbce4f0', (
            (31, 'missing && ', '', 67, 'a properly loaded StorageManager is left completely alone'),
            (32, "console.warn('Creating emergency StorageManager');", ';', 61, 'the substitution is announced'),
            (33, 'window.StorageManager =', 'window.omitted =', 57,
             'with only the native interface present the emergency implementation is installed'))),
}


def detected(code, stderr, fixture, assertion, message, *, browser=False):
    # The logging fixture catches its exception and prints only the message.
    failure = message if browser else 'ASSERT FAILED: ' + message
    if fixture == 'storage_context_logging_smoke.js':
        exact = stderr.strip() == failure
    else:
        lines = stderr.splitlines()
        location = r'(?:^|[/\\( ])' + re.escape(fixture) + ':' + str(assertion) + r':\d+\)?$'
        exact = any(error == 'Error: ' + failure and frame.lstrip().startswith('at ') and (
            re.search(location, frame) or
            (frame.lstrip().startswith('at assert (') and fixture + ':' in frame
             and caller.lstrip().startswith('at ') and re.search(location, caller)))
            for error, frame, caller in zip(lines, lines[1:], lines[2:] + ['']))
    return code == 1 and exact


def detected_python(code, stderr, fixture, assertion, message):
    # Reject a matching message from another frame or a different fixture.
    lines = stderr.rstrip().splitlines()
    if code != 1 or not lines or lines[-1] != 'AssertionError: ' + message:
        return False
    frames = re.findall(r'^  File "([^"]+)", line (\d+), in .+$', stderr, re.M)
    return bool(frames and Path(frames[-1][0]) == fixture and int(frames[-1][1]) == assertion)


def effect_source(policy):
    source = policy.get('effectSource')
    if source in policy['sources']:
        return source
    return policy['sources'][0] if len(policy['sources']) == 1 else None


def fingerprint(policy, files):
    bindings = {path: sha(raw) for path, raw in files.items()}
    return sha(canonical(dict(policy=policy, files=bindings) if policy.get('effectKind') or policy['collector'] == 'browser' else bindings))


def unique_line(raw, anchor):
    lines = [line for line, text in enumerate(raw.decode('utf-8').splitlines(), 1)
             for _ in range(text.count(anchor))]
    return lines[0] if len(lines) == 1 else None


def reviewed(name, policy, read):
    if name not in CONTROLS:
        return None
    pin, controls = CONTROLS[name]
    paths = [policy['entry'], *policy['sources'], *policy['dependencies']]
    files = {path: read(path).replace(b'\r\n', b'\n') for path in paths}
    if fingerprint(policy, files) != pin:
        return None
    source = effect_source(policy)
    resolved = []
    for line, before, after, assertion, message in controls:
        line = line or (unique_line(files[source], before) if source else None)
        assertion = assertion or unique_line(files[policy['entry']], message)
        if line and assertion:
            resolved.append((line, before, after, assertion, message))
    return files, pin, resolved


def contrasts(name, policy, inputs):
    review = reviewed(name, policy, inputs.__getitem__)
    if not review:
        return []
    files, pin, controls = review
    entry, source = policy['entry'], effect_source(policy)
    collector = policy['collector']
    browser = collector == 'browser'
    if not source or collector not in {'browser', 'node', 'python'}:
        return []
    env = dict(os.environ)
    env.pop('EVEOS_DEX_CAPTURE_DIR', None)
    if browser:
        # The isolated copy lives outside the checkout's Node resolution tree.
        env['NODE_PATH'] = str(Path(__file__).resolve().parents[2] / 'node_modules')
    results = []
    # No live worktree edits. The exact same isolated copy must pass before any contrast.
    with tempfile.TemporaryDirectory(prefix='dex-effect-') as folder:
        root = Path(folder)
        for path, raw in files.items():
            (root/path).parent.mkdir(parents=True, exist_ok=True)
            (root/path).write_bytes(raw)

        def run():
            command = ([sys.executable, '-E', '-B', entry] if collector == 'python'
                       else ['node', entry, *policy.get('browserArgs', ())])
            return subprocess.run(command, cwd=root, env=env,
                                  capture_output=True, timeout=45 if browser else 15,
                                  encoding='utf-8', errors='replace')

        baseline = run()
        lines = baseline.stdout.splitlines()
        markers = {line.split()[0] for line in lines if line.split()}
        if baseline.returncode or policy['marker'] not in markers:
            return []
        for line, before, after, assertion, message in controls:
            lines = files[source].decode().split('\n')
            if lines[line-1].count(before) != 1:
                continue
            lines[line-1] = lines[line-1].replace(before, after)
            (root/source).write_bytes('\n'.join(lines).encode())
            trial = run()
            if collector == 'python':
                failed = detected_python(trial.returncode, trial.stderr, root / entry, assertion, message)
            else:
                failed = detected(trial.returncode, trial.stderr, Path(entry).name, assertion, message, browser=browser)
            result = sensitivity_observation(reference='PASS', changed='EXACT_ASSERTION_FAILURE' if failed else 'OTHER',
                                             contract_effect='VIOLATED')
            if result == 'DETECTED':
                results.append(dict(line=line, assertion=assertion, inputsSha256=pin))
    return results


def verified_effects(snap, data, policy, cell, units):
    """Only link one uniquely identified, witnessed site to the reviewed failed assertion."""
    if not data.get('contrasts') or effect_source(policy) != cell['path']:
        return {}
    if policy.get('statementPoints') and data.get('environment', {}).get('statementPoints') is not True:
        return {}
    name = data['fixture']
    review = reviewed(name, policy, lambda path: snap.text[path].encode())
    if not review:
        return {}
    _, pin, controls = review
    results = {}
    for line, _, _, assertion, message in controls:
        candidates = [u['ordinal'] for u in units if u['line'] == line]
        proof = dict(line=line, assertion=assertion, inputsSha256=pin)
        if len(candidates) == 1 and proof in data['contrasts']:
            results[candidates[0]] = dict(proof, fixture=name, test=policy['entry'], expectedFailure=message)
            results[candidates[0]]['kind'] = (
                'NECESSARY_FOR_TESTED_BEHAVIOR' if policy.get('effectKind') == 'NECESSARY_FOR_TESTED_BEHAVIOR'
                else 'VERIFIED_BEHAVIORAL_CONTRIBUTION')
    return results
