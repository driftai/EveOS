"""Wave 54 behavioral contracts for Spotify managed browser and Instagram browser extractor."""
from __future__ import annotations

from contextlib import ExitStack
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import types
import unittest
from unittest import mock

from server_modules import (
    audioflix_instagram_browser as ig,
    audioflix_instagram_browser_auth as ig_auth,
    audioflix_spotify_browser as sb,
    camofox_runtime,
    camofox_server,
    lightpanda_runtime,
)


class SpotifyBrowserWave54Contracts(unittest.TestCase):
    def test_probes_runtime_dir_port_and_module_delegates(self):
        port = sb._allocate_loopback_port()
        self.assertGreater(port, 0)
        with tempfile.TemporaryDirectory() as tmp:
            prof = Path(tmp) / "sub" / "profile"
            with mock.patch.object(sb, "_profile_dir", return_value=prof):
                self.assertEqual(sb._runtime_dir(), prof.parent)
                self.assertTrue(prof.parent.is_dir())

        with mock.patch.object(sb.shutil, "which", return_value=None):
            res = sb._node_playwright_probe()
            self.assertFalse(res["nodeAvailable"])
            self.assertIn("Node.js", res["reason"])

        with (
            mock.patch.object(sb.shutil, "which", return_value="node"),
            mock.patch.object(sb.subprocess, "run", side_effect=subprocess.TimeoutExpired(["node"], 5)),
        ):
            self.assertIn("Could not inspect Playwright", sb._node_playwright_probe()["reason"])

        with (
            mock.patch.object(sb.shutil, "which", return_value="node"),
            mock.patch.object(sb.subprocess, "run", return_value=types.SimpleNamespace(returncode=0, stdout="1.58.2\n", stderr="")),
        ):
            ok_probe = sb._node_playwright_probe()
            self.assertTrue(ok_probe["playwrightAvailable"])
            self.assertEqual(ok_probe["playwrightVersion"], "1.58.2")

        with (
            mock.patch.object(sb.shutil, "which", return_value="node"),
            mock.patch.object(sb.subprocess, "run", return_value=types.SimpleNamespace(returncode=1, stdout="", stderr="missing pw\n")),
        ):
            bad_probe = sb._node_playwright_probe()
            self.assertFalse(bad_probe["playwrightAvailable"])
            self.assertIn("missing pw", bad_probe["reason"])

        # Module-level wrappers delegate cleanly to _manager
        fake_mgr = mock.MagicMock()
        with mock.patch.object(sb, "_manager", fake_mgr):
            sb.status({})
            sb.session_status({})
            sb.start({})
            sb.stop({})
            sb.set_volume({})
            sb.qualify_volume({})
            sb.auth({})
            sb.list_playlist({})
        for method in ("status", "session_status", "start", "stop", "set_volume", "qualify_volume", "auth", "list_playlist"):
            getattr(fake_mgr, method).assert_called_once()

    def test_manager_lifecycle_error_recovery_and_stop_escalation(self):
        mgr = sb.SpotifyBrowserManager()
        with (
            mock.patch.object(sb, "_node_playwright_probe", return_value={"nodeAvailable": True, "playwrightAvailable": True, "helperExists": True}),
            mock.patch.object(sb, "_profile_dir", side_effect=OSError("disk locked")),
        ):
            env = mgr.environment_status(force=True)
            self.assertFalse(env["profileExists"])
            self.assertIn("disk locked", env["profileError"])

        # _helper_status unhealthy payload & diagnostics in status()
        mgr._process = mock.MagicMock(poll=lambda: None)
        with mock.patch.object(mgr, "_request", return_value={"ok": False, "reason": "degraded"}):
            self.assertIsNone(mgr._helper_status())
            self.assertIn("degraded", mgr._last_error)

        with (
            mock.patch.object(mgr, "environment_status", return_value={"nodeAvailable": True, "playwrightAvailable": True, "helperExists": True}),
            mock.patch.object(mgr, "_helper_status", return_value={"ok": True, "state": "ready", "diagnostics": {"x": 1}}),
        ):
            self.assertEqual(mgr.status()["diagnostics"], {"x": 1})

        # start() reuses attached helper and navigates if pageUrl changed
        with (
            mock.patch.object(mgr, "_helper_status", return_value={"ok": True, "pageAttached": True, "state": "ready", "pageUrl": "http://127.0.0.1:8765/a"}),
            mock.patch.object(mgr, "_request", return_value={"ok": False, "reason": "nav failed"}),
        ):
            self.assertFalse(mgr.start({"pageUrl": "http://127.0.0.1:8765/b"})["ok"])

        # start() Popen OSError + startup timeout paths
        mgr._process = None
        with tempfile.TemporaryDirectory() as tmp:
            prof = Path(tmp) / "p"
            with ExitStack() as stack:
                stack.enter_context(mock.patch.object(mgr, "_helper_status", return_value=None))
                stack.enter_context(mock.patch.object(mgr, "environment_status", return_value={"nodeAvailable": True, "playwrightAvailable": True, "helperExists": True, "nodePath": "node"}))
                stack.enter_context(mock.patch.object(sb, "_profile_dir", return_value=prof))
                stack.enter_context(mock.patch.object(sb, "_runtime_dir", return_value=Path(tmp)))
                stack.enter_context(mock.patch.object(sb.subprocess, "Popen", side_effect=OSError("spawn fail")))
                res = mgr.start({"pageUrl": "http://127.0.0.1:8765/EveOS.html"})
                self.assertFalse(res["ok"])
                self.assertIn("Could not launch", res["reason"])

            fake_proc = mock.MagicMock()
            fake_proc.poll.return_value = 1  # exited immediately
            with ExitStack() as stack:
                stack.enter_context(mock.patch.object(mgr, "_helper_status", return_value=None))
                stack.enter_context(mock.patch.object(mgr, "environment_status", return_value={"nodeAvailable": True, "playwrightAvailable": True, "helperExists": True, "nodePath": "node"}))
                stack.enter_context(mock.patch.object(sb, "_profile_dir", return_value=prof))
                stack.enter_context(mock.patch.object(sb, "_runtime_dir", return_value=Path(tmp)))
                stack.enter_context(mock.patch.object(sb.subprocess, "Popen", return_value=fake_proc))
                res = mgr.start({"pageUrl": "http://127.0.0.1:8765/EveOS.html"})
                self.assertFalse(res["ok"])

        # _stop_locked terminate -> kill escalation + _set_volume_locked invalid payload
        stubborn = mock.MagicMock()
        stubborn.poll.return_value = None
        stubborn.terminate.side_effect = OSError("term failed")
        mgr._process = stubborn
        with mock.patch.object(sb, "_STOP_TIMEOUT_S", 0.0), mock.patch.object(mgr, "_request", side_effect=RuntimeError("down")):
            stopped = mgr._stop_locked(force=False)
            self.assertTrue(stopped["ok"])
            stubborn.kill.assert_called_once()

        self.assertFalse(mgr._set_volume_locked({}, "sid")["ok"])


class InstagramBrowserWave54Contracts(unittest.TestCase):
    def test_cookie_isolation_security_and_request_target_helpers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env_file = root / "env-cookies.txt"
            env_file.write_text(
                "# Netscape\n"
                "short\tline\n"
                ".instagram.com\tTRUE\t/\tTRUE\t1999999999\tsessionid\tsecret-ig\n"
                "www.instagram.com\tFALSE\t/\tTRUE\tnotanint\tcsrftoken\tcsrf-val\n"
                ".google.com\tTRUE\t/\tTRUE\t1999999999\tSID\tmust-not-leak\n"
                "other.com\tFALSE\t/\tTRUE\t1999999999\tbad\tno\n",
                encoding="utf-8",
            )
            with mock.patch.object(os, "environ", os.environ | {"EVEOS_INSTAGRAM_COOKIES": str(env_file)}):
                self.assertEqual(ig._explicit_instagram_cookie_file(), env_file)
                entries = ig._instagram_cookie_entries("https://www.instagram.com/reel/abc/")
            names = [e["name"] for e in entries]
            self.assertEqual(names, ["sessionid", "csrftoken"])
            self.assertNotIn("SID", names)
            self.assertEqual(entries[0]["expires"], 1999999999)
            self.assertNotIn("expires", entries[1])

            # Fallback to LOCALAPPDATA/EveOS/instagram-cookies.txt
            appdata_cookie = root / "EveOS" / "instagram-cookies.txt"
            appdata_cookie.parent.mkdir(parents=True)
            appdata_cookie.write_text("", encoding="utf-8")
            with mock.patch.object(os, "environ", os.environ | {"EVEOS_INSTAGRAM_COOKIES": "", "LOCALAPPDATA": str(root)}):
                self.assertEqual(ig._explicit_instagram_cookie_file(), appdata_cookie)

        # _request_json
        fake_resp = mock.MagicMock()
        fake_resp.__enter__.return_value = fake_resp
        fake_resp.read.return_value = b'{"tabs":[{"tabId":"t1"}]}'
        with mock.patch.object(ig.urllib.request, "urlopen", return_value=fake_resp):
            self.assertEqual(ig._request_json("POST", 9377, "/tabs", {"x": 1}), {"tabs": [{"tabId": "t1"}]})

        # _browser_target ready vs fallback
        with (
            mock.patch.object(ig_auth, "browser_session_ready", return_value=True),
            mock.patch.object(ig_auth, "auth_port", return_value=9444),
            mock.patch.object(ig_auth, "auth_user_id", return_value="auth-u"),
        ):
            self.assertEqual(ig._browser_target(), (9444, "auth-u", True))
        with mock.patch.object(ig_auth, "browser_session_ready", side_effect=RuntimeError("offline")):
            port, uid, auth_flag = ig._browser_target()
            self.assertEqual((port, auth_flag), (9377, False))
            self.assertTrue(uid.startswith("eveos-ig-"))

        # _browser_cookie_payload branches
        with mock.patch.object(camofox_runtime, "_cookies_for_target", return_value=[{"name": "c"}]):
            self.assertEqual(ig._browser_cookie_payload("https://instagram.com", "u"), ([{"name": "c"}], True))
        with (
            mock.patch.object(camofox_runtime, "_cookies_for_target", return_value=[]),
            mock.patch.object(ig, "_instagram_cookie_entries", return_value=[{"name": "e"}]),
        ):
            self.assertEqual(ig._browser_cookie_payload("https://instagram.com", "u"), ([{"name": "e"}], True))
        with (
            mock.patch.object(camofox_runtime, "_cookies_for_target", return_value=[]),
            mock.patch.object(ig, "_instagram_cookie_entries", return_value=[]),
        ):
            self.assertEqual(ig._browser_cookie_payload("https://instagram.com", "u"), ([], False))

    def test_camofox_lightpanda_and_render_html_paths(self):
        # Camofox unavailable server
        with (
            mock.patch.object(ig, "_browser_target", return_value=(9377, "u1", False)),
            mock.patch.object(camofox_server, "ensure_camofox_server", side_effect=RuntimeError("no server")),
        ):
            self.assertIn("unavailable", ig.extract_camofox_video("https://www.instagram.com/reel/1/")["reason"])

        # Authenticated tab reuse + no video found + cleanup skipped
        def fake_auth_req(method, port, path, payload=None, timeout=20):
            if path.startswith("/tabs?"):
                return {"tabs": [{"tabId": "t-auth"}]}
            if path.endswith("/evaluate"):
                return {"result": {"title": "IG", "videoUrls": []}}
            return {"ok": True}

        with (
            mock.patch.object(ig, "_browser_target", return_value=(9444, "auth-u", True)),
            mock.patch.object(ig, "_request_json", side_effect=fake_auth_req),
        ):
            res = ig.extract_camofox_video("https://www.instagram.com/reel/1/")
            self.assertFalse(res["ok"])
            self.assertTrue(res["usedCookies"])

        # Unauthenticated tab creation failed + exception path
        with (
            mock.patch.object(ig, "_browser_target", return_value=(9377, "u2", False)),
            mock.patch.object(camofox_server, "ensure_camofox_server"),
            mock.patch.object(camofox_server, "_json_request", return_value={}),
        ):
            self.assertIn("tab creation failed", ig.extract_camofox_video("https://www.instagram.com/reel/1/")["reason"])

        # Lightpanda unavailable, empty, no video, exception
        with mock.patch.object(lightpanda_runtime, "is_lightpanda_available", return_value=False):
            self.assertFalse(ig.extract_lightpanda_video("https://www.instagram.com/reel/1/")["ok"])
        with (
            mock.patch.object(lightpanda_runtime, "is_lightpanda_available", return_value=True),
            mock.patch.object(lightpanda_runtime, "fetch_lightpanda_html", return_value=types.SimpleNamespace(stdout="")),
        ):
            self.assertIn("empty", ig.extract_lightpanda_video("https://www.instagram.com/reel/1/")["reason"])
        with (
            mock.patch.object(lightpanda_runtime, "is_lightpanda_available", return_value=True),
            mock.patch.object(lightpanda_runtime, "fetch_lightpanda_html", return_value=types.SimpleNamespace(stdout="<html>no vid</html>")),
        ):
            self.assertIn("did not expose", ig.extract_lightpanda_video("https://www.instagram.com/reel/1/")["reason"])
        with (
            mock.patch.object(lightpanda_runtime, "is_lightpanda_available", return_value=True),
            mock.patch.object(lightpanda_runtime, "fetch_lightpanda_html", side_effect=RuntimeError("lp crash")),
        ):
            self.assertIn("lp crash", ig.extract_lightpanda_video("https://www.instagram.com/reel/1/")["reason"])

        # render_instagram_html falls through to empty string when both fail
        with (
            mock.patch.object(lightpanda_runtime, "is_lightpanda_available", return_value=False),
            mock.patch.object(ig, "_browser_target", return_value=(9444, "auth-u", True)),
            mock.patch.object(ig, "_request_json", side_effect=RuntimeError("down")),
        ):
            self.assertEqual(ig.render_instagram_html("https://www.instagram.com/reel/1/"), "")


if __name__ == "__main__":
    unittest.main()
