import hashlib
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
WB_ROOT = ROOT / "tools" / "World-Book"
if str(WB_ROOT) not in sys.path:
    sys.path.insert(0, str(WB_ROOT))

from worldbook_runtime.bootstrap import load_runtime


class WorldBookRuntimeContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rt = load_runtime()

    def test_copy_scope_physical_and_virtual_modes_and_formatting(self):
        rt = self.rt
        self.assertEqual(rt["tree_connectors"]("ascii"), ("|-- ", "`-- ", "|   ", "    "))
        self.assertEqual(rt["tree_connectors"]("unicode")[0], "├── ")

        sample_tree = {
            "name": "Root",
            "kind": "folder",
            "children": [
                {"name": "Chapter1", "kind": "folder", "children": [{"name": "scene.md", "kind": "file", "children": []}]},
                {"name": "notes.txt", "kind": "file", "children": []},
            ],
        }
        rendered = rt["render_scope_tree"](sample_tree, "ascii")
        self.assertIn("Root/", rendered)
        self.assertIn("|-- Chapter1/", rendered)
        self.assertIn("`-- scene.md", rendered)
        self.assertIn("`-- notes.txt", rendered)
        self.assertEqual(len(rt["flatten_scope_records"](sample_tree)), 4)

        formatted_virtual = rt["format_scope_record"]({
            "path": "Lore / Hero",
            "kind": "file",
            "statusId": "canon",
            "statusName": "Canon",
            "tags": ["hero", "inherited"],
            "manualTags": ["hero"],
            "sharedTags": ["shared"],
            "visibleTags": ["hero"],
            "createdAt": "2026-01-01",
            "updatedAt": "2026-01-02",
            "sourcePath": "lore/hero.md",
            "semanticKind": "character",
            "nodeRole": "canonical",
            "provenance": {"source": "Book 1", "knownAsOf": "Ch 3", "confidence": "high", "createdBy": "author"},
            "links": [{"displayLabel": "Home", "targetPath": "Lore / City", "relationshipType": "lives-in", "provenance": {"source": "Ch 1", "knownAsOf": "Y1"}}],
            "notes": "Key character",
            "content": "Hero biography.",
            "contentFormat": "markdown",
        }, "virtual")
        self.assertIn("Status: Canon [canon]", formatted_virtual)
        self.assertIn("Provenance:", formatted_virtual)
        self.assertIn("Home [lives-in] -> Lore / City", formatted_virtual)
        self.assertIn("Hero biography.", formatted_virtual)

        orig_state = rt["STATE"]
        orig_config = rt["CONFIG"]
        with tempfile.TemporaryDirectory() as tmp:
            root_dir = Path(tmp)
            sub = root_dir / "Arc"
            sub.mkdir()
            (sub / "intro.md").write_text("# Intro\nWorld lore text.", encoding="utf-8")
            (sub / "raw.bin").write_bytes(b"\x00\x01\x02\x03")
            rt["CONFIG"] = dict(orig_config, rootPath=str(root_dir))
            rt["STATE"] = {
                "statusDefinitions": [{"id": "canon", "name": "Canon"}],
                "fileMeta": {"Arc/intro.md": {"status": "canon", "tags": ["lore"], "notes": "Note A", "links": []}},
                "virtualRoot": {
                    "id": "root",
                    "type": "folder",
                    "name": "World",
                    "status": "canon",
                    "tags": ["root"],
                    "children": [
                        {"id": "n1", "type": "file", "name": "City", "status": "draft", "tags": ["place"], "content": "A floating city.", "links": []},
                    ],
                },
            }
            try:
                self.assertEqual(rt["status_display_name"]("canon"), "Canon")
                phys = rt["build_copy_scope"]("physical", "full", "ascii", physical_path="Arc")
                self.assertEqual(phys["source"], "physical")
                self.assertEqual(phys["mode"], "full")
                self.assertIn("World lore text.", phys["text"])
                self.assertIn("Binary or unsupported file", phys["text"])

                virt = rt["build_copy_scope"]("virtual", "full", "unicode", virtual_id="root")
                self.assertEqual(virt["entryCount"], 2)
                self.assertIn("A floating city.", virt["text"])

                with self.assertRaises(ValueError):
                    rt["build_copy_scope"]("physical", "badmode", "ascii")
                with self.assertRaises(ValueError):
                    rt["build_copy_scope"]("physical", "tree", "badstyle")
                with self.assertRaises(ValueError):
                    rt["build_copy_scope"]("invalid", "tree", "ascii")
                with self.assertRaises(ValueError):
                    rt["build_copy_scope"]("virtual", "folders", "ascii", virtual_id="n1")
                with self.assertRaises(FileNotFoundError):
                    rt["build_copy_scope"]("virtual", "tree", "ascii", virtual_id="missing-id")
            finally:
                rt["STATE"] = orig_state
                rt["CONFIG"] = orig_config

    def test_narration_text_normalization_pdf_line_rendering_and_column_split(self):
        rt = self.rt
        self.assertEqual(rt["narration_median"]([]), 0.0)
        self.assertEqual(rt["narration_median"]([1.0, 5.0, 3.0]), 3.0)
        self.assertEqual(rt["narration_median"]([1.0, 2.0, 3.0, 4.0]), 2.5)
        self.assertEqual(rt["narration_segment_heading"]("THEHISTORYOFSCIENCE"), ["THE", "HISTORY", "OF", "SCIENCE"])

        dirty = (
            "T H E H I S T O R Y\n"
            "EBSCOhost: printed on 2026 UTC via Library\n"
            "A well-\nknown exam-\nple from aristo- tle (Source: archive).\n"
        )
        cleaned = rt["normalize_narration_text"](dirty)
        self.assertNotIn("EBSCOhost", cleaned)
        self.assertIn("THE HISTORY", cleaned)
        self.assertIn("well-known", cleaned)
        self.assertIn("example", cleaned)
        self.assertIn("aristotle", cleaned)

        ltr = rt["narration_render_pdf_line"]([
            {"text": "Hello", "bbox": [10, 0, 40, 12], "size": 10},
            {"text": "world", "bbox": [46, 0, 80, 12], "size": 10},
            {"text": "!", "bbox": [82, 0, 85, 12], "size": 10},
        ], (1.0, 0.0))
        self.assertEqual(ltr, "Hello world!")

        fake_page = SimpleNamespace(get_text=lambda *_a, **_kw: {
            "blocks": [{
                "type": 0,
                "lines": [
                    {"dir": (1.0, 0.0), "bbox": [10, 10, 140, 22], "spans": [{"text": "Left 1", "bbox": [10, 10, 140, 22], "size": 10}]},
                    {"dir": (1.0, 0.0), "bbox": [10, 30, 140, 42], "spans": [{"text": "Left 2", "bbox": [10, 30, 140, 42], "size": 10}]},
                    {"dir": (1.0, 0.0), "bbox": [260, 10, 400, 22], "spans": [{"text": "Right 1", "bbox": [260, 10, 400, 22], "size": 10}]},
                    {"dir": (1.0, 0.0), "bbox": [260, 30, 400, 42], "spans": [{"text": "Right 2", "bbox": [260, 30, 400, 42], "size": 10}]},
                ],
            }],
        })
        lines, ratio = rt["narration_pdf_layout_lines"](fake_page)
        self.assertEqual(len(lines), 4)
        self.assertEqual(ratio, 1.0)
        split = rt["narration_find_column_split"](lines)
        self.assertIsNotNone(split)
        self.assertTrue(140 < split < 260)

    def test_taxonomy_and_integrity_state_normalization(self):
        rt = self.rt
        self.assertEqual(rt["title_from_identifier"]("uncertain_canon-v2"), "Uncertain canon v2")
        self.assertEqual(rt["title_from_identifier"](""), "Draft")

        state = {
            "tagDefinitions": ["Magic", {"id": "t1", "name": "magic"}, {"name": "  "}, "Lore"],
            "statusDefinitions": [{"id": "canon", "name": "Canon"}, {"id": "canon", "name": "Dup"}],
            "fileMeta": {"a.md": {"tags": ["City"], "status": "custom_arc"}},
            "virtualRoot": {"id": "root", "type": "folder", "name": "W", "tags": ["Realm"], "status": "draft", "children": []},
        }
        changed = rt["ensure_taxonomy_state"](state)
        self.assertTrue(changed)
        tag_names = [t["name"] for t in state["tagDefinitions"]]
        self.assertEqual(tag_names, ["Magic", "Lore", "City", "Realm"])
        status_ids = {s["id"] for s in state["statusDefinitions"]}
        self.assertIn("custom_arc", status_ids)
        self.assertIn("draft", status_ids)
        self.assertIsNone(rt["ensure_tag_definition"](state, "   "))
        existing = rt["ensure_tag_definition"](state, "lore")
        self.assertEqual(existing["name"], "Lore")
        created = rt["ensure_tag_definition"](state, "Faction")
        self.assertEqual(created["name"], "Faction")

        int_state = {"integrity": {"ignored": "bad", "intentionalScaffoldingIds": ["a", "", "a", " b "], "preferences": "bad"}}
        self.assertTrue(rt["ensure_integrity_state"](int_state))
        self.assertEqual(int_state["integrity"]["schemaVersion"], 1)
        self.assertEqual(int_state["integrity"]["ignored"], {})
        self.assertEqual(int_state["integrity"]["intentionalScaffoldingIds"], ["a", "b"])
        self.assertEqual(int_state["integrity"]["preferences"], {})
        self.assertFalse(rt["ensure_integrity_state"](int_state))
        del int_state["integrity"]["schemaVersion"]
        self.assertTrue(rt["ensure_integrity_state"](int_state))
        self.assertEqual(int_state["integrity"]["schemaVersion"], 1)
        self.assertFalse(rt["ensure_integrity_state"](int_state))

    def test_restored_integration_history_limits_distinct_revisions(self):
        rt = self.rt
        limit = rt["MAX_INJECTION_HISTORY"]
        entries = [{"id": "import", "revision": n, "appliedAt": "fixture"} for n in range(1, limit + 2)]
        state = {"integrations": {"applied": [entries[0], *entries]}}
        self.assertTrue(rt["ensure_integration_state"](state))
        saved = state["integrations"]["applied"]
        self.assertEqual([item["revision"] for item in saved], list(range(1, limit + 1)))
        self.assertFalse(rt["ensure_integration_state"](state))

    def test_restored_theme_repairs_only_missing_or_invalid_colors(self):
        rt = self.rt
        defaults = rt["DEFAULT_CUSTOM_THEME"]
        first, second = list(defaults)[:2]
        custom = {first: "#13af57", second: "invalid"}
        state = rt["default_state"]()
        state["ui"]["theme"] = {"mode": "custom", "custom": custom}
        self.assertTrue(rt["ensure_links_and_theme_state"](state))
        self.assertEqual(state["ui"]["theme"], {"mode": "custom", "custom": {**defaults, first: "#13af57"}})
        self.assertFalse(rt["ensure_links_and_theme_state"](state))

    def test_reader_restore_retries_interrupted_cleanup_without_losing_previous_library(self):
        rt = self.rt
        with tempfile.TemporaryDirectory() as tmp, patch.dict(rt, {
            "NARRATION_DOCUMENTS_DIR": Path(tmp) / "documents",
            "RECOVERY_TEMP_DIR": Path(tmp) / "recovery",
        }):
            journal = rt["reader_restore_journal"]()
            for name in ("previous", "incoming"):
                directory = journal / name
                directory.mkdir(parents=True)
                (directory / "chapter.txt").write_text(name, encoding="utf-8")
            owner = journal / "owner"
            owner.write_text(rt["READER_RESTORE_MARKER"], encoding="utf-8")
            chapter = rt["NARRATION_DOCUMENTS_DIR"] / "chapter.txt"
            with patch.object(rt["shutil"], "rmtree", side_effect=OSError("busy")):
                with self.assertRaisesRegex(OSError, "busy"):
                    rt["reconcile_reader_restore"]()
            self.assertEqual(chapter.read_text(encoding="utf-8"), "previous")
            self.assertTrue(owner.is_file())
            self.assertTrue((journal / "incoming").is_dir())
            rt["reconcile_reader_restore"]()
            self.assertFalse(journal.exists())
            self.assertEqual(chapter.read_text(encoding="utf-8"), "previous")

    def test_recovery_archive_verifies_state_and_rejects_ambiguous_manifests(self):
        rt = self.rt
        state = b'{"version":1}'
        manifest = json.dumps({
            "format": rt["RECOVERY_FORMAT"], "formatVersion": rt["RECOVERY_FORMAT_VERSION"],
            "payloads": [{"path": "state/state.json", "size": len(state), "sha256": hashlib.sha256(state).hexdigest()}],
        })
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "backup.zip"
            for content, valid in ((state, True), (b'{"version":2}', False)):
                with zipfile.ZipFile(path, "w") as archive:
                    archive.writestr("notes/manifest.json", "unrelated")
                    archive.writestr("backup/manifest.json", manifest)
                    archive.writestr("backup/state/state.json", content)
                result = rt["inspect_recovery_backup"](path)
                self.assertEqual(result["prefix"], "backup")
                self.assertEqual(result["integrityOk"], valid)
                self.assertEqual(result["verifiedFiles"], 1 if valid else 0)
                self.assertEqual(result["failures"], [] if valid else ["Hash mismatch: state/state.json"])
            with zipfile.ZipFile(path, "a") as archive:
                archive.writestr("another/manifest.json", manifest)
            with self.assertRaisesRegex(ValueError, "exactly one"):
                rt["inspect_recovery_backup"](path)

    def test_foundation_transfer_snapshot_and_narration_document_contracts(self):
        rt = self.rt
        # 00_foundation.py
        root = rt["default_virtual_root"]()
        self.assertEqual(root["id"], "root")
        self.assertTrue(any(c["name"] == "Characters" for c in root["children"]))
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "nested" / "out.json"
            rt["atomic_write_json"](target, {"ok": True, "v": 2})
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"ok": True, "v": 2})

            # 40_transfer.py
            chars = root["children"][0]
            chars["sharedTags"] = ["CoreCast"]
            hero = rt["default_virtual_node"]("file", "Aria")
            hero["tags"] = ["Protagonist"]
            hero["visibleTags"] = ["Protagonist"]
            chars["children"].append(hero)
            self.assertIs(rt["find_virtual_node"](root, hero["id"]), hero)
            self.assertIsNone(rt["find_virtual_node"](root, "missing-id"))
            self.assertEqual(rt["unique_virtual_name"](chars, "Aria"), "Aria (Imported 2)")
            self.assertEqual(rt["unique_virtual_name"](chars, "NewChar"), "NewChar")
            self.assertEqual(rt["safe_zip_component"]("CON.txt"), "_CON.txt")
            self.assertEqual(rt["safe_zip_component"]('a<b>c:d.'), "a_b_c_d")

            # 60_snapshot_import.py
            prev_state = rt["STATE"]
            try:
                rt["STATE"] = {"virtualRoot": root, "tagAutomation": {"pathTagsEnabled": True}}
                path_recs = rt["virtual_path_records"](hero["id"])
                self.assertEqual([n["name"] for n in path_recs], ["World Book", "Characters", "Aria"])
                eff = rt["virtual_effective_tag_details"](hero["id"])
                by_name = {d["name"]: d for d in eff}
                self.assertEqual(by_name["Protagonist"]["visible"], True)
                self.assertEqual(by_name["CoreCast"]["sources"][0]["type"], "shared")
                self.assertEqual(rt["virtual_effective_tags"](hero["id"]), ["Protagonist", "CoreCast"])
                meta = []
                entries = rt["virtual_zip_entries"](hero, ["World Book"], meta)
                self.assertEqual(len(meta), 1)
                self.assertTrue(len(entries) >= 1)
            finally:
                rt["STATE"] = prev_state

            snap_name = rt["normalize_import_name"]({"project": {"title": "Eldoria"}, "exportedAt": "2026-12-26T10:11:12Z"})
            self.assertEqual(snap_name, "Eldoria — 2026-12-26T10-11-12")

            # 72_narration_documents.py
            self.assertEqual(rt["narration_safe_id"]("reader-abc_123"), "reader-abc_123")
            with self.assertRaises(ValueError):
                rt["narration_safe_id"]("../escape")
            self.assertEqual(rt["decode_narration_text"]("Hello world".encode("utf-8-sig")), "Hello world")

            html_file = Path(tmp) / "chapter.html"
            html_file.write_text("<html><head><style>p{color:red}</style><script>bad()</script></head><body><h1>Ch 1</h1><p>First line.</p></body></html>", encoding="utf-8")
            extracted, fmt = rt["extract_narration_text"](html_file)
            self.assertEqual(fmt, "html")
            self.assertIn("Ch 1", extracted)
            self.assertIn("First line.", extracted)
            self.assertNotIn("bad()", extracted)

            bad_file = Path(tmp) / "blob.bin"
            bad_file.write_bytes(b"\x00\x01")
            with self.assertRaises(ValueError):
                rt["extract_narration_text"](bad_file)

    def test_narration_documents_get_route_and_world_portal_stop_kills_listeners(self):
        rt = self.rt
        sent = []

        class FakeHandler:
            def send_json(self, payload, status=200):
                sent.append((status, payload))

        # 73_narration_routes.py:56 -> GET /api/narration/documents returns document list
        orig_list = rt["list_narration_documents"]
        try:
            rt["list_narration_documents"] = lambda: [{"id": "doc-1", "title": "Intro"}]
            handled = rt["handle_narration_get"](FakeHandler(), SimpleNamespace(path="/api/narration/documents"), {})
            self.assertTrue(handled)
            self.assertEqual(sent[-1][1], {"ok": True, "documents": [{"id": "doc-1", "title": "Intro"}]})
        finally:
            rt["list_narration_documents"] = orig_list

        # 74_world_portal.py:126 -> stop_world_portal kills listener PIDs when verified on nt
        health_calls = iter([{"ok": True}, None])
        orig_health = rt["world_portal_health"]
        orig_pids = rt["world_portal_listener_pids"]
        orig_status = rt["world_portal_status"]
        orig_proc = rt["WORLD_PORTAL_PROCESS"]
        killed_cmds = []
        try:
            rt["world_portal_health"] = lambda: next(health_calls, None)
            rt["world_portal_listener_pids"] = lambda: [4242]
            rt["world_portal_status"] = lambda msg="": {"ok": True, "running": False, "message": msg}
            rt["WORLD_PORTAL_PROCESS"] = None
            with patch("subprocess.run", side_effect=lambda cmd, **kw: killed_cmds.append(cmd)):
                res = rt["stop_world_portal"](persist=False)
            self.assertTrue(res["ok"])
            self.assertTrue(any("4242" in cmd for cmd in killed_cmds))
        finally:
            rt["world_portal_health"] = orig_health
            rt["world_portal_listener_pids"] = orig_pids
            rt["world_portal_status"] = orig_status
            rt["WORLD_PORTAL_PROCESS"] = orig_proc

    def test_90_main_entrypoint_guard_executes_main_and_closes_server(self):
        layer_path = WB_ROOT / "worldbook_runtime" / "layers" / "90_main.py"
        events = []
        class FakeDir:
            def mkdir(self, parents=False, exist_ok=False): events.append("mkdir")
        class FakeServer:
            def __init__(self, addr, _h): events.append(("bind", addr))
            def serve_forever(self): events.append("serve"); raise KeyboardInterrupt()
            def server_close(self): events.append("close")
        class FakeParser:
            def __init__(self, **_k): pass
            def add_argument(self, *_a, **_k): pass
            def parse_args(self): return SimpleNamespace(port=8798, host="127.0.0.1", no_browser=True)
        ns = {
            "__name__": "__main__", "__file__": str(layer_path),
            "argparse": SimpleNamespace(ArgumentParser=FakeParser), "CONFIG": {"port": 8766},
            "DATA_DIR": FakeDir(), "IMPORTS_DIR": FakeDir(), "RECOVERY_UPLOADS_DIR": FakeDir(),
            "RECOVERY_ROLLBACKS_DIR": FakeDir(), "RECOVERY_TEMP_DIR": FakeDir(), "NARRATION_DOCUMENTS_DIR": FakeDir(),
            "reconcile_reader_restore": lambda: events.append("reconcile"),
            "cleanup_recovery_staging": lambda: events.append("cleanup"),
            "mimetypes": SimpleNamespace(add_type=lambda *a: events.append(("mime", a))),
            "save_config": lambda: events.append("save_config"),
            "ThreadingHTTPServer": FakeServer, "WorldBookHandler": object,
            "threading": SimpleNamespace(Timer=lambda *_a: SimpleNamespace(start=lambda: None)),
            "webbrowser": SimpleNamespace(open=lambda *_a: None),
            "restore_world_portal_desired_state_async": lambda: events.append("restore_portal"),
            "stop_world_portal": lambda persist=False: events.append(("stop_portal", persist)),
        }
        exec(compile(layer_path.read_text(encoding="utf-8"), str(layer_path), "exec"), ns)
        self.assertIn(("bind", ("127.0.0.1", 8798)), events)
        self.assertIn("close", events)
        self.assertIn(("stop_portal", False), events)


if __name__ == "__main__":
    unittest.main()
