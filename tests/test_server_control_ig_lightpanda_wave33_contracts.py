"""Behavioral contracts for eveos_control_helper, lightpanda_runtime, audioflix_instagram_browser, soundlab_recording, and server launcher."""
from __future__ import annotations

import base64
from contextlib import ExitStack
import importlib.util
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _http_json(port: int, path: str, method: str = "GET", body=None, headers=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = {"Content-Type": "application/json", **(headers or {})}
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8")
        return err.code, (json.loads(raw) if raw else None)


class ServerControlLightpandaInstagramContracts(unittest.TestCase):
    def test_eveos_control_helper_routes_and_stops(self):
        from server_modules import eveos_control_helper as mod

        mock_ok = lambda *a, **kw: {"ok": True, "running": True}
        mock_status = lambda *a, **kw: {"ok": True, "running": False, "port": 8765}
        server = mod.EveOSControlServer(("127.0.0.1", 0), mod.EveOSControlHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            patches = [
                patch.object(mod.eveos_web_control, "get_status", side_effect=mock_status),
                patch.object(mod.eveos_web_control, "start_server", side_effect=mock_ok),
                patch.object(mod.eveos_web_control, "stop_server", side_effect=mock_ok),
                patch.object(mod.eveos_web_control, "_health_payload", side_effect=lambda p: {"ok": True} if p == 8765 else None),
                patch.object(mod.eveos_update_plan, "baseline_status", return_value={"ok": True, "componentFingerprints": {"localControl": "f" * 64}}),
                patch.object(mod.eveos_update_plan, "check_updates", return_value={"ok": True}),
                patch.object(mod.eveos_update_plan, "mark_applied", return_value={"ok": True}),
                patch.object(mod.eveos_service_reload, "restart_service", return_value={"ok": True}),
                patch.object(mod.gemini_control, "get_status", side_effect=mock_status),
                patch.object(mod.gemini_control, "start_server", side_effect=mock_ok),
                patch.object(mod.gemini_control, "stop_server", side_effect=mock_ok),
                patch.object(mod.gemini_credentials, "get_status", return_value={"ok": True, "configured": True}),
                patch.object(mod.gemini_credentials, "save_api_key", return_value={"ok": True}),
                patch.object(mod.world_book_control, "get_status", side_effect=mock_status),
                patch.object(mod.world_book_control, "start_server", side_effect=mock_ok),
                patch.object(mod.world_book_control, "stop_server", side_effect=mock_ok),
                patch.object(mod.world_book_control, "open_launcher", side_effect=mock_ok),
                patch.object(mod.notes_control, "get_status", side_effect=mock_status),
                patch.object(mod.notes_control, "start_server", side_effect=mock_ok),
                patch.object(mod.notes_control, "stop_server", side_effect=mock_ok),
                patch.object(mod.piano_player_control, "get_status", side_effect=mock_status),
                patch.object(mod.piano_player_control, "start_server", side_effect=mock_ok),
                patch.object(mod.piano_player_control, "stop_server", side_effect=mock_ok),
                patch.object(mod.piano_player_control, "open_launcher", side_effect=mock_ok),
                patch.object(mod.piano_player_control, "open_setup", side_effect=mock_ok),
                patch.object(mod.watchfusion_control, "get_status", side_effect=mock_status),
                patch.object(mod.watchfusion_control, "start_server", side_effect=mock_ok),
                patch.object(mod.watchfusion_control, "stop_server", side_effect=mock_ok),
                patch.object(mod.watchfusion_control, "open_launcher", side_effect=mock_ok),
                patch.object(mod.watchfusion_control, "setup_component", side_effect=mock_ok),
                patch.object(mod.watchfusion_control, "open_extension_folder", side_effect=mock_ok),
                patch.object(mod.watchfusion_modes, "decorate_status", side_effect=lambda s: s),
                patch.object(mod.watchfusion_modes, "apply_request", side_effect=mock_ok),
                patch.object(mod.bookmark_intel_control, "get_status", side_effect=mock_status),
                patch.object(mod.bookmark_intel_control, "start_server", side_effect=mock_ok),
                patch.object(mod.bookmark_intel_control, "stop_server", side_effect=mock_ok),
                patch.object(mod.local_moe_control, "get_status", side_effect=mock_status),
                patch.object(mod.local_moe_control, "start_server", side_effect=mock_ok),
                patch.object(mod.local_moe_control, "stop_server", side_effect=mock_ok),
                patch.object(mod.local_moe_control, "open_launcher", side_effect=mock_ok),
                patch.object(mod.local_moe_control, "open_setup", side_effect=mock_ok),
                patch.object(mod.nexus_browser_control, "get_status", side_effect=mock_status),
                patch.object(mod.nexus_browser_control, "start_server", side_effect=mock_ok),
                patch.object(mod.nexus_browser_control, "stop_server", side_effect=mock_ok),
                patch.object(mod.nexus_browser_control, "setup_runtime", side_effect=mock_ok),
                patch.object(mod.nexus_browser_control, "open_extension_folder", side_effect=mock_ok),
                patch.object(mod.matrix_window_control, "apply_request", side_effect=mock_ok),
                patch.object(mod.eveos_console_control, "overview", return_value={"ok": True, "services": []}),
                patch.object(mod.eveos_console_control, "preferences", return_value={"ok": True}),
                patch.object(mod.eveos_console_prefs, "read_all", return_value={"keepLocalControlAfterToolStop": True}),
                patch.object(mod.eveos_console_prefs, "set_keep_local_control_after_tool_stop"),
                patch.object(mod.eveos_console_prefs, "set_console"),
                patch.object(mod, "_shutdown_plane_after_response", return_value=False),
            ]
            with ExitStack() as stack:
                for p in patches:
                    stack.enter_context(p)
                can_ctl = stack.enter_context(patch.object(mod.gemini_control, "request_can_control", return_value=True))

                self.assertEqual(mod._discover_file_web_port(), 8765)
                self.assertEqual(_http_json(port, "/api/health", "OPTIONS")[0], 204)
                for route in (
                    "/api/health", "/api/control-plane/status", "/api/services/updates/status",
                    "/api/eveos-server/status", "/api/gemini-server/status", "/api/world-book/status",
                    "/api/notes-service/status", "/api/piano-player/status", "/api/watchfusion/status",
                    "/api/bookmark-intel/status", "/api/local-moe/status", "/api/nexus-browser/status",
                    "/api/control-plane/consoles", "/api/gemini-credentials/status",
                ):
                    code, payload = _http_json(port, route, headers={"Origin": "http://127.0.0.1:8765"})
                    self.assertEqual(code, 200, route)
                    self.assertTrue(payload["ok"])
                self.assertEqual(_http_json(port, "/api/unknown")[0], 404)

                # Bodyless actions close the HTTP/1.0 connection without reading a payload.
                # Extra bytes still in flight can reset the socket on Windows.
                for route, body in (
                    ("/api/services/restart", {"service": "web"}),
                    ("/api/services/updates/check", None),
                    ("/api/services/updates/applied", {"components": ["web"]}),
                    ("/api/eveos-server/start", None),
                    ("/api/eveos-server/stop-web", None),
                    ("/api/eveos-server/stop", None),
                    ("/api/gemini-server/start", None),
                    ("/api/gemini-server/stop", None),
                    ("/api/world-book/start", None),
                    ("/api/world-book/launch", None),
                    ("/api/watchfusion/setup", {"component": "core"}),
                    ("/api/watchfusion/mode", {"mode": "room"}),
                    ("/api/watchfusion/extension", {"package": "watchfusion"}),
                    ("/api/control-plane/consoles", {"keepLocalControlAfterToolStop": True}),
                    ("/api/control-plane/consoles", {"service": "web", "headless": False}),
                    ("/api/gemini-credentials", {"apiKey": "test"}),
                    ("/api/matrix-window/control", {"action": "status"}),
                ):
                    code, payload = _http_json(port, route, "POST", body)
                    self.assertEqual(code, 200, f"{route}: {payload}")

                # Error & forbidden paths
                with patch.object(mod.eveos_console_prefs, "set_console", side_effect=ValueError("bad service")):
                    self.assertEqual(_http_json(port, "/api/control-plane/consoles", "POST", {"service": "x"})[0], 400)
                self.assertEqual(_http_json(port, "/api/nope", "POST")[0], 404)
                can_ctl.return_value = False
                self.assertEqual(_http_json(port, "/api/gemini-credentials/status")[0], 403)
                with patch.object(mod.eveos_control_requests, "can_start_bridge_service", return_value=False):
                    self.assertEqual(_http_json(port, "/api/gemini-server/start", "POST")[0], 403)

                # _stop_tool error and non-dict response
                self.assertFalse(mod._stop_tool(lambda: (_ for _ in ()).throw(RuntimeError("boom")))["ok"])
                self.assertFalse(mod._stop_tool(lambda: "bad")["ok"])
                with patch.object(mod, "wait_for_control", return_value=0):
                    self.assertEqual(mod.main(SimpleNamespace(probe=True, port=port, timeout=1, scoped_restart=False)), 0)
        finally:
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()
            self.assertFalse(thread.is_alive())

    def test_lightpanda_runtime_and_instagram_browser_and_recording_and_launcher(self):
        from server_modules import lightpanda_runtime as lp
        from server_modules import audioflix_instagram_browser as ig
        from server_modules import audioflix_soundlab_recording as rec

        self.assertEqual(lp._windows_to_wsl_path(r"C:\Users\alvin\bin\lp"), "/mnt/c/Users/alvin/bin/lp")
        with tempfile.TemporaryDirectory(prefix="w33-lp-") as tmp:
            t = Path(tmp)
            fake_bin = t / "lightpanda"
            fake_bin.write_text("bin", encoding="utf-8")
            cookie_file = t / "cookies.json"
            cookie_file.write_text(json.dumps({
                "cookies": {
                    "example.com": [
                        {"name": "sid", "value": "abc", "domain": ".example.com", "path": "/"},
                        {"name": "bad", "value": "1", "domain": "bad host!", "path": "/ok"},
                    ]
                }
            }), encoding="utf-8")
            ext_mod = t / "ext.py"
            ext_mod.write_text("def extract(url, cookies):\n    return {'title': 'Found', 'sid': cookies.get('sid')}\n", encoding="utf-8")
            env_patch = {
                "EVEOS_LIGHTPANDA_BIN": str(fake_bin),
                "EVEOS_LIGHTPANDA_COOKIE_CONFIG": str(cookie_file),
                "EVEOS_LIGHTPANDA_LOCAL_EXTRACTOR": str(ext_mod),
                "EVEOS_LIGHTPANDA_WSL_DISTRO": "Ubuntu",
            }
            with patch.object(os, "environ", os.environ | env_patch):
                self.assertTrue(lp.is_lightpanda_available())
                cmd = lp._build_lightpanda_command("https://example.com/a", include_frames=True, http_timeout_ms=5000)
                self.assertIn("--with_frames", cmd[-1])
                serve_cmd = lp._build_lightpanda_serve_command(9222, timeout_seconds=12)
                self.assertIn("9222", serve_cmd[-1])
                b64 = lp._cookies_base64_for_target("https://example.com/page")
                decoded = json.loads(base64.b64decode(b64).decode("utf-8"))
                self.assertEqual(len(decoded), 2)
                self.assertNotIn("url", decoded[0])
                diag = lp._cookie_diagnostics_for_target("https://example.com/page")
                self.assertTrue(diag["cookieFileExists"])
                extracted = lp._run_local_extractor("https://example.com/page")
                self.assertEqual(extracted["metadata"]["sid"], "abc")
                with patch.object(lp.subprocess, "run", return_value=SimpleNamespace(returncode=0, stdout=b"\xef\xbb\xbf<html>ok</html>", stderr=b"\xffbad")):
                    res = lp.fetch_lightpanda_html("https://example.com/page")
                    self.assertIn("<html>ok</html>", res.stdout)
                    self.assertIn("bad", res.stderr)

        # Instagram browser extraction
        self.assertEqual(ig._clean_url(r"https:\/\/cdn.test\/v.mp4\u0026a=1"), "https://cdn.test/v.mp4&a=1")
        self.assertTrue(ig._is_video_url("https://cdn.test/clip.mp4"))
        self.assertFalse(ig._is_video_url("ftp://cdn.test/clip.mp4"))
        with tempfile.TemporaryDirectory(prefix="w33-ig-") as tmp:
            cf = Path(tmp) / "ig-cookies.txt"
            cf.write_text("# comment\n.instagram.com\tTRUE\t/\tTRUE\t1999999999\tsessionid\tval123\nother.com\tFALSE\t/\tFALSE\t0\tx\ty\n", encoding="utf-8")
            with patch.object(os, "environ", os.environ | {"EVEOS_INSTAGRAM_COOKIES": str(cf)}):
                entries = ig._instagram_cookie_entries("https://www.instagram.com/reel/abc/")
                self.assertEqual(len(entries), 1)
                self.assertEqual(entries[0]["name"], "sessionid")
            with patch("server_modules.camofox_server.ensure_camofox_server"), \
                 patch("server_modules.camofox_server._cleanup_session") as cleanup_mock, \
                 patch("server_modules.camofox_server._json_request", side_effect=[
                     {"tabId": "t1"}, {}, {}, {}, {"result": {"title": "Reel", "thumbnail": "img", "videoUrls": ["https://cdn.test/video.mp4"]}}
                 ]), \
                 patch.object(ig, "_browser_target", return_value=(9377, "u1", False)), \
                 patch.object(ig, "_browser_cookie_payload", return_value=([{"name": "a", "value": "b"}], True)):
                out = ig.extract_camofox_video("https://www.instagram.com/reel/abc/")
                self.assertTrue(out["ok"] and out["usedCookies"])
                cleanup_mock.assert_called_once_with("u1")
            with patch("server_modules.lightpanda_runtime.is_lightpanda_available", return_value=True), \
                 patch("server_modules.lightpanda_runtime.fetch_lightpanda_html", return_value=SimpleNamespace(
                     stdout='<meta property="og:title" content="Clip"><meta property="og:image" content="t.jpg"><video src="https://cdn.test/reel.mp4"></video>' + " " * 220
                 )):
                lp_out = ig.extract_lightpanda_video("https://www.instagram.com/reel/abc/")
                self.assertTrue(lp_out["ok"] and lp_out["title"] == "Clip")
                html_out = ig.render_instagram_html("https://www.instagram.com/reel/abc/")
                self.assertIn("reel.mp4", html_out)

        # Soundlab recording
        with tempfile.TemporaryDirectory(prefix="w33-rec-") as tmp:
            with patch.object(rec, "authorize_dir") as auth_dir:
                b64_audio = base64.b64encode(b"OggS-audio-bytes").decode("ascii")
                r1 = rec.save_recording({"audio": b64_audio, "directory": tmp, "mimeType": "audio/ogg", "name": "My:Track?"})
                r2 = rec.save_recording({"audio": b64_audio, "directory": tmp, "mimeType": "audio/webm", "name": "My:Track?"})
                self.assertTrue(r1["ok"] and r1["fileName"].endswith(".ogg"))
                self.assertTrue(r2["ok"] and r2["fileName"].endswith(" 2.webm") or r2["fileName"].endswith(".webm"))
                self.assertEqual(auth_dir.call_count, 2)
                with self.assertRaises(ValueError):
                    rec.save_recording({"audio": "", "directory": tmp})
                with self.assertRaises(ValueError):
                    rec.save_recording({"audio": "!!!not-base64!!!", "directory": tmp})

        # server/eveos-server-launch.py
        launch_path = ROOT / "server" / "eveos-server-launch.py"
        spec = importlib.util.spec_from_file_location("wave33_server_launch", launch_path)
        lmod = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        spec.loader.exec_module(lmod)
        self.assertEqual(lmod.normalize_host("localhost"), "127.0.0.1")
        self.assertEqual(lmod.normalize_host("0.0.0.0"), "0.0.0.0")
        with self.assertRaises(Exception):
            lmod.normalize_host("8.8.8.8")
        fake_srv = SimpleNamespace(configure_modular_store=MagicMock(), run_server=MagicMock(return_value=0))
        with patch.object(lmod, "load_server_module", return_value=fake_srv), \
             patch.object(lmod, "shutdown_managed_subsystems") as shut, \
             patch.object(sys, "argv", ["eveos-server-launch.py", "8765", "--host", "127.0.0.1", "--modular-root", "C:\\My", "Folder", "--no-browser"]):
            self.assertEqual(lmod.main(), 0)
            fake_srv.configure_modular_store.assert_called_once_with("C:\\My Folder", False)
            fake_srv.run_server.assert_called_once_with(8765, open_browser=False, host="127.0.0.1")
            shut.assert_called_once()


if __name__ == "__main__":
    unittest.main()
