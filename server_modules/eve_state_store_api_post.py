import shutil
from http import HTTPStatus

from server_modules.eve_state_store_transaction_service import (
    GENERATION_HEADER, parse_wire_generation, StaleGeneration,
)

from server_modules.eve_state_store_transaction import InvalidCategoryRepresentation

from server_modules.eve_state_store_api_helpers import (
    read_request_json,
    send_json,
)


def handle_post_request(handler, path, deps):
    begin_operation_progress = deps.get("begin_operation_progress")
    collect_status = deps["collect_status"]
    default_store_root = deps["default_store_root"]
    empty_unified_state = deps["empty_unified_state"]
    ensure_destination_ready = deps["ensure_destination_ready"]
    extract_layer_state = deps["extract_layer_state"]
    finish_operation_progress = deps.get("finish_operation_progress")
    get_active_store_root = deps["get_active_store_root"]
    get_active_store_selection = deps["get_active_store_selection"]
    logger = deps["logger"]
    make_progress_callback = deps.get("make_progress_callback")
    merge_layer_state = deps["merge_layer_state"]
    normalize_modular_bookmark_filenames = deps["normalize_modular_bookmark_filenames"]
    pick_folder_path_native = deps["pick_folder_path_native"]
    read_modular_state = deps["read_modular_state"]
    read_state_from_root = deps["read_state_from_root"]
    resolve_destination_path = deps["resolve_destination_path"]
    resolve_store_path = deps["resolve_store_path"]
    set_active_store_root = deps["set_active_store_root"]
    valid_layer_scopes = deps["valid_layer_scopes"]
    write_card_layer_backup_to_root = deps["write_card_layer_backup_to_root"]
    write_folder_layer_backup_to_root = deps["write_folder_layer_backup_to_root"]
    write_modular_state = deps["write_modular_state"]
    write_state_to_root = deps["write_state_to_root"]

    if path == "/api/eve-state/modular/pick-folder":
        payload = {}
        try:
            content_length = int(handler.headers.get("Content-Length", "0"))
        except ValueError:
            content_length = 0
        if content_length > 0:
            payload, error = read_request_json(handler)
            if error:
                send_json(handler, HTTPStatus.BAD_REQUEST, {"ok": False, "error": error})
                return True
        payload = payload or {}
        initial_path = str(payload.get("initialPath") or "").strip()
        try:
            picked_path = pick_folder_path_native(initial_path)
            send_json(handler, HTTPStatus.OK, {
                "ok": True,
                "path": picked_path,
                "canceled": not bool(picked_path),
            })
        except Exception as exc:
            logger.exception("Failed to open native folder picker")
            send_json(handler, HTTPStatus.INTERNAL_SERVER_ERROR, {
                "ok": False,
                "error": f"Failed to open folder picker: {exc}",
            })
        return True

    if path == "/api/eve-state/modular/path":
        payload, error = read_request_json(handler)
        if error:
            send_json(handler, HTTPStatus.BAD_REQUEST, {"ok": False, "error": error})
            return True

        requested_path = payload.get("path")
        create_if_missing = bool(payload.get("createIfMissing"))
        try:
            if str(requested_path or "").strip().lower() in {"", "default", "<default>"}:
                resolved = set_active_store_root(default_store_root, create_if_missing=create_if_missing, persist=True)
            else:
                resolved = set_active_store_root(requested_path, create_if_missing=create_if_missing, persist=True)
            selection = get_active_store_selection()
            send_json(handler, HTTPStatus.OK, {
                "ok": True,
                "activePath": str(selection.get("requestedPath") or resolved),
                "rootPath": str(resolved),
                "selection": selection,
                "defaultPath": str(default_store_root.resolve()),
                "status": collect_status(),
            })
        except Exception as exc:
            send_json(handler, HTTPStatus.BAD_REQUEST, {
                "ok": False,
                "error": f"Failed to set modular store path: {exc}",
            })
        return True

    if path == "/api/eve-state/modular/normalize-filenames":
        try:
            status = normalize_modular_bookmark_filenames()
            send_json(handler, HTTPStatus.OK, {
                "ok": True,
                "status": status,
            })
        except FileNotFoundError as exc:
            send_json(handler, HTTPStatus.BAD_REQUEST, {
                "ok": False,
                "error": str(exc),
            })
        except Exception as exc:
            logger.exception("Failed to normalize modular bookmark filenames")
            send_json(handler, HTTPStatus.INTERNAL_SERVER_ERROR, {
                "ok": False,
                "error": f"Failed to normalize modular bookmark filenames: {exc}",
            })
        return True

    if path == "/api/eve-state/modular/backup-layer":
        payload, error = read_request_json(handler)
        if error:
            send_json(handler, HTTPStatus.BAD_REQUEST, {"ok": False, "error": error})
            return True

        layer = str(payload.get("layer") or "").strip().lower()
        if layer not in valid_layer_scopes:
            send_json(handler, HTTPStatus.BAD_REQUEST, {
                "ok": False,
                "error": "layer must be one of: store, tab, card, folder, bookmark",
            })
            return True

        workspace_id = str(payload.get("workspaceId") or "").strip()
        category_name = str(payload.get("categoryName") or "").strip()
        folder_id = str(payload.get("folderId") or "").strip()
        bookmark_id = str(payload.get("bookmarkId") or "").strip()
        destination_path = payload.get("destinationPath")
        overwrite = bool(payload.get("overwrite"))
        destination_root = None
        progress_callback = make_progress_callback(kind="backup") if callable(make_progress_callback) else None

        try:
            if callable(begin_operation_progress):
                begin_operation_progress(
                    kind="backup",
                    phase="preparing",
                    message=f"Preparing {layer or 'store'} backup",
                    layer=layer,
                )
            source_state = read_modular_state()
            layer_state = extract_layer_state(
                source_state,
                layer=layer,
                workspace_id=workspace_id,
                category_name=category_name,
                folder_id=folder_id,
                bookmark_id=bookmark_id,
            )
            requested_destination = resolve_destination_path(destination_path)
            destination_root = ensure_destination_ready(requested_destination, overwrite=overwrite, layer=layer)
            if layer == "card":
                result = write_card_layer_backup_to_root(
                    layer_state,
                    destination_root,
                    progress_callback=progress_callback,
                )
            elif layer == "folder":
                result = write_folder_layer_backup_to_root(
                    layer_state,
                    destination_root,
                    progress_callback=progress_callback,
                )
            else:
                result = write_state_to_root(
                    layer_state,
                    destination_root,
                    progress_callback=progress_callback,
                )
            if callable(finish_operation_progress):
                finish_operation_progress(
                    ok=True,
                    kind="backup",
                    phase="complete",
                    message=f"{layer or 'store'} backup complete",
                    layer=layer,
                    destinationPath=str(destination_root),
                    summary=result.get("summary") or {},
                )
            send_json(handler, HTTPStatus.OK, {
                "ok": True,
                "layer": layer,
                "destinationPath": str(destination_root),
                "summary": result.get("summary") or {},
                "status": result.get("status") or {},
                "activeStorePath": str(get_active_store_root()),
            })
        except Exception as exc:
            if destination_root is not None and not overwrite:
                try:
                    if destination_root.exists() and destination_root.is_dir():
                        shutil.rmtree(destination_root)
                except Exception:
                    logger.warning("Failed to remove partial layer backup folder after error: %s", destination_root)
            if callable(finish_operation_progress):
                finish_operation_progress(
                    ok=False,
                    kind="backup",
                    phase="error",
                    message=f"{layer or 'store'} backup failed",
                    layer=layer,
                    error=str(exc),
                )
            logger.exception("Failed to backup modular layer")
            send_json(handler, HTTPStatus.BAD_REQUEST, {
                "ok": False,
                "error": f"Failed to backup layer: {exc}",
            })
        return True

    if path == "/api/eve-state/modular/import-layer":
        payload, error = read_request_json(handler)
        if error:
            send_json(handler, HTTPStatus.BAD_REQUEST, {"ok": False, "error": error})
            return True

        layer = str(payload.get("layer") or "").strip().lower()
        source_path = payload.get("sourcePath")
        if not source_path:
            send_json(handler, HTTPStatus.BAD_REQUEST, {
                "ok": False,
                "error": "sourcePath is required for layer import.",
            })
            return True

        try:
            source_root = resolve_store_path(source_path)
            if not source_root.exists() or not source_root.is_dir():
                raise FileNotFoundError(f"Import source folder not found: {source_root}")

            incoming_state = read_state_from_root(source_root)
            inferred_type = str((incoming_state.get("metadata") or {}).get("type") or "").strip().lower()
            if not layer and inferred_type:
                layer = "tab" if inferred_type == "workspace" else inferred_type
            if layer not in valid_layer_scopes:
                raise ValueError("layer must be one of: store, tab, card, folder, bookmark")

            workspace_id = str(
                payload.get("workspaceId")
                or (incoming_state.get("metadata") or {}).get("workspaceId")
                or ""
            ).strip()
            category_name = str(
                payload.get("categoryName")
                or (incoming_state.get("metadata") or {}).get("categoryName")
                or ""
            ).strip()
            folder_id = str(
                payload.get("folderId")
                or (incoming_state.get("metadata") or {}).get("folderId")
                or ""
            ).strip()
            bookmark_id = str(
                payload.get("bookmarkId")
                or (incoming_state.get("metadata") or {}).get("bookmarkId")
                or ""
            ).strip()

            try:
                current_state = read_modular_state()
            except FileNotFoundError:
                current_state = empty_unified_state()

            merged = merge_layer_state(
                current_state,
                incoming_state,
                layer=layer,
                workspace_id=workspace_id,
                category_name=category_name,
                folder_id=folder_id,
                bookmark_id=bookmark_id,
            )
            result = write_modular_state(merged)
            send_json(handler, HTTPStatus.OK, {
                "ok": True,
                "layer": layer,
                "sourcePath": str(source_root),
                "summary": result.get("summary") or {},
                "status": result.get("status") or collect_status(),
            })
        except Exception as exc:
            logger.exception("Failed to import modular layer")
            send_json(handler, HTTPStatus.BAD_REQUEST, {
                "ok": False,
                "error": f"Failed to import layer: {exc}",
            })
        return True

    if path != "/api/eve-state/modular/save":
        return False

    payload, error = read_request_json(handler)
    if error:
        send_json(handler, HTTPStatus.BAD_REQUEST, {"ok": False, "error": error})
        return True

    if not isinstance(payload, dict) or "bookmarks" not in payload:
        send_json(handler, HTTPStatus.BAD_REQUEST, {
            "ok": False,
            "error": "Expected unified state JSON payload.",
        })
        return True

    conditional_writer = deps.get("write_modular_state_conditional")
    expected_generation = None
    if callable(conditional_writer):
        tokens = handler.headers.get_all(GENERATION_HEADER) or []
        if not tokens:
            send_json(handler, HTTPStatus.PRECONDITION_REQUIRED, {
                "ok": False, "code": "GENERATION_REQUIRED", "error": "Read current generation before saving.",
            })
            return True
        try:
            if len(tokens) != 1:
                raise ValueError("Duplicate generation header")
            expected_generation = tokens[0]
            parse_wire_generation(expected_generation)
        except ValueError:
            send_json(handler, HTTPStatus.BAD_REQUEST, {
                "ok": False, "code": "INVALID_GENERATION", "error": "Invalid generation token.",
            })
            return True

    try:
        if callable(begin_operation_progress):
            begin_operation_progress(
                kind="save",
                phase="preparing",
                message="Preparing modular save",
                layer="store",
            )
        progress_callback = make_progress_callback(kind="save") if callable(make_progress_callback) else None
        if callable(conditional_writer):
            result = conditional_writer(payload, expected=expected_generation, progress_callback=progress_callback)
        else:
            result = write_modular_state(payload, progress_callback=progress_callback)
        if callable(finish_operation_progress):
            finish_operation_progress(
                ok=True,
                kind="save",
                phase="complete",
                message="Modular save complete",
                layer="store",
                summary=result.get("summary") or {},
            )
        send_json(handler, HTTPStatus.OK, {
            "ok": True,
            "summary": result.get("summary") or {},
            "status": result.get("status") or collect_status(),
        })
    except InvalidCategoryRepresentation as exc:
        if callable(finish_operation_progress):
            finish_operation_progress(ok=False, kind="save", phase="error", message=str(exc))
        send_json(handler, HTTPStatus.BAD_REQUEST, {
            "ok": False, "code": "INVALID_CATEGORY_REPRESENTATION", "error": str(exc),
        })
    except StaleGeneration:
        if callable(finish_operation_progress):
            finish_operation_progress(ok=False, kind="save", phase="conflict", message="Generation conflict")
        send_json(handler, HTTPStatus.CONFLICT, {
            "ok": False, "code": "GENERATION_CONFLICT", "error": "Reload and resolve conflict before saving.",
        })
    except Exception as exc:
        if callable(finish_operation_progress):
            finish_operation_progress(
                ok=False,
                kind="save",
                phase="error",
                message="Modular save failed",
                layer="store",
                error=str(exc),
            )
        logger.exception("Failed to save modular state")
        send_json(handler, HTTPStatus.INTERNAL_SERVER_ERROR, {
            "ok": False,
            "error": f"Failed to save modular state: {exc}",
        })
    return True
