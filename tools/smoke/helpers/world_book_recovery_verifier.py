"""Exercise the documented recovery checksum CLI using disposable ZIPs."""

import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile


def assert_recovery_verifier_contract(repo_root: Path, runtime: dict) -> None:
    state = b'{"project":{"title":"Fixture"}}'
    record = {"path": "state/state.json", "size": len(state), "sha256": hashlib.sha256(state).hexdigest()}
    with tempfile.TemporaryDirectory(prefix="worldbook-checksum-") as temporary:
        archive_path = Path(temporary) / "fixture.zip"
        for payload, records, expected, marker in (
            (state, [record], 0, "Integrity: PASS"),
            (state.replace(b"Fixture", b"Corrupt"), [record], 1, "Hash mismatch: state/state.json"),
            (state, [], 1, "Missing or duplicate integrity record: state/state.json"),
            (state, [record, record], 1, "Missing or duplicate integrity record: state/state.json"),
        ):
            manifest = {"format": runtime["RECOVERY_FORMAT"], "formatVersion": runtime["RECOVERY_FORMAT_VERSION"],
                        "payloads": records}
            with ZipFile(archive_path, "w") as archive:
                archive.writestr("recovery/manifest.json", json.dumps(manifest))
                archive.writestr("recovery/state/state.json", payload)
            result = subprocess.run([sys.executable, "-B", str(repo_root / "tools/World-Book/tools/verify_recovery_backup.py"),
                                     str(archive_path)], capture_output=True, text=True, timeout=30)
            assert result.returncode == expected and marker in result.stdout, result.stdout + result.stderr
