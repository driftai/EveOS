"""Wave 58 behavioral contracts for tlo_autorecover_evidence, matrix_immersive_frame, and watchfusion_control."""
from __future__ import annotations

from contextlib import ExitStack
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
QUAL_DIR = str(ROOT / "tools" / "qualification")
if QUAL_DIR not in sys.path:
    sys.path.insert(0, QUAL_DIR)

import tlo_autorecover_evidence as tae
from server_modules import (
    eveos_console_prefs,
    eveos_exposure,
    matrix_immersive_frame as mif,
    watchfusion_control as wfc,
    watchfusion_exposure,
    watchfusion_modes,
    watchfusion_preferences,
)


class TloAutorecoverEvidenceWave58Contracts(unittest.TestCase):
    def test_terms_snippet_pack_diff_deficit_and_prompt(self):
        terms = tae.terms_from(
            "AssertionError in `computeAlpha` and `betaHelper` because error failed",
            "Check computeAlpha plus gammaValue",
        )
        self.assertIn("computeAlpha", terms)
        self.assertIn("betaHelper", terms)
        self.assertNotIn("error", [t.lower() for t in terms])
        self.assertEqual(len(terms), len(set(terms)))

        with tempfile.TemporaryDirectory(prefix="eveos-w58-tlo-") as tmp:
            root = Path(tmp).resolve()
            (root / "short.py").write_text("def computeAlpha():\n    return 1\n", encoding="utf-8")
            long_lines = [f"# filler line {i} " + ("x" * 60) for i in range(120)]
            long_lines[50] = "def computeAlpha(arg):"
            long_lines[51] = "    return arg + 1"
            (root / "long.py").write_text("\n".join(long_lines) + "\n", encoding="utf-8")
            (root / "nomatch.py").write_text("\n".join(f"# plain {i} " + ("z" * 60) for i in range(120)), encoding="utf-8")

            with mock.patch.object(tae, "ROOT", root):
                self.assertEqual(tae.snippet("missing.py", terms), (0, ""))
                s_short, txt_short = tae.snippet("short.py", terms)
                self.assertGreater(s_short, 0)
                self.assertIn("computeAlpha", txt_short)
                s_long, txt_long = tae.snippet("long.py", terms)
                self.assertGreaterEqual(s_long, 14)
                self.assertIn("51: def computeAlpha", txt_long)
                self.assertEqual(tae.snippet("nomatch.py", terms), (0, ""))

                with mock.patch.object(tae, "decode", side_effect=OSError("locked")):
                    self.assertEqual(tae.snippet("short.py", terms), (0, ""))

                # evidence_pack ranking and MAX_CONTEXT_CHARS truncation
                pack = tae.evidence_pack(["short.py", "long.py", "nomatch.py"], "computeAlpha", "", ["keep invariant"])
                self.assertIn("long.py", pack)
                with mock.patch.object(tae, "MAX_CONTEXT_CHARS", 400):
                    small_pack = tae.evidence_pack(["short.py", "long.py"], "computeAlpha", "", [])
                    self.assertLessEqual(len(small_pack), 400)

        self.assertEqual(tae.current_diff([]), "")
        with mock.patch.object(tae, "run", return_value={"stdout": "diff --git a/x b/x\n+ok\n"}):
            self.assertIn("+ok", tae.current_diff(["x"]))

        self.assertTrue(tae.evidence_deficit({"classification": "REQUEST_MORE_EVIDENCE"}))
        self.assertTrue(tae.evidence_deficit({"classification": "SAFE_SMALL_RECOVERY", "evidenceRequest": "show foo.js"}))
        self.assertTrue(tae.evidence_deficit({"classification": "NO_REPAIR", "reason": "Cannot determine without seeing caller"}))
        self.assertFalse(tae.evidence_deficit({"classification": "SAFE_SMALL_RECOVERY", "reason": "exact fix", "evidenceRequest": ""}))

        with (
            mock.patch.object(tae, "evidence_pack", return_value="SRC"),
            mock.patch.object(tae, "current_diff", return_value="DIFF"),
        ):
            prompt = tae.repair_prompt(
                command=["node", "test.js"], failure="boom", repair_files=["a.js"],
                context_paths=["a.js"], invariants=["inv1"], evidence_request="req", attempt=2,
            )
        self.assertIn("Worker repair attempt: 2", prompt)
        self.assertIn("SRC", prompt)
        self.assertIn("DIFF", prompt)


class MatrixImmersiveFrameWave58Contracts(unittest.TestCase):
    def test_api_border_geometry_reassert_capture_guard_and_restore(self):
        if os.name == "nt":
            u32 = mif._api()
            self.assertEqual(u32.IsWindow.restype, wintypes.BOOL)
            dwm = mif._dwm_api()
            self.assertIsNotNone(dwm)

        self.assertEqual(
            mif.target_outer_rect((10, 20, 210, 220), (18, 50, 202, 212), (0, 0, 1920, 1080)),
            (-8, -30, 1928, 1088),
        )

        # _read_style / _write_style error paths
        u32_err = mock.MagicMock()
        u32_err.GetWindowLongW.return_value = 0
        with mock.patch.object(mif.ctypes, "get_last_error", return_value=5):
            with self.assertRaises(OSError):
                mif._read_style(u32_err, 1)
        u32_err.SetWindowLongW.return_value = 0
        with mock.patch.object(mif.ctypes, "get_last_error", return_value=5):
            with self.assertRaises(OSError):
                mif._write_style(u32_err, 1, 0)
        u32_err.SetWindowLongW.return_value = 1
        u32_err.SetWindowPos.return_value = 0
        with mock.patch.object(mif.ctypes, "get_last_error", return_value=0):
            with self.assertRaises(OSError):
                mif._write_style(u32_err, 1, 0)

        # _dwm_api missing + _read_border / _write_border
        with mock.patch.object(mif, "_dwm_api", return_value=None):
            self.assertIsNone(mif._read_border(1))
            self.assertFalse(mif._write_border(1, 0))
        fake_dwm = mock.MagicMock()
        fake_dwm.DwmGetWindowAttribute.return_value = 0
        fake_dwm.DwmSetWindowAttribute.return_value = 0
        with mock.patch.object(mif, "_dwm_api", return_value=fake_dwm):
            self.assertEqual(mif._read_border(1), 0)
            self.assertTrue(mif._write_border(1, mif.DWMWA_COLOR_NONE))

        # _geometry errors & happy path + _align_client misaligned path
        g_u32 = mock.MagicMock()
        g_u32.GetWindowRect.return_value = 0
        with self.assertRaises(OSError):
            mif._geometry(g_u32, 1)
        g_u32.GetWindowRect.return_value = 1
        g_u32.GetClientRect.return_value = 0
        with self.assertRaises(OSError):
            mif._geometry(g_u32, 1)
        g_u32.GetClientRect.return_value = 1
        g_u32.ClientToScreen.return_value = 0
        with self.assertRaises(OSError):
            mif._geometry(g_u32, 1)
        g_u32.ClientToScreen.return_value = 1
        g_u32.MonitorFromWindow.return_value = 0
        with self.assertRaises(OSError):
            mif._geometry(g_u32, 1)
        g_u32.MonitorFromWindow.return_value = 99
        g_u32.GetMonitorInfoW.return_value = 0
        with self.assertRaises(OSError):
            mif._geometry(g_u32, 1)

        def fill_wrect(_h, p):
            p._obj.left, p._obj.top, p._obj.right, p._obj.bottom = 10, 10, 110, 110
            return 1

        def fill_crect(_h, p):
            p._obj.left, p._obj.top, p._obj.right, p._obj.bottom = 0, 0, 90, 90
            return 1

        def fill_mon(_m, p):
            p._obj.rcMonitor.left, p._obj.rcMonitor.top, p._obj.rcMonitor.right, p._obj.rcMonitor.bottom = 0, 0, 1920, 1080
            return 1

        g_u32.GetWindowRect.side_effect = fill_wrect
        g_u32.GetClientRect.side_effect = fill_crect
        g_u32.GetMonitorInfoW.side_effect = fill_mon
        g_u32.SetWindowPos.return_value = 1
        geom = mif._align_client(g_u32, 1)
        self.assertEqual(geom["monitorRect"], (0, 0, 1920, 1080))
        g_u32.SetWindowPos.assert_called_once()

        # capture_and_suppress, guard_loop, restore
        with self.assertRaises(OSError):
            mif.capture_and_suppress(0)
        with self.assertRaises(OSError):
            mif.reassert({})
        self.assertFalse(mif.restore({}))

        style_box = [mif.IMMERSIVE_FRAME_STYLE_MASK | 0x10000000]
        live_u32 = mock.MagicMock(IsWindow=lambda _h: True)
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(mif, "_api", return_value=live_u32))
            stack.enter_context(mock.patch.object(mif, "_read_style", side_effect=lambda _u, _h: style_box[0]))
            stack.enter_context(mock.patch.object(mif, "_write_style", side_effect=lambda _u, _h, s: style_box.__setitem__(0, s)))
            stack.enter_context(mock.patch.object(mif, "_read_border", return_value=0x00112233))
            stack.enter_context(mock.patch.object(mif, "_write_border", return_value=True) )
            stack.enter_context(mock.patch.object(mif, "_align_client", return_value={"clientAligned": True}))
            state = mif.capture_and_suppress(42)
            self.assertEqual(state["frameStyleBits"], mif.IMMERSIVE_FRAME_STYLE_MASK)
            self.assertEqual(style_box[0] & mif.IMMERSIVE_FRAME_STYLE_MASK, 0)
            self.assertTrue(mif.restore(state))
            self.assertEqual(style_box[0] & mif.IMMERSIVE_FRAME_STYLE_MASK, mif.IMMERSIVE_FRAME_STYLE_MASK)

        stop_ev = threading.Event()
        with (
            mock.patch.object(mif, "FRAME_GUARD_INTERVAL_SECONDS", 0.005),
            mock.patch.object(mif, "reassert", side_effect=OSError("closed")),
        ):
            mif.guard_loop(stop_ev, {"hwnd": 42})


class WatchFusionControlWave58Contracts(unittest.TestCase):
    def setUp(self):
        self._orig_proc = wfc._PROCESS
        self._orig_cache = dict(wfc._LIVE_PROBE_CACHE)
        wfc._PROCESS = None
        wfc._LIVE_PROBE_CACHE = {"at": 0.0, "nuvio": None, "voxel": None, "youtube": None}

    def tearDown(self):
        wfc._PROCESS = self._orig_proc
        wfc._LIVE_PROBE_CACHE = self._orig_cache

    def test_probes_launcher_setup_start_stop_and_restore(self):
        self.assertIsNone(wfc.restore_desired_state_async())
        with mock.patch.object(wfc, "_node", return_value=None):
            self.assertIsNone(wfc._node_major())
        with (
            mock.patch.object(wfc, "_node", return_value="node"),
            mock.patch.object(wfc.subprocess, "run", return_value=types.SimpleNamespace(returncode=0, stdout="v24.13.0\n", stderr="")),
        ):
            self.assertEqual(wfc._node_major(), 24)
        with (
            mock.patch.object(wfc, "_node", return_value="node"),
            mock.patch.object(wfc.subprocess, "run", side_effect=subprocess.TimeoutExpired(["node"], 2)),
        ):
            self.assertIsNone(wfc._node_major())

        # _runtime_json + _live_component_probes caching
        fake_conn = mock.MagicMock()
        fake_conn.getresponse.return_value = types.SimpleNamespace(status=200, read=lambda _n: b'{"ok":true}')
        with mock.patch.object(wfc.http.client, "HTTPConnection", return_value=fake_conn):
            self.assertEqual(wfc._runtime_json("/api/health"), {"ok": True})
        with mock.patch.object(wfc.http.client, "HTTPConnection", side_effect=OSError("refused")):
            self.assertIsNone(wfc._runtime_json("/api/health"))

        self.assertEqual(wfc._live_component_probes(False, True, True, True), (None, None, None))
        with mock.patch.object(wfc, "_runtime_json", return_value={"ok": True, "available": True}) as m_rj:
            first = wfc._live_component_probes(True, True, True, True)
            second = wfc._live_component_probes(True, True, True, True)
            self.assertEqual(first, second)
            self.assertEqual(m_rj.call_count, 3)

        # open_launcher branches
        with mock.patch.object(wfc, "_status", return_value={"running": True}):
            self.assertIn("already online", wfc.open_launcher()["message"])
        fake_bat = Path("WatchFusion.bat")
        with mock.patch.object(wfc, "_status", return_value={"running": False}), mock.patch.object(wfc, "_launcher", return_value=fake_bat), mock.patch.object(wfc.os, "name", "posix"):
            self.assertFalse(wfc.open_launcher()["ok"])
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            bat = troot / "WatchFusion.bat"
            with ExitStack() as stack:
                stack.enter_context(mock.patch.object(wfc, "_status", return_value={"running": False}))
                stack.enter_context(mock.patch.object(wfc, "_tool_root", return_value=troot))
                stack.enter_context(mock.patch.object(wfc, "_launcher", return_value=bat))
                self.assertFalse(wfc.open_launcher()["ok"])
                bat.write_text("@echo off\n", encoding="utf-8")
                with mock.patch.object(wfc.subprocess, "Popen", side_effect=OSError("denied")):
                    self.assertFalse(wfc.open_launcher()["ok"])
                with mock.patch.object(wfc.subprocess, "Popen"):
                    res = wfc.open_launcher()
                    self.assertTrue(res["ok"] and res["launchPrompt"])

        # setup_component branches
        with mock.patch.object(wfc, "_status", return_value={"running": False, "installed": True, "dependenciesReady": True}):
            self.assertFalse(wfc.setup_component("unknown")["ok"])
        with mock.patch.object(wfc, "_status", return_value={"running": True, "installed": True}):
            self.assertIn("already online", wfc.setup_component("core")["message"])
        with mock.patch.object(wfc, "_status", return_value={"running": False, "installed": False}):
            self.assertFalse(wfc.setup_component("core")["ok"])
        with (
            mock.patch.object(wfc, "_status", return_value={"running": False, "installed": True, "dependenciesReady": False}),
            mock.patch.object(wfc, "_npm", return_value="npm.cmd"),
            mock.patch.object(wfc.subprocess, "run", side_effect=subprocess.TimeoutExpired(["npm"], 600)),
        ):
            self.assertIn("timed out", wfc.setup_component("core")["message"])
        with (
            mock.patch.object(wfc, "_status", return_value={"running": False, "installed": True, "dependenciesReady": False}),
            mock.patch.object(wfc, "_npm", return_value="npm.cmd"),
            mock.patch.object(wfc.subprocess, "run", return_value=types.SimpleNamespace(returncode=1, stdout="", stderr="err-line")),
        ):
            self.assertIn("err-line", wfc.setup_component("core")["message"])

        # start_server & stop_server error / kill escalation paths
        dead_proc = mock.MagicMock()
        dead_proc.poll.return_value = 1
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(eveos_exposure, "clear_state"))
            stack.enter_context(mock.patch.object(watchfusion_preferences, "write_desired"))
            stack.enter_context(mock.patch.object(eveos_console_prefs, "headless_for", return_value=True))
            stack.enter_context(mock.patch.object(wfc, "_status", return_value={"running": False, "state": "stopped", "installed": True, "nodeReady": True, "dependenciesReady": True}))
            stack.enter_context(mock.patch.object(wfc, "_node", return_value="node"))
            stack.enter_context(mock.patch.object(wfc, "_health", return_value=None))
            stack.enter_context(mock.patch.object(wfc.subprocess, "Popen", return_value=dead_proc))
            res = wfc.start_server(persist=True)
            self.assertFalse(res["ok"])
            self.assertIn("exited before becoming ready", res["message"])

        stubborn = mock.MagicMock()
        stubborn.poll.return_value = None
        stubborn.terminate.side_effect = OSError("term-fail")
        wfc._PROCESS = stubborn
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(watchfusion_preferences, "write_desired"))
            stack.enter_context(mock.patch.object(watchfusion_modes, "stop_remote_helpers"))
            stack.enter_context(mock.patch.object(eveos_exposure, "clear_state"))
            stack.enter_context(mock.patch.object(wfc, "_health", return_value=None))
            stack.enter_context(mock.patch.object(wfc, "_status", return_value={"ok": True, "running": False}))
            res = wfc.stop_server(persist=True)
            self.assertTrue(res["ok"])
            stubborn.kill.assert_called_once()


if __name__ == "__main__":
    unittest.main()
