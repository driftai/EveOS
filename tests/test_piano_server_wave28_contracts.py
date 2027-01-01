import io
import json
import sys
import tempfile
import unittest
from email.message import Message
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
PIANO_ROOT = REPO_ROOT / "tools" / "Piano-Auto-Player"
if str(PIANO_ROOT) not in sys.path:
    sys.path.insert(0, str(PIANO_ROOT))

from app import server as piano_server


class DummyPianoHandler(piano_server.Handler):
    def __init__(self, path, method="GET", body=b"", headers=None):
        self.path = path
        self.command = method
        self.headers = Message()
        if body:
            self.headers["Content-Length"] = str(len(body))
        for k, v in (headers or []):
            self.headers[k] = v
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        self.status = None
        self.resp_headers = {}

    def send_response(self, status, message=None):
        self.status = int(status)

    def send_header(self, k, v):
        self.resp_headers[k] = v

    def end_headers(self):
        origin = str(self.headers.get("Origin") or "").strip()
        if piano_server._allowed_cors_origin(origin):
            self.send_header("Access-Control-Allow-Origin", origin)

    def address_string(self):
        return "127.0.0.1"

    def json_body(self):
        return json.loads(self.wfile.getvalue().decode("utf-8"))


class TestPianoServerWave28(unittest.TestCase):
    def test_cors_helpers_and_number_clamping(self):
        self.assertTrue(piano_server._allowed_cors_origin("null"))
        self.assertTrue(piano_server._allowed_cors_origin("http://127.0.0.1:8765"))
        self.assertTrue(piano_server._allowed_cors_origin("http://localhost"))
        self.assertFalse(piano_server._allowed_cors_origin("https://evil.example"))
        self.assertFalse(piano_server._allowed_cors_origin("http://127.0.0.1:8765/path"))
        self.assertEqual(piano_server._integer("bad", 5, 1, 10), 5)
        self.assertEqual(piano_server._integer("999", 5, 1, 10), 10)
        self.assertEqual(piano_server._number("bad", 1.5, 0.5, 3.0), 1.5)
        self.assertEqual(piano_server._number("-5", 1.5, 0.5, 3.0), 0.5)

    def test_get_post_delete_endpoints_with_isolated_mocks(self):
        fake_lib = mock.Mock()
        fake_lib.list.return_value = [{"id": "s1", "title": "Song 1"}]
        fake_lib.catalog.return_value = [{"id": "s1"}]
        fake_lib.get.side_effect = lambda sid: {"id": "s1", "title": "Song 1", "sheet": "a b c"} if sid == "s1" else None
        fake_lib.save.return_value = {"id": "s2", "title": "Saved"}
        fake_lib.update_identifiers.side_effect = lambda sid, ids: {"id": sid, "identifiers": ids} if sid == "s1" else None
        fake_lib.delete.return_value = True

        fake_ctrl = mock.Mock()
        fake_ctrl.toggle_pause.return_value = True
        fake_ctrl.stop.return_value = 3
        fake_ctrl.seek.return_value = 2

        fake_prov = mock.Mock()
        fake_prov.info.return_value = [{"id": "p1"}]
        fake_prov.search.return_value = {"results": [{"title": "Hit"}], "errors": {}}
        fake_prov.best_reference.return_value = {"found": True}
        fake_prov.fetch.return_value = {"title": "Fetched"}

        fake_yt = mock.Mock()
        fake_yt.dependencies.return_value = {"ready": True}
        fake_yt.diagnostics.return_value = {"ok": True}
        fake_yt.session_status.return_value = {"has_cookies": False}
        fake_yt.status.return_value = {"status": "complete"}
        fake_yt.set_session_cookies.return_value = {"has_cookies": True}
        fake_yt.clear_session_cookies.return_value = {"has_cookies": False}
        fake_yt.start.return_value = {"job_id": "j1"}

        fake_alt = mock.Mock()
        fake_alt.dependencies.return_value = {"ready": True}
        fake_alt.search.return_value = [{"title": "Alt"}]

        fake_media = mock.Mock()
        fake_media.resolve.return_value = {"kind": "youtube"}

        with mock.patch.object(piano_server, "LIBRARY", fake_lib), \
             mock.patch.object(piano_server, "CONTROLLER", fake_ctrl), \
             mock.patch.object(piano_server, "PROVIDERS", fake_prov), \
             mock.patch.object(piano_server, "YOUTUBE_PIANO", fake_yt), \
             mock.patch.object(piano_server, "ALTERNATE_SOURCES", fake_alt), \
             mock.patch.object(piano_server, "MEDIA_REFERENCE", fake_media), \
             mock.patch.object(piano_server, "list_windows", return_value=[]):
            # OPTIONS + GET routes
            h_opt = DummyPianoHandler("/api/status", "OPTIONS", headers=[("Origin", "http://127.0.0.1:8765")])
            h_opt.do_OPTIONS()
            self.assertEqual(h_opt.status, 204)
            self.assertEqual(h_opt.resp_headers["Access-Control-Allow-Origin"], "http://127.0.0.1:8765")

            for route, code in [
                ("/api/status", 200),
                ("/api/windows", 200),
                ("/api/songs", 200),
                ("/api/songs?view=frontend", 200),
                ("/api/songs?id=s1", 200),
                ("/api/songs?id=missing", 404),
                ("/api/library/export-song?id=s1", 200),
                ("/api/library/export-song?id=missing", 404),
                ("/api/providers", 200),
                ("/api/youtube/dependencies", 200),
                ("/api/youtube/diagnostics?url=https://youtu.be/abc", 200),
                ("/api/youtube/session", 200),
                ("/api/alternate-sources?q=test", 200),
                ("/api/media/resolve?url=https://youtu.be/abc", 200),
                ("/api/reference?q=song&artist=art", 200),
                ("/api/youtube/status?job=j1", 200),
                ("/api/search?q=", 200),
                ("/api/search?q=song&providers=p1", 200),
                ("/assets/../secret.txt", 404),
                ("/api/unknown", 404),
            ]:
                h = DummyPianoHandler(route)
                h.do_GET()
                self.assertEqual(h.status, code, f"GET {route} got {h.status}")

            # POST routes
            def post(path, obj):
                raw = obj if isinstance(obj, bytes) else json.dumps(obj).encode("utf-8")
                h = DummyPianoHandler(path, "POST", body=raw)
                h.do_POST()
                return h

            self.assertEqual(post("/api/parse", b"{bad").status, 400)
            self.assertEqual(post("/api/parse", {"sheet": "t y u"}).status, 200)
            self.assertEqual(post("/api/preview", {"sheet": ""}).status, 400)
            self.assertEqual(post("/api/preview", {"sheet": "t y u"}).status, 200)
            self.assertEqual(post("/api/preview-performance", {"performance": []}).status, 400)
            self.assertEqual(post("/api/preview-performance", {"performance": [{"key": "t", "at_ms": 0, "duration_ms": 50}]}).status, 200)
            self.assertEqual(post("/api/play", {"sheet": "t y u", "dry_run": True}).status, 200)
            self.assertEqual(post("/api/play-performance", {"performance": [{"key": "t", "at_ms": 0, "duration_ms": 50}]}).status, 200)
            self.assertTrue(post("/api/pause", {}).json_body()["paused"])
            self.assertEqual(post("/api/stop", {}).json_body()["resume_event"], 3)
            self.assertEqual(post("/api/seek", {"event_index": 2}).json_body()["event_index"], 2)
            self.assertEqual(post("/api/songs/identifiers", {"id": "s1", "identifiers": {"author": "A"}}).status, 200)
            self.assertEqual(post("/api/songs/identifiers", {"id": "", "identifiers": {}}).status, 400)
            self.assertEqual(post("/api/songs", {"title": "Empty"}).status, 400)
            self.assertEqual(post("/api/songs", {"title": "Full", "sheet": "t y u"}).status, 200)
            self.assertEqual(post("/api/import", {"url": "https://example.com/1"}).status, 200)
            self.assertEqual(post("/api/youtube/session", {"cookies": "a=1"}).status, 200)
            self.assertEqual(post("/api/youtube/session", {"cookies": ""}).status, 400)
            self.assertEqual(post("/api/youtube/session/clear", {}).status, 200)
            self.assertEqual(post("/api/youtube", {"url": "https://youtu.be/abc"}).status, 200)
            self.assertEqual(post("/api/unknown", {}).status, 404)

            # DELETE routes
            hd1 = DummyPianoHandler("/api/youtube/session", "DELETE")
            hd1.do_DELETE()
            self.assertEqual(hd1.status, 200)
            hd2 = DummyPianoHandler("/api/songs/s1", "DELETE")
            hd2.do_DELETE()
            self.assertTrue(hd2.json_body()["ok"])
            hd3 = DummyPianoHandler("/api/other", "DELETE")
            hd3.do_DELETE()
            self.assertEqual(hd3.status, 404)


if __name__ == "__main__":
    unittest.main()
