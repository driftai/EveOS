"""Offline behavioral contracts for server_modules/camofox_server.py and tools/NovaWatch/overlay-icon.py."""
from __future__ import annotations

import errno
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server_modules import camofox_server as cs


class FakeHandler:
    def __init__(self, fail=None):
        self.fail = fail
        self.status = None
        self.headers = []
        self.written = b""
        self.wfile = self

    def send_response(self, status):
        self.status = status

    def send_header(self, k, v):
        self.headers.append((k, v))

    def end_headers(self):
        pass

    def write(self, data):
        if self.fail:
            raise self.fail
        self.written += data


class CamofoxServerContracts(unittest.TestCase):
    def test_ports_disconnects_safe_send_env_and_json_request(self):
        with mock.patch.dict(os.environ, {"EVEOS_CAMOFOX_SERVER_PORT": "9410"}, clear=False):
            self.assertEqual(cs._candidate_camofox_server_ports(), [9410])
        with mock.patch.dict(os.environ, {"EVEOS_CAMOFOX_SERVER_PORT": ""}, clear=False), \
             mock.patch.object(cs, "_camofox_server_port", return_value=9377):
            self.assertEqual(cs._candidate_camofox_server_ports(), [9377, 9378, 9379, 9380, 9381, 9382])

        cs._append_server_log("hello camofox")
        self.assertIn("hello camofox", cs._server_log_tail_text())

        self.assertTrue(cs._is_client_disconnect(BrokenPipeError()))
        self.assertTrue(cs._is_client_disconnect(OSError(errno.ECONNRESET, "reset")))
        self.assertFalse(cs._is_client_disconnect(ValueError("other")))

        ok_h = FakeHandler()
        self.assertTrue(cs._safe_send_response(ok_h, 200, "application/json", b'{"ok":true}'))
        self.assertEqual(ok_h.written, b'{"ok":true}')
        disc_h = FakeHandler(fail=BrokenPipeError())
        self.assertFalse(cs._safe_send_response(disc_h, 200, "text/plain", b"hi"))

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(cs, "_local_runtime_root", return_value=tmp), \
                 mock.patch.object(cs, "_camofox_browser_root", return_value=str(Path(tmp) / "browser")), \
                 mock.patch.object(cs, "_camofox_browser_binary", return_value=str(Path(tmp) / "browser" / "camoufox.exe")):
                env = cs._server_env(port=9400)
                self.assertEqual(env["CAMOFOX_PORT"], "9400")
                self.assertEqual(env["CAMOUFOX_EXECUTABLE"], str(Path(tmp) / "browser" / "camoufox.exe"))

        class FakeResp:
            def __init__(self, body, ctype="application/json"):
                self._body = body
                self.headers = types.SimpleNamespace(
                    get_content_charset=lambda: "utf-8",
                    get=lambda k, d="": ctype if k.lower() == "content-type" else d,
                )

            def read(self):
                return self._body

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        with mock.patch.object(cs.urllib.request, "urlopen", return_value=FakeResp(b'{"ok":true}')):
            self.assertEqual(cs._json_request("GET", "/health", query={"a": "1"}, port=9377), {"ok": True})
            self.assertTrue(cs._probe_health(port=9377))
            cs._cleanup_session("user-1")

        err = urllib.error.HTTPError("http://127.0.0.1/x", 502, "Bad", {}, io.BytesIO(b"upstream fail"))
        with mock.patch.object(cs.urllib.request, "urlopen", side_effect=err):
            with self.assertRaisesRegex(RuntimeError, "failed with 502"):
                cs._json_request("POST", "/tabs", payload={"url": "https://example.com"}, port=9377)

    def test_ensure_camofox_server_reuses_healthy_and_rolls_on_port_in_use(self):
        with mock.patch.object(cs, "is_camofox_runtime_available", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "not installed"):
                cs.ensure_camofox_server()

        with mock.patch.object(cs, "is_camofox_runtime_available", return_value=True), \
             mock.patch.object(cs, "_camofox_browser_ready", return_value=True), \
             mock.patch.object(cs, "_ensure_windows_camofox_compat_cache", return_value=None), \
             mock.patch.object(cs, "_probe_health", return_value=True), \
             mock.patch.object(cs, "current_camofox_server_port", return_value=9377):
            self.assertTrue(cs.ensure_camofox_server())
            self.assertEqual(cs._ACTIVE_SERVER_PORT, 9377)

        # Port-in-use on first candidate falls through to second candidate
        health_seq = iter([False, False, False, False, True])

        class FakeProc:
            def __init__(self, fail_first):
                self.stdout = io.StringIO("Error: port in use\n" if fail_first else "Listening\n")
                self.stderr = io.StringIO("")
                self._fail = fail_first

            def poll(self):
                return 1 if self._fail else None

            def terminate(self):
                pass

            def wait(self, timeout=None):
                return 0

        procs = iter([FakeProc(True), FakeProc(False)])
        with mock.patch.object(cs, "is_camofox_runtime_available", return_value=True), \
             mock.patch.object(cs, "_camofox_browser_ready", return_value=True), \
             mock.patch.object(cs, "_ensure_windows_camofox_compat_cache", return_value=None), \
             mock.patch.object(cs, "_candidate_camofox_server_ports", return_value=[9377, 9378]), \
             mock.patch.object(cs, "_probe_health", side_effect=lambda **kw: next(health_seq, True)), \
             mock.patch.object(cs, "_server_env", return_value={}), \
             mock.patch.object(cs, "_runtime_root", return_value=str(ROOT)), \
             mock.patch.object(cs, "_node_binary", return_value="node"), \
             mock.patch.object(cs, "_camofox_server_entry_path", return_value="entry.js"), \
             mock.patch.object(cs.subprocess, "Popen", side_effect=lambda *a, **k: next(procs)), \
             mock.patch.object(cs.time, "sleep", return_value=None):
            cs._SERVER_PROCESS = None
            self.assertTrue(cs.ensure_camofox_server())
            self.assertEqual(cs._ACTIVE_SERVER_PORT, 9378)
            cs._terminate_server_process()


class NovaWatchOverlayIconContracts(unittest.TestCase):
    @staticmethod
    def _load_overlay_module():
        # Load pure geometry/classifier helpers offline with stubbed cv2/numpy if absent.
        spec = importlib.util.spec_from_file_location("novawatch_overlay_icon", ROOT / "tools" / "NovaWatch" / "overlay-icon.py")
        mod = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(mod)
            return mod, True
        except ImportError:
            fake_np = types.ModuleType("numpy")
            fake_cv2 = types.ModuleType("cv2")
            fake_cv2.INTER_LINEAR = 1
            fake_cv2.TM_CCOEFF_NORMED = 5
            fake_cv2.resize = lambda tpl, size, interpolation=None: types.SimpleNamespace(shape=(size[1], size[0]))
            fake_cv2.matchTemplate = lambda img, tpl, method: (img, tpl)
            fake_cv2.minMaxLoc = lambda _res: (0.0, 0.91, (0, 0), (10, 12))
            with mock.patch.dict(sys.modules, {"numpy": fake_np, "cv2": fake_cv2}):
                spec.loader.exec_module(mod)
            return mod, False

    def test_overlay_diagnostic_pen_cannot_override_name_alignment_or_anchor(self):
        mod, _ = self._load_overlay_module()
        image = types.SimpleNamespace(ndim=2, size=40000, shape=(200, 200))
        templates = {"ghost": ["ghost"], "name": ["name"], "pen": ["pen"]}
        ghost = (0.96, (80, 16, 40, 24), 1.0)
        pen = (0.99, (94, 65, 12, 12), 1.0)
        for name_score, left, anchor, expected, candidate, reason in [
            (0.76, 80, None, (100, 20), pen, "nameplate did not meet the threshold"),
            (0.91, 60, None, (100, 20), pen, "ghost missing or not aligned with nameplate"),
            (0.91, 80, (15, 42), (100, 20), pen, "nameplate outside its expected region"),
            (0.91, 80, None, (145, 20), pen, "nameplate outside its expected region"),
            (0.91, 80, None, (100, 20), (-1, None, 1.0), "pen search region too small"),
            (0.91, 80, None, (100, 20), (0.72, pen[1], 1.0), "pen did not meet the threshold"),
        ]:
            with self.subTest(reason=reason, anchor=anchor):
                name = (name_score, (left, 42, 40, 12), 1.0)
                diagnostics = {}
                with mock.patch.object(mod, "best", side_effect=[ghost, name, pen, candidate]):
                    result = mod.check(image, templates, require_ghost=True, anchor=anchor,
                                       expected_name=expected, diagnostics=diagnostics)
                self.assertEqual(diagnostics["scores"]["penNearGhost"], 0.99)
                self.assertEqual(result["pen"], "unavailable")
                self.assertEqual(diagnostics["reason"], reason)

    def test_match_clips_search_before_scaling_and_returns_screen_coordinates(self):
        mod, _ = self._load_overlay_module()
        image = mock.MagicMock(shape=(100, 160))
        template = types.SimpleNamespace(shape=(12, 16))
        with mock.patch.object(mod.cv2, "resize") as resize, \
             mock.patch.object(mod.cv2, "matchTemplate"), \
             mock.patch.object(mod.cv2, "minMaxLoc", return_value=(0, 0.85, (0, 0), (3, 5))):
            self.assertEqual(mod.match(image, template, 1.5, (140, 0, 180, 40)), (-1, None))
            resize.assert_not_called()
            score, box = mod.match(image, template, 1.5, (45, 40, 180, 110))
            image.__getitem__.assert_called_once_with((slice(40, 100), slice(45, 160)))
            self.assertEqual((score, box), (0.85, (48, 45, 24, 18)))

    def test_clip_region_app_anchor_visible_band_and_check(self):
        mod, has_real_cv2 = self._load_overlay_module()

        # clip_region bounds to overlay & monitor, returns None if clipped below minimum
        self.assertEqual(mod.clip_region((200, 200), (0, 0, 500, 500), (0, 0, 1920, 1080), 1.0), (116, 124, 285, 324))
        self.assertIsNone(mod.clip_region((5, 5), (0, 0, 30, 30), (0, 0, 1920, 1080), 1.0))

        # app_anchor uses valid contentRect, falls back when outside or too small
        pos, rel = mod.app_anchor(0, 0, 1000, 1.0, contentRect=(200, 600, 500, 60), height=900)
        self.assertTrue(rel)
        self.assertEqual(pos, (450, 72))
        pos2, rel2 = mod.app_anchor(0, 0, 1000, 1.0, contentRect=(0, 10, 20, 20), height=900)
        self.assertFalse(rel2)
        self.assertEqual(pos2, (526, 72))

        # visible_band trims top or bottom edge to find longest unobstructed band
        self.assertEqual(mod.visible_band(0, 200, 20, 100, lambda t, b: t >= 40), (40, 200))
        self.assertEqual(mod.visible_band(0, 200, 20, 100, lambda t, b: b <= 160), (0, 160))
        self.assertIsNone(mod.visible_band(0, 200, 20, 100, lambda t, b: False))

        # check rejects invalid/empty images and classifies aligned ghost+nameplate+pen with diagnostics
        self.assertEqual(mod.check(None, {})["pen"], "unavailable")
        if has_real_cv2:
            import numpy as np
            gray = np.zeros((240, 200), dtype=np.uint8)
            tpl_g = np.full((16, 16), 200, dtype=np.uint8); tpl_g[4:12, 4:12] = 50
            tpl_n = np.full((14, 40), 180, dtype=np.uint8); tpl_n[3:11, 6:34] = 40
            tpl_p = np.full((14, 14), 220, dtype=np.uint8); tpl_p[2:12, 5:9] = 30
            gray[20:36, 92:108] = tpl_g
            gray[44:58, 80:120] = tpl_n
            gray[74:88, 93:107] = tpl_p
            diag = {}
            res = mod.check(gray, {"ghost": [tpl_g], "name": [tpl_n], "pen": [tpl_p]}, require_ghost=True, expected_name=(100, 20), diagnostics=diag)
            self.assertEqual(res, {"ghost": "present", "nameplate": "present", "pen": "present"})
            self.assertEqual(diag["reason"], "matched")
        else:
            class FakeImg:
                ndim = 2; size = 40000; shape = (200, 200)
                def __getitem__(self, _k): return self
            tpl = types.SimpleNamespace(shape=(16, 16))
            diag = {}
            with mock.patch.object(mod, "best", side_effect=[
                (0.95, (92, 20, 16, 16), 1.0),
                (0.95, (80, 44, 40, 14), 1.0),
                (0.95, (93, 74, 14, 14), 1.0),
                (0.95, (93, 74, 14, 14), 1.0),
            ]):
                res = mod.check(FakeImg(), {"ghost": [tpl], "name": [tpl], "pen": [tpl]}, require_ghost=True, expected_name=(100, 20), diagnostics=diag)
            self.assertEqual(res["pen"], "present")


if __name__ == "__main__":
    unittest.main()
