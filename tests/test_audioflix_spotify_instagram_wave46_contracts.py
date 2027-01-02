"""Wave 46 HIGH behavioral contracts for Spotify fallback, Spotify playlist/playback, and Instagram metadata."""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import time
import types
import unittest
from concurrent.futures import TimeoutError as FutureTimeoutError
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from server_modules import (
    audioflix_instagram_metadata as ig_meta,
    audioflix_spotify as sp,
    audioflix_spotify_fallback as sp_fb,
)


class SpotifyFallbackHighTests(unittest.TestCase):
    def test_soundcloud_hydration_candidate_ranking_and_localize_flow(self):
        # _hydrate_soundcloud_rows enriches missing description/duration up to cap.
        calls = []

        class _FakeYdl:
            def extract_info(self, url, download=False):
                calls.append(url)
                if "fail" in url:
                    raise RuntimeError("boom")
                return {"description": "Prod by Artist", "duration": 180, "uploader": "Artist", "url": url}

        rows = [
            {"id": "1", "title": "Target Song", "webpage_url": "https://soundcloud.com/a/1"},
            {"id": "2", "title": "Other", "webpage_url": "https://soundcloud.com/a/fail"},
            {"id": "3", "title": "Extra", "webpage_url": "https://soundcloud.com/a/3"},
        ]
        hydrated = sp_fb._hydrate_soundcloud_rows(_FakeYdl(), rows, "Target Song", limit=2)
        self.assertEqual(len(calls), 2)
        self.assertEqual(hydrated[0]["description"], "Prod by Artist")
        self.assertEqual(hydrated[0]["_source"], "soundcloud")

        # _candidate_key, _append_candidates, _decisive_match, candidate_attempts, classify_access_error.
        self.assertEqual(sp_fb._candidate_key({"id": "abc", "_source": "soundcloud"}), "soundcloud:abc")
        col, seen = [], set()
        sp_fb._append_candidates(col, seen, [{"id": "1", "webpage_url": "https://yt/1"}, {"id": "1", "webpage_url": "https://yt/1"}, "bad"])
        self.assertEqual(len(col), 1)
        self.assertTrue(sp_fb._decisive_match({"delta": 1.0, "artistOverlap": 0.5, "titleOverlap": 0.6}))
        self.assertTrue(sp_fb._decisive_match({"delta": 3.0, "artistEvidence": "title-credit", "artistOverlap": 0.5, "titleOverlap": 0.9}))
        self.assertFalse(sp_fb._decisive_match({"delta": "bad"}))
        self.assertFalse(sp_fb._decisive_match({"delta": 5.0, "titleOverlap": 0.9}))
        self.assertEqual(sp_fb.classify_access_error("Sign in to confirm your age"), "auth_required")
        self.assertEqual(sp_fb.classify_access_error("This is a private video"), "unavailable")
        self.assertEqual(sp_fb.classify_access_error("network reset"), "download_error")

        # find_fallback_match: search error -> soundcloud -> no_match, then decisive hit.
        meta = {"ok": True, "title": "Midnight Pulse", "artists": ["Nova Synth"], "duration_seconds": 200}
        with mock.patch.object(sp_fb, "_soundcloud_search", return_value=[]):
            res_fail = sp_fb.find_fallback_match(
                "https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT",
                searcher=lambda _q, _n: (_ for _ in ()).throw(RuntimeError("yt down")),
                metadata=meta,
            )
            self.assertFalse(res_fail["ok"])
            self.assertIn("Search error", res_fail["message"])

        good_row = {"id": "yt1", "title": "Nova Synth - Midnight Pulse", "uploader": "Nova Synth",
                    "duration": 200, "webpage_url": "https://www.youtube.com/watch?v=abcdefghijk"}
        res_ok = sp_fb.find_fallback_match(
            "https://open.spotify.com/track/4cOdK2wGLETKBW3PvgPWqT",
            searcher=lambda _q, _n: [good_row],
            metadata=meta,
        )
        self.assertTrue(res_ok["ok"])
        self.assertEqual(len(sp_fb.candidate_attempts(res_ok)), 1)
        self.assertEqual(sp_fb.candidate_attempts({"url": "https://yt/fallback"})[0]["url"], "https://yt/fallback")

        # _failure_after_candidates auth vs generic download error.
        f_auth = sp_fb._failure_after_candidates("t1", "https://sp/1", "eveos-import",
                                                 [{"url": "https://yt/1", "title": "T", "kind": "auth_required", "error": "age"}])
        self.assertEqual(f_auth["failureKind"], "match_found_but_inaccessible")
        f_dl = sp_fb._failure_after_candidates("t1", "https://sp/1", "eveos-import",
                                               [{"url": "https://yt/1", "title": "T", "kind": "download_error", "error": "403"}])
        self.assertEqual(f_dl["failureKind"], "match_found_but_download_failed")

        # localize_one: invalid source, missing yt-dlp, ffmpeg retry fallback to raw audio, and all-fail.
        self.assertEqual(sp_fb.localize_one({"track": {"id": "x", "url": "https://example.com"}})["failureKind"], "invalid_source")
        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "Midnight_Pulse.m4a"
            out_file.write_bytes(b"audio")
            track = {"id": "t1", "spotifyTrackId": "4cOdK2wGLETKBW3PvgPWqT", "title": "Midnight Pulse",
                     "artist": "Nova Synth", "duration": 200}
            with (mock.patch.object(sp_fb, "find_fallback_match", return_value=res_ok),
                  mock.patch.object(sp_fb.localize, "_get_yt_dlp", return_value=None)):
                self.assertEqual(sp_fb.localize_one({"track": track, "targetDir": tmp})["failureKind"], "local_dependency_missing")

            dl_attempts = []

            def fake_dl(_ydl, _url, _tmpl, want_mp3, _fmt):
                dl_attempts.append(want_mp3)
                if want_mp3:
                    raise RuntimeError("ffmpeg postprocess failed")
                return {"filepath": str(out_file), "duration": 200}

            with (mock.patch.object(sp_fb, "find_fallback_match", return_value=res_ok),
                  mock.patch.object(sp_fb.localize, "_get_yt_dlp", return_value=object()),
                  mock.patch.object(sp_fb.localize, "_download", side_effect=fake_dl)):
                ok_loc = sp_fb.localize_one({"track": track, "targetDir": tmp})
                self.assertTrue(ok_loc["ok"])
                self.assertEqual(dl_attempts, [True, False])


class SpotifyPlaylistAndPlaybackHighTests(unittest.TestCase):
    def test_normalize_cache_list_open_session_and_playback_resolution(self):
        sp._cache.clear()
        self.assertFalse(sp.normalize_playlist_input("https://example.com")["ok"])
        priv = sp.normalize_playlist_input("https://open.spotify.com/playlist/abc123?si=1&pt=tok99")
        self.assertTrue(priv["ok"])
        self.assertIn("pt=tok99", priv["url"])
        cmd_priv = sp._helper_command("scrape", priv)
        self.assertEqual(cmd_priv[3], priv["url"])  # pt= bypasses embedUrl

        # Cache eviction above 30 entries + expiry.
        for i in range(32):
            sp._cache_set(f"k{i}", {"ok": True, "i": i})
        self.assertLessEqual(len(sp._cache), 30)
        sp._cache["exp"] = {"expires": time.monotonic() - 1, "value": {"ok": True}}
        self.assertIsNone(sp._cache_get("exp"))

        # list_playlist: success caches, timeout, OSError, bad JSON.
        pub_url = "https://open.spotify.com/playlist/pl123"
        with mock.patch.object(sp.subprocess, "run", return_value=SimpleNamespace(stdout=json.dumps({"ok": True, "tracks": [{"id": "1"}]}), stderr="")):
            first = sp.list_playlist(pub_url)
            self.assertTrue(first["ok"])
            self.assertFalse(first["cached"])
        second = sp.list_playlist(pub_url)
        self.assertTrue(second["cached"])
        with mock.patch.object(sp.subprocess, "run", side_effect=subprocess.TimeoutExpired("node", 10)):
            self.assertIn("timed out", sp.list_playlist(pub_url, force=True)["reason"])
        with mock.patch.object(sp.subprocess, "run", return_value=SimpleNamespace(stdout="not-json", stderr="err")):
            self.assertIn("invalid data", sp.list_playlist(pub_url, force=True)["reason"])

        # open_session: already-running process, fresh spawn writing status file, and failed exit.
        with tempfile.TemporaryDirectory() as tmp:
            prof = Path(tmp) / "prof"
            prof.mkdir()
            status_path = Path(tmp) / "spotify-session-launch.json"
            with mock.patch.object(sp, "_profile_dir", return_value=prof):
                sp._session_process = SimpleNamespace(poll=lambda: None)
                self.assertTrue(sp.open_session(pub_url)["sessionReady"])
                sp._session_process = None

                def fake_popen(*_a, **_kw):
                    status_path.write_text(json.dumps({"ok": True, "pid": 99999}), encoding="utf-8")
                    return SimpleNamespace(poll=lambda: None)

                with mock.patch.object(sp.subprocess, "Popen", side_effect=fake_popen):
                    opened = sp.open_session(pub_url)
                    self.assertTrue(opened["ok"])
                sp._session_process = None
                status_path.unlink(missing_ok=True)
                with (mock.patch.object(sp.subprocess, "Popen", return_value=SimpleNamespace(poll=lambda: 1)),
                      mock.patch.object(sp.time, "sleep")):
                    failed = sp.open_session(pub_url)
                    self.assertFalse(failed["ok"])

        # _playback_failure_reason, timeout wrapper, and session_action dispatch.
        self.assertIn("bot check", sp._playback_failure_reason({"reason": "Sign in to confirm you're not a bot"}))
        self.assertEqual(sp._playback_failure_reason({"failureKind": "timeout", "reason": "timed out bot check"}), "timed out bot check")
        with mock.patch.dict(os.environ, {"EVEOS_SPOTIFY_PLAYBACK_TIMEOUT_S": "5"}):
            self.assertEqual(sp._playback_resolver_timeout_seconds(), 5.0)
        with mock.patch.object(sp, "ThreadPoolExecutor") as ex_cls:
            ex = ex_cls.return_value
            ex.submit.return_value.result.side_effect = FutureTimeoutError()
            to_res = sp._resolve_playback_match_with_timeout("https://open.spotify.com/track/1", None)
            self.assertEqual(to_res["failureKind"], "timeout")

        sp._cache.clear()
        with mock.patch.object(sp, "_resolve_playback_match_with_timeout", return_value={
            "ok": True, "url": "https://www.youtube.com/watch?v=abcdefghijk",
            "match": {"source": "youtube", "title": "Song A"}, "toleranceSeconds": 3.0,
        }):
            res = sp.session_action({"action": "resolve-playback-source", "track": {"id": "tr1", "url": "https://open.spotify.com/track/1"}})
            self.assertTrue(res["ok"])
            self.assertEqual(res["provider"], "youtube")
            self.assertTrue(sp.resolve_playback_source({"track": {"id": "tr1", "url": "https://open.spotify.com/track/1"}})["cached"])
        self.assertFalse(sp.resolve_playback_source({"track": {}})["ok"])


class InstagramMetadataHighTests(unittest.TestCase):
    def test_media_html_oembed_authenticated_and_resolve_pipeline(self):
        self.assertEqual(ig_meta._clean(r'"A\u0026B\/C"'), "A&B/C")
        # _metadata_from_media: music, original_audio, caption, and collaborators.
        m_music = ig_meta._metadata_from_media({
            "user": {"username": "@CreatorOne", "full_name": "Creator One"},
            "coauthor_producers": {"edges": [{"node": {"username": "@CollabA"}}, {"node": {"username": "collaba"}}]},
            "music_metadata": {"song_name": "Starlight", "display_artist": "Muse"},
            "permalink": "https://www.instagram.com/p/abc/",
        })
        self.assertEqual((m_music["title"], m_music["artist"], m_music["audioKind"]), ("Starlight", "Muse", "music"))
        self.assertEqual(m_music["collaborators"], ["collaba"])

        m_orig = ig_meta._metadata_from_media({"owner": {"handle": "dj_x"}, "audio_type": "original-sound"})
        self.assertEqual(m_orig["audioKind"], "original_audio")
        self.assertIn("dj_x", m_orig["title"])

        m_cap = ig_meta._metadata_from_media({"caption": {"text": "Sunset vibe"}})
        self.assertEqual(m_cap["title"], "Sunset vibe")

        # _metadata_from_html: shared by + original audio + script stripping.
        page = (
            '<html><head><meta property="og:title" content="A post shared by Jane">'
            '<meta content="https://img/1.jpg" property="og:image">'
            '<meta property="og:description" content="A post shared by Jane Doe (@janedoe)">'
            '</head><body><script>ignore()</script><div>Original audio — Synth Beat | watch</div></body></html>'
        )
        parsed = ig_meta._metadata_from_html(page)
        self.assertEqual(parsed["creator"], "janedoe")
        self.assertEqual(parsed["audioKind"], "original_audio")
        self.assertEqual(parsed["audioTitle"], "Original audio — Synth Beat")
        self.assertEqual(parsed["caption"], "")
        self.assertGreater(ig_meta._metadata_quality(parsed), 4)

        # _oembed_metadata enriches anonymous original audio with oEmbed author.
        oembed_payload = json.dumps({
            "author_name": "Beat Maker", "author_url": "https://www.instagram.com/beatmaker/",
            "title": "Caption", "thumbnail_url": "https://img/t.jpg",
            "html": "<blockquote>Original audio</blockquote>",
        }).encode("utf-8")

        class _Resp(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *_a): pass

        with mock.patch.object(ig_meta, "urlopen", return_value=_Resp(oembed_payload)):
            oe = ig_meta._oembed_metadata("https://www.instagram.com/p/xyz/")
            self.assertEqual(oe["creator"], "beatmaker")
            self.assertEqual(oe["audioTitle"], "Original audio — beatmaker")
            self.assertEqual(oe["metadataSource"], "instagram-oembed")

        # _render_authenticated_instagram_html creates tab when none exist and evaluates outerHTML.
        fake_browser = types.SimpleNamespace(
            _browser_target=lambda: (9382, "u1", True),
            _request_json=mock.Mock(side_effect=[{"tabs": []}, {"tabId": "tab9"}, {}, {}, {"result": "<html>@authed</html>"}]),
        )
        with mock.patch.dict(sys.modules, {"server_modules.audioflix_instagram_browser": fake_browser}):
            with mock.patch("server_modules.audioflix_instagram_browser._browser_target", fake_browser._browser_target, create=True):
                html_out = ig_meta._render_authenticated_instagram_html("https://www.instagram.com/p/xyz/")
                self.assertIn("@authed", html_out)

        # resolve_metadata cascade: empty shortcode, graphql hit, fallback to oEmbed, and total failure.
        self.assertFalse(ig_meta.resolve_metadata("")["ok"])
        with mock.patch("server_modules.audioflix_instagram_public._graphql", return_value={"user": {"username": "gql_user"}, "display_url": "https://img/g.jpg"}):
            gql = ig_meta.resolve_metadata("SC1")
            self.assertTrue(gql["ok"])
            self.assertEqual(gql["creator"], "gql_user")

        with (mock.patch("server_modules.audioflix_instagram_public._graphql", return_value=None),
              mock.patch.object(ig_meta, "_render_authenticated_instagram_html", return_value=""),
              mock.patch.object(ig_meta, "_oembed_metadata", return_value={"creator": "oe_user", "title": "OE", "artist": "oe_user"})):
            oe_res = ig_meta.resolve_metadata("SC2")
            self.assertTrue(oe_res["ok"])
            self.assertEqual(oe_res["creator"], "oe_user")

        with (mock.patch("server_modules.audioflix_instagram_public._graphql", return_value=None),
              mock.patch.object(ig_meta, "_render_authenticated_instagram_html", return_value=""),
              mock.patch.object(ig_meta, "_oembed_metadata", return_value={}),
              mock.patch("server_modules.audioflix_instagram_public._request", side_effect=RuntimeError("down")),
              mock.patch("server_modules.audioflix_instagram_browser.render_instagram_html", return_value="")):
            self.assertFalse(ig_meta.resolve_metadata("SC3")["ok"])


if __name__ == "__main__":
    unittest.main()
