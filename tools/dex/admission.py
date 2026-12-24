"""Mandatory admission: the commit-time rules that keep issued identities and Test Vitality honest.

Runs from the pre-commit hook over the staged index only. Identities need no step here, because a
staged cell's ID follows from the commit that adds it (living_identity.py). What admission blocks:

  * a sealed Genesis being edited or removed (a new baseline needs a new owner decision),
  * lineage decisions that are malformed or name commits this history does not contain,
  * a check (test or smoke) deleted without an owner-approved entry in retirements.json,
  * a new check that no lane runs, since an unrun check rots and inflates Test Vitality.

A check that loses assertions is reported but not blocked: rewrites legitimately move them.
"""
import json
import re
import subprocess
from pathlib import Path

COMMAND = 'admit'
RETIREMENTS = 'tools/dex/retirements.json'
GENESIS = 'tools/dex/genesis.json'
DECISIONS = 'tools/dex/lineage_decisions.json'
CHECK = re.compile(r'(^|/)(test_[^/]+\.py|[^/]+\.test\.[cm]?js|[^/]+_smoke[^/]*\.[cm]?js)$')
HELPER = re.compile(r'(^|/)(helpers?|fixtures?)/')
ASSERT = re.compile(r'\bassert\w*|\bexpect\(|\bself\.assert|\bthrow new Error\(')


def run(repo, *args):
    return subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True)


def staged(repo):
    out = run(repo, '-c', 'core.quotepath=off', 'diff', '--cached', '--name-status', '-M').stdout
    rows = []
    for line in out.splitlines():
        parts = line.split('\t')
        rows.append((parts[0][0], parts[1], parts[-1]))
    return rows


def blob(repo, spec):
    out = run(repo, 'show', spec)
    return out.stdout if out.returncode == 0 else None


def is_check(path):
    return bool(CHECK.search(path)) and not HELPER.search(path)


def approved_retirements(repo):
    raw = blob(repo, ':' + RETIREMENTS)
    if raw is None:
        return {}
    data = json.loads(raw)
    if data.get('schema') != 'eveos.dex.retirements.v1':
        raise ValueError('Unsupported retirements schema')
    entries = {}
    for entry in data.get('retired', []):
        if not all(isinstance(entry.get(k), str) and entry[k] for k in ('path', 'approvedBy', 'approvedAt', 'reason')):
            raise ValueError('Each retirement needs path, approvedBy, approvedAt and reason')
        entries[entry['path']] = entry
    return entries


def decision_problems(repo):
    raw = blob(repo, ':' + DECISIONS)
    if raw is None:
        return []
    data = json.loads(raw)
    if data.get('schema') != 'eveos.dex.lineage-decisions.v1':
        return ['lineage_decisions.json has an unsupported schema']
    problems = []
    for kind, keys in (('continues', ('commit', 'path', 'from', 'reason')), ('derivedFrom', ('commit', 'path', 'parents', 'reason'))):
        for d in data.get(kind, []):
            if not all(d.get(k) for k in keys):
                problems.append(f'{kind} decision for {d.get("path")} needs {", ".join(keys)}')
            elif run(repo, 'cat-file', '-e', d['commit'] + '^{commit}').returncode:
                problems.append(f'{kind} decision for {d["path"]} names unknown commit {d["commit"][:12]}')
    return problems


def unlaned(repo, paths):
    """New checks with no lane evidence, read from a throwaway commit of the staged index."""
    if not paths:
        return []
    from analyzer_lanes import lane_coverage
    from freshness import Snapshot
    tree = run(repo, 'write-tree').stdout.strip()
    commit = run(repo, 'commit-tree', tree, '-p', 'HEAD', '-m', 'dex admission preview').stdout.strip()
    covered = lane_coverage(Snapshot(str(repo), commit))[0]
    return [p for p in paths if not covered.get(p)]


def review(repo, lane_check=True):
    problems, notes = [], []
    rows = staged(repo)
    if blob(repo, 'HEAD:' + GENESIS) is not None and any(GENESIS in (old, new) and kind in 'MDR' for kind, old, new in rows):
        problems.append('Genesis is sealed; editing or removing genesis.json needs a new owner-authorized generation')
    problems += decision_problems(repo)
    retirements = approved_retirements(repo)
    added = []
    for kind, old, new in rows:
        if kind == 'D' and is_check(old) and old not in retirements:
            problems.append(f'{old} is a check; deleting it needs an owner-approved entry in {RETIREMENTS}')
        if kind == 'R' and is_check(old) and not is_check(new) and old not in retirements:
            problems.append(f'{old} stops being a check; that is a retirement and needs {RETIREMENTS}')
        if kind in 'AR' and is_check(new) and not (kind == 'R' and is_check(old)):
            added.append(new)
        if kind == 'M' and is_check(new):
            before, after = blob(repo, 'HEAD:' + new) or '', blob(repo, ':' + new) or ''
            lost = len(ASSERT.findall(before)) - len(ASSERT.findall(after))
            if lost > 0:
                notes.append(f'{new} has {lost} fewer assertions; make sure no contract lost its guard')
    if lane_check:
        for path in unlaned(repo, added):
            problems.append(f'{path} is a new check no lane runs; add it to a lane (a package.json check chain or a discovered test directory)')
    return problems, notes


def arguments(sub):
    cmd = sub.add_parser(COMMAND, help='Mandatory admission of the staged index (run by pre-commit)')
    cmd.add_argument('--repo', type=Path, default=Path.cwd())
    cmd.add_argument('--no-lanes', action='store_true', help='Skip the new-check lane lookup')


def cli(args):
    problems, notes = review(args.repo, not args.no_lanes)
    for note in notes:
        print('DEX_ADMIT_NOTE', note)
    for problem in problems:
        print('DEX_ADMIT_BLOCKED', problem)
    print('DEX_ADMIT_OK' if not problems else 'DEX_ADMIT_FAILED', len(problems))
    raise SystemExit(1 if problems else 0)
