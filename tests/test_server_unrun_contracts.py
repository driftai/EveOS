"""Fast offline behavioral contracts for server_modules Instagram browser & Spotify Edge window control."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server_modules import audioflix_instagram_browser as ig
from server_modules import audioflix_spotify_edge_window as sp


class FakeUser32:
    def __init__(self, windows):
        # windows: list of dict(hwnd, pid, title, cls, visible, owner, rect)
        self.windows = {w["hwnd"]: dict(w) for w in windows}
        self.posted = []
        self.shown = []
        self.moved = []

        class _Fn:
            restype = None

            def __call__(_self, hwnd, cmd):
                return self.windows.get(int(hwnd), {}).get("owner", 0)

        self.GetWindow = _Fn()

    def EnumWindows(self, cb, _lparam):
        for hwnd in list(self.windows):
            if not cb(hwnd, 0):
                break
        return 1

    def GetWindowThreadProcessId(self, hwnd, ptr):
        val = self.windows.get(int(hwnd), {}).get("pid", 0)
        ptr._obj.value = val
        return 1

    def GetWindowTextLengthW(self, hwnd):
        return len(self.windows.get(int(hwnd), {}).get("title", ""))

    def GetWindowTextW(self, hwnd, buf, _n):
        buf.value = self.windows.get(int(hwnd), {}).get("title", "")
        return len(buf.value)

    def GetClassNameW(self, hwnd, buf, _n):
        buf.value = self.windows.get(int(hwnd), {}).get("cls", "")
        return len(buf.value)

    def IsWindow(self, hwnd):
        h = hwnd.value if hasattr(hwnd, "value") else int(hwnd)
        return 1 if h in self.windows else 0

    def IsWindowVisible(self, hwnd):
        h = hwnd.value if hasattr(hwnd, "value") else int(hwnd)
        return 1 if self.windows.get(h, {}).get("visible") else 0

    def GetWindowRect(self, hwnd, rect_ptr):
        h = hwnd.value if hasattr(hwnd, "value") else int(hwnd)
        w = self.windows.get(h)
        if not w:
            return 0
        left, top, right, bottom = w["rect"]
        rect_ptr._obj.left = left
        rect_ptr._obj.top = top
        rect_ptr._obj.right = right
        rect_ptr._obj.bottom = bottom
        return 1

    def GetSystemMetrics(self, idx):
        return 0 if idx in (76, 77) else 1920

    def SetWindowPos(self, hwnd, _after, x, y, _cx, _cy, _flags):
        h = hwnd.value if hasattr(hwnd, "value") else int(hwnd)
        self.moved.append((h, x, y))
        return 1

    def ShowWindow(self, hwnd, cmd):
        h = hwnd.value if hasattr(hwnd, "value") else int(hwnd)
        self.shown.append((h, cmd))
        if h in self.windows:
            self.windows[h]["visible"] = cmd != 0
        return 1

    def PostMessageW(self, hwnd, msg, _w, _l):
        self.posted.append((int(hwnd), msg))
        return 1


class InstagramBrowserContracts(unittest.TestCase):
    def test_clean_url_is_video_url_and_cookie_parsing(self):
        self.assertEqual(ig._clean_url(r'"https:\/\/cdn.example.com\/v.mp4?a=1\u0026b=2"'), "https://cdn.example.com/v.mp4?a=1&b=2")
        self.assertEqual(ig._clean_url(""), "")
        self.assertTrue(ig._is_video_url("https://cdn.example.com/clip.mp4"))
        self.assertTrue(ig._is_video_url("https://cdn.example.com/live.m3u8"))
        self.assertFalse(ig._is_video_url("blob:https://instagram.com/123"))

        with tempfile.TemporaryDirectory() as tmp:
            cookie_path = Path(tmp) / "instagram-cookies.txt"
            cookie_path.write_text(
                "# comment\n"
                ".instagram.com\tTRUE\t/\tTRUE\t1999999999\tsessionid\tabc123\n"
                "other.example.com\tFALSE\t/\tFALSE\t0\tignored\tx\n"
                "short\tline\n",
                encoding="utf-8",
            )
            with mock.patch.object(os, "environ", os.environ | {"EVEOS_INSTAGRAM_COOKIES": str(cookie_path)}):
                self.assertEqual(ig._explicit_instagram_cookie_file(), cookie_path)
                entries = ig._instagram_cookie_entries("https://www.instagram.com/reel/abc/")
                self.assertEqual(len(entries), 1)
                self.assertEqual(entries[0]["name"], "sessionid")
                self.assertTrue(entries[0]["secure"])
                self.assertEqual(entries[0]["expires"], 1999999999)

    def test_extract_camofox_lightpanda_and_render_html_offline(self):
        calls = []

        def fake_json(method, path, payload=None, timeout=20):
            calls.append((method, path))
            if path == "/tabs":
                return {"tabId": "tab-9"}
            if path == "/tabs/tab-9/evaluate":
                if "outerHTML" in (payload or {}).get("expression", ""):
                    return {"result": "<html><body>rendered instagram</body></html>"}
                return {"result": {"title": "Reel Title", "thumbnail": "https://cdn/t.jpg", "videoUrls": [r"https:\/\/cdn.example.com\/reel.mp4?a=1\u0026b=2"]}}
            return {"ok": True}

        cleaned = []
        fake_camo = types.SimpleNamespace(
            ensure_camofox_server=lambda: None,
            _json_request=fake_json,
            _cleanup_session=lambda uid: cleaned.append(uid),
        )
        fake_lp = types.SimpleNamespace(
            is_lightpanda_available=lambda: True,
            fetch_lightpanda_html=lambda url, **kw: types.SimpleNamespace(
                stdout='<meta property="og:title" content="LP Reel"><meta property="og:image" content="https://cdn/p.jpg"><video src="https://cdn.example.com/lp.mp4"></video>' + (" " * 120)
            ),
        )
        with mock.patch.dict(sys.modules, {"server_modules.camofox_server": fake_camo, "server_modules.lightpanda_runtime": fake_lp}), \
             mock.patch.object(ig, "_browser_target", return_value=(9377, "uid-1", False)), \
             mock.patch.object(ig, "_browser_cookie_payload", return_value=([{"name": "s", "value": "1"}], True)):
            res = ig.extract_camofox_video("https://www.instagram.com/reel/xyz/")
            self.assertTrue(res["ok"])
            self.assertEqual(res["videoUrl"], "https://cdn.example.com/reel.mp4?a=1&b=2")
            self.assertEqual(res["source"], "camofox-browser")
            self.assertEqual(cleaned, ["uid-1"])

            lp_res = ig.extract_lightpanda_video("https://www.instagram.com/reel/xyz/")
            self.assertTrue(lp_res["ok"])
            self.assertEqual(lp_res["title"], "LP Reel")
            self.assertEqual(lp_res["source"], "lightpanda-browser")

            rendered = ig.render_instagram_html("https://www.instagram.com/reel/xyz/")
            self.assertIn("LP Reel", rendered)


class SpotifyEdgeWindowContracts(unittest.TestCase):
    def test_inventory_matching_visibility_close_and_offscreen_card_play(self):
        track = "1234567890123456789012"
        fake_u32 = FakeUser32([
            {"hwnd": 101, "pid": 42, "title": f"{sp.TITLE} {track} - Song", "cls": "Chrome_WidgetWin_1", "visible": False, "owner": 0, "rect": (100, 120, 700, 520)},
            {"hwnd": 102, "pid": 42, "title": "Default IME", "cls": "IME", "visible": False, "owner": 101, "rect": (0, 0, 10, 10)},
            {"hwnd": 103, "pid": 99, "title": "Unrelated Window", "cls": "Chrome_WidgetWin_1", "visible": True, "owner": 0, "rect": (0, 0, 800, 600)},
        ])
        fake_windll = types.SimpleNamespace(user32=fake_u32)

        self.assertTrue(sp._is_system_auxiliary_window("Default IME", "IME", False, 101))
        self.assertFalse(sp._is_system_auxiliary_window("Default IME", "IME", True, 101))
        self.assertFalse(sp._is_system_auxiliary_window("Default IME", "IME", False, 0))

        with mock.patch.object(sp.os, "name", "nt"), mock.patch.object(sp.ctypes, "windll", fake_windll, create=True):
            inv = sp.profile_window_inventory([42])
            self.assertEqual(inv, {"owned": 1, "other": 0})
            self.assertEqual(sp.matching_windows([42], track), [101])
            self.assertEqual(sp.matching_windows([42], "bad"), [])

            self.assertTrue(sp.show_exact_window([42], track))
            self.assertTrue(sp.hide_exact_window([42], track))

            # try_card_play temporarily exposes hidden window offscreen, runs UIA helper, confirms playback, and restores position + hidden state
            uia_proc = subprocess.CompletedProcess(["ps"], 0, stdout="EVE_UIA_INVOKED\n", stderr="")
            with mock.patch.object(sp.subprocess, "run", return_value=uia_proc):
                out = sp.try_card_play([42], track, should_attempt=lambda: True, should_rehide=lambda: True, playback_confirmed=lambda: True)
            self.assertTrue(out["ok"])
            self.assertTrue(out["offscreenAssist"])
            self.assertTrue(out["playbackConfirmed"])
            self.assertFalse(fake_u32.windows[101]["visible"])
            self.assertEqual(fake_u32.moved[-1], (101, 100, 120))

            self.assertEqual(sp.close_profile_windows([42]), 1)
            self.assertEqual(sp.close_exact_window([42], track), 1)
            self.assertTrue(any(msg == 0x0010 for _h, msg in fake_u32.posted))


if __name__ == "__main__":
    unittest.main()
