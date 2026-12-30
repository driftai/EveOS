"""Preferences for EveOS services managed by the local control plane.

Kept in its own file on purpose. eveos-web-service.json is rewritten wholesale every time the web
service starts or stops -- it only ever carries desiredRunning/port/updatedAt -- so anything else
stored beside it is silently erased on the next lifecycle change.

Shape:

    {
        "default": false,
        "services": {"gemini": true},
        "keepLocalControlAfterToolStop": false
    }

`default` is the console-visibility answer for a service with no entry of its own; false means
headed, because a console you can see is the point. A per-service entry overrides it, so a chatty
backend can be silenced without hiding everything else. EVEOS_HEADLESS overrides both console
settings for a one-off quiet run.

`keepLocalControlAfterToolStop` is deliberately false by default: individual tool Stop exits the
9082 coordinator once the response completes. The Settings toggle is phrased in the inverse
("Close Local Control after individual tool Stop"), and is enabled by default. Unchecking it
writes true here, keeping 9082 ready for other tools. Failed tool stops never consume the coordinator,
and Global Stop is terminal regardless of this preference.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

# Services that spawn their own process and can therefore own a console. The UI lists these, so a
# service missing here is invisible in settings even if it is running.
KNOWN_SERVICES = ("web", "gemini", "localMoe", "notes", "worldBook", "bookmarkIntel", "piano", "watchFusion", "nexusBrowser")
_TRUE = {"1", "true", "yes", "on"}
DEFAULT_HEADLESS = False


def _path() -> Path:
    return Path(__file__).resolve().parent.parent / "data" / "runtime" / "eveos-consoles.json"


def _load() -> dict:
    try:
        payload = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    if not isinstance(payload, dict):
        return {}
    payload.pop("updatedAt", None)
    return payload


def _normalize(payload: dict) -> dict:
    services = payload.get("services")
    if not isinstance(services, dict):
        services = {}
    return {
        "default": bool(payload.get("default", DEFAULT_HEADLESS)),
        "services": {str(k): bool(v) for k, v in services.items() if k in KNOWN_SERVICES},
        "keepLocalControlAfterToolStop": bool(payload.get("keepLocalControlAfterToolStop", False)),
    }


def read_all() -> dict:
    """Stored preferences, normalised. Missing/corrupt data uses visible/auto-close defaults."""
    return _normalize(_load())


def _write(prefs: dict, previous: dict) -> dict:
    """Atomically persist the complete preference object so independent settings cannot erase it."""
    if prefs == previous:
        return prefs
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = dict(prefs, updatedAt=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    temporary.replace(path)
    return prefs


def headless_for(service: str | None = None, *, prefs: dict | None = None) -> bool:
    """Whether `service` should hide its console. Env wins, then per-service, then the default."""
    env = str(os.environ.get("EVEOS_HEADLESS", "")).strip().lower()
    if env:
        return env in _TRUE
    if prefs is None:
        prefs = read_all()
    if service and service in prefs["services"]:
        return prefs["services"][service]
    return prefs["default"]


def set_console(service: str | None, headless: bool) -> dict:
    """Set one service's console preference, or the default when service is falsy/'default'."""
    previous = _load()
    prefs = _normalize(previous)
    if not service or service == "default":
        prefs["default"] = bool(headless)
    elif service in KNOWN_SERVICES:
        prefs["services"][service] = bool(headless)
    else:
        raise ValueError(f"Unknown service: {service}")
    return _write(prefs, previous)


def set_keep_local_control_after_tool_stop(keep_alive: bool) -> dict:
    """Choose whether a successful individual tool Stop leaves the 9082 coordinator running."""
    previous = _load()
    prefs = _normalize(previous)
    prefs["keepLocalControlAfterToolStop"] = bool(keep_alive)
    return _write(prefs, previous)


def clear(service: str) -> dict:
    """Drop a per-service console override so it follows the default again."""
    previous = _load()
    prefs = _normalize(previous)
    prefs["services"].pop(service, None)
    return _write(prefs, previous)
