import atexit
import errno
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import deque
from http import HTTPStatus
from types import SimpleNamespace
from urllib.parse import urlparse

from server_modules.lightpanda_shared import (
    _build_cookie_diagnostics,
    _count_non_empty_cookie_entries,
    _host_candidates,
    _match_cookie_host,
    _normalize_cookie_entries as _shared_normalize_cookie_entries,
    _project_root,
)

logger = logging.getLogger("FandomDiscoveryServer")
DEFAULT_CAMOFOX_SERVER_PORT = 9377

def _runtime_root():
    explicit = (os.environ.get("EVEOS_CAMOFOX_RUNTIME_ROOT") or "").strip()
    if explicit:
        return explicit
    return os.path.join(_project_root(), "tools", "camofox-runtime")

def _camofox_browser_root():
    return os.path.join(_runtime_root(), "browser")

def _camofox_browser_binary():
    root = _camofox_browser_root()
    if os.name == "nt":
        return os.path.join(root, "camoufox.exe")
    if sys.platform == "darwin":
        return os.path.join(root, "Camoufox.app", "Contents", "MacOS", "camoufox")
    return os.path.join(root, "camoufox-bin")

def _camofox_browser_ready():
    return os.path.isfile(os.path.join(_camofox_browser_root(), "version.json")) and os.path.isfile(
        _camofox_browser_binary()
    )

def _camofox_server_entry_path():
    explicit = (os.environ.get("EVEOS_CAMOFOX_SERVER_ENTRY") or "").strip()
    if explicit:
        return explicit
    return os.path.join(
        _runtime_root(),
        "node_modules",
        "@askjo",
        "camofox-browser",
        "server.js",
    )

def _node_binary():
    return (os.environ.get("EVEOS_CAMOFOX_NODE_BIN") or "node").strip() or "node"

def _camofox_server_port():
    raw = (os.environ.get("EVEOS_CAMOFOX_SERVER_PORT") or "").strip()
    try:
        port = int(raw)
    except Exception:
        port = DEFAULT_CAMOFOX_SERVER_PORT
    if port < 1 or port > 65535:
        return DEFAULT_CAMOFOX_SERVER_PORT
    return port

def _local_runtime_root():
    explicit = (os.environ.get("EVEOS_CAMOFOX_LOCAL_RUNTIME_ROOT") or "").strip()
    if explicit:
        return explicit
    return os.path.join(_runtime_root(), "state")

def _candidate_cookie_config_paths():
    explicit = (os.environ.get("EVEOS_CAMOFOX_COOKIE_CONFIG") or "").strip()
    if explicit:
        return [explicit]
    root = _local_runtime_root()
    return [
        os.path.join(root, "camofox-site-cookies.json"),
        os.path.join(root, "lightpanda-site-cookies.json"),
    ]

def _load_cookie_config_with_source():
    for path in _candidate_cookie_config_paths():
        if not os.path.exists(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as handle:
                payload = json.load(handle)
            if isinstance(payload, dict):
                return payload, path
        except Exception:
            logger.warning("Camofox: Failed to load cookie config at %s", path)
            return {}, path
    return {}, _candidate_cookie_config_paths()[0]

def _normalize_cookie_entries(raw_value, target_url):
    return _shared_normalize_cookie_entries(raw_value, target_url, include_url=False)

def _cookies_for_target(target_url):
    config, _path = _load_cookie_config_with_source()
    _host, raw_value = _match_cookie_host(config, target_url)
    return _normalize_cookie_entries(raw_value, target_url) if raw_value else []

def _cookie_diagnostics_for_target(target_url):
    config, path = _load_cookie_config_with_source()
    return _build_cookie_diagnostics(config, path, target_url, include_url=False)
