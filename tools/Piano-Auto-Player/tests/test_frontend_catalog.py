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