"""HTTP and legacy startup adapters for the opt-in storage facade."""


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


def _hold_unread_post(handler, status, code):
    # A TCP close with unread request bytes can abort the response on Windows.
    # Discard only ordinary, bounded Content-Length bodies; never parse or save
    # rejected input. Close on invalid framing, excessive size or timeout.
    import time
    handler.close_connection = True
    lengths = handler.headers.get_all('Content-Length') or []
    if len(lengths) == 1 and not handler.headers.get_all('Transfer-Encoding'):
        length = lengths[0]
        if length.isascii() and length.isdecimal() and len(length) <= 8:
            remaining = int(length)
            if 0 < remaining <= 64 * 1024 * 1024:
                previous = handler.connection.gettimeout()
                deadline = time.monotonic() + 5
                try:
                    while remaining:
                        budget = deadline - time.monotonic()
                        if budget <= 0: break
                        handler.connection.settimeout(budget)
                        chunk = handler.rfile.read1(min(remaining, 65536))
                        if not chunk: break
                        remaining -= len(chunk)
                except (OSError, ValueError):
                    pass
                finally:
                    handler.connection.settimeout(previous)
    return _hold(handler, status, code)


def _legacy_store_held(deps):
    from server_modules.eve_state_store_transaction_service import has_transaction_ownership
    try:
        return has_transaction_ownership(deps()["get_active_store_root"]())
    except (OSError, RuntimeError):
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
                    from server_modules.eve_state_store_detached import FIELD
                    state, status = facade.load()
                    # A v1 client may partially apply a load it cannot represent.
                    # Representation opt-in is neither a generation nor write permission.
                    if state and FIELD in state and handler.headers.get_all('X-Eve-Store-Representation') != ['2']:
                        return _hold(handler, HTTPStatus.CONFLICT, 'STORE_REPRESENTATION_UNSUPPORTED')
                    send_json(handler, HTTPStatus.OK, {'ok':True,'state':state,'status':status})
                    return True
                if path not in {'/api/eve-state/modular/status','/api/eve-state/modular/path'} or query:
                    return _hold(handler, HTTPStatus.CONFLICT, 'OPERATION_HELD')
            except Exception:
                return _hold(handler, HTTPStatus.SERVICE_UNAVAILABLE, 'STORAGE_HELD')
            # Poll/path handler can fail on an uncertain journal. Do not serve
            # a stale legacy status as a successful transactional observation.
            try:
                with facade.selection_operation():
                    return api(handler, path, query, deps())
            except Exception:
                return _hold(handler, HTTPStatus.SERVICE_UNAVAILABLE, 'STORAGE_HELD')
        if facade is None and path.startswith('/api/eve-state/modular/') and _legacy_store_held(deps):
            return _hold(handler, HTTPStatus.CONFLICT, 'TRANSACTION_REQUIRED')
        return api(handler, path, query, deps())


def dispatch_post(handler, path, facade, lock, tlo, agent, api, deps):
    from http import HTTPStatus
    if tlo(handler, path) or agent(handler, path): return True
    with lock:
        if facade is not None and path.startswith('/api/eve-state/modular/'):
            try:
                facade.ready()
            except Exception:
                return _hold_unread_post(handler, HTTPStatus.SERVICE_UNAVAILABLE, 'STORAGE_HELD')
            if path == '/api/eve-state/modular/path':
                from server_modules.eve_state_store_api_helpers import read_request_json, send_json
                from server_modules.eve_state_store_transaction import StaleGeneration, UncertainTransaction
                from server_modules.eve_state_store_transaction_service import GENERATION_HEADER
                lengths = handler.headers.get_all('Content-Length') or []
                if (len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdecimal()
                        or len(lengths[0]) > 5 or not 0 < int(lengths[0]) <= 65536
                        or handler.headers.get_all('Transfer-Encoding')):
                    return _hold_unread_post(handler, HTTPStatus.BAD_REQUEST, 'INVALID_SELECTION')
                try:
                    payload, error = read_request_json(handler)
                except (OSError, ValueError):
                    return _hold(handler, HTTPStatus.BAD_REQUEST, 'INVALID_SELECTION')
                if error or not isinstance(payload, dict):
                    return _hold(handler, HTTPStatus.BAD_REQUEST, 'INVALID_SELECTION')
                tokens = handler.headers.get_all(GENERATION_HEADER) or []
                if not tokens: return _hold(handler, HTTPStatus.PRECONDITION_REQUIRED, 'GENERATION_REQUIRED')
                if len(tokens) != 1: return _hold(handler, HTTPStatus.BAD_REQUEST, 'INVALID_GENERATION')
                if (set(payload) - {'path','createIfMissing'} or
                        ('createIfMissing' in payload and type(payload['createIfMissing']) is not bool) or
                        (payload.get('path') is not None and not isinstance(payload['path'], str))):
                    return _hold(handler, HTTPStatus.BAD_REQUEST, 'INVALID_SELECTION')
                value = payload.get('path')
                if value is None or str(value).strip().lower() in {'', 'default', '<default>'}:
                    value = facade.default
                try:
                    with facade.selection_operation():
                        root = facade.switch(value, create_if_missing=bool(payload.get('createIfMissing')), expected=tokens[0])
                        selection = facade.selected()
                        send_json(handler, HTTPStatus.OK, {'ok':True,'activePath':selection['requestedPath'],'rootPath':str(root),
                            'selection':selection,'defaultPath':str(facade.default),'status':facade.switch_observation})
                        return True
                except StaleGeneration:
                    return _hold(handler, HTTPStatus.CONFLICT, 'STALE_GENERATION')
                except UncertainTransaction:
                    return _hold(handler, HTTPStatus.SERVICE_UNAVAILABLE, 'STORAGE_HELD')
                except Exception:
                    return _hold(handler, HTTPStatus.BAD_REQUEST, 'SELECTION_HELD')
            if path in {'/api/eve-state/modular/backup-layer','/api/eve-state/modular/import-layer',
                        '/api/eve-state/modular/selection-review','/api/eve-state/modular/selection-commit'}:
                return dispatch_snapshot(handler, path, facade)
            if path != '/api/eve-state/modular/save':
                return _hold_unread_post(handler, HTTPStatus.CONFLICT, 'OPERATION_HELD')
        if facade is None and path.startswith('/api/eve-state/modular/') and _legacy_store_held(deps):
            return _hold_unread_post(handler, HTTPStatus.CONFLICT, 'TRANSACTION_REQUIRED')
        return api(handler, path, deps())


def dispatch_snapshot(handler, path, facade):
    from http import HTTPStatus
    from server_modules.eve_state_store_api_helpers import read_request_json, send_json
    from server_modules.eve_state_store_transaction import StaleGeneration, UncertainTransaction
    from server_modules.eve_state_store_transaction_service import GENERATION_HEADER
    from server_modules.eve_state_store_snapshot import backup_snapshot, restore_snapshot, review_selection, commit_reviewed_selection
    lengths = handler.headers.get_all('Content-Length') or []
    try:
        if (len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdecimal()
                or len(lengths[0]) > 5 or not 0 < int(lengths[0]) <= 65536
                or handler.headers.get_all('Transfer-Encoding')):
            return _hold_unread_post(handler, HTTPStatus.BAD_REQUEST, 'INVALID_SNAPSHOT_REQUEST')
        payload, error = read_request_json(handler)
    except (OSError, ValueError):
        return _hold(handler, HTTPStatus.BAD_REQUEST, 'INVALID_SNAPSHOT_REQUEST')
    if error or not isinstance(payload, dict):
        return _hold(handler, HTTPStatus.BAD_REQUEST, 'INVALID_SNAPSHOT_REQUEST')
    review = path.endswith('/selection-review')
    commit = path.endswith('/selection-commit')
    mode = 'review-selection-v1' if review else 'commit-selection-v1' if commit else 'exact-snapshot-v1'
    if payload.get('mode') != mode or payload.get('layer') != 'store':
        return _hold(handler, HTTPStatus.CONFLICT, 'OPERATION_HELD')
    tokens = handler.headers.get_all(GENERATION_HEADER) or []
    if not tokens: return _hold(handler, HTTPStatus.PRECONDITION_REQUIRED, 'GENERATION_REQUIRED')
    if len(tokens) != 1: return _hold(handler, HTTPStatus.BAD_REQUEST, 'INVALID_GENERATION')
    try:
        if review:
            if set(payload) != {'mode','layer','targetPath'}:
                raise ValueError('Explicit review target required')
            result = review_selection(facade, payload['targetPath'], expected=tokens[0])
        elif commit:
            if set(payload) != {'mode','layer','targetPath','targetFingerprint','confirmed'} or payload['confirmed'] is not True:
                raise ValueError('Explicit reviewed selection required')
            result = commit_reviewed_selection(facade, payload['targetPath'], expected=tokens[0], target_fingerprint=payload['targetFingerprint'])
        elif path.endswith('/backup-layer'):
            if set(payload) != {'mode','layer','destinationPath','overwrite'} or payload['overwrite'] is not False:
                raise ValueError('Only a new destination is admitted')
            result = backup_snapshot(facade, payload['destinationPath'], expected=tokens[0])
        else:
            if set(payload) != {'mode','layer','sourcePath','sourceFingerprint','replaceExisting'} or payload['replaceExisting'] is not True:
                raise ValueError('Explicit full replacement required')
            result = restore_snapshot(facade, payload['sourcePath'], expected=tokens[0], source_fingerprint=payload['sourceFingerprint'])
    except StaleGeneration:
        return _hold(handler, HTTPStatus.CONFLICT, 'STALE_GENERATION')
    except UncertainTransaction:
        return _hold(handler, HTTPStatus.SERVICE_UNAVAILABLE, 'STORAGE_HELD')
    except ValueError:
        return _hold(handler, HTTPStatus.BAD_REQUEST, 'SNAPSHOT_HELD')
    except Exception:
        return _hold(handler, HTTPStatus.SERVICE_UNAVAILABLE, 'STORAGE_HELD')
    send_json(handler, HTTPStatus.OK, {'ok':True, 'layer':'store', **result})
    return True
