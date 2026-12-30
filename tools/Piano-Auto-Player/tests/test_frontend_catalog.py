import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.request import urlopen
import threading

from app import server
from app.library import SongLibrary


class FrontendCatalogTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.library = SongLibrary(Path(self.temp.name) / "songs.json")
        self.library.save({"id": "one", "title": "First", "sheet": "abc"})
        self.library.save({"id": "two", "title": "Second", "performance": [
            {"key": "a", "at_ms": 0, "duration_ms": 100}
        ]})

    def test_warm_catalog_does_not_reopen_heavy_library(self):
        with patch.object(self.library, "_read", wraps=self.library._read) as reads:
            cards = self.library.catalog()
            self.assertEqual(reads.call_count, 1)
            self.assertEqual({row["id"]: row["kind"] for row in cards}, {"one": "song", "two": "recording"})
            for row in cards:
                self.assertNotIn("sheet", row)
                self.assertNotIn("performance", row)
            next(row for row in cards if row["id"] == "two")["title"] = "Changed outside library"
            self.assertEqual(next(row for row in self.library.catalog() if row["id"] == "two")["title"], "Second")
            self.assertEqual(reads.call_count, 1)
        self.library.save({"id": "two", "title": "Renamed"})
        self.assertEqual(next(row for row in self.library.catalog() if row["id"] == "two")["title"], "Renamed")
        self.library.delete("two")
        self.assertEqual([row["id"] for row in self.library.catalog()], ["one"])

    def test_external_replacement_is_observed_and_invalid_json_is_not_empty(self):
        self.library.catalog()
        new = self.library.path.with_name("replacement.json")
        new.write_text('{"songs":[]}', encoding="utf-8")
        new.replace(self.library.path)
        self.assertEqual(self.library.catalog(), [])
        self.library.path.write_text("{invalid", encoding="utf-8")
        with self.assertRaises(json.JSONDecodeError):
            self.library.catalog()

    def test_http_keeps_full_library_and_single_song_contracts(self):
        with patch.object(server, "LIBRARY", self.library):
            with server.PianoHTTPServer(("127.0.0.1", 0), server.Handler) as httpd:
                worker = threading.Thread(target=httpd.serve_forever, daemon=True)
                worker.start()
                try:
                    base = f"http://127.0.0.1:{httpd.server_port}/api/songs"
                    def read(query):
                        with urlopen(base + query, timeout=3) as response:
                            return json.load(response)
                    self.assertTrue(read("?view=frontend")["authoritative"])
                    compact = {row["id"]: row for row in read("?view=frontend")["songs"]}
                    full = {row["id"]: row for row in read("")["songs"]}
                    self.assertEqual(set(compact), set(full))
                    self.assertNotIn("performance", compact["two"])
                    self.assertTrue(full["two"]["performance"])
                    self.assertEqual(read("?id=one")["song"]["sheet"], "abc")
                finally:
                    httpd.shutdown()
                    worker.join(3)

    def test_http_cors_only_echoes_supported_local_origins(self):
        from urllib.request import Request
        accepted = ["null", "http://localhost", "http://localhost:8765", "http://127.0.0.1:8765"]
        refused = ["https://localhost", "http://localhost.example.invalid", "http://127.0.0.10",
                   "http://localhost@foreign.invalid", "http://localhost:99999", "http://localhost/path"]
        with server.PianoHTTPServer(("127.0.0.1", 0), server.Handler) as httpd:
            worker = threading.Thread(target=httpd.serve_forever, daemon=True)
            worker.start()
            try:
                base = f"http://127.0.0.1:{httpd.server_port}/api/status"
                for origin in accepted + refused:
                    with self.subTest(origin=origin):
                        request = Request(base, method="OPTIONS", headers={"Origin": origin})
                        with urlopen(request, timeout=3) as response:
                            self.assertEqual(response.status, 204)
                            self.assertEqual(response.headers.get("Access-Control-Allow-Origin"), origin if origin in accepted else None)
            finally:
                httpd.shutdown()
                worker.join(3)

    def test_http_json_body_must_be_an_object(self):
        from urllib.request import Request
        from urllib.error import HTTPError
        with server.PianoHTTPServer(("127.0.0.1", 0), server.Handler) as httpd:
            worker = threading.Thread(target=httpd.serve_forever, daemon=True)
            worker.start()
            try:
                base = f"http://127.0.0.1:{httpd.server_port}/api/parse"
                for raw in (b"null", b"[]", b'"text"', b"42", b"{invalid"):
                    with self.subTest(raw=raw):
                        request = Request(base, data=raw, headers={"Content-Type":"application/json"})
                        with self.assertRaises(HTTPError) as rejected:
                            urlopen(request, timeout=3)
                        self.assertEqual(rejected.exception.code, 400)
                        self.assertIn("error", json.load(rejected.exception))
                with urlopen(Request(base,data=b'{"sheet":"a"}',headers={"Content-Type":"application/json"}), timeout=3) as valid:
                    self.assertEqual(valid.status, 200)
                    self.assertIsInstance(json.load(valid), dict)
            finally:
                httpd.shutdown()
                worker.join(3)

    def test_invalid_json_length_is_rejected_before_reading_request_stream(self):
        from unittest.mock import Mock
        handler = server.Handler.__new__(server.Handler)
        handler.headers = {"Content-Length": "-1"}
        handler.rfile, handler._json = Mock(), Mock()
        self.assertIsNone(handler._read_json())
        handler.rfile.read.assert_not_called()
        self.assertEqual(handler._json.call_args.args[1], 400)
