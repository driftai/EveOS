"""Fast batch validation, route pruning, and parallel worktree helpers for `dex useful`."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
from queue import Queue
import random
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
NON_BEHAVIORAL_PINNERS = ('tools/audit/sync-runtime-asset-versions.js',)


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


def _node_test_files(probe):
    if not probe.startswith('node --test '):
        return None
    parts = [p for p in probe.split()[2:] if not p.startswith('-')]
    return tuple(parts) if parts else None


def select_routes(routes, budget, max_checks):
    """Pick fastest non-redundant routes within budget; drop known hash-pin audits and superset bundles."""
    ranked = sorted(routes.values())
    runs, spent, single_tests = [], 0.0, set()
    for _, _, seconds, _, probe in ranked:
        if any(p in probe for p in NON_BEHAVIORAL_PINNERS):
            continue
        files = _node_test_files(probe)
        if files and len(files) > 1 and any(f in single_tests for f in files):
            continue
        if spent + seconds > budget:
            continue
        runs.append((seconds, probe))
        spent += seconds
        if files and len(files) == 1:
            single_tests.add(files[0])
        if len(runs) >= max_checks:
            break
    runs.sort()
    return [probe for _, probe in runs]


def adaptive_timeout(base_timeout, baseline_seconds):
    """Bound hung mutants on fast unit tests without truncating legitimately slow browser smokes."""
    if baseline_seconds is None:
        return base_timeout
    return min(float(base_timeout), max(12.0, float(baseline_seconds) * 6.0 + 8.0))


def stage_validated_probes(staged, neutral_fn, bytes_fn, fallback_valid):
    """Validate mutants and neutral controls together in a single Node batch pass."""
    if not staged:
        return []
    mutant_items = [(p['row']['path'], m) for p, m in staged]
    neutrals = [neutral_fn(p['source'], p['row']['unit']) for p, _ in staged]
    neutral_indices = [i for i, text in enumerate(neutrals) if text is not None]
    neutral_items = [(staged[i][0]['row']['path'], neutrals[i]) for i in neutral_indices]
    all_ok = batch_valid(mutant_items + neutral_items, fallback_valid)
    mutant_ok = all_ok[:len(staged)]
    neutral_ok = {idx: ok for idx, ok in zip(neutral_indices, all_ok[len(staged):])}
    out = []
    for idx, ((probe, mutant), ok) in enumerate(zip(staged, mutant_ok)):
        if not ok:
            continue
        probe['mutant'] = bytes_fn(probe, mutant)
        probe['neutral'] = bytes_fn(probe, neutrals[idx]) if neutral_ok.get(idx) else None
        out.append(probe)
    return out


def fast_worktree_add(root, wt):
    """Create a detached worktree using parallel checkout and Windows filesystem caching."""
    subprocess.run(
        ['git', '-C', str(root), '-c', 'checkout.workers=0', '-c', 'core.fscache=true',
         'worktree', 'add', '--detach', '--quiet', str(wt), 'HEAD'],
        check=True,
    )


def accepted_blobs(root, snap, paths):
    """Map each tracked path to {HEAD_oid} plus its CRLF checkout blob id when verified clean."""
    base = Path(root).resolve()
    out = {}
    for path in paths:
        oid = snap.by_path[path].oid
        allowed = {oid}
        try:
            raw = (base / path).read_bytes()
        except OSError:
            out[path] = allowed
            continue
        if b'\r\n' in raw:
            norm = raw.replace(b'\r\n', b'\n')
            if hashlib.sha1(b'blob %d\0' % len(norm) + norm).hexdigest() == oid:
                allowed.add(hashlib.sha1(b'blob %d\0' % len(raw) + raw).hexdigest())
        out[path] = allowed
    return out


def spread_sample(pool, per_area, seed, criticality_order):
    """Round-robin across files within each area (prioritizing criticality) so one file cannot dominate."""
    rng = random.Random(seed)
    by_area_file = {}
    for row in pool:
        by_area_file.setdefault(row['area'], {}).setdefault(row['path'], []).append(row)
    selected = []
    for area_files in by_area_file.values():
        buckets = []
        for path, rows in area_files.items():
            rng.shuffle(rows)
            crit = criticality_order.get(rows[0].get('criticality', 'STANDARD'), 2)
            buckets.append((crit, rng.random(), path, rows))
        buckets.sort(key=lambda item: (item[0], item[1]))
        taken = 0
        depth = 0
        while taken < per_area:
            progressed = False
            for _, _, _, rows in buckets:
                if depth < len(rows):
                    selected.append(rows[depth])
                    taken += 1
                    progressed = True
                    if taken >= per_area:
                        break
            if not progressed:
                break
            depth += 1
    return selected


def run_probe_groups(root, primary_wt, args, env, origin, out, ready, started,
                     open_wt, close_wt, run_check_fn, restore_fn, probe_group_fn, *, jobs=1):
    """Execute probe groups serially (jobs<=1) or concurrently across isolated auto-worktrees."""
    items = sorted(ready.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    worker_count = max(1, min(int(jobs), len(items)))
    write_lock = threading.Lock()

    def run_on(worktree, group_queue):
        baseline, durations, pins = {}, {}, {}
        w_args = argparse.Namespace(**{**vars(args), 'worktree': worktree})
        ctx = dict(args=w_args, env=env, pins=pins, durations=durations, out=out, origin=origin, write_lock=write_lock)
        while not group_queue.empty() and time.time() - started <= args.max_seconds:
            try:
                raw_checks, group_probes = group_queue.get_nowait()
            except Exception:
                break
            probes = [dict(p, target=Path(worktree) / p['row']['path']) for p in group_probes]
            for key in raw_checks:
                if key not in baseline:
                    t0 = time.monotonic()
                    baseline[key] = run_check_fn(worktree, key, env, args.timeout) == 0
                    durations[key] = time.monotonic() - t0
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
        with ThreadPoolExecutor(max_workers=worker_count - 1) as opener:
            extra_wts = list(opener.map(lambda _: open_wt(root), range(worker_count - 1)))
        worktrees = [primary_wt, *extra_wts]
        with ThreadPoolExecutor(max_workers=len(worktrees)) as pool:
            futures = [pool.submit(run_on, wt, queue) for wt in worktrees]
            for future in futures:
                future.result()
    finally:
        if extra_wts:
            with ThreadPoolExecutor(max_workers=len(extra_wts)) as closer:
                list(closer.map(lambda wt: close_wt(root, wt), extra_wts))
