"""Exact local listener ownership across Windows socket-reporting variants."""

from __future__ import annotations

import os
import signal
import socket
import subprocess
from pathlib import Path


def parse_netstat_listener_pids(output: str, port: int) -> list[int]:
    expected = str(int(port))
    found = set()
    for line in (output or "").splitlines():
        parts = line.split()
        if len(parts) < 5 or "LISTENING" not in line.upper() or not parts[-1].isdigit():
            continue
        if parts[1].rsplit(":", 1)[-1] == expected:
            found.add(int(parts[-1]))
    return sorted(pid for pid in found if pid > 0)


def connection_listener_pids(connections, port: int) -> list[int]:
    """Accept owner-bearing, remote-empty sockets even when Windows omits LISTEN."""
    found = set()
    for connection in connections:
        local = getattr(connection, "laddr", None)
        remote = getattr(connection, "raddr", None)
        pid = int(getattr(connection, "pid", 0) or 0)
        if local and int(getattr(local, "port", 0) or 0) == int(port) and not remote and pid > 0:
            found.add(pid)
    return sorted(found)


def windows_listener_pids(port: int) -> list[int]:
    if os.name != "nt":
        return []
    try:
        import psutil  # Optional fast path; PowerShell remains the portable fallback.
        found = connection_listener_pids(psutil.net_connections(kind="tcp"), port)
        if found:
            return found
    except (ImportError, OSError):
        pass

    script = (
        f"Get-NetTCPConnection -LocalPort {int(port)} -ErrorAction SilentlyContinue | "
        "Where-Object {$_.OwningProcess -gt 0 -and $_.RemotePort -eq 0} | "
        "Select-Object -ExpandProperty OwningProcess -Unique"
    )
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, text=True, check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    found = sorted({int(value) for value in result.stdout.split() if value.isdigit() and int(value) > 0})
    if found:
        return found

    result = subprocess.run(
        ["netstat", "-ano", "-p", "tcp"], capture_output=True, text=True,
        check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return parse_netstat_listener_pids(result.stdout or "", port)


def port_open(port: int, timeout: float = 0.25) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def listener_pids(port: int, *, windows_fn=None) -> list[int]:
    if os.name == "nt":
        return (windows_fn or windows_listener_pids)(port)
    result = subprocess.run(
        ["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"],
        capture_output=True, text=True, check=False,
    )
    return sorted({int(value) for value in result.stdout.split() if value.isdigit()})


def terminate_pid(pid: int, *, check_exit: bool = True) -> bool:
    if pid <= 0 or pid == os.getpid():
        return False
    try:
        if os.name == "nt":
            result = subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True,
                text=True, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return result.returncode == 0 if check_exit else True
        os.kill(pid, signal.SIGTERM)
        return True
    except OSError:
        return False


def read_pid_file(path: Path) -> int | None:
    try:
        pid = int(path.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return None
    return pid if pid > 1 else None


def write_pid_file(path: Path, pid: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(str(pid), encoding="ascii")
    temporary.replace(path)


def process_command_line(pid: int) -> str:
    if pid <= 1:
        return ""
    try:
        if os.name == "nt":
            command = (
                f"$p=Get-CimInstance Win32_Process -Filter 'ProcessId = {pid}' "
                "-ErrorAction SilentlyContinue; if($p){$p.CommandLine}"
            )
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                capture_output=True, text=True, check=False, timeout=4,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return result.stdout.strip()
        return (Path("/proc") / str(pid) / "cmdline").read_bytes().replace(b"\0", b" ").decode()
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return ""
