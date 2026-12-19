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
from collections import Counter, defaultdict

from server_modules.eve_state_store_transaction import CHUNK, MAX_ENTRIES, MAX_BYTES, exists, ordinary, read_stable_file, require, stamp

from server_modules.eve_state_store_detached import FILENAME, protect_detached_rewrite, representation_version
from server_modules.eve_state_store_transaction import Transaction, root_lock
from server_modules.eve_state_store_files_shared import build_bookmark_filename, folder_name
from server_modules.eve_state_store_files_folders import build_bookmark_folder_dirname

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


def raw_owner_files(root):
    todo = [root]; count = total = 0
    while todo:
        folder = todo.pop(); ordinary(folder)
        with os.scandir(folder) as entries:
            for entry in entries:
                file = Path(entry.path); count += 1
                require(count <= MAX_ENTRIES, 'Raw guard entry budget')
                if entry.is_dir(follow_symlinks=False): ordinary(file); todo.append(file); continue
                total += ordinary(file, False).st_size
                require(total <= MAX_BYTES, 'Raw guard byte budget')
                rel = file.relative_to(root)
                yield file, rel, layout(rel.parts)


def guard_rewrite(root, stage, *, full):
    if not exists(root): return
    ordinary(root); ordinary(stage)
    protect_detached_rewrite(root, stage, full=full)
    for old, rel, spec in raw_owner_files(root):
        new = stage/rel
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


def _exact_text(value):
    return value if isinstance(value, str) and value and value.strip() == value else None


def _layout_record(raw, spec):
    return raw if isinstance(raw, dict) and raw.get(spec[0]) == spec[1] else {}


def _owner_location(cursor, rows, counts):
    # Physical containment and the writer's declared owner data both matter.
    folders = []
    while cursor.parent.name == 'folders':
        folders.append(cursor)
        cursor = cursor.parent.parent
    if cursor.parent.name != 'cards':
        return None
    card = rows.get(cursor/'card.json', {})
    ws_dir = cursor.parent.parent
    workspace = rows.get(ws_dir/'tab.json', {})
    ws, cat = _exact_text(workspace.get('id')), _exact_text(card.get('categoryName'))
    if (not ws or not cat or card.get('workspaceId') != ws or card.get('bookmarkFolder') != 'entries'
            or card.get('folderRoot') != 'folders' or cursor.name != folder_name(cat, 'card')
            or counts.get((CARD,ws,cat)) != 1):
        return None
    # All workspace ancestors must exist; do not derive IDs from the slug.
    while ws_dir != Path('tabs'):
        record = rows.get(ws_dir/'tab.json', {})
        key, name = _exact_text(record.get('id')), _exact_text(record.get('name'))
        if (not key or not name or ws_dir.parent.name != 'tabs'
                or counts.get((TAB,key)) != 1 or ws_dir.name != folder_name(f"{key}-{name}", key)):
            return None
        if ws_dir.parent != Path('tabs'):
            owner = rows.get(ws_dir.parent.parent/'tab.json', {})
            children = owner.get('subTabs')
            if not isinstance(children,list) or sum(isinstance(child,dict) and child.get('id')==key for child in children)!=1:
                return None
        ws_dir = ws_dir.parent.parent if ws_dir.parent != Path('tabs') else Path('tabs')
    parent = None
    for current in reversed(folders):
        folder = rows.get(current/'folder.json', {})
        target = _exact_text(folder.get('id'))
        if (not target or folder.get('workspaceId')!=ws or folder.get('categoryName')!=cat
                or folder.get('parentId')!=parent or counts.get((FOLDER,ws,cat,target))!=1
                or current.name!=build_bookmark_folder_dirname(folder)):
            return None
        parent = target
    return ws,cat,parent


def _physical_card_folder_observations(rows, counts, untyped):
    # Keep component tuples; never concatenate a legacy Quick Pins key.
    markers = defaultdict(list)
    for path,record in rows.items():
        spec = layout(path.parts)
        if spec not in (CARD,FOLDER):
            continue
        ws,cat = _exact_text(record.get('workspaceId')), _exact_text(record.get('categoryName'))
        fid = _exact_text(record.get('id')) if spec==FOLDER else None
        if ws and cat and (spec==CARD or fid):
            markers[('folder' if spec==FOLDER else 'card',ws,cat,fid)].append(path)
    result=[]
    for (kind,ws,cat,fid),paths in sorted(markers.items()):
        state='AMBIGUOUS' if len(paths)>1 else 'UNRESOLVED'
        if len(paths)==1 and not untyped and _owner_location(paths[0].parent,rows,counts)==(ws,cat,fid):
            state='OBSERVED'
        result.append(dict(targetType=kind,workspaceId=ws,categoryName=cat,folderId=fid,
                           state=state,recognizedPhysicalRecords=len(paths)))
    return result


def observe_detached_target_owners(detached, expected_fingerprint):
    """Inspect exact physical owner evidence from an already detached Store copy.

    No selection, repair, write, or target authority. A returned location is an
    observation, not permission to resolve a live pin or adopt a snapshot.
    """
    detached=Path(detached)
    txn=Transaction(detached)
    with root_lock(detached):
        require(not exists(txn.control), 'Detached owner transaction held')
        require(expected_fingerprint is not None and txn.snapshot(detached)==expected_fingerprint,
                'Detached bookmark fingerprint changed')
        header = _layout_record(_json(detached/'_meta'/'store.json'), FIXED[('_meta','store.json')])
        require(bool(header), 'Unsupported detached Store layout')
        representation_version(header)
        ordinary(detached/'tabs')
        counts, targets, parents = Counter(), defaultdict(list), {}
        untyped=0
        for file,rel,spec in raw_owner_files(detached):
            if spec in (TAB,CARD,FOLDER):
                record=_layout_record(_json(file),spec)
                parents[rel]=record
                own=(record.get('id'),) if spec==TAB else (record.get('workspaceId'),record.get('categoryName'))
                if spec==FOLDER: own+= (record.get('id'),)
                if all(_exact_text(value) for value in own): counts[(spec,*own)]+=1
                else: untyped+=1  # An unrecognized owner marker cannot prove uniqueness.
            elif spec==BOOKMARK:
                record=_layout_record(_json(file),BOOKMARK)
                bookmark=record.get('bookmark')
                key=_exact_text(bookmark.get('id')) if isinstance(bookmark,dict) else None
                if key and _extensions(record,BOOKMARK) is not None: targets[key].append((rel,bookmark))
                else: untyped+=1
            elif spec is None and rel.parts[0].casefold()=='tabs':
                untyped+=1  # Unsupported owner layout, never an inferred target.
        result={}
        for target,records in sorted(targets.items()):
            locations=[]
            for rel,bookmark in records:
                location=_owner_location(rel.parent.parent,parents,counts)
                if (location is not None
                        and (bookmark.get('workspace'),bookmark.get('category'),bookmark.get('folderId'))==location
                        and rel.name==build_bookmark_filename(bookmark,category_name=location[1])):
                    locations.append(dict(workspaceId=location[0],categoryName=location[1],folderId=location[2]))
            locations.sort(key=lambda row:(row['workspaceId'],row['categoryName'],row['folderId'] or ''))
            # Never drop a competing physical definition before checking ancestry.
            state = 'UNRESOLVED'
            if len(locations) == len(records):
                state = 'AMBIGUOUS' if len(records)>1 else 'OBSERVED' if not untyped else 'UNRESOLVED'
            result[target]=dict(state=state,recognizedPhysicalRecords=len(records),locations=locations)
        require(not exists(txn.control) and txn.snapshot(detached)==expected_fingerprint,
                'Detached bookmark observation changed')
        owners=_physical_card_folder_observations(parents,counts,untyped)
        return dict(fingerprint=expected_fingerprint,targets=result,typedPhysicalOwners=owners,
                    legacyKeyCompatibility='NOT_EVALUATED',untypedRecords=untyped,authority='NOT_ASSERTED')
