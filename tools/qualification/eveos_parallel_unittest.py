"""Run independent unittest cases across isolated worker subprocesses."""
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest


def _collect_test_ids(module):
    ids = []
    def walk(suite):
        for item in suite:
            if isinstance(item, unittest.TestSuite):
                walk(item)
            else:
                parts = item.id().split('.')
                if len(parts) >= 2:
                    ids.append('.'.join(parts[-2:]))
    walk(unittest.defaultTestLoader.loadTestsFromModule(module))
    return ids


def run_parallel(script_file, argv, *, workers=4):
    """Shard a unittest module's test methods across child processes unless filtered or serial."""
    flags = [a for a in argv if a.startswith('-')]
    targets = [a for a in argv if not a.startswith('-')]
    if os.environ.get('EVEOS_SERIAL_UNITTEST') == '1' or targets:
        return unittest.main(module='__main__', argv=[script_file, *argv])

    mod = sys.modules['__main__']
    test_ids = _collect_test_ids(mod)
    n = min(max(1, int(workers)), len(test_ids))
    if n <= 1:
        return unittest.main(module='__main__', argv=[script_file, *argv])

    shards = [[] for _ in range(n)]
    for idx, tid in enumerate(test_ids):
        shards[idx % n].append(tid)

    child_env = {**os.environ, 'EVEOS_SERIAL_UNITTEST': '1', 'PYTHONDONTWRITEBYTECODE': '1'}
    script_path = str(Path(script_file).resolve())

    def run_shard(shard):
        cmd = [sys.executable, '-B', script_path, *flags, *shard]
        return subprocess.run(cmd, env=child_env, capture_output=True, text=True)

    with ThreadPoolExecutor(max_workers=n) as pool:
        results = list(pool.map(run_shard, [s for s in shards if s]))

    failed = False
    for res in results:
        if res.returncode != 0:
            failed = True
            if res.stdout: sys.stdout.write(res.stdout)
            if res.stderr: sys.stderr.write(res.stderr)
        elif '-v' in flags or '--verbose' in flags:
            if res.stderr: sys.stderr.write(res.stderr)
    if not failed:
        print(f'Ran {len(test_ids)} tests across {len(results)} workers\n\nOK', file=sys.stderr)
    sys.exit(1 if failed else 0)
