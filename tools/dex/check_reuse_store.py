"""Atomic reusable-footprint publication across cooperating processes."""
from contextlib import contextmanager
from functools import lru_cache
import importlib.util
import json
import os
from pathlib import Path
import threading
import time
import uuid

STORE = Path('data/runtime/dex-observations/footprints.json')
SCHEMA = 'eveos.dex.check-footprints.v1'
_WRITE_LOCK = threading.RLock()
LOCK_TIMEOUT = 60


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


def load(root, *, strict=False):
    # Read-only cache misses may fail closed. A writer must never replace an
    # unavailable authoritative snapshot with an empty cache.
    target = Path(root) / STORE
    with _WRITE_LOCK:
        try:
            data = json.loads(target.read_text(encoding='utf-8'))
            if isinstance(data, dict) and data.get('schema') == SCHEMA and isinstance(data.get('checks'), dict):
                return data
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
        return dict(schema=SCHEMA, checks={})


@contextmanager
def transaction(root):
    target = Path(root).resolve() / STORE
    # The lock owner's adjacent lock file is independent of the replaced data.
    # Keep the same acquisition order for every writer.
    with _WRITE_LOCK:
        target.parent.mkdir(parents=True, exist_ok=True)
        with shared_root_lock()(target, timeout=LOCK_TIMEOUT):
            yield target, load(root, strict=True)


def write(target, store):
    tmp = target.with_suffix('.tmp')
    tmp.write_text(json.dumps(store, sort_keys=True), encoding='utf-8')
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


def update_checks(root, rows, *, expected=None, invalidation=None):
    """Compare, merge or invalidate only under the complete cross-process write lock."""
    with transaction(root) as (target, store):
        checks = store['checks']
        if expected is not None:
            key, prior = expected
            if row_generation(checks.get(key)) != prior:
                return False
        if invalidation is not None:
            invalidate(checks, *invalidation)
        checks.update(rows)
        write(target, store)
        return True


def mark_unstable(root, argv, code):
    """Retain historical footprints and advance the suite invalidation generation."""
    return update_checks(root, {}, invalidation=(' '.join(argv), code))
