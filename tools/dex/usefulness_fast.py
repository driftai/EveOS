"""Fast batch validation, route pruning, and parallel worktree helpers for `dex useful`."""
import argparse, atexit, hashlib, json, os, random, re, shutil, subprocess, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Queue


NODE_BATCH_CHECK = (
    "const vm=require('vm');let raw='';"
    "process.stdin.setEncoding('utf8');"
    "process.stdin.on('data',c=>raw+=c);"
    "process.stdin.on('end',()=>{"
    "const items=JSON.parse(raw);"
    "const out=items.map(([p,s])=>{try{new vm.Script(s,{filename:p});return true;}catch{return false;}});"
    "process.stdout.write(JSON.stringify(out));});"
)
NON_BEHAVIORAL_PINNERS = (
    'tools/audit/sync-runtime-asset-versions.js',
    'tools/audit/eveos_repo_hygiene_guard.mjs',
    'tools/smoke/first_party_file_size_smoke.js',
    'tools/smoke/first_party_file_growth_guard.js',
    'audit:repo-hygiene',
    'smoke:file-size',
    'smoke:file-growth',
)


def is_esm_source(path, text):
    return path.endswith('.mjs') or 'import ' in text[:2000] or 'export ' in text


def batch_valid(items, fallback_valid):
    """Validate Python in-process and CommonJS JS in one Node process; fall back cleanly for ESM."""
    results, cjs_indices, cjs_payload = [False] * len(items), [], []
    for idx, (path, text) in enumerate(items):
        if path.endswith('.py'):
            try: compile(text, path, 'exec'); results[idx] = True
            except SyntaxError: results[idx] = False
        elif is_esm_source(path, text):
            results[idx] = fallback_valid(path, text)
        else:
            cjs_indices.append(idx); cjs_payload.append([path, text])
    if cjs_payload:
        try:
            proc = subprocess.run(['node', '-e', NODE_BATCH_CHECK], input=json.dumps(cjs_payload),
                                  text=True, capture_output=True, timeout=60)
            parsed = json.loads(proc.stdout) if proc.returncode == 0 else None
        except (OSError, ValueError, subprocess.SubprocessError):
            parsed = None
        if isinstance(parsed, list) and len(parsed) == len(cjs_indices):
            for idx, ok in zip(cjs_indices, parsed): results[idx] = bool(ok)
        else:
            for idx, (path, text) in zip(cjs_indices, cjs_payload): results[idx] = fallback_valid(path, text)
    return results


def _node_test_files(probe):
    if not probe.startswith('node --test '):
        return None
    parts = [p for p in probe.split()[2:] if not p.startswith('-')]
    return tuple(parts) if parts else None


def _py_test_module(probe):
    """Return (kind, module_stem) for whole-file pytest/unittest suites vs single unittest cases."""
    parts = probe.split()
    if probe.startswith('unittest ') and len(parts) >= 3:
        case_mod = parts[2].split('.')
        stem = next((p for p in case_mod if p.startswith('test_')), case_mod[0])
        return ('case', stem)
    if 'pytest' in parts:
        target = next((p for p in reversed(parts) if p.endswith('.py')), '')
        return ('suite', Path(target).stem) if target else (None, '')
    if 'unittest' in parts and '-p' in parts:
        idx = parts.index('-p')
        pat = parts[idx + 1] if idx + 1 < len(parts) else ''
        return ('suite', Path(pat).stem) if pat.endswith('.py') and '*' not in pat else (None, '')
    return (None, '')


def compound_relevance(path, probe, stop_words):
    """Score token overlap including joined adjacent path parts (e.g. data-state <-> datastate)."""
    parts = [t for t in re.split(r'[^a-z0-9]+', path.lower()) if len(t) >= 3 and t not in stop_words]
    rtoks = {t for t in re.split(r'[^a-z0-9]+', probe.lower()) if len(t) >= 3 and t not in stop_words}
    hits = len(set(parts) & rtoks)
    joined = re.sub(r'[^a-z0-9]+', '', probe.lower())
    seen = set()
    for a, b in zip(parts, parts[1:]):
        pair = a + b
        if a != b and pair not in seen and pair in joined and not ({a, b} <= rtoks):
            seen.add(pair); hits += 2
    return hits


def select_routes(routes, budget, max_checks):
    """Pick highest-signal non-redundant routes within budget; drop static audits and redundant slices."""
    ranked = sorted(routes.values(), key=lambda r: (1 if ((f := _node_test_files(r[-1])) and len(f) > 1) else 0, r))
    runs, spent, single_tests, bundle_sets, py_suites, py_case_mods = [], 0.0, set(), [], set(), set()
    fast_cap, fast_budget = max(max_checks, 8), min(float(budget), 8.0)
    for row in ranked:
        seconds, probe = row[-3], row[-1]
        if any(p in probe for p in NON_BEHAVIORAL_PINNERS): continue
        if len(runs) >= max_checks and (seconds > 1.5 or spent + seconds > fast_budget): continue
        files = _node_test_files(probe)
        if files:
            if len(files) == 1 and files[0] in single_tests: continue
            if len(files) > 1:
                if any(f in single_tests for f in files): continue
                fset = frozenset(files)
                if any(len(fset & prev) * 2 >= min(len(fset), len(prev)) for prev in bundle_sets): continue
        py_kind, py_mod = _py_test_module(probe)
        if (py_kind == 'suite' and py_mod in py_suites) or (py_kind == 'case' and (py_mod in py_suites or py_mod in py_case_mods)):
            continue
        if spent + seconds > budget: continue
        runs.append((seconds, probe)); spent += seconds
        if files and len(files) == 1: single_tests.add(files[0])
        elif files and len(files) > 1: bundle_sets.append(frozenset(files))
        elif py_kind == 'suite' and py_mod: py_suites.add(py_mod)
        elif py_kind == 'case' and py_mod: py_case_mods.add(py_mod)
        if len(runs) >= fast_cap: break
    runs.sort()
    return [probe for _, probe in runs]


def _recheck_keys(recheck_files, areas=None, probe_dir=None):
    """Extract still-active SURVIVED/INCONCLUSIVE (path, ordinal) keys, skipping any killed in newer waves."""
    area_set = set(areas) if areas else None
    latest = {}
    for raw_path in recheck_files or ():
        path = Path(raw_path)
        if not path.is_file(): continue
        for line in path.read_text(encoding='utf-8').splitlines():
            if not line.strip(): continue
            row = json.loads(line)
            if area_set and row.get('area') not in area_set: continue
            latest[(row['path'], int(row['ordinal']))] = row.get('verdict')
    targets = {k for k, v in latest.items() if v in ('SURVIVED', 'INCONCLUSIVE')}
    if targets and probe_dir and Path(probe_dir).is_dir():
        from cell_clauses import latest_area_probes
        killed = {k for k, (_, v) in latest_area_probes(probe_dir).items() if v == 'KILLED'}
        targets -= killed
    return targets


def recheck_target_paths(recheck_files, areas=None, probe_dir=None):
    """Extract exact file paths that still have active SURVIVED/INCONCLUSIVE probes."""
    return {p for p, _ in _recheck_keys(recheck_files, areas=areas, probe_dir=probe_dir)}


def recheck_sample(pool, recheck_files, areas=None, probe_dir=None):
    """Select exact surviving/inconclusive (path, ordinal) targets from prior probe JSONL files."""
    targets = _recheck_keys(recheck_files, areas=areas, probe_dir=probe_dir)
    return sorted(
        (row for row in pool if (row['path'], int(row['unit']['ordinal'])) in targets),
        key=lambda r: (r['area'], r['path'], int(r['unit']['ordinal'])),
    )


def prune_footprints(root):
    """Remove dead test commands, duplicate single-file variants, and unusable stale entries."""
    import check_reuse_store, observe_batch
    base = Path(root).resolve()
    with check_reuse_store.transaction(root) as (target, store):
        checks = store.get('checks') or {}
        before, single_by_file = len(checks), {}
        drop = observe_batch.extra_dead_footprint_keys(base, checks, root)
        for key, row in checks.items():
            if key in drop or ' :: ' in key: continue
            files = _node_test_files(key)
            if files and len(files) == 1:
                f = files[0]
                if not (base / f).is_file(): drop.add(key); continue
                at, prev = str(row.get('at') or ''), single_by_file.get(f)
                if prev is None: single_by_file[f] = (key, at)
                elif at >= prev[1]: drop.add(prev[0]); single_by_file[f] = (key, at)
                else: drop.add(key)
        known_singles = set(single_by_file)
        for key in list(checks):
            if key in drop or ' :: ' in key: continue
            files = _node_test_files(key)
            if files and len(files) >= 5:
                if any(not (base / f).is_file() for f in files) or sum(f in known_singles for f in files) * 2 >= len(files):
                    drop.add(key)
        if drop:
            for key in drop: checks.pop(key, None)
            check_reuse_store.write(target, store)
        return dict(before=before, removed=len(drop), after=len(checks))


def adaptive_timeout(base_timeout, baseline_seconds):
    """Bound hung mutants on fast unit tests without truncating legitimately slow browser smokes."""
    return base_timeout if baseline_seconds is None else min(float(base_timeout), max(12.0, float(baseline_seconds) * 6.0 + 8.0))


def stage_validated_probes(staged, neutral_fn, bytes_fn, fallback_valid):
    """Validate mutants and neutral controls together in a single Node batch pass."""
    if not staged: return []
    mutant_items = [(p['row']['path'], m) for p, m in staged]
    neutrals = [neutral_fn(p['source'], p['row']['unit']) for p, _ in staged]
    neutral_indices = [i for i, text in enumerate(neutrals) if text is not None]
    neutral_items = [(staged[i][0]['row']['path'], neutrals[i]) for i in neutral_indices]
    all_ok = batch_valid(mutant_items + neutral_items, fallback_valid)
    mutant_ok = all_ok[:len(staged)]
    neutral_ok = {idx: ok for idx, ok in zip(neutral_indices, all_ok[len(staged):])}
    out = []
    for idx, ((probe, mutant), ok) in enumerate(zip(staged, mutant_ok)):
        if not ok: continue
        probe['mutant'] = bytes_fn(probe, mutant)
        probe['neutral'] = bytes_fn(probe, neutrals[idx]) if neutral_ok.get(idx) else None
        out.append(probe)
    return out


_WT_LOCK = threading.Lock()
_ACTIVE_WTS = {}
_PRUNED_ROOTS = set()


def _cleanup_active_wts():
    for wt, root in list(_ACTIVE_WTS.items()):
        try:
            close_auto_worktree(root, wt)
        except Exception:
            pass


atexit.register(_cleanup_active_wts)


def prune_stale_worktrees(root):
    """Safely remove orphaned dex-useful-wt-* worktrees (unlinking NTFS node_modules junctions first)."""
    removed = []
    with _WT_LOCK:
        proc = subprocess.run(['git', '-C', str(root), 'worktree', 'list', '--porcelain'], capture_output=True, text=True)
        if proc.returncode != 0:
            return removed
        active = {os.path.normcase(os.path.realpath(w)) for w in _ACTIVE_WTS}
        stale = []
        for line in proc.stdout.splitlines():
            if not line.startswith('worktree '): continue
            wt_path = line[len('worktree '):].strip()
            if 'dex-useful-wt-' in Path(wt_path).name and os.path.normcase(os.path.realpath(wt_path)) not in active:
                stale.append(wt_path)
    for wt_path in stale:
        close_auto_worktree(root, wt_path)
        removed.append(wt_path)
    if stale:
        with _WT_LOCK:
            subprocess.run(['git', '-C', str(root), 'worktree', 'prune'], capture_output=True)
    return removed


def fast_worktree_add(root, wt):
    """Register detached worktree serially (avoids git commondir race), then checkout in parallel."""
    with _WT_LOCK:
        subprocess.run(['git', '-C', str(root), 'worktree', 'add', '--detach', '--no-checkout', '--quiet', str(wt), 'HEAD'], check=True)
    subprocess.run(['git', '-C', str(wt), '-c', 'checkout.workers=0', '-c', 'core.fscache=true', 'checkout', '--quiet', '--force', 'HEAD'], check=True)


def open_auto_worktree(root):
    norm_root = os.path.realpath(str(root))
    with _WT_LOCK:
        should_prune = norm_root not in _PRUNED_ROOTS
        if should_prune: _PRUNED_ROOTS.add(norm_root)
    if should_prune:
        prune_stale_worktrees(norm_root)
    wt = Path(tempfile.mkdtemp(prefix='dex-useful-wt-'))
    _ACTIVE_WTS[str(wt)] = norm_root
    try:
        fast_worktree_add(root, wt)
    except Exception:
        close_auto_worktree(root, wt)
        raise
    nm = Path(root) / 'node_modules'
    if nm.is_dir():
        (subprocess.run(['cmd', '/c', 'mklink', '/J', str(wt / 'node_modules'), str(nm)], capture_output=True)
         if os.name == 'nt' else os.symlink(nm, wt / 'node_modules', target_is_directory=True))
    return str(wt)


def close_auto_worktree(root, wt):
    _ACTIVE_WTS.pop(str(wt), None)
    nm = Path(wt) / 'node_modules'
    if nm.exists() or nm.is_symlink():
        (subprocess.run(['cmd', '/c', 'rmdir', str(nm)], capture_output=True) if os.name == 'nt' else nm.unlink())
    with _WT_LOCK:
        subprocess.run(['git', '-C', str(root), 'worktree', 'remove', '--force', str(wt)], capture_output=True)
    shutil.rmtree(wt, ignore_errors=True)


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


# Deleting these changes nothing behavioral: namespace defaults, double-load guards, directives, pure log traces, Python __main__ guards.
EQUIVALENT = re.compile(r"(?P<ns>(?:window|ns|api|modules)(?:\.[\w$]+)+)\s*=\s*(?P=ns)\s*\|\|\s*(?:\{\s*\}|\[\s*\])\s*;?"
                        r"|if\s*\(\s*(?:window|ns|api|modules)(?:\.[\w$]+)+\s*\)\s*return\s*;?|['\"]use strict['\"]\s*;?"
                        r"|console\.(?:log|info|debug)\s*\([^;]*\)\s*;?")
PY_MAIN_GUARD = re.compile(r"""^\s*if\s+__name__\s*==\s*['"]__main__['"]\s*:""")


def drop_equivalent(pool, root):
    """Keep only statements a removal probe can meaningfully test (skips directives, log traces, and __main__ guards)."""
    from repin import blob_id
    texts, py_lines, kept = {}, {}, []
    for row in pool:
        unit = row['unit']
        if 'start' in unit:
            if row['path'] not in texts:
                try:
                    raw = (Path(root) / row['path']).read_bytes()
                    oid = row.get('oid')
                    if not oid or blob_id(raw) != oid:
                        raw = raw.replace(b'\r\n', b'\n')
                        if oid and blob_id(raw) != oid:
                            raise ValueError('Source differs from measured blob')
                    texts[row['path']] = raw.decode('utf-8').encode('utf-16-le')
                except (OSError, ValueError):
                    texts[row['path']] = None
            text = texts.get(row['path'])
            if text is not None:
                body = text[2 * unit['start']:2 * unit['end']].decode('utf-16-le', errors='replace')
                if EQUIVALENT.fullmatch(body.strip().lstrip('\ufeff')):
                    continue
        elif unit.get('kind') == 'If' and row['path'].endswith('.py'):
            if row['path'] not in py_lines:
                try:
                    py_lines[row['path']] = (Path(root) / row['path']).read_text(encoding='utf-8', errors='replace').splitlines()
                except OSError:
                    py_lines[row['path']] = []
            lines = py_lines[row['path']]
            ln = int(unit.get('line') or 0)
            if 1 <= ln <= len(lines) and PY_MAIN_GUARD.match(lines[ln - 1]):
                continue
        kept.append(row)
    return kept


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
            open_futs = [opener.submit(open_wt, root) for _ in range(worker_count - 1)]
            for fut in open_futs:
                extra_wts.append(fut.result())
        worktrees = [primary_wt, *extra_wts]
        with ThreadPoolExecutor(max_workers=len(worktrees)) as pool:
            futures = [pool.submit(run_on, wt, queue) for wt in worktrees]
            for future in futures:
                future.result()
    finally:
        if extra_wts:
            with ThreadPoolExecutor(max_workers=len(extra_wts)) as closer:
                list(closer.map(lambda wt: close_wt(root, wt), extra_wts))
