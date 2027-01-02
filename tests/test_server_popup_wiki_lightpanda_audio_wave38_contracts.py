"""Wave 38 behavioral contracts for Popup Viewer, AudioFlix media, Wikipedia, Lightpanda handlers, World Book narration routes, and Piano site catalog."""
from __future__ import annotations

import gzip
import io
import json
import os
import struct
import subprocess
import sys
import tempfile
import types
import unittest
import urllib.error
import wave
from http import HTTPStatus
from pathlib import Path
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "tools" / "World-Book", ROOT / "tools" / "Piano-Auto-Player"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from server_modules import (
    audioflix_bridge_media as ab_media,
    lightpanda_handlers as lp_handlers,
    popup_viewer_handlers as pv_handlers,
    popup_viewer_http as pv_http,
    wikipedia as wiki_mod,
)
from worldbook_runtime.bootstrap import load_runtime as load_wb_runtime
from app.providers.sitecatalog import CachedSiteCatalog


class _FakeHttpHandler:
    def __init__(self, headers=None, body=b"", command="GET"):
        self.headers = dict(headers or {})
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        self.command = command
        self.status = None
        self.response_headers = {}
        self.json_replies = []

    def send_response(self, code):
        self.status = int(code)

    def send_header(self, k, v):
        self.response_headers[k] = v

    def end_headers(self):
        pass

    def send_json(self, payload, status=HTTPStatus.OK):
        self.status = int(status)
        self.json_replies.append(payload)

    def raw_body(self):
        return self.wfile.getvalue()

    def json_body(self):
        return json.loads(self.wfile.getvalue().decode("utf-8"))


class _FakeResp:
    def __init__(self, body, url="https://example.com/page", headers=None):
        self._body = body
        self._url = url
        self._headers = dict(headers or {})

    def read(self):
        return self._body

    def geturl(self):
        return self._url

    def getheader(self, k, default=None):
        return self._headers.get(k, default)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class PopupViewerContractsTest(unittest.TestCase):
    def test_decode_text_headers_gzip_retry_and_handlers(self):
        # Regression: _decode_text previously threw NameError on missing _CONTENT_TYPE_CHARSET_RE.
        self.assertEqual(pv_http._decode_text("café".encode("latin-1"), "text/html; charset=latin-1"), "café")
        self.assertEqual(pv_http._decode_text(b"hello", "text/html; charset=bogus-charset"), "hello")

        gz = gzip.compress(b"compressed-html")
        self.assertEqual(pv_http._read_response_body(_FakeResp(gz, headers={"Content-Encoding": "gzip"})), b"compressed-html")
        self.assertEqual(pv_http._read_response_body(_FakeResp(b"not-gzip", headers={"Content-Encoding": "gzip"})), b"not-gzip")
        self.assertEqual(pv_http._retry_after_seconds("2.5"), 2.5)
        self.assertEqual(pv_http._retry_after_seconds("bad"), 0.0)
        self.assertEqual(pv_http._retry_after_seconds(""), 0.0)

        hdrs = pv_http._request_headers("https://en.wikipedia.org/wiki/Test", {"Content-Type": "text/plain"}, prefer_html=True)
        self.assertEqual(hdrs["Content-Type"], "text/plain")
        self.assertIn("text/html", hdrs["Accept"])

        # _open_target retries 429 once on Wikimedia then succeeds.
        err429 = urllib.error.HTTPError("https://en.wikipedia.org/x", 429, "Too Many", {"Retry-After": "0.01"}, io.BytesIO(b""))
        attempts = iter([err429, _FakeResp(b"<html>ok</html>", "https://en.wikipedia.org/x", {"Content-Type": "text/html; charset=utf-8"})])

        class _Opener:
            def open(self, req, timeout=30):
                nxt = next(attempts)
                if isinstance(nxt, Exception):
                    raise nxt
                return nxt

        with patch.object(pv_http, "build_public_opener", return_value=_Opener()), \
             patch.object(pv_http.proxy, "_throttle_wikimedia_request"), \
             patch.object(pv_http.time, "sleep") as sleep_mock:
            out = pv_http._open_target("https://en.wikipedia.org/x", prefer_html=True)
            self.assertEqual(out["body"], b"<html>ok</html>")
            sleep_mock.assert_called_once_with(0.01)

        # handle_popup_view: forbidden, non-HTML fallback, valid HTML, HTTP/URL/unexpected errors.
        h = _FakeHttpHandler()
        with patch.object(pv_handlers, "is_popup_target_allowed", return_value=(False, "blocked")):
            pv_handlers.handle_popup_view(h, {"url": ["http://127.0.0.1/secret"]})
            self.assertEqual(h.status, HTTPStatus.FORBIDDEN)

        with patch.object(pv_handlers, "is_popup_target_allowed", return_value=(True, "")):
            h_nonhtml = _FakeHttpHandler({"Host": "127.0.0.1:8765"})
            with patch.object(pv_handlers, "_open_target", return_value={"url": "https://example.com/a.pdf", "content_type": "application/pdf", "body": b"%PDF"}):
                pv_handlers.handle_popup_view(h_nonhtml, {"url": ["https://example.com/a.pdf"]})
                self.assertEqual(h_nonhtml.status, HTTPStatus.OK)
                self.assertIn(b"application/pdf", h_nonhtml.raw_body())

            h_ok = _FakeHttpHandler({"Host": "127.0.0.1:8765"})
            with patch.object(pv_handlers, "_open_target", return_value={"url": "https://example.com/", "content_type": "text/html; charset=utf-8", "body": b"<html><body>Hi</body></html>"}):
                pv_handlers.handle_popup_view(h_ok, {"url": ["https://example.com/"]})
                self.assertEqual(h_ok.status, HTTPStatus.OK)
                self.assertIn(b"Hi", h_ok.raw_body())

            for exc, expected_code in (
                (urllib.error.HTTPError("https://example.com/", 503, "Down", {}, io.BytesIO(b"")), HTTPStatus.BAD_GATEWAY),
                (urllib.error.URLError("timeout"), HTTPStatus.BAD_GATEWAY),
                (RuntimeError("boom"), HTTPStatus.INTERNAL_SERVER_ERROR),
            ):
                he = _FakeHttpHandler()
                with patch.object(pv_handlers, "_open_target", side_effect=exc):
                    pv_handlers.handle_popup_view(he, {"url": ["https://example.com/"]})
                    self.assertEqual(he.status, expected_code)

        # handle_popup_resource_request: forbidden, POST passthrough, HTTP/URL/unexpected errors.
        hf = _FakeHttpHandler()
        with patch.object(pv_handlers, "is_popup_target_allowed", return_value=(False, "nope")):
            pv_handlers.handle_popup_resource_request(hf, {"url": ["http://127.0.0.1/x"]})
            self.assertEqual(hf.status, HTTPStatus.FORBIDDEN)

        with patch.object(pv_handlers, "is_popup_target_allowed", return_value=(True, "")):
            hp = _FakeHttpHandler({"Content-Length": "4", "Accept": "*/*", "Content-Type": "text/plain"}, body=b"ping", command="POST")
            with patch.object(pv_handlers, "_open_target", return_value={"content_type": "text/plain", "body": b"pong"}):
                pv_handlers.handle_popup_resource_request(hp, {"url": ["https://example.com/r"]})
                self.assertEqual((hp.status, hp.raw_body()), (HTTPStatus.OK, b"pong"))

            h_err = _FakeHttpHandler()
            with patch.object(pv_handlers, "_open_target", side_effect=urllib.error.HTTPError("https://example.com/r", 404, "NF", {"Content-Type": "text/plain"}, io.BytesIO(b"missing"))):
                pv_handlers.handle_popup_resource_request(h_err, {"url": ["https://example.com/r"]})
                self.assertEqual((h_err.status, h_err.raw_body()), (404, b"missing"))

            h_url = _FakeHttpHandler()
            with patch.object(pv_handlers, "_open_target", side_effect=urllib.error.URLError("dns")):
                pv_handlers.handle_popup_resource_request(h_url, {"url": ["https://example.com/r"]})
                self.assertEqual(h_url.status, HTTPStatus.BAD_GATEWAY)

            h_exc = _FakeHttpHandler()
            with patch.object(pv_handlers, "_open_target", side_effect=RuntimeError("crash")):
                pv_handlers.handle_popup_resource_request(h_exc, {"url": ["https://example.com/r"]})
                self.assertEqual(h_exc.status, HTTPStatus.INTERNAL_SERVER_ERROR)


class AudioflixBridgeMediaContractsTest(unittest.TestCase):
    def _write_wav(self, path: Path, sampwidth: int, channels: int, frames: bytes, rate: int = 24000):
        with wave.open(str(path), "wb") as wf:
            wf.setnchannels(channels)
            wf.setsampwidth(sampwidth)
            wf.setframerate(rate)
            wf.writeframes(frames)

    def test_wav_decoding_path_resolution_tone_and_media_enqueue(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            w8 = root / "s8.wav"
            w16 = root / "s16.wav"
            w32 = root / "s32.wav"
            w24 = root / "s24.wav"
            mp3 = root / "track.mp3"
            self._write_wav(w8, 1, 1, bytes([128, 255, 0, 128]))
            self._write_wav(w16, 2, 2, struct.pack("<4h", 1000, -1000, 4000, 4000))
            self._write_wav(w32, 4, 1, struct.pack("<2i", 100000, -100000))
            self._write_wav(w24, 3, 1, b"\x00\x00\x00\x00\x00\x00")
            mp3.write_bytes(b"ID3")

            self.assertEqual(len(ab_media._mono_wav_samples(w8, np)[1]), 4)
            rate16, mono16 = ab_media._mono_wav_samples(w16, np)
            self.assertEqual((rate16, len(mono16)), (24000, 2))
            self.assertAlmostEqual(float(mono16[0]), 0.0, places=5)
            self.assertEqual(len(ab_media._mono_wav_samples(w32, np)[1]), 2)
            with self.assertRaises(RuntimeError):
                ab_media._mono_wav_samples(w24, np)

            self.assertEqual(ab_media._resolve_media_path("http://127.0.0.1:8765/s16.wav", root), w16.resolve())
            self.assertEqual(ab_media._resolve_media_path(w16.as_uri(), root), w16.resolve())
            self.assertEqual(ab_media._resolve_media_path("s16.wav", root), w16.resolve())
            for bad in ("", "https://remote.example/s16.wav", "ftp://host/a.wav", "missing.wav"):
                with self.assertRaises(RuntimeError):
                    ab_media._resolve_media_path(bad, root)

            seen = []
            def enqueue(dev, sr, samples, kind, item_id=""):
                seen.append((dev, sr, len(samples), kind, item_id))
                return {"ok": True, "kind": kind}

            tone = ab_media.play_tone({"deviceId": "d1", "sampleRate": 16000, "seconds": 0.1, "frequency": 440}, np, enqueue)
            self.assertEqual(tone["kind"], "tone")
            media = ab_media.play_media({"url": "s16.wav", "deviceId": "d1"}, np, enqueue, root)
            self.assertEqual(media["title"], "s16.wav")
            with self.assertRaises(RuntimeError):
                ab_media.play_media({"url": "track.mp3"}, np, enqueue, root)


class WikipediaAndLightpandaHandlersContractsTest(unittest.TestCase):
    def test_wikipedia_search_branches(self):
        h0 = _FakeHttpHandler()
        wiki_mod.handle_wikipedia_search(h0, {})
        self.assertEqual(h0.status, HTTPStatus.BAD_REQUEST)

        err429 = urllib.error.HTTPError("https://en.wikipedia.org/w/api.php", 429, "Rate", {"Retry-After": "0.01"}, io.BytesIO(b""))
        opensearch = json.dumps(["eve", ["EveOS", "NoUrl"], ["OS desc"], ["https://en.wikipedia.org/wiki/EveOS"]]).encode("utf-8")
        seq = iter([err429, _FakeResp(opensearch)])

        class _Opener:
            def open(self, req, timeout=15):
                nxt = next(seq)
                if isinstance(nxt, Exception):
                    raise nxt
                return nxt

        h1 = _FakeHttpHandler()
        with patch.object(wiki_mod, "build_public_opener", return_value=_Opener()), \
             patch.object(wiki_mod.proxy_helpers, "_throttle_wikimedia_request"), \
             patch.object(wiki_mod.time, "sleep") as slp:
            wiki_mod.handle_wikipedia_search(h1, {"q": ["eve"]})
            slp.assert_called_once_with(0.01)
            body = h1.json_body()
            self.assertEqual(len(body["results"]), 2)
            self.assertIn("NoUrl", body["results"][1]["url"])

        h_raw = _FakeHttpHandler()
        with patch.object(wiki_mod, "build_public_opener", return_value=types.SimpleNamespace(open=lambda *a, **k: _FakeResp(b'{"raw":1}'))), \
             patch.object(wiki_mod.proxy_helpers, "_throttle_wikimedia_request"):
            wiki_mod.handle_wikipedia_search(h_raw, {"query": ["raw"]})
            self.assertEqual(h_raw.json_body(), {"raw": 1})

        h_err = _FakeHttpHandler()
        with patch.object(wiki_mod, "build_public_opener", side_effect=RuntimeError("net down")):
            wiki_mod.handle_wikipedia_search(h_err, {"q": ["fail"]})
            self.assertEqual(h_err.status, HTTPStatus.INTERNAL_SERVER_ERROR)

    def test_lightpanda_fetch_handler_branches(self):
        h_miss = _FakeHttpHandler()
        lp_handlers.handle_lightpanda_fetch(h_miss, {})
        self.assertEqual(h_miss.status, HTTPStatus.BAD_REQUEST)

        with patch.object(os, "environ", os.environ | {"EVEOS_LIGHTPANDA_DISABLED": "1"}):
            h_dis = _FakeHttpHandler()
            lp_handlers.handle_lightpanda_fetch(h_dis, {"url": ["https://example.com"]})
            self.assertEqual(h_dis.status, HTTPStatus.SERVICE_UNAVAILABLE)

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "bin").mkdir()
            with patch.object(os, "environ", os.environ | {"EVEOS_LIGHTPANDA_DISABLED": "0"}), \
                 patch.object(lp_handlers, "_project_root", return_value=tmp), \
                 patch.object(lp_handlers, "_cookie_diagnostics_for_target", return_value={"hasCookies": False}):
                ok_res = (types.SimpleNamespace(returncode=0, stderr=""), "<html>hi</html>", {"title": "Hi"}, True, False, True)
                h_json = _FakeHttpHandler()
                with patch.object(lp_handlers, "_fetch_with_upgrade", return_value=ok_res):
                    lp_handlers.handle_lightpanda_fetch(h_json, {"url": ["https://example.com"], "format": ["json"], "metadata_only": ["1"]})
                    body = h_json.json_body()
                    self.assertTrue(body["ok"] and body["retriedWithFrames"] and "html" not in body)

                h_html = _FakeHttpHandler()
                with patch.object(lp_handlers, "_fetch_with_upgrade", return_value=(types.SimpleNamespace(returncode=0, stderr=""), "<html>ok</html>", {}, False, False, False)):
                    lp_handlers.handle_lightpanda_fetch(h_html, {"url": ["https://example.com"]})
                    self.assertEqual((h_html.status, h_html.raw_body()), (HTTPStatus.OK, b"<html>ok</html>"))

                h_fail = _FakeHttpHandler()
                with patch.object(lp_handlers, "_fetch_with_upgrade", return_value=(types.SimpleNamespace(returncode=2, stderr="bad"), "", {}, False, False, False)):
                    lp_handlers.handle_lightpanda_fetch(h_fail, {"url": ["https://example.com"]})
                    self.assertEqual(h_fail.status, HTTPStatus.INTERNAL_SERVER_ERROR)

                h_to = _FakeHttpHandler()
                with patch.object(lp_handlers, "_fetch_with_upgrade", side_effect=subprocess.TimeoutExpired("lp", 30)):
                    lp_handlers.handle_lightpanda_fetch(h_to, {"url": ["https://example.com"]})
                    self.assertEqual(h_to.status, HTTPStatus.GATEWAY_TIMEOUT)

                h_disc = _FakeHttpHandler()
                with patch.object(lp_handlers, "_fetch_with_upgrade", side_effect=ConnectionResetError("gone")):
                    lp_handlers.handle_lightpanda_fetch(h_disc, {"url": ["https://example.com"]})
                    self.assertIsNone(h_disc.status)

                h_exc = _FakeHttpHandler()
                with patch.object(lp_handlers, "_fetch_with_upgrade", side_effect=RuntimeError("boom")):
                    lp_handlers.handle_lightpanda_fetch(h_exc, {"url": ["https://example.com"]})
                    self.assertEqual(h_exc.status, HTTPStatus.INTERNAL_SERVER_ERROR)


class NarrationRoutesAndSiteCatalogContractsTest(unittest.TestCase):
    def test_worldbook_narration_routes(self):
        rt = load_wb_runtime()
        with tempfile.TemporaryDirectory() as tmp:
            temp_dir = Path(tmp) / "temp"
            doc_dir = Path(tmp) / "doc1"
            doc_dir.mkdir(parents=True)
            (doc_dir / "source.txt").write_bytes(b"Chapter one")

            # Validation errors on receive_narration_upload.
            with self.assertRaises(ValueError):
                rt["receive_narration_upload"](_FakeHttpHandler({"Content-Length": "0"}))
            with self.assertRaises(ValueError):
                rt["receive_narration_upload"](_FakeHttpHandler({"Content-Length": str(rt["MAX_REQUEST_BYTES"] + 1)}))
            with self.assertRaises(ValueError):
                rt["receive_narration_upload"](_FakeHttpHandler({"Content-Length": "5", "X-Eve-File-Name": "bad.exe"}, b"hello"))

            # Patch runtime globals cleanly and restore in finally.
            overrides = {
                "RECOVERY_TEMP_DIR": temp_dir,
                "extract_narration_text": lambda p: (p.read_text(encoding="utf-8"), "txt"),
                "save_narration_document": lambda title, text, src=None, fmt="text": {"id": "doc1", "title": title, "text": text, "fmt": fmt},
                "list_narration_documents": lambda: [{"id": "doc1"}],
                "get_narration_document": lambda did, include_text=True: {"id": did, "title": "My Story!", "sourceFile": "source.txt" if did == "doc1" else ""},
                "narration_document_dir": lambda did: doc_dir,
                "delete_narration_document": lambda did: {"id": did},
            }
            saved = {k: rt[k] for k in overrides}
            rt.update(overrides)
            try:
                h_up = _FakeHttpHandler({"Content-Length": "5", "X-Eve-File-Name": "story.txt"}, b"hello")
                self.assertTrue(rt["handle_narration_post_raw"](h_up, types.SimpleNamespace(path="/api/narration/documents/import")))
                self.assertEqual(h_up.status, HTTPStatus.CREATED)
                self.assertFalse(rt["handle_narration_post_raw"](h_up, types.SimpleNamespace(path="/other")))

                with self.assertRaises(ValueError):
                    rt["receive_narration_upload"](_FakeHttpHandler({"Content-Length": "10", "X-Eve-File-Name": "a.txt"}, b"short"))

                h_json = _FakeHttpHandler()
                self.assertTrue(rt["handle_narration_post_json"](h_json, types.SimpleNamespace(path="/api/narration/documents/text"), {"title": "Note", "text": "Body"}))
                self.assertEqual(h_json.status, HTTPStatus.CREATED)
                self.assertFalse(rt["handle_narration_post_json"](h_json, types.SimpleNamespace(path="/other"), {}))

                h_list = _FakeHttpHandler()
                self.assertTrue(rt["handle_narration_get"](h_list, types.SimpleNamespace(path="/api/narration/documents"), {}))
                self.assertTrue(rt["handle_narration_get"](h_list, types.SimpleNamespace(path="/api/narration/document"), {"id": ["doc1"]}))
                h_dl = _FakeHttpHandler()
                self.assertTrue(rt["handle_narration_get"](h_dl, types.SimpleNamespace(path="/api/narration/document/download"), {"id": ["doc1"]}))
                self.assertEqual((h_dl.status, h_dl.raw_body()), (HTTPStatus.OK, b"Chapter one"))
                self.assertFalse(rt["handle_narration_get"](h_list, types.SimpleNamespace(path="/nope"), {}))

                with self.assertRaises(FileNotFoundError):
                    rt["narration_source_download"]("pasted")

                h_del = _FakeHttpHandler()
                self.assertTrue(rt["handle_narration_delete"](h_del, types.SimpleNamespace(path="/api/narration/document"), {"id": ["doc1"]}))
                self.assertFalse(rt["handle_narration_delete"](h_del, types.SimpleNamespace(path="/nope"), {}))
            finally:
                rt.update(saved)

    def test_piano_cached_site_catalog_search_and_sitemap_index(self):
        cat = CachedSiteCatalog("https://sheets.example", "/sheets/")
        pages = {
            "https://sheets.example/search": ('<a href="/sheets/moonlight-sonata">Moonlight Sonata</a><a href="https://evil.example/sheets/x">Evil</a>', "https://sheets.example/search"),
            "https://sheets.example/sitemap.xml": ("<sitemapindex><loc>https://sheets.example/map-1.xml</loc></sitemapindex>", "https://sheets.example/sitemap.xml"),
            "https://sheets.example/map-1.xml": ("<urlset><loc>https://sheets.example/sheets/fur_elise</loc><loc>https://sheets.example/sheets/canon-in-d</loc></urlset>", "https://sheets.example/map-1.xml"),
        }

        def fake_get(url, timeout=7):
            if url not in pages:
                raise OSError("missing")
            return pages[url]

        with patch("app.providers.sitecatalog.get_html", side_effect=fake_get):
            res = cat.search_pages("moonlight", ["/search", "/broken"], limit=5)
            self.assertTrue(any("Moonlight" in item["title"] for item in res))
            self.assertFalse(any("evil.example" in item["url"] for item in res))
            # Second call reuses cached sitemap without error.
            res2 = cat.search_pages("fur elise", ["/broken"], limit=5)
            self.assertTrue(any("Fur Elise" in item["title"] for item in res2))


if __name__ == "__main__":
    unittest.main()
