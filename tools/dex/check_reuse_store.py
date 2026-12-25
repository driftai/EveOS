"""Atomic reusable-footprint publication across cooperating processes."""
from contextlib import contextmanager
from functools import lru_cache
import importlib.util
import hashlib
import json
import os
import re
import stat
from pathlib import Path
import threading
import time
import uuid

STORE = Path('data/runtime/dex-observations/footprints.json')
SCHEMA = 'eveos.dex.check-footprints.v1'
CASE_SCHEMA = 'eveos.dex.check-case-shard.v1'
_WRITE_LOCK = threading.RLock()
LOCK_TIMEOUT = 60
_PROCESS_POISON = set()


@lru_cache(maxsize=1)
def shared_root_lock():
    # Load the existing side-effect-free owner directly. Importing the
    # server_modules package would bootstrap and change the environment.
    path = Path(__file__).resolve().parents[2] / 'server_modules/eve_state_store_transaction.py'
    spec = importlib.util.spec_from_file_location('_dex_footprint_lock_owner', path)
    if spec is None or spec.loader is None:
        raise RuntimeError('Shared footprint lock unavailable')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.root_lock


def new_generation():
    return uuid.uuid4().hex


def row_generation(row):
    return row is not None, (row or {}).get('generation')


class DeferredInvalidation(RuntimeError):
    pass


class InvalidationPersistenceUnavailable(RuntimeError):
    pass


def invalidation_diagnostic(error):
    if isinstance(error, (DeferredInvalidation, InvalidationPersistenceUnavailable)):
        return str(error)
    return type(error).__name__


def command_digest(command):
    # Identical to the existing footprint key, never the raw command in a marker name.
    return hashlib.sha256(command.encode('utf-8', 'surrogatepass')).hexdigest()


def marker_directory(target):
    return target.with_name('.footprints.invalidations')


def ordinary_marker_path(path, *, directory=False):
    info = path.lstat()
    valid = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    if not valid or getattr(info, 'st_file_attributes', 0) & 0x400:
        raise ValueError('Invalid cache invalidation marker path')


def pending_markers(target):
    directory = marker_directory(target)
    if directory.resolve() != directory:
        raise ValueError('Redirected cache invalidation directory')
    try:
        ordinary_marker_path(directory, directory=True)
    except FileNotFoundError:
        return []
    markers = []
    for path in directory.iterdir():
        match = re.fullmatch(r'([a-f0-9]{64})\.([a-f0-9]{32})', path.name)
        if match is None:
            raise ValueError('Invalid cache invalidation marker name')
        ordinary_marker_path(path)
        markers.append((match[1], path))
    return markers


def poisoned(root, command):
    target, digest = Path(root).resolve() / STORE, command_digest(command)
    with _WRITE_LOCK:
        if any(path == target and key == digest for path, key, _ in _PROCESS_POISON):
            return True
    try:
        return any(key == digest for key, _ in pending_markers(target))
    except (OSError, ValueError, RuntimeError):
        return True  # Unreadable marker state is not an assurance of absence.


def defer_invalidation(root, command, error):
    target, digest, event = Path(root).resolve() / STORE, command_digest(command), new_generation()
    directory = marker_directory(target)
    try:
        if directory.resolve() != directory:
            raise ValueError('Redirected cache invalidation directory')
        directory.mkdir(parents=True, exist_ok=True)
        ordinary_marker_path(directory, directory=True)
        fd = os.open(directory / (digest + '.' + event), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
    except (OSError, ValueError, RuntimeError):
        # If even an exceptional negative marker cannot be persisted, this
        # process can still refuse reuse. No durable guarantee is possible.
        with _WRITE_LOCK:
            _PROCESS_POISON.add((target, digest, event))
        raise InvalidationPersistenceUnavailable(
            'durable invalidation unavailable; fresh qualification required after storage recovery') from error
    raise DeferredInvalidation('authoritative invalidation deferred; pending marker blocks reuse') from error


def cases_directory(target):
    return target.with_name('footprints-cases')


def shard_path(target, command):
    return cases_directory(target) / (command_digest(command) + '.json')


def _read_shard(path):
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data, dict) or data.get('schema') != CASE_SCHEMA:
            return {}
        shared = data.get('shared') or {}
        raw_cases = data.get('cases') or {}
        if not isinstance(shared, dict) or not isinstance(raw_cases, dict):
            return {}
        out = {}
        for key, row in raw_cases.items():
            if isinstance(row, dict):
                files = dict(shared)
                files.update(row.get('files') or {})
                out[key] = {**row, 'files': files}
        return out
    except (OSError, ValueError):
        return {}


def _write_shard(target, command, rows):
    directory = cases_directory(target)
    directory.mkdir(parents=True, exist_ok=True)
    path = shard_path(target, command)
    shared = {}
    items = list(rows.items())
    if len(items) >= 2:
        first_files = items[0][1].get('files') or {}
        for fpath, meta in first_files.items():
            if all((r.get('files') or {}).get(fpath) == meta for _, r in items[1:]):
                shared[fpath] = meta
    compact = {k: ({**r, 'files': {p: v for p, v in (r.get('files') or {}).items() if p not in shared}}
                   if shared else r) for k, r in items}
    write(path, dict(schema=CASE_SCHEMA, command=command, shared=shared, cases=compact))


def load_cases(root, command):
    target = Path(root) / STORE
    with _WRITE_LOCK:
        found = _read_shard(shard_path(target, command))
        if not found:
            prefix = command + ' :: '
            inline = load(root, include_cases=False)['checks']
            found = {k: v for k, v in inline.items() if k.startswith(prefix)}
        return found


def load(root, *, strict=False, include_cases=True):
    # Read-only cache misses may fail closed. A writer must never replace an
    # unavailable authoritative snapshot with an empty cache.
    target = Path(root) / STORE
    with _WRITE_LOCK:
        data = None
        try:
            parsed = json.loads(target.read_text(encoding='utf-8'))
            if isinstance(parsed, dict) and parsed.get('schema') == SCHEMA and isinstance(parsed.get('checks'), dict):
                data = parsed
            else:
                raise ValueError('Invalid footprint cache schema')
        except FileNotFoundError:
            if strict:
                try:
                    target.lstat()
                except FileNotFoundError:
                    pass  # Only confirmed absence may initialize a new store.
                else:
                    raise
        except (OSError, ValueError):
            if strict:
                raise
        if data is None:
            data = dict(schema=SCHEMA, checks={})
        if include_cases:
            directory = cases_directory(target)
            if directory.is_dir():
                for path in sorted(directory.glob('*.json')):
                    data['checks'].update(_read_shard(path))
        return data


@contextmanager
def transaction(root):
    target = Path(root).resolve() / STORE
    # The lock owner's adjacent lock file is independent of the replaced data.
    # Keep the same acquisition order for every writer.
    with _WRITE_LOCK:
        if target.parent.resolve() != target.parent:
            raise ValueError('Redirected cache directory')
        target.parent.mkdir(parents=True, exist_ok=True)
        with shared_root_lock()(target, timeout=LOCK_TIMEOUT):
            yield target, load(root, strict=True, include_cases=False)


def write(target, store):
    tmp = target.with_suffix('.tmp')
    tmp.write_text(json.dumps(store, sort_keys=True, separators=(',', ':')), encoding='utf-8')
    for attempt in range(6):
        try:
            os.replace(tmp, target)
            break
        except PermissionError as error:
            # Windows can briefly deny replace while another reader or scanner has it open.
            if getattr(error, 'winerror', None) not in (5, 32) or attempt == 5:
                raise
            time.sleep(0.05 * (attempt + 1))


def invalidate(checks, command, code):
    for key, row in checks.items():
        if key == command or key.startswith(command + ' :: '):
            row['sourceStable'] = False
    suite = checks.setdefault(command, dict(exit=code, files={}, context={}, at=int(time.time())))
    suite.update(sourceStable=False, lastUnstableExit=code, generation=new_generation())


def candidate_commands(checks):
    for key, row in checks.items():
        yield key
        # Case rows carry the parent argv; use the same joined authoritative key.
        argv = (row.get('context') or {}).get('argv') if isinstance(row, dict) else None
        if isinstance(argv, list) and all(isinstance(value, str) for value in argv):
            yield ' '.join(argv)
        else:
            parts = key.split(' :: ')
            for count in range(1, len(parts)):
                yield ' :: '.join(parts[:count])


def drain_invalidations(target, checks, rows, expected, invalidation):
    markers = pending_markers(target)
    local = {item for item in _PROCESS_POISON if item[0] == target}
    digests = {key for key, _ in markers} | {key for _, key, _ in local}
    if not digests:
        return set(), [], set()
    commands = set(candidate_commands(checks)) | set(candidate_commands(rows))
    if expected:
        commands.add(expected[0])
    if invalidation:
        commands.add(invalidation[0])
    affected = {cmd for cmd in commands if command_digest(cmd) in digests}
    for command in sorted(affected):
        invalidate(checks, command, (checks.get(command) or {}).get('lastUnstableExit'))
    drained = {command_digest(command) for command in affected}
    return affected, [path for key, path in markers if key in drained], {item for item in local if item[1] in drained}


def consume_markers(markers, local):
    # Only remove precisely the unique events observed before publication.
    for path in markers:
        try:
            path.unlink()
        except OSError:
            pass  # A retained marker is conservative; a future write can retry.
    _PROCESS_POISON.difference_update(local)


def _split_shards(target, checks, rows, affected):
    """Migrate any legacy inline cases and persist only touched suite shards."""
    by_parent = {}
    for key in [k for k in checks if ' :: ' in k]:
        by_parent.setdefault(key.split(' :: ', 1)[0], {})[key] = checks.pop(key)
    touched = set(by_parent) | set(affected)
    for key, row in rows.items():
        if ' :: ' in key:
            parent = key.split(' :: ', 1)[0]
            touched.add(parent)
            by_parent.setdefault(parent, _read_shard(shard_path(target, parent)))[key] = row
        else:
            checks[key] = row
    for parent in affected:
        shard = by_parent.get(parent)
        if shard is None:
            path = shard_path(target, parent)
            if path.is_file():
                shard = by_parent[parent] = _read_shard(path)
        if shard:
            for row in shard.values():
                row['sourceStable'] = False
    for parent in sorted(touched):
        if parent in by_parent and by_parent[parent]:
            _write_shard(target, parent, by_parent[parent])


def update_checks(root, rows, *, expected=None, invalidation=None):
    """Compare, merge or invalidate only under the complete cross-process write lock."""
    try:
        with transaction(root) as (target, store):
            checks = store['checks']
            affected, markers, local = drain_invalidations(target, checks, rows, expected, invalidation)
            stale = expected is not None and row_generation(checks.get(expected[0])) != expected[1]
            if stale:
                if affected:
                    _split_shards(target, checks, {}, affected)
                    write(target, store)
                    consume_markers(markers, local)
                return False
            if invalidation is not None:
                invalidate(checks, *invalidation)
                affected = set(affected) | {invalidation[0]}
            # Even unconditional callers cannot resurrect an affected pass while draining a marker.
            safe = {key: row for key, row in rows.items()
                    if not (row.get('sourceStable') is True and row.get('exit') == 0
                            and any(key == command or key.startswith(command + ' :: ') for command in affected))}
            _split_shards(target, checks, safe, affected)
            write(target, store)
            consume_markers(markers, local)
            return len(safe) == len(rows)
    except Exception as error:
        if invalidation is not None:
            defer_invalidation(root, invalidation[0], error)
        raise


def mark_unstable(root, argv, code):
    """Retain historical footprints and advance the suite invalidation generation."""
    return update_checks(root, {}, invalidation=(' '.join(argv), code))
