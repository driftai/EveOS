"""Opt-in full-store facade. Scoped operations remain held until merge qualification."""
import json
import hashlib
import threading
from contextlib import contextmanager, ExitStack
import os
import shutil
import tempfile
from pathlib import Path
from uuid import uuid4

from server_modules.eve_state_store_transaction import (
    Transaction, UncertainTransaction, StaleGeneration, InvalidCategoryRepresentation,
    ordinary, exists, read_stable_file, require, root_lock, stamp,
)
from server_modules.eve_state_store_transaction_service import TransactionalStore, parse_wire_generation
from server_modules.eve_state_store_transaction_dispatch import legacy_startup, dispatch_get, dispatch_post

from server_modules.eve_state_store_detached import FIELD as DETACHED, exact_wire, validate_detached

SCOPE = ('store', '', '', '', '')
SECTIONS = {'bookmarks', 'library', 'knowledge', 'audioflix', DETACHED}


def preserve(expected, actual, path='state'):
    """Conservative loss detector; generated defaults are allowed, lost input is not.

    Links/connections are keyed collections. Other lists retain order. This is
    deliberately stricter than legacy normalization, not a general schema validator.
    """
    if isinstance(expected, dict):
        require(isinstance(actual, dict), 'Readback type mismatch: '+path)
        for key, value in expected.items():
            require(key in actual, 'Readback missing field: '+path+'.'+key)
            preserve(value, actual[key], path+'.'+key)
    elif isinstance(expected, list):
        require(isinstance(actual, list) and len(expected) == len(actual), 'Readback list mismatch: '+path)
        if path in ('state.bookmarks.links', 'state.library.connections'):
            def keyed(items):
                require(all(isinstance(x, dict) and isinstance(x.get('id'), str) and x['id'] for x in items), 'Missing record identity: '+path)
                values = {x['id']: x for x in items}
                require(len(values) == len(items), 'Duplicate record identity: '+path)
                return values
            a, b = keyed(expected), keyed(actual)
            require(set(a) == set(b), 'Readback identity mismatch: '+path)
            for key in a:
                preserve(a[key], b[key], path+'[]')
        else:
            for a, b in zip(expected, actual):
                preserve(a, b, path+'[]')
    else:
        require(type(expected) is type(actual) and expected == actual, 'Readback value mismatch: '+path)


def validate_payload(payload):
    require(isinstance(payload, dict) and set(payload) <= SECTIONS | {'metadata'}, 'Unsupported full-store payload')
    for section, fields in {'bookmarks': {'links': list, 'config': dict, 'folders': dict, 'pins': list},
                            'library': {'categories': dict, 'connections': list},
                            'knowledge': {'scopedStorage': dict}}.items():
        value = payload.get(section)
        require(isinstance(value, dict) and all(isinstance(value.get(k), typ) for k, typ in fields.items()), 'Incomplete full-store payload: '+section)
    require(isinstance(payload.get('audioflix'), dict), 'Explicit AudioFlix section required in full-store gate')
    metadata = payload.get('metadata', {})
    require(isinstance(metadata, dict) and all(metadata.get(k) in (None, '', 'store') for k in ('type','layer')), 'Scoped payload held')
    validate_detached(payload)

    # The disk representation uses canonical workspace::category identities.
    # Do not rewrite aliases, merge colliding buckets, or resurrect empty deleted tabs.
    from server_modules.eve_state_store_files_shared import parse_scoped_category_key, scoped_key
    from server_modules.eve_state_store_files_workspaces import build_workspaces, prepare_workspace_map
    from server_modules.eve_state_store_io_shared import normalize_bookmark_folders_map
    bookmarks, categories = payload['bookmarks'], payload['library']['categories']
    for key in categories:
        parsed = parse_scoped_category_key(key)
        if not parsed['workspace_id'] or key != scoped_key(parsed['workspace_id'], parsed['category_name']):
            raise InvalidCategoryRepresentation('Library category requires canonical workspace::category identity.')
    if categories:
        workspaces = prepare_workspace_map(bookmarks['links'], build_workspaces(bookmarks['config']),
            categories=categories, folder_trees=normalize_bookmark_folders_map(bookmarks['folders']))
        for key in categories:
            parsed = parse_scoped_category_key(key)
            if parsed['category_name'] not in workspaces.get(parsed['workspace_id'], {}).get('categories', {}):
                raise InvalidCategoryRepresentation('Library category would be omitted by the workspace serializer.')


class FullStoreFacade:
    def __init__(self, *, default, settings, resolve_target, load_settings, read, write, status, lock, scoped_enabled=False, raw_guard=None):
        self.raw_guard = raw_guard
        self.scoped_enabled = scoped_enabled
        self.default, self.settings = Path(default), Path(settings)
        self.resolve_target, self.load_settings = resolve_target, load_settings
        self.read_raw, self.write_raw, self.status_raw = read, write, status
        self.lock = lock
        self.service = None
        self.hold = None
        self._settings_pin = None
        self._settings_local = threading.local()

    def _resolve_selection(self, raw):
        requested, root, selection = self.resolve_target(raw)
        layer = selection.get('layer')
        require(layer == 'store' or (self.scoped_enabled and layer in ('tab','card')), 'Scoped selection held; no scope widening')
        require(raw == requested or (layer == 'card' and raw.name.lower() == 'entries' and raw.parent == requested), 'Ambiguous selection alias')
        require(root.is_absolute() and root.resolve() == root and (requested == root or root in requested.parents), 'Selection outside canonical root')
        identity = tuple(str(selection.get(k) or '') for k in ('layer','workspaceId','categoryName','folderId','bookmarkId'))
        require((layer == 'store' and requested == root and identity == SCOPE) or
                (layer == 'tab' and requested != root and identity[1] and not any(identity[2:])) or
                (layer == 'card' and requested != root and identity[1] and identity[2] and not any(identity[3:])), 'Ambiguous scope')
        if layer != 'store':
            require(exists(raw) and exists(requested), 'Selected directory missing')
            for parent in (raw, *raw.parents):
                ordinary(parent)
                if parent == root: break
            # Admit only canonical tab/card metadata, not resolver guesses or
            # legacy root/cards layouts. The selected path must survive promotion.
            tab = requested if layer == 'tab' else requested.parent.parent
            if layer == 'tab' and tab.name.lower() == 'cards': tab = tab.parent
            require(tab.parent.name.lower() == 'tabs', 'Noncanonical workspace layout')
            tab_file = tab/'tab.json'; ordinary(tab_file, False)
            meta = json.loads(tab_file.read_text(encoding='utf8'))
            require(meta.get('schema') == 'eveos.tab.v1' and meta.get('id') == identity[1], 'Workspace metadata mismatch')
            self._unique_workspace(root, tab, identity[1])
            if layer == 'card':
                require(requested.parent.name.lower() == 'cards', 'Noncanonical card layout')
                card_file = requested/'card.json'; ordinary(card_file, False)
                meta = json.loads(card_file.read_text(encoding='utf8'))
                require(meta.get('schema') == 'eveos.card.v2' and meta.get('workspaceId') == identity[1] and meta.get('categoryName') == identity[2], 'Card metadata mismatch')
                matches=[]
                for child in (tab/'cards').iterdir():
                    if not child.is_dir(): continue
                    ordinary(child); info=child/'card.json'; ordinary(info, False)
                    data=json.loads(info.read_text(encoding='utf8'))
                    if data.get('categoryName') == identity[2]: matches.append(child)
                require(matches == [requested], 'Duplicate card identity')
        selection = dict(selection, requestedPath=str(requested))
        return root, selection, identity

    def _unique_workspace(self, root, tab, workspace):
        pending=[root/'tabs']; matches=[]; count=0
        while pending:
            folder=pending.pop(); ordinary(folder)
            for child in folder.iterdir():
                if not child.is_dir(): continue
                ordinary(child); count+=1
                require(count<=250000, 'Workspace inventory limit exceeded')
                info=child/'tab.json'; ordinary(info, False)
                data=json.loads(info.read_text(encoding='utf8'))
                if data.get('id') == workspace: matches.append(child)
                if exists(child/'tabs'): pending.append(child/'tabs')
        require(matches == [tab], 'Duplicate or noncanonical workspace identity')

    def _candidate(self, value, *, allow_absent=False, current=None):
        raw = Path(value)
        require(raw.is_absolute() and raw.resolve() == raw, 'Explicit canonical path required')
        if not exists(raw):
            require(allow_absent and raw == self.default, 'Missing root held')
        root, selection, identity = self._resolve_selection(raw)
        require(root.parent.is_dir() and self.settings != root and root not in self.settings.parents, 'Unsafe storage root')
        ordinary(root.parent)
        if current is not None:
            require(root == current or (root not in current.parents and current not in root.parents), 'Overlapping store roots held')
        with root_lock(root, timeout=120):
            Transaction(root).recover()
            require(self._resolve_selection(raw) == (root, selection, identity), 'Selection changed during recovery')
            if exists(root):
                ordinary(root)
                require(any((root / n).is_dir() for n in ('tabs','_meta','cards')) or not any(root.iterdir()), 'Not a recognized store root')
            else:
                require(allow_absent and root == self.default, 'Configured root absent')
            service = self._new_service(root, selection, identity)
            service.txn.snapshot(root)
        return service, selection

    def _new_service(self, root, selection, identity):
        def validate(stage, payload):
            self._validate_stage(stage, payload)
            if self.raw_guard is not None: self.raw_guard(root, stage, full=identity == SCOPE)
            if identity != SCOPE:
                self._check_selection(stage, selection, identity, original=root)
                self._check_removed_files(root, stage, selection, identity)
        service = TransactionalStore(root, self._read_copy, self.status_raw, self.write_raw,
                                     validate, bound_generation=True,
                                     selection=identity, selection_epoch=uuid4().hex)
        return service

    def _check_selection(self, root, selection, identity, *, original=None):
        if identity == SCOPE: return
        relative = Path(selection['requestedPath']).relative_to(original or root)
        actual_root, _, actual = self._resolve_selection(root/relative)
        require(actual_root == root and actual == identity, 'Selected scope disappeared or changed')

    def _check_removed_files(self, root, stage, selection, identity):
        # Scoped rewrites must not silently delete opaque files, nor rename
        # unrelated records during normalization. Known selected record deletion
        # remains allowed; the logical guard separately checks submitted data.
        selected = Path(selection['requestedPath'])
        if identity[0] == 'tab' and selected.name.lower() != 'cards': selected = selected/'cards'
        for old in root.rglob('*'):
            if not old.is_file(): continue
            relative = old.relative_to(root)
            if (stage/relative).is_file(): continue
            require(selected in old.parents, 'Unrelated raw file removal held')
            ordinary(old, False)
            require(old.suffix.lower() == '.json' and old.stat().st_size <= 4*1024*1024, 'Opaque file removal held')
            record = json.loads(old.read_text(encoding='utf8'))
            schema = record.get('schema'); parent = old.parent
            if schema == 'eveos.bookmark.v1':
                link = record.get('bookmark') or {}
                require(parent.name == 'entries' and link.get('workspace') == identity[1] and (identity[0] == 'tab' or link.get('category') == identity[2]), 'Unknown bookmark removal held')
            else:
                require((schema,old.name) in {('eveos.card.v2','card.json'),('eveos.bookmark-folder.v1','folder.json'),('eveos.card-library-unlinked.v1','_library-unlinked.json')} and record.get('workspaceId') == identity[1] and (identity[0] == 'tab' or record.get('categoryName') == identity[2]), 'Unknown scoped file removal held')

    def _identity(self):
        return tuple(str(self.selection.get(k) or '') for k in ('layer','workspaceId','categoryName','folderId','bookmarkId'))

    def _project(self, state, identity):
        from server_modules.eve_state_store_layers import extract_layer_state
        require(state is not None, 'Selected state absent')
        projected = extract_layer_state(state, layer=identity[0], workspace_id=identity[1], category_name=identity[2])
        require(all(link.get('workspace') == identity[1] and (identity[0] == 'tab' or link.get('category') == identity[2]) for link in projected['bookmarks']['links']), 'Scope projection widened')
        return projected

    def _settings_witness(self):
        if not exists(self.settings): return None
        before = stamp(ordinary(self.settings, False))
        require(before[2] <= 65536, 'Settings size limit')
        with read_stable_file(self.settings, before, 'Settings identity changed', 'Settings changed during read',
                              path_error='Settings changed after read') as fp:
            data = fp.read(65537)
            require(len(data) == before[2], 'Settings changed during read')
        return before, hashlib.sha256(data).hexdigest()

    @contextmanager
    def selection_operation(self):
        # Lock order: process facade -> shared settings -> canonical root.
        with self.lock:
            if getattr(self._settings_local, 'active', False):
                yield; return
            self.ready()
            with root_lock(self.settings, timeout=120):
                self.ready()
                self._settings_local.active = True
                try: yield
                finally: self._settings_local.active = False

    def startup(self):
        with self.lock:
            try:
                self.settings.parent.mkdir(parents=True, exist_ok=True)
                ordinary(self.settings.parent)
                with root_lock(self.settings, timeout=120):
                    before = self._settings_witness()
                    value, repaired = self.load_settings()
                    require(not repaired, 'Unexpected settings fallback')
                    service, selection = self._candidate(value, allow_absent=before is None)
                    require(self._settings_witness() == before, 'Settings changed during startup')
                    self.service, self.selection, self._settings_pin = service, selection, before
                    self.hold = None
            except Exception as exc:
                self.service = None
                self.hold = str(exc)

    def ready(self):
        if self.service is None:
            raise UncertainTransaction('Storage startup held; explicit recovery required')
        if self._settings_witness() != self._settings_pin:
            raise UncertainTransaction('Selection settings changed; restart required')
        return self.service

    def _persist(self, root, requested=None):
        if exists(self.settings):
            ordinary(self.settings, False)
        fd, name = tempfile.mkstemp(prefix='.eve-settings-', suffix='.tmp', dir=self.settings.parent)
        path = Path(name)
        try:
            with os.fdopen(fd, 'w', encoding='utf8') as fp:
                json.dump({'schema':'eveos.modular-store-settings.v1','version':1,
                           'activePath':str(root),'requestedPath':str(requested or root),'selectionRevision':uuid4().hex}, fp)
                fp.flush(); os.fsync(fp.fileno())
            os.replace(path, self.settings)
        finally:
            if path.exists(): path.unlink()

    def switch(self, value, *, create_if_missing=False, persist=True, expected=None):
        from server_modules.eve_state_store_snapshot import check_expected
        with self.selection_operation():
            previous = self.ready()
            current = previous.root
            if expected is not None:
                # Reject stale authority before inspecting or recovering a destination.
                with previous.operation():
                    check_expected(previous, expected)
            # Resolve the selected path before testing canonical-root overlap.
            require(not create_if_missing and persist, 'Unqualified path creation or temporary switch')
            service, selection = self._candidate(value, current=current)
            require(service.root != self.settings.parent, 'Unsafe store selection')
            persisted = False
            try:
                with ExitStack() as locks:
                    # Same-root switches use the new service's root lock once. Cross-root
                    # switches acquire both roots in canonical order under the settings lock.
                    pair = [service] if expected is None or current == service.root else sorted(
                        (previous, service), key=lambda item: os.path.normcase(str(item.root)))
                    for item in pair: locks.enter_context(item.operation())
                    if expected is not None:
                        check_expected(previous, expected)
                    self._check_selection(service.root, selection, tuple(str(selection.get(k) or '') for k in ('layer','workspaceId','categoryName','folderId','bookmarkId')))
                    observation = dict(service.poll_observation(), protocol='transaction-v3',
                                       exists=exists(service.root), path=str(service.root))
                    self._persist(service.root, selection['requestedPath'])
                    persisted = True
                    next_pin = self._settings_witness()
            except Exception:
                if persisted:
                    self.service = None
                    self.hold = 'Selection settings committed but operation completion uncertain'
                raise
            self.service, self.selection, self._settings_pin = service, selection, next_pin
            self.switch_observation = observation
            return service.root

    def root(self):
        with self.selection_operation(): return self.ready().root

    def selected(self):
        with self.selection_operation():
            self.ready(); return dict(self.selection)

    def _read_verified_copy(self, root, baseline):
        # The caller owns the root lock and supplies a freshly scanned baseline.
        # Verify the disposable copy before allowing legacy normalization.
        txn = Transaction(root)
        if baseline is None: raise FileNotFoundError(str(root))
        with tempfile.TemporaryDirectory(prefix='eve-read-') as tmp:
            copy = Path(tmp).resolve()/'store'
            shutil.copytree(root, copy, symlinks=True)
            require(txn.snapshot(copy) == baseline, 'Read snapshot changed during copy')
            return self.read_raw(copy)

    def _read_copy(self, root, *, baseline=None):
        txn = Transaction(root)
        if baseline is None: baseline = txn.snapshot(root)
        state = self._read_verified_copy(root, baseline)
        require(txn.snapshot(root) == baseline, 'Active store changed during read')
        return state

    def _validate_stage(self, root, payload):
        observed = self.read_raw(root)
        for key in SECTIONS & set(payload):
            require(key in observed, 'Readback missing section: '+key)
            if key == DETACHED:
                require(exact_wire(payload[key]) == exact_wire(observed[key]), 'Detached Constellation stage mismatch')
            else:
                preserve(payload[key], observed[key], 'state.'+key)

    def poll(self):
        with self.selection_operation():
            service = self.ready()
            with service.operation():
                self._check_selection(service.root, self.selection, self._identity())
                return dict(service.poll_observation(), protocol='transaction-v3',
                            exists=exists(service.root), path=str(service.root))

    def load(self):
        with self.selection_operation():
            service = self.ready()
            with service.operation():
                # Status is authoritative only on load/save, not poll.
                identity = self._identity()
                self._check_selection(service.root, self.selection, identity)
                baseline = service.txn.snapshot(service.root)
                service._observation = None
                state = self._read_verified_copy(service.root, baseline) if baseline is not None else None
                status = dict(service.status(), protocol='transaction-v3')
                require(parse_wire_generation(status['generation'])[1] == baseline,
                        'Generation changed during load')
                if identity != SCOPE: state = self._project(state, identity)
                else:
                    # Bind the full-store root to this authoritative load under
                    # the same settings and root locks. Poll/path stay advisory.
                    status['storeRootWitness'] = str(service.root)
                return state, status

    def save(self, payload, *, expected, progress_callback=None):
        return self._save(payload, expected=expected, progress_callback=progress_callback)

    def reset_selected_card(self, *, expected, progress_callback=None):
        """Held internal operation; no HTTP or browser route owns it yet."""
        return self._save(None, expected=expected, progress_callback=progress_callback, reset_card=True)

    def _save(self, payload, *, expected, progress_callback, reset_card=False):
        with self.selection_operation():
            service = self.ready()
            identity = self._identity()
            with service.operation():
                self._check_selection(service.root, self.selection, identity)
                if reset_card:
                    require(identity[0] == 'card', 'Category reset requires an exact card selection')
                if identity != SCOPE:
                    # Bind the exact full-store baseline to the scoped merge and
                    # subsequent conditional promotion under one root lock.
                    binding, baseline = parse_wire_generation(expected)
                    if binding != service._binding or baseline != service.txn.snapshot(service.root):
                        raise StaleGeneration('Scoped generation changed')
                    base = self._read_copy(service.root, baseline=baseline)
                    from server_modules.eve_state_store_scoped_merge import merge_scoped_state, reset_card_content
                    if reset_card:
                        payload = reset_card_content(base, workspace_id=identity[1], category_name=identity[2])
                    else:
                        payload = merge_scoped_state(base, payload, layer=identity[0], workspace_id=identity[1], category_name=identity[2])
                validate_payload(payload)
                result = service.save(payload, expected=expected, progress_callback=progress_callback)
            result['status']['protocol'] = 'transaction-v3'
            return result


def build_facade(default, settings, resolve_target, load_settings, read_io, write_io,
                 clean_io, status_io, format_version, lock, *, scoped_enabled=False):
    def read(root):
        return read_io(store_root=root, meta_dir=root/'_meta', tabs_dir=root/'tabs', format_version=format_version, stable_metadata=True, version_aware=True)
    def write(root, state, progress):
        meta, tabs = root/'_meta', root/'tabs'
        return write_io(state, store_root=root, meta_dir=meta, tabs_dir=tabs,
                        format_version=format_version, ensure_clean_store=lambda: clean_io(root, meta, tabs),
                        collect_status=lambda: status_io(root), progress_callback=progress, version_aware=True)
    from server_modules.eve_state_store_raw_guard import guard_rewrite
    facade = FullStoreFacade(default=default, settings=settings, resolve_target=resolve_target,
        load_settings=load_settings, read=read, write=write, status=status_io, lock=lock, scoped_enabled=scoped_enabled, raw_guard=guard_rewrite)
    facade.startup()
    return facade
