import base64
import importlib.util
import json
import logging
import os
import re
import shlex
import socket
import subprocess
import errno
from html import unescape
from html.parser import HTMLParser
from http import HTTPStatus
from types import SimpleNamespace
from urllib.parse import urljoin, urlparse

logger = logging.getLogger("FandomDiscoveryServer")

from server_modules.lightpanda_shared import (
    DEFAULT_RENDER_TIMEOUT_SECONDS,
    DEFAULT_WSL_DISTRO,
    _build_cookie_diagnostics,
    _count_non_empty_cookie_entries,
    _host_candidates,
    _match_cookie_host,
    _normalize_cookie_entries as _shared_normalize_cookie_entries,
    _project_root,
)

def _lightpanda_binary_path():
    explicit = (os.environ.get("EVEOS_LIGHTPANDA_BIN") or "").strip()
    if explicit:
        return explicit
    return os.path.join(_project_root(), "bin", "lightpanda")

def _wsl_distro():
    return (os.environ.get("EVEOS_LIGHTPANDA_WSL_DISTRO") or DEFAULT_WSL_DISTRO).strip() or DEFAULT_WSL_DISTRO

def _windows_to_wsl_path(path):
    normalized = os.path.abspath(path).replace("\\", "/")
    match = re.match(r"^([A-Za-z]):/(.*)$", normalized)
    if not match:
        return normalized
    drive = match.group(1).lower()
    remainder = match.group(2)
    return f"/mnt/{drive}/{remainder}"

def _build_lightpanda_command(target_url, include_frames=False, http_timeout_ms=15000):
    binary_path = _lightpanda_binary_path()
    binary_wsl_path = _windows_to_wsl_path(binary_path) if ":" in binary_path[:3] else binary_path
    target_url = str(target_url or "").strip()
    args = [
        shlex.quote(binary_wsl_path),
        "fetch",
        "--dump",
        "html",
        "--with_base",
        "--obey_robots",
        "--log_level",
        "error",
        "--http_timeout",
        str(int(http_timeout_ms)),
    ]
    if include_frames:
        args.append("--with_frames")
    args.append(shlex.quote(target_url))
    return [
        "wsl",
        "-d",
        _wsl_distro(),
        "bash",
        "-lc",
        " ".join(args),
    ]

def _local_runtime_root():
    explicit = (os.environ.get("EVEOS_LIGHTPANDA_RUNTIME_ROOT") or "").strip()
    if explicit:
        return explicit
    local_appdata = (os.environ.get("LOCALAPPDATA") or "").strip()
    if local_appdata:
        return os.path.join(local_appdata, "EveOS")
    return os.path.join(os.path.expanduser("~"), ".eveos")

def _local_cookie_config_path():
    explicit = (os.environ.get("EVEOS_LIGHTPANDA_COOKIE_CONFIG") or "").strip()
    if explicit:
        return explicit
    return os.path.join(_local_runtime_root(), "lightpanda-site-cookies.json")

def _load_local_cookie_config():
    path = _local_cookie_config_path()
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
            return payload if isinstance(payload, dict) else {}
    except Exception:
        logger.warning("Lightpanda: Failed to load local cookie config at %s", path)
        return {}

def _normalize_cookie_entries(raw_value, target_url):
    return _shared_normalize_cookie_entries(raw_value, target_url, include_url=True)

def _cookies_for_target(target_url):
    _host, raw_value = _match_cookie_host(_load_local_cookie_config(), target_url)
    return _normalize_cookie_entries(raw_value, target_url) if raw_value else []

def _cookie_diagnostics_for_target(target_url):
    path = _local_cookie_config_path()
    file_exists = os.path.exists(path)
    config = _load_local_cookie_config() if file_exists else {}
    return _build_cookie_diagnostics(config, path, target_url, file_exists=file_exists, include_url=True)

def _cookies_base64_for_target(target_url):
    cookies = _cookies_for_target(target_url)
    if not cookies:
        return ""
    renderer_cookies = []
    for cookie in cookies:
        domain, path = cookie.get("domain"), cookie.get("path")
        # Playwright accepts a URL OR an explicit domain/path pair. Keep the
        # normalized pair and attributes, but do not broaden incomplete scopes.
        valid_domain = isinstance(domain, str) and all(
            re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?", label)
            for label in domain.removeprefix(".").split(".")
        )
        valid_path = isinstance(path, str) and path.startswith("/") and not any(
            ord(char) < 32 or ord(char) == 127 for char in path
        )
        if valid_domain and valid_path:
            renderer_cookies.append({key: value for key, value in cookie.items() if key != "url"})
        else:
            renderer_cookies.append(cookie)
    return base64.b64encode(json.dumps(renderer_cookies).encode("utf-8")).decode("ascii")

def _cookie_dict_for_requests(target_url):
    cookies = _cookies_for_target(target_url)
    return {cookie["name"]: cookie["value"] for cookie in cookies if cookie.get("name")}

def _local_extractor_module_path():
    explicit = (os.environ.get("EVEOS_LIGHTPANDA_LOCAL_EXTRACTOR") or "").strip()
    if explicit:
        return explicit
    return os.path.join(_local_runtime_root(), "lightpanda_local_extractors.py")

def _run_local_extractor(target_url):
    module_path = _local_extractor_module_path()
    if not os.path.exists(module_path):
        return None
    try:
        spec = importlib.util.spec_from_file_location("eveos_lightpanda_local_extractors", module_path)
        if not spec or not spec.loader:
            return None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        extract_fn = getattr(module, "extract", None)
        if not callable(extract_fn):
            return None
        payload = extract_fn(target_url, _cookie_dict_for_requests(target_url))
        if not payload:
            return None
        if isinstance(payload, dict) and "metadata" in payload:
            return payload
        if isinstance(payload, dict):
            return {"metadata": payload, "html": ""}
        return None
    except Exception as exc:
        logger.warning("Lightpanda local extractor failed for %s: %s", target_url, exc)
        return None

def _build_lightpanda_serve_command(port, timeout_seconds=DEFAULT_RENDER_TIMEOUT_SECONDS):
    binary_path = _lightpanda_binary_path()
    binary_wsl_path = _windows_to_wsl_path(binary_path) if ":" in binary_path[:3] else binary_path
    return [
        "wsl",
        "-d",
        _wsl_distro(),
        "bash",
        "-lc",
        (
            f"{shlex.quote(binary_wsl_path)} serve "
            f"--host 127.0.0.1 --port {int(port)} --timeout {int(timeout_seconds)} "
            "--obey_robots --log_level error"
        ),
    ]

def is_lightpanda_available():
    return os.path.exists(_lightpanda_binary_path())

def _decode_lightpanda_stream(raw_bytes):
    if raw_bytes is None:
        return ""
    if isinstance(raw_bytes, str):
        return raw_bytes
    for encoding in ("utf-8", "utf-8-sig"):
        try:
            return raw_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", errors="replace")

def fetch_lightpanda_html(target_url, timeout=30, include_frames=False, http_timeout_ms=15000):
    if not is_lightpanda_available():
        raise FileNotFoundError(f"Lightpanda binary not found at {_lightpanda_binary_path()}")
    cmd = _build_lightpanda_command(target_url, include_frames=include_frames, http_timeout_ms=http_timeout_ms)
    result = subprocess.run(cmd, capture_output=True, text=False, timeout=timeout)
    return SimpleNamespace(
        returncode=result.returncode,
        stdout=_decode_lightpanda_stream(result.stdout),
        stderr=_decode_lightpanda_stream(result.stderr),
    )
