import io
import json
import os
import sys
import tempfile
import unittest
from email.message import Message
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server_modules import audioflix_instagram_browser_auth as ig_auth
from server_modules import audioflix_spotify_match as sp_match
from server_modules import eve_state_store_api_post as api_post
from server_modules.eve_state_store_transaction import InvalidCategoryRepresentation
from server_modules.eve_state_store_transaction_service import GENERATION_HEADER, StaleGeneration


class FakeHandler:
    def __init__(self, body=b"{}", headers=None):
        self.headers = Message()
        self.headers["Content-Length"] = str(len(body))
        for k, v in (headers or []):
            self.headers.add_header(k, v)
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        self.status = None

    def send_response(self, status): self.status = int(status)
    def send_header(self, k, v): pass
    def end_headers(self): pass
    def resp(self): return json.loads(self.wfile.getvalue().decode("utf-8"))


class TestServerIgMatchPostWave28(unittest.TestCase):
    def test_instagram_browser_auth_start_status_ready_and_disconnect(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_file = Path(tmp) / "ig-session.json"
            prof_dir = Path(tmp) / "profile"
            requests_seen = []

            def fake_req(method, path, payload=None, timeout=20):
                requests_seen.append((method, path))
                if path == "/health":
                    return {"ok": True}
                if path.startswith("/tabs?"):
                    return {"tabs": [{"tabId": "tab-1"}]}
                if path.endswith("/evaluate"):
                    return {"result": {"likelyAuthenticated": True}}
                return {"ok": True}

            with mock.patch.object(ig_auth, "_state_path", return_value=state_file), \
                 mock.patch.object(ig_auth, "_profile_dir", return_value=prof_dir), \
                 mock.patch.object(ig_auth, "_request", side_effect=fake_req):
                s = ig_auth.start()
                self.assertTrue(s["ok"] and s["connected"])
                self.assertTrue(state_file.is_file())
                st = ig_auth.status()
                self.assertEqual(st["state"], "connected")
                self.assertTrue(ig_auth.browser_session_ready())
                self.assertEqual(ig_auth.auth_user_id(), ig_auth.AUTH_USER_ID)
                self.assertEqual(ig_auth.auth_port(), ig_auth.AUTH_PORT)
                disc = ig_auth.disconnect()
                self.assertEqual(disc["state"], "disconnected")
                self.assertFalse(state_file.exists())

            # Unauthenticated + startup failure paths
            with mock.patch.object(ig_auth, "_state_path", return_value=state_file), \
                 mock.patch.object(ig_auth, "_start_server", return_value=False):
                self.assertFalse(ig_auth.start()["ok"])
            with mock.patch.object(ig_auth, "_state_path", return_value=state_file), \
                 mock.patch.object(ig_auth, "_find_tab", return_value=None):
                self.assertEqual(ig_auth.status()["state"], "not_started")

    def test_spotify_match_embed_parse_hydrate_rank_and_find(self):
        self.assertEqual(sp_match.spotify_track_id("https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT"), "4cOdK2wGLETKBW3PvgPWqT")
        self.assertEqual(sp_match.spotify_track_id("not-spotify"), "")
        self.assertEqual(sp_match._normalize_search_query('FloatingAway "Remix"*'), "Floating Away Remix")

        embed_html = '<script type="application/json">{"name":"Test Song","duration":200000,"artists":[{"name":"Artist"}],"audioPreview":{"url":"https://p.scdn.co/a"}}</script>'
        parsed = sp_match.parse_embed_html(embed_html)
        self.assertEqual(parsed["title"], "Test Song")
        self.assertEqual(parsed["duration_ms"], 200000)

        # Dedupe + hydrate flat rows with fake ydl
        class FakeYdl:
            def extract_info(self, target, download=False):
                if target.startswith("ytsearch"):
                    return {"entries": [{"id": "v1", "title": "Artist - Test Song"}, {"id": "v2", "title": "Artist - Test Song (Live)", "duration": 200}]}
                if "music.youtube.com" in target:
                    return {"entries": [{"id": "v1", "view_count": 5000}]}
                return {"id": "v1", "duration": 200, "formats": [{"vcodec": "none", "acodec": "opus", "abr": 140}]}

        rows = sp_match._collect_search_rows(FakeYdl(), "Artist Test Song", 5)
        hydrated = sp_match._hydrate_flat_rows(FakeYdl(), rows, limit=4)
        self.assertEqual(hydrated[0]["duration"], 200)
        self.assertEqual(sp_match.best_audio_abr(hydrated[0]), 140.0)
        self.assertEqual(sp_match.quality_tier(140.0), 0)
        self.assertEqual(sp_match.quality_tier(100.0), 1)
        self.assertEqual(sp_match.quality_tier(64.0), 2)

        res = sp_match.find_youtube_match(
            "spotify:track:4cOdK2wGLETKBW3PvgPWqT",
            opener=lambda req: embed_html.encode("utf-8"),
            searcher=lambda q, n: [
                {"id": "bad1", "title": ""},
                {"id": "bad2", "title": "No dur"},
                {"id": "bad3", "title": "Wrong len", "duration": 300},
                {"id": "bad4", "title": "Test Song 1 hour loop", "duration": 200},
                {"id": "bad5", "title": "Test Song (Live)", "duration": 200},
                {"id": "good1", "title": "Artist - Test Song", "duration": 200, "view_count": 10000, "abr": 130},
            ],
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["match"]["id"], "good1")
        self.assertEqual(len(res["rejected"]), 5)
        self.assertFalse(sp_match.find_youtube_match("invalid")["ok"])

    def test_eve_state_store_api_post_all_endpoints_and_conditional_save(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_dir = root / "import_src"
            src_dir.mkdir()
            dst_dir = root / "backup_dst"
            progress_events = []

            def make_deps(conditional=None):
                return {
                    "begin_operation_progress": lambda **kw: progress_events.append(("begin", kw)),
                    "finish_operation_progress": lambda **kw: progress_events.append(("finish", kw)),
                    "make_progress_callback": lambda kind: (lambda *a: None),
                    "collect_status": lambda: {"ok": True},
                    "default_store_root": root / "default",
                    "empty_unified_state": lambda: {"bookmarks": {"links": []}},
                    "ensure_destination_ready": lambda p, overwrite=False, layer="store": (p.mkdir(parents=True, exist_ok=True), p)[1],
                    "extract_layer_state": lambda st, **kw: st,
                    "get_active_store_root": lambda: root / "active",
                    "get_active_store_selection": lambda: {"requestedPath": str(root / "active")},
                    "logger": mock.Mock(),
                    "merge_layer_state": lambda cur, inc, **kw: cur,
                    "normalize_modular_bookmark_filenames": lambda: {"normalized": 1},
                    "pick_folder_path_native": lambda initial: str(root),
                    "read_modular_state": lambda: {"bookmarks": {"links": []}},
                    "read_state_from_root": lambda p: {"metadata": {"type": "workspace", "workspaceId": "w1"}, "bookmarks": {}},
                    "resolve_destination_path": lambda p: Path(p),
                    "resolve_store_path": lambda p: Path(p),
                    "set_active_store_root": lambda p, **kw: Path(p),
                    "valid_layer_scopes": {"store", "tab", "card", "folder", "bookmark"},
                    "write_card_layer_backup_to_root": lambda st, dst, **kw: {"summary": {"card": 1}},
                    "write_folder_layer_backup_to_root": lambda st, dst, **kw: {"summary": {"folder": 1}},
                    "write_modular_state": lambda st, **kw: {"summary": {"saved": 1}},
                    "write_state_to_root": lambda st, dst, **kw: {"summary": {"store": 1}},
                    **({"write_modular_state_conditional": conditional} if conditional else {}),
                }

            deps = make_deps()
            # pick-folder, path, normalize-filenames
            h = FakeHandler(json.dumps({"initialPath": str(root)}).encode())
            self.assertTrue(api_post.handle_post_request(h, "/api/eve-state/modular/pick-folder", deps))
            self.assertTrue(h.resp()["ok"])

            h = FakeHandler(json.dumps({"path": "<default>"}).encode())
            self.assertTrue(api_post.handle_post_request(h, "/api/eve-state/modular/path", deps))
            self.assertTrue(h.resp()["ok"])

            h = FakeHandler(b"")
            self.assertTrue(api_post.handle_post_request(h, "/api/eve-state/modular/normalize-filenames", deps))
            self.assertTrue(h.resp()["ok"])

            # backup-layer: invalid layer + card/folder/store
            h = FakeHandler(json.dumps({"layer": "bad"}).encode())
            api_post.handle_post_request(h, "/api/eve-state/modular/backup-layer", deps)
            self.assertEqual(h.status, 400)
            for layer in ("card", "folder", "store"):
                h = FakeHandler(json.dumps({"layer": layer, "destinationPath": str(dst_dir / layer)}).encode())
                api_post.handle_post_request(h, "/api/eve-state/modular/backup-layer", deps)
                self.assertEqual(h.status, 200)

            # import-layer: missing sourcePath + valid inferred workspace->tab
            h = FakeHandler(json.dumps({}).encode())
            api_post.handle_post_request(h, "/api/eve-state/modular/import-layer", deps)
            self.assertEqual(h.status, 400)
            h = FakeHandler(json.dumps({"sourcePath": str(src_dir)}).encode())
            api_post.handle_post_request(h, "/api/eve-state/modular/import-layer", deps)
            self.assertEqual(h.status, 200)
            self.assertEqual(h.resp()["layer"], "tab")

            # Unknown path returns False
            self.assertFalse(api_post.handle_post_request(FakeHandler(), "/api/other", deps))

            # Conditional save: missing gen -> 428, bad gen -> 400, StaleGeneration -> 409, InvalidCategory -> 400, valid -> 200
            valid_gen = "v3:" + ("a" * 64) + ":absent"
            body = json.dumps({"bookmarks": {}}).encode()
            h428 = FakeHandler(body)
            api_post.handle_post_request(h428, "/api/eve-state/modular/save", make_deps(conditional=lambda *a, **k: {"summary": {}}))
            self.assertEqual(h428.status, 428)

            h400 = FakeHandler(body, headers=[(GENERATION_HEADER, "bad-token")])
            api_post.handle_post_request(h400, "/api/eve-state/modular/save", make_deps(conditional=lambda *a, **k: {"summary": {}}))
            self.assertEqual(h400.status, 400)

            h409 = FakeHandler(body, headers=[(GENERATION_HEADER, valid_gen)])
            api_post.handle_post_request(h409, "/api/eve-state/modular/save", make_deps(conditional=mock.Mock(side_effect=StaleGeneration("stale"))))
            self.assertEqual(h409.status, 409)

            h_inv = FakeHandler(body, headers=[(GENERATION_HEADER, valid_gen)])
            api_post.handle_post_request(h_inv, "/api/eve-state/modular/save", make_deps(conditional=mock.Mock(side_effect=InvalidCategoryRepresentation("bad cat"))))
            self.assertEqual(h_inv.status, 400)

            h200 = FakeHandler(body, headers=[(GENERATION_HEADER, valid_gen)])
            api_post.handle_post_request(h200, "/api/eve-state/modular/save", make_deps(conditional=lambda *a, **k: {"summary": {"ok": 1}}))
            self.assertEqual(h200.status, 200)


if __name__ == "__main__":
    unittest.main()
