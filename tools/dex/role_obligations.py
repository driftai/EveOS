"""Conservative explicit npm command registration evidence, never execution."""
import json
import re
from pathlib import PurePosixPath
from clause_evidence import require, canonical, sha

TOKEN = re.compile(r'[A-Za-z0-9_./:@=+-]+')
SCRIPT = re.compile(r'[A-Za-z0-9_.:-]+')
NODE_TEST_REPORTERS = {'--test-reporter=tap', '--test-reporter=spec', '--test-reporter=dot'}


def no_duplicates(pairs):
    obj = {}
    for k, v in pairs:
        require(k not in obj, 'Duplicate JSON key in manifest')
        obj[k] = v
    return obj


def explicit_targets(command):
    """Only simple literal && chains; complex shell syntax is unknown."""
    parts = command.split('&&')
    if any(not p.strip() or not all(TOKEN.fullmatch(t) for t in p.split()) for p in parts):
        return None
    # Unknown shell commands could change cwd (cd, source, eval); do not
    # resolve subsequent literals against an assumed root.
    if any(part.split()[0] not in ('node', 'python', 'python3', 'npm', 'npm.cmd') for part in parts):
        return None
    targets = []
    for ordinal, part in enumerate(parts):
        tokens = part.split()
        runtime = tokens[0]
        args = tokens[1:]
        if runtime not in ('node', 'python', 'python3'):
            continue
        if runtime == 'node':
            test = bool(args and args[0] == '--test')
            if test:
                args = args[1:]
                if args and args[0] in NODE_TEST_REPORTERS:
                    args = args[1:]
            if test and any(t.startswith('-') for t in args):
                continue
            candidates = args if test else args[:1]
            exts = {'.js', '.cjs', '.mjs'}
        else:
            while args and args[0] in ('-B', '-u'):
                args = args[1:]
            candidates = args[:1]
            exts = {'.py'}
        for t in candidates:
            p = PurePosixPath(t)
            if (not t.startswith('-') and not p.is_absolute() and '..' not in p.parts
                    and ':' not in t and p.suffix.lower() in exts):
                targets.append((ordinal, runtime, p.as_posix()))
    return targets


def registrations(raw, manifest, bypath):
    data = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=no_duplicates)
    scripts = data.get('scripts', {})
    require(isinstance(scripts, dict), 'Invalid npm scripts')
    output = []
    stats = dict(scripts=len(scripts), complexScripts=0, unsupportedScriptNames=0,
                 unresolvedTargets=0, explicitRegistrations=0)
    for name, command in sorted(scripts.items()):
        require(isinstance(command, str), 'Invalid npm command')
        if not SCRIPT.fullmatch(name):
            stats['unsupportedScriptNames'] += 1
            continue
        targets = explicit_targets(command)
        if targets is None:
            stats['complexScripts'] += 1
            continue
        for ordinal, runtime, path in targets:
            target = bypath.get(path)
            if not target or target['mode'] not in ('100644', '100755'):
                stats['unresolvedTargets'] += 1
                continue
            record = dict(kind='EXPLICIT_NPM_REGISTRATION', manifestId=manifest['id'],
                          manifestRevision=manifest['revision'], script=name, ordinal=ordinal,
                          runtime=runtime, targetId=target['id'], targetRevision=target['revision'])
            record['fingerprint'] = sha(canonical(record))
            output.append(record)
    unique = {r['fingerprint']: r for r in output}
    stats['explicitRegistrations'] = len(unique)
    return sorted(unique.values(), key=lambda r: r['fingerprint']), stats
