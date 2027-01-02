"""Behavioral contracts for audioflix_spotify_presentation, audioflix_instagram_public_proxy, and watchfusion_control."""
from __future__ import annotations

import base64
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server_modules import (
    audioflix_instagram_public_proxy as ig_proxy,
    audioflix_spotify_presentation as sp_pres,
    watchfusion_control as wf_ctrl,
)


class _FakeResponse:
    def __init__(self, body: str, url: str = "https://proxy.invalid/resp", content_type: str = "text/html"):
        self._body = body.encode("utf-8")
        self._url = url
        self.headers = {"Content-Type": content_type}

    def geturl(self):
        return self._url

    def read(self, limit: int = -1):
        return self._body if limit < 0 else self._body[:limit]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class SpotifyPresentationWave25Tests(unittest.TestCase):
    def setUp(self):
        sp_pres._mode = "hidden"
        sp_pres._forget_window()

    def tearDown(self):
        sp_pres._mode = "hidden"
        sp_pres._forget_window()

    def test_url_normalization_mode_queries_and_profile_process_check(self):
        self.assertEqual(
            sp_pres._normalize_engine_url("http://127.0.0.1:8765/audioflix-spotify-engine.html?a=1"),
            "http://127.0.0.1:8765/tools/audioflix/spotify-engine.html?a=1",
        )
        headless_url = sp_pres._page_for_mode("http://127.0.0.1:8765/tools/audioflix/spotify-engine.html?foo=1", "headless")
        self.assertIn("playwright=headless", headless_url)
        headed_url = sp_pres._page_for_mode(headless_url, "window")
        self.assertNotIn("playwright=headless", headed_url)
        self.assertTrue(sp_pres._is_headless({"browserChannel": "msedge-headless"}))
        self.assertFalse(sp_pres._is_headless({"browserChannel": "msedge"}))

        fake_proc = SimpleNamespace(stdout='msedge.exe --user-data-dir="C:\\Temp\\Prof1" --app=x')
        with patch.object(sp_pres.subprocess, "run", return_value=fake_proc):
            if os.name == "nt":
                self.assertTrue(sp_pres._managed_profile_process(123, r"C:\Temp\Prof1"))
                self.assertFalse(sp_pres._managed_profile_process(0, r"C:\Temp\Prof1"))
        with patch.object(sp_pres.subprocess, "run", side_effect=OSError("no ps")):
            self.assertFalse(sp_pres._managed_profile_process(123, r"C:\Temp\Prof1"))

    def test_presentation_transitions_window_modes_stop_and_restore_for_auth(self):
        stopped = []
        started = []
        browser_state = {"browserRunning": True, "browserChannel": "msedge", "pageUrl": sp_pres._DEFAULT_ENGINE_URL}

        def fake_start(cfg):
            started.append(cfg["pageUrl"])
            browser_state["browserRunning"] = True
            browser_state["browserChannel"] = "msedge-headless" if "playwright=headless" in cfg["pageUrl"] else "msedge"
            return {"ok": True, "helperReachable": True, "pageUrl": cfg["pageUrl"]}

        def fake_stop(_cfg):
            stopped.append(True)
            browser_state["browserRunning"] = False
            return {"ok": True}

        with patch.object(sp_pres.browser, "status", side_effect=lambda: dict(browser_state)), \
             patch.object(sp_pres.browser, "start", side_effect=fake_start), \
             patch.object(sp_pres.browser, "stop", side_effect=fake_stop), \
             patch.object(sp_pres, "_find_engine_window", return_value=0):
            bad = sp_pres.set_presentation({"mode": "invalid"})
            self.assertFalse(bad["ok"])

            # Switching from headed to headless stops existing browser first
            r1 = sp_pres.set_presentation({"mode": "headless"})
            self.assertEqual(r1["presentation"], "headless")
            self.assertEqual(r1["previousPresentation"], "hidden")
            self.assertEqual(len(stopped), 1)
            self.assertIn("playwright=headless", started[-1])

            # restore_for_auth switches to visible window mode and restarts headless browser
            r2 = sp_pres.restore_for_auth()
            self.assertEqual(r2["presentation"], "window")
            self.assertFalse(r2.get("windowFound", True))
            self.assertIn("warning", r2)
            self.assertEqual(len(stopped), 2)

            st = sp_pres.status()
            self.assertEqual(st["presentation"], "window")
            r3 = sp_pres.stop_engine()
            self.assertTrue(r3["ok"])


class InstagramPublicProxyWave25Tests(unittest.TestCase):
    def test_candidate_duration_thumbnail_and_music_metadata_extraction(self):
        efg = base64.urlsafe_b64encode(json.dumps({"duration_s": 42}).encode()).decode().rstrip("=")
        vid_url = f"https://cdn.example.invalid/video/clip.mp4?efg={efg}"
        self.assertEqual(ig_proxy._extract_duration_from_url(vid_url), 42)
        self.assertEqual(ig_proxy._extract_duration_from_url("https://cdn.example.invalid/noefg.mp4"), 0)

        body = json.dumps({"nested": [{"download_url": vid_url}, {"url": "https://notvideo.invalid/pic.jpg"}]})
        cands = ig_proxy._extract_candidates(body)
        self.assertIn(vid_url, cands)

        thumb_html = '<img src="https://proxy.invalid/fetch?url=https%3A%2F%2Fcdn.fbcdn.net%2Ft.jpg">'
        self.assertEqual(ig_proxy._extract_thumbnail_from_html(thumb_html), "https://cdn.fbcdn.net/t.jpg")
        fb_html = '<img src="https://scontent.cdninstagram.com/pic.jpg">'
        self.assertEqual(ig_proxy._extract_thumbnail_from_html(fb_html), "https://scontent.cdninstagram.com/pic.jpg")

        music_json = '"clips_music_attribution_info": {"artist_name": "Composer A", "song_name": "Theme B", "audio_id": "999", "uses_original_sound": false},'
        m = ig_proxy._music_metadata_from_page(music_json)
        self.assertEqual(m["musicTitle"], "Theme B")
        self.assertEqual(m["musicArtist"], "Composer A")
        m2 = ig_proxy._music_metadata_from_page(r'\"song_name\":\"Echo\",\"artist_name\":\"Solo\"')
        self.assertEqual(m2["musicTitle"], "Echo")

        dl_html = "<div>A post shared by Xarzzu (@xarzzu)</div><span>Original audio</span>"
        vis = ig_proxy._visible_metadata_from_download_page(dl_html)
        self.assertEqual(vis["audioKind"], "original_audio")
        self.assertEqual(vis["creator"], "xarzzu")

    def test_resolve_public_custom_template_and_indown_fallback(self):
        dl_page = (
            '<img src="https://scontent.cdninstagram.com/thumb.jpg">'
            '<a href="https://cdn.example.invalid/reel.mp4">Download</a>'
            '<div>A post shared by Creator One (@creatorone)</div><div>Original audio</div>'
        )
        music_page = '"clips_music_attribution_info": {"artist_name": "Band", "song_name": "Hit", "audio_id": "77"},'

        # 1. Custom proxy returning direct video content-type
        with patch.object(os, "environ", os.environ | {"EVEOS_INSTAGRAM_PUBLIC_PROXY_URL": "https://proxy.invalid/?u={url}"}), \
             patch.object(ig_proxy, "urlopen", side_effect=[
                 _FakeResponse("", url="https://cdn.example.invalid/direct.mp4", content_type="video/mp4"),
                 _FakeResponse(music_page),
             ]):
            res = ig_proxy.resolve_public("https://www.instagram.com/reel/abc/")
            self.assertTrue(res["ok"])
            self.assertEqual(res["title"], "Hit")
            self.assertEqual(res["artist"], "Band")

        # 2. Custom proxy HTML body extraction
        with patch.object(os, "environ", os.environ | {"EVEOS_INSTAGRAM_PUBLIC_PROXY_URL": "https://proxy.invalid/?u={url}"}), \
             patch.object(ig_proxy, "urlopen", side_effect=[
                 _FakeResponse(dl_page, url="https://proxy.invalid/page", content_type="text/html"),
                 OSError("enrich offline"),
             ]):
            res2 = ig_proxy.resolve_public("https://www.instagram.com/reel/abc/")
            self.assertTrue(res2["ok"])
            self.assertEqual(res2["creator"], "creatorone")
            self.assertEqual(res2["metadataSource"], "instagram-public-proxy-page")

        # 3. Indown fallback flow (landing token -> download POST)
        class FakeOpener:
            def __init__(self):
                self.calls = 0

            def open(self, _req, timeout=15):
                self.calls += 1
                if self.calls == 1:
                    return _FakeResponse('<input name="_token" value="tok123">')
                return _FakeResponse(dl_page)

        with patch.object(os, "environ", os.environ | {"EVEOS_INSTAGRAM_PUBLIC_PROXY_URL": ""}), \
             patch.object(ig_proxy, "build_opener", return_value=FakeOpener()), \
             patch.object(ig_proxy, "urlopen", side_effect=OSError("skip")):
            res3 = ig_proxy.resolve_public("https://www.instagram.com/reel/xyz/")
            self.assertTrue(res3["ok"])
            self.assertEqual(res3["thumbnail"], "https://scontent.cdninstagram.com/thumb.jpg")


class WatchFusionControlWave25Tests(unittest.TestCase):
    def setUp(self):
        wf_ctrl._PROCESS = None
        wf_ctrl._LIVE_PROBE_CACHE = {"at": 0.0, "nuvio": None, "voxel": None, "youtube": None}

    def tearDown(self):
        wf_ctrl._PROCESS = None
        wf_ctrl._LIVE_PROBE_CACHE = {"at": 0.0, "nuvio": None, "voxel": None, "youtube": None}

    def test_status_component_probes_setup_and_launcher_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wf = root / "tools" / "WatchFusion"
            (wf / "node_modules" / "ws").mkdir(parents=True)
            (wf / "node_modules" / "hls.js").mkdir(parents=True)
            (wf / "server.js").write_text("// entry", encoding="utf-8")
            (wf / "WatchFusion.bat").write_text("@echo off", encoding="utf-8")
            (wf / "nuvio" / "dist").mkdir(parents=True)
            for name in ("index.html", "app.bundle.js", "core-js.bundle.js", "nuvio.env.js"):
                (wf / "nuvio" / "dist" / name).write_text("x", encoding="utf-8")
            (wf / "voxelvision" / "public" / "js").mkdir(parents=True)
            (wf / "voxelvision" / "server.js").write_text("x", encoding="utf-8")
            (wf / "voxelvision" / "public" / "index.html").write_text("x", encoding="utf-8")
            (wf / "voxelvision" / "public" / "js" / "depth-models.js").write_text("x", encoding="utf-8")

            def fake_runtime_json(path, timeout=0.8):
                if path == "/api/health":
                    return {"ok": True, "app": "WatchFusion", "rooms": 2}
                if path in ("/__nuvio__/entry", "/__voxelvision__/entry"):
                    return {"ok": True}
                return None

            with patch.object(wf_ctrl, "_root", return_value=root), \
                 patch.object(wf_ctrl, "_node", return_value="node"), \
                 patch.object(wf_ctrl, "_npm", return_value="npm"), \
                 patch.object(wf_ctrl, "_node_major", return_value=22), \
                 patch.object(wf_ctrl, "_runtime_json", side_effect=fake_runtime_json), \
                 patch.object(wf_ctrl, "_port_open", return_value=True), \
                 patch.object(wf_ctrl, "_pids", return_value=[999]):
                st = wf_ctrl.get_status()
                self.assertEqual(st["state"], "running")
                self.assertEqual(st["rooms"], 2)
                self.assertTrue(st["components"]["nuvio"]["ready"])
                self.assertTrue(st["components"]["voxelvision"]["ready"])

                # Unknown setup component & running launcher guard
                self.assertFalse(wf_ctrl.setup_component("bogus")["ok"])
                self.assertIn("already online", wf_ctrl.open_launcher()["message"])

            # Stopped state: setup_component failure + timeout + start/stop lifecycle
            fake_proc = SimpleNamespace(poll=lambda: None, terminate=lambda: None, wait=lambda timeout=2: 0, kill=lambda: None)
            health_seq = iter([None, {"ok": True, "app": "WatchFusion", "rooms": 0}, {"ok": True, "app": "WatchFusion", "rooms": 0}, {"ok": True, "app": "WatchFusion", "rooms": 0}])
            with patch.object(wf_ctrl, "_root", return_value=root), \
                 patch.object(wf_ctrl, "_node", return_value="node"), \
                 patch.object(wf_ctrl, "_npm", return_value="npm"), \
                 patch.object(wf_ctrl, "_runtime_json", return_value=None), \
                 patch.object(wf_ctrl, "_port_open", return_value=False), \
                 patch.object(wf_ctrl, "_pids", return_value=[]), \
                 patch.object(wf_ctrl.subprocess, "run", return_value=SimpleNamespace(returncode=1, stderr="err", stdout="")):
                bad_setup = wf_ctrl.setup_component("core")
                self.assertFalse(bad_setup["ok"])
                self.assertIn("install failed", bad_setup["message"])

            with patch.object(wf_ctrl, "_root", return_value=root), \
                 patch.object(wf_ctrl, "_node", return_value="node"), \
                 patch.object(wf_ctrl, "_npm", return_value="npm"), \
                 patch.object(wf_ctrl, "_node_major", return_value=22), \
                 patch.object(wf_ctrl, "_health", side_effect=lambda: next(health_seq, None)), \
                 patch.object(wf_ctrl, "_port_open", return_value=False), \
                 patch.object(wf_ctrl, "_pids", return_value=[777]), \
                 patch.object(wf_ctrl, "_terminate", return_value=True), \
                 patch.object(wf_ctrl.subprocess, "Popen", return_value=fake_proc), \
                 patch.object(wf_ctrl.eveos_console_prefs, "headless_for", return_value=True):
                started = wf_ctrl.start_server(persist=False)
                self.assertTrue(started["running"])
                stopped = wf_ctrl.stop_server(persist=False)
                self.assertFalse(stopped["running"])
                self.assertIn("stopped", stopped["message"].lower())


if __name__ == "__main__":
    unittest.main()
