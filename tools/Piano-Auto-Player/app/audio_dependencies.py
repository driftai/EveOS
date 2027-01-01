"""Read optional tool versions without making the entire status endpoint depend on them."""

import re
import subprocess


def runtime_version(path: str) -> tuple[int, int, int] | None:
    try:
        completed = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"(?:v|deno\s+)?(\d+)\.(\d+)(?:\.(\d+))?", (completed.stdout or completed.stderr or ""), re.I)
    if not match:
        return None
    return tuple(int(value or 0) for value in match.groups())


def package_version(python: str, package: str) -> str:
    if not python:
        return ""
    try:
        completed = subprocess.run(
            [python, "-c", f"import importlib.metadata as m; print(m.version({package!r}))"],
            capture_output=True, text=True, timeout=8, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return (completed.stdout or "").strip() if completed.returncode == 0 else ""
