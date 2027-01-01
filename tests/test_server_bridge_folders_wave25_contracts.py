"""Behavioral contracts for audioflix_bridge HTTP routing/auth and eve_state_store_files_folders."""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import time
import unittest
from http import HTTPStatus
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server_modules import audioflix_bridge as bridge
from server_modules import eve_state_store_files_folders as folders_mod


class _FakeHttpHandler:
    def __init__(self, *, client_ip="127.0.0.1", headers=None, body=b"", port=8765):
        self.client_address = (client_ip, 50000)
        self.headers = dict(headers or {})
        if body and "Content-Length" not in self.headers:
            self.headers["Content-Length"] = str(len(body))
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        self.server = SimpleNamespace(server_address=("127.0.0.1", port))
        self.status = None
        self.sent_headers = {}

    def send_response(self, status):
        self.status = int(status)

    def send_header(self, k, v):
        self.sent_headers[k] = v

    def end_headers(self):
        pass

    def json_body(self):
        return json.loads(self.wfile.getvalue().decode("utf-8"))


class AudioflixBridgeWave25Tests(unittest.TestCase):
    def test_auth_gates_control_provider_capture_and_cli(self):
        # Localhost vs external IP + chrome-extension CORS
        h_local = _FakeHttpHandler(headers={"Origin": "chrome-extension://abcdef"})
        self.assertTrue(bridge._can_control(h_local))
        bridge._send_json(h_local, {"ok": True})
        self.assertEqual(h_local.sent_headers.get("Access-Control-Allow-Origin"), "chrome-extension://abcdef")

        h_ext = _FakeHttpHandler(client_ip="192.168.1.50")
        self.assertFalse(bridge._can_control(h_ext))
        h_ipv4_mapped = _FakeHttpHandler(client_ip="::ffff:127.0.0.1", headers={"Origin": "http://127.0.0.1:8765"})
        self.assertTrue(bridge._can_control(h_ipv4_mapped))

        # _can_start_provider_capture: same-origin localhost succeeds, wrong port or evil origin rejected
        ok_hdrs = {
            "Content-Type": "application/json",
            "X-EveOS-Provider-Capture": "v1",
            "Origin": "http://127.0.0.1:8765",
            "Host": "127.0.0.1:8765",
            "Sec-Fetch-Site": "same-origin",
        }
        self.assertTrue(bridge._can_start_provider_capture(_FakeHttpHandler(headers=ok_hdrs)))
        self.assertFalse(bridge._can_start_provider_capture(_FakeHttpHandler(headers={**ok_hdrs, "Origin": "http://127.0.0.1:9999"})))
        self.assertFalse(bridge._can_start_provider_capture(_FakeHttpHandler(headers={**ok_hdrs, "Content-Type": "text/plain"})))

        # file:// / opaque origin requires verified install capability key
        file_hdrs = {"Content-Type": "application/json", "X-EveOS-Provider-Capture": "v1", "Origin": "null", "X-EveOS-Provider-File-Auth": "secret"}
        with patch.object(bridge._file_auth, "verify", side_effect=lambda v: v == "secret"):
            self.assertTrue(bridge._can_start_provider_capture(_FakeHttpHandler(headers=file_hdrs)))
            self.assertFalse(bridge._can_start_provider_capture(_FakeHttpHandler(headers={**file_hdrs, "X-EveOS-Provider-File-Auth": "bad"})))

        # _can_cli_control rejects browser Origin headers
        self.assertTrue(bridge._can_cli_control(_FakeHttpHandler()))
        self.assertFalse(bridge._can_cli_control(_FakeHttpHandler(headers={"Origin": "http://127.0.0.1:8765"})))

    def test_get_and_post_dispatch_and_error_guards(self):
        with patch("server_modules.audioflix_spotify_http.handle_get_request", return_value=False), \
             patch("server_modules.audioflix_spotify_edge_http.handle_get_request", return_value=False), \
             patch.object(bridge, "list_devices", return_value={"ok": True, "devices": [{"id": "d1"}]}), \
             patch.object(bridge, "get_voice_debug", return_value=[{"id": "v1"}]):
            h1 = _FakeHttpHandler()
            self.assertTrue(bridge.handle_get_request(h1, "/api/audioflix/status", {}))
            self.assertEqual(h1.json_body()["devices"], [])

            h2 = _FakeHttpHandler()
            self.assertTrue(bridge.handle_get_request(h2, "/api/audioflix/devices", {"force": ["1"]}))
            self.assertEqual(len(h2.json_body()["devices"]), 1)

            h3 = _FakeHttpHandler()
            self.assertTrue(bridge.handle_get_request(h3, "/api/audioflix/voice-debug", {}))
            self.assertEqual(h3.json_body()["players"], [{"id": "v1"}])

            h_forb = _FakeHttpHandler(client_ip="10.0.0.2")
            self.assertTrue(bridge.handle_get_request(h_forb, "/api/audioflix/voice-debug", {}))
            self.assertEqual(h_forb.status, int(HTTPStatus.FORBIDDEN))

            self.assertFalse(bridge.handle_get_request(_FakeHttpHandler(), "/api/unrelated", {}))

        # POST provider capture auth + size guards + qualify-volume CLI guard + action dispatch
        with patch("server_modules.audioflix_spotify_http.handle_post_request", return_value=False), \
             patch("server_modules.audioflix_spotify_edge_http.handle_post_request", return_value=False):
            h_unauth = _FakeHttpHandler(body=b'{"x":1}')
            self.assertTrue(bridge.handle_post_request(h_unauth, "/api/audioflix/provider-capture/start"))
            self.assertEqual(h_unauth.status, int(HTTPStatus.FORBIDDEN))

            h_big = _FakeHttpHandler(headers={"Content-Length": str(200 * 1024)})
            self.assertTrue(bridge.handle_post_request(h_big, "/api/audioflix/provider-capture/chunk"))
            self.assertEqual(h_big.status, int(HTTPStatus.REQUEST_ENTITY_TOO_LARGE))

            h_cli_bad = _FakeHttpHandler(headers={"Origin": "http://127.0.0.1:8765"}, body=b"{}")
            self.assertTrue(bridge.handle_post_request(h_cli_bad, "/api/audioflix/spotify-browser/qualify-volume"))
            self.assertEqual(h_cli_bad.status, int(HTTPStatus.FORBIDDEN))

            with patch.object(bridge, "warm", return_value={"ok": True, "warmed": True}):
                h_ok = _FakeHttpHandler(body=b"{}")
                self.assertTrue(bridge.handle_post_request(h_ok, "/api/audioflix/warm"))
                self.assertTrue(h_ok.json_body()["warmed"])

            with patch.object(bridge, "warm", side_effect=RuntimeError("audio fail")):
                h_err = _FakeHttpHandler(body=b"{}")
                self.assertTrue(bridge.handle_post_request(h_err, "/api/audioflix/warm"))
                self.assertEqual(h_err.status, int(HTTPStatus.BAD_REQUEST))

            self.assertFalse(bridge.handle_post_request(_FakeHttpHandler(), "/api/unknown"))


class StateStoreFilesFoldersWave25Tests(unittest.TestCase):
    def test_folder_tree_normalization_counts_moves_merges_and_layout(self):
        # 1. Tree normalization: deduplicates ids, roots orphan/self parents, sorts deterministically
        tree = folders_mod.normalize_bookmark_folder_tree({
            "nodes": [
                {"id": "f2", "name": "Beta", "parentId": "missing", "order": 1},
                {"id": "f1", "name": "Alpha", "parentId": "f1", "order": 0},
                {"id": "f1", "name": "DupAlpha", "order": 9},
                {"id": "f3", "name": "Child", "parentId": "f1", "order": "bad"},
                {"name": "Generated"},
            ],
            "settings": {"clickBehaviorMode": "single"},
        })
        ids = [n["id"] for n in tree["nodes"]]
        self.assertEqual(len(ids), 4)
        by_id = {n["id"]: n for n in tree["nodes"]}
        self.assertIsNone(by_id["f1"]["parentId"])
        self.assertIsNone(by_id["f2"]["parentId"])
        self.assertEqual(by_id["f3"]["parentId"], "f1")
        self.assertIn("--", folders_mod.build_bookmark_folder_dirname(by_id["f1"]))

        with tempfile.TemporaryDirectory() as tmp:
            cards_root = Path(tmp) / "cards"
            cards_root.mkdir()

            # Legacy duplicate card folder + canonical card folder to exercise merge & normalization
            canonical = cards_root / folders_mod.folder_name("Manga", "card")
            (canonical / "entries").mkdir(parents=True)
            (canonical / "card.json").write_text(json.dumps({"categoryName": "Manga"}), encoding="utf-8")
            (canonical / "entries" / "bm1.json").write_text(json.dumps({"id": "link-1", "title": "Old"}), encoding="utf-8")
            (canonical / "entries" / "bm2.json").write_text(json.dumps({"id": "link-2", "title": "Keep"}), encoding="utf-8")
            (canonical / "_library-unlinked.json").write_text(json.dumps({"entries": [{"id": "e1"}]}), encoding="utf-8")

            dup = cards_root / "Manga Legacy"
            (dup / "entries").mkdir(parents=True)
            (dup / "folders" / "sub" / "entries").mkdir(parents=True)
            (dup / "folders" / "sub" / "folder.json").write_text(json.dumps({"id": "sf1"}), encoding="utf-8")
            (dup / "folders" / "sub" / "entries" / "nested.json").write_text(json.dumps({"id": "link-nested"}), encoding="utf-8")
            (dup / "card.json").write_text(json.dumps({"categoryName": "Manga"}), encoding="utf-8")
            newer_bm1 = dup / "entries" / "bm1.json"
            newer_bm1.write_text(json.dumps({"id": "link-1", "title": "Newer"}), encoding="utf-8")
            now_ns = int(time.time() * 1e9) + 5_000_000_000
            os.utime(newer_bm1, ns=(now_ns, now_ns))
            # Different link id with colliding filename gets unique candidate name
            (dup / "entries" / "bm2.json").write_text(json.dumps({"id": "link-999", "title": "Collision"}), encoding="utf-8")
            (dup / "_library-unlinked.json").write_text(json.dumps({"entries": [{"id": "e1"}, {"id": "e2"}]}), encoding="utf-8")

            # Also add a non-canonical standalone folder that gets renamed
            rename_me = cards_root / "Books Old"
            (rename_me / "entries").mkdir(parents=True)
            (rename_me / "card.json").write_text(json.dumps({"categoryName": "Books"}), encoding="utf-8")

            folders_mod.normalize_workspace_card_layout(cards_root, "main")

            self.assertFalse(dup.exists())
            self.assertTrue((cards_root / folders_mod.folder_name("Books", "card")).is_dir())
            # Newer bm1 won, colliding bm2 preserved as unique file, nested folder copied, unlinked deduped
            self.assertEqual(json.loads((canonical / "entries" / "bm1.json").read_text(encoding="utf-8"))["title"], "Newer")
            self.assertEqual(folders_mod.count_card_bookmarks(canonical, {"bookmarkFolder": "entries"}), 4)
            self.assertEqual(folders_mod.count_card_folder_nodes(canonical), 1)
            unlinked = json.loads((canonical / "_library-unlinked.json").read_text(encoding="utf-8"))
            self.assertEqual([e["id"] for e in unlinked["entries"]], ["e1", "e2"])
            card_meta = json.loads((canonical / "card.json").read_text(encoding="utf-8"))
            self.assertEqual(card_meta["bookmarkCount"], 4)
            self.assertEqual(card_meta["folderCount"], 1)


if __name__ == "__main__":
    unittest.main()
