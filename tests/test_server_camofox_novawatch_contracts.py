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
        with mock.patch.object(os, "environ", os.environ | {"EVEOS_CAMOFOX_SERVER_PORT": "9410"}):
            self.assertEqual(cs._candidate_camofox_server_ports(), [9410])
        with mock.patch.object(os, "environ", os.environ | {"EVEOS_CAMOFOX_SERVER_PORT": ""}), \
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
    def _sample_app(self, fault='', *, preview=False):
        # Exercise the actual CLI with inert handles. Never touch a desktop or bitmap.
        import ctypes
        import ctypes.wintypes
        import runpy
        dll = mock.MagicMock()
        user, gdi = dll.user32, dll.gdi32
        def copied():
            return gdi.BitBlt.called

        user.GetClassNameW.side_effect = lambda h, out, n: setattr(out, 'value', 'Chrome_WidgetWin_1')
        user.GetWindowTextW.side_effect = lambda h, out, n: setattr(out, 'value', 'Other' if fault == 'title' else 'ChatGPT')
        user.GetWindowThreadProcessId.side_effect = lambda h, out: setattr(
            out._obj, 'value', 99 if fault == 'owner' and copied() else 77)

        def rect(h, out):
            r = out._obj
            r.left, r.top, r.right, r.bottom = 100, 50, 1100 + int(fault == 'resize' and copied()), 850
            return True

        def monitor(h, out):
            m = out._obj.monitor
            m.right, m.bottom = (410 if fault == 'edge' else 1920), 1080
            return True

        def affinity(h, out):
            out._obj.value = int(fault == 'protected' or (fault == 'permission' and copied()))
            return True

        user.GetWindowRect.side_effect = rect
        user.GetMonitorInfoW.side_effect = monitor
        user.GetWindowDisplayAffinity.side_effect = affinity
        user.GetDpiForWindow.side_effect = lambda h: 144 if fault == 'scale' and copied() else 96
        user.IsWindowVisible.side_effect = lambda h: not (fault == 'hidden' and copied())
        user.IsIconic.return_value = fault == 'minimized'
        dll.dwmapi.DwmGetWindowAttribute.return_value = 0
        user.MonitorFromPoint.return_value = 9
        user.WindowFromPoint.side_effect = lambda p: 2 if (
            fault == 'covered' or (fault == 'obscured' and copied()) or (fault == 'strip' and p.y < 90)
        ) else 1
        user.GetAncestor.side_effect = lambda h, kind: h
        user.GetDC.return_value = 20
        gdi.CreateCompatibleDC.return_value = 30
        gdi.CreateDIBSection.return_value = 40
        gdi.SelectObject.return_value = 50
        gdi.BitBlt.return_value = fault != 'copy'
        np, cv = mock.MagicMock(), mock.MagicMock()
        np.load.return_value.__enter__.return_value.files = []
        # No pixels or classifier predictions. The classifier rejects non-2D input.
        cv.cvtColor.side_effect = lambda *_: types.SimpleNamespace(shape=gdi.BitBlt.call_args.args[3:5][::-1], ndim=0)
        cv.imencode.return_value = (True, b'fixture')
        script = ROOT / 'tools/NovaWatch/overlay-icon.py'
        argv = [str(script), '1', '77', '--app-region', '--contentRect=300,725,200,40',
                '--preview' if preview else '--scores-only']
        modules = {'numpy': np, 'cv2': cv, 'PIL': types.SimpleNamespace(Image=mock.Mock())}
        with mock.patch.dict(sys.modules, modules), mock.patch.object(ctypes, 'windll', dll, create=True), \
             mock.patch.object(ctypes, 'string_at', return_value=b'') as read, mock.patch.object(ctypes, 'memset'), \
             mock.patch.object(sys, 'argv', argv), mock.patch.object(sys, 'stdout', io.StringIO()) as out, \
             self.assertRaises(SystemExit) as exit_status:
            runpy.run_path(str(script), run_name='__main__')
        self.assertEqual(exit_status.exception.code, 0)
        result = json.loads(out.getvalue())
        self.assertEqual([result[k] for k in ('ghost', 'nameplate', 'pen')], ['unavailable'] * 3)
        if copied():
            user.ReleaseDC.assert_called_once_with(None, 20)
            self.assertEqual(gdi.SelectObject.call_args_list, [mock.call(30, 40), mock.call(30, 50)])
            gdi.DeleteObject.assert_called_once_with(40)
            gdi.DeleteDC.assert_called_once_with(30)
        return result, gdi.BitBlt, read, cv.imencode

    def test_overlay_rejects_invalid_handles_and_rechecks_after_copy_before_decoding(self):
        cases = {'title': 'identity changed', 'minimized': 'hidden or minimized', 'protected': 'protects',
                 'edge': 'monitor bounds', 'covered': 'visibility check', 'copy': 'capture failed',
                 'owner': 'ownership changed', 'hidden': 'hidden or minimized', 'resize': 'moved or resized',
                 'scale': 'moved or resized',
                 'permission': 'permissions changed', 'obscured': 'visibility check'}
        for fault, reason in cases.items():
            with self.subTest(fault=fault):
                result, copy, read, encode = self._sample_app(fault, preview=True)
                self.assertEqual(copy.called, fault in {'copy', 'owner', 'hidden', 'resize', 'scale', 'permission', 'obscured'})
                read.assert_not_called()
                encode.assert_not_called()
                self.assertIn(reason, result['preview']['reason'])
                self.assertNotIn('image', result['preview'])

    def test_native_overlay_releases_partial_allocations_and_never_decodes_failed_prints(self):
        import ctypes
        import ctypes.wintypes
        import runpy
        script = ROOT / 'tools/NovaWatch/overlay-icon.py'
        for failure in ('dc', 'bitmap', 'selection', 'print'):
            with self.subTest(failure=failure):
                dll = mock.MagicMock()
                user, gdi = dll.user32, dll.gdi32
                user.GetClassNameW.side_effect = lambda h, out, n: setattr(out, 'value', 'CodexComputerUseCursorOverlay')
                user.GetWindowTextW.side_effect = lambda h, out, n: setattr(out, 'value', 'Codex Computer Use Cursor Overlay')
                user.GetWindowThreadProcessId.side_effect = lambda h, out: setattr(out._obj, 'value', 77)
                def rect(h, out):
                    out._obj.right, out._obj.bottom = 800, 600
                    return True
                user.GetWindowRect.side_effect = rect
                user.GetDpiForWindow.return_value = 96
                user.IsIconic.return_value = False
                user.PrintWindow.return_value = 0
                dll.dwmapi.DwmGetWindowAttribute.return_value = 0
                gdi.CreateCompatibleDC.return_value = None if failure == 'dc' else 12
                gdi.CreateDIBSection.return_value = None if failure == 'bitmap' else 13
                gdi.SelectObject.return_value = None if failure == 'selection' else 14
                np = mock.MagicMock()
                np.load.return_value.__enter__.return_value.files = []
                modules = {'numpy': np, 'cv2': mock.MagicMock(), 'PIL': types.SimpleNamespace(Image=mock.Mock())}
                with mock.patch.dict(sys.modules, modules), mock.patch.object(ctypes, 'windll', dll, create=True), \
                     mock.patch.object(ctypes, 'string_at', side_effect=AssertionError('read failed print')), \
                     mock.patch.object(ctypes, 'memset'), mock.patch.object(sys, 'stdout', io.StringIO()) as out, \
                     mock.patch.object(sys, 'argv', [str(script), '1', '77', '--scores-only']), self.assertRaises(SystemExit):
                    runpy.run_path(str(script), run_name='__main__')
                result = json.loads(out.getvalue())
                self.assertEqual(result['pen'], 'unavailable')
                reason = {'selection': 'could not be selected', 'print': 'PrintWindow failed'}.get(failure, 'could not be allocated')
                self.assertIn(reason, result['preview']['reason'])
                self.assertEqual(gdi.CreateDIBSection.call_count, int(failure != 'dc'))
                self.assertEqual(gdi.DeleteDC.call_args_list, [] if failure == 'dc' else [mock.call(12)])
                self.assertEqual(gdi.DeleteObject.call_args_list, [mock.call(13)] if failure in ('print', 'selection') else [])
                if failure != 'print':
                    user.PrintWindow.assert_not_called()
                if failure == 'print':
                    self.assertEqual(gdi.SelectObject.call_args_list, [mock.call(12, 13), mock.call(12, 14)])

    def test_overlay_scores_only_and_visible_band_keep_pixels_inside_the_authorized_strip(self):
        result, copy, read, encode = self._sample_app()
        self.assertEqual(result['source'], 'desktop-app-region')
        self.assertEqual(result['preview']['actual'], [330, 72, 470, 288])
        self.assertEqual(result['preview']['contentRect'], [300, 725, 200, 40])
        copy.assert_called_once_with(30, 0, 0, 140, 216, 20, 330, 72, 0x40CC0020)
        self.assertEqual(read.call_args.args[1], 140 * 216 * 4)
        encode.assert_not_called()
        self.assertNotIn('image', result['preview'])
        narrowed, copy, read, _ = self._sample_app('strip')
        self.assertEqual(narrowed['preview']['expected'], [330, 72, 470, 288])
        self.assertEqual(narrowed['preview']['actual'], [330, 88, 470, 288])
        self.assertEqual(narrowed['preview']['method'], 'ChatGPT app visible band')
        self.assertEqual(read.call_args.args[1], 140 * 200 * 4)
        copy.assert_called_once_with(30, 0, 0, 140, 200, 20, 330, 88, 0x40CC0020)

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
