"""Exact Git-blob OID cache for DEX per-blob static extractions.

Every entry is keyed by (kind, analyzer_version, blob_oid). Unchanged blobs pass
through without re-parsing ASTs, re-hashing 12-line duplicate windows, or re-scanning
tokens, while any modified blob or analyzer edit recomputes immediately.
Set DEX_NO_BLOB_CACHE=1 to bypass the cache (for cold parity verification).
"""
import array
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import struct
import sys
import zlib

CACHE_PATH = Path('data/runtime/dex-cells/blob-cache.sqlite')
_VERSIONS = {}


def _ver(kind, *module_names):
    key = (kind, module_names)
    if key not in _VERSIONS:
        here = Path(__file__).resolve().parent
        digest = hashlib.sha256(kind.encode('utf-8'))
        for name in ('dex_blob_cache.py', *module_names):
            digest.update(b'\0' + name.encode('utf-8') + b'\0')
            digest.update((here / name).read_bytes().replace(b'\r\n', b'\n'))
        _VERSIONS[key] = digest.hexdigest()[:16]
    return _VERSIONS[key]


def _safe_repo_cache(repo):
    """Avoid creating untracked data/runtime files inside synthetic git repos lacking .gitignore."""
    base = Path(repo)
    if (base / CACHE_PATH).is_file() or (base / 'data' / 'runtime').is_dir():
        return True
    gi = base / '.gitignore'
    try:
        return gi.is_file() and 'data/runtime' in gi.read_text(encoding='utf-8', errors='ignore')
    except OSError:
        return False


@contextmanager
def _connect(repo, *, safe_only=False):
    if os.environ.get('DEX_NO_BLOB_CACHE') == '1' or not repo or (safe_only and not _safe_repo_cache(repo)):
        yield None
        return
    path = Path(repo) / CACHE_PATH
    conn = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(path), timeout=5.0)
        conn.execute('PRAGMA synchronous = NORMAL')
        conn.execute(
            'CREATE TABLE IF NOT EXISTS blobs ('
            'kind TEXT NOT NULL, ver TEXT NOT NULL, oid TEXT NOT NULL, val BLOB NOT NULL, '
            'PRIMARY KEY (kind, ver, oid)) WITHOUT ROWID')
        yield conn
    except (OSError, sqlite3.Error):
        yield None
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass


def _load(conn, kind, ver):
    if conn is None:
        return {}
    try:
        return dict(conn.execute('SELECT oid, val FROM blobs WHERE kind = ? AND ver = ?', (kind, ver)))
    except sqlite3.Error:
        return {}


def _store(conn, kind, ver, rows):
    if conn is None or not rows:
        return
    try:
        with conn:
            conn.executemany(
                'INSERT OR REPLACE INTO blobs (kind, ver, oid, val) VALUES (?, ?, ?, ?)',
                [(kind, ver, oid, val) for oid, val in rows.items()])
    except sqlite3.Error:
        pass


def pack_dup_blob(line_nums, digests):
    """Pack per-blob non-trivial line numbers and 16-byte window MD5 digests."""
    if not digests:
        return b''
    arr = array.array('I', line_nums)
    if arr.itemsize != 4:
        return struct.pack('<I', len(line_nums)) + struct.pack(f'<{len(line_nums)}I', *line_nums) + b''.join(digests)
    if sys.byteorder != 'little':
        arr.byteswap()
    return struct.pack('<I', len(line_nums)) + arr.tobytes() + b''.join(digests)


def unpack_dup_blob(raw, window):
    """Yield (k, digest_bytes, line_tuple) matching analyzer_evidence.duplicates()."""
    if not raw:
        return
    m = struct.unpack_from('<I', raw, 0)[0]
    nums = struct.unpack_from(f'<{m}I', raw, 4)
    off = 4 + 4 * m
    for k in range(m - window + 1):
        yield k, raw[off:off + 16], nums[k:k + window]
        off += 16


def _oid(snap, path):
    by_path = getattr(snap, 'by_path', None)
    entry = by_path.get(path) if isinstance(by_path, dict) else None
    return getattr(entry, 'oid', None)


def dup_windows(snap, paths, window, extract_fn, max_group=6):
    """Return digest -> {(path, k, line_tuple)} for digests shared by 2..max_group files."""
    ver = _ver('dup', 'analyzer_evidence.py')
    with _connect(getattr(snap, 'repo', None)) as conn:
        cached = _load(conn, 'dup', ver)
        added = {}
        raw_by_path = []
        # Pass 1: find digests present in 2..max_group distinct files without allocating line spans.
        first_owner = {}
        shared_owners = {}
        too_common = set()
        for path in paths:
            oid = _oid(snap, path)
            raw = cached.get(oid) if oid else None
            if raw is None and oid:
                raw = added.get(oid)
            if raw is None:
                line_nums, digests = extract_fn(snap.text[path])
                raw = pack_dup_blob(line_nums, digests)
                if oid:
                    added[oid] = raw
            if not raw:
                continue
            raw_by_path.append((path, raw))
            m = struct.unpack_from('<I', raw, 0)[0]
            off = 4 + 4 * m
            end = len(raw)
            while off < end:
                d = raw[off:off + 16]
                off += 16
                if d in too_common:
                    continue
                owners = shared_owners.get(d)
                if owners is not None:
                    owners.add(path)
                    if len(owners) > max_group:
                        del shared_owners[d]
                        too_common.add(d)
                else:
                    prev = first_owner.get(d)
                    if prev is None:
                        first_owner[d] = path
                    elif prev != path:
                        shared_owners[d] = {prev, path}
        _store(conn, 'dup', ver, added)

    if not shared_owners:
        return {}
    # Pass 2: unpack line spans only for files participating in shared digests (~1% of windows).
    hot_paths = set().union(*shared_owners.values())
    out = {d: set() for d in shared_owners}
    for path, raw in raw_by_path:
        if path not in hot_paths:
            continue
        m = struct.unpack_from('<I', raw, 0)[0]
        nums = struct.unpack_from(f'<{m}I', raw, 4)
        off = 4 + 4 * m
        for k in range(m - window + 1):
            d = raw[off:off + 16]
            off += 16
            bucket = out.get(d)
            if bucket is not None:
                bucket.add((path, k, nums[k:k + window]))
    return out


def cached_tokens(snap, extract_fn):
    """Populate token -> {paths} using OID-cached per-blob token sets."""
    ver = _ver('tok', 'analyzer_evidence.py')
    with _connect(getattr(snap, 'repo', None)) as conn:
        cached = _load(conn, 'tok', ver)
        added = {}
        occurrences = {}
        for path, text in snap.text.items():
            oid = _oid(snap, path)
            raw = cached.get(oid) if oid else None
            if raw is None and oid:
                raw = added.get(oid)
            if raw is None:
                toks = extract_fn(text)
                raw = '\n'.join(toks).encode('utf-8')
                if oid:
                    added[oid] = raw
            if not raw:
                continue
            for token in raw.decode('utf-8').split('\n'):
                bucket = occurrences.get(token)
                if bucket is None:
                    occurrences[token] = {path}
                else:
                    bucket.add(path)
        _store(conn, 'tok', ver, added)
    return occurrences


def cached_py_inspect_raw(repo, items, extract_fn):
    """Cache pure Python AST import/def extraction by blob OID (resolved against paths by caller)."""
    ver = _ver('pyinsp', 'awareness.py', 'relationships.py')
    with _connect(repo, safe_only=True) as conn:
        cached = _load(conn, 'pyinsp', ver)
        added, out = {}, {}
        for oid, text in items:
            raw = cached.get(oid) or added.get(oid)
            if raw is None:
                data = extract_fn(text)
                raw = json.dumps(data, separators=(',', ':')).encode('utf-8')
                added[oid] = raw
            out[oid] = json.loads(raw.decode('utf-8'))
        _store(conn, 'pyinsp', ver, added)
    return out


def cached_browser_roles(repo, items, extract_fn):
    """Cache pure literal_browser_roles(path, text) by (oid, path)."""
    ver = _ver('brole', 'awareness.py', 'relationships.py')
    with _connect(repo, safe_only=True) as conn:
        cached = _load(conn, 'brole', ver)
        added, out = {}, {}
        for oid, path, text in items:
            key = f'{oid}:{path}'
            raw = cached.get(key) or added.get(key)
            if raw is None:
                roles, flags = extract_fn(path, text)
                data = [[list(r) for r in sorted(roles)], sorted(flags)]
                raw = json.dumps(data, separators=(',', ':')).encode('utf-8')
                added[key] = raw
            parsed = json.loads(raw.decode('utf-8'))
            out[key] = ({tuple(r) for r in parsed[0]}, set(parsed[1]))
        _store(conn, 'brole', ver, added)
    return out


def cached_checkout_graph(repo, tree, ver_tag, build_fn):
    """Cache exact no-query, no-operations CheckoutView (graph, test_assets) by Git tree OID."""
    ver = _ver('cgraph:' + ver_tag, 'awareness.py', 'relationships.py', 'checkout_discovery.py')
    with _connect(repo, safe_only=True) as conn:
        if conn is not None:
            try:
                row = conn.execute('SELECT val FROM blobs WHERE kind = ? AND ver = ? AND oid = ?',
                                   ('cgraph', ver, tree)).fetchone()
                if row:
                    data = json.loads(zlib.decompress(row[0]).decode('utf-8'))
                    return data['graph'], data['testAssets']
            except (sqlite3.Error, ValueError, zlib.error):
                pass
        graph, test_assets = build_fn()
        if conn is not None:
            try:
                blob = zlib.compress(json.dumps({'graph': graph, 'testAssets': test_assets},
                                                separators=(',', ':')).encode('utf-8'), level=1)
                with conn:
                    conn.execute('DELETE FROM blobs WHERE kind = ? AND oid != ?', ('cgraph', tree))
                    conn.execute('INSERT OR REPLACE INTO blobs (kind, ver, oid, val) VALUES (?, ?, ?, ?)',
                                 ('cgraph', ver, tree, blob))
            except sqlite3.Error:
                pass
        return graph, test_assets


def staged_new_duplicates(repo, staged_texts, extract_fn, *, window=12, min_shared=8, max_group=6):
    """Fast advisory check: detect brand-new duplicate window overlaps introduced by staged files."""
    if not staged_texts:
        return []
    ver = _ver('dup', 'analyzer_evidence.py')
    staged_digests = {}
    for path, text in staged_texts.items():
        _, digs = extract_fn(text)
        if len(digs) >= min_shared:
            staged_digests[path] = set(digs)
    if not staged_digests:
        return []
    findings = []
    paths = sorted(staged_digests)
    for i, a in enumerate(paths):
        for b in paths[i + 1:]:
            shared = len(staged_digests[a] & staged_digests[b])
            if shared >= min_shared:
                findings.append((a, b, shared))
    all_staged = set().union(*staged_digests.values())
    with _connect(repo) as conn:
        cached = _load(conn, 'dup', ver)
    if not cached:
        return findings
    # Compare staged files against HEAD tracked blobs already in SQLite cache.
    import subprocess
    tree_out = subprocess.run(['git', '-C', str(repo), 'ls-tree', '-r', 'HEAD'],
                              capture_output=True, text=True).stdout.splitlines()
    for line in tree_out:
        meta, _, path = line.partition('\t')
        if not path or path in staged_digests:
            continue
        parts = meta.split()
        if len(parts) < 3:
            continue
        raw = cached.get(parts[2])
        if not raw:
            continue
        m = struct.unpack_from('<I', raw, 0)[0]
        off = 4 + 4 * m
        peer_digs = {raw[i:i + 16] for i in range(off, len(raw), 16)}
        if not (peer_digs & all_staged):
            continue
        for spath, sdigs in staged_digests.items():
            shared = len(sdigs & peer_digs)
            if shared >= min_shared:
                findings.append((spath, path, shared))
    findings.sort(key=lambda x: (-x[2], x[0], x[1]))
    return findings[:12]


def cached_python_defs(snap, paths, extract_fn):
    """Return {path: (parseable, [(name, local_count), ...])} cached by blob OID."""
    ver = _ver('pysym', 'analyzer_evidence.py')
    with _connect(getattr(snap, 'repo', None)) as conn:
        cached = _load(conn, 'pysym', ver)
        added = {}
        out = {}
        for path in paths:
            oid = _oid(snap, path)
            raw = cached.get(oid) if oid else None
            if raw is None and oid:
                raw = added.get(oid)
            if raw is None:
                data = extract_fn(snap.text[path])
                raw = json.dumps(data, separators=(',', ':')).encode('utf-8')
                if oid:
                    added[oid] = raw
            out[path] = json.loads(raw.decode('utf-8'))
        _store(conn, 'pysym', ver, added)
    return out


def cached_reexports(snap, paths, extract_fn):
    """Return {path: bool} for reexport_only(path, text), cached by (oid, suffix)."""
    ver = _ver('reexp', 'freshness.py')
    with _connect(getattr(snap, 'repo', None)) as conn:
        cached = _load(conn, 'reexp', ver)
        added = {}
        out = {}
        for path in paths:
            text = snap.text.get(path)
            if not text or not path.endswith(('.py', '.js', '.mjs', '.cjs')):
                out[path] = False
                continue
            oid = _oid(snap, path)
            suffix = path.rsplit('.', 1)[-1]
            key = f'{oid}:{suffix}' if oid else None
            raw = cached.get(key) if key else None
            if raw is None and key:
                raw = added.get(key)
            if raw is None:
                raw = b'1' if extract_fn(path, text) else b'0'
                if key:
                    added[key] = raw
            out[path] = raw == b'1'
        _store(conn, 'reexp', ver, added)
    return out


def cached_linear_changes(repo, commit, origins, limit=512):
    """Resolve linear_changes(repo, origin, commit, limit) for many origins with one rev-list and SQLite cache."""
    from snapshot import git
    if not origins:
        return {}
    ver = _ver('linchg', 'historical_qualification_evidence.py')
    result = {}
    missing = []
    with _connect(repo) as conn:
        cached = _load(conn, 'linchg', ver)
        for origin in sorted(set(origins)):
            if origin == commit:
                result[origin] = set()
                continue
            key = f'{origin}:{commit}:{limit}'
            raw = cached.get(key)
            if raw is not None:
                parsed = json.loads(raw.decode('utf-8'))
                result[origin] = None if parsed is None else set(parsed)
            else:
                missing.append(origin)
        if missing:
            try:
                history = git(repo, 'rev-list', '--first-parent', '--parents', f'--max-count={limit + 1}',
                              commit, '--').decode('ascii').splitlines()
            except Exception:
                history = []
            linear_ancestors = set()
            expected = commit
            for line in history:
                c, *parents = line.split()
                if c != expected:
                    break
                linear_ancestors.add(c)
                if len(parents) != 1:
                    break
                expected = parents[0]
            added = {}
            for origin in missing:
                if origin in linear_ancestors:
                    try:
                        raw_out = git(repo, 'log', '--format=', '--no-show-signature', '--no-notes',
                                      '--full-history', '--no-ext-diff', '--no-renames', '--ignore-submodules=none',
                                      '--name-only', '-z', f'{origin}..{commit}', '--')
                        changed = {p.decode('utf-8') for p in raw_out.split(b'\0') if p}
                    except Exception:
                        changed = None
                else:
                    changed = None
                result[origin] = changed
                added[f'{origin}:{commit}:{limit}'] = json.dumps(
                    None if changed is None else sorted(changed), separators=(',', ':')).encode('utf-8')
            _store(conn, 'linchg', ver, added)
    return result
