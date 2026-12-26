"""Parallel multi-command batch runner for `dex observe`.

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

from execution_observations import (
    HERE, _light_snapshot, blob_counts, collect, footprint_weights,
    js_ranges, load, observation_env, save, STORE, unit_hit
)


def parse_commands(cmds=(), batch_file=''):
    """Parse repeatable --cmd strings and/or --batch-file lines into argv lists."""
    out = []
    for raw in cmds or ():
        parts = shlex.split(raw, posix=(os.name != 'nt'))
        if parts:
            out.append(parts)
    if batch_file:
        for line in Path(batch_file).read_text(encoding='utf-8').splitlines():
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            parts = shlex.split(line, posix=(os.name != 'nt'))
            if parts:
                out.append(parts)
    return out


def run_isolated(root, argv):
    """Thread-safe equivalent of execution_observations.run() returning a self-contained dict."""
    work, extra = observation_env(root)
    began = time.monotonic()
    try:
        (work / 'cases').mkdir()
        (work / 'cases' / 'carry.json').write_text('[]', encoding='utf-8')
        extra.update(DEX_CASE_STATE=str(work / 'cases'), DEX_CASE_MODULE=str(HERE / 'case_reuse.py'))
        command = ['npm.cmd', *argv[1:]] if os.name == 'nt' and argv[0] == 'npm' else argv
        proc = subprocess.run(command, cwd=root, env=dict(os.environ, **extra), capture_output=True)
        seconds = round(time.monotonic() - began, 2)
        py, js, reads = collect(root, work)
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
        return dict(argv=argv, label=' '.join(argv), code=proc.returncode, seconds=seconds,
                    py=py, js=js, reads=reads, cases=cases, case_counts=case_counts, import_ok=import_ok)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def merge_batch(root, snap, parser, runs):
    """Merge observations from many commands into store.json under ONE lock and ONE save."""
    from check_reuse_store import shared_root_lock
    from freshness import measurements
    import hashlib
    combined_py, combined_js, by_path_cmds = {}, {}, {}
    for r in runs:
        for p, lines in r['py'].items():
            combined_py.setdefault(p, set()).update(lines)
            by_path_cmds.setdefault(p, set()).add(r['label'])
        for p, spans in r['js'].items():
            combined_js.setdefault(p, []).extend(spans)
            by_path_cmds.setdefault(p, set()).add(r['label'])

    def current(path):
        try:
            raw = (Path(root) / path).read_bytes()
        except OSError:
            return False
        matches = lambda data: hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest() == snap.by_path[path].oid
        if matches(raw):
            return True
        normalized = raw.replace(b'\r\n', b'\n')
        if not matches(normalized):
            return False
        if path in combined_js:
            from runtime_statement_evidence import convert_ranges
            translated = convert_ranges([(c, s, e) for s, e, c in combined_js[path]],
                                        raw.decode('utf-8-sig'), normalized.decode('utf-8-sig'))
            combined_js[path] = [(s, e, c) for c, s, e in translated]
        return True

    paths = sorted(p for p in set(combined_py) | set(combined_js) if p in snap.by_path and current(p))
    if not paths:
        store = load(root)
        return dict(files=0, newlyObserved=0, retainedBlobs=len(store['blobs']), saved=False)

    target = Path(root).resolve() / STORE
    target.parent.mkdir(parents=True, exist_ok=True)
    with shared_root_lock()(target, timeout=60):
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


def cli_batch(args):
    from js_measurement import verified_flow_parser
    import check_reuse
    root = os.path.realpath(args.repo)
    commands = parse_commands(getattr(args, 'cmd', None), getattr(args, 'batch_file', ''))
    if not commands:
        raise ValueError('Provide at least one --cmd or --batch-file entry')
    t0 = time.monotonic()
    witness = check_reuse.source_witness(root)
    req_jobs = getattr(args, 'jobs', 0)
    jobs = min(4, len(commands)) if req_jobs <= 0 else min(req_jobs, len(commands))
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        runs = list(pool.map(lambda argv: run_isolated(root, argv), commands))
    source_ok = witness is not None and check_reuse.source_witness(root) == witness

    # Build all stable footprint rows using one shared blob cache and persist in ONE transaction.
    fp_rows, blob_cache = {}, {}
    for r in runs:
        if not source_ok or not r['import_ok']:
            continue
        weights = footprint_weights(r['py'], r['js'], r['reads'])
        for row in r['cases'].values():
            for key in ('files', 'reads', 'imports'):
                for path in row.get(key, ()):
                    weights.setdefault(path, 1)
        files = {p: dict(blob=blob_cache.setdefault((p, False), check_reuse.blob(root, p)), weight=w)
                 for p, w in sorted(weights.items()) if check_reuse.relevant(p)}
        if any(v['blob'] is None for v in files.values()):
            continue
        ctx = check_reuse.context(root, r['argv'], dex=check_reuse.touches_dex(files), cache=blob_cache)
        if ctx['portOverrides'] is None:
            continue
        external = check_reuse.external_execution_reason(r['argv'], ctx, files)
        fp_rows[r['label']] = dict(
            exit=r['code'], files=files, context=ctx, at=int(time.time()), seconds=r['seconds'],
            sourceStable=not external, witnessVersion=check_reuse.WITNESS_VERSION,
            generation=check_reuse.new_generation(), **(dict(nonReusable=external) if external else {}),
        )
    if fp_rows:
        check_reuse.update_checks(root, fp_rows)

    configured = args.flow_parser or os.environ.get('DEX_TEST_PARSER') or subprocess.run(
        ['git', 'config', '--local', '--default', '', '--get', 'eveos.dexFlowParser'],
        cwd=root, capture_output=True, text=True).stdout.strip()
    parser = verified_flow_parser(configured) if configured else None
    result = merge_batch(root, _light_snapshot(root, 'HEAD'), parser, runs) if source_ok else dict(files=0, newlyObserved=0, retainedBlobs=0, saved=False)

    ok_count = sum(1 for r in runs if r['code'] == 0)
    first_fail = next((r['code'] for r in runs if r['code'] != 0), 0)
    for r in runs:
        tag = 'OK  ' if r['code'] == 0 else f'FAIL({r["code"]})'
        print(f"DEX_OBSERVE_ITEM {tag} ({r['seconds']:.2f}s) {r['label']}")
    print(f"DEX_OBSERVE_BATCH ok={ok_count}/{len(runs)} jobs={jobs} files={result['files']} "
          f"newlyObserved={result['newlyObserved']} retainedBlobs={result['retainedBlobs']} "
          f"saved={result['saved']} elapsed={time.monotonic() - t0:.2f}s")
    sys.exit(first_fail)
