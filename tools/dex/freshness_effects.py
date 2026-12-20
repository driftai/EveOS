"""Reviewed negative controls for two pure, self-contained DEX smoke fixtures."""
from pathlib import Path
import re
import subprocess
import tempfile

from cell_review import canonical, sha
from qualification_evidence import sensitivity_observation

# A pin covers paths and LF bytes of the fixture, module and all its dependencies.
# Re-review the effect and exact assertion together if any input changes.
CONTROLS = {
    'storage-context-logging': (
        '021232fea4648ed5d475bb69a7ab2a525904de35ee3e8e4f1223e6e1f98d93e4', (
            (31, '.toLowerCase()', '', 248, '400 scoped push/pops that change no storage prefix log nothing (got 400)'),
            (43, 'if (changed)', 'if (false)', 239, 'a genuine context change is logged (got 0)'))),
    'emergency-storage-fallback': (
        'b7bfe5fa5bb4d891bf1e041081609174adac98d4bbb3ead8eb65c65c2cbce4f0', (
            (31, 'missing && ', '', 67, 'a properly loaded StorageManager is left completely alone'),
            (32, "console.warn('Creating emergency StorageManager');", ';', 61, 'the substitution is announced'),
            (33, 'window.StorageManager =', 'window.omitted =', 57,
             'with only the native interface present the emergency implementation is installed'))),
}


def detected(code, stderr, fixture, assertion, message):
    # The logging fixture catches its exception and prints only the message.
    failure = 'ASSERT FAILED: ' + message
    if fixture == 'storage_context_logging_smoke.js':
        exact = stderr.strip() == failure
    else:
        exact = ('Error: ' + failure in stderr.splitlines() and
                 re.search(re.escape(fixture) + ':' + str(assertion) + r':\d+\)', stderr) is not None)
    return code == 1 and exact


def reviewed(name, policy, read):
    if name not in CONTROLS:
        return None
    pin, controls = CONTROLS[name]
    paths = [policy['entry'], *policy['sources'], *policy['dependencies']]
    files = {path: read(path).replace(b'\r\n', b'\n') for path in paths}
    if sha(canonical({path: sha(raw) for path, raw in files.items()})) != pin:
        return None
    return files, pin, controls


def contrasts(name, policy, inputs):
    review = reviewed(name, policy, inputs.__getitem__)
    if not review:
        return []
    files, pin, controls = review
    entry, source = policy['entry'], policy['sources'][0]
    results = []
    # No live worktree edits. The exact same isolated copy must pass before any contrast.
    with tempfile.TemporaryDirectory(prefix='dex-effect-') as folder:
        root = Path(folder)
        for path, raw in files.items():
            (root/path).parent.mkdir(parents=True, exist_ok=True)
            (root/path).write_bytes(raw)

        def run():
            return subprocess.run(['node', entry], cwd=root, capture_output=True, timeout=15,
                                  encoding='utf-8', errors='replace')

        baseline = run()
        if baseline.returncode or policy['marker'] not in baseline.stdout.splitlines():
            return []
        for line, before, after, assertion, message in controls:
            lines = files[source].decode().split('\n')
            if lines[line-1].count(before) != 1:
                continue
            lines[line-1] = lines[line-1].replace(before, after)
            (root/source).write_bytes('\n'.join(lines).encode())
            trial = run()
            failed = detected(trial.returncode, trial.stderr, Path(entry).name, assertion, message)
            result = sensitivity_observation(reference='PASS', changed='EXACT_ASSERTION_FAILURE' if failed else 'OTHER',
                                             contract_effect='VIOLATED')
            if result == 'DETECTED':
                results.append(dict(line=line, assertion=assertion, inputsSha256=pin))
    return results


def verified_effects(snap, data, policy, cell, units):
    """Only link one uniquely identified, witnessed site to the reviewed failed assertion."""
    if not data.get('contrasts') or policy['sources'] != [cell['path']]:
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
    return results
