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
                with facade.selection_operation():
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
                    with facade.selection_operation():
                        root = facade.switch(value, create_if_missing=bool(payload.get('createIfMissing')))
                        selection = facade.selected()
                        send_json(handler, HTTPStatus.OK, {'ok':True,'activePath':selection['requestedPath'],'rootPath':str(root),
                            'selection':selection,'defaultPath':str(facade.default),'status':facade.switch_observation})
                        return True
                except Exception:
                    return _hold(handler, HTTPStatus.BAD_REQUEST, 'SELECTION_HELD')
            if path != '/api/eve-state/modular/save':
                return _hold(handler, HTTPStatus.CONFLICT, 'OPERATION_HELD')
        return api(handler, path, deps())
