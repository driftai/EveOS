"""Opt-in exact full-store backup/restore, never a scoped merge or implicit overwrite."""
import json
import os
import shutil
from contextlib import ExitStack, contextmanager
from pathlib import Path

from server_modules.eve_state_store_transaction import (
    Transaction, StaleGeneration, UncertainTransaction, exists, ordinary, require, root_lock,
)
from server_modules.eve_state_store_transaction_service import (
    REVISION_MARKER, format_generation, parse_generation, parse_wire_generation, write_revision_marker,
)


def overlap(a, b):
    return a == b or a in b.parents or b in a.parents


def external_root(facade, service, value, *, allow_default=False):
    require(isinstance(value, str) and value.strip() == value and value, 'Explicit snapshot path required')
    target = Path(value)
    require(target.is_absolute() and target.resolve() == target and target.name and not target.name.startswith('.'), 'Canonical snapshot root required')
    require(not any(p.name.lower().endswith(('.dex-prototype', '.dex-lock')) for p in (target, *target.parents)), 'Control paths held')
    protected = [service.root, facade.settings, service.txn.control,
                 service.root.with_name('.'+service.root.name+'.dex-lock'),
                 facade.settings.with_name('.'+facade.settings.name+'.dex-lock')]
    if not (allow_default and target == facade.default): protected.append(facade.default)
    require(not any(overlap(target, p) for p in protected), 'Overlapping snapshot root held')
    for parent in target.parents:
        ordinary(parent)
        require(not exists(parent/'_meta'/'store.json'), 'Nested snapshot destination or source held')
    if exists(target): ordinary(target)
    return target


@contextmanager
def pair(facade, value, *, allow_default=False):
    # A shared settings lock precedes two root locks in canonical order.
    # The active service lock includes recovery; the external root is never
    # recovered implicitly (an interrupted or preexisting journal is held).
    with facade.selection_operation():
        service = facade.ready()
        require(facade._identity() == ('store','','','',''), 'Full-store selection required')
        target = external_root(facade, service, value, allow_default=allow_default)
        txn = Transaction(target)
        with ExitStack() as stack:
            for root in sorted((service.root, target), key=lambda p: os.path.normcase(str(p))):
                stack.enter_context(service.operation() if root == service.root else root_lock(root, timeout=120))
            require(external_root(facade, service, value, allow_default=allow_default) == target, 'Snapshot path changed')
            require(not exists(txn.control), 'External snapshot transaction held; explicit recovery required')
            yield service, txn


def check_expected(service, expected):
    binding, baseline = parse_wire_generation(expected)
    if binding != service._binding or baseline != service.txn.snapshot(service.root):
        raise StaleGeneration('Active generation changed')
    return baseline


def canonical_snapshot(facade, root, *, baseline=None):
    # Validate a disposable read, not the source itself. Do not rewrite a
    # source or discard unknown files just to build a logical export.
    from server_modules.eve_state_store_transaction_facade import validate_payload
    for parent in (root/'_meta', root/'tabs'): ordinary(parent)
    meta = root/'_meta'/'store.json'; ordinary(meta, False)
    require(meta.stat().st_size <= 4*1024*1024, 'Store metadata too large')
    header = json.loads(meta.read_text(encoding='utf8'))
    require(header.get('format') == 'eveos.modular-state.v1' and header.get('version') == 1, 'Unsupported snapshot format')
    ordinary(root/'_meta'/'config.json', False)
    state = facade._read_copy(root, baseline=baseline)
    validate_payload(state)
    return state


def copy_verified(source, stage, fingerprint, txn):
    require(txn.snapshot(source) == fingerprint, 'Snapshot source changed before copy')
    shutil.copytree(source, stage, symlinks=True)
    require(txn.snapshot(stage) == fingerprint and txn.snapshot(source) == fingerprint, 'Snapshot copy mismatch')


def guarded_save(txn, write, validate, expected, checkpoint):
    try:
        return txn.save(write, validate, checkpoint, expected=expected)
    except Exception:
        try: txn.recover()
        except Exception as exc: raise UncertainTransaction('Snapshot recovery held') from exc
        raise


def backup_snapshot(facade, destination, *, expected, checkpoint=lambda phase: None):
    with pair(facade, destination) as (service, txn):
        baseline = check_expected(service, expected)
        require(baseline is not None and not exists(txn.root), 'Backup requires existing source and absent destination')
        canonical_snapshot(facade, service.root, baseline=baseline)
        def write(stage):
            copy_verified(service.root, stage, baseline, txn)
            return {'ok':True}
        def validate(stage):
            require(txn.snapshot(stage) == baseline and service.txn.snapshot(service.root) == baseline, 'Backup source or stage changed')
        guarded_save(txn, write, validate, None, checkpoint)
        require(txn.snapshot(txn.root) == baseline, 'Backup verification failed')
        return {'destinationPath':str(txn.root),'sourceFingerprint':format_generation(baseline), 'fileCount':baseline['count']}


def restore_snapshot(facade, source, *, expected, source_fingerprint, checkpoint=lambda phase: None):
    wanted = parse_generation(source_fingerprint)
    require(wanted is not None, 'Existing snapshot fingerprint required')
    with pair(facade, source) as (service, incoming):
        baseline = check_expected(service, expected)
        if baseline is not None:
            from server_modules.eve_state_store_detached import read_detached, read_store_metadata
            meta = service.root / '_meta'
            # Exact restore remains v1-only on both sides of the replacement.
            read_detached(meta, read_store_metadata(meta), version_aware=False)
        require(incoming.snapshot(incoming.root) == wanted, 'Source fingerprint mismatch')
        canonical_snapshot(facade, incoming.root, baseline=wanted)
        service._observation = None
        def write(stage):
            copy_verified(incoming.root, stage, wanted, incoming)
            marker = stage/REVISION_MARKER
            if exists(marker): ordinary(marker, False); marker.unlink()
            write_revision_marker(stage)
            return {'ok':True}
        def validate(stage):
            canonical_snapshot(facade, stage)
            require(incoming.snapshot(incoming.root) == wanted, 'Restore source changed')
        guarded_save(service.txn, write, validate, baseline, checkpoint)
        return {'sourcePath':str(incoming.root),'sourceFingerprint':source_fingerprint,
                'status':dict(service.status(), protocol='transaction-v3')}


def review_selection(facade, target, *, expected):
    """Read-only external full-store review, not permission to switch or write.

    The active authority is checked before touching the target and again inside
    the paired locks. Existing snapshot path and journal exclusions apply.
    """
    with facade.selection_operation():
        active = facade.ready()
        with active.operation():
            require(check_expected(active, expected) is not None, 'Active state absent')
        with pair(facade, target, allow_default=True) as (service, incoming):
            check_expected(service, expected)
            baseline = incoming.snapshot(incoming.root)
            require(baseline is not None, 'Review target absent')
            state = canonical_snapshot(facade, incoming.root, baseline=baseline)
            require(incoming.snapshot(incoming.root) == baseline, 'Review target changed')
            check_expected(service, expected)
            return {'reviewOnly': True, 'targetPath': str(incoming.root),
                    'activeGeneration': expected, 'targetFingerprint': format_generation(baseline),
                    'summary': {'files': baseline['count'],
                                'bookmarks': len(state['bookmarks']['links']),
                                'connections': len(state['library']['connections'])}}


def commit_reviewed_selection(facade, target, *, expected, target_fingerprint):
    """Commit an explicitly reviewed existing full root, never write its content."""
    wanted = parse_generation(target_fingerprint)
    require(wanted is not None, 'Existing reviewed target required')
    with facade.selection_operation():
        active = facade.ready()
        with active.operation():
            require(check_expected(active, expected) is not None, 'Active state absent')
        with pair(facade, target, allow_default=True) as (service, incoming):
            check_expected(service, expected)
            if incoming.snapshot(incoming.root) != wanted:
                raise StaleGeneration('Reviewed target changed')
            canonical_snapshot(facade, incoming.root, baseline=wanted)
            root, selection, identity = facade._resolve_selection(incoming.root)
            require(root == incoming.root and identity == ('store','','','',''), 'Full root required')
            candidate = facade._new_service(root, selection, identity)
            require(not exists(incoming.control), 'External journal held')
            require(facade.ready() is service, 'Selection changed')
            check_expected(service, expected)
            if incoming.snapshot(root) != wanted:
                raise StaleGeneration('Reviewed target changed during validation')
            try:
                facade._persist(root, selection['requestedPath'])
                pin = facade._settings_witness()
                require(pin is not None, 'Selection settings missing after commit')
            except Exception as exc:
                facade.service = None
                facade.hold = 'Reviewed selection commit uncertain; explicit restart/readback required'
                raise UncertainTransaction(facade.hold) from exc
            facade.service, facade.selection, facade._settings_pin = candidate, selection, pin
            facade.switch_observation = None
            return {'selected': True, 'activePath': selection['requestedPath'],
                    'rootPath': str(root), 'selection': selection,
                    'targetFingerprint': target_fingerprint, 'previousGeneration': expected,
                    'requiresLoad': True}
