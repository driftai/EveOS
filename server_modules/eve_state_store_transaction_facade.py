"""Opt-in full-store facade. Scoped operations remain held until merge qualification."""
import json
import os
import shutil
import tempfile
from pathlib import Path
from uuid import uuid4

from server_modules.eve_state_store_transaction import (
    Transaction, UncertainTransaction, ordinary, exists, require, root_lock,
)
from server_modules.eve_state_store_transaction_service import TransactionalStore, parse_wire_generation

SCOPE = ('store', '', '', '', '')
SECTIONS = {'bookmarks', 'library', 'knowledge', 'audioflix'}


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


class FullStoreFacade:
    def __init__(self, *, default, settings, resolve_target, load_settings, read, write, status, lock):
        self.default, self.settings = Path(default), Path(settings)
        self.resolve_target, self.load_settings = resolve_target, load_settings
        self.read_raw, self.write_raw, self.status_raw = read, write, status
        self.lock = lock
        self.service = None
        self.hold = None

    def _candidate(self, value, *, allow_absent=False):
        raw = Path(value)
        require(raw.is_absolute() and raw.resolve() == raw, 'Explicit canonical path required')
        # A journal may make the canonical root temporarily absent. Recover it
        # before interpreting on-disk selection metadata.
        require(raw.parent.is_dir() and self.settings != raw and raw not in self.settings.parents,
                'Unsafe storage root')
        ordinary(raw.parent)
        # Never create a lock inside a selected workspace/card. The strict
        # startup loader already recovered the configured canonical root.
        if exists(raw):
            requested, root, selection = self.resolve_target(raw)
            require(requested == raw == root and selection.get('layer') == 'store', 'Scoped selection held; no scope widening')
        else:
            require(allow_absent and raw == self.default, 'Missing root held')
        with root_lock(raw, timeout=120):
            Transaction(raw).recover()
            requested, root, selection = self.resolve_target(raw)
            require(requested == raw == root and selection.get('layer') == 'store', 'Scoped selection held; no scope widening')
            require(not any(selection.get(k) for k in ('workspaceId','categoryName','folderId','bookmarkId')), 'Ambiguous scope')
            if exists(root):
                ordinary(root)
                require(any((root / n).is_dir() for n in ('tabs','_meta','cards')) or not any(root.iterdir()), 'Not a recognized store root')
            else:
                require(allow_absent and root == self.default, 'Configured root absent')
            service = TransactionalStore(root, self._read_copy, self.status_raw, self.write_raw,
                                         self._validate_stage, bound_generation=True,
                                         selection=SCOPE, selection_epoch=uuid4().hex)
            # Do not publish a selection until its data can be fingerprinted.
            service.txn.snapshot(root)
        return service, dict(selection)

    def startup(self):
        with self.lock:
            try:
                # A fresh installation may not have a data directory yet.
                self.settings.parent.mkdir(parents=True, exist_ok=True)
                ordinary(self.settings.parent)
                value, repaired = self.load_settings()
                require(not repaired, 'Unexpected settings fallback')
                self.service, self.selection = self._candidate(value, allow_absent=not exists(self.settings))
                self.hold = None
            except Exception as exc:
                self.service = None
                self.hold = str(exc)

    def ready(self):
        if self.service is None:
            raise UncertainTransaction('Storage startup held; explicit recovery required')
        return self.service

    def _persist(self, root):
        if exists(self.settings):
            ordinary(self.settings, False)
        fd, name = tempfile.mkstemp(prefix='.eve-settings-', suffix='.tmp', dir=self.settings.parent)
        path = Path(name)
        try:
            with os.fdopen(fd, 'w', encoding='utf8') as fp:
                json.dump({'schema':'eveos.modular-store-settings.v1','version':1,
                           'activePath':str(root),'requestedPath':str(root)}, fp)
                fp.flush(); os.fsync(fp.fileno())
            os.replace(path, self.settings)
        finally:
            if path.exists(): path.unlink()

    def switch(self, value, *, create_if_missing=False, persist=True):
        with self.lock:
            current = self.ready().root
            target = Path(value)
            require(target == current or (target not in current.parents and current not in target.parents), 'Overlapping store roots held')
            # The initial gate only switches to existing full-store roots.
            require(not create_if_missing and persist, 'Unqualified path creation or temporary switch')
            service, selection = self._candidate(value)
            require(service.root != self.settings.parent, 'Unsafe store selection')
            persisted = False
            try:
                with service.operation():
                    observation = dict(service.poll_observation(), protocol='transaction-v3',
                                       exists=exists(service.root), path=str(service.root))
                    self._persist(service.root)
                    persisted = True
            except Exception:
                if persisted:
                    self.service = None
                    self.hold = 'Selection settings committed but operation completion uncertain'
                raise
            self.service, self.selection = service, selection
            self.switch_observation = observation
            return service.root

    def root(self):
        with self.lock: return self.ready().root

    def selected(self):
        with self.lock:
            self.ready(); return dict(self.selection)

    def _read_copy(self, root):
        # The real reader can normalize files; do not let it mutate the active
        # generation. Copy and verify the content snapshot under the root lock.
        txn = Transaction(root)
        before = txn.snapshot(root)
        if before is None: raise FileNotFoundError(str(root))
        with tempfile.TemporaryDirectory(prefix='eve-read-') as tmp:
            copy = Path(tmp).resolve()/'store'
            shutil.copytree(root, copy, symlinks=True)
            require(txn.snapshot(copy) == before, 'Read snapshot changed during copy')
            state = self.read_raw(copy)
            require(txn.snapshot(root) == before, 'Active store changed during read')
            return state

    def _validate_stage(self, root, payload):
        observed = self.read_raw(root)
        for key in SECTIONS & set(payload):
            require(key in observed, 'Readback missing section: '+key)
            preserve(payload[key], observed[key], 'state.'+key)

    def poll(self):
        with self.lock:
            service = self.ready()
            return dict(service.poll_observation(), protocol='transaction-v3',
                        exists=exists(service.root), path=str(service.root))

    def load(self):
        with self.lock:
            service = self.ready()
            with service.operation():
                # Status is authoritative only on load/save, not poll.
                baseline = service.txn.snapshot(service.root)
                service._observation = None
                state = self._read_copy(service.root) if baseline is not None else None
                status = dict(service.status(), protocol='transaction-v3')
                require(parse_wire_generation(status['generation'])[1] == baseline,
                        'Generation changed during load')
                return state, status

    def save(self, payload, *, expected, progress_callback=None):
        with self.lock:
            validate_payload(payload)
            service = self.ready()
            result = service.save(payload, expected=expected, progress_callback=progress_callback)
            result['status']['protocol'] = 'transaction-v3'
            return result


def build_facade(default, settings, resolve_target, load_settings, read_io, write_io,
                 clean_io, status_io, format_version, lock):
    def read(root):
        return read_io(store_root=root, meta_dir=root/'_meta', tabs_dir=root/'tabs', format_version=format_version)
    def write(root, state, progress):
        meta, tabs = root/'_meta', root/'tabs'
        return write_io(state, store_root=root, meta_dir=meta, tabs_dir=tabs,
                        format_version=format_version, ensure_clean_store=lambda: clean_io(root, meta, tabs),
                        collect_status=lambda: status_io(root), progress_callback=progress)
    facade = FullStoreFacade(default=default, settings=settings, resolve_target=resolve_target,
        load_settings=load_settings, read=read, write=write, status=status_io, lock=lock)
    facade.startup()
    return facade


def legacy_startup(load, select, persist, set_paths, default, logger):
    try:
        startup_path, repaired_settings = load()
        resolved_startup_root = select(startup_path, create_if_missing=False, persist=False)
        if repaired_settings:
            persist(resolved_startup_root, requested_path=str(resolved_startup_root))
    except Exception as exc:
        logger.warning('Failed to load modular store path from settings: %s', exc)
        set_paths(default)


def _hold(handler, status, code):
    from server_modules.eve_state_store_api_helpers import send_json
    send_json(handler, status, {'ok':False,'code':code,'error':'Transactional storage operation held.'})
    return True


def dispatch_get(handler, path, query, facade, lock, tlo, agent, api, deps):
    from http import HTTPStatus
    if tlo(handler, path, query) or agent(handler, path, query): return True
    if path == '/api/eve-state/modular/progress':
        return api(handler, path, query, deps())
    with lock:
        if facade is not None and path.startswith('/api/eve-state/modular/'):
            try:
                facade.ready()
                if path == '/api/eve-state/modular/load' and not query:
                    from server_modules.eve_state_store_api_helpers import send_json
                    state, status = facade.load()
                    send_json(handler, HTTPStatus.OK, {'ok':True,'state':state,'status':status})
                    return True
                if path not in {'/api/eve-state/modular/status','/api/eve-state/modular/path'} or query:
                    return _hold(handler, HTTPStatus.CONFLICT, 'OPERATION_HELD')
            except Exception:
                return _hold(handler, HTTPStatus.SERVICE_UNAVAILABLE, 'STORAGE_HELD')
            # Poll/path handler can fail on an uncertain journal. Do not serve
            # a stale legacy status as a successful transactional observation.
            try:
                return api(handler, path, query, deps())
            except Exception:
                return _hold(handler, HTTPStatus.SERVICE_UNAVAILABLE, 'STORAGE_HELD')
        return api(handler, path, query, deps())


def dispatch_post(handler, path, facade, lock, tlo, agent, api, deps):
    from http import HTTPStatus
    if tlo(handler, path) or agent(handler, path): return True
    with lock:
        if facade is not None and path.startswith('/api/eve-state/modular/'):
            try:
                facade.ready()
            except Exception:
                return _hold(handler, HTTPStatus.SERVICE_UNAVAILABLE, 'STORAGE_HELD')
            if path == '/api/eve-state/modular/path':
                from server_modules.eve_state_store_api_helpers import read_request_json, send_json
                payload, error = read_request_json(handler)
                if error or not isinstance(payload, dict):
                    return _hold(handler, HTTPStatus.BAD_REQUEST, 'INVALID_SELECTION')
                value = payload.get('path')
                if value is None or str(value).strip().lower() in {'', 'default', '<default>'}:
                    value = facade.default
                try:
                    root = facade.switch(value, create_if_missing=bool(payload.get('createIfMissing')))
                except Exception:
                    return _hold(handler, HTTPStatus.BAD_REQUEST, 'SELECTION_HELD')
                send_json(handler, HTTPStatus.OK, {'ok':True,'activePath':str(root),'rootPath':str(root),
                    'selection':facade.selected(),'defaultPath':str(facade.default),'status':facade.switch_observation})
                return True
            if path != '/api/eve-state/modular/save':
                return _hold(handler, HTTPStatus.CONFLICT, 'OPERATION_HELD')
        return api(handler, path, deps())
