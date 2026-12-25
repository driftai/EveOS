"""Share runtime freshness observations across machines.

A bundle summarizes current local captures. Its statements are useful inspection
leads, but its ordinal lists do not establish execution, a reviewed contrast,
or continuity. Only the original receipt can add measured credit.
"""
import json
from pathlib import Path

from cell_review import canonical, sha, unique_fields

SCHEMA = 'eveos.dex.freshness-observations.v1'
CACHE_SCHEMA = 'eveos.dex.statement-measurements-cache.v1'
CACHE_PATH = Path('data/runtime/dex-cells/measurements-cache.json')


def measurement_cache_key(sensor):
    if sensor is not None:
        return sha(canonical(sensor.identity))
    import sys
    flow = sha(Path(__file__).with_name('flow_evidence.py').read_bytes().replace(b'\r\n', b'\n'))
    return sha(canonical(dict(python=list(sys.version_info[:3]), parser=None, flow=flow)))


def load_measurement_cache(repo, key):
    path = Path(repo) / CACHE_PATH
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        if isinstance(data, dict) and data.get('schema') == CACHE_SCHEMA and data.get('key') == key:
            entries = data.get('entries')
            if isinstance(entries, dict):
                return entries
    except (OSError, ValueError):
        pass
    return {}


def save_measurement_cache(repo, key, entries):
    path = Path(repo) / CACHE_PATH
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix('.json.tmp')
        tmp.write_text(json.dumps(dict(schema=CACHE_SCHEMA, key=key, entries=entries), separators=(',', ':')), encoding='utf-8')
        tmp.replace(path)
    except OSError:
        pass


def pack_measurement(data):
    dead = [u['ordinal'] for u in data['units'] if u['observation'] == 'DIRECTLY_UNREACHABLE']
    digest = sha(canonical(data)) if data['sites'] else None
    return dict(sites=data['sites'], state=data['state'], limitation=data.get('limitation'),
                witnesses=data.get('witnesses', []), dead=dead, sha=digest)


def unpack_measurement(cached):
    return dict(sites=cached['sites'], state=cached['state'], limitation=cached.get('limitation'),
                witnesses=cached.get('witnesses', []), deadOrdinals=cached.get('dead', []),
                measurementSha256=cached.get('sha'))


def cached_measurements(snap, eligible, parser, full_paths, sensor_cls, batch_blobs_fn, limit, py_sites_fn):
    """Yield exact statement measurements, reusing OID cache entries when full_paths is specified."""
    sensor = sensor_cls(parser) if parser and eligible else None
    use_cache = full_paths is not None
    key = measurement_cache_key(sensor) if (use_cache and eligible) else None
    cache = load_measurement_cache(snap.repo, key) if key else {}
    pending, dirty, need_full = [], False, set(full_paths or ())
    for entry in eligible:
        ck = f"{entry.oid}:{Path(entry.path).suffix.lower()}:{snap.classes[entry.path][1]}"
        if use_cache and entry.path not in need_full and ck in cache:
            yield entry.path, unpack_measurement(cache[ck])
        else:
            pending.append((entry, ck))
    for start in range(0, len(pending), 256):
        chunk = pending[start:start+256]
        blobs = batch_blobs_fn(snap.repo, [e for e, _ in chunk], limit, lambda _, raw: raw)
        if sensor:
            sensor.jobs.clear(); sensor.results.clear()
            for entry, _ in chunk:
                sensor.add(entry, blobs[entry.oid])
            batch = sensor.finish()
        else:
            batch = {}
            for entry, _ in chunk:
                try:
                    batch[entry.path] = sensor_cls._report('python', py_sites_fn(blobs[entry.oid].decode('utf-8-sig'), include_units=True))
                except UnicodeError:
                    batch[entry.path] = dict(sites=0, units=[], state='nontext')
        for entry, ck in chunk:
            data = batch[entry.path]
            if use_cache and 'units' in data and entry.path not in need_full:
                packed = pack_measurement(data)
                cache[ck], dirty = packed, True
                data['measurementSha256'] = packed['sha']
            yield entry.path, data
    if dirty and key:
        save_measurement_cache(snap.repo, key, cache)


def export(out, commit, runtime, revisions):
    cells = {}
    for path, row in sorted(runtime.items()):
        receipts = [r for r in row.get('receipts', []) if r.get('continuity') == 'CURRENT_CAPTURE'
                    and r.get('captureCommit') == commit]
        hits = {n for receipt in receipts for n in receipt['sites']}
        effects = {n for receipt in receipts for n in receipt.get('verifiedEffects', [])}
        if path in revisions and hits:
            cells[path] = dict(revision=revisions[path], hits=sorted(hits), effects=sorted(effects & hits),
                               fixtures=sorted({r['fixture'] for r in receipts}))
    data = dict(schema=SCHEMA, commit=commit, cells=cells)
    Path(out).write_text(json.dumps(data, sort_keys=True, indent=1) + '\n', encoding='utf-8')
    return dict(cells=len(cells))


def merge(runtime, snap, bundle):
    raw = Path(bundle).read_bytes()
    data = json.loads(raw, object_pairs_hook=unique_fields)
    if not isinstance(data, dict) or data.get('schema') != SCHEMA or not isinstance(data.get('cells'), dict):
        raise ValueError('Not a DEX freshness observations bundle')
    if not isinstance(data.get('commit'), str):
        raise ValueError('Shared observations require a commit')
    digest, accepted, stale = sha(raw), [], 0
    for path, cell in data['cells'].items():
        if not isinstance(cell, dict) or not isinstance(cell.get('revision'), str):
            raise ValueError('Invalid freshness cell')
        entry = snap.by_path.get(path)
        if data['commit'] != snap.commit or entry is None or entry.oid != cell['revision']:
            stale += 1
            continue
        for key in ('hits', 'effects'):
            values = cell.get(key)
            if (not isinstance(values, list) or any(type(n) is not int or n < 1 for n in values)
                    or len(set(values)) != len(values)):
                raise ValueError('Expected distinct positive statement ordinals')
        if not set(cell['effects']).issubset(cell['hits']):
            raise ValueError('A shared effect needs a matching hit in the same bundle')
        accepted.append((path, cell))
    # Validate the entire import before changing any in-memory evidence.
    for path, cell in accepted:
        row = runtime.setdefault(path, dict(hits=set(), receipts=[], effects={}, controls=[]))
        row['receipts'].append(dict(fixture='bundle', sha256=digest, captureCommit=data['commit'],
                                    continuity='REPORTED_ONLY', reportedSites=sorted(cell['hits']),
                                    reportedEffects=sorted(cell['effects'])))
    return dict(accepted=len(accepted), stale=stale)
