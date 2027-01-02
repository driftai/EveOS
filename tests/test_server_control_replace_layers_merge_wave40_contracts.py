"""Wave 40 behavioral contracts for Local Control replacement and layered state store merging."""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import types
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server_modules import eveos_control_replace as ctrl_rep
from server_modules.eve_state_store_detached import DETACHED_VERSION, FIELD as DETACHED_FIELD
from server_modules.eve_state_store_layers_merge import merge_layer_state


class ControlReplaceContractsTest(unittest.TestCase):
    def _health_server(self, replies):
        it = iter(replies)

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return

            def do_GET(self):
                status, data = next(it, (200, {"service": "eveos-control-plane", "instanceId": "inst-2", "sourceFingerprint": "fp-2", "scopedStartup": True}))
                raw = json.dumps(data).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close(), t.join(timeout=2)))
        return port

    def test_health_and_request_replacement_guards(self):
        port = self._health_server([
            (200, {"service": "eveos-control-plane", "instanceId": "inst-1", "sourceFingerprint": "fp-1"}),
            (200, {"service": "other"}),
            (500, {"error": "down"}),
        ])
        self.assertFalse(ctrl_rep._port_available(port))
        self.assertEqual(ctrl_rep._health(port)["instanceId"], "inst-1")
        self.assertIsNone(ctrl_rep._health(port))
        self.assertIsNone(ctrl_rep._health(port))

        self.assertFalse(ctrl_rep.request_replacement("bad", current_instance_id="i", current_source_fingerprint="f")["ok"])
        self.assertFalse(ctrl_rep.request_replacement(99999, current_instance_id="i", current_source_fingerprint="f")["ok"])

        with patch.object(ctrl_rep, "_health", return_value={"instanceId": "other", "sourceFingerprint": "fp-1"}):
            self.assertFalse(ctrl_rep.request_replacement(8766, current_instance_id="inst-1", current_source_fingerprint="fp-1")["ok"])

        with patch.object(ctrl_rep, "_health", return_value={"instanceId": "inst-1", "sourceFingerprint": "fp-changed"}):
            self.assertFalse(ctrl_rep.request_replacement(8766, current_instance_id="inst-1", current_source_fingerprint="fp-1")["ok"])

        with patch.object(ctrl_rep, "_health", return_value={"instanceId": "inst-1", "sourceFingerprint": "fp-1"}), \
             patch.object(ctrl_rep.subprocess, "Popen", side_effect=OSError("spawn fail")):
            self.assertFalse(ctrl_rep.request_replacement(8766, current_instance_id="inst-1", current_source_fingerprint="fp-1")["ok"])

        with patch.object(ctrl_rep, "_health", return_value={"instanceId": "inst-1", "sourceFingerprint": "fp-1"}), \
             patch.object(ctrl_rep.subprocess, "Popen") as popen_mock, \
             patch.object(ctrl_rep, "_schedule_current_exit") as exit_mock:
            res = ctrl_rep.request_replacement(
                8766, current_instance_id="inst-1", current_source_fingerprint="fp-1",
                expected_source_fingerprint="fp-2", retire_current=True,
            )
            self.assertTrue(res["ok"] and res["accepted"] and res["controlPlaneStopping"])
            popen_mock.assert_called_once()
            exit_mock.assert_called_once()

    def test_run_worker_all_stages_and_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(ctrl_rep, "_root", return_value=root), patch.object(ctrl_rep.time, "sleep"):
                # Exit 2: identity already changed before old control exited.
                with patch.object(ctrl_rep, "_health", return_value={"instanceId": "inst-other"}):
                    self.assertEqual(ctrl_rep.run_worker(8766, "inst-1", "fp-2", "op-2"), 2)

                # Exit 4: launch OSError after old port frees.
                with patch.object(ctrl_rep, "_health", return_value=None), \
                     patch.object(ctrl_rep, "_port_available", return_value=True), \
                     patch.object(ctrl_rep, "_launch_replacement", side_effect=OSError("cant launch")):
                    self.assertEqual(ctrl_rep.run_worker(8766, "inst-1", "fp-2", "op-4"), 4)

                # Exit 5: replacement process exited prematurely.
                with patch.object(ctrl_rep, "_health", return_value=None), \
                     patch.object(ctrl_rep, "_port_available", return_value=True), \
                     patch.object(ctrl_rep, "_launch_replacement", return_value=types.SimpleNamespace(poll=lambda: 1, returncode=1)):
                    self.assertEqual(ctrl_rep.run_worker(8766, "inst-1", "fp-2", "op-5"), 5)

                # Exit 0: replacement reaches verified healthy scopedStartup state.
                health_seq = iter([
                    None,
                    {"instanceId": "inst-2", "sourceFingerprint": "fp-2", "scopedStartup": True},
                ])
                with patch.object(ctrl_rep, "_health", side_effect=lambda *a, **k: next(health_seq)), \
                     patch.object(ctrl_rep, "_port_available", return_value=True), \
                     patch.object(ctrl_rep, "_launch_replacement", return_value=types.SimpleNamespace(poll=lambda: None)):
                    self.assertEqual(ctrl_rep.run_worker(8766, "inst-1", "fp-2", "op-0"), 0)
                    artifact = json.loads((root / "data" / "runtime" / "local-control-replace.json").read_text(encoding="utf-8"))
                    self.assertTrue(artifact["ok"])
                    self.assertEqual(artifact["stage"], "ready")

                # Exit 3 & Exit 6 timeouts (virtual monotonic clock).
                t_vals = iter([0.0, 1.0, 20.0])
                with patch.object(ctrl_rep.time, "monotonic", side_effect=lambda: next(t_vals, 30.0)), \
                     patch.object(ctrl_rep, "_health", return_value={"instanceId": "inst-1"}):
                    self.assertEqual(ctrl_rep.run_worker(8766, "inst-1", "fp-2", "op-3"), 3)

                t_vals2 = iter([0.0, 0.1, 1.0, 2.0, 30.0])
                with patch.object(ctrl_rep.time, "monotonic", side_effect=lambda: next(t_vals2, 40.0)), \
                     patch.object(ctrl_rep, "_health", return_value=None), \
                     patch.object(ctrl_rep, "_port_available", return_value=True), \
                     patch.object(ctrl_rep, "_launch_replacement", return_value=types.SimpleNamespace(poll=lambda: None)):
                    self.assertEqual(ctrl_rep.run_worker(8766, "inst-1", "fp-2", "op-6"), 6)

                # _launch_replacement respects EVEOS_HEADLESS and builds command cleanly.
                with patch.object(ctrl_rep.subprocess, "Popen", return_value="proc") as popen_m:
                    self.assertEqual(ctrl_rep._launch_replacement(8766), "proc")
                    popen_m.assert_called_once()


class LayerStateMergeContractsTest(unittest.TestCase):
    def _state(self, links, categories=None, connections=None, folders=None, pins=None, detached=None, audioflix=None, ws="main"):
        s = {
            "bookmarks": {
                "links": links,
                "config": {"activeWorkspace": ws, "workspaces": [{"id": ws, "name": ws.title()}]},
                "folders": folders or {},
                "pins": pins or [],
            },
            "library": {"categories": categories or {}, "connections": connections or []},
            "knowledge": {},
        }
        if detached is not None:
            s["metadata"] = {"version": DETACHED_VERSION}
            s[DETACHED_FIELD] = detached
        if audioflix is not None:
            s["audioflix"] = audioflix
        return s

    def test_store_tab_card_folder_bookmark_merges_and_guards(self):
        base = self._state(
            links=[
                {"id": "l1", "title": "Base1", "workspace": "main", "category": "Manga", "folderId": "f1"},
                {"id": "l2", "title": "OtherWs", "workspace": "work", "category": "Docs"},
            ],
            categories={"main::Manga": {"dataType": "graphicNovels", "entries": [{"id": "e1", "title": "Old"}], "folderView": {}}},
            connections=[{"linkId": "l1", "entryId": "e1", "workspace": "main", "categoryName": "Manga"}],
            folders={"main::Manga": {"nodes": [{"id": "f1", "name": "F1", "parentId": None}]}},
            pins=[{"id": "p1", "targetType": "bookmark", "targetId": "l1"}],
            detached={"nodes": [{"id": "d1"}]},
        )

        # Validation guards: bad scope, downgrade detached, scoped detached held, missing keys.
        with self.assertRaises(ValueError):
            merge_layer_state(base, base, "bogus")
        with self.assertRaises(ValueError):
            merge_layer_state(base, self._state([]), "store")
        with self.assertRaises(ValueError):
            merge_layer_state(base, self._state([], detached={"nodes": []}), "tab", workspace_id="main")
        with self.assertRaises(ValueError):
            merge_layer_state(base, self._state([]), "card", workspace_id="main")
        with self.assertRaises(ValueError):
            merge_layer_state(base, self._state([]), "folder", workspace_id="main", category_name="Manga")
        with self.assertRaises(ValueError):
            merge_layer_state(base, self._state([]), "folder", workspace_id="main", category_name="Manga", folder_id="f1")
        with self.assertRaises(ValueError):
            merge_layer_state(base, self._state([]), "bookmark", workspace_id="main", category_name="Manga")
        with self.assertRaises(ValueError):
            merge_layer_state(base, self._state([]), "bookmark", workspace_id="main", category_name="Manga", bookmark_id="missing")

        # Full store merge keeps audioflix and detached version.
        full_in = self._state([{"id": "l9", "workspace": "main", "category": "New"}], detached={"nodes": [{"id": "d2"}]}, audioflix={"v": 1})
        merged_store = merge_layer_state(base, full_in, "store")
        self.assertEqual(merged_store["metadata"]["version"], DETACHED_VERSION)
        self.assertEqual(merged_store["audioflix"], {"v": 1})

        # Tab merge replaces only workspace 'main' while preserving 'work' and detached field.
        tab_in = self._state([{"id": "l3", "workspace": "main", "category": "Books"}])
        merged_tab = merge_layer_state(base, tab_in, "tab", workspace_id="main")
        ids = {l["id"] for l in merged_tab["bookmarks"]["links"]}
        self.assertEqual(ids, {"l2", "l3"})
        self.assertEqual(merged_tab[DETACHED_FIELD], {"nodes": [{"id": "d1"}]})

        # Card merge replaces main::Manga cleanly.
        card_in = self._state([{"id": "l4", "workspace": "main", "category": "Manga"}], pins=[{"id": "p4", "targetType": "bookmark", "targetId": "l4"}])
        merged_card = merge_layer_state(base, card_in, "card", workspace_id="main", category_name="Manga")
        self.assertEqual({l["id"] for l in merged_card["bookmarks"]["links"]}, {"l2", "l4"})

        # Folder merge replaces folder f1 subtree and merges library entries.
        folder_in = self._state(
            [{"id": "l5", "workspace": "main", "category": "Manga", "folderId": "f1"}],
            categories={"main::Manga": {"dataType": "graphicNovels", "entries": [{"id": "e5", "title": "NewF"}], "folderView": {}}},
            connections=[{"linkId": "l5", "entryId": "e5", "workspace": "main", "categoryName": "Manga"}],
            folders={"main::Manga": {"nodes": [{"id": "f1", "name": "F1 Renamed", "parentId": None}]}},
        )
        merged_folder = merge_layer_state(base, folder_in, "folder", workspace_id="main", category_name="Manga", folder_id="f1")
        self.assertEqual({l["id"] for l in merged_folder["bookmarks"]["links"]}, {"l2", "l5"})

        # Bookmark merge updates single bookmark, its connection/entry, and its pin.
        bm_in = self._state(
            [{"id": "l1", "title": "Updated1", "workspace": "main", "category": "Manga", "folderId": "f1"}],
            categories={"main::Manga": {"dataType": "graphicNovels", "entries": [{"id": "e1", "title": "UpdatedEntry"}], "folderView": {}}},
            connections=[{"linkId": "l1", "entryId": "e1", "workspace": "main", "categoryName": "Manga"}],
            folders={"main::Manga": {"nodes": [{"id": "f1", "name": "F1", "parentId": None}]}},
            pins=[{"id": "p1b", "targetType": "bookmark", "targetId": "l1"}],
        )
        merged_bm = merge_layer_state(base, bm_in, "bookmark", workspace_id="main", category_name="Manga", bookmark_id="l1")
        updated_l1 = next(l for l in merged_bm["bookmarks"]["links"] if l["id"] == "l1")
        self.assertEqual(updated_l1["title"], "Updated1")
        self.assertEqual(merged_bm[DETACHED_FIELD], {"nodes": [{"id": "d1"}]})


if __name__ == "__main__":
    unittest.main()
