"""Parallel multi-command batch runner for `dex observe` and publication guardrails.

Runs N check commands concurrently in isolated observation scratch directories, then
commits all footprints and execution observations in one snapshot + one store lock.
"""
from concurrent.futures import ThreadPoolExecutor
import glob
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import time

from observation_ranges import source_matches_observation
from execution_observations import (
    HERE, _light_snapshot, blob_counts, collect, footprint_weights,
    js_ranges, load, observation_env, observation_store_lock, save, unit_hit
)


def parse_commands(cmds=(), batch_file=''):
    """Parse repeatable --cmd strings and/or --batch-file (line-delimited or JSON array) into argv lists."""
    out = []
    for raw in cmds or ():
        parts = shlex.split(raw, posix=(os.name != 'nt'))
        if parts:
            out.append(parts)
    if batch_file:
        text = Path(batch_file).read_text(encoding='utf-8-sig')
        stripped = text.lstrip()
        if stripped.startswith('['):
            parsed = json.loads(stripped)
            if isinstance(parsed, list):
                for item in parsed:
                    if isinstance(item, list) and all(isinstance(x, str) for x in item) and item:
                        out.append(list(item))
                    elif isinstance(item, str) and item.strip():
                        parts = shlex.split(item.strip(), posix=(os.name != 'nt'))
                        if parts:
                            out.append(parts)
                return out
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            parts = shlex.split(line, posix=(os.name != 'nt'))
            if parts:
                out.append(parts)
    return out


def extra_dead_footprint_keys(base, checks, root):
    """Identify dead/unusable footprint rows safe to prune without weakening reuse or observed_reads."""
    import check_reuse_store
    drop = set()
    for key, row in checks.items():
        if ' :: ' in key or not isinstance(row, dict):
            continue
        if check_reuse_store.poisoned(root, key):
            continue
        if row.get('exit') != 0 or row.get('sourceStable') is False:
            drop.add(key)
            continue
        toks = key.split()
        if not toks:
            drop.add(key)
            continue
        head = toks[0]
        if ':\\' in head or head.startswith('/') or head.lower() in ('python.exe', 'node.exe'):
            drop.add(key)
            continue
        if head in ('node', 'python', 'python3'):
            # Drop direct invocations whose explicit script file no longer exists on disk.
            target = next((t for t in toks[1:] if not t.startswith('-') and '*' not in t and '?' not in t
                           and t.endswith(('.py', '.js', '.cjs', '.mjs'))), None)
            if target and not (base / target).is_file():
                drop.add(key)
    return drop


def run_isolated(root, argv, *, log_path=None, env_extra=None, carry_cases=()):
    """Thread-safe equivalent of execution_observations.run() returning a self-contained dict."""
    root = os.path.realpath(root)
    work, extra = observation_env(root)
    began = time.monotonic()
    try:
        (work / 'cases').mkdir()
        (work / 'cases' / 'carry.json').write_text(json.dumps(sorted(carry_cases)), encoding='utf-8')
        extra.update(DEX_CASE_STATE=str(work / 'cases'), DEX_CASE_MODULE=str(HERE / 'case_reuse.py'))
        env = dict(os.environ)
        if env_extra:
            env.update(env_extra)
        env.update(extra)
        exe = argv[0]
        if os.name == 'nt':
            exe = 'npm.cmd' if exe == 'npm' else (shutil.which(exe) or exe)
        command = [exe, *argv[1:]]
        run_timeout = float(os.environ.get('DEX_OBSERVE_TIMEOUT') or 180)
        timed_out = False
        try:
            if log_path is not None:
                with Path(log_path).open('wb') as stream:
                    proc = subprocess.run(command, cwd=root, env=env, stdout=stream, stderr=subprocess.STDOUT, timeout=run_timeout)
            else:
                proc = subprocess.run(command, cwd=root, env=env, capture_output=True, timeout=run_timeout)
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            proc = subprocess.CompletedProcess(command, 124, exc.stdout or b'', (exc.stderr or b'') + f'\nDEX_OBSERVE_TIMEOUT after {run_timeout:.0f}s'.encode())
        seconds = round(time.monotonic() - began, 2)
        py, js, reads = collect(root, work) if not timed_out else ({}, {}, set())
        cases, case_counts, import_ok = {}, dict(carried=0, ran=0), True
        for name in glob.glob(str(work / 'cases' / 'cases-*.json')):
            try:
                data = json.loads(Path(name).read_text(encoding='utf-8'))
                if not isinstance(data, dict) or not isinstance(data.get('cases'), dict):
                    raise ValueError('invalid case report')
            except (OSError, ValueError):
                import_ok = False
                continue
            import_ok &= not data.get('importCaptureIncomplete', False)
            for case, row in data['cases'].items():
                merged = cases.setdefault(case, dict(files=[], reads=[], imports=[],
                                                     outcome=row['outcome'], pid=row.get('pid')))
                for key in ('files', 'reads', 'imports'):
                    merged[key] += row.get(key, [])
                if row['outcome'] == 'fail':
                    merged['outcome'] = 'fail'
            for key in case_counts:
                case_counts[key] += data[key]
        for row in cases.values():
            pid = row.pop('pid', None)
            if pid:
                dumps = glob.glob(str(work / 'v8' / f'coverage-{pid}-*.json'))
                row['files'] = sorted(p for p, spans in js_ranges(root, dumps).items() if any(s[2] for s in spans))
                rf = work / 'reads' / f'reads-node-{pid}.json'
                row['reads'] = json.loads(rf.read_text(encoding='utf-8')) if rf.exists() else []
        out_text = ''
        if log_path is None and proc.returncode != 0:
            out_text = (((proc.stdout or b'').decode('utf-8', errors='replace') + '\n'
                         + (proc.stderr or b'').decode('utf-8', errors='replace'))[-4000:])
        return dict(argv=list(argv), label=' '.join(argv), code=proc.returncode, seconds=seconds,
                    py=py, js=js, reads=reads, cases=cases, case_counts=case_counts,
                    import_ok=import_ok, carry_cases=tuple(carry_cases), output=out_text)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def merge_batch(root, snap, parser, runs):
    """Merge observations from many commands into store.json under ONE lock and ONE save."""
    from freshness import measurements
    combined_py, combined_js, by_path_cmds = {}, {}, {}
    for r in runs:
        for p, lines in r['py'].items():
            combined_py.setdefault(p, set()).update(lines)
            by_path_cmds.setdefault(p, set()).add(r['label'])
        for p, spans in r['js'].items():
            combined_js.setdefault(p, []).extend(spans)
            by_path_cmds.setdefault(p, set()).add(r['label'])

    paths = sorted(p for p in set(combined_py) | set(combined_js) if p in snap.by_path and source_matches_observation(root, snap, p, combined_js))
    if not paths:
        store = load(root)
        return dict(files=0, newlyObserved=0, retainedBlobs=len(store['blobs']), saved=False)

    with observation_store_lock(root):
        store = load(root)
        counts = blob_counts(snap)
        dirty = False
        for oid, row in store['blobs'].items():
            if counts[oid] > 1 and not row.get('ambiguous'):
                row['ambiguous'] = True
                dirty = True
        added = files = 0
        for path, data in measurements(snap, paths, parser):
            hits = [u['ordinal'] for u in data.get('units', [])
                    if unit_hit(u, combined_py.get(path, set()), combined_js.get(path, []))]
            if not hits:
                continue
            oid = snap.by_path[path].oid
            existed = oid in store['blobs']
            entry = store['blobs'].setdefault(oid, dict(path=path, hits=[], commands=[]))
            if (counts[oid] > 1 or entry['path'] != path) and not entry.get('ambiguous'):
                entry['ambiguous'] = True
                dirty = True
            before_hits = set(entry['hits'])
            new_hits = sorted(before_hits | set(hits))
            new_cmds = sorted(set(entry['commands']) | by_path_cmds.get(path, set()))[-20:]
            if not existed or len(new_hits) != len(before_hits) or new_cmds != entry['commands']:
                entry['hits'] = new_hits
                entry['commands'] = new_cmds
                dirty = True
            added += len(new_hits) - len(before_hits)
            files += 1
        live = {entry.oid for entry in snap.by_path.values()}
        pruned = {oid: row for oid, row in store['blobs'].items() if oid in live}
        if len(pruned) != len(store['blobs']):
            store['blobs'] = pruned
            dirty = True
        if dirty:
            save(root, store)
    return dict(files=files, newlyObserved=added, retainedBlobs=len(store['blobs']), saved=dirty)


def _cached_blob(root, path, cache, *, allow_missing=False):
    import check_reuse
    key = (path, allow_missing)
    if key not in cache:
        cache[key] = check_reuse.blob(root, path, allow_missing=allow_missing)
    return cache[key]


def persist_batch(root, runs, *, source_ok=True, flow_parser='', blob_cache=None):
    """Persist all footprints, case shards, and execution observations in one transaction each."""
    from js_measurement import verified_flow_parser
    import check_reuse
    root = os.path.realpath(root)
    if not runs:
        return dict(files=0, newlyObserved=0, retainedBlobs=0, saved=False)
    if not source_ok:
        for r in runs:
            try:
                check_reuse.mark_unstable(root, r['argv'], r['code'])
            except Exception:
                pass
        return dict(files=0, newlyObserved=0, retainedBlobs=0, saved=False)

    cache = blob_cache if blob_cache is not None else {}
    prepared = []
    all_paths = set()
    for r in runs:
        if not r.get('import_ok', True):
            try:
                check_reuse.mark_unstable(root, r['argv'], r['code'])
            except Exception:
                pass
            continue
        weights = footprint_weights(r['py'], r['js'], r['reads'])
        if r.get('carry_cases'):
            for path in check_reuse.case_paths(root, r['argv'], r['carry_cases']):
                weights.setdefault(path, 1)
        for row in r['cases'].values():
            for key in ('files', 'reads', 'imports'):
                for path in row.get(key, ()):
                    weights.setdefault(path, 1)
        all_paths.update(weights)
        prepared.append((r, weights))

    ignored = check_reuse.ignored_inputs(root, all_paths) if all_paths else set()
    fp_rows = {}
    now = int(time.time())
    for r, weights in prepared:
        if ignored is None:
            continue
        files = {}
        for p, w in sorted(weights.items()):
            if not check_reuse.relevant(p):
                continue
            b = _cached_blob(root, p, cache, allow_missing=(p in ignored))
            if b:
                files[p] = dict(blob=b, weight=max(1, w))
        ctx = check_reuse.context(root, r['argv'], dex=check_reuse.touches_dex(files), cache=cache)
        if ctx['portOverrides'] is None:
            continue
        external = check_reuse.external_execution_reason(r['argv'], ctx, files)
        generation = check_reuse.new_generation()
        fp_rows[r['label']] = dict(
            exit=r['code'], files=files, context=ctx, at=now, seconds=r['seconds'],
            sourceStable=not external, witnessVersion=check_reuse.WITNESS_VERSION if not external else None,
            generation=generation, caseImportPolicy=check_reuse.CASE_IMPORT_POLICY,
            **(dict(nonReusable=external) if external else {}),
        )
        if r['cases'] and not external:
            rows = dict(r['cases'])
            session = rows.pop('', {})
            shared = (set(session.get('files', [])) | set(session.get('reads', []))
                      | set(session.get('imports', []))
                      | {p for p in r['reads'] if p == 'git:' or p.startswith(('dir:', 'net:'))})
            fixtures = {}
            for key in [k for k in rows if k.startswith('class:')]:
                crow = rows.pop(key)
                fixtures[key[len('class:'):]] = set(crow['files']) | set(crow['reads']) | set(crow.get('imports', ()))
            if rows:
                missing = {p for p, frow in files.items() if frow['blob'] == check_reuse.MISSING}
                plain = check_reuse.context(root, r['argv'], case=True, cache=cache)
                dex_ctx = check_reuse.context(root, r['argv'], True, case=True, cache=cache)
                for case, crow in rows.items():
                    paths = (shared | set(crow['files']) | set(crow['reads']) | set(crow.get('imports', ()))
                             | fixtures.get(case.rsplit('.', 1)[0], set()))
                    cfiles = {}
                    for p in sorted(paths):
                        if not check_reuse.relevant(p):
                            continue
                        b = _cached_blob(root, p, cache, allow_missing=True)
                        if b and (b != check_reuse.MISSING or p in missing):
                            cfiles[p] = dict(blob=b, weight=1)
                    fp_rows[r['label'] + ' :: ' + case] = dict(
                        exit=0 if crow.get('outcome') == 'pass' else 1, at=now, sourceStable=True,
                        generation=generation, caseImportPolicy=check_reuse.CASE_IMPORT_POLICY,
                        witnessVersion=check_reuse.WITNESS_VERSION,
                        context=dex_ctx if check_reuse.touches_dex(cfiles) else plain, files=cfiles,
                    )
    if fp_rows:
        check_reuse.update_checks(root, fp_rows)

    configured = flow_parser or os.environ.get('DEX_TEST_PARSER') or subprocess.run(
        ['git', 'config', '--local', '--default', '', '--get', 'eveos.dexFlowParser'],
        cwd=root, capture_output=True, text=True).stdout.strip()
    parser = verified_flow_parser(configured) if configured else None
    return merge_batch(root, _light_snapshot(root, 'HEAD'), parser, runs)


def register_batch_args(cmd):
    """Attach batch-observation and quiet-by-default verbosity flags to `dex observe`."""
    cmd.add_argument('--cmd', action='append', help='repeatable command string for parallel batch observation (one store/footprint save)')
    cmd.add_argument('--batch-file', default='', help='file of check commands (one per line) for parallel batch observation')
    cmd.add_argument('--jobs', type=int, default=0, help='parallel workers for --cmd/--batch-file (0 = auto up to 8)')
    cmd.add_argument('--verbose', '-v', action='store_true', help='print every passing item line (default: failures + 1-line summary)')
    cmd.add_argument('--quiet', '-q', action='store_true', help='accepted for compatibility (quiet summary is already the default)')
    cmd.add_argument('--prune', action='store_true', help='prune dead/duplicate entries from footprints.json (now default after batch observe; standalone supported)')
    cmd.add_argument('--no-prune', action='store_true', help='skip automatic footprints.json pruning after batch observation')


def cli_batch(args):
    import check_reuse
    root = os.path.realpath(args.repo)
    commands = parse_commands(getattr(args, 'cmd', None), getattr(args, 'batch_file', ''))
    if not commands:
        if getattr(args, 'prune', False):
            from usefulness_fast import prune_footprints
            res = prune_footprints(root)
            print(f"DEX_FOOTPRINTS_PRUNE before={res['before']} removed={res['removed']} after={res['after']}")
            sys.exit(0)
        raise ValueError('Provide at least one --cmd or --batch-file entry')
    t0 = time.monotonic()
    witness = check_reuse.source_witness(root)
    req_jobs = getattr(args, 'jobs', 0)
    jobs = min(8, len(commands)) if req_jobs <= 0 else min(req_jobs, len(commands))
    flow = getattr(args, 'flow_parser', '') or os.environ.get('DEX_TEST_PARSER') or subprocess.run(
        ['git', 'config', '--local', '--default', '', '--get', 'eveos.dexFlowParser'],
        cwd=root, capture_output=True, text=True).stdout.strip()
    if flow and not Path(flow).is_absolute():
        flow = str((Path(root) / flow).resolve())
    env_extra = {'DEX_TEST_PARSER': flow} if flow and not os.environ.get('DEX_TEST_PARSER') else None
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        runs = list(pool.map(lambda argv: run_isolated(root, argv, env_extra=env_extra), commands))
    source_ok = witness is not None and check_reuse.source_witness(root) == witness
    result = persist_batch(root, runs, source_ok=source_ok, flow_parser=getattr(args, 'flow_parser', '') or '')

    ok_count = sum(1 for r in runs if r['code'] == 0)
    first_fail = next((r['code'] for r in runs if r['code'] != 0), 0)
    verbose = bool(getattr(args, 'verbose', False))
    for r in runs:
        if r['code'] != 0 or verbose:
            tag = 'OK  ' if r['code'] == 0 else f'FAIL({r["code"]})'
            print(f"DEX_OBSERVE_ITEM {tag} ({r['seconds']:.2f}s) {r['label']}")
    print(f"DEX_OBSERVE_BATCH ok={ok_count}/{len(runs)} jobs={jobs} files={result['files']} "
          f"newlyObserved={result['newlyObserved']} retainedBlobs={result['retainedBlobs']} "
          f"saved={result['saved']} elapsed={time.monotonic() - t0:.2f}s")
    if not getattr(args, 'no_prune', False):
        from usefulness_fast import prune_footprints
        res = prune_footprints(root)
        if res['removed'] or verbose:
            print(f"DEX_FOOTPRINTS_PRUNE before={res['before']} removed={res['removed']} after={res['after']}")
    sys.exit(first_fail)
