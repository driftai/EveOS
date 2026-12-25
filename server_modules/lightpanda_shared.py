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

DEFAULT_WSL_DISTRO = "Ubuntu"

DEFAULT_RENDER_TIMEOUT_SECONDS = 45

BLOCKED_TITLE_TOKENS = (
    "just a moment",
    "attention required! | cloudflare",
    "access denied",
    "403 forbidden",
    "404 not found",
    "too many requests",
    "cloudflare_block",
)

def _is_client_disconnect(exc):
    if isinstance(exc, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)):
        return True
    if isinstance(exc, OSError):
        winerror = getattr(exc, "winerror", None)
        if winerror in (10053, 10054):
            return True
        if exc.errno in (errno.EPIPE, errno.ECONNRESET, errno.ECONNABORTED):
            return True
    return False

def _safe_send_response(handler, status, content_type, body_bytes):
    try:
        handler.send_response(status)
        handler.send_header("Content-Type", content_type)
        handler.end_headers()
        if body_bytes:
            handler.wfile.write(body_bytes)
        return True
    except Exception as exc:
        if _is_client_disconnect(exc):
            logger.info("Lightpanda: Client disconnected before response write completed.")
            return False
        raise


def _project_root():
    return (
        os.environ.get("EVEOS_PROJECT_ROOT")
        or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    )


def _count_non_empty_cookie_entries(raw_value):
    count = 0
    if isinstance(raw_value, dict):
        for value in raw_value.values():
            if str(value or "").strip():
                count += 1
    elif isinstance(raw_value, list):
        for item in raw_value:
            if isinstance(item, dict) and str(item.get("value") or "").strip():
                count += 1
    return count


def _host_candidates(hostname):
    host = str(hostname or "").strip().lower()
    if not host:
        return []
    parts = [part for part in host.split(".") if part]
    candidates = []
    for index in range(len(parts) - 1):
        candidate = ".".join(parts[index:])
        if candidate not in candidates:
            candidates.append(candidate)
    if host not in candidates:
        candidates.insert(0, host)
    return candidates


def _normalize_cookie_entries(raw_value, target_url, *, include_url=False):
    parsed = urlparse(target_url)
    hostname = parsed.hostname or ""
    base_url = f"{parsed.scheme or 'https'}://{hostname}/" if hostname else target_url
    entries = []

    if isinstance(raw_value, dict):
        for name, value in raw_value.items():
            if value is None:
                continue
            entries.append({
                "name": str(name),
                "value": str(value),
                "domain": hostname,
                "path": "/",
                "secure": parsed.scheme == "https",
                "httpOnly": False,
            })
    elif isinstance(raw_value, list):
        for item in raw_value:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            entries.append({
                "name": name,
                "value": str(item.get("value") or ""),
                "domain": str(item.get("domain") or hostname or "").strip() or hostname,
                "path": str(item.get("path") or "/").strip() or "/",
                "secure": bool(item.get("secure", parsed.scheme == "https")),
                "httpOnly": bool(item.get("httpOnly", False)),
                "sameSite": str(item.get("sameSite") or "").strip(),
                "expires": item.get("expires"),
            })

    normalized = []
    for cookie in entries:
        domain = str(cookie.get("domain") or hostname or "").strip()
        name = str(cookie.get("name") or "").strip()
        if not domain or not name:
            continue
        payload = {
            "name": name,
            "value": str(cookie.get("value") or ""),
            "domain": domain,
            "path": str(cookie.get("path") or "/").strip() or "/",
            "secure": bool(cookie.get("secure", parsed.scheme == "https")),
            "httpOnly": bool(cookie.get("httpOnly", False)),
        }
        if include_url:
            payload["url"] = base_url
        same_site = str(cookie.get("sameSite") or "").strip()
        if same_site:
            payload["sameSite"] = same_site
        expires = cookie.get("expires")
        if expires is not None:
            try:
                payload["expires"] = int(expires)
            except Exception:
                pass
        normalized.append(payload)
    return normalized


def _match_cookie_host(config, target_url):
    cookie_map = config.get("cookies") if isinstance((config or {}).get("cookies"), dict) else {}
    hostname = urlparse(target_url).hostname or ""
    for candidate in _host_candidates(hostname):
        raw_value = cookie_map.get(candidate)
        if raw_value:
            return candidate, raw_value
    return None, None


def _build_cookie_diagnostics(config, path, target_url, *, file_exists=None, include_url=False):
    exists = bool(os.path.exists(path)) if file_exists is None else bool(file_exists)
    configured_host, raw_value = _match_cookie_host(config, target_url)
    normalized = _normalize_cookie_entries(raw_value, target_url, include_url=include_url) if raw_value else []
    return {
        "cookieFileExists": exists,
        "cookieConfigPath": path,
        "cookieHostConfigured": bool(configured_host),
        "configuredHost": configured_host,
        "nonEmptyCookieCount": len(normalized) if normalized else _count_non_empty_cookie_entries(raw_value),
    }
