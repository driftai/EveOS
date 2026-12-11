"""Read only immutable Git objects. No worktree contents or ignored data."""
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


def snapshot(root, ref='HEAD'):
    # Git show can accept a revision set with one result. Optimize only plain single-reference syntax.
    if '..' not in ref and re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_./-]*(?:[~^][0-9]*)*',ref):
        fields = git(root, 'show', '-s', '--no-show-signature', '--no-notes', '--no-color',
                     '--format=format:%H%x00%T', '--end-of-options', ref + '^{commit}', '--').decode('ascii').split('\0')
    else:
        resolved=git(root,'rev-parse','--verify','--end-of-options',ref+'^{commit}').decode('ascii').strip()
        fields=[resolved,git(root,'rev-parse',resolved+'^{tree}').decode('ascii').strip()]
    if len(fields)!=2 or not all(re.fullmatch(r'[0-9a-f]{40}(?:[0-9a-f]{24})?', field) for field in fields):
        raise ValueError('Invalid commit or tree object')
    commit,tree = fields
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
    return commit, tree, sorted(rows, key=lambda e: e.path)


def blob_prefixes(root, entries, limit=1024*1024, *, physical_lines=False, prefix_lines=32):
    """Stream eligible objects once. A None prefix limit retains all lines of the bounded blobs."""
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
                if b'\0' in data:
                    result[entry.oid] = (None, None)
                    continue
                try:
                    text = data.decode('utf-8-sig')
                except UnicodeDecodeError:
                    result[entry.oid] = (None, None)
                    continue
                lines = text.splitlines()
                count = data.count(b'\n') + int(bool(data) and not data.endswith(b'\n')) if physical_lines else len(lines)
                result[entry.oid] = (lines[:prefix_lines], count)
            proc.stdin.close()
            if proc.wait() != 0:
                raise ValueError('git cat-file failed')
        except BaseException:
            proc.kill()
            raise
    return result
