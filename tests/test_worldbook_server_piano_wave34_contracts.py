"""Behavioral contracts for World-Book recovery/snapshot layers, audioflix_localize, audioflix_spotify_http, camofox_fetch, and pianoletternotes."""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import sys
import tempfile
import threading
import unittest
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PIANO_ROOT = ROOT / "tools" / "Piano-Auto-Player"
for p in (str(ROOT), str(PIANO_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)


class _StubHandler:
    def __init__(self, body=None, headers=None, client_ip="127.0.0.1", port=8765):
        raw = json.dumps(body).encode("utf-8") if isinstance(body, dict) else (body or b"")
        self.client_address = (client_ip, 51234)
        self.headers = {"Host": f"127.0.0.1:{port}", "Content-Length": str(len(raw)), **(headers or {})}
        self.rfile = io.BytesIO(raw)
        self.wfile = io.BytesIO()
        self.server = SimpleNamespace(server_address=("127.0.0.1", port))
        self.status = None
        self.resp_headers = []

    def send_response(self, status):
        self.status = int(status)

    def send_header(self, k, v):
        self.resp_headers.append((k, v))

    def end_headers(self):
        pass

    def body_text(self) -> str:
        return self.wfile.getvalue().decode("utf-8", errors="replace")


class WorldBookServerPianoWave34Contracts(unittest.TestCase):
    def test_worldbook_snapshot_import_and_recovery_backup_layers(self):
        layers = ROOT / "tools" / "World-Book" / "worldbook_runtime" / "layers"
        p60 = layers / "60_snapshot_import.py"
        p65 = layers / "65_recovery_backup.py"
        with tempfile.TemporaryDirectory(prefix="w34-wb-") as tmp:
            t = Path(tmp)
            ws = t / "workspace"
            (ws / "lore").mkdir(parents=True)
            (ws / "lore" / "intro.md").write_text("# Intro\nHello", encoding="utf-8")
            imports_dir = t / "imports"
            imports_dir.mkdir()
            (imports_dir / "old.json").write_text('{"x":1}', encoding="utf-8")
            narr_dir = t / "narration"
            narr_dir.mkdir()
            (narr_dir / "ch1.txt").write_text("narrated", encoding="utf-8")
            rec_tmp = t / "rec_tmp"

            rollbacks = []
            saved = []
            restored = []
            state = {
                "project": {"title": "Aethelgard"},
                "tagAutomation": {"pathTagsEnabled": True},
                "virtualRoot": {
                    "id": "root", "name": "Root", "children": [{
                        "id": "f1", "name": "Atlas", "sharedTags": ["world"], "children": [{
                            "id": "f2", "name": "North", "children": [{
                                "id": "n1", "name": "Peak", "tags": ["snow"], "visibleTags": ["snow", "world"], "children": [],
                            }],
                        }],
                    }],
                },
                "fileMeta": {"lore/intro.md": {"status": "final", "tags": ["canon"], "notes": "ok", "links": []}},
                "imports": [],
            }
            ns = {
                "Path": Path, "os": os, "re": re, "json": json, "hashlib": hashlib,
                "zipfile": zipfile, "datetime": datetime, "timezone": timezone,
                "LOCK": threading.Lock(), "STATE": state, "CONFIG": {"workspace": str(ws)},
                "SCHEMA_VERSION": 2, "APP_VERSION": "1.0", "RECOVERY_FORMAT": "eve-wb",
                "RECOVERY_FORMAT_VERSION": 1, "MAX_TOTAL_SNAPSHOT_CHARS": 100000,
                "IMPORTS_DIR": imports_dir, "NARRATION_DOCUMENTS_DIR": narr_dir, "RECOVERY_TEMP_DIR": rec_tmp,
                "configured_root": lambda: ws,
                "now_iso": lambda: "2027-01-01T12:00:00+00:00",
                "new_id": lambda pfx: f"{pfx}-1",
                "normalize_tags": lambda v: [str(x).strip() for x in (v or []) if str(x).strip()],
                "virtual_link_details": lambda v: list(v or []),
                "entry_info": lambda path, rel: {"path": rel, "name": path.name, "isDir": path.is_dir(), "readable": path.suffix == ".md"},
                "read_supported_file": lambda path: (path.read_text(encoding="utf-8"), True, "markdown"),
                "normalize_loaded_state": lambda s: s,
                "save_state": lambda: saved.append(True),
                "create_state_rollback": lambda reason: rollbacks.append(reason),
                "restore_active_state": lambda st, preserve_imports=True: restored.append(("state", st)),
                "restore_worldbook_only": lambda st: restored.append(("wb", st)),
                "reader_library_access": lambda fn: fn,
                "atomic_write_json": lambda p, d: p.write_text(json.dumps(d), encoding="utf-8"),
                "inspect_recovery_backup": lambda out, verify_hashes=True: {"integrityOk": True, "verifiedFiles": 1},
            }
            exec(compile(p60.read_text(encoding="utf-8"), str(p60), "exec"), ns)
            exec(compile(p65.read_text(encoding="utf-8"), str(p65), "exec"), ns)

            # 60_snapshot_import
            self.assertEqual(len(ns["virtual_path_records"]("n1")), 4)
            tags = ns["virtual_effective_tags"]("n1")
            self.assertIn("snow", tags)
            self.assertIn("world", tags)
            snap = ns["build_snapshot"]()
            self.assertEqual(snap["project"]["title"], "Aethelgard")
            self.assertTrue(any(e["path"] == "lore/intro.md" and "content" in e for e in snap["physicalSnapshot"]["entries"]))
            self.assertIn("Aethelgard", ns["normalize_import_name"](snap))
            self.assertEqual(ns["import_payload"]({"root": {"id": "root", "children": []}, "project": {"title": "V01"}})["importType"], "v0.1-migration")
            self.assertEqual(ns["import_payload"]({"format": "eve-os-world-book-state-rollback", "state": {"project": {}}})["importType"], "rollback-restore")
            self.assertEqual(ns["import_payload"]({"virtualRoot": {}, "fileMeta": {}})["importType"], "state-restore")
            ns["import_payload"](snap, mode="restore-worldbook")
            ns["import_payload"](snap, mode="restore-state")
            ns["import_payload"](snap, mode="archive")
            self.assertGreaterEqual(len(rollbacks), 5)

            # 65_recovery_backup
            self.assertEqual(ns["safe_archive_relative"]("/a/b/../c".replace("/..", "")), "a/b/c")
            with self.assertRaises(ValueError):
                ns["safe_archive_relative"]("../escape")
            out_zip, fname, summary = ns["create_full_recovery_backup"]()
            self.assertTrue(out_zip.is_file())
            self.assertIn("Full-Recovery", fname)
            self.assertEqual(summary["fileCount"], 1)
            self.assertEqual(summary["narrationDocumentFiles"], 1)

    def test_audioflix_localize_contracts(self):
        from server_modules import audioflix_localize as loc

        self.assertTrue(loc._is_http("https://example.com/a"))
        self.assertFalse(loc._is_http("file:///a"))
        self.assertEqual(loc.safe_filename('Bad<>:"/\\|?*Name  '), "BadName")
        self.assertFalse(loc.localize_one({"track": {"id": "1", "url": "not-http"}, "targetDir": ""})["ok"])

        with tempfile.TemporaryDirectory(prefix="w34-loc-") as tmp:
            out_dir = Path(tmp) / "music"
            link_dir = Path(tmp) / "group"

            class _FakeYDL:
                calls = 0

                def __init__(self, opts):
                    self.opts = opts

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False

                def extract_info(self, url, download=True):
                    _FakeYDL.calls += 1
                    if self.opts.get("postprocessors"):
                        raise RuntimeError("ffmpeg not found")
                    fp = out_dir / "Song.m4a"
                    fp.write_bytes(b"fake-audio")
                    return {"requested_downloads": [{"filepath": str(fp)}], "title": "Song", "duration": 95}

                def prepare_filename(self, info):
                    return str(out_dir / "Song.m4a")

            fake_yt = SimpleNamespace(YoutubeDL=_FakeYDL)
            with patch.object(loc, "_register_servable"), patch.object(loc, "_get_yt_dlp", return_value=fake_yt):
                res = loc.localize_one({"track": {"id": "t1", "title": "Song", "url": "https://yt.test/v"}, "targetDir": str(out_dir)})
                self.assertTrue(res["ok"])
                self.assertEqual(res["ext"], "m4a")
                self.assertEqual(_FakeYDL.calls, 2)

                # Spotify track localization via mocked matcher
                fake_matcher = SimpleNamespace(find_youtube_match=lambda u: {"ok": True, "url": "https://yt.test/s", "spotify": {"title": "SpSong"}})
                with patch.dict(sys.modules, {"server_modules.audioflix_spotify_match": fake_matcher}):
                    res_sp = loc.localize_one({"track": {"id": "t2", "title": "X", "url": "https://open.spotify.com/track/abc"}, "targetDir": str(out_dir)})
                    self.assertTrue(res_sp["ok"])

                # link_into (hardlink + idempotent existing + missing source)
                src = out_dir / "Song.m4a"
                lk1 = loc.link_into({"source": str(src), "targetDir": str(link_dir), "name": "Song"})
                self.assertTrue(lk1["ok"])
                lk2 = loc.link_into({"source": str(src), "targetDir": str(link_dir), "name": "Song"})
                self.assertEqual(lk2["method"], "existing")
                self.assertFalse(loc.link_into({"source": str(out_dir / "missing.mp3"), "targetDir": str(link_dir)})["ok"])

                # scan_dir + read_wpl
                scanned = loc.scan_dir({"dir": str(out_dir)})
                self.assertEqual(scanned["count"], 1)
                wpl = out_dir / "list.wpl"
                wpl.write_text('<?wpl version="1.0"?><smil><body><seq><media src="Song.m4a"/></seq></body></smil>', encoding="utf-8")
                wpl_res = loc.read_wpl({"path": str(wpl)})
                self.assertTrue(wpl_res["ok"])

    def test_audioflix_spotify_http_and_camofox_fetch_contracts(self):
        from server_modules import audioflix_spotify_http as shttp
        from server_modules import camofox_fetch as cf

        # GET routes
        h_miss = _StubHandler()
        self.assertFalse(shttp.handle_get_request(h_miss, "/api/other", {}))
        h_remote = _StubHandler(client_ip="10.0.0.9")
        self.assertTrue(shttp.handle_get_request(h_remote, "/api/audioflix/spotify-relay", {}))
        self.assertEqual(h_remote.status, 403)
        h_rel = _StubHandler()
        with patch.object(shttp.relay, "relay_html", return_value="<html>relay</html>"), \
             patch.object(shttp.relay, "approval_html", return_value="<html>approve</html>"), \
             patch.object(shttp.broker, "pairing_view", return_value={"pairId": "p1"}):
            self.assertTrue(shttp.handle_get_request(h_rel, "/api/audioflix/spotify-relay", {}))
            self.assertEqual(h_rel.status, 200)
            h_app = _StubHandler()
            self.assertTrue(shttp.handle_get_request(h_app, "/api/audioflix/spotify-approval", {"pair": ["p1"]}))
            self.assertIn("DENY", dict(h_app.resp_headers)["X-Frame-Options"])

        # POST routes
        h_rst_bad = _StubHandler(headers={"Origin": "http://127.0.0.1:8765"})
        self.assertTrue(shttp.handle_post_request(h_rst_bad, "/api/audioflix/spotify-browser/prepare-restart"))
        self.assertEqual(h_rst_bad.status, 403)
        h_rst_ok = _StubHandler(body={"reason": "test"})
        with patch("server_modules.audioflix_spotify_restart.prepare_restart", return_value={"ok": True}):
            self.assertTrue(shttp.handle_post_request(h_rst_ok, "/api/audioflix/spotify-browser/prepare-restart"))
            self.assertEqual(h_rst_ok.status, 200)

        h_bad_orig = _StubHandler(headers={"Origin": "https://evil.test"})
        self.assertTrue(shttp.handle_post_request(h_bad_orig, "/api/audioflix/spotify-client/connect"))
        self.assertEqual(h_bad_orig.status, 403)
        good_hdr = {"Origin": "http://127.0.0.1:8765"}
        with patch.object(shttp.broker, "connect", return_value={"ok": True}), \
             patch.object(shttp.broker, "pair_status", return_value={"ok": True}), \
             patch.object(shttp.broker, "approve", return_value={"ok": True}), \
             patch.object(shttp.broker, "command", return_value={"ok": True}), \
             patch.object(shttp.status_watch, "watch", return_value={"ok": True}):
            for ep, payload in (
                ("/api/audioflix/spotify-client/connect", {}),
                ("/api/audioflix/spotify-client/pair-status", {}),
                ("/api/audioflix/spotify-client/approve", {}),
                ("/api/audioflix/spotify-client/status-watch", {}),
                ("/api/audioflix/spotify-client/command", {"command": {"action": "status-watch"}}),
                ("/api/audioflix/spotify-client/command", {"command": {"action": "play"}}),
            ):
                h = _StubHandler(body=payload, headers=good_hdr)
                self.assertTrue(shttp.handle_post_request(h, ep))
                self.assertEqual(h.status, 200, ep)

        # camofox_fetch
        with patch.object(cf, "ensure_camofox_server"), \
             patch.object(cf, "_cleanup_session") as clean, \
             patch.object(cf, "_cookies_for_target", return_value=[{"name": "a", "value": "b"}]), \
             patch.object(cf, "_cookie_diagnostics_for_target", return_value={"cookieHostConfigured": True}), \
             patch.object(cf, "_build_metadata_from_snapshot", return_value={"title": "Page", "coverUrl": "https://img/a.jpg"}), \
             patch.object(cf, "_json_request", side_effect=[
                 {"tabId": "t1"}, {}, {}, {}, {"result": {"title": "Page"}},
                 {"snapshot": "body text", "url": "https://example.com"}, {"images": [{"src": "https://img/a.jpg"}]},
             ]):
            h_cf = _StubHandler()
            cf.handle_camofox_fetch(h_cf, {"url": ["https://example.com"], "format": ["json"]})
            self.assertEqual(h_cf.status, 200)
            self.assertTrue(json.loads(h_cf.body_text())["ok"])
            self.assertEqual(clean.call_count, 1)
        h_miss_url = _StubHandler()
        cf.handle_camofox_fetch(h_miss_url, {})
        self.assertEqual(h_miss_url.status, 400)

    def test_piano_letter_notes_provider_contracts(self):
        from app.providers import pianoletternotes as pln

        staff = "RH 4|c-d-e-f-|\nLH 3|c---g---|\nRH 4|g-a-b-C-|\n"
        sheet, stats = pln.convert_letter_staff(staff)
        self.assertGreater(stats["note_count"], 5)
        self.assertGreaterEqual(stats["chord_count"], 1)
        with self.assertRaises(ValueError):
            pln.convert_letter_staff("no staff here")

        html_page = f"<h1>Canon in D | Piano Letter Notes</h1><pre>{staff}</pre>"
        title, src = pln.extract_letter_staff(html_page)
        self.assertEqual(title, "Canon in D")
        self.assertIn("RH 4|", src)
        # <br> fallback without <pre>
        _, src_br = pln.extract_letter_staff("<div>RH 4|c-d-e-|<br/>LH 3|c-----|</div>")
        self.assertIn("RH 4|", src_br)

        prov = pln.PianoLetterNotesProvider()
        post_url = "https://pianoletternotes.blogspot.com/2025/04/canon-in-d.html"
        self.assertTrue(prov.accepts(post_url))
        self.assertFalse(prov.accepts("https://evil.test/2025/04/x.html"))
        self.assertIn("Canon", prov._query_variants("Canon — Pachelbel"))
        search_html = f'<a href="{post_url}">Canon in D</a>'
        with patch.object(pln, "get_html", side_effect=[(search_html, prov.BASE), (html_page, post_url)]):
            hits = prov.search("Canon", limit=1)
            self.assertEqual(len(hits), 1)
            fetched = prov.fetch(post_url)
            self.assertEqual(fetched["title"], "Canon in D")
            self.assertGreater(fetched["parsed_events"], 0)


if __name__ == "__main__":
    unittest.main()
