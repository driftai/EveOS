"""Read immutable Git objects and bind installed evaluator source to exact blobs."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Entry:
    path: str
    mode: str
    kind: str
    oid: str
    size: int | None


def git(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith('GIT_')}
    env.update(GIT_OPTIONAL_LOCKS='0', GIT_NO_REPLACE_OBJECTS='1')
    return subprocess.check_output(['git', '-C', str(root), *args], env=env)


def snapshot(root, ref='HEAD', *, with_parents=False):
    # Git show can accept a revision set with one result. Optimize only plain single-reference syntax.
    if '..' not in ref and re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_./-]*(?:[~^][0-9]*)*',ref):
        fmt = '--format=format:%H%x00%T' + ('%x00%P' if with_parents else '')
        fields = git(root, 'show', '-s', '--no-show-signature', '--no-notes', '--no-color',
                     fmt, '--end-of-options', ref + '^{commit}', '--').decode('ascii').split('\0')
    else:
        resolved=git(root,'rev-parse','--verify','--end-of-options',ref+'^{commit}').decode('ascii').strip()
        fields=[resolved,git(root,'rev-parse',resolved+'^{tree}').decode('ascii').strip()]
        if with_parents:
            fields.append(git(root,'show','-s','--format=%P',resolved).decode('ascii').strip())
    oid = r'[0-9a-f]{40}(?:[0-9a-f]{24})?'
    if len(fields)!=(3 if with_parents else 2) or not all(re.fullmatch(oid, field) for field in fields[:2]):
        raise ValueError('Invalid commit or tree object')
    commit,tree=fields[:2]
    parents=fields[2].split() if with_parents else None
    if parents is not None and not all(re.fullmatch(oid,parent) for parent in parents):
        raise ValueError('Invalid commit parent object')
    rows = []
    for line in git(root, 'ls-tree', '-r', '-z', '-l', commit).split(b'\0'):
        if not line:
            continue
        head, name = line.split(b'\t', 1)
        mode, kind, oid, size = head.decode('ascii').split()
        path = name.decode('utf-8', errors='strict')
        rows.append(Entry(path, mode, kind, oid, None if size == '-' else int(size)))
    if len({x.path for x in rows}) != len(rows):
        raise ValueError('Duplicate snapshot path')
    result = commit, tree, sorted(rows, key=lambda e: e.path)
    return (*result, parents) if with_parents else result


def blob_prefixes(root, entries, limit=1024*1024, *, physical_lines=False, prefix_lines=32):
    """Stream eligible objects once. A None prefix limit retains all lines of the bounded blobs."""
    def prefix(entry, data):
        if b'\0' in data:
            return None, None
        try:
            text = data.decode('utf-8-sig')
        except UnicodeDecodeError:
            return None, None
        lines = text.splitlines()
        count = data.count(b'\n') + int(bool(data) and not data.endswith(b'\n')) if physical_lines else len(lines)
        return lines[:prefix_lines], count
    return batch_blobs(root, entries, limit, prefix)


def span_digest(lines, start, end):
    import hashlib
    if type(start) is not int or type(end) is not int or not 1 <= start <= end <= len(lines):
        raise ValueError('Review span lies outside the exact source')
    return hashlib.sha256(b''.join(lines[start-1:end])).hexdigest()


def review_spans(root, resolve_entry, examples):
    """Read each displayed Git blob once. Retain only the requested source hashes."""
    requests = {}
    selected = {}
    for item in examples:
        site = item['reportedSite']
        if not site:
            continue
        entry = resolve_entry(item)
        if (entry.kind != 'blob' or entry.oid != item['revision'] or site['cell'] != item['id']
                or entry.size is None or entry.size > 1024*1024):
            raise ValueError('Invalid review source binding or size')
        selected[entry.oid] = entry
        start = site['line']
        requests.setdefault(entry.oid, []).append((start, site.get('endLine', start), item))

    def bind(entry, data):
        lines = data.splitlines(keepends=True)
        for start, end, item in requests[entry.oid]:
            item['spanSha256'] = span_digest(lines, start, end)
    if selected:
        batch_blobs(root, selected.values(), 1024*1024, bind)


def batch_blobs(root, entries, limit, transform):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith('GIT_')}
    env.update(GIT_OPTIONAL_LOCKS='0', GIT_NO_REPLACE_OBJECTS='1')
    result = {}
    with subprocess.Popen(['git', '-C', str(root), 'cat-file', '--batch'], env=env,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        try:
            for entry in entries:
                if entry.oid in result or entry.kind != 'blob' or entry.size is None or entry.size > limit:
                    continue
                proc.stdin.write(entry.oid.encode('ascii') + b'\n')
                proc.stdin.flush()
                header = proc.stdout.readline().decode('ascii').split()
                if header != [entry.oid, 'blob', str(entry.size)]:
                    raise ValueError('Git object header mismatch')
                data = proc.stdout.read(entry.size)
                if len(data) != entry.size or proc.stdout.read(1) != b'\n':
                    raise ValueError('Truncated Git object')
                result[entry.oid] = transform(entry, data)
            proc.stdin.close()
            if proc.wait() != 0:
                raise ValueError('git cat-file failed')
        except BaseException:
            proc.kill()
            raise
    return result


class PopulationEvaluatorUnavailable(ValueError):
    """The requested evaluator is not available as the exact local source."""


def _evaluator_bytes(data):
    return data.replace(b'\r\n', b'\n')


def _bound_evaluator(name, committed):
    path = Path(__file__).resolve().parents[2]/name
    try:
        actual = path.read_bytes()
    except FileNotFoundError as error:
        raise PopulationEvaluatorUnavailable('Local population evaluator missing: '+name) from error
    if _evaluator_bytes(actual) != committed:
        raise PopulationEvaluatorUnavailable('Population evaluator differs from the committed tree: '+name)
    return path


def require_evaluator(repo, exact, name):
    obj = exact.get(name)
    if not obj or obj['mode'] != '100644':
        raise PopulationEvaluatorUnavailable('Population evaluator missing: '+name)
    return _bound_evaluator(name, _evaluator_bytes(git(repo, 'cat-file', 'blob', obj['oid'])))


def require_evaluators(repo, entries, names):
    """Batch immutable bytes once while still validating every local owner path."""
    by_path={entry.path:entry for entry in entries}
    selected=[]
    for name in names:
        entry = by_path.get(name)
        if entry is None or entry.mode!='100644' or entry.kind!='blob' or entry.size is None:
            raise PopulationEvaluatorUnavailable('Population evaluator missing: '+name)
        selected.append(entry)
    if not selected:
        return ()
    if sum({entry.oid:entry.size for entry in selected}.values()) > 8*1024*1024:
        exact={entry.path:dict(mode=entry.mode,oid=entry.oid) for entry in selected}
        return tuple(require_evaluator(repo,exact,entry.path) for entry in selected)
    committed = batch_blobs(repo,selected,max(entry.size for entry in selected),
                            lambda _entry, data: _evaluator_bytes(data))
    return tuple(_bound_evaluator(entry.path,committed[entry.oid]) for entry in selected)
