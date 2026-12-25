"""Fast batch validation and parallel worktree execution helpers for `dex useful`."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from queue import Queue
import subprocess
import threading
import time


NODE_BATCH_CHECK = (
    "const vm=require('vm');let raw='';"
    "process.stdin.setEncoding('utf8');"
    "process.stdin.on('data',c=>raw+=c);"
    "process.stdin.on('end',()=>{"
    "const items=JSON.parse(raw);"
    "const out=items.map(([p,s])=>{try{new vm.Script(s,{filename:p});return true;}catch{return false;}});"
    "process.stdout.write(JSON.stringify(out));});"
)


def is_esm_source(path, text):
    return path.endswith('.mjs') or 'import ' in text[:2000] or 'export ' in text


def batch_valid(items, fallback_valid):
    """Validate Python in-process and CommonJS JS in one Node process; fall back cleanly for ESM."""
    results = [False] * len(items)
    cjs_indices, cjs_payload = [], []
    for idx, (path, text) in enumerate(items):
        if path.endswith('.py'):
            try:
                compile(text, path, 'exec')
                results[idx] = True
            except SyntaxError:
                results[idx] = False
        elif is_esm_source(path, text):
            results[idx] = fallback_valid(path, text)
        else:
            cjs_indices.append(idx)
            cjs_payload.append([path, text])
    if cjs_payload:
        try:
            proc = subprocess.run(
                ['node', '-e', NODE_BATCH_CHECK],
                input=json.dumps(cjs_payload),
                text=True,
                capture_output=True,
                timeout=60,
            )
            parsed = json.loads(proc.stdout) if proc.returncode == 0 else None
        except (OSError, ValueError, subprocess.SubprocessError):
            parsed = None
        if isinstance(parsed, list) and len(parsed) == len(cjs_indices):
            for idx, ok in zip(cjs_indices, parsed):
                results[idx] = bool(ok)
        else:
            for idx, (path, text) in zip(cjs_indices, cjs_payload):
                results[idx] = fallback_valid(path, text)
    return results


def fast_worktree_add(root, wt):
    """Create a detached worktree using parallel checkout and Windows filesystem caching."""
    subprocess.run(
        ['git', '-C', str(root), '-c', 'checkout.workers=0', '-c', 'core.fscache=true',
         'worktree', 'add', '--detach', '--quiet', str(wt), 'HEAD'],
        check=True,
    )


def run_probe_groups(root, primary_wt, args, env, origin, out, ready, started,
                     open_wt, close_wt, run_check_fn, restore_fn, probe_group_fn, *, jobs=1):
    """Execute probe groups serially (jobs<=1) or concurrently across isolated auto-worktrees."""
    items = sorted(ready.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    worker_count = max(1, min(int(jobs), len(items)))
    write_lock = threading.Lock()

    def run_on(worktree, group_queue):
        baseline, pins = {}, {}
        w_args = argparse.Namespace(**{**vars(args), 'worktree': worktree})
        ctx = dict(args=w_args, env=env, pins=pins, out=out, origin=origin, write_lock=write_lock)
        while not group_queue.empty() and time.time() - started <= args.max_seconds:
            try:
                raw_checks, group_probes = group_queue.get_nowait()
            except Exception:
                break
            probes = [dict(p, target=Path(worktree) / p['row']['path']) for p in group_probes]
            for key in raw_checks:
                if key not in baseline:
                    baseline[key] = run_check_fn(worktree, key, env, args.timeout) == 0
                    restore_fn(worktree)
            checks = [k for k in raw_checks if baseline[k]]
            while checks and probes and time.time() - started <= args.max_seconds:
                batch, seen = [], set()
                for probe in list(probes):
                    if probe['row']['path'] not in seen and len(batch) < args.group:
                        batch.append(probe)
                        seen.add(probe['row']['path'])
                        probes.remove(probe)
                probe_group_fn(ctx, checks, batch)

    queue = Queue()
    for pair in items:
        queue.put(pair)
    if worker_count <= 1:
        run_on(primary_wt, queue)
        return
    extra_wts = []
    try:
        for _ in range(worker_count - 1):
            extra_wts.append(open_wt(root))
        worktrees = [primary_wt, *extra_wts]
        with ThreadPoolExecutor(max_workers=len(worktrees)) as pool:
            futures = [pool.submit(run_on, wt, queue) for wt in worktrees]
            for future in futures:
                future.result()
    finally:
        for wt in extra_wts:
            close_wt(root, wt)
