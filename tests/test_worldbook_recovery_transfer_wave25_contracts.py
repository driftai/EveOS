"""Behavioral contracts for World-Book recovery restore (66) and physical/virtual transfer (40)."""
from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
WB_ROOT = ROOT / "tools" / "World-Book"
if str(WB_ROOT) not in sys.path:
    sys.path.insert(0, str(WB_ROOT))

from worldbook_runtime.bootstrap import load_runtime


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _build_recovery_zip(zip_path: Path, rt: dict, *, corrupt_ws_hash: bool = False, extra_state_binding: bool = False) -> None:
    prefix = "eve-recovery-test"
    state_bytes = json.dumps({"virtualRoot": {"id": "root", "type": "folder", "name": "World Book", "children": []}, "fileMeta": {}}).encode("utf-8")
    ws_bytes = b"# Chapter 1\nRestored lore text."
    imp_bytes = json.dumps({"exportedAt": "2026-12-01T00:00:00Z"}).encode("utf-8")
    nar_bytes = b"Narrated paragraph."

    payloads = [{"path": "state/state.json", "size": len(state_bytes), "sha256": _sha256_bytes(state_bytes)}]
    if extra_state_binding:
        payloads.append(dict(payloads[0]))

    manifest = {
        "format": rt["RECOVERY_FORMAT"],
        "formatVersion": rt["RECOVERY_FORMAT_VERSION"],
        "createdAt": "2026-12-30T00:00:00Z",
        "appVersion": rt["APP_VERSION"],
        "schemaVersion": 1,
        "project": {"title": "Eldoria"},
        "originalWorkspacePath": str(zip_path.parent / "orig-ws"),
        "payloads": payloads,
        "workspace": {
            "directories": [{"path": "lore"}],
            "files": [{
                "path": "lore/ch1.md",
                "size": len(ws_bytes),
                "sha256": "0" * 64 if corrupt_ws_hash else _sha256_bytes(ws_bytes),
                "mtimeNs": int(time.time() * 1e9),
            }],
        },
        "imports": {
            "files": [{"name": "snap1.json", "path": "data/imports/snap1.json", "size": len(imp_bytes), "sha256": _sha256_bytes(imp_bytes)}],
        },
        "narrationDocuments": {
            "files": [{"path": "data/narration/doc1.txt", "relativePath": "doc1.txt", "size": len(nar_bytes), "sha256": _sha256_bytes(nar_bytes)}],
        },
    }
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{prefix}/manifest.json", json.dumps(manifest).encode("utf-8"))
        zf.writestr(f"{prefix}/state/state.json", state_bytes)
        zf.writestr(f"{prefix}/workspace/lore/ch1.md", ws_bytes)
        zf.writestr(f"{prefix}/data/imports/snap1.json", imp_bytes)
        zf.writestr(f"{prefix}/data/narration/doc1.txt", nar_bytes)


class WorldBookRecoveryTransferWave25Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rt = load_runtime()

    def test_recovery_inspect_upload_restore_and_cleanup(self):
        rt = self.rt
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            saved_keys = [
                "RECOVERY_UPLOADS_DIR", "RECOVERY_TEMP_DIR", "RECOVERY_ROLLBACKS_DIR",
                "IMPORTS_DIR", "NARRATION_DOCUMENTS_DIR", "CONFIG", "STATE",
                "save_config", "create_state_rollback", "restore_active_state", "publish_reader_restore",
            ]
            backup = {k: rt[k] for k in saved_keys}
            try:
                rt["RECOVERY_UPLOADS_DIR"] = base / "uploads"
                rt["RECOVERY_TEMP_DIR"] = base / "temp"
                rt["RECOVERY_ROLLBACKS_DIR"] = base / "rollbacks"
                rt["IMPORTS_DIR"] = base / "imports"
                rt["NARRATION_DOCUMENTS_DIR"] = base / "narration"
                rt["CONFIG"] = {"rootPath": str(base / "live")}
                rt["STATE"] = {"virtualRoot": {"id": "root", "type": "folder", "name": "World Book", "children": []}, "fileMeta": {}}
                config_saves = []
                restored_states = []
                rt["save_config"] = lambda: config_saves.append(dict(rt["CONFIG"]))
                rt["create_state_rollback"] = lambda reason: {"reason": reason, "file": "rb.json"}
                rt["restore_active_state"] = lambda incoming, preserve_imports=False: restored_states.append((incoming, preserve_imports))
                rt["publish_reader_restore"] = lambda staging: str(staging)

                # Seed existing narration file to exercise archive_current_narration_documents
                rt["NARRATION_DOCUMENTS_DIR"].mkdir(parents=True, exist_ok=True)
                (rt["NARRATION_DOCUMENTS_DIR"] / "old.txt").write_text("previous reader text", encoding="utf-8")
                rb_zip = rt["archive_current_narration_documents"]()
                self.assertTrue(Path(rb_zip).is_file())

                # 1. Inspect valid zip, hash-corrupt zip, and duplicate state-binding zip
                good_zip = base / "good.zip"
                _build_recovery_zip(good_zip, rt)
                insp = rt["inspect_recovery_backup"](good_zip, verify_hashes=True)
                self.assertTrue(insp["integrityOk"])
                self.assertEqual(insp["verifiedFiles"], 4)

                bad_hash_zip = base / "bad_hash.zip"
                _build_recovery_zip(bad_hash_zip, rt, corrupt_ws_hash=True)
                bad_insp = rt["inspect_recovery_backup"](bad_hash_zip, verify_hashes=True)
                self.assertFalse(bad_insp["integrityOk"])
                self.assertTrue(any("Hash mismatch" in f for f in bad_insp["failures"]))

                dup_bind_zip = base / "dup_bind.zip"
                _build_recovery_zip(dup_bind_zip, rt, extra_state_binding=True)
                dup_insp = rt["inspect_recovery_backup"](dup_bind_zip, verify_hashes=True)
                self.assertFalse(dup_insp["integrityOk"])

                # 2. store_recovery_upload guards + valid upload
                empty_h = SimpleNamespace(headers={"Content-Length": "0"}, rfile=io.BytesIO(b""))
                with self.assertRaises(ValueError):
                    rt["store_recovery_upload"](empty_h)
                raw = good_zip.read_bytes()
                good_h = SimpleNamespace(headers={"Content-Length": str(len(raw))}, rfile=io.BytesIO(raw))
                uploaded = rt["store_recovery_upload"](good_h)
                self.assertTrue(uploaded["inspection"]["integrityOk"])

                # 3. Full recovery restore ("everything" mode) into new folder
                dest = base / "restored-ws"
                res = rt["restore_recovery_backup"](uploaded["uploadId"], "everything", str(dest), "new-folder")
                self.assertEqual(res["physical"]["writtenFiles"], 1)
                self.assertEqual(res["restoredImportFiles"], 1)
                self.assertEqual(res["restoredNarrationFiles"], 1)
                self.assertTrue((dest / "lore" / "ch1.md").is_file())
                self.assertEqual(len(restored_states), 1)
                self.assertEqual(config_saves[-1]["rootPath"], str(dest.resolve()))

                # 4. skip-existing policy preserves existing workspace file without overwriting
                with zipfile.ZipFile(good_zip, "r") as zf:
                    skip_res = rt["restore_workspace_from_archive"](zf, insp["prefix"], insp["manifest"], dest, "skip-existing")
                    self.assertEqual(skip_res["skippedFiles"], 1)
                    with self.assertRaises(FileExistsError):
                        rt["restore_workspace_from_archive"](zf, insp["prefix"], insp["manifest"], dest, "new-folder")

                # 5. default_recovery_destination + cleanup_recovery_staging prunes old uploads & excess rollbacks
                self.assertIn("-Recovered-", rt["default_recovery_destination"](str(base / "orig")))
                stale_zip = rt["RECOVERY_UPLOADS_DIR"] / "old.zip"
                stale_zip.write_bytes(b"old")
                old_ts = time.time() - 10 * 86400
                os.utime(stale_zip, (old_ts, old_ts))
                rt["RECOVERY_ROLLBACKS_DIR"].mkdir(parents=True, exist_ok=True)
                for i in range(4):
                    rb = rt["RECOVERY_ROLLBACKS_DIR"] / f"rollback-0{i}.json"
                    rb.write_text("{}", encoding="utf-8")
                    os.utime(rb, (time.time() - i * 10, time.time() - i * 10))
                rt["cleanup_recovery_staging"](max_upload_age_days=7, max_rollbacks=2)
                self.assertFalse(stale_zip.exists())
                self.assertEqual(len(list(rt["RECOVERY_ROLLBACKS_DIR"].glob("rollback-*.json"))), 2)
            finally:
                for k, v in backup.items():
                    rt[k] = v

    def test_physical_to_virtual_copy_and_virtual_to_live_zip_export(self):
        rt = self.rt
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            live_root = base / "live"
            folder = live_root / "Chapters"
            folder.mkdir(parents=True)
            (folder / "ch1.md").write_text("Once upon a time.", encoding="utf-8")
            (folder / "diagram.bin").write_bytes(b"\x00\x01\x02")
            export_dir = live_root / "Exports"
            export_dir.mkdir()

            saved_keys = ["CONFIG", "STATE", "save_state"]
            backup = {k: rt[k] for k in saved_keys}
            try:
                rt["CONFIG"] = {"rootPath": str(live_root)}
                dest_folder = {"id": "vf-1", "type": "folder", "name": "Imported", "children": [], "tags": [], "sharedTags": [], "visibleTags": []}
                rt["STATE"] = {
                    "virtualRoot": {"id": "root", "type": "folder", "name": "World Book", "children": [dest_folder]},
                    "fileMeta": {"Chapters/ch1.md": {"status": "canon", "tags": ["Story"], "notes": "Author note"}},
                    "tagDefinitions": [],
                    "statusDefinitions": [{"id": "canon", "name": "Canon"}, {"id": "draft", "name": "Draft"}],
                }
                saves = []
                rt["save_state"] = lambda: saves.append(True)

                # safe_zip_component sanitizes illegal chars & Windows reserved names
                self.assertEqual(rt["safe_zip_component"]("CON.txt"), "_CON.txt")
                self.assertEqual(rt["safe_zip_component"]('a:b/c*?"<>|'), "a_b_c______")
                self.assertEqual(rt["unique_virtual_name"]({"children": [{"name": "Chapters"}]}, "Chapters"), "Chapters (Imported 2)")

                # Copy physical folder (containing markdown + binary) into World Book virtual folder
                copied = rt["copy_physical_to_worldbook"]("Chapters", "vf-1")
                self.assertEqual(copied["entryCount"], 3)
                self.assertGreater(copied["characterCount"], 0)
                imported_node = copied["node"]
                child_names = {c["name"] for c in imported_node["children"]}
                self.assertEqual(child_names, {"ch1.md", "diagram.bin"})
                bin_node = next(c for c in imported_node["children"] if c["name"] == "diagram.bin")
                self.assertIn("external-file-reference", bin_node["tags"])
                ch1_node = next(c for c in imported_node["children"] if c["name"] == "ch1.md")
                self.assertIn("Author note", ch1_node["content"])

                # Export virtual tree back out to live ZIP with metadata manifest
                exported = rt["export_virtual_to_live_zip"](imported_node["id"], "Exports", "LoreBundle")
                self.assertEqual(exported["metadataEntryCount"], 3)
                out_zip = export_dir / "LoreBundle.zip"
                self.assertTrue(out_zip.is_file())
                with zipfile.ZipFile(out_zip, "r") as zf:
                    self.assertIn("_EVE_WORLDBOOK_METADATA.json", zf.namelist())
                    meta = json.loads(zf.read("_EVE_WORLDBOOK_METADATA.json").decode("utf-8"))
                    self.assertEqual(len(meta["entries"]), 3)

                # Duplicate ZIP name guard
                with self.assertRaises(FileExistsError):
                    rt["export_virtual_to_live_zip"](imported_node["id"], "Exports", "LoreBundle")
            finally:
                for k, v in backup.items():
                    rt[k] = v


if __name__ == "__main__":
    unittest.main()
