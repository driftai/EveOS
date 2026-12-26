import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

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


if __name__ == "__main__":
    unittest.main()
