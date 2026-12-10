"""Conservative raw-file preservation for the canonical logical store writer.

Called inside the existing transaction lock after logical stage readback and
before the stage fingerprint/promotion. Root-level opaque ordinary files are
carried forward only for full-store saves; unknown nested data and collisions
hold the save instead. No directory migration or opaque JSON interpretation.
"""
import hashlib
import json
import os
from pathlib import Path

from server_modules.eve_state_store_transaction import CHUNK, MAX_ENTRIES, MAX_BYTES, exists, ordinary, read_stable_file, require, stamp

from server_modules.eve_state_store_detached import FILENAME, protect_detached_rewrite

MAX_JSON = 64 * 1024 * 1024
FIXED = {
    ('_meta', 'store.json'): ('format', 'eveos.modular-state.v1', 'version updatedAt activeWorkspace workspaces'),
    ('_meta', 'pins.json'): ('schema', 'eveos.quick-pins.v1', 'pins'),
    ('_meta', 'audioflix.json'): ('schema', 'eveos.audioflix.v1', 'state'),
    ('knowledge', 'scoped-storage.json'): ('schema', 'eveos.knowledge.v1', 'scopedStorage'),
}
TAB = ('schema', 'eveos.tab.v1', None)  # Open workspace metadata.
CARD = ('schema', 'eveos.card.v2', 'workspaceId categoryName title dataType libraryFolderView clickBehaviorMode bookmarkFolder bookmarkCount folderRoot folderCount')
FOLDER = ('schema', 'eveos.bookmark-folder.v1', 'workspaceId categoryName id parentId name order createdAt updatedAt clickBehaviorMode taskMode')
UNLINKED = ('schema', 'eveos.card-library-unlinked.v1', 'workspaceId categoryName entries')
BOOKMARK = ('schema', 'eveos.bookmark.v1', 'bookmark library')


def layout(parts):
    if parts in FIXED: return FIXED[parts]
    if parts == ('_meta', 'config.json'): return ('', '', None)
    if parts == ('.eve-generation.json',): return ('schema', 1, 'revision')
    rest = parts
    if len(rest) < 3 or rest[0] != 'tabs': return None
    while len(rest) >= 2 and rest[0] == 'tabs': rest = rest[2:]
    if rest == ('tab.json',): return TAB
    if len(rest) < 3 or rest[0] != 'cards': return None
    rest = rest[2:]
    if rest == ('card.json',): return CARD
    if rest == ('_library-unlinked.json',): return UNLINKED
    nested = False
    while len(rest) >= 2 and rest[0] == 'folders':
        nested = True; rest = rest[2:]
    if nested and rest == ('folder.json',): return FOLDER
    if len(rest) == 2 and rest[0] == 'entries' and rest[1].endswith('.json'): return BOOKMARK
    return None


def _unique(pairs):
    out = {}
    for k, v in pairs:
        if k in out: raise ValueError('Duplicate JSON key')
        out[k] = v
    return out


def _nonfinite(value):
    raise ValueError('Nonfinite JSON number')


def _json(path):
    if not exists(path): return None
    before = stamp(ordinary(path, False))
    if before[2] > MAX_JSON: return None
    with read_stable_file(path, before, 'Raw guard file identity changed', 'Raw guard file changed') as fp:
        data = fp.read(before[2] + 1)
        require(len(data) == before[2], 'Raw guard file changed')
    try: return json.loads(data.decode('utf8'), object_pairs_hook=_unique, parse_constant=_nonfinite)
    except (UnicodeError, ValueError, RecursionError): return None


def _digest(path, target=None):
    before = stamp(ordinary(path, False)); h = hashlib.sha256(); length = 0
    with read_stable_file(path, before, 'Opaque file identity changed', 'Opaque file changed') as fp:
        while True:
            data = fp.read(CHUNK)
            if not data: break
            length += len(data); require(length <= before[2], 'Opaque file grew')
            h.update(data)
            if target is not None: target.write(data)
        require(length == before[2], 'Opaque file changed')
    return length, h.hexdigest()


def _equal(a, b):
    return json.dumps(a, sort_keys=True, separators=(',', ':'), allow_nan=False) == json.dumps(b, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _extensions(value, spec):
    key, schema, fields = spec
    if not isinstance(value, dict) or (key and (key not in value or not _equal(value[key], schema))): return None
    if fields is None: return {}  # Open logical config/workspace data, not fixed envelope.
    expected = set(fields.split()) | {key}
    if not expected <= set(value): return None
    extra = {k: v for k, v in value.items() if k not in expected}
    if spec == BOOKMARK:
        library = value.get('library')
        if not isinstance(value.get('bookmark'), dict) or not isinstance(library, dict) or not {'linked','connection','entry'} <= set(library): return None
        extra = {'envelope':extra, 'library':{k:v for k,v in library.items() if k not in {'linked','connection','entry'}}}
        if not any(extra.values()): extra = {}
    return extra


def guard_rewrite(root, stage, *, full):
    if not exists(root): return
    ordinary(root); ordinary(stage)
    protect_detached_rewrite(root, stage, full=full)
    todo = [root]; count = total = 0
    while todo:
        folder = todo.pop(); ordinary(folder)
        with os.scandir(folder) as entries:
            for entry in entries:
                old = Path(entry.path); count += 1
                require(count <= MAX_ENTRIES, 'Raw guard entry budget')
                if entry.is_dir(follow_symlinks=False): ordinary(old); todo.append(old); continue
                total += ordinary(old, False).st_size
                require(total <= MAX_BYTES, 'Raw guard byte budget')
                rel = old.relative_to(root); new = stage/rel; spec = layout(rel.parts)
                if rel.parts == ("_meta", FILENAME):
                    # Version and exact scoped preservation were checked above.
                    continue
                if spec is not None:
                    extra = _extensions(_json(old), spec)
                    if extra is not None:
                        if not extra: continue
                        require(exists(new), 'Extended record removal held: '+rel.as_posix())
                        require(_equal(_extensions(_json(new), spec), extra), 'Unknown envelope field change held: '+rel.as_posix())
                        continue
                # Never reinterpret malformed/foreign data at a managed path.
                # Only root-level files ignored by the legacy reader can be
                # copied into a full logical replacement automatically.
                if full and spec is None and len(rel.parts) == 1 and not exists(new):
                    with new.open('xb') as fp: previous = _digest(old, fp)
                    require(_digest(new) == previous, 'Opaque carry-forward mismatch: '+rel.as_posix())
                else:
                    require(exists(new) and _digest(new) == _digest(old), 'Opaque file change held: '+rel.as_posix())
