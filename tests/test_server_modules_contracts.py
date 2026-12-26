import io
import os
import sys
import tempfile
import unittest
from http import HTTPStatus
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server_modules import audioflix_bridge_ports as bridge_ports
from server_modules import eveos_update_plan as update_plan
from server_modules import lightpanda_metadata as lp_meta


class _FakeHandler:
    def __init__(self, range_header=None):
        self.headers = {"Range": range_header} if range_header is not None else {}
        self.status = None
        self.sent_headers = {}
        self.errors = []
        self.wfile = io.BytesIO()

    def send_response(self, status):
        self.status = int(status)

    def send_header(self, k, v):
        self.sent_headers[k] = v

    def end_headers(self):
        pass

    def send_error(self, status, message=""):
        self.errors.append((int(status), message))


class ServerModulesContractTests(unittest.TestCase):
    def test_eveos_update_plan_classification_diffs_and_plan_building(self):
        self.assertEqual(update_plan._classify("EveOS.html"), ("browser",))
        self.assertEqual(update_plan._classify("js/app.js"), ("browser",))
        self.assertEqual(update_plan._classify("server/python-server.py"), ("web",))
        self.assertEqual(update_plan._classify("server/gemini-backend/app.py"), ("gemini",))
        self.assertIn("spotifyEngine", update_plan._classify("server_modules/audioflix_spotify_edge.py"))
        self.assertIn("web", update_plan._classify("server_modules/audioflix_spotify_edge.py"))
        self.assertEqual(update_plan._classify("server_modules/eveos_server_status.py"), ("web",))
        self.assertIn("localControl", update_plan._classify("server_modules/gemini_control.py"))
        self.assertIn("gemini", update_plan._classify("server_modules/gemini_control.py"))
        self.assertEqual(update_plan._classify("tools/World-Book/app.js"), ("worldBook",))
        self.assertEqual(update_plan._classify("tools/Bookmark-Intel/x.py"), ("bookmarkIntel",))
        self.assertEqual(update_plan._classify("tools/WatchFusion/server.js"), ("watchFusion",))
        self.assertEqual(update_plan._classify("tools/Piano-Auto-Player/a.py"), ("piano",))
        self.assertEqual(update_plan._classify("tools/Nexus-Browser/a.js"), ("nexusBrowser",))
        self.assertEqual(update_plan._classify("tools/local-moe/a.py"), ("localMoe",))
        self.assertEqual(update_plan._classify("config/custom.json"), ("review",))

        before = {"files": {"a.js": {"digest": "1", "components": ("browser",)}, "old.js": {"digest": "2", "components": ("web",)}}}
        after = {"files": {"a.js": {"digest": "9", "components": ("browser",)}, "new.json": {"digest": "3", "components": ("review",)}}}
        diff = update_plan._changed_files(before, after)
        by_path = {d["path"]: d["kind"] for d in diff}
        self.assertEqual(by_path, {"a.js": "modified", "new.json": "added", "old.js": "deleted"})

        self.assertTrue(update_plan._valid_baseline(update_plan._BASELINE))
        self.assertFalse(update_plan._valid_baseline({"files": {}, "components": {}}))
        st = update_plan.startup_status()
        self.assertTrue(st["ok"])
        self.assertIn("browser", st["componentFingerprints"])

        fake_current = {
            "capturedAt": "2026-12-26T00:00:00Z",
            "files": dict(update_plan._BASELINE["files"], **{"config/new.json": {"digest": "x", "components": ("review",)}}),
            "components": dict(update_plan._BASELINE["components"], review="changed-hash"),
        }
        plan = update_plan._build_plan(fake_current)
        self.assertTrue(plan["changed"])
        self.assertTrue(plan["reviewRequired"])
        self.assertEqual(plan["actions"][0]["component"], "review")

    def test_lightpanda_metadata_extraction_scoring_and_merging(self):
        self.assertTrue(lp_meta._looks_blocked_title("Just a moment..."))
        self.assertFalse(lp_meta._looks_blocked_title("Real Anime Title"))
        self.assertTrue(lp_meta._looks_generic_title("Home", "https://site.example/show/1"))
        self.assertTrue(lp_meta._looks_generic_title("site", "https://www.site.example/show/1"))
        self.assertFalse(lp_meta._looks_generic_title("Fullmetal Alchemist", "https://www.site.example/show/1"))
        self.assertEqual(lp_meta._truncate_text("alpha   beta   gamma", 10), "alpha b...")

        html = """
        <html><head>
          <base href="https://media.example/app/">
          <title>Fallback Title</title>
          <meta property="og:title" content="Great Series &amp; More">
          <meta name="description" content="Short summary.">
          <meta property="og:image" content="covers/hero.png">
          <link rel="canonical" href="/series/1">
          <link rel="icon" href="favicon.ico">
        </head><body>
          <a href="/ep/1">Episode One</a>
          <a href="https://other.example/ad">External</a>
          <a href="javascript:void(0)">Skip JS</a>
          <a href="/ep/1">Episode One</a>
        </body></html>
        """
        meta = lp_meta.extract_lightpanda_metadata(html, "https://media.example/series/1")
        self.assertEqual(meta["title"], "Great Series & More")
        self.assertEqual(meta["coverUrl"], "https://media.example/app/covers/hero.png")
        self.assertEqual(meta["canonicalUrl"], "https://media.example/series/1")
        self.assertEqual(meta["icon"], "https://media.example/app/favicon.ico")
        self.assertEqual(len(meta["quickLinks"]), 1)
        self.assertFalse(lp_meta._is_weak_metadata(meta))
        self.assertGreater(lp_meta._metadata_score(meta), 100)

        weak = {"title": "Home", "genericTitle": True, "blocked": False, "description": "Hi", "quickLinks": []}
        self.assertTrue(lp_meta._is_weak_metadata(weak))
        merged = lp_meta._merge_metadata(weak, meta, "https://media.example/series/1")
        self.assertEqual(merged["title"], "Great Series & More")
        self.assertEqual(merged["coverUrl"], meta["coverUrl"])
        self.assertEqual(merged["quality"]["quickLinkCount"], 1)

    def test_audioflix_bridge_ports_ranges_file_serving_and_port_listing(self):
        self.assertEqual(bridge_ports._parse_range("bytes=0-9", 100), (0, 9))
        self.assertEqual(bridge_ports._parse_range("bytes=50-", 100), (50, 99))
        self.assertEqual(bridge_ports._parse_range("bytes=-10", 100), (90, 99))
        self.assertEqual(bridge_ports._parse_range("bytes=200-300", 100), "invalid")
        self.assertEqual(bridge_ports._parse_range("bytes=-0", 100), "invalid")
        self.assertIsNone(bridge_ports._parse_range("items=0-5", 100))
        self.assertIsNone(bridge_ports._parse_range("bytes=0-1,2-3", 100))

        self.assertTrue(bridge_ports._remote_media_type_allowed("audio/mpeg; charset=utf-8"))
        self.assertTrue(bridge_ports._remote_media_type_allowed("application/vnd.apple.mpegurl"))
        self.assertFalse(bridge_ports._remote_media_type_allowed("text/html"))

        with tempfile.TemporaryDirectory() as tmp:
            audio = Path(tmp) / "sample.mp3"
            audio.write_bytes(b"0123456789ABCDEF")
            self.assertTrue(bridge_ports._is_within(str(audio), tmp))

            h_full = _FakeHandler()
            bridge_ports._serve_file_ranged(h_full, str(audio), "audio/mpeg")
            self.assertEqual(h_full.status, int(HTTPStatus.OK))
            self.assertEqual(h_full.wfile.getvalue(), b"0123456789ABCDEF")

            h_part = _FakeHandler("bytes=4-7")
            bridge_ports._serve_file_ranged(h_part, str(audio), "audio/mpeg")
            self.assertEqual(h_part.status, int(HTTPStatus.PARTIAL_CONTENT))
            self.assertEqual(h_part.sent_headers["Content-Range"], "bytes 4-7/16")
            self.assertEqual(h_part.wfile.getvalue(), b"4567")

            h_bad = _FakeHandler("bytes=50-60")
            bridge_ports._serve_file_ranged(h_bad, str(audio), "audio/mpeg")
            self.assertEqual(h_bad.status, int(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE))

            replies = []
            send_json = lambda _h, body, code=HTTPStatus.OK: replies.append((int(code), body))
            self.assertTrue(bridge_ports.handle_port_get_request(_FakeHandler(), "/api/audioflix/port/list", {}, send_json))
            self.assertEqual(replies[-1][0], int(HTTPStatus.BAD_REQUEST))
            self.assertTrue(bridge_ports.handle_port_get_request(
                _FakeHandler(), "/api/audioflix/port/list", {"path": [str(Path(tmp) / "missing")]}, send_json
            ))
            self.assertEqual(replies[-1][0], int(HTTPStatus.NOT_FOUND))


if __name__ == "__main__":
    unittest.main()
