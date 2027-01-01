"""Behavioral contracts for server_modules/audioflix_playlist.py and server_modules/audioflix_ytdl.py."""
from __future__ import annotations

import io
import json
import sys
import unittest
from http import HTTPStatus
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server_modules import audioflix_playlist as pl_mod
from server_modules import audioflix_ytdl as ytdl_mod


class _FakeHandler:
    def __init__(self):
        self.status = None
        self.headers = {}
        self.wfile = io.BytesIO()

    def send_response(self, status):
        self.status = int(status)

    def send_header(self, k, v):
        self.headers[k] = v

    def end_headers(self):
        pass

    def body_json(self):
        return json.loads(self.wfile.getvalue().decode("utf-8"))


class _FakeYdlModule:
    def __init__(self, handler_fn):
        self._handler_fn = handler_fn
        self.calls = []
        outer = self

        class YoutubeDL:
            def __init__(self, opts):
                self.opts = opts

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def extract_info(self, url, download=False):
                outer.calls.append((url, download, self.opts))
                return outer._handler_fn(url, self.opts)

        self.YoutubeDL = YoutubeDL


class AudioflixPlaylistYtdlWave26Tests(unittest.TestCase):
    def setUp(self):
        pl_mod._cache.clear()
        ytdl_mod._cache.clear()

    def tearDown(self):
        pl_mod._cache.clear()
        ytdl_mod._cache.clear()

    def test_playlist_id_cache_listing_errors_and_http_handler(self):
        self.assertEqual(pl_mod.playlist_id_from_url("https://www.youtube.com/playlist?list=PL123"), "PL123")
        self.assertEqual(pl_mod.playlist_id_from_url("https://music.example/playlist/abc99"), "abc99")
        self.assertEqual(pl_mod.playlist_id_from_url("ftp://bad/list"), "")
        self.assertEqual(pl_mod._entry_url({"id": "vid1"}), "https://www.youtube.com/watch?v=vid1")
        self.assertEqual(pl_mod._entry_url({"url": "https://cdn.test/1"}), "https://cdn.test/1")
        self.assertEqual(pl_mod._entry_url({}), "")

        self.assertFalse(pl_mod.list_playlist("")["ok"])
        with patch.object(ytdl_mod, "_get_yt_dlp", return_value=None):
            self.assertIn("not installed", pl_mod.list_playlist("https://www.youtube.com/playlist?list=PL1")["reason"])

        fake_mod = _FakeYdlModule(lambda _u, _o: {
            "id": "PL_OK",
            "title": "OST Mix",
            "uploader": "Composer",
            "entries": [
                {"id": "v1", "title": "Track One", "uploader": "Art1", "duration": 185},
                {"id": "v2", "url": "https://soundcloud.com/a/b", "title": "Track Two", "channel": "Art2", "duration": 90},
                "skip-non-dict",
                {"id": "", "title": "skip-no-id"},
            ],
        })
        with patch.object(ytdl_mod, "_get_yt_dlp", return_value=fake_mod):
            r1 = pl_mod.list_playlist("https://www.youtube.com/playlist?list=PL_OK")
            self.assertTrue(r1["ok"])
            self.assertEqual(r1["count"], 2)
            self.assertEqual(r1["entries"][0]["url"], "https://www.youtube.com/watch?v=v1")
            # Second call hits cache without invoking yt-dlp again
            r2 = pl_mod.list_playlist("https://www.youtube.com/playlist?list=PL_OK")
            self.assertEqual(len(fake_mod.calls), 1)
            self.assertEqual(r2["playlistId"], "PL_OK")
            # force=True bypasses cache
            pl_mod.list_playlist("https://www.youtube.com/playlist?list=PL_OK", force=True)
            self.assertEqual(len(fake_mod.calls), 2)

        # Error and non-playlist guards
        err_mod = _FakeYdlModule(lambda _u, _o: (_ for _ in ()).throw(RuntimeError("private list")))
        with patch.object(ytdl_mod, "_get_yt_dlp", return_value=err_mod):
            self.assertFalse(pl_mod.list_playlist("https://www.youtube.com/playlist?list=ERR")["ok"])
        no_entries_mod = _FakeYdlModule(lambda _u, _o: {"id": "x"})
        with patch.object(ytdl_mod, "_get_yt_dlp", return_value=no_entries_mod):
            self.assertIn("does not look like a playlist", pl_mod.list_playlist("https://www.youtube.com/watch?v=1")["reason"])

        # HTTP handler: missing url -> 400, valid -> 200
        h_bad = _FakeHandler()
        pl_mod.handle_playlist_request(h_bad, {})
        self.assertEqual(h_bad.status, int(HTTPStatus.BAD_REQUEST))

        h_ok = _FakeHandler()
        with patch.object(ytdl_mod, "_get_yt_dlp", return_value=fake_mod):
            pl_mod.handle_playlist_request(h_ok, {"url": ["https://www.youtube.com/playlist?list=PL_OK"]})
        self.assertEqual(h_ok.status, int(HTTPStatus.OK))
        self.assertTrue(h_ok.body_json()["ok"])

    def test_ytdl_options_spotify_guard_resolve_cache_and_http_handler(self):
        self.assertEqual(ytdl_mod._version_tuple("2026.7.21"), (2026, 7, 21))
        self.assertEqual(ytdl_mod._version_tuple("2026.8"), (2026, 8, 0))
        self.assertIsNone(ytdl_mod._version_tuple("bad.ver"))

        self.assertTrue(ytdl_mod._is_spotify_provider_url("spotify:track:123"))
        self.assertTrue(ytdl_mod._is_spotify_provider_url("https://open.spotify.com/track/123"))
        self.assertFalse(ytdl_mod._is_spotify_provider_url("https://www.youtube.com/watch?v=abc"))

        track_opts = ytdl_mod.youtube_ydl_options(playlist=False, extra={"socket_timeout": 10})
        self.assertTrue(track_opts["noplaylist"])
        self.assertEqual(track_opts["socket_timeout"], 10)
        pl_opts = ytdl_mod.youtube_ydl_options(playlist=True)
        self.assertEqual(pl_opts["extract_flat"], "in_playlist")

        # Spotify URL is explicitly blocked from yt-dlp fallback
        sp_res = ytdl_mod.resolve("https://open.spotify.com/track/abc")
        self.assertFalse(sp_res["ok"])
        self.assertIn("official Spotify provider", sp_res["reason"])

        # Direct audio url + requested_downloads fallback + cache hit + error path
        fake_yt = _FakeYdlModule(lambda u, _o: (
            {"title": "Direct Song", "requested_downloads": [{"url": "https://audio.cdn/track.m4a"}], "duration": 210, "ext": "m4a", "uploader": "Ch"}
            if "dl" in u else {"title": "No Audio"}
        ))
        with patch.object(ytdl_mod, "_get_yt_dlp", return_value=fake_yt):
            ok = ytdl_mod.resolve("https://www.youtube.com/watch?v=dl1")
            self.assertTrue(ok["ok"])
            self.assertEqual(ok["audioUrl"], "https://audio.cdn/track.m4a")
            # Cached hit
            ytdl_mod.resolve("https://www.youtube.com/watch?v=dl1")
            self.assertEqual(len(fake_yt.calls), 1)
            # Missing audio url
            missing = ytdl_mod.resolve("https://www.youtube.com/watch?v=empty")
            self.assertFalse(missing["ok"])

        # HTTP handler: missing -> 400, ok -> 200, blocked/failed -> 422
        h400 = _FakeHandler()
        ytdl_mod.handle_resolve_request(h400, {})
        self.assertEqual(h400.status, int(HTTPStatus.BAD_REQUEST))

        h200 = _FakeHandler()
        with patch.object(ytdl_mod, "_get_yt_dlp", return_value=fake_yt):
            ytdl_mod.handle_resolve_request(h200, {"url": ["https://www.youtube.com/watch?v=dl1"], "force": ["true"]})
        self.assertEqual(h200.status, int(HTTPStatus.OK))
        self.assertTrue(h200.body_json()["ok"])

        h422 = _FakeHandler()
        ytdl_mod.handle_resolve_request(h422, {"url": ["https://open.spotify.com/track/xyz"]})
        self.assertEqual(h422.status, int(HTTPStatus.UNPROCESSABLE_ENTITY))


if __name__ == "__main__":
    unittest.main()
