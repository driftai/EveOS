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
import os
import re
import subprocess
from pathlib import Path, PurePosixPath

COMMAND = 'admit'
RETIREMENTS = 'tools/dex/retirements.json'
GENESIS = 'tools/dex/genesis.json'
DECISIONS = 'tools/dex/lineage_decisions.json'
CHECK = re.compile(r'(^|/)(test_[^/]+\.py|[^/]+\.test\.[cm]?js|[^/]+_smoke[^/]*\.[cm]?js)$')
HELPER = re.compile(r'(^|/)(helpers?|fixtures?)/')
ASSERT = re.compile(r'\bassert\w*|\bexpect\(|\bself\.assert|\bthrow new Error\(')
CODE_SUFFIXES = frozenset(('.py', '.js', '.mjs', '.cjs', '.ts', '.tsx'))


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


def cross_system_deletion_problems(repo, rows, retirements):
    """Block deleting a shared source cell while active consumers in OTHER subsystems stay unupdated."""
    deleted = [old for kind, old, _ in rows
               if kind == 'D' and not is_check(old) and PurePosixPath(old).suffix.lower() in CODE_SUFFIXES]
    if not deleted:
        return [], []
    from checkout_discovery import CheckoutView
    from usefulness import area
    try:
        view = CheckoutView(repo, 'HEAD')
    except Exception:
        return [], []
    deleted_set = {old for kind, old, _ in rows if kind == 'D'}
    modified_set = {new for kind, _, new in rows if kind in ('M', 'R')}
    problems, notes = [], []
    for old in deleted:
        cid = view.paths.get(old)
        if cid is None or view.rows[cid]['category'] != 'source-candidate':
            continue
        home = area(old)
        name, stem = PurePosixPath(old).name, PurePosixPath(old).stem
        active = []
        for edge in view.incoming[cid]:
            src = view.rows[edge['source']]
            cpath = src['path']
            if src['category'] != 'source-candidate' or cpath == old or area(cpath) == home:
                continue
            if cpath in deleted_set:
                continue
            if cpath in modified_set:
                staged_text = blob(repo, ':' + cpath) or ''
                if name not in staged_text and stem not in staged_text:
                    continue
            active.append(cpath)
        active = sorted(set(active))
        if not active:
            continue
        sample = ', '.join(f'{p} ({area(p)})' for p in active[:3])
        extra = f' (+{len(active) - 3} more)' if len(active) > 3 else ''
        if old in retirements:
            notes.append(f'{old} ({home}) retired with owner approval while cross-system consumers remain: {sample}{extra}')
        else:
            problems.append(f'{old} ({home}) is still consumed across subsystems by {sample}{extra}; '
                            f'update those consumers in this commit or record approval in {RETIREMENTS}')
    return problems, notes


def staged_duplicate_notes(repo, rows):
    """Fast non-blocking advisory note when staged files introduce brand-new duplicate blocks."""
    if os.environ.get('DEX_ADMIT_NO_DUP') == '1':
        return []
    targets = [new for kind, _, new in rows
               if kind in 'AMR' and PurePosixPath(new).suffix.lower() in CODE_SUFFIXES]
    if not targets or len(targets) > 30:
        return []
    staged_texts = {}
    for path in targets:
        text = blob(repo, ':' + path)
        if text and len(text) <= 65536:
            staged_texts[path] = text
    if not staged_texts:
        return []
    try:
        from analyzer_evidence import _dup_blob
        from dex_blob_cache import staged_new_duplicates
        findings = staged_new_duplicates(repo, staged_texts, _dup_blob)
    except Exception:
        return []
    if not findings:
        return []
    reviewed_pairs = set()
    try:
        raw = blob(repo, ':tools/dex/duplicate_reviews.json') or blob(repo, 'HEAD:tools/dex/duplicate_reviews.json')
        if raw:
            for item in json.loads(raw).get('reviews', ()):
                paths = list(item.get('sources') or ())
                if item.get('replacement'):
                    paths.append(item['replacement'])
                for i, a in enumerate(paths):
                    for b in paths[i + 1:]:
                        reviewed_pairs.add(tuple(sorted((a, b))))
    except Exception:
        pass
    notes = []
    for a, b, shared in findings:
        if tuple(sorted((a, b))) in reviewed_pairs:
            continue
        notes.append(f'new-duplicate: {a} <-> {b} ({shared} shared windows) — consider sharing a helper before committing')
        if len(notes) >= 4:
            break
    return notes


def review(repo, lane_check=True, cross_system_check=True, dup_check=True):
    problems, notes = [], []
    rows = staged(repo)
    if not rows:
        return problems, notes
    if any(GENESIS in (old, new) and kind in 'MDR' for kind, old, new in rows) and blob(repo, 'HEAD:' + GENESIS) is not None:
        problems.append('Genesis is sealed; editing or removing genesis.json needs a new owner-authorized generation')
    if any(DECISIONS in (old, new) for _, old, new in rows):
        problems += decision_problems(repo)
    retirements = approved_retirements(repo) if any(kind in 'DR' for kind, _, _ in rows) else {}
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
    if cross_system_check:
        cs_problems, cs_notes = cross_system_deletion_problems(repo, rows, retirements)
        problems += cs_problems
        notes += cs_notes
    if dup_check:
        notes += staged_duplicate_notes(repo, rows)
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
